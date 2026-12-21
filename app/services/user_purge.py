"""Konten sperren, wiederherstellen und endgültig löschen.

Zwei Stufen:

1. **Löschen** (Soft-Delete, ``routers/admin.delete_user``) bzw. Deaktivieren
   ruft ``deactivate_access``: Sitzungen enden, API-Tokens und
   OAuth-Verbindungen werden widerrufen, offene Sendungen geschlossen.
   Freigaben liefert die App nicht mehr aus (``services.shares``). Daten und
   Dateien bleiben in der Papierkorb-Frist erhalten; ``restore`` holt das
   Konto zurück.
2. **Endgültig löschen** (``purge``): von Hand durch einen Admin oder vom
   Nachtlauf nach Ablauf der Frist. Erst die DB in einer Transaktion
   (Rest per ``ON DELETE CASCADE``), nach dem Commit die Dateien
   (``remove_files``). Was dabei liegen bleibt, räumt
   ``sweep_orphan_page_dirs`` in der nächsten Nacht weg.

Alle Funktionen außer ``remove_files``/``sweep_orphan_page_dirs`` committen
nicht — das tut der Aufrufer.
"""
from __future__ import annotations

import logging
import shutil
import uuid as uuid_pkg
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from ..exceptions import AppError, Conflict
from ..models import (
    ApiToken,
    AppSetting,
    AuditLog,
    Folder,
    Link,
    OAuthAuthorizationCode,
    Page,
    PageShare,
    PageVersion,
    ScormAttempt,
    ShareResponse,
    Tag,
    Transfer,
    TransferPackage,
    User,
    UserBackup,
    UserSession,
)
from . import backups as backups_service
from . import knowledge as knowledge_service
from . import links as links_service
from . import settings as settings_repo
from . import storage
from . import transfers as transfers_service

log = logging.getLogger(__name__)

DEFAULT_TRASH_DAYS = 30
TRASH_DAYS_MIN = 1
TRASH_DAYS_MAX = 365
# Verzeichnisse ohne Seite erst nach so langer Ruhe löschen: Ein Upload oder
# Import legt das Verzeichnis an, bevor die Zeile committet ist.
ORPHAN_MIN_AGE = timedelta(hours=24)
# Diese Schlüssel können Personendaten tragen (E-Mail, Namen, Titel, Notizen).
PERSONAL_PAYLOAD_KEYS = ("email", "to", "changes", "old", "new", "note", "title", "subject")
ANONYMIZED = {"anonymized": True}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def trash_days(db: Session) -> int:
    """Papierkorb-Frist (Seiten, Ordner, Tags, Konten) in Tagen."""
    try:
        days = int(
            settings_repo.get_scalar(db, "cleanup_soft_delete_days", DEFAULT_TRASH_DAYS)
            or DEFAULT_TRASH_DAYS
        )
    except (TypeError, ValueError):
        return DEFAULT_TRASH_DAYS
    return max(TRASH_DAYS_MIN, days)


def purge_at(db: Session, user: User) -> datetime | None:
    """Zeitpunkt, ab dem der Nachtlauf das Konto endgültig löscht."""
    if user.deleted_at is None:
        return None
    return user.deleted_at + timedelta(days=trash_days(db))


def confirm_label(user: User) -> str:
    """Was der Admin zur Bestätigung abtippt."""
    return user.email or f"Konto #{user.id}"


def _normalize(value: str | None) -> str:
    return (value or "").strip().lower()


# ---------------------------------------------------------------------------
# Stufe 1
# ---------------------------------------------------------------------------

def deactivate_access(db: Session, user_id: int, *, keep_sessions: bool = False) -> dict:
    """Zugänge eines gelöschten oder deaktivierten Kontos beenden.

    ``keep_sessions`` lässt die Sitzungen stehen — für Konten, die wegen
    Ablauf gesperrt werden und über ihre Sitzung noch an die Sicherung
    kommen sollen (``services.account_expiry``).
    """
    now = _now()
    sessions = 0
    if not keep_sessions:
        sessions = db.execute(
            delete(UserSession).where(UserSession.user_id == user_id)
        ).rowcount or 0
    tokens = db.execute(
        update(ApiToken)
        .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
        .values(revoked_at=now)
    ).rowcount or 0
    db.execute(
        delete(OAuthAuthorizationCode).where(OAuthAuthorizationCode.user_id == user_id)
    )
    closed = transfers_service.close_pending_for_user(db, user_id)
    return {
        "sessions_ended": int(sessions),
        "tokens_revoked": int(tokens),
        "transfers_closed": closed,
    }


