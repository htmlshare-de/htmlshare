"""Service-Layer für Page-Shares und Folder-Shares.

Kapselt die wiederkehrenden Operationen:
- Eindeutigen Slug erzeugen
- Custom-Slug-Konflikt prüfen
- Anzahl-Limit pro Item durchsetzen
- Default-Share während Upload anlegen

Die Endpunkte in ``routers/page_shares`` und ``routers/folder_shares``
nutzen diese Helfer, damit der Router schlank bleibt.
"""
from __future__ import annotations

from typing import Type, TypeVar

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..exceptions import AppError, Conflict
from ..models import FolderShare, Page, PageShare, User
from ..schemas.share import MAX_SHARES_PER_ITEM
from . import visibility
from .crypto import hash_password, random_slug

ShareModel = TypeVar("ShareModel", PageShare, FolderShare)


# ---------------------------------------------------------------------------
# Slug-Helfer
# ---------------------------------------------------------------------------

def fresh_slug(db: Session, model: Type[ShareModel]) -> str:
    """Liefert einen freien Random-Slug innerhalb der ``model``-Tabelle.

    Der öffentliche URL-Namespace ist die Vereinigung von ``slug`` UND
    ``custom_slug`` (der Resolver löst per ``or_(...)`` auf). Der neue
    Random-Slug muss deshalb gegen BEIDE Spalten frei sein, sonst
    könnten zwei Shares unter demselben Pfad auffindbar sein.
    """
    slug = random_slug(8)
    while db.execute(
        select(model.id).where(
            or_(model.slug == slug, model.custom_slug == slug),
            model.deleted_at.is_(None),
        )
    ).first():
        slug = random_slug(8)
    return slug


def ensure_slug_unique(
    db: Session,
    model: Type[ShareModel],
    slug: str | None,
    exclude_id: int | None = None,
) -> None:
    """409 ``SLUG_TAKEN``, wenn ``slug`` bereits vergeben ist.

    Geprüft wird gegen den GESAMTEN URL-Namespace der Tabelle, also gegen
    ``slug`` UND ``custom_slug`` — andernfalls könnte ein custom_slug exakt
    dem Zufalls-``slug`` einer fremden Share entsprechen und der Resolver
    (``or_(slug, custom_slug)`` + ``scalar_one``) würde über zwei Treffer
    stolpern. ``None`` / leere Werte = „kein Custom-Slug", nicht geprüft.
    """
    if slug is None:
        return
    q = select(model.id).where(
        or_(model.slug == slug, model.custom_slug == slug),
        model.deleted_at.is_(None),
    )
    if exclude_id is not None:
        q = q.where(model.id != exclude_id)
    if db.execute(q).first():
        raise Conflict(
            "SLUG_TAKEN", "Dieser Slug ist bereits vergeben.", field="custom_slug"
        )


# ---------------------------------------------------------------------------
# Limit-Check
# ---------------------------------------------------------------------------

def assert_under_limit(
    db: Session,
    model: Type[ShareModel],
    fk_column,
    item_id: int,
) -> None:
    """Wirft 409, wenn das Item bereits ``MAX_SHARES_PER_ITEM`` lebende Shares hat."""
    count = db.execute(
        select(func.count(model.id)).where(
            fk_column == item_id, model.deleted_at.is_(None)
        )
    ).scalar_one()
    if count >= MAX_SHARES_PER_ITEM:
        raise AppError(
            409,
            "SHARE_LIMIT_REACHED",
            f"Maximal {MAX_SHARES_PER_ITEM} Freigaben pro Element.",
        )


# ---------------------------------------------------------------------------
# Page-Share-Helper
# ---------------------------------------------------------------------------

def _may_see(is_admin, owner_id: int) -> bool:
    """``is_admin`` ist ein Bool oder eine Funktion des Eigentümers
    (``deps.others_for``, Gruppen nach ADR 0010)."""
    return bool(is_admin(owner_id)) if callable(is_admin) else bool(is_admin)


def load_page_share(db: Session, share_id: int, user_id: int, is_admin) -> PageShare:
    """Lade eine Page-Share oder werfe 404. Owner-Check inklusive (kein Existenz-Leak)."""
    share = db.execute(
        select(PageShare).where(
            PageShare.id == share_id, PageShare.deleted_at.is_(None)
        )
    ).scalar_one_or_none()
    if share is None:
        raise AppError(404, "PAGE_SHARE_NOT_FOUND", "Freigabe nicht gefunden.")
    if share.user_id != user_id and not _may_see(is_admin, share.user_id):
        raise AppError(404, "PAGE_SHARE_NOT_FOUND", "Freigabe nicht gefunden.")
    return share


def load_folder_share(db: Session, share_id: int, user_id: int, is_admin) -> FolderShare:
    """Analog zu ``load_page_share`` für Folder-Shares."""
    share = db.execute(
        select(FolderShare).where(
            FolderShare.id == share_id, FolderShare.deleted_at.is_(None)
        )
    ).scalar_one_or_none()
    if share is None:
        raise AppError(404, "FOLDER_SHARE_NOT_FOUND", "Freigabe nicht gefunden.")
    if share.user_id != user_id and not _may_see(is_admin, share.user_id):
        raise AppError(404, "FOLDER_SHARE_NOT_FOUND", "Freigabe nicht gefunden.")
    return share


# ---------------------------------------------------------------------------
# Public-Auflösung (für public_pages-Router)
# ---------------------------------------------------------------------------

def _owner_live(user_id_col):
    """Freigaben gelöschter oder deaktivierter Konten gelten als nicht vorhanden.

    Die Seiten bleiben
    in der Papierkorb-Frist erhalten, werden aber nicht mehr ausgeliefert.
    """
    return user_id_col.in_(
        select(User.id).where(User.deleted_at.is_(None), User.is_active.is_(True))
    )


