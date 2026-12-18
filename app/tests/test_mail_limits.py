"""Tagesgrenze für Mails.

Abgedeckt:

- Jede Aufrufstelle des Mail-Versands nennt eine Art.
- Zählen je Tag, Gruppe und Art; ein gescheiterter Versand zählt nicht.
- Vorgabe „nur beobachten“: alles geht raus, Treffer stehen im Protokoll.
- Scharf: Mail wird gehalten, andere Gruppe unberührt; Arten, die immer
  rausgehen; Superadmins sind von der Grenze der Gruppe ausgenommen.
- Grenze der Instanz, auch ohne Gruppen; ``0`` schaltet ab.
- Einladung an der Grenze: ``mail_held`` und der Link zum Weitergeben.
- Rundmail über dem Rest wird ganz abgelehnt.
- Tageswechsel, Löschfrist, Anzeige in Gruppenliste und Einstellungen.
- Maske, Vorgaben und Einstellungen je Gruppe kennen dieselben Zahlen.
"""
from __future__ import annotations

import ast
import asyncio
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import MailUsage, ThrottleEvent, User
from app.services import crypto, group_settings, mail, mail_limits, throttle, throttle_log
from app.services import settings as settings_repo

PW = "mail-test-pw-12345"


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


@pytest.fixture
def outbox(monkeypatch, db):
    """Fängt jede Mail ab; Adressen in ``fail`` lassen den Versand scheitern."""
    box = SimpleNamespace(sent=[], fail=set())

    class _FakeFastMail:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            if (set(message.recipients) | set(message.bcc or [])) & box.fail:
                raise RuntimeError("SMTP kaputt")
            box.sent.append(message)

    monkeypatch.setattr(mail, "FastMail", _FakeFastMail)
    for key, value in (
        ("mail_host", "smtp.example.com"), ("mail_port", 25),
        ("mail_from", "noreply@example.com"), ("mail_security", "none"),
        ("mail_configured", True),
    ):
        settings_repo.set_value(db, key, value)
    db.commit()
    throttle.reset()
    yield box
    throttle.reset()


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


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    throttle.invalidate()


def _send(db, to="a@example.com", *, kind="transfer", gid=None, **extra) -> bool:
    """``True`` = verschickt, ``False`` = gehalten."""
    try:
        asyncio.run(
            mail.send(
                db, subject="Test", recipients=[to], body_html="<p>x</p>",
                kind=kind, group_id=gid, **extra,
            )
        )
    except mail.MailHeld:
        return False
    return True


def _usage(db) -> dict[tuple, tuple[int, int]]:
    db.expire_all()
    return {
        (r.group_id, r.kind): (r.sent, r.held)
        for r in db.execute(select(MailUsage)).scalars()
    }


@pytest.fixture
def world(client, completed_setup, db, login, outbox):
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    a = r.json()["data"]["id"]
    r = client.post("/api/v1/admin/groups", json={"name": "Schule B"})
    assert r.status_code == 201, r.text
    b = r.json()["data"]["id"]
    _user(db, "admin-b@example.com", "admin", b)
    _user(db, "lehrkraft-b@example.com", "teacher", b)
    _user(db, "lehrkraft-a@example.com", "teacher", a)
    throttle.invalidate()
    return {"a": a, "b": b, "root": client, "outbox": outbox}


# --- Vollständigkeit ---------------------------------------------------------------


def test_every_send_names_a_kind():
    """Eine neue Mail ohne Art lässt diesen Test scheitern."""
    missing = []
    for path in Path("app").rglob("*.py"):
        if "tests" in path.parts:
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            name = None
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                if func.value.id == "mail" and func.attr == "send":
                    name = "mail.send"
            elif isinstance(func, ast.Name) and func.id in ("send", "_send_mail"):
                if path.name in ("mail.py", "backups.py"):
                    name = func.id
            if name is None:
                continue
            keywords = {k.arg for k in node.keywords}
            if "kind" not in keywords and None not in keywords:  # None = **kwargs
                missing.append(f"{path}:{node.lineno} {name}")
    assert not missing, f"Mail ohne Art (mail_limits.KINDS): {missing}"


