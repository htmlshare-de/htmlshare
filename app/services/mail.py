"""Mail-Service — liest SMTP-Konfig aus ``app_settings``.

fastapi-mail wird pro Aufruf instanziert, damit der Wizard im laufenden
Container die Konfig ändern kann, ohne Restart.

Bei SMTP-Fehlern wird die Exception nach oben gereicht; der Aufrufer
entscheidet, ob ein Fallback-Link im UI angezeigt wird.

Alle ``send_*``-Funktionen sind durch einen Timeout (Default 8 s)
geschützt, damit ein hängender SMTP-Server keine Web-Requests blockiert.
"""
from __future__ import annotations

import asyncio
import io
import logging
from dataclasses import dataclass
from typing import Any, Iterable, Literal

from fastapi import UploadFile

from fastapi_mail import (
    ConnectionConfig,
    FastMail,
    MessageSchema,
    MessageType,
    MultipartSubtypeEnum,
)
from pydantic import EmailStr
from sqlalchemy.orm import Session
from starlette.datastructures import Headers

from . import mail_limits
from . import settings as settings_repo

log = logging.getLogger(__name__)

SEND_TIMEOUT_SECONDS = 8.0


@dataclass(frozen=True)
class Attachment:
    """Ein Anhang aus dem Speicher (Feedback: Bilder, Sprachnachricht, JSON).

    Mit ``cid`` ist es ein eingebettetes Bild der Mail (``<img src="cid:…">``,
    gestaltete Update-Info, services/update_mails.py).
    """

    filename: str
    content_type: str
    data: bytes
    cid: str | None = None


def _upload(a: Attachment) -> dict[str, Any]:
    """Anhang für fastapi-mail — ohne Umweg über die Platte.

    Typ und ``Content-Disposition`` geben wir selbst mit: fastapi-mail setzt
    sonst immer ``application/octet-stream`` und kodiert den Namen als
    ``filename*=UTF8''…`` (ungültiger Zeichensatz-Name), den manche
    Mailprogramme nicht lesen. Die Namen sind ASCII (``services/feedback``).
    """
    maintype, _, subtype = a.content_type.partition("/")
    name = "".join(
        c for c in a.filename if c.isascii() and c.isprintable() and c not in '"\\'
    ) or "anhang"
    return {
        "file": UploadFile(
            file=io.BytesIO(a.data),
            filename=name,
            headers=Headers({"content-type": a.content_type}),
        ),
        "mime_type": maintype or "application",
        "mime_subtype": subtype or "octet-stream",
        "headers": (
            {"Content-ID": f"<{a.cid}>", "Content-Disposition": f'inline; filename="{name}"'}
            if a.cid
            else {"Content-Disposition": f'attachment; filename="{name}"'}
        ),
    }


def _inline_extra(inline: list[Attachment]) -> dict[str, Any]:
    """Eingebettete Bilder: ``multipart/related`` mit HTML zuerst, dann die Bilder."""
    if any(not a.cid for a in inline):
        raise ValueError("Eingebettete Bilder brauchen eine cid.")
    return {
        "attachments": [_upload(a) for a in inline],
        "multipart_subtype": MultipartSubtypeEnum.related,
    }


class MailNotConfigured(RuntimeError):
    """Wird geworfen, wenn SMTP-Werte fehlen — Caller zeigt Fallback-Link."""


class MailSendFailed(RuntimeError):
    """Wird geworfen, wenn der Versand fehlschlägt oder timeoutet."""


class MailHeld(MailSendFailed):
    """Die Tagesgrenze für Mails ist erreicht (services/mail_limits.py).

    Unterklasse von ``MailSendFailed``: Wer einen gestörten Versand schon
    abfängt (Link zum Weitergeben, „best effort“), fängt auch das ab.
    """


# Verschlüsselung der SMTP-Verbindung. ``mail_security`` ersetzt das frühere
# Häkchen ``mail_starttls``; fehlt der neue Schlüssel, gilt die alte Bedeutung
# (true → STARTTLS, false → SSL/TLS), damit bestehende Instanzen nach dem
# Update ohne Migration genauso versenden wie vorher.
MailSecurity = Literal["starttls", "ssl", "none"]
MAIL_SECURITY_VALUES: tuple[str, ...] = ("starttls", "ssl", "none")


def resolve_security(security: Any, starttls: Any = None) -> str:
    """Effektive Verschlüsselung aus ``mail_security`` bzw. ``mail_starttls``."""
    if security in MAIL_SECURITY_VALUES:
        return security
    if starttls is False:
        return "ssl"
    return "starttls"


