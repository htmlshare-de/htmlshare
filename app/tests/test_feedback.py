"""Feedback-Knopf.

Der Knopf erscheint, wenn ein Superadmin die Funktion eingeschaltet hat —
seit 0.27.2 schon im Standardmodus. ``POST /api/v1/feedback`` prüft Recht, Schalter,
Rate-Limit je Konto, Grenzen und Dateityp am Inhalt und schickt **eine**
Mail mit Anhängen und Reply-To. Gespeichert wird nur ein Audit-Eintrag ohne
Inhalt.
"""
from __future__ import annotations

import io
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.models import AuditLog
from app.services import feedback as feedback_service
from app.services import mail, mail_limits
from app.services import settings as settings_repo

JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 200
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 200
M4A = b"\x00\x00\x00\x18ftypM4A " + b"\x00" * 200
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 200


# --- Helfer -------------------------------------------------------------------


def _set(db, key, value):
    settings_repo.set_value(db, key, value)
    db.commit()


def _smtp(db):
    for k, v in (
        ("mail_host", "smtp.example.com"),
        ("mail_port", 25),
        ("mail_from", "noreply@example.com"),
        ("mail_security", "none"),
    ):
        settings_repo.set_value(db, k, v)
    db.commit()


RECIPIENT = "feedback@example.org"


def _on(db):
    _set(db, "feedback_enabled", True)
    _set(db, "feedback_recipient", RECIPIENT)
    _smtp(db)


def _expert(c):
    r = c.post("/api/v1/me/ui-mode", json={"mode": "expert"})
    assert r.status_code == 204, r.text


def _nav(c) -> str:
    html = c.get("/dashboard").text
    start = html.index("<nav")
    return html[start : html.index("</nav>", start)]


def _post(c, text="Der Knopf ist toll", images=(), audio=None, **data):
    files = [("images", (f"b{i}.jpg", io.BytesIO(b), "image/jpeg")) for i, b in enumerate(images)]
    if audio is not None:
        files.append(("audio", ("aufnahme.m4a", io.BytesIO(audio), "audio/mp4")))
    form = {"text": text, "page_path": "/dashboard", "viewport": "1024x768"}
    form.update({k: str(v) for k, v in data.items()})
    return c.post("/api/v1/feedback", data=form, files=files or None)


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
def anne(make_teacher):
    c, uid = make_teacher()
    _expert(c)
    return c, uid


def _emails(items) -> list[str]:
    return [getattr(x, "email", x) for x in items]


def _filenames(msg) -> list[str]:
    out = []
    for a in msg.attachments:
        upload = a[0] if isinstance(a, tuple) else a
        out.append(upload.filename)
    return out


# --- Sichtbarkeit ----------------------------------------------------------------


def test_button_in_both_modes_when_enabled(make_teacher, db):
    """Seit 0.27.2 erscheint der Knopf auch im Standardmodus (Vorgabe)."""
    from app.services import permissions as perms

    assert "ui.feedback" in perms.default_standard_items()
    c, _ = make_teacher()
    assert 'data-hs="nav-feedback"' not in _nav(c)  # aus (Vorgabe)
    _set(db, "feedback_enabled", True)
    nav = _nav(c)  # Standardmodus
    assert 'data-hs="nav-feedback"' in nav
    assert 'data-hs="nav-feedback-mobile"' in nav
    html = c.get("/dashboard").text
    assert 'id="hs-feedback-modal"' in html
    assert "/static/js/feedback.js" in html
    assert "von einer KI zusammengefasst und ausgewertet" in html
    _expert(c)
    assert 'data-hs="nav-feedback"' in _nav(c)


def test_admin_can_hide_button_in_standard_mode(make_teacher, db):
    """Eine Instanz mit eigener Standardmodus-Liste ohne den Knopf zeigt ihn nur Experten."""
    from app.services import permissions as perms

    c, _ = make_teacher()
    _set(db, "feedback_enabled", True)
    _set(db, perms.UI_STANDARD_ITEMS_SETTING,
         [k for k in perms.default_standard_items() if k != "ui.feedback"])
    assert 'data-hs="nav-feedback"' not in _nav(c)
    _expert(c)
    assert 'data-hs="nav-feedback"' in _nav(c)


def test_button_hidden_without_permission(anne, db):
    from app.models import User
    from app.services import permissions as perms

    c, uid = anne
    _set(db, "feedback_enabled", True)
    perms.set_override(db, target=db.get(User, uid), key="feature.feedback",
                       granted=False, actor_user_id=None)
    db.commit()
    perms.invalidate_cache()
    assert 'data-hs="nav-feedback"' not in _nav(c)
    r = _post(c)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PERMISSION_DENIED"


def test_default_off_and_recipient():
    assert settings_repo.DEFAULTS["feedback_enabled"] is False
    assert settings_repo.DEFAULTS["feedback_recipient"] == ""
    assert "feedback" in mail_limits.KINDS
    assert "feedback" not in mail_limits.ALWAYS


# --- Zugriff ---------------------------------------------------------------------