def restore(db: Session, user: User) -> None:
    """Soft-gelöschtes Konto zurückholen (Seiten und Freigaben gleich mit)."""
    if user.deleted_at is None:
        raise Conflict("NOT_DELETED", "Dieses Konto ist nicht gelöscht.")
    if user.email:
        taken = db.execute(
            select(User.id).where(
                func.lower(User.email) == user.email.lower(),
                User.deleted_at.is_(None),
                User.id != user.id,
            )
        ).first()
        if taken:
            raise Conflict(
                "EMAIL_TAKEN",
                "Die E-Mail-Adresse gehört inzwischen einem anderen Konto. "
                "Ändere sie dort zuerst, dann kannst du dieses Konto wiederherstellen.",
            )
    if user.iserv_uuid:
        taken = db.execute(
            select(User.id).where(
                User.iserv_uuid == user.iserv_uuid,
                # Eindeutig je Gruppe (Migration 0039).
                func.coalesce(User.group_id, 0) == (user.group_id or 0),
                User.deleted_at.is_(None),
                User.id != user.id,
            )
        ).first()
        if taken:
            raise Conflict(
                "ISERV_TAKEN",
                "Das IServ-Konto ist inzwischen mit einem anderen Konto verknüpft. "
                "Löse die Verknüpfung dort zuerst.",
            )
    user.deleted_at = None
    # Ein wegen Ablauf gesperrtes Konto bleibt gesperrt, bis ein Admin das
    # Ablaufdatum ändert (``account_expiry.set_valid_until``).
    user.is_active = user.expired_at is None


# ---------------------------------------------------------------------------
# Vorschau
# ---------------------------------------------------------------------------

@dataclass
class PurgeCounts:
    pages: int = 0
    page_versions: int = 0
    storage_bytes: int = 0
    folders: int = 0
    tags: int = 0
    shares: int = 0
    responses: int = 0
    scorm_attempts: int = 0
    backups: int = 0
    backup_bytes: int = 0
    transfers_pending_sent: int = 0
    transfers_pending_received: int = 0
    api_tokens: int = 0
    links: int = 0
    knowledge: int = 0


@dataclass
class PurgeResult:
    user_id: int
    counts: PurgeCounts
    page_uuids: list[uuid_pkg.UUID] = field(default_factory=list)
    package_uuids: list[uuid_pkg.UUID] = field(default_factory=list)
    backup_uuids: list[uuid_pkg.UUID] = field(default_factory=list)
    link_uuids: list[uuid_pkg.UUID] = field(default_factory=list)
    audit_rows_anonymized: int = 0
    files_removed: int = 0


def _count(db: Session, stmt) -> int:
    return int(db.execute(stmt).scalar_one() or 0)


def counts(db: Session, user_id: int) -> PurgeCounts:
    """Was am Konto hängt (Papierkorb-Inhalte eingeschlossen)."""
    page_ids = select(Page.id).where(Page.user_id == user_id)
    share_ids = select(PageShare.id).where(PageShare.user_id == user_id)
    response_ids = select(ShareResponse.id).where(ShareResponse.share_id.in_(share_ids))
    return PurgeCounts(
        pages=_count(db, select(func.count(Page.id)).where(Page.user_id == user_id)),
        page_versions=_count(
            db, select(func.count(PageVersion.id)).where(PageVersion.page_id.in_(page_ids))
        ),
        storage_bytes=_count(
            db,
            select(func.coalesce(func.sum(Page.storage_bytes), 0)).where(
                Page.user_id == user_id
            ),
        ),
        folders=_count(db, select(func.count(Folder.id)).where(Folder.user_id == user_id)),
        tags=_count(db, select(func.count(Tag.id)).where(Tag.user_id == user_id)),
        shares=_count(db, select(func.count(PageShare.id)).where(PageShare.user_id == user_id)),
        responses=_count(
            db, select(func.count(ShareResponse.id)).where(ShareResponse.share_id.in_(share_ids))
        ),
        scorm_attempts=_count(
            db,
            select(func.count(ScormAttempt.id)).where(
                ScormAttempt.response_id.in_(response_ids)
            ),
        ),
        backups=_count(
            db,
            select(func.count(UserBackup.id)).where(
                UserBackup.user_id == user_id, UserBackup.status != "deleted"
            ),
        ),
        backup_bytes=_count(
            db,
            select(func.coalesce(func.sum(UserBackup.size_bytes), 0)).where(
                UserBackup.user_id == user_id, UserBackup.status != "deleted"
            ),
        ),
        transfers_pending_sent=_count(
            db,
            select(func.count(Transfer.id)).where(
                Transfer.sender_id == user_id, Transfer.status == "pending"
            ),
        ),
        transfers_pending_received=_count(
            db,
            select(func.count(Transfer.id)).where(
                Transfer.recipient_id == user_id, Transfer.status == "pending"
            ),
        ),
        api_tokens=_count(
            db,
            select(func.count(ApiToken.id)).where(
                ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None)
            ),
        ),
        links=_count(db, select(func.count(Link.id)).where(Link.user_id == user_id)),
        knowledge=knowledge_service.count_all(db, user_id),
    )


