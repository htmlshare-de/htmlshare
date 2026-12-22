"""Pages-API (`/api/v1/pages`) — CRUD, Upload, Versionen, Stats, Tags.

Seit Migration 0011 identifizieren wir Pages API-weit über ihre
``id`` — der Slug gehört zur ``PageShare`` und ist deshalb am Page-Endpoint
nicht mehr verwendbar. Sharing-spezifische Endpunkte (QR, Embed,
Public-Stats pro Share) leben unter ``/api/v1/page-shares/{share_id}``.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, object_session

from ..db import get_db
from ..deps import CurrentUser, can_see_others, require_feature, require_scope
from ..exceptions import AppError, NotFound, ValidationError
from ..models import (
    Folder,
    Page,
    PageShare,
    PageTag,
    PageVersion,
    PartnerApp,
    Tag,
)
from ..schemas import Envelope, ListEnvelope, envelope, page_meta
from ..schemas.page import (
    PageOut,
    PageUpdate,
    PageVersionOut,
    PreviewStatusOut,
    PrivacyReportOut,
    RollbackIn,
    StatsOut,
    StatsPoint,
)
from ..schemas.import_zip import RelinkRequest, RelinkResult
from ..schemas.package import ExportRequest
from ..schemas.page import EmbeddedVideoOut
from ..schemas.tag import PageTagsIn, TagOut
from ..services import audit, previews, privacy_check, relink, shares as shares_service, storage, usage
from ..services import permissions as permissions_service
from ..services import packages as packages_service
from ..services import knowledge as knowledge_service
from ..services import pages as pages_service
from ..services import scorm as scorm_service
from ..services import video as video_service
from ..services import video_jobs as video_jobs_service
from ..services import youtube as youtube_service

router = APIRouter(prefix="/api/v1/pages", tags=["pages"])

# Seitenarten mit Einbettcode an der Kachel (und ohne Datenschutz-Bericht).
_EMBED_KINDS = (video_service.KIND, youtube_service.KIND)


# Whitelist erlaubter Sortier-Werte.
SortKey = Literal["title_asc", "title_desc", "updated_desc", "updated_asc"]
DEFAULT_SORT: SortKey = "title_asc"


def _sort_clauses(key: str) -> list:
    """Mappe SortKey auf eine Liste von ORDER-BY-Klauseln (Tiebreaker: id ASC)."""
    if key == "title_asc":
        return [func.lower(Page.title).asc(), Page.id.asc()]
    if key == "title_desc":
        return [func.lower(Page.title).desc(), Page.id.asc()]
    if key == "updated_asc":
        return [Page.updated_at.asc(), Page.id.asc()]
    # updated_desc
    return [Page.updated_at.desc(), Page.id.asc()]


# --- Helper -----------------------------------------------------------------

def _load_page_any_state(db: Session, user: CurrentUser, page_id: int) -> Page:
    """Wie _load_page, akzeptiert aber auch soft-deletete Pages (Restore/Purge)."""
    page = db.get(Page, page_id)
    if page is None or (page.user_id != user.id and not can_see_others(db, user, page.user_id)):
        raise NotFound("page", "Seite nicht gefunden.")
    return page


def _load_page(db: Session, user: CurrentUser, page_id: int) -> Page:
    """Find a non-deleted page that the caller may read; raise 404 otherwise."""
    page = db.get(Page, page_id)
    if page is None or page.deleted_at is not None:
        raise NotFound("page", "Seite nicht gefunden.")
    if page.user_id != user.id and not can_see_others(db, user, page.user_id):
        raise NotFound("page", "Seite nicht gefunden.")
    return page


def _verify_folder(db: Session, folder_id: int | None, user_id: int) -> None:
    pages_service.verify_folder(db, folder_id, user_id)


def _load_tags_for(db: Session, page_ids: list[int]) -> dict[int, list[TagOut]]:
    if not page_ids:
        return {}
    rows = db.execute(
        select(PageTag.page_id, Tag).join(Tag, PageTag.tag_id == Tag.id).where(
            PageTag.page_id.in_(page_ids), Tag.deleted_at.is_(None)
        )
    ).all()
    out: dict[int, list[TagOut]] = defaultdict(list)
    for page_id, tag in rows:
        out[page_id].append(TagOut.model_validate(tag))
    return out


def _sco_count(page: Page) -> int | None:
    """Lerneinheiten der aktiven Version (nur SCORM-Seiten, wenige je Liste)."""
    db = object_session(page)
    if db is None:
        return None
    manifest = db.execute(
        select(PageVersion.scorm).where(
            PageVersion.page_id == page.id, PageVersion.version == page.active_version
        )
    ).scalar_one_or_none()
    return scorm_service.sco_count(manifest) if manifest else None


def _partner_name(page: Page) -> str | None:
    """Name der Partner-App einer Seite (selten, je Liste wenige Abfragen)."""
    db = object_session(page)
    if db is None:
        return None
    return db.execute(
        select(PartnerApp.name).where(PartnerApp.id == page.partner_app_id)
    ).scalar_one_or_none()


def _to_out(
    page: Page,
    tags: list[TagOut],
    share_agg: dict | None = None,
    privacy: tuple[str | None, list[str] | None, list[str] | None] | None = None,
    embed: tuple[str | None, str] | None = None,
) -> PageOut:
    """Serialize Page row + aggregierte Share-Info + Datenschutz-Ampel.

    ``embed``: ``(embed_url, embed_state)`` einer Video-Seite; Listen reichen
    es aus einer Sammelabfrage herein, sonst wird es hier nachgeschlagen.
    """
    base = PageOut.model_validate(page)
    base.has_cover = page.cover_filename is not None
    if page.kind == "scorm":
        base.sco_count = _sco_count(page)
    if page.kind in (video_service.KIND, youtube_service.KIND):
        db = object_session(page)
        if embed is None:
            embed = video_service.embed_info(db, [page], _EMBED_KINDS).get(page.id) if db else None
        if embed:
            base.embed_url, base.embed_state = embed
        if page.kind == youtube_service.KIND and db is not None:
            base.youtube = youtube_service.meta_of(db, page)
    if page.partner_app_id is not None:
        base.partner_app_name = _partner_name(page)
    base.tags = tags
    if share_agg:
        base.share_count = share_agg["share_count"]
        base.public_share_count = share_agg["public_share_count"]
        base.primary_share_slug = share_agg["primary_share_slug"]
        base.primary_share_id = share_agg["primary_share_id"]
    if privacy:
        base.privacy_level, base.privacy_hosts, base.privacy_signals = privacy
    return base


# Höchstens so viele fehlende/veraltete Berichte rechnet eine Listenabfrage
# nach — der Bestand füllt sich so nach und nach, ohne dass eine Liste lange
# braucht.
PRIVACY_LAZY_FILL_PER_LIST = 5


def _privacy_map(
    db: Session, pages: list[Page], *, lazy_limit: int = PRIVACY_LAZY_FILL_PER_LIST
) -> dict[int, tuple[str | None, list[str] | None, list[str] | None]]:
    """Datenschutz-Ampel der aktiven Versionen — eine Zusatzabfrage.

    Schalter aus → leer (Felder bleiben ``null``). Fehlende oder veraltete
    Berichte werden bis ``lazy_limit`` nachgerechnet und committet.
    """
    if not pages or not privacy_check.is_enabled(db):
        return {}
    by_id = {p.id: p for p in pages}
    rows = db.execute(
        select(PageVersion)
        .join(
            Page,
            and_(Page.id == PageVersion.page_id, Page.active_version == PageVersion.version),
        )
        .where(Page.id.in_(list(by_id)))
    ).scalars().all()
    key = privacy_check.hosts_key(privacy_check.own_hosts(db))
    out: dict[int, tuple[str | None, list[str] | None, list[str] | None]] = {}
    filled = 0
    for pv in rows:
        if by_id[pv.page_id].kind in _EMBED_KINDS:
            continue  # Videos und YouTube-Seiten haben keinen Bericht
        report = pv.privacy_report
        if not privacy_check.is_current(report, key) and filled < lazy_limit:
            report = storage.privacy_report_for(db, by_id[pv.page_id], pv)
            filled += 1
        out[pv.page_id] = privacy_check.summary(report)
    if filled:
        db.commit()
    return out


# --- Endpoints --------------------------------------------------------------

@router.get("", response_model=ListEnvelope[list[PageOut]])
def list_pages(
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
    folder_id: Optional[int] = Query(None),
    tag_id: Optional[int] = Query(None),
    search: Optional[str] = Query(None, max_length=120),
    kind: Optional[Literal["html", "scorm", "video", "youtube"]] = Query(
        None, description="Nur Seiten dieser Art"
    ),
    deleted: bool = Query(False, description="True = Papierkorb-Ansicht"),
    templates: Literal["exclude", "include", "only"] = Query(
        "exclude", description="Vorlagen aus Mein Wissen: ausblenden (Vorgabe), mitzeigen, nur sie"
    ),
    order_by: Optional[SortKey] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Liste der eigenen Seiten. ``deleted=true`` blendet den Papierkorb ein."""
    if deleted:
        clauses = [Page.user_id == user.id, Page.deleted_at.is_not(None)]
    else:
        clauses = [Page.user_id == user.id, Page.deleted_at.is_(None)]
    # Im Papierkorb erscheinen Vorlagen mit, damit sie sich zurückholen lassen.
    if templates == "exclude" and not deleted:
        clauses.append(Page.is_template.is_(False))
    elif templates == "only":
        clauses.append(Page.is_template.is_(True))
    if folder_id is not None:
        clauses.append(Page.folder_id == folder_id)
    if kind is not None:
        clauses.append(Page.kind == kind)
    if search:
        like = f"%{search}%"
        # Suche in Titel, Folder-Namen, Tag-Namen und in PageShare.slug/custom_slug
        search_clause = or_(
            Page.title.ilike(like),
            Page.folder_id.in_(
                select(Folder.id).where(
                    Folder.user_id == user.id,
                    Folder.deleted_at.is_(None),
                    Folder.name.ilike(like),
                )
            ),
            Page.id.in_(
                select(PageTag.page_id)
                .join(Tag, Tag.id == PageTag.tag_id)
                .where(
                    Tag.user_id == user.id,
                    Tag.deleted_at.is_(None),
                    Tag.name.ilike(like),
                )
            ),
            Page.id.in_(
                select(PageShare.page_id).where(
                    PageShare.deleted_at.is_(None),
                    or_(
                        PageShare.slug.ilike(like),
                        PageShare.custom_slug.ilike(like),
                        PageShare.name.ilike(like),
                    ),
                )
            ),
        )
        clauses.append(search_clause)

    base_query = select(Page).where(and_(*clauses))
    if tag_id is not None:
        base_query = base_query.join(PageTag, PageTag.page_id == Page.id).where(
            PageTag.tag_id == tag_id
        )

    total = db.execute(
        select(func.count()).select_from(base_query.subquery())
    ).scalar_one()

    if deleted:
        order_clauses = [Page.deleted_at.desc(), Page.id.asc()]
    else:
        effective = order_by or user.user.dashboard_sort or DEFAULT_SORT
        order_clauses = _sort_clauses(effective)

    rows = db.execute(
        base_query.order_by(*order_clauses).limit(limit).offset(offset)
    ).scalars().all()

    page_ids = [p.id for p in rows]
    tag_map = _load_tags_for(db, page_ids)
    share_map = shares_service.page_share_aggregates(db, page_ids)
    privacy_map = _privacy_map(db, list(rows)) if not deleted else {}
    embed_map = video_service.embed_info(db, list(rows), _EMBED_KINDS)
    items = [
        _to_out(
            p, tag_map.get(p.id, []), share_map.get(p.id), privacy_map.get(p.id),
            embed_map.get(p.id),
        )
        for p in rows
    ]
    return ListEnvelope(data=items, meta=page_meta(total=total, limit=limit, offset=offset))