# --- Zählen ------------------------------------------------------------------------


def test_counts_per_group_and_kind(world, db):
    outbox = world["outbox"]
    assert _send(db, gid=world["b"])
    assert _send(db, gid=world["b"])
    assert _send(db, kind="invite", gid=world["a"])
    assert _send(db, kind="system")
    assert _usage(db) == {
        (world["b"], "transfer"): (2, 0),
        (world["a"], "invite"): (1, 0),
        (None, "system"): (1, 0),
    }
    assert mail_limits.sent_today(world["b"]) == 2
    assert mail_limits.sent_today(instance=True) == 4

    # Ein gescheiterter Versand zählt nicht.
    outbox.fail.add("kaputt@example.com")
    with pytest.raises(mail.MailSendFailed):
        asyncio.run(
            mail.send(
                db, subject="x", recipients=["kaputt@example.com"], body_html="<p>x</p>",
                kind="transfer", group_id=world["b"],
            )
        )
    assert mail_limits.sent_today(world["b"]) == 2


def test_default_only_observes(world, db):
    _set(db, mail_max_per_day_group=1)
    assert _send(db, gid=world["b"])
    assert _send(db, gid=world["b"]), "Vorgabe: nur beobachten, nichts wird gehalten"
    assert len(world["outbox"].sent) == 2
    throttle_log.flush(db)
    rows = db.execute(select(ThrottleEvent)).scalars().all()
    assert [(r.limit_name, r.subject_kind, r.subject_ref, r.blocked, r.group_id) for r in rows] == [
        ("mail_max_per_day_group", "group", str(world["b"]), False, world["b"])
    ]
    data = throttle_log.overview(db, range_name="24h", full=True, gid=None)
    entry = next(s for s in data["subjects"] if s["kind"] == "group")
    assert entry["hint"] == "mail_group"
    assert throttle.label("mail_max_per_day_group") == "Mails je Tag, je Gruppe"


def test_sharp_group_limit(world, db):
    _set(db, budgets_observe_only=False, mail_max_per_day_group=2)
    b, a = world["b"], world["a"]
    assert _send(db, gid=b) and _send(db, gid=b)
    assert not _send(db, gid=b)
    assert not _send(db, kind="invite", gid=b)
    assert len(world["outbox"].sent) == 2
    # Andere Gruppe unberührt.
    assert _send(db, gid=a)
    # Mails zum Kontoablauf und an Superadmins gehen immer raus.
    assert _send(db, kind="account", gid=b)
    assert _send(db, kind="system")
    # Ein Superadmin als Auslöser ist von der Grenze der Gruppe ausgenommen.
    assert _send(db, kind="reset", gid=b, skip_group_limit=True)
    usage = _usage(db)
    assert usage[(b, "transfer")] == (2, 1)
    assert usage[(b, "invite")] == (0, 1)
    assert usage[(b, "account")] == (1, 0)


def test_group_override_and_zero(world, db):
    _set(db, budgets_observe_only=False, mail_max_per_day_group=1)
    r = world["root"].put(
        f"/api/v1/admin/groups/{world['b']}/settings",
        json={"values": {"mail_max_per_day_group": 0}},
    )
    assert r.status_code == 200, r.text
    throttle.invalidate()
    assert mail_limits.group_limit(db, world["b"]) == 0
    assert mail_limits.group_limit(db, world["a"]) == 1
    for _ in range(3):
        assert _send(db, gid=world["b"])  # 0 = keine Grenze
    assert _send(db, gid=world["a"])
    assert not _send(db, gid=world["a"])


