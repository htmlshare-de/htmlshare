"""Erinnerungsmail vor dem Ablauf (services/reminders.py, Migration 0022).

Der Job läuft per ``asyncio.run()``; ``mail.FastMail`` ist durch einen
sammelnden Fake ersetzt, es geht nie eine echte Mail raus.
"""
from __future__ import annotations

import asyncio
import io
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from app.models import ApiToken, Folder, FolderShare, Page, PageShare, User
from app.services import mail, reminders
from app.services import settings as settings_repo

ADMIN_EMAIL = "admin@example.com"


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


def _configure(db, *, enabled=True, smtp=True, days=7):
    if smtp:
        settings_repo.set_value(db, "mail_host", "smtp.example.com")
        settings_repo.set_value(db, "mail_port", 25)
        settings_repo.set_value(db, "mail_from", "noreply@example.com")
        settings_repo.set_value(db, "mail_security", "none")
    settings_repo.set_value(db, "expiry_reminders_enabled", enabled)
    settings_repo.set_value(db, "expiry_reminder_days", days)
    db.commit()


def _run():
    return asyncio.run(reminders.run_expiry_reminders())


def _now():
    return datetime.now(timezone.utc)


def _admin(db) -> User:
    return db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()


def _page_share(client, db, *, title="Mathe-AB", days=3, created_days_ago=300) -> PageShare:
    """Seite hochladen; ihre Standard-Freigabe läuft in ``days`` Tagen ab."""
    files = {"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")}
    r = client.post("/api/v1/pages", files=files, data={"title": title, "is_public": "true"})
    assert r.status_code == 201, r.text
    page_id = r.json()["data"]["id"]
    share = db.execute(select(PageShare).where(PageShare.page_id == page_id)).scalar_one()
    share.created_at = _now() - timedelta(days=created_days_ago)
    share.expires_at = None if days is None else _now() + timedelta(days=days)
    db.commit()
    return share


def _folder_share(client, db, *, name="Klasse 8a", days=4) -> FolderShare:
    folder = client.post("/api/v1/folders", json={"name": name}).json()["data"]
    r = client.post(
        f"/api/v1/folders/{folder['id']}/shares",
        json={"name": "Klassen-Link", "is_public": True},
    )
    assert r.status_code in (200, 201), r.text
    share = db.get(FolderShare, r.json()["data"]["id"])
    share.created_at = _now() - timedelta(days=300)
    share.expires_at = _now() + timedelta(days=days)
    db.commit()
    return share


def _token(db, user_id, *, name="CI-Pipeline", days=5, created_days_ago=300, **extra):
    token = ApiToken(
        user_id=user_id,
        name=name,
        token_hash=f"{name}-{user_id}".ljust(64, "x"),
        prefix="sk_test",
        scopes=["pages:read"],
        expires_at=_now() + timedelta(days=days),
        created_at=_now() - timedelta(days=created_days_ago),
        **extra,
    )
    db.add(token)
    db.commit()
    return token