@router.post("", response_model=Envelope[PageOut], status_code=201)
async def create_page(
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=200),
    folder_id: Optional[int] = Form(None),
    # Default-Share-Felder beim Upload (Bequemlichkeit für UI/Bestand):
    is_public: bool = Form(False),
    password: Optional[str] = Form(None),
    # "auto" (Dropzone): ZIP mit imsmanifest.xml wird ein SCORM-Paket,
    # "scorm" (SCORM-Knopf): muss eines sein.
    kind: str = Form("auto", max_length=10),
):
    """Neue Page mit erstem Upload anlegen.

    Es wird automatisch eine Default-``Standard``-Share angelegt
    (zufälliger Slug, Default-Ablauf 365d). Felder ``is_public`` und
    ``password`` können optional mitgegeben werden — sie steuern die
    Default-Share, nicht die Page selbst.

    Vermutet der Datenschutz-Check Material für Lehrkräfte, wird die Share
    trotz ``is_public=true`` privat angelegt, sofern kein Passwort gesetzt
    ist (``public_share_count`` ist dann 0, ``privacy_signals`` enthält
    ``teacher``).

    ``.mov`` und ``.m4v`` gehen nur über ``/api/v1/video-jobs`` (422
    ``VIDEO_USE_JOBS``, wenn die Umwandlung für das Konto an ist).
    """
    video_jobs_service.refuse_direct_upload(db, user.user, file.filename)
    content = await storage.read_upload(file, storage.upload_limit_bytes(db))
    usage.add("bytes_in", len(content), user_id=user.id)
    filename = file.filename or "upload.html"
    upload_kind = pages_service.resolve_kind(
        db, requested=kind, content=content, upload_filename=filename, user=user.user
    )
    created = pages_service.create_page(
        db,
        user_id=user.id,
        quota_mb=storage.effective_quota_mb(db, user.user),
        title=title,
        content=content,
        upload_filename=filename,
        folder_id=folder_id,
        is_public=is_public,
        password=password,
        kind=upload_kind,
    )
    page, written = created.page, created.written

    audit.write(
        db,
        action="page.created",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={
            "size_bytes": written.size_bytes,
            "kind": page.kind,
            **({"held_private": True} if created.held_private else {}),
        },
        request=request,
    )
    db.commit()
    db.refresh(page)
    share_map = shares_service.page_share_aggregates(db, [page.id])
    return envelope(
        _to_out(page, [], share_map.get(page.id), privacy_check.summary(written.privacy_report))
    )


