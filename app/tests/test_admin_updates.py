"""Updates aus dem Admin-Bereich.

API, Rechte und Ablauf. Das Queue-Verzeichnis
ist ``tmp_path`` (``UPDATE_QUEUE_DIR``), die Uhr von 2FA und Updates ist
angehalten (wie in ``test_admin_2fa.py``), der Mailversand abgefangen.

Uhr: 06.11.2026 12:00 UTC = 13:00 Uhr in Berlin (MEZ, UTC+1).
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AppUpdate, AuditLog, User
from app.services import crypto, mail, mfa, updates
from app.services import settings as settings_repo

ADMIN_EMAIL = "admin@example.com"
ADMIN_PW = "test-admin-pw-12345"
BASE = "/api/v1/admin/updates"


# --- Helfer -------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 6, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(mfa, "now", c)
    monkeypatch.setattr(updates, "now", c)
    return c


@pytest.fixture
def outbox(monkeypatch):
    box = SimpleNamespace(sent=[])

    class _FakeFastMail:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            box.sent.append(message)

    monkeypatch.setattr(mail, "FastMail", _FakeFastMail)
    return box


def _releases(**overrides) -> dict:
    data = {
        "format": 1,
        "instance": "schule-b",
        "channel": "stable",
        "pinned": None,
        "current": "v0.6.0",
        "generated_at": "2026-11-06T11:48:00+00:00",
        "releases": [
            {
                "tag": "v0.6.1",
                "version": "0.6.1",
                "date": "2026-11-06T10:00:00+01:00",
                "prerelease": False,
                "min_from": None,
                "allowed": True,
                "blocked_reason": None,
                "notes": "### Fixed\n- <script>alert(1)</script>",
            },
            {
                "tag": "v0.8.0",
                "version": "0.8.0",
                "date": "2026-11-06T11:00:00+01:00",
                "prerelease": False,
                "min_from": "0.7.0",
                "allowed": False,
                "blocked_reason": "step_required:v0.7.0",
                "notes": "",
            },
            {
                "tag": "v0.7.0-rc1",
                "version": "0.7.0-rc1",
                "date": None,
                "prerelease": True,
                "min_from": None,
                "allowed": True,
                "blocked_reason": None,
                "notes": "rc",
            },
            {"tag": "v0.6;rm", "allowed": True},
        ],
    }
    data.update(overrides)
    return data


@pytest.fixture
def queue(tmp_path, monkeypatch) -> Path:
    q = tmp_path / "update-queue"
    q.mkdir()
    (q / "releases.json").write_text(json.dumps(_releases()), encoding="utf-8")
    monkeypatch.setenv("UPDATE_QUEUE_DIR", str(q))
    return q


def _status(q: Path, request_id: str, state: str, **extra) -> None:
    data = {
        "format": 1,
        "request_id": request_id,
        "state": state,
        "step": extra.pop("step", None),
        "message": extra.pop("message", None),
        "from": "v0.6.0",
        "to": extra.pop("to", "v0.6.1"),
        "backup": extra.pop("backup", None),
        "updated_at": "2026-11-06T12:00:00+00:00",
        "log_tail": extra.pop("log_tail", ""),
    }
    data.update(extra)
    (q / "status.json").write_text(json.dumps(data), encoding="utf-8")


def _set(db, key, value) -> None:
    settings_repo.set_value(db, key, value)
    db.commit()


def _smtp(db) -> None:
    settings_repo.set_value(db, "mail_host", "smtp.example.com")
    settings_repo.set_value(db, "mail_port", 25)
    settings_repo.set_value(db, "mail_from", "noreply@example.com")
    settings_repo.set_value(db, "mail_security", "none")
    db.commit()


def _admin(db) -> User:
    db.expire_all()
    return db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()


def _grant(db, email: str = ADMIN_EMAIL) -> None:
    """Recht „Updates“: seit 2026-11-07 = Rolle Superadmin."""
    db.expire_all()
    user = db.execute(select(User).where(User.email == email)).scalar_one()
    user.role = "superadmin"
    db.commit()


def _code(secret: str, clock: Clock) -> str:
    return crypto.hotp_code(secret, crypto.totp_counter(clock().timestamp()))


def _enrol(c: TestClient, clock: Clock) -> str:
    r = c.post("/api/v1/me/2fa/setup", json={"password": ADMIN_PW})
    assert r.status_code == 200, r.text
    secret = r.json()["data"]["secret"].replace(" ", "")
    r = c.post("/api/v1/me/2fa/confirm", json={"code": _code(secret, clock)})
    assert r.status_code == 200, r.text
    clock.advance(seconds=30)
    return secret


def _fresh(secret: str, clock: Clock) -> str:
    """Code für den aktuellen Zeitschritt; danach eine Stufe weiter."""
    code = _code(secret, clock)
    clock.advance(seconds=30)
    return code


def _err(r) -> str:
    return r.json()["error"]["code"]


def _actions(db, prefix: str = "update.") -> list[str]:
    db.expire_all()
    return [
        a.action
        for a in db.execute(
            select(AuditLog).where(AuditLog.action.like(prefix + "%")).order_by(AuditLog.id)
        ).scalars()
    ]


def _rows(db) -> list[AppUpdate]:
    db.expire_all()
    return list(db.execute(select(AppUpdate).order_by(AppUpdate.id)).scalars())


@pytest.fixture
def ready(client, completed_setup, db, clock, queue):
    """Schalter an, Recht vergeben, 2FA eingerichtet (bei Richtlinie off)."""
    _set(db, "updates_ui_enabled", True)
    _grant(db)
    secret = _enrol(client, clock)
    return SimpleNamespace(secret=secret, queue=queue)


def _make_teacher(db) -> User:
    user = User(
        email="t@example.com",
        first_name="Teo",
        last_name="Teacher",
        password_hash=crypto.hash_password("teacher-pw-12345"),
        role="teacher",
        is_active=True,
        storage_mb=100,
    )
    db.add(user)
    db.commit()
    return user


def _login(email: str, password: str) -> TestClient:
    from app.main import app

    c = TestClient(app, base_url="http://share.example.org")
    c.__enter__()
    c.get("/healthz")
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrftoken")})
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


# --- Versionen ----------------------------------------------------------------


def test_tag_parser_and_order():
    assert updates.parse_tag("v0.6.0-rc2") < updates.parse_tag("v0.6.0") < updates.parse_tag("v0.6.1")
    assert updates.parse_tag("v0.10.0") > updates.parse_tag("v0.9.9")
    for bad in ("v0.6", "latest", "v0.6.0;rm", "0.6.0", "v0.6.0-beta1", "v0.6.0\n", None, 1):
        assert not updates.valid_tag(bad), bad


# --- API und Rechte -------------------------------------------------------------


def test_switch_off_gives_404(client, completed_setup, db, clock, queue):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["updates_ui_enabled"] is False
    _grant(db)
    for method, path in (("get", BASE), ("post", BASE), ("get", f"{BASE}/x"), ("delete", f"{BASE}/x")):
        kwargs = {"json": {"target": "v0.6.1"}} if method == "post" else {}
        r = getattr(client, method)(path, **kwargs)
        assert r.status_code == 404 and _err(r) == "UPDATE_DISABLED", (method, path)
    assert 'data-hs="updates-card"' not in client.get("/admin/updates").text
    # Der Schalter in den Einstellungen.
    assert client.put("/api/v1/admin/settings", json={"updates_ui_enabled": True}).status_code == 204
    assert client.get("/api/v1/admin/settings").json()["data"]["updates_ui_enabled"] is True
    assert client.get(BASE).status_code == 200
    assert 'data-hs="updates-card"' in client.get("/admin/updates").text


def test_teacher_and_bearer_are_rejected(client, completed_setup, db, clock, queue):
    _set(db, "updates_ui_enabled", True)
    _make_teacher(db)
    teacher = _login("t@example.com", "teacher-pw-12345")
    try:
        for r in (teacher.get(BASE), teacher.post(BASE, json={"target": "v0.6.1", "code": "123456"})):
            assert r.status_code == 403 and _err(r) == "FORBIDDEN"
    finally:
        teacher.__exit__(None, None, None)

    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "t", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    _grant(db)
    client.cookies.delete("session")
    bearer = {"Authorization": f"Bearer {issued['token']}"}
    assert client.get(BASE, headers=bearer).status_code == 403
    r = client.post(BASE, headers=bearer, json={"target": "v0.6.1", "code": "123456"})
    assert r.status_code == 403 and _err(r) == "FORBIDDEN"
    assert _rows(db) == []


def test_admin_without_right_is_rejected(client, completed_setup, db, clock, queue):
    """Updates sind Superadmin-Sache: Admins bekommen 403."""
    _set(db, "updates_ui_enabled", True)
    admin = User(
        email="a@example.com", first_name="Ada", last_name="Admin",
        password_hash=crypto.hash_password("admin-pw-12345"), role="admin", is_active=True,
    )
    db.add(admin)
    db.commit()
    c = _login("a@example.com", "admin-pw-12345")
    try:
        r = c.get(BASE)
        assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
        r = c.post(BASE, json={"target": "v0.6.1", "code": "123456"})
        assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
        assert 'data-hs="updates-card"' not in c.get("/admin/updates").text
    finally:
        c.__exit__(None, None, None)
    assert not (queue / "request.json").exists()


def test_right_needs_totp_even_with_policy_off(client, completed_setup, db, clock, queue):
    _set(db, "updates_ui_enabled", True)
    assert mfa.policy(db) == "off" and mfa.policy(db, "superadmin") == "off"
    _grant(db)
    r = client.post(BASE, json={"target": "v0.6.1", "code": "123456"})
    assert r.status_code == 403 and _err(r) == "MFA_ENROLMENT_REQUIRED"
    # Superadmin: Karte erscheint auch bei off, Einrichten geht.
    assert 'id="zwei-faktor"' in client.get("/profil").text
    status = client.get("/api/v1/me/2fa").json()["data"]
    assert status["available"] is True and status["update_right"] is True
    secret = _enrol(client, clock)
    data = client.get(BASE).json()["data"]
    assert data["mfa_ready"] is True and data["can_update"] is True
    # Der Admin-Bereich bleibt bei off ohne Abfrage erreichbar.
    from app.main import app

    other = TestClient(app, base_url="http://share.example.org")
    with other:
        other.get("/healthz")
        other.headers.update({"X-CSRF-Token": other.cookies.get("csrftoken")})
        other.post("/api/v1/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PW})
        assert other.get("/api/v1/admin/users").status_code == 200
    r = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(secret, clock)})
    assert r.status_code == 201, r.text


def test_wrong_code_and_replay(client, ready, db, clock):
    r = client.post(BASE, json={"target": "v0.6.1", "code": "000000"})
    assert r.status_code == 401 and _err(r) == "MFA_CODE_INVALID"
    assert _rows(db) == []
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "update.code_failed")
    ).scalar_one()
    assert entry.payload == {"to": "v0.6.1", "reason": "MFA_CODE_INVALID"}
    assert "000000" not in json.dumps(entry.payload)

    code = _code(ready.secret, clock)
    at = "2026-11-07T02:00"
    r = client.post(BASE, json={"target": "v0.6.1", "when": "at", "at": at, "code": code})
    assert r.status_code == 201, r.text
    uuid = r.json()["data"]["uuid"]
    assert client.delete(f"{BASE}/{uuid}").status_code == 204  # ohne Code
    # Derselbe Code noch einmal: Replay.
    r = client.post(BASE, json={"target": "v0.6.1", "when": "at", "at": at, "code": code})
    assert r.status_code == 401 and _err(r) == "MFA_CODE_INVALID"
    replay = db.execute(
        select(AuditLog).where(AuditLog.action == "user.2fa.failed").order_by(AuditLog.id.desc())
    ).scalars().first()
    assert replay.payload == {"reason": "replay"}
    assert len(_rows(db)) == 1


def test_missing_code_and_recovery_code_are_rejected(client, ready, db, clock):
    r = client.post(BASE, json={"target": "v0.6.1"})
    assert r.status_code == 422 and r.json()["error"]["field"] == "code"
    # Wiederherstellungscodes aus der Einrichtung.
    recovery = client.post(
        "/api/v1/me/2fa/recovery-codes", json={"code": _fresh(ready.secret, clock)}
    ).json()["data"]["recovery_codes"][0]
    r = client.post(BASE, json={"target": "v0.6.1", "recovery_code": recovery})
    assert r.status_code == 422 and r.json()["error"]["field"] == "code"
    assert "Wiederherstellungscodes" in r.json()["error"]["message"]
    r = client.post(BASE, json={"target": "v0.6.1", "code": recovery})
    assert r.status_code == 401 and _err(r) == "MFA_CODE_INVALID"
    assert _rows(db) == []
    assert not (ready.queue / "request.json").exists()
    reasons = [
        a.payload["reason"]
        for a in db.execute(
            select(AuditLog).where(AuditLog.action == "update.code_failed").order_by(AuditLog.id)
        ).scalars()
    ]
    assert reasons == ["recovery_code", "MFA_CODE_INVALID"]
    # Der Code wurde nicht verbraucht.
    from app.models import UserRecoveryCode

    db.expire_all()
    assert db.execute(
        select(UserRecoveryCode).where(UserRecoveryCode.used_at.is_not(None))
    ).first() is None


def test_without_queue_dir_409(client, ready, db, clock, monkeypatch, tmp_path):
    monkeypatch.setenv("UPDATE_QUEUE_DIR", str(tmp_path / "fehlt"))
    data = client.get(BASE).json()["data"]
    assert data["updater"] is False and data["targets"] == []
    r = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)})
    assert r.status_code == 409 and _err(r) == "UPDATER_MISSING"
    # Verzeichnis da, releases.json fehlt: ebenfalls kein Update-Dienst.
    empty = tmp_path / "leer"
    empty.mkdir()
    monkeypatch.setenv("UPDATE_QUEUE_DIR", str(empty))
    assert client.get(BASE).json()["data"]["updater"] is False
    r = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)})
    assert r.status_code == 409 and _err(r) == "UPDATER_MISSING"
    assert _rows(db) == [] and not (empty / "request.json").exists()


def test_now_writes_request_and_second_is_409(client, ready, db, clock, outbox):
    _smtp(db)
    r = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)})
    assert r.status_code == 201, r.text
    out = r.json()["data"]
    assert out["status"] == "queued" and out["from_version"] == "v0.6.0"
    req = json.loads((ready.queue / "request.json").read_text(encoding="utf-8"))
    assert req == {
        "format": 1,
        "request_id": out["uuid"],
        "target": "v0.6.1",
        "requested_by": ADMIN_EMAIL,
        "requested_at": "2026-11-06T12:01:00+00:00",
    }
    assert not (ready.queue / "request.json.tmp").exists()
    assert _actions(db) == ["update.requested", "update.started"]
    assert [m.subject for m in outbox.sent] == ["HTMLShare: Update auf 0.6.1 gestartet"]
    # Banner (Häkchen Standard an).
    assert settings_repo.get_scalar(db, "maintenance_banner_text") == (
        "Update auf 0.6.1 läuft, kurze Unterbrechung."
    )

    r = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)})
    assert r.status_code == 409 and _err(r) == "UPDATE_IN_PROGRESS"
    # Auch eine fremde, noch nicht übernommene request.json sperrt.
    row = _rows(db)[0]
    row.status = "failed"
    db.commit()
    r = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)})
    assert r.status_code == 409 and _err(r) == "UPDATE_IN_PROGRESS"
    assert len(_rows(db)) == 1


def test_one_active_row_enforced_by_index(client, ready, db, clock):
    from sqlalchemy.exc import IntegrityError

    for i in range(2):
        db.add(
            AppUpdate(
                request_id=f"r{i}",
                kind="manual",
                target_version="v0.6.1",
                status="scheduled",
                scheduled_for=clock() + timedelta(hours=1),
            )
        )
        if i == 0:
            db.commit()
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_target_checks_before_code(client, ready, db, clock):
    code = _code(ready.secret, clock)
    cases = [
        ("v0.6;rm", 422, "UPDATE_TARGET_UNKNOWN"),
        ("latest", 422, "UPDATE_TARGET_UNKNOWN"),
        ("v9.9.9", 422, "UPDATE_TARGET_UNKNOWN"),
        ("v0.8.0", 409, "UPDATE_STEP_REQUIRED"),
    ]
    for target, status, err in cases:
        r = client.post(BASE, json={"target": target, "code": code})
        assert r.status_code == status and _err(r) == err, (target, r.text)
    assert "erst v0.7.0" in client.post(BASE, json={"target": "v0.8.0", "code": code}).json()["error"]["message"]
    (ready.queue / "releases.json").write_text(json.dumps(_releases(pinned="v0.5.3")), encoding="utf-8")
    r = client.post(BASE, json={"target": "v0.6.1", "code": code})
    assert r.status_code == 409 and _err(r) == "UPDATE_PINNED"
    assert client.get(BASE).json()["data"]["pinned"] == "v0.5.3"
    # Keiner dieser Versuche hat den Code verbraucht.
    (ready.queue / "releases.json").write_text(json.dumps(_releases()), encoding="utf-8")
    r = client.post(BASE, json={"target": "v0.7.0-rc1", "code": code})
    assert r.status_code == 201, r.text
    assert _actions(db, "update.code_failed") == []


def test_at_must_be_5_minutes_to_14_days_ahead(client, ready, db, clock):
    code = _code(ready.secret, clock)
    # Jetzt ist 13:00 Uhr Ortszeit.
    for at in ("2026-11-06T13:04", "2026-11-20T13:01", "kein Datum", ""):
        r = client.post(BASE, json={"target": "v0.6.1", "when": "at", "at": at, "code": code})
        assert r.status_code == 422 and r.json()["error"]["field"] == "at", (at, r.text)
    r = client.post(BASE, json={"target": "v0.6.1", "when": "at", "at": "2026-11-06T13:06", "code": code})
    assert r.status_code == 201, r.text


def test_overview_lists_targets_newest_first(client, ready, db, clock):
    data = client.get(BASE).json()["data"]
    assert data["instance"] == "schule-b" and data["channel"] == "stable"
    assert data["current"] == "v0.6.0" and data["age_minutes"] == 12
    assert [t["tag"] for t in data["targets"]] == ["v0.8.0", "v0.7.0-rc1", "v0.6.1"]
    by_tag = {t["tag"]: t for t in data["targets"]}
    assert by_tag["v0.7.0-rc1"]["prerelease"] is True
    assert by_tag["v0.8.0"]["step_required"] == "v0.7.0" and by_tag["v0.8.0"]["allowed"] is False
    # Release-Text unverändert als Text; die Karte zeigt ihn nur per x-text.
    assert by_tag["v0.6.1"]["notes"].endswith("<script>alert(1)</script>")
    page = client.get("/admin/updates").text
    assert 'x-text="t.notes"' in page and "x-html" not in page


def test_no_endpoint_sets_can_update(client, completed_setup, db, clock, queue):
    """``can_update`` wird seit Migration 0032 nicht mehr gesetzt (Recht = Superadmin)."""
    admin = _admin(db)
    assert client.put(f"/api/v1/admin/users/{admin.id}", json={"can_update": True}).status_code in (200, 422)
    assert client.put("/api/v1/admin/settings", json={"can_update": True}).status_code in (204, 422)
    client.put("/api/v1/me", json={"first_name": "Anna", "last_name": "Admin", "can_update": True})
    assert _admin(db).can_update is False
    root = Path(__file__).resolve().parents[1]
    pattern = re.compile(r"\.can_update\s*=(?!=)")
    hits = sorted(
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if "tests" not in p.parts and pattern.search(p.read_text(encoding="utf-8"))
    )
    # Einzige Stelle: das Ausgabe-Feld der Benutzerliste (= Rolle Superadmin).
    assert hits == ["routers/admin.py"]


def test_cli_update_commands_point_to_superadmin(client, completed_setup, db, capsys):
    from app import cli

    assert cli.main(["grant-updates", ADMIN_EMAIL]) == 2
    assert "grant-superadmin" in capsys.readouterr().err
    assert cli.main(["revoke-updates", ADMIN_EMAIL]) == 2
    users = client.get("/api/v1/admin/users").json()["data"]
    assert [u["can_update"] for u in users if u["email"] == ADMIN_EMAIL] == [True]


# --- Ablauf -------------------------------------------------------------------


def _plan(client, ready, clock, at="2026-11-07T02:00", banner=True) -> dict:
    r = client.post(
        BASE,
        json={"target": "v0.6.1", "when": "at", "at": at, "banner": banner,
              "code": _fresh(ready.secret, clock)},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def test_scheduled_update_dispatched_at_local_time(client, ready, db, clock, outbox):
    _smtp(db)
    out = _plan(client, ready, clock)
    assert out["status"] == "scheduled" and out["cancellable"] is True
    row = _rows(db)[0]
    # 02:00 Uhr Ortszeit am 07.11. = 01:00 UTC (MEZ).
    assert row.scheduled_for == datetime(2026, 11, 7, 1, 0, tzinfo=timezone.utc)
    assert settings_repo.get_scalar(db, "maintenance_banner_text") == (
        "Update auf 0.6.1 am 07.11.2026 um 02:00 Uhr, kurze Unterbrechung."
    )
    assert [m.subject for m in outbox.sent] == ["HTMLShare: Update auf 0.6.1 geplant"]
    assert _actions(db) == ["update.requested", "update.scheduled"]

    clock.t = datetime(2026, 11, 7, 0, 59, tzinfo=timezone.utc)
    asyncio.run(updates.tick())
    assert _rows(db)[0].status == "scheduled"
    assert not (ready.queue / "request.json").exists()

    clock.t = datetime(2026, 11, 7, 1, 0, 30, tzinfo=timezone.utc)
    asyncio.run(updates.tick())
    row = _rows(db)[0]
    assert row.status == "queued"
    req = json.loads((ready.queue / "request.json").read_text(encoding="utf-8"))
    assert req["request_id"] == out["uuid"] and req["target"] == "v0.6.1"
    assert _actions(db) == ["update.requested", "update.scheduled", "update.started"]
    assert outbox.sent[-1].subject == "HTMLShare: Update auf 0.6.1 gestartet"
    # Zweiter Tick: nichts doppelt.
    asyncio.run(updates.tick())
    assert len(outbox.sent) == 2 and len(_actions(db)) == 3


def test_catch_up_at_most_30_minutes(client, ready, db, clock):
    _plan(client, ready, clock)
    clock.t = datetime(2026, 11, 7, 1, 29, tzinfo=timezone.utc)
    updates.run_once(db)
    assert _rows(db)[0].status == "queued"

    # Zweiter Auftrag, Termin 31 Minuten verpasst.
    row = _rows(db)[0]
    row.status = "succeeded"
    db.commit()
    (ready.queue / "request.json").unlink()
    clock.t = datetime(2026, 11, 7, 12, 0, tzinfo=timezone.utc)
    _plan(client, ready, clock, at="2026-11-08T02:00")
    clock.t = datetime(2026, 11, 8, 1, 31, tzinfo=timezone.utc)
    updates.run_once(db)
    late = _rows(db)[1]
    assert late.status == "cancelled" and "30 Minuten" in late.host_message
    assert not (ready.queue / "request.json").exists()
    assert settings_repo.get_scalar(db, "maintenance_banner_text") == ""
    cancelled = db.execute(
        select(AuditLog).where(AuditLog.action == "update.cancelled")
    ).scalar_one()
    assert cancelled.payload["reason"] == "missed"


def test_scheduled_waits_while_host_busy(client, ready, db, clock):
    _plan(client, ready, clock)
    (ready.queue / "request.json").write_text('{"request_id": "fremd"}', encoding="utf-8")
    clock.t = datetime(2026, 11, 7, 1, 5, tzinfo=timezone.utc)
    updates.run_once(db)
    assert _rows(db)[0].status == "scheduled"
    (ready.queue / "request.json").unlink()
    clock.t = datetime(2026, 11, 7, 1, 6, tzinfo=timezone.utc)
    updates.run_once(db)
    assert _rows(db)[0].status == "queued"


def test_cancel_before_start(client, ready, db, clock, outbox):
    _smtp(db)
    out = _plan(client, ready, clock)
    r = client.delete(f"{BASE}/{out['uuid']}")
    assert r.status_code == 204
    row = _rows(db)[0]
    assert row.status == "cancelled" and row.finished_at is not None
    assert settings_repo.get_scalar(db, "maintenance_banner_text") == ""
    assert outbox.sent[-1].subject == "HTMLShare: Update auf 0.6.1 abgebrochen"
    clock.t = datetime(2026, 11, 7, 1, 0, tzinfo=timezone.utc)
    updates.run_once(db)
    assert not (ready.queue / "request.json").exists()
    r = client.delete(f"{BASE}/{out['uuid']}")
    assert r.status_code == 409 and _err(r) == "UPDATE_NOT_CANCELLABLE"
    assert client.delete(f"{BASE}/00000000-0000-0000-0000-000000000000").status_code == 404
    assert _actions(db)[-1] == "update.cancelled"


def test_banner_optional_and_kept_when_changed(client, ready, db, clock):
    out = _plan(client, ready, clock, banner=False)
    assert settings_repo.get_scalar(db, "maintenance_banner_text") in (None, "")
    client.delete(f"{BASE}/{out['uuid']}")

    out = _plan(client, ready, clock)
    # Ein Admin ändert den Banner danach selbst: Er bleibt stehen.
    _set(db, "maintenance_banner_text", "Eigener Hinweis")
    client.delete(f"{BASE}/{out['uuid']}")
    assert settings_repo.get_scalar(db, "maintenance_banner_text") == "Eigener Hinweis"


def test_status_booked_exactly_once(client, ready, db, clock, outbox):
    _smtp(db)
    out = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)}).json()["data"]
    rid = out["uuid"]
    (ready.queue / "request.json").unlink()  # Host übernimmt
    _status(ready.queue, rid, "accepted", step="backup")
    asyncio.run(updates.tick())
    _status(ready.queue, rid, "running", step="pull", log_tail="x" * 5000)
    r = client.get(f"{BASE}/{rid}")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["status"] == "running" and data["host_step"] == "pull"
    assert len(data["log_tail"]) == updates.LOG_TAIL_MAX
    _status(
        ready.queue, rid, "succeeded", step="done", message="Läuft auf v0.6.1",
        backup="/var/backups/htmlshare/schule-b/pre-v0.6.0-v0.6.1.sql.gz",
    )
    for _ in range(3):
        asyncio.run(updates.tick())
    # „Neustart“: neue Sitzung, derselbe Stand liegt noch in status.json.
    from app.db import SessionLocal

    with SessionLocal() as fresh:
        assert updates.run_once(fresh) == []
    row = _rows(db)[0]
    assert row.status == "succeeded" and row.finished_at is not None
    assert row.backup_path.endswith("pre-v0.6.0-v0.6.1.sql.gz")
    assert _actions(db) == ["update.requested", "update.started", "update.succeeded"]
    succeeded = db.execute(
        select(AuditLog).where(AuditLog.action == "update.succeeded")
    ).scalar_one()
    assert succeeded.payload == {
        "from": "v0.6.0", "to": "v0.6.1", "request_id": rid, "message": "Läuft auf v0.6.1",
    }
    assert [m.subject for m in outbox.sent] == [
        "HTMLShare: Update auf 0.6.1 gestartet",
        "HTMLShare: Update auf 0.6.1 erfolgreich",
    ]
    assert ADMIN_EMAIL in str(outbox.sent[-1].recipients)
    assert settings_repo.get_scalar(db, "maintenance_banner_text") == ""
    hist = client.get(BASE).json()["data"]
    assert hist["active"] is None and hist["history"][0]["status"] == "succeeded"


@pytest.mark.parametrize("state", ["failed", "rolled_back", "rejected"])
def test_other_results(client, ready, db, clock, state):
    rid = client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)}).json()["data"]["uuid"]
    _status(ready.queue, rid, state, message="Healthcheck gescheitert")
    updates.run_once(db)
    row = _rows(db)[0]
    assert row.status == state and row.host_message == "Healthcheck gescheitert"
    assert _actions(db)[-1] == f"update.{state}"


def test_auto_run_gets_its_own_row(client, ready, db, clock):
    _status(ready.queue, "auto-20261107-0300", "running", to="v0.7.0-rc1")
    updates.run_once(db)
    _status(ready.queue, "auto-20261107-0300", "succeeded", to="v0.7.0-rc1")
    updates.run_once(db)
    updates.run_once(db)
    rows = _rows(db)
    assert len(rows) == 1
    row = rows[0]
    assert row.kind == "auto" and row.requested_by_user_id is None
    assert row.status == "succeeded" and row.target_version == "v0.7.0-rc1"
    assert _actions(db) == ["update.started", "update.succeeded"]
    hist = client.get(BASE).json()["data"]["history"]
    assert hist[0]["kind"] == "auto" and hist[0]["requested_by"] is None
    # Unbekannte Kennung ohne auto- und ungültige Ziele werden ignoriert.
    _status(ready.queue, "irgendwas", "succeeded")
    updates.run_once(db)
    _status(ready.queue, "auto-x", "succeeded", to="v1;rm")
    updates.run_once(db)
    assert len(_rows(db)) == 1


def test_stale_request_fails_after_6_hours(client, ready, db, clock):
    client.post(BASE, json={"target": "v0.6.1", "code": _fresh(ready.secret, clock)})
    clock.advance(hours=5)
    updates.run_once(db)
    assert _rows(db)[0].status == "queued"
    clock.advance(hours=2)
    updates.run_once(db)
    row = _rows(db)[0]
    assert row.status == "failed" and "6 Stunden" in row.host_message
    assert not (ready.queue / "request.json").exists()


def test_tick_does_nothing_while_switched_off(client, ready, db, clock):
    _plan(client, ready, clock)
    _set(db, "updates_ui_enabled", False)
    clock.t = datetime(2026, 11, 7, 1, 0, tzinfo=timezone.utc)
    assert updates.run_once(db) == []
    assert _rows(db)[0].status == "scheduled"


# --- Migration ----------------------------------------------------------------


def test_migration_0029_down_and_up():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    command.downgrade(cfg, "0028")
    try:
        assert "app_updates" not in set(inspect(engine).get_table_names())
        assert "can_update" not in columns("users")
    finally:
        command.upgrade(cfg, "head")
    assert "app_updates" in set(inspect(engine).get_table_names())
    assert "can_update" in columns("users")
    indexes = {i["name"] for i in inspect(engine).get_indexes("app_updates")}
    assert "uq_app_updates_one_active" in indexes
