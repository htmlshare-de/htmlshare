"""Sichtbarkeits-Logik für Page- und Folder-Shares.

Seit Migration 0011 ist „Sichtbarkeit" eine Eigenschaft der ``Share``,
nicht des Items selbst. Pages und Folders sind reine Container; die
Frage "Darf das gerade öffentlich ausgeliefert werden?" beantwortet
ausschließlich eine konkrete ``PageShare``/``FolderShare``.

Der Default-Ablauf für neu erstellte Freigaben ist 365 Tage (Schutz vor
unkontrolliertem Wachstum öffentlicher Links.5 sinngemäß).
Erinnerungs-Schwelle in der Sidebar: 14 Tage.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Literal, NamedTuple, Union

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Folder, FolderShare, Page, PageShare

# Vorgabe: 365 Tage, damit öffentliche Links nicht unbegrenzt wachsen.
DEFAULT_EXPIRY_DAYS = 365
# Erinnerungs-Schwelle für den "demnächst ablaufend"-Bereich der Sidebar.
EXPIRING_SOON_DAYS = 14


Share = Union[PageShare, FolderShare]


def default_expiry(now: datetime | None = None) -> datetime:
    """Liefert das Default-Ablaufdatum für neue Freigaben (Heute + 365 Tage)."""
    base = now or datetime.now(timezone.utc)
    return base + timedelta(days=DEFAULT_EXPIRY_DAYS)


def is_expired(share: Share, now: datetime | None = None) -> bool:
    """True, wenn ``expires_at`` gesetzt **und** in der Vergangenheit."""
    if share.expires_at is None:
        return False
    return share.expires_at <= (now or datetime.now(timezone.utc))


def is_publicly_visible(share: Share, now: datetime | None = None) -> bool:
    """Owner-unabhängige Prüfung für Public-Routes.

    Eine Share ist öffentlich sichtbar, wenn:
    - ``is_public=True``,
    - nicht soft-deletet,
    - nicht abgelaufen (``expires_at IS NULL`` oder in der Zukunft).
    """
    if not share.is_public:
        return False
    if share.deleted_at is not None:
        return False
    return not is_expired(share, now)


# --- Sidebar- und Freigaben-Listen-Queries ----------------------------------

class ShareItem(NamedTuple):
    """Einheitliches Tupel für die gemischte Freigaben-Liste (Pages + Folders).

    Trägt sowohl die Share-Identität als auch eine knappe Item-Beschreibung
    (Titel/Name) — die Übersichts-Seite zeigt beide.
    """

    kind: Literal["page", "folder"]
    share_id: int
    item_id: int
    share_name: str
    slug: str
    custom_slug: str | None
    item_title: str                  # Page.title oder Folder.name
    is_public: bool
    expires_at: datetime | None
    has_password: bool
    # Sperre durch die Administration.
    blocked_at: datetime | None = None
    block_reason: str | None = None


def _share_from_page_row(share: PageShare, page_title: str) -> ShareItem:
    return ShareItem(
        kind="page",
        share_id=share.id,
        item_id=share.page_id,
        share_name=share.name,
        slug=share.slug,
        custom_slug=share.custom_slug,
        item_title=page_title,
        is_public=share.is_public,
        expires_at=share.expires_at,
        has_password=share.password_hash is not None,
        blocked_at=share.blocked_at,
        block_reason=share.block_reason,
    )


def _share_from_folder_row(share: FolderShare, folder_name: str) -> ShareItem:
    return ShareItem(
        kind="folder",
        share_id=share.id,
        item_id=share.folder_id,
        share_name=share.name,
        slug=share.slug,
        custom_slug=share.custom_slug,
        item_title=folder_name,
        is_public=share.is_public,
        expires_at=share.expires_at,
        has_password=share.password_hash is not None,
        blocked_at=share.blocked_at,
        block_reason=share.block_reason,
    )


def get_expiring_soon(
    db: Session,
    user_id: int,
    days: int = EXPIRING_SOON_DAYS,
    limit: int = 5,
    now: datetime | None = None,
) -> list[ShareItem]:
    """Bis zu ``limit`` öffentliche Shares, die in den nächsten ``days`` Tagen ablaufen.

    Ohne gesperrte Freigaben: Die lassen sich nicht verlängern.
    """
    base = now or datetime.now(timezone.utc)
    cutoff = base + timedelta(days=days)

    page_rows = db.execute(
        select(PageShare, Page.title).join(Page, Page.id == PageShare.page_id).where(
            PageShare.user_id == user_id,
            PageShare.deleted_at.is_(None),
            PageShare.is_public.is_(True),
            PageShare.blocked_at.is_(None),
            PageShare.expires_at.is_not(None),
            PageShare.expires_at > base,
            PageShare.expires_at <= cutoff,
            Page.deleted_at.is_(None),
        ).order_by(PageShare.expires_at.asc()).limit(limit)
    ).all()

    folder_rows = db.execute(
        select(FolderShare, Folder.name).join(
            Folder, Folder.id == FolderShare.folder_id
        ).where(
            FolderShare.user_id == user_id,
            FolderShare.deleted_at.is_(None),
            FolderShare.is_public.is_(True),
            FolderShare.blocked_at.is_(None),
            FolderShare.expires_at.is_not(None),
            FolderShare.expires_at > base,
            FolderShare.expires_at <= cutoff,
            Folder.deleted_at.is_(None),
        ).order_by(FolderShare.expires_at.asc()).limit(limit)
    ).all()

    items = [_share_from_page_row(s, t) for s, t in page_rows] + [
        _share_from_folder_row(s, n) for s, n in folder_rows
    ]
    items.sort(key=lambda s: s.expires_at)  # type: ignore[arg-type, return-value]
    return items[:limit]


def get_all_shares(
    db: Session,
    user_id: int,
    now: datetime | None = None,
) -> list[ShareItem]:
    """Alle Shares (Pages + Folders) eines Users, inkl. privater.

    Sortierung für die Freigaben-Seite:
      0. Von der Administration gesperrte, jüngste Sperre zuerst
      1. Abgelaufene (rote Markierung erwartet)
      2. Aktive nach Restdauer aufsteigend
      3. Unbegrenzte am Ende

    Soft-deletete Shares und Shares auf soft-deleteten Items sind nicht enthalten.
    """
    base = now or datetime.now(timezone.utc)

    page_rows = db.execute(
        select(PageShare, Page.title).join(Page, Page.id == PageShare.page_id).where(
            PageShare.user_id == user_id,
            PageShare.deleted_at.is_(None),
            Page.deleted_at.is_(None),
        )
    ).all()

    folder_rows = db.execute(
        select(FolderShare, Folder.name).join(
            Folder, Folder.id == FolderShare.folder_id
        ).where(
            FolderShare.user_id == user_id,
            FolderShare.deleted_at.is_(None),
            Folder.deleted_at.is_(None),
        )
    ).all()

    items = [_share_from_page_row(s, t) for s, t in page_rows] + [
        _share_from_folder_row(s, n) for s, n in folder_rows
    ]

    def sort_key(s: ShareItem) -> tuple[int, float]:
        if s.blocked_at is not None:
            return (0, -s.blocked_at.timestamp())
        if s.expires_at is None:
            return (3, 0.0)
        if s.expires_at <= base:
            return (1, s.expires_at.timestamp())
        return (2, s.expires_at.timestamp())

    items.sort(key=sort_key)
    return items