@router.get("/preview-status", response_model=Envelope[list[PreviewStatusOut]])
def preview_status(
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
    ids: str = Query(..., max_length=1200, description="Komma-getrennte Seiten-IDs (max. 100)"),
):
    """Zustand der Vorschaubilder für eigene Seiten.

    Das Dashboard fragt hiermit nach einem Upload nach, bis das Bild fertig
    ist — ohne die ganze Liste neu zu laden. Fremde IDs fehlen in der Antwort.
    """
    try:
        page_ids = {int(part) for part in ids.split(",") if part.strip()}
    except ValueError as exc:
        raise ValidationError("IDs müssen Zahlen sein.", field="ids") from exc
    if not page_ids or len(page_ids) > 100:
        raise ValidationError("Zwischen 1 und 100 IDs angeben.", field="ids")
    rows = db.execute(
        select(Page).where(Page.id.in_(page_ids), Page.user_id == user.id).order_by(Page.id)
    ).scalars().all()
    return envelope([PreviewStatusOut.model_validate(p) for p in rows])


def _relink_user(
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
) -> CurrentUser:
    """Nur Browser-Sitzung (wie der Postkorb) und Recht Postkorb, Export/Import
    **oder** Sicherung — kein eigenes Recht."""
    if user.auth_method != "session":
        raise AppError(
            403, "SESSION_REQUIRED", "Links reparieren ist nur im Browser möglich, nicht per API."
        )
    if not any(
        permissions_service.feature_on(db, user.user, key)
        for key in ("feature.transfers", "feature.export_import", "feature.backups")
    ):
        raise AppError(
            403, "PERMISSION_DENIED", "Diese Funktion ist für dein Konto nicht freigegeben."
        )
    return user


