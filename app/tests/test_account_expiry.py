"""Befristete Konten: Sperre, Sicherung, Erinnerung, Löschung.

Der Nachtlauf
(``account_expiry.lock_due`` / ``purge_due``), der Sicherungs-Job
(``backups.tick``) und die Mails (``account_expiry.run_mails``) laufen hier
direkt; ``mail.FastMail`` ist ein sammelnder Fake.
"""
from __future__ import annotations

import asyncio
import io
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select, text

from app.models import ApiToken, AuditLog, Page, User, UserBackup, UserSession
from app.services import account_expiry, backups, localtime, mail
from app.services import settings as settings_repo

from .conftest import _prime_csrf

ADMIN_EMAIL = "admin@example.com"
TEACHER_PW = "teacher-pw-12345"


# --- Hilfen -------------------------------------------------------------------


def _now():
    return datetime.now(timezone.utc)


def _today():
    return localtime.today()


def _upload(client, title="Seite"):
    file = ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")
    r = client.post("/api/v1/pages", files={"file": file}, data={"title": title, "is_public": "true"})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _set_until(db, user_id, value):
    user = db.get(User, user_id)
    user.valid_until = value
    db.commit()
    return user


def _expire(db, user_id, *, days_ago=1):
    """Konto über den Nachtlauf sperren."""
    _set_until(db, user_id, _today() - timedelta(days=days_ago))
    result = account_expiry.lock_due()
    db.expire_all()
    return result


def _smtp(db):
    settings_repo.set_value(db, "mail_host", "smtp.example.com")
    settings_repo.set_value(db, "mail_port", 25)
    settings_repo.set_value(db, "mail_from", "noreply@example.com")
    settings_repo.set_value(db, "mail_security", "none")
    db.commit()


def _mails(db, now=None):
    result = asyncio.run(account_expiry.run_mails(db, now))
    db.expire_all()
    return result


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


@pytest.fixture
def anon():
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as c:
        _prime_csrf(c)
        yield c


def _put_user(client, user_id, **body):
    return client.put(f"/api/v1/admin/users/{user_id}", json=body)


# --- 1. Migration ---------------------------------------------------------------


def test_migration_0037_down_and_up(completed_setup, db):
    from alembic import command
    from alembic.config import Config

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    new_user_cols = {"valid_until", "expired_at", "expiry_warned_for", "expiry_reminded_at"}
    db.close()
    assert new_user_cols <= columns("users")
    assert "account_valid_until" in columns("signup_invites")
    command.downgrade(cfg, "0036")
    try:
        assert not new_user_cols & columns("users")
        assert "account_valid_until" not in columns("signup_invites")
    finally:
        command.upgrade(cfg, "head")
    assert new_user_cols <= columns("users")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT valid_until FROM users LIMIT 1")).scalar_one() is None


# --- 2. Einladung ---------------------------------------------------------------


def _enable_signup(client):
    r = client.put("/api/v1/admin/settings", json={"signup_codes_enabled": True})
    assert r.status_code == 204, r.text


def _invite(client, **extra):
    body = {"kind": "batch", "label": "Fortbildung", "count": 2, **extra}
    return client.post("/api/v1/admin/signup-invites", json=body)


