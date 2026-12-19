"""``sk_``-Tokens für M2M-Zugriffe.

DB-Lookup nutzt nur den SHA-256-Hex; ``use_count`` und ``last_used_at``
werden atomic via UPDATE…RETURNING aktualisiert (vermeidet Race-Conditions
zwischen parallelen Requests desselben Tokens). ``revoked_at`` ist ein
Soft-Delete und wird streng getrennt von ``expires_at`` geprüft, damit
das UI „abgelaufen" und „widerrufen" unterschiedlich anzeigen kann.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import ApiToken
from . import crypto
from . import settings as settings_repo

# Legacy-Wildcard für Tokens aus v0.1.6 (siehe Migration 0006).
WILDCARD = "*"

# Erinnerungs-Schwelle für den "demnächst ablaufend"-Bereich der Dashboard-
# Sidebar (Spiegel zu visibility.EXPIRING_SOON_DAYS, fachlich entkoppelt).
EXPIRING_SOON_DAYS = 14

DISABLED_CODE = "API_TOKENS_DISABLED"
DISABLED_MESSAGE = (
    "API-Tokens sind auf dieser Instanz abgeschaltet. Bitte wende dich an "
    "die Administration."
)


def is_enabled(db: Session) -> bool:
    """Instanzweiter Schalter ``api_tokens_enabled`` (Standard an)."""
    return bool(settings_repo.get_scalar(db, "api_tokens_enabled", True))


def ensure_enabled(db: Session) -> None:
    """403 ``API_TOKENS_DISABLED``, wenn API-Tokens abgeschaltet sind."""
    if not is_enabled(db):
        raise AppError(403, DISABLED_CODE, DISABLED_MESSAGE)


def resource_matches(resource: str, request_path: str) -> bool:
    """Gehört der Request-Pfad zur gebundenen Ressource (RFC 8707)?

    Der Host ist durch ``share_host`` festgelegt; verglichen wird der Pfad
    der Ressourcen-URL, z. B. ``/api/v1/mcp``.
    """
    path = urlsplit(resource).path.rstrip("/") or "/"
    return (request_path.rstrip("/") or "/") == path


def create(
    db: Session,
    *,
    user_id: int,
    name: str,
    scopes: list[str] | None = None,
    expires_at: datetime | None = None,
) -> tuple[ApiToken, str]:
    """Erzeuge einen neuen Token. Klartext wird genau einmal zurückgegeben.

    ``scopes`` ist die JSONB-Liste. ``None`` fällt
    auf ``["*"]`` zurück (Legacy-Wildcard, vor Etappe C in Use).
    """
    plaintext, prefix, token_hash = crypto.generate_api_token()
    row = ApiToken(
        user_id=user_id,
        name=name,
        token_hash=token_hash,
        prefix=prefix,
        scopes=scopes or [WILDCARD],
        expires_at=expires_at,
    )
    db.add(row)
    db.flush()  # damit ``row.id`` gesetzt ist
    return row, plaintext


def lookup_with_diagnostics(
    db: Session, plaintext: str
) -> tuple[ApiToken | None, str]:
    """Wie ``lookup_active``, gibt aber zusätzlich den ``reason`` zurück.

    Werte für ``reason``:

    - ``'ok'`` — Token aktiv (Caller soll ``use_count`` incrementen)
    - ``'no_prefix'`` — kein ``sk_``-Prefix, könnte ein anderer Bearer sein
    - ``'not_found'`` — Hash unbekannt
    - ``'revoked'`` — Token wurde widerrufen
    - ``'expired'`` — ``expires_at`` liegt in der Vergangenheit
    """
    if not plaintext.startswith(crypto.API_TOKEN_PREFIX):
        return None, "no_prefix"
    token_hash = crypto.sha256_hex(plaintext)
    row = db.execute(
        select(ApiToken).where(ApiToken.token_hash == token_hash)
    ).scalar_one_or_none()
    if row is None:
        return None, "not_found"
    now = datetime.now(timezone.utc)
    if row.revoked_at is not None:
        return row, "revoked"
    if row.expires_at is not None and row.expires_at <= now:
        return row, "expired"
    return row, "ok"


def increment_use(db: Session, token: ApiToken) -> None:
    """Atomic ``use_count += 1, last_used_at = NOW()`` per UPDATE-Statement."""
    now = datetime.now(timezone.utc)
    db.execute(
        update(ApiToken)
        .where(ApiToken.id == token.id)
        .values(use_count=ApiToken.use_count + 1, last_used_at=now)
    )
    db.refresh(token)
    from . import usage  # spät: usage importiert Modelle

    usage.add("api_requests", 1, user_id=token.user_id)


def lookup_active(db: Session, plaintext: str) -> ApiToken | None:
    """Finde ein **aktives** Token (nicht widerrufen, nicht abgelaufen).

    Bei Erfolg wird atomic ``use_count += 1`` und ``last_used_at = NOW()``
    geschrieben — ein einzelnes UPDATE-Statement, kein ORM-Roundtrip.

    Diese Convenience-Funktion ignoriert die Diagnostics — wenn der Caller
    zwischen ``expired`` und ``revoked`` unterscheiden möchte (z. B. für
    Audit-Events), verwendet er ``lookup_with_diagnostics`` direkt.
    """
    row, reason = lookup_with_diagnostics(db, plaintext)
    if reason != "ok":
        return None
    assert row is not None  # narrow für mypy
    increment_use(db, row)
    return row


def get_expiring_soon(
    db: Session,
    user_id: int,
    days: int = EXPIRING_SOON_DAYS,
    limit: int = 5,
    now: datetime | None = None,
) -> list[ApiToken]:
    """Bis zu ``limit`` eigene Tokens, die in den nächsten ``days`` Tagen ablaufen.

    Filter:
    - ``user_id`` — strikt eigene Tokens („Eigentum").
    - ``revoked_at IS NULL`` — Widerrufene gehören nicht in die Erinnerung.
    - ``expires_at IS NOT NULL`` und in ``(now, now + days]`` — unbegrenzte
      und bereits abgelaufene Tokens bleiben draußen.

    Sortiert aufsteigend nach Restdauer (zuerst die am dringensten ablaufenden).
    """
    base = now or datetime.now(timezone.utc)
    cutoff = base + timedelta(days=days)
    return (
        db.execute(
            select(ApiToken)
            .where(
                ApiToken.user_id == user_id,
                # OAuth-Verbindungen rotieren stündlich — keine Erinnerung.
                ApiToken.oauth_client_id.is_(None),
                ApiToken.revoked_at.is_(None),
                ApiToken.expires_at.is_not(None),
                ApiToken.expires_at > base,
                ApiToken.expires_at <= cutoff,
            )
            .order_by(ApiToken.expires_at.asc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def revoke(db: Session, token_id: int, user_id: int) -> bool:
    """Setze ``revoked_at`` (Soft-Delete). Returns False, wenn nicht gefunden."""
    row = db.get(ApiToken, token_id)
    if row is None or row.user_id != user_id:
        return False
    if row.revoked_at is None:
        row.revoked_at = datetime.now(timezone.utc)
    return True
