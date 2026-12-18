"""Invite- und Reset-Tokens.

Zwei Funktionen pro Kind:
- ``issue_*`` legt einen Token an, gibt den Plain-Wert genau einmal zurück
- ``redeem`` verifiziert + invalidiert + sorgt für Replay-Schutz

Replay-Schutz: bei erfolgreicher Einlösung werden alle anderen
offenen Tokens desselben Users + Kind ebenfalls auf used markiert.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import UserToken
from . import crypto, settings

INVITE_DEFAULT_HOURS = 24 * 7
RESET_DEFAULT_HOURS = 24 * 7


def _ttl_hours(db: Session, kind: str) -> int:
    """TTL aus app_settings — vom Admin im UI änderbar."""
    if kind == "invite":
        return int(settings.get_scalar(db, "user_token_invite_ttl_hours", INVITE_DEFAULT_HOURS))
    return int(settings.get_scalar(db, "user_token_reset_ttl_hours", RESET_DEFAULT_HOURS))


def issue(
    db: Session,
    *,
    user_id: int,
    kind: str,
    created_by: int | None = None,
) -> tuple[str, datetime]:
    """Erzeuge ein Token. Returns (plain_token, expires_at).

    Plain-Token wird NUR an den Caller zurückgegeben, niemals geloggt.
    DB speichert ausschließlich den SHA-256-Hex.
    """
    if kind not in ("invite", "password_reset"):
        raise ValueError(f"Ungültige Kind: {kind!r}")
    plain, token_hash = crypto.generate_user_token()
    hours = _ttl_hours(db, kind)
    expires_at = datetime.now(timezone.utc) + timedelta(hours=hours)
    db.add(
        UserToken(
            user_id=user_id,
            token_hash=token_hash,
            kind=kind,
            expires_at=expires_at,
            created_by=created_by,
        )
    )
    return plain, expires_at


def redeem(db: Session, *, plain: str, kind: str) -> UserToken | None:
    """Löse einen Plain-Token ein.

    Returns:
        UserToken-Row, wenn gültig; sonst ``None``. Bei Erfolg setzt die
        Funktion ``used_at`` und invalidiert alle anderen offenen Tokens
        desselben (user, kind)-Paares.
    """
    token_hash = crypto.sha256_hex(plain)
    now = datetime.now(timezone.utc)
    row = db.execute(
        select(UserToken).where(UserToken.token_hash == token_hash)
    ).scalar_one_or_none()
    if row is None or row.kind != kind:
        return None
    if row.used_at is not None or row.expires_at <= now:
        return None

    # Replay-Schutz: alle anderen offenen Tokens desselben User+Kind invalidieren.
    db.execute(
        update(UserToken)
        .where(
            UserToken.user_id == row.user_id,
            UserToken.kind == kind,
            UserToken.used_at.is_(None),
            UserToken.id != row.id,
        )
        .values(used_at=now)
    )
    row.used_at = now
    return row
