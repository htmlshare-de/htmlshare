"""Setup-Wizard API.

6 Schritte:
1. Welcome
2. Admin-Account (erster Admin)
3. Branding + Subdomains
4. Mail (optional skippable)
5. Summary
6. Fertig (setzt setup_complete=true)

Schritt-Fortschritt wird in ``app_settings.setup_step`` persistiert. Solange
``setup_complete=false`` ist, sind diese Endpunkte öffentlich erreichbar;
danach werden sie 410 Gone (Wizard ist abgeschlossen).
"""
from __future__ import annotations

import smtplib
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..exceptions import AppError, Conflict
from ..models import User, UserSession
from ..schemas import Envelope, envelope
from ..schemas.setup import (
    MailTestResult,
    SetupAdminIn,
    SetupBrandingIn,
    SetupMailIn,
    SetupStatusOut,
)
from ..services import audit, hosts, sessions as session_service, settings as settings_repo
from ..services.crypto import generate_session_token, hash_password

router = APIRouter(prefix="/api/v1/setup", tags=["setup"])

SESSION_TTL_HOURS = 72


def _require_setup_open(db: Session) -> None:
    """Block all wizard endpoints once setup is complete."""
    if settings_repo.is_setup_complete(db):
        raise AppError(
            410, "SETUP_COMPLETED", "Der Einrichtungsassistent wurde bereits abgeschlossen."
        )


def _step(db: Session) -> int:
    """Aktueller Wizard-Schritt (1..6). Vor jedem POST-Step wird er erhöht."""
    return int(settings_repo.get_scalar(db, "setup_step", 1))


def _set_step(db: Session, step: int) -> None:
    settings_repo.set_value(db, "setup_step", step)


def _status(db: Session) -> SetupStatusOut:
    return SetupStatusOut(
        current_step=_step(db),
        setup_complete=settings_repo.is_setup_complete(db),
        has_admin=db.execute(
            select(User.id).where(
                User.role.in_(("superadmin", "admin")), User.deleted_at.is_(None)
            )
        ).first()
        is not None,
        has_mail=settings_repo.get_scalar(db, "mail_configured", False),
        has_branding=bool(settings_repo.get_scalar(db, "share_host"))
        and bool(settings_repo.get_scalar(db, "pages_host")),
    )


@router.get("/status", response_model=Envelope[SetupStatusOut])
def status(db: Annotated[Session, Depends(get_db)]):
    """Wird vom Wizard-UI über htmx/Alpine gepollt."""
    return envelope(_status(db))


@router.post("/welcome", response_model=Envelope[SetupStatusOut])
def welcome(db: Annotated[Session, Depends(get_db)]):
    """Schritt 1 abgeschlossen — markiert nur den Fortschritt."""
    _require_setup_open(db)
    if _step(db) < 2:
        _set_step(db, 2)
    db.commit()
    return envelope(_status(db))