def credentials_complete(user: Any, password: Any) -> bool:
    """Benutzer und Passwort gibt es nur gemeinsam — oder beide gar nicht."""
    return bool(user) == bool(password)


def _scalar(v):
    return v.get("v") if isinstance(v, dict) and "v" in v else v


def load_settings(db: Session) -> dict[str, Any]:
    """SMTP-Werte aus ``app_settings`` mit effektiver Verschlüsselung."""
    rows = settings_repo.get_many(
        db,
        [
            "mail_host",
            "mail_port",
            "mail_user",
            "mail_password",
            "mail_from",
            "mail_starttls",
            "mail_security",
            "app_name",
        ],
    )
    return {
        "host": _scalar(rows.get("mail_host")),
        "port": _scalar(rows.get("mail_port")),
        "user": _scalar(rows.get("mail_user")),
        # bereits entschlüsselt durch settings.get_many
        "password": _scalar(rows.get("mail_password")),
        "from_addr": _scalar(rows.get("mail_from")),
        "security": resolve_security(
            _scalar(rows.get("mail_security")), _scalar(rows.get("mail_starttls"))
        ),
        "app_name": _scalar(rows.get("app_name")) or "HTMLShare",
    }


def is_configured(values: dict[str, Any]) -> bool:
    """Reicht das für einen Versand? Zugangsdaten sind optional, aber gepaart."""
    return bool(
        values.get("host")
        and values.get("port")
        and values.get("from_addr")
        and credentials_complete(values.get("user"), values.get("password"))
    )


def build_connection_config(values: dict[str, Any]) -> ConnectionConfig:
    """fastapi-mail-Config aus den geladenen Werten.

    Ohne Benutzer und Passwort meldet sich HTMLShare nicht an
    (``USE_CREDENTIALS=False``) — für einen Relay im eigenen Netz, der nach
    Absender-IP annimmt.
    """
    if not is_configured(values):
        raise MailNotConfigured("Mail-Server ist noch nicht eingerichtet.")
    security = values["security"]
    use_credentials = bool(values.get("user"))
    return ConnectionConfig(
        MAIL_USERNAME=values.get("user") or "",
        MAIL_PASSWORD=values.get("password") or "",
        MAIL_FROM=values["from_addr"],
        MAIL_PORT=int(values["port"]),
        MAIL_SERVER=values["host"],
        MAIL_STARTTLS=security == "starttls",
        MAIL_SSL_TLS=security == "ssl",
        MAIL_FROM_NAME=values.get("app_name") or "HTMLShare",
        USE_CREDENTIALS=use_credentials,
        VALIDATE_CERTS=True,
    )


def _build_config(db: Session) -> ConnectionConfig:
    """Lade SMTP-Werte aus ``app_settings`` und baue eine fastapi-mail-Config."""
    return build_connection_config(load_settings(db))