def _user(db, email, **fields) -> User:
    user = User(
        email=email,
        first_name=fields.pop("first_name", "Bert"),
        last_name="Beispiel",
        role="teacher",
        is_active=fields.pop("is_active", True),
        **fields,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _text_part(message) -> str:
    return message.body if message.subtype.value == "plain" else ""


# --- 1. Schalter und SMTP -------------------------------------------------------


@pytest.mark.parametrize(("enabled", "smtp"), [(False, True), (True, False)])
def test_nothing_sent_when_disabled_or_no_smtp(client, completed_setup, db, outbox, enabled, smtp):
    share = _page_share(client, db)
    _configure(db, enabled=enabled, smtp=smtp)

    result = _run()

    assert outbox.sent == []
    assert result["users_mailed"] == 0
    db.expire_all()
    assert db.get(PageShare, share.id).reminder_sent_for is None


def test_default_is_off(client, completed_setup, db, outbox):
    _page_share(client, db)
    _configure(db, enabled=False)
    settings_repo.delete(db, "expiry_reminders_enabled")
    db.commit()
    assert reminders.is_enabled(db) is False
    assert reminders.lead_days(db) == 7
    _run()
    assert outbox.sent == []


# --- 2./3. Eine Sammelmail, kein zweites Mal -------------------------------------


def test_one_mail_with_all_items_then_nothing(client, completed_setup, db, outbox):
    page = _page_share(client, db, title="Bruchrechnen & Co", days=3)
    folder = _folder_share(client, db, days=4)
    token = _token(db, _admin(db).id, days=5)
    _configure(db)

    result = _run()

    assert result == {"users_mailed": 1, "items": 3, "failed": 0, "skipped_no_email": 0}
    assert len(outbox.sent) == 1
    msg = outbox.sent[0]
    assert msg.recipients == [ADMIN_EMAIL]
    assert msg.subject == "Bald abgelaufen: 2 Freigaben und 1 API-Token in HTMLShare"
    body = _text_part(msg)
    assert "Hallo Anna," in body
    # Text-Teil wird nicht HTML-escaped, der HTML-Teil schon.
    assert "Bruchrechnen & Co" in body
    assert "Bruchrechnen &amp; Co" in msg.alternative_body
    assert f"https://share.example.org/freigaben?markiert=page-{page.id}" in body
    assert f"https://share.example.org/freigaben?markiert=folder-{folder.id}" in body
    assert "CI-Pipeline" in body
    assert "https://share.example.org/einstellungen" in body
    assert "https://share.example.org/profil" in body
    assert "noch 3 Tage" in body

    db.expire_all()
    for model, row in ((PageShare, page), (FolderShare, folder), (ApiToken, token)):
        fresh = db.get(model, row.id)
        assert fresh.reminder_sent_for == fresh.expires_at

    assert _run()["users_mailed"] == 0
    assert len(outbox.sent) == 1


def test_only_tokens_subject(client, completed_setup, db, outbox):
    _token(db, _admin(db).id, name="Deploy", days=2)
    _configure(db)
    _run()
    assert outbox.sent[0].subject == "Bald abgelaufen: 1 API-Token in HTMLShare"
    assert "Freigaben:" not in _text_part(outbox.sent[0])


# --- 4. Verlängert per PUT → genau eine neue Mail ---------------------------------


def test_extended_expiry_reminds_again_once(client, completed_setup, db, outbox):
    share = _page_share(client, db, days=2)
    _configure(db)
    _run()
    assert len(outbox.sent) == 1

    new_expiry = _now() + timedelta(days=6)
    r = client.put(f"/api/v1/page-shares/{share.id}", json={"expires_at": new_expiry.isoformat()})
    assert r.status_code == 200, r.text

    _run()
    assert len(outbox.sent) == 2
    _run()
    assert len(outbox.sent) == 2


def test_extended_beyond_lead_gets_no_mail(client, completed_setup, db, outbox):
    share = _page_share(client, db, days=2)
    _configure(db)
    _run()
    r = client.put(
        f"/api/v1/page-shares/{share.id}",
        json={"expires_at": (_now() + timedelta(days=365)).isoformat()},
    )
    assert r.status_code == 200, r.text
    _run()
    assert len(outbox.sent) == 1


# --- 5. Ausgeschlossene Einträge ------------------------------------------------


def test_excluded_items(client, completed_setup, db, outbox):
    admin_id = _admin(db).id
    _page_share(client, db, title="Fern", days=30)
    _page_share(client, db, title="Schon abgelaufen", days=-1)
    _page_share(client, db, title="Unbegrenzt", days=None)
    private = _page_share(client, db, title="Privat", days=3)
    private.is_public = False
    gone = _page_share(client, db, title="Freigabe geloescht", days=3)
    gone.deleted_at = _now()
    page_gone = _page_share(client, db, title="Seite geloescht", days=3)
    db.get(Page, page_gone.page_id).deleted_at = _now()
    # Absichtlich kurz: 5 Tage Laufzeit bei 7 Tagen Vorlauf.
    _page_share(client, db, title="Kurz", days=3, created_days_ago=2)
    db.commit()
    _token(db, admin_id, name="Widerrufen", days=3, revoked_at=_now())
    _token(db, admin_id, name="KurzToken", days=3, created_days_ago=1)
    folder = _folder_share(client, db, days=3)
    db.get(Folder, folder.folder_id).deleted_at = _now()
    db.commit()
    _configure(db)

    result = _run()

    assert outbox.sent == []
    assert result["items"] == 0


def test_tokens_skipped_while_api_tokens_disabled(client, completed_setup, db, outbox):
    _page_share(client, db, title="Seite", days=3)
    token = _token(db, _admin(db).id, name="CI-Pipeline", days=3)
    _configure(db)
    settings_repo.set_value(db, "api_tokens_enabled", False)
    db.commit()

    result = _run()

    assert result["items"] == 1
    assert "CI-Pipeline" not in _text_part(outbox.sent[0])
    assert outbox.sent[0].subject == "Bald abgelaufen: 1 Freigabe in HTMLShare"
    db.expire_all()
    assert db.get(ApiToken, token.id).reminder_sent_for is None


def test_lead_days_setting_is_used(client, completed_setup, db, outbox):
    _page_share(client, db, days=10)
    _configure(db, days=7)
    _run()
    assert outbox.sent == []
    _configure(db, days=14)
    _run()
    assert len(outbox.sent) == 1


# --- 6. Ausgeschlossene Personen -------------------------------------------------


def test_excluded_users(client, completed_setup, db, outbox):
    opted_out = _user(db, "optout@example.com", notify_expiry=False)
    no_mail = _user(db, None, first_name="Ohne")
    inactive = _user(db, "inaktiv@example.com", is_active=False)
    deleted = _user(db, "geloescht@example.com", deleted_at=_now())
    for u in (opted_out, no_mail, inactive, deleted):
        _token(db, u.id, name=f"T{u.id}", days=3)
    _configure(db)

    result = _run()

    assert outbox.sent == []
    assert result["skipped_no_email"] == 1
    assert result["users_mailed"] == 0


# --- 7. Fehler bei einer Person --------------------------------------------------


def test_failure_for_one_user_does_not_stop_others(client, completed_setup, db, outbox):
    a_token = _token(db, _admin(db).id, name="A-Token", days=3)
    bert = _user(db, "bert@example.com")
    b_token = _token(db, bert.id, name="B-Token", days=3)
    _configure(db)
    outbox.fail.add(ADMIN_EMAIL)

    result = _run()

    assert result["failed"] == 1
    assert result["users_mailed"] == 1
    assert [m.recipients for m in outbox.sent] == [["bert@example.com"]]
    db.expire_all()
    assert db.get(ApiToken, a_token.id).reminder_sent_for is None
    assert db.get(ApiToken, b_token.id).reminder_sent_for is not None

    # Am nächsten Tag klappt es für A — B bekommt keine zweite Mail.
    outbox.fail.clear()
    _run()
    assert [m.recipients for m in outbox.sent] == [["bert@example.com"], [ADMIN_EMAIL]]


# --- Sperre gegen mehrere Prozesse ------------------------------------------------


def test_advisory_lock_skips_second_runner(client, completed_setup, db, outbox):
    from app.db import engine

    _token(db, _admin(db).id, days=3)
    _configure(db)
    with engine.connect() as other:
        other.execute(
            text("SELECT pg_advisory_lock(:k)"), {"k": reminders.ADVISORY_LOCK_KEY}
        )
        try:
            assert _run()["users_mailed"] == 0
            assert outbox.sent == []
        finally:
            other.execute(
                text("SELECT pg_advisory_unlock(:k)"), {"k": reminders.ADVISORY_LOCK_KEY}
            )
    assert _run()["users_mailed"] == 1


# --- 8. Admin- und Profil-API -----------------------------------------------------


def test_admin_settings_roundtrip_and_validation(client, completed_setup):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["expiry_reminders_enabled"] is False
    assert data["expiry_reminder_days"] == 7

    r = client.put(
        "/api/v1/admin/settings",
        json={"expiry_reminders_enabled": True, "expiry_reminder_days": 14},
    )
    assert r.status_code == 204, r.text
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["expiry_reminders_enabled"] is True
    assert data["expiry_reminder_days"] == 14

    for bad in (0, 61):
        r = client.put("/api/v1/admin/settings", json={"expiry_reminder_days": bad})
        assert r.status_code == 422, r.text
        assert r.json()["error"]["field"] == "expiry_reminder_days"
    assert client.get("/api/v1/admin/settings").json()["data"]["expiry_reminder_days"] == 14


def test_admin_settings_page_has_card(client, completed_setup):
    html = client.get("/admin/settings").text
    assert "Ablauf-Erinnerungen" in html
    assert "Erst den SMTP-Mailversand einrichten." in html


def test_profile_notify_expiry(client, completed_setup, db):
    r = client.post("/api/v1/me/notifications", data={"notify_expiry": "false"})
    assert r.status_code == 204, r.text
    db.expire_all()
    admin = _admin(db)
    assert admin.notify_expiry is False
    assert admin.notify_transfers is True

    r = client.post("/api/v1/me/notifications", data={"notify_transfers": "false"})
    assert r.status_code == 204, r.text
    db.expire_all()
    admin = _admin(db)
    assert admin.notify_expiry is False
    assert admin.notify_transfers is False

    r = client.post("/api/v1/me/notifications", data={})
    assert r.status_code == 422


def test_profile_shows_switch_only_when_enabled(client, completed_setup, db):
    assert 'id="notify-expiry"' not in client.get("/profil").text
    settings_repo.set_value(db, "expiry_reminders_enabled", True)
    db.commit()
    html = client.get("/profil").text
    assert 'id="notify-expiry"' in html
    assert "bevor meine" in html


def test_hilfe_mentions_reminder_only_when_enabled(client, completed_setup, db):
    assert "hilfe-ablauf-erinnerung" not in client.get("/hilfe").text
    settings_repo.set_value(db, "expiry_reminders_enabled", True)
    db.commit()
    assert "hilfe-ablauf-erinnerung" in client.get("/hilfe").text


# --- 9. Migration -------------------------------------------------------------------


def test_migration_0022_down_and_up():
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    tables = ("page_shares", "folder_shares", "api_tokens")
    command.downgrade(cfg, "0021")
    try:
        for t in tables:
            assert "reminder_sent_for" not in columns(t)
        assert "notify_expiry" not in columns("users")
    finally:
        command.upgrade(cfg, "head")
    for t in tables:
        assert "reminder_sent_for" in columns(t)
    assert "notify_expiry" in columns("users")


# --- 10. /freigaben?markiert=… -----------------------------------------------------


def test_freigaben_marked_row_and_extend_button(client, completed_setup, db):
    share = _page_share(client, db, days=3)

    html = client.get(f"/freigaben?markiert=page-{share.id}").text
    assert f'id="freigabe-page-{share.id}"' in html
    assert 'data-marked="1"' in html
    assert "+1&nbsp;Jahr" in html
    assert "extendYear(" in html

    for junk in ("page-abc", "page-99999", "<script>", "folder-"):
        r = client.get("/freigaben", params={"markiert": junk})
        assert r.status_code == 200
        assert 'data-marked="1"' not in r.text


# --- 11. mail.send mit Text-Teil ----------------------------------------------------


def _mime(message):
    from fastapi_mail.msg import MailMsg

    return asyncio.run(MailMsg(message)._message("noreply@example.com"))


def test_mail_send_with_body_text_has_plain_part(db, outbox):
    _configure(db, enabled=False)
    asyncio.run(
        mail.send(
            db,
            subject="Test",
            recipients=["alex@example.com"],
            body_html="<p>Hallo <b>HTML</b></p>",
            body_text="Hallo Text",
            kind="system",
        )
    )
    mime = _mime(outbox.sent[0])
    alternative = next(
        p for p in mime.walk() if p.get_content_type() == "multipart/alternative"
    )
    parts = [p.get_content_type() for p in alternative.get_payload()]
    # Der letzte Teil ist der bevorzugte — das HTML.
    assert parts == ["text/plain", "text/html"]
    assert "Hallo Text" in alternative.get_payload()[0].get_payload(decode=True).decode()


def test_mail_send_without_body_text_stays_html(db, outbox):
    _configure(db, enabled=False)
    asyncio.run(
        mail.send(
            db, subject="Test", recipients=["alex@example.com"], body_html="<p>x</p>",
            kind="system",
        )
    )
    types = [p.get_content_type() for p in _mime(outbox.sent[0]).walk()]
    assert "text/html" in types
    assert "text/plain" not in types


# --- Gesperrte Freigaben ---------------------------------


def test_blocked_shares_get_no_reminder_until_unblocked(client, completed_setup, db, outbox):
    page = _page_share(client, db, title="Gesperrte Seite", days=3)
    folder = _folder_share(client, db, days=4)
    for row in (page, folder):
        row.blocked_at = _now()
        row.block_reason = "Verdacht"
    db.commit()
    _configure(db)

    assert _run()["users_mailed"] == 0
    assert outbox.sent == []
    db.expire_all()
    assert db.get(PageShare, page.id).reminder_sent_for is None
    assert db.get(FolderShare, folder.id).reminder_sent_for is None

    for model, row in ((PageShare, page), (FolderShare, folder)):
        fresh = db.get(model, row.id)
        fresh.blocked_at = None
        fresh.block_reason = None
    db.commit()

    result = _run()
    assert result["users_mailed"] == 1 and result["items"] == 2
    assert "Gesperrte Seite" in _text_part(outbox.sent[0])