def test_disabled_instance_rejects(anne, outbox):
    c, _ = anne
    r = _post(c)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FEEDBACK_DISABLED"
    assert outbox.sent == []


def test_bearer_token_rejected(client, completed_setup, db):
    _on(db)
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "cli", "scopes": ["pages:read"], "expires_in_days": None},
    )
    assert r.status_code == 201, r.text
    plain = r.json()["data"]["token"]
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as bare:
        r = bare.post("/api/v1/feedback", data={"text": "hallo"},
                      headers={"Authorization": f"Bearer {plain}"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] in ("SESSION_REQUIRED", "CSRF_FAILED", "PERMISSION_DENIED")


# --- Versand ---------------------------------------------------------------------


def test_sends_mail_with_attachments_and_reply_to(anne, db, outbox):
    c, uid = anne
    _on(db)
    r = _post(c, text="Bitte einen Export als PDF.", kind="idea",
              images=[JPEG, PNG], audio=M4A, audio_seconds=12)
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"sent": True}
    assert len(outbox.sent) == 1
    msg = outbox.sent[0]
    assert _emails(msg.recipients) == [RECIPIENT]
    assert _emails(msg.reply_to) == ["anne@example.com"]
    assert msg.subject.startswith("[Feedback share.example.org] Idee – Anne Beispiel – Bitte einen Export")
    assert _filenames(msg) == ["bild-1.jpg", "bild-2.png", "sprachnachricht.m4a", "feedback.json"]
    assert "Bitte einen Export als PDF." in msg.body
    assert "Expertenmodus" in msg.body
    # feedback.json enthält Text und Kontext
    upload = msg.attachments[-1][0] if isinstance(msg.attachments[-1], tuple) else msg.attachments[-1]
    upload.file.seek(0)
    data = json.loads(upload.file.read().decode("utf-8"))
    assert data["text"] == "Bitte einen Export als PDF."
    assert data["kind"] == "idea"
    assert data["email_domain"] == "example.com"
    assert data["images"] == 2 and data["audio"] is True
    # Audit nur mit Zahlen, ohne Inhalt
    row = db.execute(select(AuditLog).where(AuditLog.action == "feedback.sent")).scalar_one()
    assert row.actor_user_id == uid
    assert "Export" not in json.dumps(row.payload)
    assert row.payload["images"] == 2 and row.payload["audio"] is True


def test_without_recipient_nothing_is_sent(anne, db, outbox):
    """Eingeschaltet, aber ohne Empfänger (die Vorgabe): 503, keine Mail."""
    c, _ = anne
    _on(db)
    _set(db, "feedback_recipient", "")
    r = _post(c)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "FEEDBACK_NO_RECIPIENT"
    assert outbox.sent == []


def test_recipient_is_configurable(anne, db, outbox):
    c, _ = anne
    _on(db)
    _set(db, "feedback_recipient", "dev@example.org")
    assert _post(c).status_code == 200
    assert _emails(outbox.sent[0].recipients) == ["dev@example.org"]


def test_voice_only_is_enough(anne, db, outbox):
    c, _ = anne
    _on(db)
    r = _post(c, text="", audio=WEBM, audio_seconds=5)
    assert r.status_code == 200, r.text
    assert "sprachnachricht.webm" in _filenames(outbox.sent[0])
    assert "Sprachnachricht" in outbox.sent[0].subject


def test_html_is_escaped(anne, db, outbox):
    c, _ = anne
    _on(db)
    assert _post(c, text="<script>alert(1)</script>").status_code == 200
    assert "<script>alert(1)</script>" not in outbox.sent[0].body


# --- Grenzen ---------------------------------------------------------------------


def test_empty_feedback_rejected(anne, db, outbox):
    c, _ = anne
    _on(db)
    r = _post(c, text="   ")
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "FEEDBACK_EMPTY"
    assert outbox.sent == []


def test_too_many_images(anne, db, outbox):
    c, _ = anne
    _on(db)
    r = _post(c, images=[JPEG] * (feedback_service.MAX_IMAGES + 1))
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "FEEDBACK_TOO_LARGE"


def test_image_too_large(anne, db, outbox):
    c, _ = anne
    _on(db)
    big = JPEG + b"\x00" * feedback_service.MAX_IMAGE_BYTES
    assert _post(c, images=[big]).status_code == 413


def test_total_too_large(anne, db, outbox):
    c, _ = anne
    _on(db)
    each = JPEG + b"\x00" * (feedback_service.MAX_IMAGE_BYTES - len(JPEG) - 10)
    r = _post(c, images=[each, each, each])
    assert r.status_code == 413
    assert outbox.sent == []


def test_type_checked_by_content(anne, db, outbox):
    c, _ = anne
    _on(db)
    r = _post(c, images=[b"<svg onload=alert(1)>" + b"\x00" * 50])
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "FEEDBACK_TYPE"
    r = _post(c, audio=b"MZ\x90\x00" + b"\x00" * 50)
    assert r.status_code == 415


def test_text_too_long(anne, db, outbox):
    c, _ = anne
    _on(db)
    r = _post(c, text="x" * (feedback_service.MAX_TEXT_CHARS + 1))
    assert r.status_code == 422


