"""Feedback-Knopf.

Eine Lehrkraft schickt aus dem Modal Text, Screenshots und eine
Sprachnachricht. Die Instanz prüft alles, baut daraus **eine** Mail an
``feedback_recipient`` (Anhänge: Bilder, Sprachnachricht, ``feedback.json``)
und vergisst den Inhalt danach. Gespeichert wird nichts außer einem
Audit-Eintrag mit Zahlen.

Die Dateien werden am **Inhalt** geprüft, nicht an Endung oder Content-Type
des Browsers. Grenzen stehen als Konstanten hier (Entscheidung C: 10 MB
gesamt) — die Mail soll bei jedem gängigen Anbieter durchgehen.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import User
from . import groups as groups_service
from . import localtime
from . import mail
from . import settings as settings_repo
from . import sliding_window
from .sliding_window import SlidingWindow

MAX_TEXT_CHARS = 5000
MAX_IMAGES = 5
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_AUDIO_BYTES = 6 * 1024 * 1024
MAX_AUDIO_SECONDS = 180
MAX_TOTAL_BYTES = 10 * 1024 * 1024
MAIL_TIMEOUT_SECONDS = 30.0

# Je Konto, nicht je IP: Eine ganze Schule hängt oft hinter einer Adresse.
PER_HOUR = SlidingWindow(5, 3600)
PER_DAY = SlidingWindow(20, 86400)
# Tests schalten Rate-Limits ab (``DISABLE_RATE_LIMIT``); einzelne Tests
# setzen das hier gezielt wieder auf ``True``.
RATE_LIMIT_ENABLED = sliding_window.ENABLED

KINDS: dict[str, str] = {
    "bug": "Fehler",
    "idea": "Idee",
    "question": "Frage",
    "praise": "Lob",
}

ROLE_LABELS = {"teacher": "Lehrkraft", "admin": "Admin", "superadmin": "Superadmin"}


@dataclass
class Upload:
    """Eine hochgeladene Datei, schon vollständig gelesen."""

    data: bytes
    name: str = ""


@dataclass
class Submission:
    kind: str | None
    text: str
    page_path: str
    viewport: str
    user_agent: str
    images: list[Upload] = field(default_factory=list)
    audio: Upload | None = None
    audio_seconds: int | None = None


# --- Dateitypen am Inhalt ----------------------------------------------------------


def image_type(data: bytes) -> tuple[str, str] | None:
    """(MIME-Typ, Endung) für JPEG, PNG, WebP — sonst ``None``."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def audio_type(data: bytes) -> tuple[str, str] | None:
    """(MIME-Typ, Endung) für MP4/M4A (Safari), WebM (Chrome, Firefox), Ogg."""
    if data[4:8] == b"ftyp":
        return "audio/mp4", "m4a"
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "audio/webm", "webm"
    if data[:4] == b"OggS":
        return "audio/ogg", "ogg"
    return None


# --- Prüfen ------------------------------------------------------------------------


def _err(status: int, code: str, message: str, fld: str | None = None) -> AppError:
    return AppError(status, code, message, fld)


def ensure_enabled(db: Session) -> None:
    if not settings_repo.get_scalar(db, "feedback_enabled", False):
        raise _err(403, "FEEDBACK_DISABLED", "Feedback ist auf dieser Instanz ausgeschaltet.")
    if not settings_repo.get_scalar(db, "feedback_recipient", ""):
        raise _err(503, "FEEDBACK_NO_RECIPIENT", "Für Feedback ist keine Empfänger-Adresse eingerichtet.")


def rate_limit(user_id: int) -> None:
    """Höchstens 5 je Stunde und 20 je Tag und Konto (429 mit Retry-After)."""
    if not RATE_LIMIT_ENABLED:
        return
    for window, text in (
        (PER_HOUR, "Du hast in der letzten Stunde schon mehrmals Feedback geschickt. Bitte versuche es später noch einmal."),
        (PER_DAY, "Du hast heute schon sehr viel Feedback geschickt. Bitte versuche es morgen noch einmal."),
    ):
        retry = window.hit(user_id)
        if retry is not None:
            err = _err(429, "RATE_LIMITED", text)
            err.headers = {"Retry-After": str(retry)}
            raise err