def test_instance_limit_without_groups(client, completed_setup, db, outbox):
    _set(db, budgets_observe_only=False, mail_max_per_day=2, mail_max_per_day_group=1)
    # Ohne Gruppen gibt es keine Grenze je Gruppe.
    assert mail_limits.group_limit(db, 1) == 0
    assert _send(db) and _send(db)
    assert not _send(db)
    assert mail_limits.remaining(db, None) == 0
    throttle_log.flush(db)
    row = db.execute(select(ThrottleEvent)).scalars().one()
    assert (row.limit_name, row.subject_kind, row.blocked) == ("mail_max_per_day", "instance", True)
    data = throttle_log.overview(db, range_name="24h", full=True, gid=None)
    assert data["subjects"][0]["hint"] == "mail_instance"
    assert data["subjects"][0]["label"] == "Ganze Instanz"

    _set(db, mail_max_per_day=0)
    assert _send(db)
    assert mail_limits.remaining(db, None) is None


def test_instance_limit_also_binds_superadmins(world, db):
    _set(db, budgets_observe_only=False, mail_max_per_day=1, mail_max_per_day_group=0)
    assert _send(db, kind="invite", gid=world["b"], skip_group_limit=True)
    assert not _send(db, kind="invite", gid=world["b"], skip_group_limit=True)


# --- Einladung und Rundmail ---------------------------------------------------------


def _invite(c, email):
    return c.post(
        "/api/v1/admin/users",
        json={"first_name": "Neu", "last_name": "Konto", "email": email, "mode": "invite"},
    )


