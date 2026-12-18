"""„Seite melden“ und Sperre einzelner Freigaben.

Jeder kann eine öffentliche Freigabe melden, ohne Anmeldung. Eine Meldung
sperrt **nie** von selbst: Sie erscheint in einer Liste, und ein Mensch
entscheidet — abweisen oder die Freigabe sperren.

Eine gesperrte Freigabe behält Kürzel, ``custom_slug`` und Inhalt; ihre
Adresse zeigt eine Hinweisseite. Nach dem Entsperren ist alles wie vorher.
Solange eine Freigabe einer Seite (eines Ordners) gesperrt ist, gibt es für
dieselbe Seite keine neue Freigabe — sonst hätte die Lehrkraft sofort eine
neue Adresse.

Nach außen antwortet das Formular immer gleich (``routers/reports_public``),
damit sich darüber nichts ausforschen lässt.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..exceptions import AppError, NotFound, ValidationError
from ..models import Folder, FolderShare, Page, PageShare, ShareReport, User
from . import settings as settings_repo
from . import shares as shares_service
from . import visibility

PAGE, FOLDER = "page", "folder"
KINDS = (PAGE, FOLDER)
OPEN, DISMISSED, BLOCKED = "open", "dismissed", "blocked"

REASONS: dict[str, str] = {
    "phishing": "Betrug oder Phishing",
    "illegal": "Rechtswidriger Inhalt",
    "personal_data": "Persönliche Daten",
    "copyright": "Urheberrecht",
    "other": "Anderes",
}
TEXT_MAX = 1000
NOTE_MAX = 500
MAX_OPEN_PER_SHARE = 20
RETENTION_DAYS = 90


def _model(kind: str):
    if kind == PAGE:
        return PageShare
    if kind == FOLDER:
        return FolderShare
    raise NotFound("share", "Freigabe nicht gefunden.")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Adresse → Freigabe --------------------------------------------------------------


def resolve(db: Session, raw: str, kind_hint: str | None = None):
    """Gemeldete Adresse auflösen: ``(kind, share)`` oder ``None``.

    Nimmt eine ganze Adresse (``https://…/p/abc``), einen Pfad (``/f/abc``)
    oder ein Kürzel mit ``kind_hint``. Nur Adressen dieser Instanz, nur
    lebende, öffentliche, nicht abgelaufene Freigaben.
    """
    text = (raw or "").strip()
    if not text or len(text) > 500:
        return None
    kind: str | None = None
    slug = text
    if "/" in text:
        # „host/p/abc“ ohne Schema: als Adresse lesen, nicht als Pfad.
        if "://" not in text and not text.startswith("/") and "." in text.split("/", 1)[0]:
            text = "//" + text
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        if host:
            own = {
                (settings_repo.get_scalar(db, key) or "").lower()
                for key in ("share_host", "pages_host")
            }
            if host not in own:
                return None
        segments = [s for s in (parts.path or "").split("/") if s]
        if len(segments) < 2 or segments[0] not in ("p", "f"):
            return None
        kind = PAGE if segments[0] == "p" else FOLDER
        slug = segments[1]
    else:
        kind = {"p": PAGE, "f": FOLDER, PAGE: PAGE, FOLDER: FOLDER}.get(
            (kind_hint or "p").strip().lower()
        )
    if kind is None or not slug or len(slug) > 120:
        return None
    find = (
        shares_service.find_page_share_by_slug
        if kind == PAGE
        else shares_service.find_folder_share_by_slug
    )
    share = find(db, slug)
    if share is None or not share.is_public or visibility.is_expired(share):
        return None
    return kind, share


def public_url(db: Session, kind: str, share) -> str:
    host = settings_repo.get_scalar(db, "pages_host", "") or ""
    prefix = "p" if kind == PAGE else "f"
    return f"https://{host}/{prefix}/{share.custom_slug or share.slug}"


# --- Melden --------------------------------------------------------------------------


def create(
    db: Session,
    *,
    kind: str,
    share,
    reason: str,
    text: str,
    contact_email: str | None,
    ip_hash: str | None,
) -> ShareReport | None:
    """Meldung anlegen; ``None``, wenn nichts angelegt wird (schon gesperrt, zu viele)."""
    if share.blocked_at is not None:
        return None
    open_count = db.execute(
        select(func.count()).where(
            ShareReport.share_kind == kind,
            ShareReport.share_id == share.id,
            ShareReport.status == OPEN,
        )
    ).scalar_one()
    if open_count >= MAX_OPEN_PER_SHARE:
        return None
    owner = db.get(User, share.user_id)
    groups_on = bool(settings_repo.get_scalar(db, "groups_enabled", False))
    row = ShareReport(
        share_kind=kind,
        share_id=share.id,
        owner_id=share.user_id,
        group_id=owner.group_id if (owner is not None and groups_on) else None,
        reason=reason if reason in REASONS else "other",
        text=(text or "").strip()[:TEXT_MAX],
        contact_email=(contact_email or "").strip()[:254] or None,
        ip_hash=ip_hash,
        status=OPEN,
    )
    db.add(row)
    db.flush()
    return row


# --- Liste ---------------------------------------------------------------------------


def _group_clause(gid: int | None) -> list:
    return [] if gid is None else [ShareReport.group_id == gid]


def open_count(db: Session, gid: int | None) -> int:
    """Zahl der Freigaben mit offenen Meldungen (für den Zähler im Menü)."""
    sub = (
        select(ShareReport.share_kind, ShareReport.share_id)
        .where(ShareReport.status == OPEN, *_group_clause(gid))
        .distinct()
        .subquery()
    )
    return int(db.execute(select(func.count()).select_from(sub)).scalar_one())


def _share_info(db: Session, kind: str, share_id: int) -> dict[str, Any]:
    share = db.get(_model(kind), share_id)
    if share is None:
        return {"exists": False, "name": "(gelöscht)", "title": "", "url": None, "blocked": False}
    if kind == PAGE:
        item = db.get(Page, share.page_id)
        title = item.title if item is not None else ""
    else:
        item = db.get(Folder, share.folder_id)
        title = item.name if item is not None else ""
    return {
        # Auch weg, wenn die Seite bzw. der Ordner im Papierkorb liegt.
        "exists": share.deleted_at is None and item is not None and item.deleted_at is None,
        "name": share.name,
        "title": title,
        "url": public_url(db, kind, share),
        "blocked": share.blocked_at is not None,
        "block_reason": share.block_reason or "",
        "is_public": bool(share.is_public),
    }


def listing(db: Session, gid: int | None, status: str = OPEN) -> list[dict[str, Any]]:
    """Meldungen, gebündelt je Freigabe. ``status``: ``open`` oder ``done``."""
    where = [ShareReport.status == OPEN] if status == OPEN else [ShareReport.status != OPEN]
    rows = list(
        db.execute(
            select(ShareReport)
            .where(*where, *_group_clause(gid))
            .order_by(ShareReport.created_at.desc(), ShareReport.id.desc())
            .limit(2000)
        ).scalars()
    )
    bundles: dict[tuple[str, int], dict[str, Any]] = {}
    for row in rows:
        key = (row.share_kind, row.share_id)
        bundle = bundles.get(key)
        if bundle is None:
            bundle = bundles[key] = {
                "id": row.id,
                "share_kind": row.share_kind,
                "share_id": row.share_id,
                "owner_id": row.owner_id,
                "group_id": row.group_id,
                "count": 0,
                "latest_at": row.created_at,
                "reasons": [],
                "items": [],
                "status": row.status,
                "handled_at": row.handled_at,
                "note": row.note or "",
            }
        bundle["count"] += 1
        label = REASONS.get(row.reason, row.reason)
        if label not in bundle["reasons"]:
            bundle["reasons"].append(label)
        if len(bundle["items"]) < 5:
            bundle["items"].append(
                {
                    "created_at": row.created_at,
                    "reason": label,
                    "text": row.text,
                    "contact_email": row.contact_email,
                }
            )
    owners = {
        u.id: u
        for u in db.execute(
            select(User).where(User.id.in_({b["owner_id"] for b in bundles.values()}))
        ).scalars()
    } if bundles else {}
    out = []
    for (kind, share_id), bundle in bundles.items():
        owner = owners.get(bundle["owner_id"])
        bundle["owner_name"] = owner.display_name if owner is not None else "(gelöscht)"
        bundle["owner_email"] = owner.email if owner is not None else None
        bundle["share"] = _share_info(db, kind, share_id)
        out.append(bundle)
    return out[:200]


# --- Bearbeiten ----------------------------------------------------------------------


def load_share(db: Session, kind: str, share_id: int, *, include_deleted: bool = False):
    """Freigabe laden. ``include_deleted``: auch eine gelöschte, gesperrte
    Freigabe — zum Aufheben der Sperre, damit die Seite wieder frei wird."""
    share = db.get(_model(kind), share_id)
    if share is None or (share.deleted_at is not None and not include_deleted):
        raise NotFound("share", "Freigabe nicht gefunden.")
    return share


def _close(db: Session, kind: str, share_id: int, status: str, note: str, actor_id: int) -> int:
    rows = db.execute(
        select(ShareReport).where(
            ShareReport.share_kind == kind,
            ShareReport.share_id == share_id,
            ShareReport.status == OPEN,
        )
    ).scalars().all()
    now = _now()
    for row in rows:
        row.status = status
        row.handled_by = actor_id
        row.handled_at = now
        row.note = note
    return len(rows)


def _clean_note(value: str | None, field: str) -> str:
    text = (value or "").strip()
    if len(text) > NOTE_MAX:
        raise ValidationError(f"Höchstens {NOTE_MAX} Zeichen.", field=field)
    return text


def dismiss(db: Session, report: ShareReport, *, note: str | None, actor_id: int) -> int:
    """Alle offenen Meldungen zu dieser Freigabe abweisen. Gibt ihre Zahl zurück."""
    return _close(
        db, report.share_kind, report.share_id, DISMISSED, _clean_note(note, "note"), actor_id
    )


def block(db: Session, kind: str, share, *, reason: str, note: str | None, actor_id: int) -> int:
    """Freigabe sperren und ihre offenen Meldungen erledigen.

    ``reason`` sieht die Lehrkraft, ``note`` nur die Administration.
    Kürzel und ``custom_slug`` bleiben unverändert.
    """
    reason = (reason or "").strip()
    if not reason:
        raise ValidationError("Bitte einen Grund angeben; die Lehrkraft sieht ihn.", field="reason")
    if len(reason) > NOTE_MAX:
        raise ValidationError(f"Höchstens {NOTE_MAX} Zeichen.", field="reason")
    if share.blocked_at is None:
        share.blocked_at = _now()
        share.blocked_by = actor_id
    share.block_reason = reason
    closed = _close(db, kind, share.id, BLOCKED, _clean_note(note, "note"), actor_id)
    db.flush()
    return closed


def unblock(db: Session, share) -> bool:
    """Sperre aufheben. ``False``, wenn die Freigabe nicht gesperrt war."""
    if share.blocked_at is None:
        return False
    share.blocked_at = None
    share.blocked_by = None
    share.block_reason = None
    db.flush()
    return True


# --- Bindung der Seite (D3) ------------------------------------------------------------


def blocked_error() -> AppError:
    return AppError(
        409,
        "SHARE_BLOCKED",
        "Diese Freigabe wurde von der Administration gesperrt. Du kannst sie löschen, "
        "aber nicht ändern.",
    )


def ensure_editable(share) -> None:
    if share.blocked_at is not None:
        raise blocked_error()


def ensure_item_free(db: Session, kind: str, item_id: int) -> None:
    """409, solange eine Freigabe dieser Seite bzw. dieses Ordners gesperrt ist.

    Zählt auch gelöschte Freigaben im Papierkorb: Löschen und neu anlegen
    ergäbe sonst sofort eine neue Adresse.
    """
    model = _model(kind)
    column = PageShare.page_id if kind == PAGE else FolderShare.folder_id
    blocked = db.execute(
        select(model.id).where(column == item_id, model.blocked_at.is_not(None)).limit(1)
    ).first()
    if blocked is not None:
        what = "dieser Seite" if kind == PAGE else "dieses Ordners"
        raise AppError(
            409,
            "ITEM_BLOCKED",
            f"Eine Freigabe {what} wurde von der Administration gesperrt. Solange das so "
            "ist, lässt sich keine neue Freigabe anlegen. Bitte wende dich an die "
            "Administration.",
        )


# --- Aufräumen -----------------------------------------------------------------------


def cleanup(db: Session, now: datetime | None = None) -> int:
    """Erledigte Meldungen nach ``RETENTION_DAYS`` löschen; offene bleiben.

    Dazu Meldungen, deren Freigabe es nicht mehr gibt. Caller commitet.
    """
    cutoff = (now or _now()) - timedelta(days=RETENTION_DAYS)
    n = db.execute(
        delete(ShareReport).where(
            ShareReport.status != OPEN, ShareReport.handled_at < cutoff
        )
    ).rowcount or 0
    for kind in KINDS:
        model = _model(kind)
        n += db.execute(
            delete(ShareReport).where(
                ShareReport.share_kind == kind,
                ShareReport.share_id.notin_(select(model.id)),
            )
        ).rowcount or 0
    return n