def test_invite_passes_date_to_new_account(client, completed_setup, db, anon):
    _enable_signup(client)
    until = _today() + timedelta(days=40)
    r = _invite(client, account_valid_until=until.isoformat())
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["account_valid_until"] == until.isoformat()
    code = data["codes"][0]["url"].rsplit("/auth/join/", 1)[1]

    form = anon.get(f"/auth/join/{code}")
    assert f"Dieses Konto gilt bis {until.strftime('%d.%m.%Y')}" in form.text

    r = anon.post(
        f"/auth/join/{code}",
        data={"first_name": "Berta", "last_name": "Teil", "accept_terms": "1"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    user = db.execute(select(User).where(User.first_name == "Berta")).scalar_one()
    assert user.valid_until == until
    assert user.expired_at is None

    detail = client.get(f"/api/v1/admin/signup-invites/{data['id']}").json()["data"]
    assert detail["accounts"][0]["valid_until"] == until.isoformat()


def test_invite_without_date_gives_unlimited_account(client, completed_setup, db, anon):
    _enable_signup(client)
    data = _invite(client).json()["data"]
    assert data["account_valid_until"] is None
    code = data["codes"][0]["url"].rsplit("/auth/join/", 1)[1]
    assert "Dieses Konto gilt bis" not in anon.get(f"/auth/join/{code}").text
    anon.post(
        f"/auth/join/{code}",
        data={"first_name": "Carl", "last_name": "Teil", "accept_terms": "1"},
        follow_redirects=False,
    )
    assert db.execute(select(User).where(User.first_name == "Carl")).scalar_one().valid_until is None


def test_invite_date_validation(client, completed_setup):
    _enable_signup(client)
    past = (_today() - timedelta(days=1)).isoformat()
    r = _invite(client, account_valid_until=past)
    assert r.status_code == 422 and r.json()["error"]["field"] == "account_valid_until"

    # Konto-Datum vor dem Ablauf des Codes: Es entstünden abgelaufene Konten.
    code_until = (_now() + timedelta(days=20)).isoformat()
    r = _invite(
        client,
        expires_at=code_until,
        account_valid_until=(_today() + timedelta(days=5)).isoformat(),
    )
    assert r.status_code == 422 and r.json()["error"]["field"] == "account_valid_until"


# --- 3./4. Sperre im Nachtlauf ---------------------------------------------------


def test_lock_due_locks_the_day_after(client, completed_setup, db, make_teacher):
    teacher, tid = make_teacher()
    _upload(teacher)
    token = ApiToken(
        user_id=tid, name="CI", token_hash="t".ljust(64, "x"), prefix="sk_test",
        scopes=["pages:read"],
    )
    db.add(token)
    db.commit()

    # Am Stichtag selbst ist das Konto noch nutzbar.
    _set_until(db, tid, _today())
    assert account_expiry.lock_due()["users_expired"] == 0
    assert teacher.get("/dashboard", follow_redirects=False).status_code == 200

    result = _expire(db, tid)
    assert result == {"users_expired": 1, "users_expire_failed": 0}
    user = db.get(User, tid)
    assert user.is_active is False and user.expired_at is not None
    assert db.get(ApiToken, token.id).revoked_at is not None
    # Sitzung bleibt: über sie kommt die Person an die Sicherung.
    assert db.execute(select(UserSession).where(UserSession.user_id == tid)).first() is not None
    backup = db.execute(select(UserBackup).where(UserBackup.user_id == tid)).scalar_one()
    assert backup.trigger == "expiry" and backup.status == "pending"
    audit = db.execute(
        select(AuditLog).where(AuditLog.action == "user.expired", AuditLog.target_id == tid)
    ).scalar_one()
    assert audit.payload["backup_requested"] is True

    # Zweiter Lauf: nichts mehr zu tun.
    assert account_expiry.lock_due()["users_expired"] == 0


def test_lock_due_leaves_other_accounts_alone(client, completed_setup, db, make_teacher):
    yesterday = _today() - timedelta(days=1)
    _, manual = make_teacher(email="hand@example.com")
    _, deleted = make_teacher(email="weg@example.com")
    _, unlimited = make_teacher(email="frei@example.com")
    _, future = make_teacher(email="spaeter@example.com")
    for uid, fields in (
        (manual, {"valid_until": yesterday, "is_active": False}),
        (deleted, {"valid_until": yesterday, "deleted_at": _now()}),
        (future, {"valid_until": _today() + timedelta(days=3)}),
    ):
        user = db.get(User, uid)
        for key, value in fields.items():
            setattr(user, key, value)
    db.commit()

    assert account_expiry.lock_due()["users_expired"] == 0
    db.expire_all()
    for uid in (manual, deleted, unlimited, future):
        assert db.get(User, uid).expired_at is None
    assert db.get(User, unlimited).is_active is True


# --- 5./6. Zugang ---------------------------------------------------------------

LOCKED_API = [
    ("get", "/api/v1/me"),
    ("get", "/api/v1/pages"),
    ("get", "/api/v1/folders"),
    ("get", "/api/v1/tags"),
    ("get", "/api/v1/me/backups"),
    ("post", "/api/v1/me/backups"),
    ("get", "/api/v1/transfers/inbox/count"),
    ("get", "/api/v1/admin/users"),
]


def test_expired_account_reaches_only_the_farewell_page(
    client, completed_setup, db, make_teacher, anon
):
    teacher, tid = make_teacher()
    page = _upload(teacher)
    _expire(db, tid)

    # Bestehende Sitzung: jede Seite führt über "/" zur Abschiedsseite.
    for path in ("/dashboard", "/profil", "/freigaben", "/einstellungen", "/postkorb"):
        r = teacher.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/", path
    r = teacher.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/konto-abgelaufen"
    r = teacher.get("/anmelden", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/konto-abgelaufen"

    r = teacher.get("/konto-abgelaufen")
    assert r.status_code == 200
    assert "Dein Konto ist abgelaufen" in r.text
    purge = account_expiry.purge_at(db, db.get(User, tid))
    assert localtime.fmt_date(purge) in r.text

    for method, path in LOCKED_API:
        assert getattr(teacher, method)(path).status_code == 401, path
    assert teacher.delete(f"/api/v1/pages/{page['id']}").status_code == 401
    assert db.get(Page, page["id"]).deleted_at is None

    # Neue Anmeldung mit Passwort gelingt und landet ebenfalls nur dort.
    r = anon.post("/api/v1/auth/login", json={"email": "anne@example.com", "password": TEACHER_PW})
    assert r.status_code == 200, r.text
    assert anon.get("/konto-abgelaufen").status_code == 200
    assert anon.get("/api/v1/me").status_code == 401
    r = anon.post("/api/v1/auth/login", json={"email": "anne@example.com", "password": "falsch-falsch"})
    assert r.status_code == 401


def test_farewell_routes_closed_for_active_and_manually_locked(
    client, completed_setup, db, make_teacher, anon
):
    teacher, tid = make_teacher()
    _upload(teacher)

    def closed(c):
        r = c.get("/konto-abgelaufen", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
        assert c.get("/api/v1/account-expired/backup").status_code == 401
        assert c.post("/api/v1/account-expired/backup").status_code == 401

    closed(anon)      # ohne Anmeldung
    closed(teacher)   # aktives Konto
    closed(client)    # Admin

    # Von Hand gesperrt, Datum in der Vergangenheit: kein Zugang, keine Anmeldung.
    user = db.get(User, tid)
    user.is_active = False
    user.valid_until = _today() - timedelta(days=5)
    db.commit()
    closed(teacher)
    r = anon.post("/api/v1/auth/login", json={"email": "anne@example.com", "password": TEACHER_PW})
    assert r.status_code == 401


# --- 7. Sicherung ---------------------------------------------------------------


def test_backup_for_expired_account_even_with_backups_disabled(
    client, completed_setup, db, make_teacher
):
    assert settings_repo.get_scalar(db, "backups_enabled") is False
    teacher, tid = make_teacher()
    _upload(teacher, "Mathe")
    _upload(teacher, "Deutsch")
    _expire(db, tid)

    # Der Job baut die Sicherung, obwohl Sicherungen ausgeschaltet sind.
    assert backups.tick()["processed"] == 1
    data = teacher.get("/api/v1/account-expired/backup").json()["data"]
    assert data["status"] == "ready" and data["trigger"] == "expiry" and data["page_count"] == 2
    row = db.execute(select(UserBackup).where(UserBackup.user_id == tid)).scalar_one()
    path = backups.file_path(row)
    assert path.is_file()

    # Nachtlauf: weder „Konto weg“ noch Aufbewahrungsfrist.
    row.expires_at = _now() - timedelta(days=1)
    db.commit()
    counts = backups.cleanup(db)
    db.commit()
    assert counts["backups_user_gone"] == 0 and counts["backups_expired"] == 0
    assert path.is_file()

    user = db.get(User, tid)
    assert account_expiry.backup_fetched(db, user) is False
    r = teacher.get(f"/api/v1/account-expired/backup/{data['uuid']}/download")
    assert r.status_code == 200 and r.content[:2] == b"PK"
    db.expire_all()
    assert account_expiry.backup_fetched(db, db.get(User, tid)) is True
    audit = db.execute(
        select(AuditLog).where(AuditLog.action == "backup.downloaded", AuditLog.actor_user_id == tid)
    ).scalar_one()
    assert audit.payload["via"] == "expired"

    # Neu erstellen geht ebenfalls.
    r = teacher.post("/api/v1/account-expired/backup")
    assert r.status_code == 202, r.text
    assert backups.tick()["processed"] == 1
    # Der Vermerk „heruntergeladen“ bleibt, auch wenn die alte Zeile ersetzt ist.
    db.expire_all()
    assert account_expiry.backup_fetched(db, db.get(User, tid)) is True


def test_disabled_backups_stay_off_for_everyone_else(client, completed_setup, db, make_teacher):
    teacher, tid = make_teacher()
    _upload(teacher)
    db.add(UserBackup(user_id=tid, kind="export", status="pending"))
    db.commit()
    assert backups.tick()["processed"] == 0


def test_expired_account_without_pages_has_nothing_to_back_up(
    client, completed_setup, db, make_teacher
):
    teacher, tid = make_teacher()
    _expire(db, tid)
    assert db.execute(select(UserBackup).where(UserBackup.user_id == tid)).first() is None
    assert "Es gibt nichts zu sichern" in teacher.get("/konto-abgelaufen").text
    assert teacher.post("/api/v1/account-expired/backup").status_code == 422


# --- 8. Mails -------------------------------------------------------------------


def test_notice_mail_once_per_date(client, completed_setup, db, make_teacher, outbox):
    teacher, tid = make_teacher()
    _smtp(db)  # erst danach: mit SMTP ginge die Einladung per Mail statt als Link
    user = db.get(User, tid)
    # Profil-Schalter aus, Ablauf-Erinnerungen aus: Die Mail kommt trotzdem.
    user.notify_expiry = False
    user.valid_until = _today() + timedelta(days=30)
    db.commit()
    assert settings_repo.get_scalar(db, "expiry_reminders_enabled") is False

    assert _mails(db)["notice"] == 0  # noch außerhalb des Vorlaufs (14 Tage)

    _set_until(db, tid, _today() + timedelta(days=10))
    assert _mails(db)["notice"] == 1
    msg = outbox.sent[-1]
    assert list(msg.recipients) == ["anne@example.com"]
    assert "läuft am" in msg.subject
    assert _mails(db)["notice"] == 0  # gleiche Frist: keine zweite Mail

    _set_until(db, tid, _today() + timedelta(days=12))
    assert _mails(db)["notice"] == 1  # verschoben: neue Mail
    assert len(outbox.sent) == 2


def test_no_mail_without_smtp(client, completed_setup, db, make_teacher, outbox):
    _, tid = make_teacher()
    _set_until(db, tid, _today() + timedelta(days=3))
    assert _mails(db) == {"notice": 0, "locked": 0, "reminder": 0, "final": 0, "failed": 0}
    assert outbox.sent == []
    assert db.get(User, tid).expiry_warned_for is None


def test_reminders_after_lock_until_download(client, completed_setup, db, make_teacher, outbox):
    teacher, tid = make_teacher()
    _smtp(db)
    _upload(teacher)
    _expire(db, tid)
    backups.tick()
    start = db.get(User, tid).expired_at

    def at(days):
        return start + timedelta(days=days, hours=1)

    assert _mails(db, at(0))["locked"] == 1
    assert "ist abgelaufen" in outbox.sent[-1].subject
    assert _mails(db, at(1)) == {"notice": 0, "locked": 0, "reminder": 0, "final": 0, "failed": 0}
    assert _mails(db, at(29))["reminder"] == 0
    assert _mails(db, at(30))["reminder"] == 1
    assert _mails(db, at(45))["reminder"] == 0
    assert _mails(db, at(60))["reminder"] == 1
    assert _mails(db, at(80))["final"] == 0   # noch nicht 7 Tage vor der Löschung
    assert _mails(db, at(84))["final"] == 1
    assert "Letzte Erinnerung" in outbox.sent[-1].subject
    assert _mails(db, at(89)) == {"notice": 0, "locked": 0, "reminder": 0, "final": 0, "failed": 0}
    assert len(outbox.sent) == 4


def test_no_reminder_after_download_without_pages_or_without_email(
    client, completed_setup, db, make_teacher, outbox
):
    fetched, fetched_id = make_teacher(email="geladen@example.com")
    _upload(fetched)
    empty, empty_id = make_teacher(email="leer@example.com")
    nomail, nomail_id = make_teacher(email="ohne@example.com")
    _upload(nomail)
    _smtp(db)
    for uid in (fetched_id, empty_id, nomail_id):
        _set_until(db, uid, _today() - timedelta(days=1))
    account_expiry.lock_due()
    db.expire_all()
    backups.tick()
    backups.tick()
    db.get(User, nomail_id).email = None
    db.commit()

    data = fetched.get("/api/v1/account-expired/backup").json()["data"]
    assert fetched.get(f"/api/v1/account-expired/backup/{data['uuid']}/download").status_code == 200

    result = _mails(db, _now() + timedelta(hours=1))
    assert result["locked"] == 0 and outbox.sent == []


# --- 9. Löschung ----------------------------------------------------------------


def test_purge_due_after_the_period_only(client, completed_setup, db, make_teacher):
    old, old_id = make_teacher(email="alt@example.com")
    page = _upload(old)
    young, young_id = make_teacher(email="jung@example.com")
    _upload(young)
    for uid in (old_id, young_id):
        _set_until(db, uid, _today() - timedelta(days=1))
    account_expiry.lock_due()
    backups.tick()
    backups.tick()
    db.expire_all()
    backup_path = backups.file_path(
        db.execute(select(UserBackup).where(UserBackup.user_id == old_id)).scalar_one()
    )
    assert backup_path.is_file()
    db.get(User, old_id).expired_at = _now() - timedelta(days=91)
    db.get(User, young_id).expired_at = _now() - timedelta(days=89)
    db.commit()

    result = account_expiry.purge_due()
    assert result["expired_users_purged"] == 1 and result["expired_users_purge_failed"] == 0
    db.expire_all()
    assert db.get(User, old_id) is None
    assert db.get(Page, page["id"]) is None
    assert not backup_path.exists()
    assert db.get(User, young_id) is not None
    audit = db.execute(
        select(AuditLog).where(AuditLog.action == "user.purged", AuditLog.target_id == old_id)
    ).scalar_one()
    assert audit.payload["trigger"] == "expired"


def test_run_cleanup_locks_and_reports(client, completed_setup, db, make_teacher):
    from app.services.cleanup import run_cleanup

    _, tid = make_teacher()
    _set_until(db, tid, _today() - timedelta(days=1))
    counts = run_cleanup()
    assert counts["users_expired"] == 1
    assert counts["expired_users_purged"] == 0
    db.expire_all()
    assert db.get(User, tid).expired_at is not None


# --- 10. Benutzerverwaltung ------------------------------------------------------


def test_admin_sets_changes_and_clears_date(client, completed_setup, db, make_teacher):
    _, tid = make_teacher()
    until = (_today() + timedelta(days=60)).isoformat()
    r = _put_user(client, tid, valid_until=until)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["valid_until"] == until

    past = (_today() - timedelta(days=1)).isoformat()
    r = _put_user(client, tid, valid_until=past)
    assert r.status_code == 422 and r.json()["error"]["field"] == "valid_until"
    r = _put_user(client, tid, valid_until=until, valid_until_clear=True)
    assert r.status_code == 422

    r = _put_user(client, tid, valid_until_clear=True)
    assert r.status_code == 200 and r.json()["data"]["valid_until"] is None
    actions = db.execute(
        select(AuditLog.action).where(AuditLog.target_id == tid, AuditLog.action == "user.expiry.changed")
    ).all()
    assert len(actions) == 2


def test_new_date_brings_expired_account_back(client, completed_setup, db, make_teacher):
    teacher, tid = make_teacher()
    _upload(teacher)
    _expire(db, tid)

    listed = client.get("/api/v1/admin/users?status=expired").json()["data"]
    assert [u["id"] for u in listed] == [tid]
    assert listed[0]["expired_at"] and listed[0]["expiry_purge_at"]
    assert tid not in [u["id"] for u in client.get("/api/v1/admin/users?status=inactive").json()["data"]]

    # Nur „aktivieren“ reicht nicht — das Datum läge weiter in der Vergangenheit.
    r = _put_user(client, tid, is_active=True)
    assert r.status_code == 409 and r.json()["error"]["code"] == "ACCOUNT_EXPIRED"

    until = (_today() + timedelta(days=30)).isoformat()
    r = _put_user(client, tid, valid_until=until)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["is_active"] is True and data["expired_at"] is None
    assert teacher.get("/dashboard", follow_redirects=False).status_code == 200
    r = teacher.get("/konto-abgelaufen", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert client.get("/api/v1/admin/users?status=expired").json()["data"] == []


def test_clearing_the_date_also_brings_account_back(client, completed_setup, db, make_teacher):
    _, tid = make_teacher()
    _expire(db, tid)
    r = _put_user(client, tid, valid_until_clear=True)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["is_active"] is True
    assert r.json()["data"]["valid_until"] is None


def test_superadmin_never_gets_a_date(client, completed_setup, db):
    admin = db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()
    assert admin.role == "superadmin"
    until = (_today() + timedelta(days=30)).isoformat()
    r = _put_user(client, admin.id, valid_until=until)
    assert r.status_code == 409 and r.json()["error"]["code"] == "EXPIRY_NOT_ALLOWED"
    # Selbst mit einem Datum in der Datenbank sperrt der Nachtlauf sie nicht.
    admin.valid_until = _today() - timedelta(days=3)
    db.commit()
    assert account_expiry.lock_due()["users_expired"] == 0


# --- 11. Banner und Profil -------------------------------------------------------


def test_banner_only_inside_notice_window(client, completed_setup, db, make_teacher):
    teacher, tid = make_teacher()
    marker = 'data-hs="account-expiry-banner"'
    assert marker not in teacher.get("/dashboard").text

    _set_until(db, tid, _today() + timedelta(days=40))
    assert marker not in teacher.get("/dashboard").text
    profile = teacher.get("/profil").text
    assert "Konto gültig bis" in profile
    assert (_today() + timedelta(days=40)).strftime("%d.%m.%Y") in profile

    until = _today() + timedelta(days=5)
    _set_until(db, tid, until)
    settings_repo.set_value(db, "account_expiry_note", "Alternativen: <b>Beispiel</b>\nZweite Zeile")
    db.commit()
    html = teacher.get("/dashboard").text
    assert marker in html
    assert f"Dein Konto läuft am {until.strftime('%d.%m.%Y')} ab" in html
    assert "in 5 Tagen" in html
    # Sicherungen sind auf der Instanz aus: kein Link ins Profil, der ins Leere führt.
    assert "Jetzt Sicherung erstellen" not in html
    settings_repo.set_value(db, "backups_enabled", True)
    db.commit()
    assert "Jetzt Sicherung erstellen" in teacher.get("/dashboard").text
    # Zusatztext ist reiner Text: HTML wird maskiert.
    assert "Alternativen: &lt;b&gt;Beispiel&lt;/b&gt;" in html
    assert "<b>Beispiel</b>" not in html
    # Der Admin selbst sieht kein Banner.
    assert marker not in client.get("/dashboard").text


# --- 12. Einstellungen ------------------------------------------------------------


def test_settings_roundtrip_and_limits(client, completed_setup):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["account_expiry_notice_days"] == 14
    assert data["account_expiry_purge_days"] == 90
    assert data["account_expiry_note"] == ""

    r = client.put("/api/v1/admin/settings", json={
        "account_expiry_notice_days": 21,
        "account_expiry_purge_days": 120,
        "account_expiry_note": "  Schau dir Alternativen an.  ",
    })
    assert r.status_code == 204, r.text
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["account_expiry_notice_days"] == 21
    assert data["account_expiry_purge_days"] == 120
    assert data["account_expiry_note"] == "Schau dir Alternativen an."

    for field, bad in (
        ("account_expiry_notice_days", 0), ("account_expiry_notice_days", 61),
        ("account_expiry_purge_days", 13), ("account_expiry_purge_days", 366),
        ("account_expiry_note", "x" * 1001),
    ):
        r = client.put("/api/v1/admin/settings", json={field: bad})
        assert r.status_code == 422 and r.json()["error"]["field"] == field, (field, bad)

    # Leerer Text löscht den Zusatztext wieder.
    assert client.put("/api/v1/admin/settings", json={"account_expiry_note": ""}).status_code == 204
    assert client.get("/api/v1/admin/settings").json()["data"]["account_expiry_note"] == ""


def test_admin_pages_show_the_new_fields(client, completed_setup):
    client.put("/api/v1/admin/settings", json={"signup_codes_enabled": True})
    assert 'data-hs="account-expiry-card"' in client.get("/admin/settings").text
    assert "Konten gültig bis" in client.get("/admin/einladungen").text
    users = client.get("/admin/users").text
    assert 'data-hs="edit-valid-until"' in users and 'value="expired"' in users
