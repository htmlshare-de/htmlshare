"""Audit-Log-Service.

Eine zentrale Schreibstelle, damit das Action-Vokabular konsistent bleibt
und Aufrufer keine Tippfehler einbauen. Sensible Werte (Passwoerter,
Token-Klartexte, Token-Hashes) dürfen niemals im Payload landen.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Request
from sqlalchemy import delete
from sqlalchemy.orm import Session

from ..models import AuditLog
from . import crypto
from . import settings as settings_repo

# Obergrenze für ``audit_retention_days`` (10 Jahre).
RETENTION_MAX_DAYS = 3650


def write(
    db: Session,
    *,
    action: str,
    actor_user_id: int | None = None,
    target_type: str | None = None,
    target_id: int | None = None,
    payload: dict[str, Any] | None = None,
    request: Request | None = None,
    group_id: int | None = None,
) -> None:
    """Audit-Eintrag schreiben.

    Die DB-Transaktion bleibt offen — Caller commit'et nach erfolgreichem
    Hauptvorgang (so wird ein fehlgeschlagener Login auch nicht persistiert,
    wenn vorher etwas crasht). IP wird gehasht.

    ``group_id`` (ADR 0010): ohne Angabe die Gruppe des Ziel-Kontos, sonst
    die des Handelnden. Ohne Gruppen bleibt die Spalte leer.
    """
    if group_id is None:
        from . import groups

        group_id = groups.audit_group_id(
            db, actor_user_id=actor_user_id, target_type=target_type, target_id=target_id
        )
    ip = None
    ua = None
    if request is not None:
        client_ip = (
            request.headers.get("x-forwarded-for", "").split(",")[0].strip()
            or (request.client.host if request.client else None)
        )
        ip = crypto.hash_ip(client_ip)
        ua = request.headers.get("user-agent")
        # Anfragen per API-Token (deps._from_bearer) bekommen ``via: api`` und
        # die Token-ID (ADR 0009).
        # Ohne Eintrag kam die Änderung aus der Oberfläche.
        if getattr(request.state, "hs_auth_via", None) == "api":
            payload = dict(payload or {})
            payload.setdefault("via", "api")
            payload.setdefault("token_id", getattr(request.state, "hs_token_id", None))

    db.add(
        AuditLog(
            action=action,
            actor_user_id=actor_user_id,
            target_type=target_type,
            target_id=target_id,
            payload=payload,
            ip=ip,
            user_agent=ua,
            group_id=group_id,
        )
    )


def retention_days(db: Session) -> int:
    """Löschfrist in Tagen; 0 (Standard) heißt: nie löschen."""
    try:
        days = int(settings_repo.get_scalar(db, "audit_retention_days", 0) or 0)
    except (TypeError, ValueError):
        return 0
    return max(0, days)


def cleanup(db: Session, now: datetime | None = None) -> dict:
    """Einträge löschen, die älter als die Löschfrist sind.

    Ein Eintrag von genau ``audit_retention_days`` Tagen bleibt stehen;
    gelöscht wird nur, was echt älter ist. Ein Bulk-DELETE auf
    ``occurred_at`` (Index ``ix_audit_log_occurred_at``), kein eigener
    Audit-Eintrag — die Zahl steht im Log des Aufräumlaufs.
    """
    days = retention_days(db)
    if days <= 0:
        return {"expired_audit_log": 0}
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    result = db.execute(
        delete(AuditLog)
        .where(AuditLog.occurred_at < cutoff)
        .execution_options(synchronize_session=False)
    )
    return {"expired_audit_log": int(result.rowcount or 0)}
