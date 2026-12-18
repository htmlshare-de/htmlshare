"""Versand an Kolleg:innen (Postkorb).

Senden baut **einmal** ein Paket (``services.packages``) als Schnappschuss
und legt pro Empfänger:in eine ``Transfer``-Zeile an. Annehmen spielt das
Paket in das Konto der Empfängerin ein — danach ist die Kopie vollständig
ihre eigene. Ändert oder löscht der Absender das Original, bleibt die
Sendung unverändert.

Lebenszyklus: ``pending`` → ``accepted`` | ``declined`` | ``withdrawn`` |
``expired``. Überfällige Sendungen werden beim Senden/Lesen und täglich im
``cleanup`` auf ``expired`` gesetzt. Paket-Dateien ohne offene Sendung
löscht ``cleanup`` sofort; die Zeilen bleiben als Verlauf ``HISTORY_DAYS``
über die Frist hinaus stehen.

Datenschutz: Die Empfängerliste (``directory``) zeigt nur Vor- und
Nachnamen aktiver Konten, keine E-Mail-Adressen. Fremde Sendungen sind
für Unbeteiligte 404, nicht 403.
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Iterable

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from ..exceptions import AppError, NotFound
from ..models import Transfer, TransferPackage, User
from ..schemas.import_zip import ImportSummary
from ..schemas.package import PACKAGE_SUFFIX, PackageFolder
from . import localtime
from . import audit, group_lock, group_settings, groups, packages, settings as settings_repo, storage

if TYPE_CHECKING:
    from ..deps import CurrentUser

log = logging.getLogger(__name__)

TRANSFER_DIR_NAME = "_transfers"
# So lange bleiben entschiedene Sendungen nach Ablauf der Frist im Verlauf sichtbar.
HISTORY_DAYS = 90
# Missbrauchsschutz pro Absender:in (DB-basiert — gilt auch über Neustarts
# und mehrere Worker hinweg, anders als der IP-basierte slowapi-Limiter).
SENDS_PER_HOUR = 20


def transfer_dir() -> Path:
    return storage.UPLOAD_ROOT / TRANSFER_DIR_NAME


def package_path(package: TransferPackage) -> Path:
    return transfer_dir() / f"{package.uuid}{PACKAGE_SUFFIX}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _setting_int(db: Session, key: str) -> int:
    return int(settings_repo.get_scalar(db, key, settings_repo.DEFAULTS[key]))


def is_enabled(db: Session) -> bool:
    return bool(settings_repo.get_scalar(db, "transfers_enabled", True))


def require_enabled(db: Session) -> None:
    if not is_enabled(db):
        raise AppError(
            403, "TRANSFERS_DISABLED",
            "Das Senden an Kolleg:innen ist auf diesem System ausgeschaltet.",
        )


def _eligible_recipients():
    """Filter: aktive, nicht gelöschte Nicht-System-Konten."""
    return (
        User.is_active.is_(True),
        User.deleted_at.is_(None),
        User.is_system.is_(False),
    )


# --- Empfängerliste ---------------------------------------------------------

def directory(db: Session, me: User, q: str = "", limit: int = 20) -> list[User]:
    """Empfängerliste. Mit Gruppen (ADR 0010) nur die eigene Gruppe."""
    stmt = select(User).where(
        *_eligible_recipients(), *groups.recipient_clauses(db, me), User.id != me.id
    )
    term = q.strip()
    if term:
        like = f"%{term.replace('%', '').replace('_', '')}%"
        stmt = stmt.where(
            or_(
                User.first_name.ilike(like),
                User.last_name.ilike(like),
                (User.first_name + " " + User.last_name).ilike(like),
            )
        )
    stmt = stmt.order_by(func.lower(User.last_name), func.lower(User.first_name), User.id)
    return list(db.execute(stmt.limit(limit)).scalars().all())


# --- Senden -----------------------------------------------------------------

def send(
    db: Session,
    user: CurrentUser,
    *,
    page_ids: Iterable[int],
    folder_ids: Iterable[int],
    recipient_ids: Iterable[int],
    note: str | None,
    request=None,
) -> list[Transfer]:
    """Paket bauen, ablegen und je Empfänger:in eine Sendung anlegen. Caller commitet."""
    require_enabled(db)
    # Budget „Sendungen je Konto“
    from . import throttle

    throttle.hit_budget(db, "budget_transfers", user.user)
    recipient_ids = list(dict.fromkeys(recipient_ids))
    max_recipients = _setting_int(db, "transfer_max_recipients")
    if not recipient_ids:
        raise AppError(422, "RECIPIENT_INVALID", "Bitte mindestens eine Person auswählen.", field="recipient_ids")
    if len(recipient_ids) > max_recipients:
        raise AppError(
            422, "RECIPIENT_INVALID",
            f"Höchstens {max_recipients} Empfänger:innen pro Sendung.", field="recipient_ids",
        )
    if user.id in recipient_ids:
        raise AppError(422, "RECIPIENT_INVALID", "An sich selbst kann nichts gesendet werden.", field="recipient_ids")
    recipients = db.execute(
        select(User).where(
            User.id.in_(recipient_ids),
            *_eligible_recipients(),
            # Gruppen (ADR 0010): Konten fremder Gruppen gelten als nicht erreichbar.
            *groups.recipient_clauses(db, user.user),
        )
    ).scalars().all()
    if len(recipients) != len(recipient_ids):
        raise AppError(422, "RECIPIENT_INVALID", "Mindestens eine Person ist nicht erreichbar.", field="recipient_ids")

    recent = db.execute(
        select(func.count()).select_from(TransferPackage).where(
            TransferPackage.sender_id == user.id,
            TransferPackage.created_at > _now() - timedelta(hours=1),
        )
    ).scalar_one()
    if recent >= SENDS_PER_HOUR:
        raise AppError(
            429, "TOO_MANY_TRANSFERS",
            "Zu viele Sendungen in kurzer Zeit — bitte später erneut versuchen.",
        )

    max_pending = _setting_int(db, "transfer_max_pending_per_recipient")
    expire_overdue(db)
    pending = dict(
        db.execute(
            select(Transfer.recipient_id, func.count())
            .where(Transfer.recipient_id.in_(recipient_ids), Transfer.status == "pending")
            .group_by(Transfer.recipient_id)
        ).all()
    )
    full = [r for r in recipients if pending.get(r.id, 0) >= max_pending]
    if full:
        raise AppError(
            409, "INBOX_FULL",
            f"Der Postkorb von {full[0].display_name} ist voll — bitte später erneut senden.",
        )

    built = packages.build_package(
        db, user.id,
        page_ids=page_ids, folder_ids=folder_ids,
        exported_by=user.user.display_name,
    )
    package = TransferPackage(
        sender_id=user.id,
        title=built.title[:200],
        page_count=built.page_count,
        folder_count=built.folder_count,
        size_bytes=built.size_bytes,
        unpacked_bytes=built.unpacked_bytes,
    )
    db.add(package)
    db.flush()
    target = package_path(package)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(built.path), target)
    finally:
        built.path.unlink(missing_ok=True)

    try:
        clean_note = (note or "").strip()[:500] or None
        expires_at = _now() + timedelta(days=_setting_int(db, "transfer_ttl_days"))
        transfers = []
        for r in sorted(recipients, key=lambda u: recipient_ids.index(u.id)):
            t = Transfer(
                package_id=package.id,
                sender_id=user.id,
                recipient_id=r.id,
                note=clean_note,
                status="pending",
                expires_at=expires_at,
            )
            db.add(t)
            transfers.append(t)
        db.flush()
        audit.write(
            db,
            action="transfer.sent",
            actor_user_id=user.id,
            target_type="transfer_package",
            target_id=package.id,
            payload={
                "recipients": [r.id for r in recipients],
                "pages": built.page_count,
                "folders": built.folder_count,
                "bytes": built.unpacked_bytes,
            },
            request=request,
        )
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return transfers


# --- Lesen ------------------------------------------------------------------

def expire_overdue(db: Session) -> int:
    """Überfällige offene Sendungen auf ``expired`` setzen. Caller commitet."""
    result = db.execute(
        update(Transfer)
        .where(Transfer.status == "pending", Transfer.expires_at < _now())
        .values(status="expired", decided_at=_now())
    )
    return result.rowcount or 0


def inbox(db: Session, user_id: int, status: str | None = "pending") -> list[Transfer]:
    stmt = select(Transfer).where(Transfer.recipient_id == user_id)
    if status:
        stmt = stmt.where(Transfer.status == status)
    return list(db.execute(stmt.order_by(Transfer.created_at.desc(), Transfer.id.desc())).scalars().all())


def pending_count(db: Session, user_id: int) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Transfer).where(
                Transfer.recipient_id == user_id,
                Transfer.status == "pending",
                Transfer.expires_at >= _now(),
            )
        ).scalar_one()
    )


def sent_pending_count(db: Session, user_id: int) -> int:
    """Eigene gesendete Sendungen, die noch niemand angenommen hat."""
    return int(
        db.execute(
            select(func.count()).select_from(Transfer).where(
                Transfer.sender_id == user_id,
                Transfer.status == "pending",
                Transfer.expires_at >= _now(),
            )
        ).scalar_one()
    )


def sent(db: Session, user_id: int, limit: int = 200) -> list[Transfer]:
    return list(
        db.execute(
            select(Transfer)
            .where(Transfer.sender_id == user_id)
            .order_by(Transfer.created_at.desc(), Transfer.id.desc())
            .limit(limit)
        ).scalars().all()
    )


def get_visible(db: Session, user_id: int, transfer_id: int) -> Transfer:
    t = db.get(Transfer, transfer_id)
    if t is None or user_id not in (t.sender_id, t.recipient_id):
        raise NotFound("transfer", "Diese Sendung gibt es nicht.")
    return t


def manifest_tree(db: Session, user_id: int, transfer_id: int) -> list[dict]:
    """Struktur der Sendung (Ordner/Seiten, ohne Dateien) für die Vorab-Ansicht."""
    t = get_visible(db, user_id, transfer_id)
    package = db.get(TransferPackage, t.package_id)
    path = package_path(package) if package else None
    if path is None or not path.is_file():
        raise AppError(410, "TRANSFER_PACKAGE_GONE", "Das Paket dieser Sendung ist nicht mehr vorhanden.")
    import zipfile

    with zipfile.ZipFile(path) as zf:
        manifest = packages.read_manifest(zf)

    def conv(nodes) -> list[dict]:
        out = []
        for n in nodes:
            if isinstance(n, PackageFolder):
                out.append({"type": "folder", "name": n.name, "children": conv(n.children)})
            else:
                out.append({
                    "type": "page", "name": n.title, "children": [],
                    "kind": n.kind or "html",
                    "size_bytes": sum(f.size for f in n.files),
                })
        return out

    return conv(manifest.items)


# --- Entscheiden ------------------------------------------------------------

def _load_pending(db: Session, user_id: int, transfer_id: int, *, as_role: str) -> Transfer:
    t = get_visible(db, user_id, transfer_id)
    owner = t.recipient_id if as_role == "recipient" else t.sender_id
    if owner != user_id:
        raise NotFound("transfer", "Diese Sendung gibt es nicht.")
    if t.status == "pending" and t.expires_at < _now():
        t.status, t.decided_at = "expired", _now()
        db.commit()
    if t.status != "pending":
        raise AppError(409, "TRANSFER_NOT_PENDING", "Diese Sendung ist nicht mehr offen.")
    return t


def accept(
    db: Session,
    user: CurrentUser,
    transfer_id: int,
    *,
    target_folder_id: int | None,
    request=None,
) -> ImportSummary:
    """Sendung annehmen: Paket in das eigene Konto einspielen. Caller commitet."""
    require_enabled(db)
    t = _load_pending(db, user.id, transfer_id, as_role="recipient")
    package = db.get(TransferPackage, t.package_id)
    path = package_path(package)
    if not path.is_file():
        raise AppError(410, "TRANSFER_PACKAGE_GONE", "Das Paket dieser Sendung ist nicht mehr vorhanden.")
    sender = db.get(User, t.sender_id)
    sender_name = sender.display_name if sender else "einer Kollegin / einem Kollegen"
    summary = packages.import_package(
        db, user,
        source=path,
        target_folder_id=target_folder_id,
        request=request,
        version_source="transfer",
        note=f"Von {sender_name} erhalten am {localtime.now().strftime('%d.%m.%Y')}",
        audit_payload={"transfer_id": t.id},
    )
    t.status, t.decided_at = "accepted", _now()
    t.result = summary.model_dump()
    audit.write(
        db, action="transfer.accepted", actor_user_id=user.id,
        target_type="transfer", target_id=t.id, request=request,
    )
    return summary


def decline(db: Session, user: CurrentUser, transfer_id: int, *, request=None) -> Transfer:
    t = _load_pending(db, user.id, transfer_id, as_role="recipient")
    t.status, t.decided_at = "declined", _now()
    audit.write(
        db, action="transfer.declined", actor_user_id=user.id,
        target_type="transfer", target_id=t.id, request=request,
    )
    return t


def withdraw(db: Session, user: CurrentUser, transfer_id: int, *, request=None) -> Transfer:
    t = _load_pending(db, user.id, transfer_id, as_role="sender")
    t.status, t.decided_at = "withdrawn", _now()
    audit.write(
        db, action="transfer.withdrawn", actor_user_id=user.id,
        target_type="transfer", target_id=t.id, request=request,
    )
    return t


# --- Aufräumen (täglich über services.cleanup) ------------------------------

def _close_pending(db: Session, users) -> tuple[int, int]:
    """Offene Sendungen von/an ``users`` schließen (ID oder Unterabfrage).

    Vom Konto gesendet → ``withdrawn``, an das Konto → ``expired``.
    Gibt (zurückgezogen, abgelaufen) zurück. Caller commitet.
    """
    sender = Transfer.sender_id == users if isinstance(users, int) else Transfer.sender_id.in_(users)
    recipient = (
        Transfer.recipient_id == users if isinstance(users, int) else Transfer.recipient_id.in_(users)
    )
    withdrawn = db.execute(
        update(Transfer)
        .where(Transfer.status == "pending", sender)
        .values(status="withdrawn", decided_at=_now())
    ).rowcount or 0
    expired = db.execute(
        update(Transfer)
        .where(Transfer.status == "pending", recipient)
        .values(status="expired", decided_at=_now())
    ).rowcount or 0
    return int(withdrawn), int(expired)


def close_pending_for_user(db: Session, user_id: int) -> int:
    """Offene Sendungen eines gelöschten/deaktivierten Kontos schließen.

    Angenommene Sendungen bleiben unberührt: Die Kopie gehört der
    Empfängerin.
    """
    withdrawn, expired = _close_pending(db, user_id)
    return withdrawn + expired


def cleanup(db: Session) -> dict:
    """Ablauf, Konten-Lebenszyklus und verwaiste Pakete. Caller commitet."""
    counts = {"transfers_expired": expire_overdue(db)}

    gone = select(User.id).where(or_(User.deleted_at.is_not(None), User.is_active.is_(False)))
    (
        counts["transfers_withdrawn_sender_gone"],
        counts["transfers_expired_recipient_gone"],
    ) = _close_pending(db, gone)

    # Paket-Dateien weg, sobald keine Sendung mehr offen ist. Die Zeilen
    # bleiben als Verlauf ("Gesendet"/"Eingang") noch HISTORY_DAYS stehen.
    still_open = select(Transfer.package_id).where(Transfer.status == "pending")
    closed = db.execute(
        select(TransferPackage).where(TransferPackage.id.not_in(still_open))
    ).scalars().all()
    files = 0
    for package in closed:
        path = package_path(package)
        if path.exists():
            path.unlink(missing_ok=True)
            files += 1
    counts["transfer_files_deleted"] = files

    # Die Frist ist die der Gruppe des sendenden Kontos (C3).
    ttl_by_group: dict[int | None, int] = {}

    def _cutoff(package: TransferPackage) -> datetime:
        gid = group_settings.group_id_of(db, package.sender_id)
        if gid not in ttl_by_group:
            with group_settings.scope(db, gid):
                ttl_by_group[gid] = _setting_int(db, "transfer_ttl_days")
        return _now() - timedelta(days=ttl_by_group[gid] + HISTORY_DAYS)

    old = [p for p in closed if p.created_at < _cutoff(p)]
    for package in old:
        db.delete(package)  # Transfers folgen per ON DELETE CASCADE
    counts["transfer_packages_deleted"] = len(old)
    return counts


# --- Benachrichtigung -------------------------------------------------------

async def notify_recipients(transfer_ids: list[int]) -> None:
    """Mail an Empfänger:innen neuer Sendungen (BackgroundTask nach dem Commit).

    Still, wenn Mail nicht eingerichtet ist oder die Person die Mail im
    Profil abgeschaltet hat. Fehler werden geloggt, nie an den Absender
    durchgereicht — die Sendung liegt so oder so im Postkorb.
    """
    from ..db import SessionLocal
    from . import mail

    with SessionLocal() as db:
        if not settings_repo.get_scalar(db, "mail_configured", False):
            return
        app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare")
        share_host = settings_repo.get_scalar(db, "share_host", "")
        env = mail._mail_templates.env
        for tid in transfer_ids:
            t = db.get(Transfer, tid)
            if t is None or t.status != "pending":
                continue
            recipient = db.get(User, t.recipient_id)
            sender = db.get(User, t.sender_id)
            package = db.get(TransferPackage, t.package_id)
            if recipient is None or not recipient.notify_transfers or not recipient.email:
                continue
            if group_lock.mode(db, recipient.group_id) is not None:
                continue  # Notschalter: keine Benachrichtigungen an gesperrte Gruppen
            ctx = {
                "subject": f"{sender.display_name if sender else 'Jemand'} hat dir Material geschickt",
                "first_name": recipient.first_name,
                "sender_name": sender.display_name if sender else "Jemand",
                "title": package.title,
                "page_count": package.page_count,
                "folder_count": package.folder_count,
                "note": t.note,
                "expires_local": localtime.fmt_date(t.expires_at),
                "inbox_url": f"https://{share_host}/postkorb",
                "app_name": app_name,
            }
            try:
                await mail.send(
                    db,
                    subject=ctx["subject"],
                    recipients=[recipient.email],
                    body_html=env.get_template("mail/transfer.html").render(**ctx),
                    body_text=env.get_template("mail/transfer.txt").render(**ctx),
                    kind="transfer",
                    group_id=recipient.group_id,
                )
            except Exception as exc:  # noqa: BLE001 — Versand ist best effort
                log.warning("Postkorb-Mail an User %s fehlgeschlagen: %s", recipient.id, exc)