async def send(
    db: Session,
    *,
    subject: str,
    recipients: Iterable[EmailStr],
    body_html: str,
    body_text: str | None = None,
    timeout: float = SEND_TIMEOUT_SECONDS,
    kind: str,
    group_id: int | None = None,
    skip_group_limit: bool = False,
    attachments: list[Attachment] | None = None,
    reply_to: list[str] | None = None,
    inline: list[Attachment] | None = None,
) -> None:
    """Verschicke eine Mail mit Timeout.

    - ``MailNotConfigured`` wenn SMTP-Werte fehlen
    - ``MailSendFailed`` wenn Timeout oder Connection-Fehler
    - ``MailHeld`` wenn die Tagesgrenze für Mails erreicht ist

    ``kind`` (Pflicht) ist die Art der Mail aus ``mail_limits.KINDS``,
    ``group_id`` die Gruppe des Empfängers. ``skip_group_limit``: Ein
    Superadmin hat die Mail ausgelöst — es zählt nur die Grenze der Instanz.

    Mit ``body_text`` geht die Mail als ``multipart/alternative`` raus.
    fastapi-mail hängt ``alternative_body`` *hinter* ``body`` an, und in
    ``multipart/alternative`` gilt der letzte Teil als der bevorzugte —
    deshalb steht der Text in ``body`` und das HTML in ``alternative_body``.

    ``attachments`` und ``reply_to`` sind optional (Feedback-Mail); ohne sie
    sieht die Mail genauso aus wie vorher. ``inline`` sind eingebettete Bilder
    (``Attachment`` mit ``cid``); die Mail wird dann ``multipart/related``.
    Anhänge und Bilder nur ohne ``body_text``:
    fastapi-mail hängt sie sonst in den ``multipart/alternative``-Teil, wo
    Mailprogramme sie als Ersatz-Ansicht statt als Anhang behandeln.
    """
    if (attachments or inline) and body_text:
        raise ValueError("Mail mit Anhängen nur als HTML (ohne body_text) verschicken.")
    if attachments and inline:
        raise ValueError("Anhänge und eingebettete Bilder nicht in derselben Mail.")
    config = _build_config(db)
    recipients = list(recipients)
    extra: dict[str, Any] = {}
    if attachments:
        extra["attachments"] = [_upload(a) for a in attachments]
    if inline:
        extra.update(_inline_extra(inline))
    if reply_to:
        extra["reply_to"] = list(reply_to)
    if not mail_limits.check(
        db, kind, group_id, len(recipients), skip_group=skip_group_limit
    ):
        raise MailHeld("Die Tagesgrenze für Mails ist erreicht.")
    if body_text:
        message = MessageSchema(
            subject=subject,
            recipients=list(recipients),
            body=body_text,
            alternative_body=body_html,
            subtype=MessageType.plain,
            multipart_subtype=MultipartSubtypeEnum.alternative,
            **extra,
        )
    else:
        message = MessageSchema(
            subject=subject,
            recipients=list(recipients),
            body=body_html,
            subtype=MessageType.html,
            **extra,
        )
    try:
        await asyncio.wait_for(
            FastMail(config).send_message(message), timeout=timeout
        )
    except MailNotConfigured:
        raise
    except asyncio.TimeoutError as exc:
        log.warning(
            "Mail-Versand an %s nach %ss abgebrochen", list(recipients), timeout
        )
        raise MailSendFailed(f"SMTP-Server hat nicht innerhalb von {timeout}s geantwortet.") from exc
    except Exception as exc:
        log.warning("Mail-Versand an %s fehlgeschlagen: %s", list(recipients), exc)
        raise MailSendFailed(str(exc)[:200]) from exc
    mail_limits.count(kind, group_id, len(recipients))


async def send_test(db: Session, *, recipient: EmailStr) -> None:
    """SMTP-Live-Test-Mail mit kurzer Standard-Nachricht."""
    html = (
        "<p>Diese Test-Mail bestätigt, dass HTMLShare deinen SMTP-Server "
        "korrekt erreichen kann.</p>"
        "<p>Wenn du sie erhaeltst, ist die Mail-Integration funktionsfähig.</p>"
    )
    await send(
        db, subject="HTMLShare — SMTP-Test", recipients=[recipient], body_html=html,
        kind="system",
    )


async def send_invite(
    db: Session, *, recipient: EmailStr, first_name: str, invite_url: str,
    group_id: int | None = None, skip_group_limit: bool = False,
) -> None:
    """Einladungsmail mit Token-Link."""
    subject = "Einladung zu HTMLShare"
    greeting = first_name.strip() or "zusammen"
    html = f"""\
<p>Hallo {greeting},</p>
<p>du wurdest zu HTMLShare eingeladen. Klicke auf den folgenden Link,
um dein Passwort festzulegen:</p>
<p><a href="{invite_url}">{invite_url}</a></p>
<p>Der Link ist 7 Tage gültig. Wenn du diese Einladung nicht erwartet hast,
kannst du sie ignorieren.</p>
"""
    await send(
        db, subject=subject, recipients=[recipient], body_html=html,
        kind="invite", group_id=group_id, skip_group_limit=skip_group_limit,
    )


async def send_reset(
    db: Session, *, recipient: EmailStr, first_name: str, reset_url: str,
    group_id: int | None = None, skip_group_limit: bool = False,
) -> None:
    """Passwort-Reset-Mail."""
    subject = "Passwort zurücksetzen — HTMLShare"
    greeting = first_name.strip() or "zusammen"
    html = f"""\
<p>Hallo {greeting},</p>
<p>für dein HTMLShare-Konto wurde ein Passwort-Reset ausgeloest. Klicke auf
den folgenden Link, um ein neues Passwort festzulegen:</p>
<p><a href="{reset_url}">{reset_url}</a></p>
<p>Der Link ist 7 Tage gültig. Wenn du dies nicht angefordert hast, melde
dich bitte umgehend beim Administrator deiner Schule.</p>
"""
    await send(
        db, subject=subject, recipients=[recipient], body_html=html,
        kind="reset", group_id=group_id, skip_group_limit=skip_group_limit,
    )


# --- Maintenance-Broadcast --------------------------------------------------