@router.post("/admin", response_model=Envelope[SetupStatusOut])
def admin_step(
    payload: SetupAdminIn,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Schritt 2 — ersten Admin-Account anlegen und sofort einloggen.

    Solange noch kein Admin existiert, ist diese Route öffentlich. Beim
    Wiederaufrufen mit existierendem Admin wird eine 409 zurückgegeben.
    """
    _require_setup_open(db)

    existing_admin = db.execute(
        select(User).where(
            User.role.in_(("superadmin", "admin")), User.deleted_at.is_(None)
        ).limit(1)
    ).scalar_one_or_none()
    if existing_admin is not None:
        raise Conflict(
            "ADMIN_ALREADY_EXISTS",
            "Es existiert bereits ein Administrator-Konto.",
        )

    admin = User(
        email=payload.email,
        first_name=payload.first_name.strip(),
        last_name=payload.last_name.strip(),
        password_hash=hash_password(payload.password),
        # Das erste Konto betreibt die Installation.
        role="superadmin",
        is_active=True,
        must_change_pw=False,
        # Wer die Installation einrichtet, braucht alles.
        ui_mode="expert",
    )
    db.add(admin)
    db.flush()  # damit admin.id verfügbar

    # Sofort-Login für den Wizard (Komfort, bewusste Entscheidung).
    session_token = generate_session_token()
    expires_at = datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS)
    db.add(
        UserSession(
            token=session_token,
            user_id=admin.id,
            expires_at=expires_at,
            user_agent=request.headers.get("user-agent"),
        )
    )

    audit.write(
        db,
        action="user.created",
        actor_user_id=admin.id,
        target_type="user",
        target_id=admin.id,
        payload={"email": admin.email, "role": admin.role, "via": "setup_wizard"},
        request=request,
    )

    _set_step(db, 3)
    db.commit()

    session_service.set_cookie(response, session_token)
    return envelope(_status(db))


@router.post("/branding", response_model=Envelope[SetupStatusOut])
def branding_step(
    payload: SetupBrandingIn,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Schritt 3 — Subdomains und App-Branding.

    Ein ``share_host``, der nicht dem aufrufenden Host entspricht, wird nur
    mit ``confirm_host_mismatch`` übernommen (siehe ``services/hosts.py``):
    Nach ``setup_complete`` sperrt ``HostDispatchMiddleware`` sonst die
    eigenen statischen Dateien.
    """
    _require_setup_open(db)
    share_host = hosts.normalize_host(payload.share_host, "share_host")
    pages_host = hosts.normalize_host(payload.pages_host, "pages_host")
    hosts.ensure_matches_request(
        request, share_host, confirmed=payload.confirm_host_mismatch
    )
    settings_repo.set_value(db, "share_host", share_host)
    settings_repo.set_value(db, "pages_host", pages_host)
    settings_repo.set_value(db, "app_name", payload.app_name.strip())
    settings_repo.set_value(db, "theme_color", payload.theme_color)
    if _step(db) < 4:
        _set_step(db, 4)
    db.commit()
    return envelope(_status(db))


def _smtp_test(payload: SetupMailIn) -> MailTestResult:
    """Verbindungs- und Mail-Test über stdlib smtplib (kein Async nötig).

    Drei Verschlüsselungen: STARTTLS (Klartext-Verbindung, dann Upgrade),
    SSL/TLS (implizit, typisch Port 465) und keine (Relay im eigenen Netz).
    Ohne Benutzer und Passwort meldet sich der Test nicht an.
    """
    try:
        smtp_cls = smtplib.SMTP_SSL if payload.security == "ssl" else smtplib.SMTP
        with smtp_cls(payload.host, payload.port, timeout=10) as server:
            server.ehlo()
            if payload.security == "starttls":
                server.starttls()
                server.ehlo()
            if payload.user:
                server.login(payload.user, payload.password)
            msg = MIMEText(
                "Wenn du diese Nachricht erhaeltst, hat der HTMLShare-"
                "Setup-Wizard deine SMTP-Konfiguration erfolgreich geprüft."
            )
            msg["Subject"] = "HTMLShare — SMTP-Test"
            msg["From"] = payload.from_addr
            msg["To"] = payload.test_to
            server.sendmail(payload.from_addr, [payload.test_to], msg.as_string())
        return MailTestResult(sent=True)
    except smtplib.SMTPAuthenticationError:
        return MailTestResult(
            sent=False,
            error="Anmeldung am Mailserver fehlgeschlagen. Bitte Benutzername und Passwort prüfen.",
        )
    except smtplib.SMTPConnectError:
        return MailTestResult(
            sent=False, error="Verbindung zum Mailserver konnte nicht aufgebaut werden."
        )
    except smtplib.SMTPException as exc:
        return MailTestResult(sent=False, error=f"SMTP-Fehler: {exc}")
    except OSError as exc:
        return MailTestResult(
            sent=False,
            error=f"Netzwerk-Fehler beim Mailserver-Verbindungsaufbau: {exc}",
        )


@router.post("/mail", response_model=Envelope[MailTestResult])
def mail_step(
    payload: SetupMailIn,
    db: Annotated[Session, Depends(get_db)],
):
    """Schritt 4 — SMTP konfigurieren + Test-Mail-Versand.

    Speichert die Werte nur, wenn der Test erfolgreich war. Test-Mail wird
    direkt aus dem Wizard heraus verschickt.
    """
    _require_setup_open(db)
    result = _smtp_test(payload)
    if not result.sent:
        return envelope(result)

    settings_repo.set_value(db, "mail_host", payload.host)
    settings_repo.set_value(db, "mail_port", payload.port)
    if payload.user:
        settings_repo.set_value(db, "mail_user", payload.user)
        settings_repo.set_value(db, "mail_password", payload.password)
    else:
        settings_repo.delete(db, "mail_user")
        settings_repo.delete(db, "mail_password")
    settings_repo.set_value(db, "mail_from", str(payload.from_addr))
    settings_repo.set_value(db, "mail_security", payload.security)
    settings_repo.set_value(db, "mail_starttls", payload.starttls)
    settings_repo.set_value(db, "mail_configured", True)
    if _step(db) < 5:
        _set_step(db, 5)
    db.commit()
    return envelope(result)


@router.post("/mail/skip", response_model=Envelope[SetupStatusOut])
def mail_skip(db: Annotated[Session, Depends(get_db)]):
    """Mail-Schritt überspringen (Invite/Reset zeigen dann den Fallback-Link)."""
    _require_setup_open(db)
    settings_repo.set_value(db, "mail_configured", False)
    if _step(db) < 5:
        _set_step(db, 5)
    db.commit()
    return envelope(_status(db))


@router.post("/finish", response_model=Envelope[SetupStatusOut])
def finish(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Schritt 6 — Wizard abschließen. Letzter Pflicht-Check vor go-live."""
    _require_setup_open(db)
    status_obj = _status(db)
    if not status_obj.has_admin:
        raise AppError(
            400, "WIZARD_INCOMPLETE", "Es muss ein Administrator-Konto eingerichtet sein."
        )
    if not status_obj.has_branding:
        raise AppError(
            400,
            "WIZARD_INCOMPLETE",
            "Subdomain-Konfiguration ist unvollständig.",
        )

    settings_repo.mark_setup_complete(db)
    _set_step(db, 6)
    audit.write(
        db,
        action="setup.completed",
        actor_user_id=None,
        target_type="app",
        request=request,
    )
    db.commit()
    return envelope(_status(db))