def test_invite_at_the_limit_returns_the_link(world, db, login):
    _set(db, budgets_observe_only=False, mail_max_per_day_group=1)
    admin_b = login("admin-b@example.com")
    r = _invite(admin_b, "eins@example.org")
    assert r.status_code == 201, r.text
    assert r.json()["data"]["mail_sent"] is True and r.json()["data"]["mail_held"] is False

    r = _invite(admin_b, "zwei@example.org")
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["mail_sent"] is False and data["mail_held"] is True
    assert data["invite_link"] and "/auth/invite/" in data["invite_link"]
    assert len(world["outbox"].sent) == 1

    # Der Superadmin lädt in dieselbe Gruppe ein: nur die Grenze der Instanz zählt.
    r = world["root"].post(
        "/api/v1/admin/users",
        json={"first_name": "Neu", "last_name": "Konto", "email": "drei@example.org",
              "mode": "invite", "group_id": world["b"]},
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["mail_sent"] is True


def test_broadcast_over_the_limit_is_refused_as_a_whole(world, db, login):
    _set(db, budgets_observe_only=False, mail_max_per_day_group=1)
    admin_b = login("admin-b@example.com")
    body = {"subject": "Neues in der App", "body": "Punkt eins\nPunkt zwei"}

    r = admin_b.post("/api/v1/admin/maintenance/changelog/preview", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["recipient_count"] == 2
    assert r.json()["data"]["remaining_today"] == 1

    r = admin_b.post("/api/v1/admin/maintenance/changelog/send", json=body)
    assert r.status_code == 429, r.text
    assert r.json()["error"]["code"] == "MAIL_LIMIT"
    assert "noch 1 Mails" in r.json()["error"]["message"]
    assert world["outbox"].sent == []
    assert mail_limits.sent_today(world["b"]) == 0

    # Mit Platz geht sie raus und zählt je Empfänger bei der Gruppe.
    _set(db, mail_max_per_day_group=10)
    r = admin_b.post("/api/v1/admin/maintenance/changelog/send", json=body)
    assert r.status_code == 200, r.text
    assert len(world["outbox"].sent) == 1  # ein BCC-Paket
    assert _usage(db)[(world["b"], "broadcast")] == (2, 0)


def test_broadcast_in_observe_mode_goes_out(world, db, login):
    _set(db, mail_max_per_day_group=1)  # Vorgabe: beobachten
    admin_b = login("admin-b@example.com")
    body = {"subject": "Neues in der App", "body": "Punkt eins"}
    r = admin_b.post("/api/v1/admin/maintenance/changelog/preview", json=body)
    assert r.json()["data"]["remaining_today"] is None
    r = admin_b.post("/api/v1/admin/maintenance/changelog/send", json=body)
    assert r.status_code == 200, r.text
    assert len(world["outbox"].sent) == 1


# --- Tag, Löschfrist, Anzeige --------------------------------------------------------


def test_day_change_and_retention(world, db, monkeypatch):
    _set(db, budgets_observe_only=False, mail_max_per_day_group=1)
    b = world["b"]
    assert _send(db, gid=b) and not _send(db, gid=b)
    real = mail_limits.today()
    monkeypatch.setattr(mail_limits, "today", lambda: real + timedelta(days=1))
    assert mail_limits.sent_today(b) == 0
    assert _send(db, gid=b)

    monkeypatch.setattr(mail_limits, "today", lambda: real + timedelta(days=mail_limits.RETENTION_DAYS + 2))
    assert mail_limits.cleanup(db) >= 2
    db.commit()
    assert _usage(db) == {}


def test_usage_is_shown_to_admins(world, db, login):
    _set(db, mail_max_per_day_group=40)
    assert _send(db, gid=world["b"]) and _send(db, gid=world["b"])
    groups = world["root"].get("/api/v1/admin/groups").json()["data"]["groups"]
    b = next(g for g in groups if g["id"] == world["b"])
    assert (b["mails_today"], b["mail_max_per_day"]) == (2, 40)
    own = login("admin-b@example.com").get("/api/v1/admin/groups").json()["data"]["groups"]
    assert own[0]["mails_today"] == 2
    data = world["root"].get("/api/v1/admin/settings").json()["data"]
    assert data["mails_today"] == 2
    assert (data["mail_max_per_day"], data["mail_max_per_day_group"]) == (5000, 40)


def test_settings_validation(world):
    root = world["root"]
    assert root.put("/api/v1/admin/settings", json={"mail_max_per_day": 0}).status_code == 204
    for bad in ({"mail_max_per_day": -1}, {"mail_max_per_day_group": 100001}):
        assert root.put("/api/v1/admin/settings", json=bad).status_code == 422, bad


def test_defaults_mask_and_group_specs_agree():
    assert {k: settings_repo.DEFAULTS[k] for k in throttle.MAIL_LIMITS} == {
        k: spec.default for k, spec in throttle.MAIL_LIMITS.items()
    }
    spec = throttle.MAIL_LIMITS["mail_max_per_day_group"]
    own = group_settings.SPECS["mail_max_per_day_group"]
    assert (own.low, own.high, own.label) == (spec.low, spec.high, spec.label)
    assert "mail_max_per_day" in group_settings.INSTANCE_ONLY

    html = Path("app/templates/admin/settings.html").read_text(encoding="utf-8")
    found = re.findall(
        r"\{ key: '(mail_max\w+)', label: '([^']+)', low: (\d+), high: (\d+) \}", html
    )
    assert {k: (label, int(low), int(high)) for k, label, low, high in found} == {
        k: (s.label, s.low, s.high) for k, s in throttle.MAIL_LIMITS.items()
    }
    assert set(mail_limits.ALWAYS) <= set(mail_limits.KINDS)


def test_daily_mail_names_full_group_storage(world, db):
    from app.models import Group

    group = db.get(Group, world["b"])
    group.max_storage_mb = 10
    db.commit()
    assert throttle_log.storage_warnings(db) == []
    assert throttle_log.mail_summary(db) is None

    from app.models import Page
    import uuid

    owner = db.execute(select(User).where(User.email == "lehrkraft-b@example.com")).scalar_one()
    db.add(Page(user_id=owner.id, title="Groß", uuid=uuid.uuid4(), storage_bytes=9 * 1024 * 1024))
    db.commit()
    warnings = throttle_log.storage_warnings(db)
    assert [(w["name"], w["percent"]) for w in warnings] == [("Schule B", 90)]
    summary = throttle_log.mail_summary(db)
    assert summary is not None and summary["total"] == 0
    subject, html, text = throttle_log.render_mail(db, summary)
    assert "Speicher" in subject
    assert "Schule B" in html and "Schule B" in text and "90 %" in text