def find_page_share_by_slug(db: Session, slug: str) -> PageShare | None:
    """Findet eine lebende PageShare per slug ODER custom_slug. Owner-Check ist Sache des Aufrufers.

    Deterministisch und 500-fest: sollte ``slug`` (entgegen ``ensure_slug_unique``,
    z.B. wegen Altbestand vor diesem Fix) zwei Zeilen treffen — eine per
    ``custom_slug``, eine per Zufalls-``slug`` — gewinnt der deliberate
    ``custom_slug``. ``.first()`` statt ``.scalar_one_or_none()`` vermeidet
    ``MultipleResultsFound`` (sonst HTTP 500).
    """
    return db.execute(
        select(PageShare).where(
            or_(PageShare.slug == slug, PageShare.custom_slug == slug),
            PageShare.deleted_at.is_(None),
            _owner_live(PageShare.user_id),
        ).order_by(
            # NULL-sichere Priorität: custom_slug-Treffer (0) vor slug-Treffer (1).
            case((PageShare.custom_slug == slug, 0), else_=1),
            PageShare.id.asc(),
        )
    ).scalars().first()


def find_folder_share_by_slug(db: Session, slug: str) -> FolderShare | None:
    """Findet eine lebende FolderShare per slug ODER custom_slug.

    Gleiche Deterministik/500-Festigkeit wie ``find_page_share_by_slug``:
    bei Mehrfachtreffer gewinnt der ``custom_slug``-Match.
    """
    return db.execute(
        select(FolderShare).where(
            or_(FolderShare.slug == slug, FolderShare.custom_slug == slug),
            FolderShare.deleted_at.is_(None),
            _owner_live(FolderShare.user_id),
        ).order_by(
            case((FolderShare.custom_slug == slug, 0), else_=1),
            FolderShare.id.asc(),
        )
    ).scalars().first()


# ---------------------------------------------------------------------------
# Aggregat-Helper für Page/Folder-Listen
# ---------------------------------------------------------------------------

def page_share_aggregates(
    db: Session, page_ids: list[int]
) -> dict[int, dict]:
    """Liefert pro Page-ID ein Dict mit ``share_count``, ``public_share_count``,
    ``primary_share_slug``, ``primary_share_id``.

    ``primary`` = älteste lebende public Share (ASC nach created_at, id).
    Wenn keine public Share existiert, fällt es auf die älteste lebende
    private Share zurück. Wenn gar keine Share existiert, sind beide ``None``.
    """
    if not page_ids:
        return {}
    rows = db.execute(
        select(PageShare).where(
            PageShare.page_id.in_(page_ids), PageShare.deleted_at.is_(None)
        ).order_by(
            PageShare.page_id.asc(),
            PageShare.is_public.desc(),  # public zuerst
            PageShare.created_at.asc(),
            PageShare.id.asc(),
        )
    ).scalars().all()
    out: dict[int, dict] = {}
    for s in rows:
        bucket = out.setdefault(
            s.page_id,
            {
                "share_count": 0,
                "public_share_count": 0,
                "primary_share_slug": None,
                "primary_share_id": None,
            },
        )
        bucket["share_count"] += 1
        if s.is_public:
            bucket["public_share_count"] += 1
        if bucket["primary_share_id"] is None:
            bucket["primary_share_id"] = s.id
            bucket["primary_share_slug"] = s.custom_slug or s.slug
    return out


def folder_share_aggregates(
    db: Session, folder_ids: list[int]
) -> dict[int, dict]:
    """Analog zu ``page_share_aggregates``, aber für Folder-Shares."""
    if not folder_ids:
        return {}
    rows = db.execute(
        select(FolderShare).where(
            FolderShare.folder_id.in_(folder_ids), FolderShare.deleted_at.is_(None)
        ).order_by(
            FolderShare.folder_id.asc(),
            FolderShare.is_public.desc(),
            FolderShare.created_at.asc(),
            FolderShare.id.asc(),
        )
    ).scalars().all()
    out: dict[int, dict] = {}
    for s in rows:
        bucket = out.setdefault(
            s.folder_id,
            {
                "share_count": 0,
                "public_share_count": 0,
                "primary_share_slug": None,
                "primary_share_id": None,
            },
        )
        bucket["share_count"] += 1
        if s.is_public:
            bucket["public_share_count"] += 1
        if bucket["primary_share_id"] is None:
            bucket["primary_share_id"] = s.id
            bucket["primary_share_slug"] = s.custom_slug or s.slug
    return out


# ---------------------------------------------------------------------------
# Default-Share beim Page-Upload
# ---------------------------------------------------------------------------

def create_default_page_share(
    db: Session,
    page: Page,
    *,
    is_public: bool = True,
    password: str | None = None,
) -> PageShare:
    """Legt die initiale ``Standard``-Share für eine neue Page an.

    Der Slug wird zufällig erzeugt; ``expires_at`` ist der Standard-Wert
    (``visibility.default_expiry()``). Kein Custom-Slug, kein Limit-Check
    (es ist die erste Share).
    """
    from . import knowledge

    # Vorlagen aus „Mein Wissen“ (ADR 0015) bekommen nie eine Freigabe.
    knowledge.ensure_shareable(page)
    share = PageShare(
        page_id=page.id,
        user_id=page.user_id,
        name="Standard",
        slug=fresh_slug(db, PageShare),
        custom_slug=None,
        is_public=is_public,
        password_hash=hash_password(password) if password else None,
        expires_at=visibility.default_expiry(),
    )
    db.add(share)
    db.flush()
    return share