class _EmbeddedVideosIn(ExportRequest):
    """Auswahl wie beim Export: Seiten und Ordner (rekursiv)."""


@router.post("/embedded-videos", response_model=Envelope[list[EmbeddedVideoOut]])
def embedded_videos(
    body: _EmbeddedVideosIn,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Eigene Videos, die die Auswahl einbettet und die nicht in der Auswahl sind.

    Senden und Export fragen damit „Mitsenden?“. Die Antwort nennt nur eigene Seiten.
    """
    rows = packages_service.embedded_videos(
        db, user.id, page_ids=body.page_ids, folder_ids=body.folder_ids
    )
    return envelope(
        [
            EmbeddedVideoOut(id=p.id, title=p.title, size_bytes=int(p.storage_bytes or 0))
            for p in rows
        ]
    )


@router.post("/relink", response_model=Envelope[RelinkResult])
def relink_pages(
    body: RelinkRequest,
    request: Request,
    user: Annotated[CurrentUser, Depends(_relink_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Links auf eigene Kopien umbiegen — je betroffener Seite eine neue Version.

    ``page_ids`` oder ``folder_id`` (rekursiv). Nur eigene, nicht gelöschte
    Seiten; fremde oder gelöschte IDs → 404. Seiten ohne reparierbare Links
    bekommen keine Version; ein zweiter Lauf ändert nichts.
    """
    pages = relink.resolve_selection(
        db, user.id, page_ids=body.page_ids, folder_id=body.folder_id
    )
    outcome = relink.repair(db, user.id, pages, request=request)
    db.commit()
    return envelope(
        RelinkResult(
            pages_changed=outcome.pages_changed,
            links_rewritten=outcome.links_rewritten,
            private_targets=outcome.private_targets,
            external=outcome.external,
            versions=outcome.versions,
        )
    )


@router.get("/{page_id}", response_model=Envelope[PageOut])
def get_page(
    page_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    tags = _load_tags_for(db, [page.id]).get(page.id, [])
    share_map = shares_service.page_share_aggregates(db, [page.id])
    privacy_map = _privacy_map(db, [page])
    return envelope(_to_out(page, tags, share_map.get(page.id), privacy_map.get(page.id)))


@router.put("/{page_id}", response_model=Envelope[PageOut])
def update_page(
    page_id: int,
    payload: PageUpdate,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Partial Update der Stammdaten (Titel, Ordner, PDF-Knopf). Sharing wandert auf
    ``PUT /api/v1/page-shares/{share_id}``.
    """
    page = _load_page(db, user, page_id)
    knowledge_service.ensure_not_template(page)
    changes: dict = {}
    fields = payload.model_fields_set

    if "title" in fields and payload.title is not None:
        page.title = payload.title.strip()
        changes["title"] = page.title
    if "folder_id" in fields:
        _verify_folder(db, payload.folder_id, page.user_id)
        page.folder_id = payload.folder_id
        changes["folder_id"] = payload.folder_id
    if "pdf_enabled" in fields and payload.pdf_enabled is not None:
        page.pdf_enabled = payload.pdf_enabled
        changes["pdf_enabled"] = page.pdf_enabled

    page.updated_at = datetime.now(timezone.utc)

    if changes:
        audit.write(
            db,
            action="page.updated",
            actor_user_id=user.id,
            target_type="page",
            target_id=page.id,
            payload=changes,
            request=request,
        )
    db.commit()
    db.refresh(page)
    tags = _load_tags_for(db, [page.id]).get(page.id, [])
    share_map = shares_service.page_share_aggregates(db, [page.id])
    privacy_map = _privacy_map(db, [page])
    return envelope(_to_out(page, tags, share_map.get(page.id), privacy_map.get(page.id)))


@router.delete("/{page_id}", status_code=204)
def delete_page(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
    purge: bool = Query(False, description="True = sofort endgültig statt Soft-Delete"),
):
    """Soft-Delete (Default) oder Purge (`?purge=true`). Eine Vorlage aus Mein
    Wissen löscht nur die Lehrkraft im Browser (W3)."""
    if user.auth_method != "session":
        knowledge_service.ensure_not_template(_load_page_any_state(db, user, page_id))
    if purge:
        page = _load_page_any_state(db, user, page_id)
        storage.delete_page_files(page)
        audit.write(
            db,
            action="page.purged",
            actor_user_id=user.id,
            target_type="page",
            target_id=page.id,
            payload={"title": page.title},
            request=request,
        )
        db.delete(page)
        db.commit()
        return Response(status_code=204)

    page = _load_page(db, user, page_id)
    page.deleted_at = datetime.now(timezone.utc)
    relink.refresh_user(db, page.user_id)
    audit.write(
        db,
        action="page.deleted",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={"title": page.title},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/{page_id}/restore", response_model=Envelope[PageOut])
def restore_page(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Soft-deletete Page aus dem Papierkorb wiederherstellen."""
    page = _load_page_any_state(db, user, page_id)
    if page.deleted_at is None:
        raise AppError(409, "PAGE_NOT_DELETED", "Diese Seite ist nicht im Papierkorb.")
    page.deleted_at = None
    page.updated_at = datetime.now(timezone.utc)
    relink.refresh_user(db, page.user_id)
    audit.write(
        db,
        action="page.restored",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={"title": page.title},
        request=request,
    )
    db.commit()
    db.refresh(page)
    tags = _load_tags_for(db, [page.id]).get(page.id, [])
    share_map = shares_service.page_share_aggregates(db, [page.id])
    privacy_map = _privacy_map(db, [page])
    return envelope(_to_out(page, tags, share_map.get(page.id), privacy_map.get(page.id)))


@router.post("/{page_id}/upload", response_model=Envelope[PageVersionOut])
async def upload_version(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:upload"))],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
    note: Optional[str] = Form(None, max_length=200),
):
    page = _load_page(db, user, page_id)
    knowledge_service.ensure_not_template(page)
    video_jobs_service.refuse_direct_upload(db, user.user, file.filename)
    content = await storage.read_upload(file, storage.upload_limit_bytes(db))
    usage.add("bytes_in", len(content), user_id=user.id)
    if not content:
        raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
    storage.check_quota(db, user.id, storage.effective_quota_mb(db, user.user), len(content))

    filename = file.filename or "upload.html"
    upload_kind = pages_service.resolve_kind(
        db,
        requested="auto",
        content=content,
        upload_filename=filename,
        page_kind=page.kind,
        user=user.user,
    )
    written = storage.write_new_version(
        db, page, content=content, upload_filename=filename, note=note, kind=upload_kind
    )
    audit.write(
        db,
        action="page.version.uploaded",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={"version": written.version, "size_bytes": written.size_bytes, "note": note},
        request=request,
    )
    db.commit()
    report = written.privacy_report
    level, _hosts, _signals = privacy_check.summary(report)
    return envelope(
        PageVersionOut(
            version=written.version,
            entry_file=written.entry_file,
            size_bytes=written.size_bytes,
            note=note,
            source="upload",
            created_at=datetime.now(timezone.utc),
            privacy_level=level,
            privacy=PrivacyReportOut.model_validate(report) if level else None,
        )
    )


@router.get("/{page_id}/versions", response_model=Envelope[list[PageVersionOut]])
def list_versions(
    page_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    rows = db.execute(
        select(PageVersion).where(PageVersion.page_id == page.id).order_by(
            PageVersion.version.desc()
        )
    ).scalars().all()
    if not privacy_check.is_enabled(db):
        return envelope([PageVersionOut.model_validate(r) for r in rows])
    # Je Version nur die Ampel; fehlende Berichte werden nachgeholt.
    items = []
    for r in rows:
        out = PageVersionOut.model_validate(r)
        out.privacy_level, _hosts, _signals = privacy_check.summary(
            storage.privacy_report_for(db, page, r)
        )
        items.append(out)
    db.commit()
    return envelope(items)


@router.get(
    "/{page_id}/versions/{version}/privacy", response_model=Envelope[PrivacyReportOut]
)
def version_privacy(
    page_id: int,
    version: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Voller Bericht des Datenschutz-Checks für eine Version.

    Fehlt der Bericht (Bestand vor Migration 0021) oder ist er veraltet,
    wird er jetzt berechnet und gespeichert. Schalter aus → 409.
    """
    page = _load_page(db, user, page_id)
    if not privacy_check.is_enabled(db):
        raise AppError(
            409, "PRIVACY_CHECK_DISABLED", "Der Datenschutz-Check ist abgeschaltet."
        )
    pv = db.execute(
        select(PageVersion).where(
            PageVersion.page_id == page.id, PageVersion.version == version
        )
    ).scalar_one_or_none()
    if pv is None:
        raise AppError(404, "VERSION_NOT_FOUND", "Diese Version existiert nicht.")
    report = storage.privacy_report_for(db, page, pv)
    db.commit()
    if not report:
        raise AppError(
            409,
            "VERSION_FILES_MISSING",
            "Die Dateien dieser Version sind nicht mehr vorhanden.",
        )
    return envelope(PrivacyReportOut.model_validate(report))


@router.post("/{page_id}/rollback", status_code=204)
def rollback(
    page_id: int,
    payload: RollbackIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    knowledge_service.ensure_not_template(page)
    written = storage.rollback_to_version(db, page, payload.version)
    audit.write(
        db,
        action="page.version.rollback",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={"new_version": written.version, "rolled_back_to": payload.version},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Stats: pro Page (alle Aufrufe über alle Shares hinweg)
# Pro-Share-Stats: siehe page_shares-Router.
# ---------------------------------------------------------------------------

@router.get("/{page_id}/stats", response_model=Envelope[StatsOut], dependencies=[Depends(require_feature("feature.stats"))])
def stats(
    page_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("stats:read"))],
    db: Annotated[Session, Depends(get_db)],
    days: int = Query(30, ge=1, le=365),
):
    page = _load_page(db, user, page_id)
    total, buckets = usage.page_views(db, [page.id], days)
    return envelope(
        StatsOut(
            total=total,
            days=days,
            series=[StatsPoint(date=d, count=c) for d, c in sorted(buckets.items())],
        )
    )


# ---------------------------------------------------------------------------
# Cover
# ---------------------------------------------------------------------------

@router.get("/{page_id}/cover", include_in_schema=False)
def get_cover(
    page_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    import mimetypes
    path = storage.resolve_cover(page)
    mime, _ = mimetypes.guess_type(path.name)
    return StreamingResponse(
        open(path, "rb"),
        media_type=mime or "image/png",
        headers={"Cache-Control": "private, max-age=300"},
    )


@router.get("/{page_id}/preview", include_in_schema=False)
def get_preview(
    page_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Automatisches Vorschaubild (WebP). Auch für Seiten im Papierkorb.

    Nur für die Besitzerin — das Bild zeigt den Inhalt auch privater und
    passwortgeschützter Seiten. Die UI hängt ``?v=<preview_updated_at>`` an,
    deshalb darf der Browser lange cachen.
    """
    page = _load_page_any_state(db, user, page_id)
    return FileResponse(
        previews.resolve_preview(page),
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@router.post("/{page_id}/cover", response_model=Envelope[PageOut])
async def upload_cover(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    page = _load_page(db, user, page_id)
    content = await file.read()
    if not content:
        raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
    page.cover_filename = storage.save_cover(page, content, file.filename or "")
    page.updated_at = datetime.now(timezone.utc)
    audit.write(
        db,
        action="page.cover.uploaded",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        request=request,
    )
    db.commit()
    db.refresh(page)
    tags = _load_tags_for(db, [page.id]).get(page.id, [])
    share_map = shares_service.page_share_aggregates(db, [page.id])
    privacy_map = _privacy_map(db, [page])
    return envelope(_to_out(page, tags, share_map.get(page.id), privacy_map.get(page.id)))


@router.delete("/{page_id}/cover", status_code=204)
def delete_cover_endpoint(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    storage.delete_cover(page)
    page.cover_filename = None
    page.updated_at = datetime.now(timezone.utc)
    audit.write(
        db,
        action="page.cover.removed",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Tags
# ---------------------------------------------------------------------------

@router.put("/{page_id}/tags", response_model=Envelope[list[TagOut]], dependencies=[Depends(require_feature("feature.folders_tags"))])
def set_tags(
    page_id: int,
    payload: PageTagsIn,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    valid_ids = set()
    if payload.tag_ids:
        rows = db.execute(
            select(Tag.id).where(
                Tag.user_id == page.user_id,
                Tag.id.in_(payload.tag_ids),
                Tag.deleted_at.is_(None),
            )
        ).scalars().all()
        valid_ids = set(rows)
        # Fremde, gelöschte oder unbekannte Tag-IDs abweisen statt still zu
        # verwerfen; dieselbe Antwort für alle drei, damit fremde IDs nicht
        # erkennbar sind (wie bei Ordnern).
        if set(payload.tag_ids) - valid_ids:
            raise NotFound("tag", "Tag nicht gefunden.")

    db.execute(PageTag.__table__.delete().where(PageTag.page_id == page.id))
    for tid in valid_ids:
        db.add(PageTag(page_id=page.id, tag_id=tid))
    db.commit()
    tags = _load_tags_for(db, [page.id]).get(page.id, [])
    return envelope(tags)