# ---------------------------------------------------------------------------
# Stufe 2
# ---------------------------------------------------------------------------

def check_purgeable(user: User, *, actor_id: int | None) -> None:
    if user.is_system:
        raise Conflict("SYSTEM_USER", "System-Konten lassen sich nicht löschen.")
    if actor_id is not None and actor_id == user.id:
        raise Conflict("SELF_ACTION_BLOCKED", "Du kannst dein eigenes Konto nicht löschen.")
    if user.deleted_at is None:
        raise Conflict(
            "NOT_DELETED",
            "Lösche das Konto zuerst. Endgültig löschen geht nur aus dem Papierkorb.",
        )


def check_confirmation(user: User, confirm: str | None) -> None:
    if _normalize(confirm) != _normalize(confirm_label(user)):
        raise AppError(
            422,
            "CONFIRM_MISMATCH",
            f"Zum Bestätigen genau „{confirm_label(user)}“ eingeben.",
            field="confirm",
        )


def anonymize_audit(db: Session, user: User) -> int:
    """Personendaten des Kontos aus dem Audit-Log entfernen.

    ``action``, Zeit, ``target_type`` und ``target_id`` bleiben stehen.
    """
    linked = [
        AuditLog.actor_user_id == user.id,
        (AuditLog.target_type == "user") & (AuditLog.target_id == user.id),
    ]
    if user.email:
        email = user.email.lower()
        linked += [
            func.lower(AuditLog.payload["email"].astext) == email,
            func.lower(AuditLog.payload["to"].astext) == email,
        ]
    rows = db.execute(select(AuditLog).where(or_(*linked))).scalars().all()

    needles = [
        n.lower()
        for n in (user.email, user.first_name, user.last_name)
        if n and len(n.strip()) >= 3
    ]
    for row in rows:
        row.ip = None
        row.user_agent = None
        payload = dict(row.payload or {})
        for key in PERSONAL_PAYLOAD_KEYS:
            payload.pop(key, None)
        payload["anonymized"] = True
        text = str(payload).lower()
        if any(n.strip() in text for n in needles):
            payload = dict(ANONYMIZED)
        row.payload = payload
    return len(rows)


def purge(db: Session, user: User, *, actor_id: int | None, trigger: str) -> PurgeResult:
    """Konto samt allem, was daran hängt, aus der DB löschen. Caller commitet.

    Danach ``remove_files(result)`` aufrufen — erst nach dem Commit, damit
    eine zurückgerollte Transaktion keine Dateien kostet.
    """
    from . import audit

    check_purgeable(user, actor_id=actor_id)
    uid = user.id
    result = PurgeResult(user_id=uid, counts=counts(db, uid))
    result.page_uuids = list(
        db.execute(select(Page.uuid).where(Page.user_id == uid)).scalars().all()
    )
    result.package_uuids = list(
        db.execute(
            select(TransferPackage.uuid).where(TransferPackage.sender_id == uid)
        ).scalars().all()
    )
    result.backup_uuids = list(
        db.execute(select(UserBackup.uuid).where(UserBackup.user_id == uid)).scalars().all()
    )
    # Linksammlung: Zeilen fallen über die Fremdschlüssel weg, die Bilder nicht.
    result.link_uuids = list(
        db.execute(select(Link.uuid).where(Link.user_id == uid)).scalars().all()
    )

    transfers_service.close_pending_for_user(db, uid)
    result.audit_rows_anonymized = anonymize_audit(db, user)
    db.execute(update(AppSetting).where(AppSetting.updated_by == uid).values(updated_by=None))
    db.flush()
    db.expunge(user)
    db.execute(delete(User).where(User.id == uid).execution_options(synchronize_session=False))

    audit.write(
        db,
        action="user.purged",
        actor_user_id=actor_id,
        target_type="user",
        target_id=uid,
        payload={"trigger": trigger, **asdict(result.counts)},
    )
    return result