# --- Rate-Limit je Konto -----------------------------------------------------------


def test_rate_limit_per_account_not_per_ip(make_teacher, db, outbox, monkeypatch):
    monkeypatch.setattr(feedback_service, "RATE_LIMIT_ENABLED", True)
    feedback_service.PER_HOUR.reset()
    feedback_service.PER_DAY.reset()
    a, _ = make_teacher()
    b, _ = make_teacher("Bert", "Beispiel", "bert@example.com")
    _expert(a)
    _expert(b)
    _on(db)
    try:
        for _ in range(5):
            assert _post(a).status_code == 200
        r = _post(a)
        assert r.status_code == 429
        assert r.headers.get("retry-after")
        # Gleiche IP (TestClient), anderes Konto: nicht betroffen.
        assert _post(b).status_code == 200
    finally:
        feedback_service.PER_HOUR.reset()
        feedback_service.PER_DAY.reset()


# --- Mailfehler --------------------------------------------------------------------


def test_mail_not_configured(anne, db, outbox):
    c, _ = anne
    _set(db, "feedback_enabled", True)
    _set(db, "feedback_recipient", RECIPIENT)
    r = _post(c)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "MAIL_NOT_CONFIGURED"


def test_mail_held_at_daily_limit(anne, db, outbox, monkeypatch):
    c, _ = anne
    _on(db)
    monkeypatch.setattr(mail_limits, "check", lambda *a, **k: False)
    r = _post(c)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "MAIL_HELD"
    assert outbox.sent == []
    assert db.execute(select(AuditLog).where(AuditLog.action == "feedback.sent")).first() is None


def test_mail_failure(anne, db, monkeypatch):
    c, _ = anne
    _on(db)

    class _Broken:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            raise OSError("SMTP weg")

    monkeypatch.setattr(mail, "FastMail", _Broken)
    r = _post(c)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "MAIL_FAILED"


# --- Mail-Dienst -------------------------------------------------------------------


def test_mail_send_refuses_attachments_with_text_body(db):
    import asyncio

    _smtp(db)
    with pytest.raises(ValueError):
        asyncio.run(mail.send(
            db, subject="x", recipients=["a@example.com"], body_html="<p>x</p>",
            body_text="x", kind="system",
            attachments=[mail.Attachment("a.txt", "text/plain", b"x")],
        ))


def test_file_type_sniffing():
    assert feedback_service.image_type(JPEG) == ("image/jpeg", "jpg")
    assert feedback_service.image_type(PNG) == ("image/png", "png")
    assert feedback_service.image_type(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == ("image/webp", "webp")
    assert feedback_service.image_type(b"GIF89a") is None
    assert feedback_service.audio_type(M4A) == ("audio/mp4", "m4a")
    assert feedback_service.audio_type(WEBM) == ("audio/webm", "webm")
    assert feedback_service.audio_type(b"OggS\x00") == ("audio/ogg", "ogg")
    assert feedback_service.audio_type(b"RIFF") is None


# --- Admin --------------------------------------------------------------------------


def test_superadmin_sets_switch_and_recipient(client, completed_setup, db):
    r = client.put("/api/v1/admin/settings",
                   json={"feedback_enabled": True, "feedback_recipient": " dev@example.org "})
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get_scalar(db, "feedback_enabled") is True
    assert settings_repo.get_scalar(db, "feedback_recipient") == "dev@example.org"
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["feedback_enabled"] is True
    assert data["feedback_recipient"] == "dev@example.org"
    assert "feedback_enabled" in data["editable"]
    html = client.get("/admin/system").text
    assert 'data-hs="feedback-settings"' in html


def test_recipient_must_be_valid(client, completed_setup):
    for bad in ("", "kein-mail", "a@"):
        r = client.put("/api/v1/admin/settings", json={"feedback_recipient": bad})
        assert r.status_code == 422, (bad, r.text)


def test_school_admin_cannot_change_feedback(client, completed_setup, db):
    from app.services import permissions as perms

    assert perms.setting_owner("feedback_enabled") == "system.settings"
    assert perms.setting_owner("feedback_recipient") == "system.settings"


def test_attachments_carry_type_and_plain_filename(anne, db, outbox):
    """fastapi-mail setzt ohne Angaben octet-stream und ``filename*=UTF8''…``."""
    c, _ = anne
    _on(db)
    assert _post(c, images=[PNG], audio=WEBM, audio_seconds=2).status_code == 200
    metas = {a[0].filename: a[1] for a in outbox.sent[0].attachments}
    assert (metas["bild-1.png"]["mime_type"], metas["bild-1.png"]["mime_subtype"]) == ("image", "png")
    assert (metas["sprachnachricht.webm"]["mime_type"], metas["sprachnachricht.webm"]["mime_subtype"]) == ("audio", "webm")
    assert metas["feedback.json"]["mime_subtype"] == "json"
    assert metas["bild-1.png"]["headers"]["Content-Disposition"] == 'attachment; filename="bild-1.png"'
