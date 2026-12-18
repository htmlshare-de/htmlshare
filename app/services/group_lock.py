"""Notschalter „Gruppe sperren“.

Zwei Stufen, beide ohne Verlust zurückzunehmen:

- ``readonly`` — Mitglieder melden sich an und lesen, ändern aber nichts
  (Browser, API-Token, MCP, Partner-App). Öffentliche Freigaben und
  „Eingaben speichern“ laufen weiter.
- ``offline`` — dazu antworten die öffentlichen Freigaben der Gruppe mit
  einer Hinweisseite (503), auch „Eingaben speichern“.

Die Sperre hält nur an. Sie widerruft keine Tokens, beendet keine Sitzung,
löscht nichts und ändert kein Kürzel: Nach dem Entsperren ist alles wie
vorher, jede Adresse eingeschlossen.

Gefragt wird bei jeder ausgelieferten Datei. Die gesperrten Gruppen liegen
deshalb im Arbeitsspeicher, höchstens ``CACHE_SECONDS`` alt; ``lock`` und
``unlock`` leeren den Vorrat sofort. Solange keine Gruppe gesperrt ist,
kostet die Frage keine Abfrage. Sind Gruppen ausgeschaltet, ruht alles.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..exceptions import AppError, ValidationError
from ..models import Group, User
from . import settings as settings_repo

READONLY, OFFLINE = "readonly", "offline"
MODES = (READONLY, OFFLINE)
NOTE_MAX = 500
CACHE_SECONDS = 30.0
RETRY_AFTER_SECONDS = 3600

LABELS = {READONLY: "Nur lesen", OFFLINE: "Offline"}

_cache: dict[int, str] | None = None
_cache_at = 0.0


def invalidate() -> None:
    global _cache
    _cache = None


def modes(db: Session) -> dict[int, str]:
    """Gesperrte Gruppen als ``{gid: stufe}``; leer ohne Gruppen."""
    global _cache, _cache_at
    now = time.monotonic()
    if _cache is not None and now - _cache_at < CACHE_SECONDS:
        return _cache
    loaded: dict[int, str] = {}
    if settings_repo.get_scalar(db, "groups_enabled", False):
        loaded = {
            gid: mode
            for gid, mode in db.execute(
                select(Group.id, Group.lock_mode).where(Group.lock_mode.is_not(None))
            ).all()
            if mode in MODES
        }
    _cache, _cache_at = loaded, now
    return loaded


def mode(db: Session, gid: int | None) -> str | None:
    if gid is None:
        return None
    return modes(db).get(gid)


def mode_of_user(db: Session, user: User | None) -> str | None:
    return mode(db, user.group_id) if user is not None else None


def mode_of_user_id(db: Session, user_id: int | None) -> str | None:
    """Stufe der Gruppe eines Kontos. Ohne gesperrte Gruppe keine Abfrage."""
    locked = modes(db)
    if not locked or user_id is None:
        return None
    gid = db.execute(select(User.group_id).where(User.id == user_id)).scalar_one_or_none()
    return locked.get(gid) if gid is not None else None


def is_offline(db: Session, owner_id: int | None) -> bool:
    """Freigaben dieses Kontos zeigen gerade die Hinweisseite."""
    return mode_of_user_id(db, owner_id) == OFFLINE


def blocks_writes(db: Session, user: User | None) -> bool:
    """Darf dieses Konto gerade nichts ändern? Superadmins sind ausgenommen."""
    if user is None or user.role == "superadmin":
        return False
    return mode(db, user.group_id) is not None


def locked_error() -> AppError:
    return AppError(
        423,
        "GROUP_LOCKED",
        "Deine Schule ist vorübergehend im Lesemodus. Du kannst alles ansehen, "
        "aber gerade nichts ändern. Bitte wende dich an die Administration.",
    )


def ensure_writable(db: Session, user: User | None) -> None:
    if blocks_writes(db, user):
        raise locked_error()


def paused_group_ids(db: Session) -> list[int]:
    """Gruppen, für deren Konten Jobs keine Benachrichtigungen verschicken."""
    return sorted(modes(db))


# --- Setzen -------------------------------------------------------------------


def lock(db: Session, group: Group, *, mode: str, note: str, actor_id: int | None) -> dict:
    """Gruppe sperren oder die Stufe wechseln. Gibt die Änderungen zurück."""
    if mode not in MODES:
        raise ValidationError("Bitte „Nur lesen“ oder „Offline“ wählen.", field="mode")
    note = (note or "").strip()
    if len(note) > NOTE_MAX:
        raise ValidationError(f"Der Grund darf höchstens {NOTE_MAX} Zeichen haben.", field="note")
    changes: dict = {}
    if group.lock_mode != mode:
        changes["mode"] = {"old": group.lock_mode, "new": mode}
    if (group.lock_note or "") != note:
        changes["note"] = {"old": group.lock_note or "", "new": note}
    if group.lock_mode is None:
        group.locked_at = datetime.now(timezone.utc)
        group.locked_by = actor_id
    group.lock_mode = mode
    group.lock_note = note
    db.flush()
    invalidate()
    return changes


def unlock(db: Session, group: Group) -> dict:
    """Sperre aufheben. Gibt den früheren Stand zurück (leer = war nicht gesperrt)."""
    if group.lock_mode is None:
        return {}
    before = {
        "mode": group.lock_mode,
        "note": group.lock_note or "",
        "locked_at": group.locked_at.isoformat() if group.locked_at else None,
    }
    group.lock_mode = None
    group.locked_at = None
    group.locked_by = None
    group.lock_note = ""
    db.flush()
    invalidate()
    return before