def _inside_upload_root(path: Path) -> bool:
    try:
        return path.resolve().is_relative_to(storage.UPLOAD_ROOT.resolve())
    except OSError:
        return False


def _unlink(path: Path) -> bool:
    if not _inside_upload_root(path) or not path.exists():
        return False
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        return True
    except OSError:
        log.exception("Datei %s ließ sich nicht löschen", path)
        return False


def remove_files(result: PurgeResult) -> int:
    """Dateien eines gelöschten Kontos entfernen. Fehler nur ins Log."""
    removed = 0
    for page_uuid in result.page_uuids:
        removed += _unlink(storage.UPLOAD_ROOT / str(page_uuid))
    for package_uuid in result.package_uuids:
        removed += _unlink(
            transfers_service.transfer_dir() / f"{package_uuid}{transfers_service.PACKAGE_SUFFIX}"
        )
    for backup_uuid in result.backup_uuids:
        base = backups_service.backup_dir()
        for name in (f"{backup_uuid}.zip", f"{backup_uuid}.links.json", f".{backup_uuid}.zip.tmp"):
            removed += _unlink(base / name)
    for link_uuid in result.link_uuids:
        removed += _unlink(links_service.link_dir(link_uuid))
    result.files_removed = removed
    return removed


# ---------------------------------------------------------------------------
# Nachtlauf
# ---------------------------------------------------------------------------

def due_user_ids(db: Session, now: datetime | None = None) -> list[int]:
    """Soft-gelöschte Konten, deren Papierkorb-Frist abgelaufen ist."""
    cutoff = (now or _now()) - timedelta(days=trash_days(db))
    return list(
        db.execute(
            select(User.id).where(
                User.deleted_at.is_not(None),
                User.deleted_at < cutoff,
                User.is_system.is_(False),
            ).order_by(User.id)
        ).scalars().all()
    )


def purge_due(now: datetime | None = None) -> dict:
    """Fällige Konten löschen — jedes in eigener Transaktion."""
    from ..db import SessionLocal

    with SessionLocal() as db:
        ids = due_user_ids(db, now)
    purged = failed = files = 0
    for uid in ids:
        try:
            with SessionLocal() as db:
                user = db.get(User, uid)
                if user is None:
                    continue
                result = purge(db, user, actor_id=None, trigger="scheduled")
                db.commit()
            files += remove_files(result)
            purged += 1
        except Exception:
            failed += 1
            log.exception("Konto %s ließ sich nicht endgültig löschen", uid)
    return {"users_purged": purged, "users_purge_failed": failed, "user_files_deleted": files}


def _is_uuid(name: str) -> bool:
    try:
        return str(uuid_pkg.UUID(name)) == name
    except ValueError:
        return False


def _newest_mtime(path: Path) -> float:
    newest = path.stat().st_mtime
    try:
        for child in path.iterdir():
            newest = max(newest, child.stat().st_mtime)
    except OSError:
        pass
    return newest


def sweep_orphan_page_dirs(db: Session, now: datetime | None = None, *, dry_run: bool = False) -> int:
    """Seitenverzeichnisse ohne ``pages``-Zeile löschen (älter als 24 h).

    Angefasst werden nur Namen, die eine UUID sind; ``_backups``,
    ``_transfers``, ``_branding`` und alles mit ``_`` bleibt.
    ``dry_run`` zählt nur.
    """
    root = storage.UPLOAD_ROOT
    if not root.is_dir():
        return 0
    known = {str(u) for u in db.execute(select(Page.uuid)).scalars().all()}
    limit = ((now or _now()) - ORPHAN_MIN_AGE).timestamp()
    count = 0
    for entry in root.iterdir():
        name = entry.name
        if name.startswith("_") or not entry.is_dir() or not _is_uuid(name) or name in known:
            continue
        try:
            if _newest_mtime(entry) > limit:
                continue
        except OSError:
            continue
        if dry_run:
            count += 1
        elif _unlink(entry):
            count += 1
    return count