import asyncio as _asyncio

from fastapi.templating import Jinja2Templates as _Jinja2Templates

_mail_templates = _Jinja2Templates(directory="app/templates")


def render_maintenance(
    db: Session,
    *,
    subject: str,
    window_start_local: str,
    window_end_local: str,
    note: str | None,
) -> tuple[str, str]:
    """Rendere HTML+Plain-Body aus dem Maintenance-Template.

    Die ``*_local``-Zeiten kommen bereits formatiert vom Caller (z. B. als
    ``21.05.2026 18:00 Uhr (UTC+02:00)``) — die Mail kennt keine Zeitzone des
    Empfängers, daher fällt die Verantwortung dem Admin zu.
    """
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare")
    ctx = {
        "subject": subject,
        "window_start_local": window_start_local,
        "window_end_local": window_end_local,
        "note": (note or "").strip() or None,
        "app_name": app_name,
    }
    env = _mail_templates.env
    html_tpl = env.get_template("mail/maintenance.html")
    text_tpl = env.get_template("mail/maintenance.txt")
    return html_tpl.render(**ctx), text_tpl.render(**ctx)


def render_changelog(
    db: Session,
    *,
    subject: str,
    body: str,
) -> tuple[str, str]:
    """Rendere HTML+Plain-Body der Update-Info-Mail (Changelog).

    Jede nicht-leere Zeile von ``body`` wird als Aufzählungspunkt
    interpretiert. Enthält ``body`` keine verwertbaren Zeilen, fällt das
    Template auf einen normalen Absatz zurück.
    """
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare")
    items = [line.strip() for line in body.splitlines() if line.strip()]
    ctx = {
        "subject": subject,
        "body": body.strip(),
        "items": items,
        "app_name": app_name,
    }
    env = _mail_templates.env
    html_tpl = env.get_template("mail/changelog.html")
    text_tpl = env.get_template("mail/changelog.txt")
    return html_tpl.render(**ctx), text_tpl.render(**ctx)


async def send_broadcast(
    db: Session,
    *,
    subject: str,
    recipients: list[str],
    body_html: str,
    batch_size: int = 30,
    pause_seconds: float = 1.0,
    max_retries: int = 3,
    recipient_groups: dict[str, int | None] | None = None,
    inline: list[Attachment] | None = None,
) -> dict:
    """Verschicke die identische Mail in BCC-Batches an viele Empfänger.

    Personalisierung pro Empfänger ist bewusst nicht implementiert — die
    Mail nutzt eine neutrale Anrede ("Hallo zusammen"). Pro Batch bis zu
    ``max_retries`` Versuche mit Exponential-Backoff (2/4/8 s). Bei
    persistentem Fehler zählen alle Empfänger des Batches als ``failed``.

    Returns ``{sent, failed, errors[:5]}``.
    """
    sent = 0
    failed = 0
    errors: list[str] = []
    config = _build_config(db)
    fm = FastMail(config)

    for i in range(0, len(recipients), batch_size):
        batch = recipients[i : i + batch_size]
        delivered = False
        for attempt in range(max_retries):
            # Je Versuch neu: fastapi-mail liest und schließt die Bilder beim Senden.
            message = MessageSchema(
                subject=subject,
                recipients=[],
                bcc=batch,
                body=body_html,
                subtype=MessageType.html,
                **(_inline_extra(inline) if inline else {}),
            )
            try:
                await _asyncio.wait_for(
                    fm.send_message(message), timeout=SEND_TIMEOUT_SECONDS * 4
                )
                delivered = True
                break
            except Exception as exc:  # noqa: BLE001 — Mail-Fehler aller Art
                if attempt + 1 == max_retries:
                    if len(errors) < 5:
                        errors.append(str(exc)[:200])
                else:
                    await _asyncio.sleep(2 ** (attempt + 1))
        if delivered:
            sent += len(batch)
            # Tageszähler je Gruppe des Empfängers (services/mail_limits.py).
            # Die Grenze selbst prüft der Aufrufer vorab für die ganze Rundmail.
            per_group: dict[int | None, int] = {}
            for address in batch:
                gid = (recipient_groups or {}).get(address)
                per_group[gid] = per_group.get(gid, 0) + 1
            for gid, n in per_group.items():
                mail_limits.count("broadcast", gid, n)
        else:
            failed += len(batch)
        # Pause zwischen Batches, um SMTP-Server zu schonen.
        if i + batch_size < len(recipients):
            await _asyncio.sleep(pause_seconds)

    return {"sent": sent, "failed": failed, "errors": errors}
