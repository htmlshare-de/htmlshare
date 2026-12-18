"""Sicherung je Konto, Etappe 4: automatische Sicherung, Mail und Download-Link.

Job ``autobackup``
(fällig, nicht fällig, Schalter, ohne Adresse, offene Sicherung,
Intervallgrenze), Mail „Sicherung bereit“ mit Profil-Link bzw. Token-Link,
Token einmal und 24 Stunden gültig, rote Markierung, Admin-Validierung,
Profil-Schalter, Migration 0027, keine Tokens im Audit.

Jobs laufen direkt (der Scheduler ist in Tests aus); ``mail.FastMail`` ist
durch einen sammelnden Fake ersetzt, es geht nie eine echte Mail raus.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import zipfile
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.models import AuditLog, User, UserBackup
from app.services import localtime
from app.services import backups, mail
from app.services import settings as settings_repo

ADMIN_EMAIL = "admin@example.com"
SHARE = "https://share.example.org"
TOKEN_SENTENCE = (
    "Der Link gilt aus Sicherheitsgründen nur 24 Stunden (bis "
)
TOKEN_SENTENCE_END = (
    "und nur für einen Download. Danach findest du die Sicherung weiterhin "
    "im Profil nach der Anmeldung."
)


# --- Hilfen -------------------------------------------------------------------


@pytest.fixture
def outbox(monkeypatch):
    """Fängt jede Mail ab; Adressen in ``fail`` lassen den Versand scheitern."""
    box = SimpleNamespace(sent=[], fail=set())

    class _FakeFastMail:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            if set(message.recipients) & box.fail:
                raise RuntimeError("SMTP kaputt")
            box.sent.append(message)

    monkeypatch.setattr(mail, "FastMail", _FakeFastMail)
    return box


def _now():
    return datetime.now(timezone.utc)


def _configure(
    db, *, backups_on=True, auto=True, interval=30, ready_mail=True, link=False, smtp=True
):
    if smtp:
        settings_repo.set_value(db, "mail_host", "smtp.example.com")
        settings_repo.set_value(db, "mail_port", 25)
        settings_repo.set_value(db, "mail_from", "noreply@example.com")
        settings_repo.set_value(db, "mail_security", "none")
    settings_repo.set_value(db, "backups_enabled", backups_on)
    settings_repo.set_value(db, "autobackup_enabled", auto)
    settings_repo.set_value(db, "autobackup_interval_days", interval)
    settings_repo.set_value(db, "backup_reminders_enabled", ready_mail)
    settings_repo.set_value(db, "backup_mail_download_link", link)
    db.commit()


def _admin(db) -> User:
    db.expire_all()
    return db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()


def _set_mode(db, mode="create"):
    user = _admin(db)
    user.backup_mode = mode
    db.commit()
    return user


def _upload(client, title="Mathe-AB"):
    files = {"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")}
    r = client.post("/api/v1/pages", files=files, data={"title": title, "is_public": "true"})
    assert r.status_code == 201, r.text


def _rows(db) -> list[UserBackup]:
    db.expire_all()
    return list(
        db.execute(
            select(UserBackup).where(UserBackup.kind == "export").order_by(UserBackup.id)
        ).scalars()
    )


def _actions(db) -> list[str]:
    db.expire_all()
    return [a.action for a in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars()]


def _text(message) -> str:
    return message.body if message.subtype.value == "plain" else ""


def _scheduled_ready(db) -> UserBackup:
    """Job anlegen lassen, bauen (der Tick schickt dabei die Mail)."""
    assert backups.run_autobackup()["scheduled"] == 1
    assert backups.tick()["processed"] >= 1
    row = _rows(db)[-1]
    assert (row.status, row.trigger) == ("ready", "scheduled")
    return row


def _token_from(message) -> str:
    match = re.search(r"https://share\.example\.org/b/([A-Za-z0-9_-]+)", _text(message))
    assert match, _text(message)
    return match.group(1)


@pytest.fixture
def anon():
    """Client ohne Anmeldung — so öffnet jemand den Link aus der Mail."""
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as c:
        yield c


# --- Job: fällig / nicht fällig -----------------------------------------------


def test_job_creates_exactly_one_scheduled_backup(client, completed_setup, db, outbox):
    _configure(db)
    _upload(client)
    _set_mode(db)

    result = backups.run_autobackup()
    assert result["scheduled"] == 1
    rows = _rows(db)
    assert len(rows) == 1
    assert (rows[0].status, rows[0].trigger) == ("pending", "scheduled")
    assert "backup.scheduled" in _actions(db)
    assert "backup.requested" not in _actions(db)

    # Zweiter Lauf: offene Sicherung → nichts Neues.
    assert backups.run_autobackup()["scheduled"] == 0
    assert len(_rows(db)) == 1


@pytest.mark.parametrize(
    "case", ["backups_off", "auto_off", "mode_off", "no_email", "empty_account"]
)
def test_job_does_nothing(client, completed_setup, db, outbox, case):
    _configure(
        db,
        backups_on=case != "backups_off",
        auto=case != "auto_off",
    )
    if case != "empty_account":
        _upload(client)
    user = _set_mode(db, "off" if case == "mode_off" else "create")
    if case == "no_email":
        user.email = None
        db.commit()

    result = backups.run_autobackup()
    assert result["scheduled"] == 0
    assert _rows(db) == []
    if case == "empty_account":
        assert result["skipped_empty"] == 1


def test_job_skips_when_backup_open(client, completed_setup, db, outbox):
    _configure(db)
    _upload(client)
    _set_mode(db)
    assert client.post("/api/v1/me/backups").status_code == 202  # manuell, offen

    assert backups.run_autobackup()["scheduled"] == 0
    rows = _rows(db)
    assert [(r.trigger, r.status) for r in rows] == [("manual", "pending")]


def test_interval_boundary(client, completed_setup, db, outbox):
    _configure(db, interval=30)
    _upload(client)
    _set_mode(db)
    # Eine fertige (manuelle) Sicherung zählt als letzte Sicherung.
    assert client.post("/api/v1/me/backups").status_code == 202
    backups.tick()
    row = _rows(db)[0]
    assert row.status == "ready"
    now = _now()

    row.ready_at = now - timedelta(days=30) + timedelta(minutes=1)
    db.commit()
    assert backups.run_autobackup(now)["scheduled"] == 0

    row = _rows(db)[0]
    row.ready_at = now - timedelta(days=30) - timedelta(minutes=1)
    db.commit()
    assert backups.run_autobackup(now)["scheduled"] == 1
    assert [r.trigger for r in _rows(db)] == ["manual", "scheduled"]


def test_scheduled_does_not_count_toward_manual_limit(client, completed_setup, db, outbox):
    _configure(db, ready_mail=False)
    settings_repo.set_value(db, "backup_max_per_day", 1)
    db.commit()
    _upload(client)
    _set_mode(db)
    _scheduled_ready(db)
    # Die automatische zählt nicht: Eine manuelle geht noch.
    assert client.post("/api/v1/me/backups").status_code == 202


# --- Mail „Sicherung bereit“ ---------------------------------------------------


def test_ready_mail_with_profile_link_only(client, completed_setup, db, outbox):
    _configure(db, link=False)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)

    assert len(outbox.sent) == 1
    msg = outbox.sent[0]
    assert [str(r).lower() for r in msg.recipients] == [ADMIN_EMAIL]
    body = _text(msg)
    assert f"{SHARE}/profil#sicherung" in body
    assert "/b/" not in body and "/b/" not in msg.alternative_body
    assert "24 Stunden" not in body
    assert row.download_token_hash is None
    assert _admin(db).backup_last_notified_at is not None
    assert "backup.ready_mail_sent" in _actions(db)

    # Kein zweites Mal: weder Tick noch Morgenlauf.
    backups.tick()
    assert backups.run_autobackup()["mailed"] == 0
    assert len(outbox.sent) == 1


def test_no_mail_when_ready_mail_off_or_manual(client, completed_setup, db, outbox):
    _configure(db, ready_mail=False)
    _upload(client)
    _set_mode(db)
    _scheduled_ready(db)
    assert outbox.sent == []

    # Manuelle Sicherung: nie eine Mail, auch wenn sie an ist.
    settings_repo.set_value(db, "backup_reminders_enabled", True)
    db.commit()
    assert client.post("/api/v1/me/backups").status_code == 202
    backups.tick()
    assert outbox.sent == []


def test_ready_mail_with_token_link(client, completed_setup, db, outbox):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)

    assert len(outbox.sent) == 1
    msg = outbox.sent[0]
    body = _text(msg)
    assert f"{SHARE}/profil#sicherung" in body
    token = _token_from(msg)
    assert len(token) >= 40
    assert TOKEN_SENTENCE in body and TOKEN_SENTENCE_END in body
    assert TOKEN_SENTENCE in msg.alternative_body
    assert f"/b/{token}" in msg.alternative_body
    # Nur der Hash liegt an der Sicherung, 24 Stunden gültig.
    assert row.download_token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert token not in row.download_token_hash
    left = row.download_token_expires_at - _now()
    assert timedelta(hours=23, minutes=58) < left <= timedelta(hours=24)
    # Uhrzeit des Ablaufs in der Mail.
    until = localtime.fmt_datetime(row.download_token_expires_at)
    assert f"(bis {until})" in body


def test_mail_failure_is_retried_next_morning(client, completed_setup, db, outbox):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    outbox.fail.add(ADMIN_EMAIL)
    row = _scheduled_ready(db)
    assert outbox.sent == []
    assert row.download_token_hash is None
    assert _admin(db).backup_last_notified_at is None

    outbox.fail.clear()
    result = backups.run_autobackup()
    assert result["mailed"] == 1
    assert len(outbox.sent) == 1
    assert _rows(db)[-1].download_token_hash is not None


# --- Download per Token ---------------------------------------------------------


def test_token_valid_once(client, completed_setup, db, outbox, anon):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)
    token = _token_from(outbox.sent[0])

    r = anon.get(f"/b/{token}")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert any(n.endswith("account.json") for n in zf.namelist())

    db.expire_all()
    row = db.get(UserBackup, row.id)
    assert row.downloaded_at is not None
    assert row.download_token_hash is None
    downloads = db.execute(
        select(AuditLog).where(AuditLog.action == "backup.downloaded")
    ).scalars().all()
    assert [a.payload.get("via") for a in downloads] == ["token"]

    again = anon.get(f"/b/{token}")
    assert again.status_code == 410
    assert "Link abgelaufen oder bereits benutzt" in again.text
    assert again.headers["cache-control"] == "no-store"


def test_token_expires_after_24_hours(client, completed_setup, db, outbox, anon, monkeypatch):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)
    token = _token_from(outbox.sent[0])

    later = _now() + timedelta(hours=24, seconds=5)
    monkeypatch.setattr(backups, "_now", lambda: later)
    r = anon.get(f"/b/{token}")
    assert r.status_code == 410
    assert "Link abgelaufen oder bereits benutzt" in r.text
    db.expire_all()
    row = db.get(UserBackup, row.id)
    assert row.downloaded_at is None
    assert row.download_token_hash is None  # beim Versuch weggeräumt


def test_token_dead_after_profile_download_or_option_off(
    client, completed_setup, db, outbox, anon
):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)
    token = _token_from(outbox.sent[0])

    # Option aus → verschickte Links gelten nicht mehr.
    settings_repo.set_value(db, "backup_mail_download_link", False)
    db.commit()
    assert anon.get(f"/b/{token}").status_code == 410
    settings_repo.set_value(db, "backup_mail_download_link", True)
    db.commit()

    # Download im Profil macht den Link überflüssig.
    db.expire_all()
    row = db.get(UserBackup, row.id)
    assert row.download_token_hash is not None  # bei ausgeschalteter Option nicht verbraucht
    assert client.get(f"/api/v1/me/backups/{row.uuid}/download").status_code == 200
    db.expire_all()
    assert db.get(UserBackup, row.id).download_token_hash is None
    assert anon.get(f"/b/{token}").status_code == 410


def test_unknown_token_gets_same_answer(client, completed_setup, db, outbox, anon):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    _scheduled_ready(db)
    token = _token_from(outbox.sent[0])
    assert anon.get(f"/b/{token}").status_code == 200
    used = anon.get(f"/b/{token}")

    for probe in ("A" * 43, "kurz", "x" * 200, token[:-1] + ("A" if token[-1] != "A" else "B")):
        r = anon.get(f"/b/{probe}")
        assert r.status_code == used.status_code == 410
        assert r.text == used.text


def test_token_route_not_on_pages_host(pages_client, completed_setup):
    r = pages_client.get("/b/" + "A" * 43)
    assert r.status_code == 404


# --- Rote Markierung -----------------------------------------------------------


def _marker(client) -> tuple[bool, bool, bool]:
    dash = client.get("/dashboard").text
    profil = client.get("/profil").text
    return (
        'data-hs="nav-backup-dot"' in dash,
        'data-hs="nav-backup-pickup"' in dash,
        'data-hs="backup-pickup"' in profil,
    )


def test_red_marker_until_token_download(client, completed_setup, db, outbox, anon):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    assert _marker(client) == (False, False, False)
    _scheduled_ready(db)
    assert _marker(client) == (True, True, True)
    profil = client.get("/profil").text
    assert "Neue Sicherung bereit — noch nicht heruntergeladen" in profil
    assert "Sicherung abholen" in client.get("/dashboard").text

    assert anon.get(f"/b/{_token_from(outbox.sent[0])}").status_code == 200
    assert _marker(client) == (False, False, False)


@pytest.mark.parametrize("case", ["mode_off", "auto_off", "backups_off", "downloaded"])
def test_red_marker_absent(client, completed_setup, db, outbox, case):
    _configure(db, ready_mail=False)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)
    assert _marker(client) == (True, True, True)

    if case == "mode_off":
        _set_mode(db, "off")
    elif case == "auto_off":
        settings_repo.set_value(db, "autobackup_enabled", False)
        db.commit()
    elif case == "backups_off":
        settings_repo.set_value(db, "backups_enabled", False)
        db.commit()
    else:
        assert client.get(f"/api/v1/me/backups/{row.uuid}/download").status_code == 200
    dot, entry, pickup = _marker(client)
    assert not dot and not entry and not pickup


# --- Admin ----------------------------------------------------------------------


def test_admin_settings_defaults_and_validation(client, completed_setup, db):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["autobackup_enabled"] is False
    assert data["autobackup_interval_days"] == 30
    assert data["backup_mail_download_link"] is False
    assert data["backup_reminders_enabled"] is False

    for bad in (0, 366):
        r = client.put("/api/v1/admin/settings", json={"autobackup_interval_days": bad})
        assert r.status_code == 422, r.text
        assert r.json()["error"]["field"] == "autobackup_interval_days"

    r = client.put("/api/v1/admin/settings", json={
        "autobackup_enabled": True, "autobackup_interval_days": 365,
        "backup_mail_download_link": True,
    })
    assert r.status_code == 204, r.text
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert (data["autobackup_enabled"], data["autobackup_interval_days"]) == (True, 365)
    assert data["backup_mail_download_link"] is True

    html = client.get("/admin/system").text
    assert 'id="autobackupOn"' in html and 'id="backupMailLink"' in html
    assert "24&nbsp;Stunden ab Versand" in html


# --- Profil ---------------------------------------------------------------------


def test_profile_switch_hidden_when_autobackup_disabled(client, completed_setup, db):
    _configure(db, auto=False)
    assert 'id="autobackupSwitch"' not in client.get("/profil").text
    r = client.post("/api/v1/me/notifications", data={"backup_mode": "create"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "AUTOBACKUP_DISABLED"
    assert _admin(db).backup_mode == "off"
    # Ausschalten geht immer.
    assert client.post("/api/v1/me/notifications", data={"backup_mode": "off"}).status_code == 204


def test_profile_switch_saves_mode(client, completed_setup, db):
    _configure(db, interval=14)
    html = client.get("/profil").text
    assert 'id="autobackupSwitch"' in html
    assert "Alle 14&nbsp;Tage" in html

    r = client.post("/api/v1/me/notifications", data={"backup_mode": "create"})
    assert r.status_code == 204, r.text
    assert _admin(db).backup_mode == "create"
    assert "backup.auto_enabled" in _actions(db)
    assert "beim nächsten Lauf am Morgen" in client.get("/profil").text

    assert client.post("/api/v1/me/notifications", data={"backup_mode": "remind"}).status_code == 422
    assert client.post("/api/v1/me/notifications", data={"backup_mode": "off"}).status_code == 204
    assert _admin(db).backup_mode == "off"


def test_profile_shows_next_due_date(client, completed_setup, db, outbox):
    _configure(db, ready_mail=False, interval=30)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)
    due = localtime.fmt_date(row.ready_at + timedelta(days=30))
    assert f"Nächste automatische Sicherung am {due}" in client.get("/profil").text


def test_import_maps_legacy_remind_to_off():
    from app.services.backup_import import AccountProfile

    assert AccountProfile(backup_mode="remind").backup_mode == "off"
    assert AccountProfile(backup_mode="create").backup_mode == "create"


# --- Audit ----------------------------------------------------------------------


def test_no_token_in_audit(client, completed_setup, db, outbox, anon):
    _configure(db, link=True)
    _upload(client)
    _set_mode(db)
    row = _scheduled_ready(db)
    token = _token_from(outbox.sent[0])
    digest = row.download_token_hash
    assert anon.get(f"/b/{token}").status_code == 200

    db.expire_all()
    entries = db.execute(select(AuditLog)).scalars().all()
    dumped = json.dumps([e.payload for e in entries], default=str)
    assert token not in dumped and digest not in dumped
    sent = [e for e in entries if e.action == "backup.ready_mail_sent"]
    assert len(sent) == 1 and sent[0].payload == {"trigger": "scheduled", "download_link": True}


# --- Migration ------------------------------------------------------------------


def test_migration_0027_down_and_up(completed_setup, db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    def mode():
        with engine.connect() as conn:
            return conn.execute(
                text("SELECT backup_mode FROM users WHERE email = :e"), {"e": ADMIN_EMAIL}
            ).scalar_one()

    db.close()
    token_cols = {"download_token_hash", "download_token_expires_at"}
    assert token_cols <= columns("user_backups")
    assert mode() == "off"
    command.downgrade(cfg, "0026")
    try:
        assert not token_cols & columns("user_backups")
        assert mode() == "remind"
    finally:
        command.upgrade(cfg, "head")
    assert token_cols <= columns("user_backups")
    assert mode() == "off"
    indexes = {i["name"] for i in inspect(engine).get_indexes("user_backups")}
    assert {"uq_user_backups_download_token_hash", "ix_user_backups_unfetched"} <= indexes
