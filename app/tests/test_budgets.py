"""Budget je Konto.

Abgedeckt:

- Vorgabe „nur beobachten“: Treffer im Protokoll, niemand wird gebremst.
- Scharf: 429 ``BUDGET_EXCEEDED`` mit ``Retry-After``; Lesen und die Merker
  der Oberfläche zählen nicht; ein anderes Konto und Superadmins unberührt.
- Mehrere Tokens eines Kontos teilen sich ein Budget.
- Zähler je Gruppe (Faktor), Abweichung je Gruppe, ohne Gruppen nur je Konto.
- Uploads und Sendungen haben eigene Budgets.
- Protokoll mit Gruppe und Einordnung; „Sperre aufheben“ gibt frische Zähler.
- Maske, Vorgaben und Einstellungen je Gruppe kennen dieselben Zahlen.
"""
from __future__ import annotations

import io
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.exceptions import AppError
from app.models import ThrottleEvent, User
from app.services import crypto, group_settings, throttle, throttle_log
from app.services import settings as settings_repo

PW = "budget-test-pw-12345"
HTML = b"<h1>Hallo</h1>"


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": PW})
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


def _user(db, email: str, role: str = "teacher", group_id: int | None = None) -> User:
    u = User(
        email=email,
        first_name=email.split("@")[0].title(),
        last_name="Test",
        password_hash=crypto.hash_password(PW),
        role=role,
        is_active=True,
        group_id=group_id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


@pytest.fixture
def small(monkeypatch):
    """Kleine Zahlen: 3 Änderungen, 2 Uploads, 2 Sendungen je Konto; Gruppe ×2."""
    for key, amount in (("budget_writes", 3), ("budget_uploads", 2), ("budget_transfers", 2)):
        spec = throttle.BUDGETS[key]
        monkeypatch.setitem(
            throttle.BUDGETS, key, throttle.Limit(amount, spec.window, 1, spec.high, spec.label)
        )
    throttle.reset()
    throttle.enabled = True
    yield
    throttle.enabled = False
    throttle.reset()


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    throttle.invalidate()


def _sharp(db, **extra):
    _set(db, budgets_observe_only=False, budget_group_factor=2, **extra)


def _folder(c, name="Ordner"):
    return c.post("/api/v1/folders", json={"name": name})


def _upload(c, title="Demo"):
    files = {"file": ("index.html", io.BytesIO(HTML), "text/html")}
    return c.post("/api/v1/pages", files=files, data={"title": title})


def _code(r) -> str:
    return r.json()["error"]["code"]


def _blocked(db, name, user) -> str | None:
    try:
        throttle.hit_budget(db, name, user)
    except AppError as exc:
        assert exc.status_code == 429 and exc.detail["code"] == "BUDGET_EXCEEDED"
        return exc.detail["message"]
    return None


@pytest.fixture
def world(client, completed_setup, db, login):
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    a = r.json()["data"]["id"]
    r = client.post("/api/v1/admin/groups", json={"name": "Schule B"})
    assert r.status_code == 201, r.text
    b = r.json()["data"]["id"]
    users = {
        "teacher_a": _user(db, "lehrkraft-a@example.com", group_id=a),
        "teacher_b": _user(db, "lehrkraft-b@example.com", group_id=b),
        "second_b": _user(db, "zweite-b@example.com", group_id=b),
        "third_b": _user(db, "dritte-b@example.com", group_id=b),
    }
    return {"a": a, "b": b, "root": client, **users}


# --- Beobachten und Sperren ------------------------------------------------------


def test_default_only_observes(world, db, login, small):
    teacher = login("lehrkraft-b@example.com")
    for i in range(6):
        assert _folder(teacher, f"O{i}").status_code == 201
    throttle_log.flush(db)
    rows = db.execute(select(ThrottleEvent)).scalars().all()
    assert rows, "erreichtes Budget steht im Protokoll"
    assert {r.limit_name for r in rows} == {"budget_writes"}
    assert all(r.blocked is False for r in rows)
    assert {(r.subject_kind, r.subject_ref) for r in rows} == {
        ("account", "lehrkraft-b@example.com")
    }
    assert {r.group_id for r in rows} == {world["b"]}


def test_sharp_budget_blocks_writes_only(world, db, login, small):
    _sharp(db)
    teacher, other = login("lehrkraft-b@example.com"), login("lehrkraft-a@example.com")
    for i in range(3):
        assert _folder(teacher, f"O{i}").status_code == 201
    r = _folder(teacher, "zu viel")
    assert r.status_code == 429 and _code(r) == "BUDGET_EXCEEDED"
    assert r.headers["retry-after"] == str(throttle.BUDGETS["budget_writes"].window)
    assert "sehr viel geändert" in r.json()["error"]["message"]
    # Lesen und die Merker der Oberfläche gehen weiter.
    assert teacher.get("/api/v1/pages").status_code == 200
    assert teacher.post("/api/v1/me/theme", json={"theme": "dark"}).status_code != 429
    # Ein anderes Konto und der Superadmin sind unberührt.
    assert _folder(other).status_code == 201
    for i in range(6):
        assert _folder(world["root"], f"R{i}").status_code == 201


def test_general_observe_switch_also_covers_budgets(world, db, login, small):
    _sharp(db, limits_observe_only=True)
    teacher = login("lehrkraft-b@example.com")
    for i in range(5):
        assert _folder(teacher, f"O{i}").status_code == 201


def test_two_tokens_share_one_budget(world, db, login, small):
    _sharp(db)
    teacher = login("lehrkraft-b@example.com")
    tokens = []
    for name in ("eins", "zwei"):
        r = teacher.post(
            "/api/v1/api-tokens",
            json={"name": name, "scopes": ["pages:read", "pages:write"], "expires_in_days": 30},
        )
        assert r.status_code == 201, r.text
        tokens.append({"Authorization": f"Bearer {r.json()['data']['token']}"})
    throttle.reset()  # das Anlegen der Tokens hat schon gezählt

    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as api:
        # Gezählt wird die ändernde Anfrage, gleich wie sie ausgeht (hier 404).
        codes = [
            api.delete("/api/v1/pages/999999", headers=tokens[i % 2]).status_code
            for i in range(4)
        ]
        assert codes[3] == 429 and 429 not in codes[:3], codes
        assert api.get("/api/v1/pages", headers=tokens[0]).status_code == 200


# --- Gruppe ----------------------------------------------------------------------


def test_group_counter_and_other_group(world, db, small):
    _sharp(db)  # je Konto 3, Gruppe 3 × 2 = 6
    for user in (world["teacher_b"], world["second_b"]):
        for _ in range(3):
            assert _blocked(db, "budget_writes", user) is None
    # Das dritte Konto hat sein eigenes Budget noch, die Gruppe ist aber voll.
    message = _blocked(db, "budget_writes", world["third_b"])
    assert message and "An deiner Schule" in message
    # Die andere Gruppe arbeitet weiter.
    assert _blocked(db, "budget_writes", world["teacher_a"]) is None

    throttle_log.flush(db)
    rows = db.execute(
        select(ThrottleEvent).where(ThrottleEvent.subject_kind == "group")
    ).scalars().all()
    assert [(r.subject_ref, r.group_id, r.scope) for r in rows] == [
        (str(world["b"]), world["b"], "group")
    ]
    data = throttle_log.overview(db, range_name="24h", full=True, gid=None)
    entry = next(s for s in data["subjects"] if s["kind"] == "group")
    assert entry["hint"] == "budget_group" and "Schule B" in entry["label"]


def test_group_override_and_groups_off(world, db, small):
    _sharp(db)
    r = world["root"].put(
        f"/api/v1/admin/groups/{world['b']}/settings", json={"values": {"budget_writes": 100}}
    )
    if r.status_code == 422:  # Form des Bodys: flach
        r = world["root"].put(
            f"/api/v1/admin/groups/{world['b']}/settings", json={"budget_writes": 100}
        )
    assert r.status_code == 200, r.text
    throttle.reset()
    assert throttle.budget_amount(db, "budget_writes", world["b"]) == 100
    assert throttle.budget_amount(db, "budget_writes", world["a"]) == 3
    for _ in range(10):
        assert _blocked(db, "budget_writes", world["teacher_b"]) is None
    for _ in range(3):
        assert _blocked(db, "budget_writes", world["teacher_a"]) is None
    assert _blocked(db, "budget_writes", world["teacher_a"]) is not None

    # Gruppen aus: Abweichung und Gruppen-Zähler ruhen.
    assert world["root"].post("/api/v1/admin/groups/disable").status_code == 204
    throttle.reset()
    assert throttle.budget_amount(db, "budget_writes", world["b"]) == 3
    for user in (world["teacher_b"], world["second_b"], world["third_b"]):
        for _ in range(3):
            assert _blocked(db, "budget_writes", user) is None
    assert _blocked(db, "budget_writes", world["third_b"]) is not None


# --- Uploads und Sendungen ---------------------------------------------------------


def test_upload_budget(world, db, login, small):
    _sharp(db, budget_writes=1500)
    throttle.BUDGETS["budget_writes"] = throttle.Limit(1500, 300, 1, 50000, "x")
    throttle.invalidate()
    teacher = login("lehrkraft-b@example.com")
    assert _upload(teacher, "eins").status_code == 201
    assert _upload(teacher, "zwei").status_code == 201
    r = _upload(teacher, "drei")
    assert r.status_code == 429 and _code(r) == "BUDGET_EXCEEDED"
    # Anderes ändern geht weiter: Das ist ein eigenes Budget.
    assert _folder(teacher).status_code == 201


def test_transfer_budget_counts_on_its_own(world, db, small):
    _sharp(db)
    user = world["teacher_b"]
    assert _blocked(db, "budget_transfers", user) is None
    assert _blocked(db, "budget_transfers", user) is None
    assert _blocked(db, "budget_transfers", user) is not None
    assert _blocked(db, "budget_writes", user) is None


# --- Aufheben und Ausnahmen -------------------------------------------------------


def test_reset_gives_fresh_counters(world, db, small):
    _sharp(db)
    user = world["teacher_b"]
    for _ in range(3):
        assert _blocked(db, "budget_writes", user) is None
    assert _blocked(db, "budget_writes", user) is not None
    throttle.reset_counters(None, ("account", "lehrkraft-b@example.com"))
    assert _blocked(db, "budget_writes", user) is None


def test_superadmin_and_disabled_do_not_count(world, db, small):
    _sharp(db)
    root = db.execute(select(User).where(User.role == "superadmin")).scalars().first()
    for _ in range(10):
        assert _blocked(db, "budget_writes", root) is None
    throttle.enabled = False
    for _ in range(10):
        assert _blocked(db, "budget_writes", world["teacher_b"]) is None


def test_account_hint_in_the_overview(world, db, small):
    _sharp(db)
    user = world["teacher_b"]
    for _ in range(4):
        _blocked(db, "budget_writes", user)
    throttle_log.flush(db)
    data = throttle_log.overview(db, range_name="24h", full=False, gid=world["b"])
    entry = next(s for s in data["subjects"] if s["kind"] == "account")
    assert entry["hint"] == "budget_account"
    assert throttle.label("budget_writes") == "Änderungen je Konto in 5 Minuten"


# --- Einstellungen ----------------------------------------------------------------


def test_budgets_in_the_settings_mask(world, db):
    root = world["root"]
    data = root.get("/api/v1/admin/settings").json()["data"]
    for key, spec in throttle.BUDGETS.items():
        assert data[key] == spec.default, key
        assert key in data["editable"]
    assert data["budget_group_factor"] == 20
    assert data["budgets_observe_only"] is True

    r = root.put(
        "/api/v1/admin/settings",
        json={"budget_writes": 2000, "budget_group_factor": 5, "budgets_observe_only": False},
    )
    assert r.status_code == 204, r.text
    data = root.get("/api/v1/admin/settings").json()["data"]
    assert (data["budget_writes"], data["budget_group_factor"]) == (2000, 5)
    assert data["budgets_observe_only"] is False
    for bad in ({"budget_writes": 1}, {"budget_uploads": 10 ** 6}, {"budget_group_factor": 1}):
        assert root.put("/api/v1/admin/settings", json=bad).status_code == 422, bad


def test_defaults_mask_and_group_specs_agree():
    assert {k: settings_repo.DEFAULTS[k] for k in throttle.BUDGETS} == {
        k: spec.default for k, spec in throttle.BUDGETS.items()
    }
    assert settings_repo.DEFAULTS["budget_group_factor"] == throttle.BUDGET_FACTOR.default
    assert settings_repo.DEFAULTS["budgets_observe_only"] is True
    for key, spec in throttle.BUDGETS.items():
        own = group_settings.SPECS[key]
        assert (own.low, own.high, own.label) == (spec.low, spec.high, spec.label), key
    for key in ("budget_group_factor", "budgets_observe_only"):
        assert key in group_settings.INSTANCE_ONLY

    html = Path("app/templates/admin/settings.html").read_text(encoding="utf-8")
    found = re.findall(
        r"\{ key: '(budget_\w+)', label: '([^']+)', low: (\d+), high: (\d+) \}", html
    )
    expected = {k: (s.label, s.low, s.high) for k, s in throttle.BUDGETS.items()}
    factor = throttle.BUDGET_FACTOR
    expected["budget_group_factor"] = (factor.label, factor.low, factor.high)
    assert {k: (label, int(low), int(high)) for k, label, low, high in found} == expected