def validate(sub: Submission) -> None:
    """Inhalt und Grenzen prüfen; wirft ``AppError`` mit deutschem Text."""
    sub.text = (sub.text or "").strip()
    if sub.kind is not None and sub.kind not in KINDS:
        sub.kind = None
    if len(sub.text) > MAX_TEXT_CHARS:
        raise _err(422, "FEEDBACK_TEXT_TOO_LONG",
                   f"Der Text ist zu lang (höchstens {MAX_TEXT_CHARS} Zeichen).", "text")
    if not sub.text and sub.audio is None:
        raise _err(422, "FEEDBACK_EMPTY",
                   "Bitte schreib etwas oder nimm eine Sprachnachricht auf.", "text")
    if len(sub.images) > MAX_IMAGES:
        raise _err(413, "FEEDBACK_TOO_LARGE",
                   f"Höchstens {MAX_IMAGES} Bilder je Feedback.", "images")
    total = 0
    for img in sub.images:
        if len(img.data) > MAX_IMAGE_BYTES:
            raise _err(413, "FEEDBACK_TOO_LARGE",
                       "Ein Bild ist zu groß (höchstens 5 MB).", "images")
        if image_type(img.data) is None:
            raise _err(415, "FEEDBACK_TYPE",
                       "Bilder bitte als JPEG, PNG oder WebP.", "images")
        total += len(img.data)
    if sub.audio is not None:
        if len(sub.audio.data) > MAX_AUDIO_BYTES:
            raise _err(413, "FEEDBACK_TOO_LARGE",
                       "Die Sprachnachricht ist zu groß.", "audio")
        if audio_type(sub.audio.data) is None:
            raise _err(415, "FEEDBACK_TYPE",
                       "Die Sprachnachricht hat ein unbekanntes Format.", "audio")
        if sub.audio_seconds is not None and sub.audio_seconds > MAX_AUDIO_SECONDS + 5:
            raise _err(413, "FEEDBACK_TOO_LARGE",
                       "Die Sprachnachricht ist länger als 3 Minuten.", "audio")
        total += len(sub.audio.data)
    if total > MAX_TOTAL_BYTES:
        raise _err(413, "FEEDBACK_TOO_LARGE",
                   "Alles zusammen ist zu groß (höchstens 10 MB). Bitte weniger Bilder anhängen.")
    sub.page_path = (sub.page_path or "")[:300]
    sub.viewport = (sub.viewport or "")[:40]
    sub.user_agent = (sub.user_agent or "")[:300]


# --- Mail bauen --------------------------------------------------------------------


def context(db: Session, user: User, sub: Submission, now: datetime | None = None) -> dict[str, Any]:
    """Alles, was in Mail und ``feedback.json`` steht."""
    from ..version import APP_VERSION

    email = user.email or ""
    return {
        "kind": sub.kind,
        "kind_label": KINDS.get(sub.kind or "", "Ohne Angabe"),
        "text": sub.text,
        "name": user.display_name,
        "email": email,
        "email_domain": email.rsplit("@", 1)[1] if "@" in email else "",
        "role": ROLE_LABELS.get(user.role, user.role),
        "group": groups_service.name_of(db, getattr(user, "group_id", None)) or "",
        "instance": settings_repo.get_scalar(db, "share_host", "") or "",
        "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare"),
        "version": APP_VERSION,
        "page": sub.page_path,
        "mode": "Expertenmodus" if getattr(user, "ui_mode", "") == "expert" else "Standardmodus",
        "browser": sub.user_agent,
        "viewport": sub.viewport,
        "time": localtime.fmt_datetime(now or localtime.now()),
        "images": len(sub.images),
        "audio": sub.audio is not None,
        "audio_seconds": sub.audio_seconds if sub.audio is not None else None,
    }


def subject(ctx: dict[str, Any]) -> str:
    first = " ".join(ctx["text"].split())[:50]
    if len(ctx["text"]) > 50:
        first += " …"
    if not first:
        first = "Sprachnachricht"
    instance = ctx["instance"] or ctx["app_name"]
    return f"[Feedback {instance}] {ctx['kind_label']} – {ctx['name']} – {first}"


def attachments(sub: Submission, ctx: dict[str, Any]) -> list[mail.Attachment]:
    out: list[mail.Attachment] = []
    for i, img in enumerate(sub.images, start=1):
        mime, ext = image_type(img.data)  # type: ignore[misc] — validate() lief vorher
        out.append(mail.Attachment(f"bild-{i}.{ext}", mime, img.data))
    if sub.audio is not None:
        mime, ext = audio_type(sub.audio.data)  # type: ignore[misc]
        out.append(mail.Attachment(f"sprachnachricht.{ext}", mime, sub.audio.data))
    data = {k: v for k, v in ctx.items() if k != "app_name"}
    out.append(mail.Attachment(
        "feedback.json", "application/json",
        json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8"),
    ))
    return out


async def send(db: Session, user: User, sub: Submission) -> dict[str, Any]:
    """Mail an die eingetragene Adresse. Wirft ``mail.MailNotConfigured``/``MailSendFailed``/``MailHeld``."""
    ctx = context(db, user, sub)
    env = mail._mail_templates.env
    html = env.get_template("mail/feedback.html").render(**ctx)
    recipient = settings_repo.get_scalar(db, "feedback_recipient", "")
    await mail.send(
        db,
        subject=subject(ctx),
        recipients=[recipient],
        body_html=html,
        kind="feedback",
        group_id=None,
        timeout=MAIL_TIMEOUT_SECONDS,
        attachments=attachments(sub, ctx),
        reply_to=[user.email] if user.email else None,
    )
    return ctx
