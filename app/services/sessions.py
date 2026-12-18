"""Cookie-Sitzungen anlegen und setzen — eine Stelle für alle Anmeldewege.

Vorher lagen diese beiden Handgriffe als private Helfer in
``routers/auth.py``. Mit der IServ-Anmeldung gibt es einen zweiten Weg, der
eine Sitzung erzeugt; zwei Kopien derselben Cookie-Parameter wären genau die
Art Doppelung, die später auseinanderläuft (kein Copy-and-paste).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import Request, Response
from sqlalchemy.orm import Session

from ..models import User, UserSession
from .crypto import generate_session_token

SESSION_TTL_HOURS = 72
# Konten ohne Zugangsdaten (Selbstregistrierung, ADR 0006) leben nur in
# ihrer Sitzung — sie bekommen 30 Tage, gleitend verlängert.
CREDENTIALLESS_TTL_DAYS = 30
COOKIE_NAME = "session"


def ttl_for(user: User) -> timedelta:
    """Sitzungsdauer je Konto: 72 h, ohne Zugangsdaten 30 Tage."""
    if user.is_credentialless:
        return timedelta(days=CREDENTIALLESS_TTL_DAYS)
    return timedelta(hours=SESSION_TTL_HOURS)


def maybe_extend(sess: UserSession, user: User, now: datetime) -> bool:
    """Gleitende Verlängerung für Konten ohne Zugangsdaten.

    Höchstens ein Schreibzugriff pro Tag: verlängert nur, wenn weniger als
    ``CREDENTIALLESS_TTL_DAYS - 1`` Tage übrig sind. Kein Commit.
    """
    if not user.is_credentialless:
        return False
    full = ttl_for(user)
    if sess.expires_at - now >= full - timedelta(days=1):
        return False
    sess.expires_at = now + full
    return True


def create(db: Session, user: User, request: Request) -> str:
    """Server-seitige Sitzung anlegen und ihr Token zurückgeben.

    Kein Commit — der Aufrufer schließt die Transaktion ab, sobald auch der
    Audit-Eintrag steht.
    """
    token = generate_session_token()
    db.add(
        UserSession(
            token=token,
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + ttl_for(user),
            user_agent=request.headers.get("user-agent"),
        )
    )
    return token


def set_cookie(response: Response, token: str, user: User | None = None) -> None:
    """Sitzungs-Cookie setzen (HttpOnly, SameSite=Lax).

    ``Secure`` ergänzt ``SecurityHeadersMiddleware`` für alle Cookies, sobald
    die Anfrage über https kam; über http (Setup-Wizard per IP) bleibt es weg.

    Mit ``user`` richtet sich ``max_age`` nach ``ttl_for`` (30 Tage für
    Konten ohne Zugangsdaten), sonst 72 h.
    """
    max_age = int(ttl_for(user).total_seconds()) if user is not None else SESSION_TTL_HOURS * 3600
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=max_age,
    )
