"""Linksammlung-API: ``/api/v1/link-folders`` und ``/api/v1/links``.

Alles hinter dem Recht
``feature.links`` und dem Schalter ``links_enabled``; lesen mit Scope
``links:read``, ändern mit ``links:write``. Jede Abfrage ist auf das eigene
Konto begrenzt — fremde IDs antworten mit 404.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, ensure_feature, get_current_user, require_scope
from ..exceptions import AppError, ValidationError
from ..models import Link, LinkFolder
from ..schemas import Envelope, envelope
from ..schemas.link import (
    LinkBulkCreate,
    LinkBulkOut,
    LinkBulkSkipped,
    LinkCreate,
    LinkFolderCreate,
    LinkFolderNode,
    LinkFolderOut,
    LinkFolderUpdate,
    LinkMove,
    LinkOut,
    LinkPreviewStatusOut,
    LinkReorder,
    LinkUpdate,
    LinkUsageOut,
)
from ..services import audit
from ..services import links as links_service


def _guard(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    links_service.ensure_enabled(db)
    ensure_feature(db, user, "feature.links")


folder_router = APIRouter(
    prefix="/api/v1/link-folders", tags=["links"], dependencies=[Depends(_guard)]
)
router = APIRouter(prefix="/api/v1/links", tags=["links"], dependencies=[Depends(_guard)])

Reader = Annotated[CurrentUser, Depends(require_scope("links:read"))]
Writer = Annotated[CurrentUser, Depends(require_scope("links:write"))]
Db = Annotated[Session, Depends(get_db)]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _out(db: Session, link: Link) -> LinkOut:
    return LinkOut(
        id=link.id,
        folder_id=link.folder_id,
        url=link.url,
        host=link.host,
        title=link.title,
        fetched_title=link.fetched_title,
        display_title=link.title or link.fetched_title or link.host,
        note=link.note,
        position=link.position,
        image_mode=link.image_mode,
        variants=list(link.variants or []),
        preview_state=link.preview_state,
        preview_updated_at=link.preview_updated_at,
        has_image=links_service.image_path(db, link) is not None,
        internal=link.internal_page_id is not None,
        deleted_at=link.deleted_at,
        created_at=link.created_at,
        updated_at=link.updated_at,
    )


def _audit(db: Session, request: Request, user: CurrentUser, action: str, kind: str,
           target_id: int, payload: dict | None = None) -> None:
    # Bewusst ohne Adresse: Das Audit-Log lesen auch Admins.
    audit.write(
        db, action=action, actor_user_id=user.id, target_type=kind, target_id=target_id,
        payload=payload or {}, request=request,
    )


# --- Ordner ----------------------------------------------------------------------

def _link_counts(db: Session, user_id: int) -> dict[int, int]:
    return {
        fid: int(n)
        for fid, n in db.execute(
            select(Link.folder_id, func.count())
            .where(
                Link.user_id == user_id, Link.deleted_at.is_(None), Link.folder_id.is_not(None)
            )
            .group_by(Link.folder_id)
        ).all()
    }


@folder_router.get("", response_model=Envelope[list[LinkFolderNode]])
def list_folders(user: Reader, db: Db, trash: bool = Query(default=False)):
    """Baum der Link-Ordner. ``trash``: gelöschte Ordner, je nur der oberste."""
    if trash:
        rows = db.execute(
            select(LinkFolder)
            .where(LinkFolder.user_id == user.id, LinkFolder.deleted_at.is_not(None))
            .order_by(LinkFolder.deleted_at.desc(), LinkFolder.name)
        ).scalars().all()
        stamps = {r.id: r.deleted_at for r in rows}
        # Unterordner, die zusammen mit ihrem Elternordner gelöscht wurden,
        # kommen mit ihm zurück und stehen nicht einzeln im Papierkorb.
        tops = [r for r in rows if stamps.get(r.parent_id) != r.deleted_at]
        return envelope([LinkFolderNode.model_validate(r) for r in tops])
    rows = db.execute(
        select(LinkFolder)
        .where(LinkFolder.user_id == user.id, LinkFolder.deleted_at.is_(None))
        .order_by(func.lower(LinkFolder.name), LinkFolder.id)
    ).scalars().all()
    counts = _link_counts(db, user.id)
    nodes = {r.id: LinkFolderNode.model_validate(r) for r in rows}
    roots: list[LinkFolderNode] = []
    for r in rows:
        node = nodes[r.id]
        node.link_count = counts.get(r.id, 0)
        if r.parent_id is not None and r.parent_id in nodes:
            nodes[r.parent_id].children.append(node)
        else:
            roots.append(node)
    return envelope(roots)


@folder_router.post("", response_model=Envelope[LinkFolderOut], status_code=201)
def create_folder(payload: LinkFolderCreate, request: Request, user: Writer, db: Db):
    if not payload.name.strip():
        raise ValidationError("Bitte einen Namen eingeben.", field="name")
    folder = links_service.create_folder(db, user.id, payload.name, payload.parent_id)
    _audit(db, request, user, "link_folder.create", "link_folder", folder.id,
           {"name": folder.name, "parent_id": folder.parent_id})
    db.commit()
    db.refresh(folder)
    return envelope(LinkFolderOut.model_validate(folder))


@folder_router.put("/{fid}", response_model=Envelope[LinkFolderOut])
def update_folder(fid: int, payload: LinkFolderUpdate, request: Request, user: Writer, db: Db):
    folder = links_service.own_folder(db, user.id, fid)
    fields = payload.model_fields_set
    if "name" in fields and payload.name is not None:
        if not payload.name.strip():
            raise ValidationError("Bitte einen Namen eingeben.", field="name")
        folder.name = payload.name.strip()
        folder.updated_at = _now()
    if "parent_id" in fields:
        links_service.move_folder(db, folder, payload.parent_id)
    _audit(db, request, user, "link_folder.update", "link_folder", folder.id,
           {"fields": sorted(fields)})
    db.commit()
    db.refresh(folder)
    out = LinkFolderOut.model_validate(folder)
    out.link_count = _link_counts(db, user.id).get(folder.id, 0)
    return envelope(out)


@folder_router.delete("/{fid}", status_code=204)
def delete_folder(fid: int, request: Request, user: Writer, db: Db,
                  permanent: bool = Query(default=False)):
    """In den Papierkorb, mit Unterordnern und Links. ``permanent``: aus dem
    Papierkorb endgültig löschen."""
    if permanent:
        folder = links_service.own_folder(db, user.id, fid, trashed=True)
        uuids = links_service.purge_folder(db, folder)
        _audit(db, request, user, "link_folder.purge", "link_folder", fid, {"links": len(uuids)})
        db.commit()
        links_service.remove_files(uuids)
        return Response(status_code=204)
    folder = links_service.own_folder(db, user.id, fid)
    folders, links = links_service.trash_folder(db, folder)
    _audit(db, request, user, "link_folder.delete", "link_folder", fid,
           {"folders": folders, "links": links})
    db.commit()
    return Response(status_code=204)


@folder_router.post("/{fid}/restore", response_model=Envelope[LinkFolderOut])
def restore_folder(fid: int, request: Request, user: Writer, db: Db):
    folder = links_service.own_folder(db, user.id, fid, trashed=True)
    folders, links = links_service.restore_folder(db, folder)
    _audit(db, request, user, "link_folder.restore", "link_folder", fid,
           {"folders": folders, "links": links})
    db.commit()
    db.refresh(folder)
    return envelope(LinkFolderOut.model_validate(folder))


# --- Links -----------------------------------------------------------------------

@router.get("", response_model=Envelope[list[LinkOut]])
def list_links(
    user: Reader,
    db: Db,
    folder_id: int | None = Query(default=None),
    root: bool = Query(default=False, description="Nur Links der obersten Ebene"),
    q: str | None = Query(default=None, max_length=200),
    trash: bool = Query(default=False),
):
    """Links eines Ordners, der obersten Ebene (``root``) oder — mit ``q`` oder
    ohne Angabe — des ganzen Kontos. ``trash``: Links im Papierkorb, die nicht
    zusammen mit ihrem Ordner gelöscht wurden."""
    stmt = select(Link).where(Link.user_id == user.id)
    if trash:
        stmt = (
            stmt.outerjoin(LinkFolder, LinkFolder.id == Link.folder_id)
            .where(
                Link.deleted_at.is_not(None),
                (Link.folder_id.is_(None)) | (LinkFolder.deleted_at.is_distinct_from(Link.deleted_at)),
            )
            .order_by(Link.deleted_at.desc(), Link.id.desc())
        )
    else:
        stmt = stmt.where(Link.deleted_at.is_(None))
        term = (q or "").strip()
        if term:
            stmt = stmt.where(links_service.search_filter(term))
        elif folder_id is not None:
            links_service.own_folder(db, user.id, folder_id)
            stmt = stmt.where(Link.folder_id == folder_id)
        elif root:
            stmt = stmt.where(Link.folder_id.is_(None))
        stmt = stmt.order_by(Link.position, Link.id)
    rows = db.execute(stmt.limit(links_service.MAX_PER_ACCOUNT_MAX)).scalars().all()
    return envelope([_out(db, link) for link in rows])


@router.get("/usage", response_model=Envelope[LinkUsageOut])
def usage(user: Reader, db: Db):
    return envelope(
        LinkUsageOut(
            count=links_service.count_active(db, user.id),
            limit=links_service.max_per_account(db),
        )
    )


@router.get("/preview-status", response_model=Envelope[list[LinkPreviewStatusOut]])
def preview_status(
    user: Reader,
    db: Db,
    ids: str = Query(..., max_length=1200, description="Komma-getrennte Link-IDs (max. 100)"),
):
    """Zustand offener Vorschauen — die Oberfläche lädt damit Kacheln nach."""
    try:
        link_ids = {int(part) for part in ids.split(",") if part.strip()}
    except ValueError as exc:
        raise ValidationError("IDs müssen Zahlen sein.", field="ids") from exc
    if not link_ids or len(link_ids) > 100:
        raise ValidationError("Zwischen 1 und 100 IDs angeben.", field="ids")
    rows = db.execute(
        select(Link).where(Link.id.in_(link_ids), Link.user_id == user.id).order_by(Link.id)
    ).scalars().all()
    return envelope([
        LinkPreviewStatusOut(
            id=link.id,
            preview_state=link.preview_state,
            preview_updated_at=link.preview_updated_at,
            has_image=links_service.image_path(db, link) is not None,
            display_title=link.title or link.fetched_title or link.host,
        )
        for link in rows
    ])


@router.post("", response_model=Envelope[LinkOut], status_code=201)
def create_link(payload: LinkCreate, request: Request, user: Writer, db: Db):
    link = links_service.create_link(
        db, user.user, url=payload.url, title=payload.title, note=payload.note,
        folder_id=payload.folder_id,
    )
    _audit(db, request, user, "link.create", "link", link.id, {"host": link.host})
    db.commit()
    db.refresh(link)
    return envelope(_out(db, link))


@router.post("/bulk", response_model=Envelope[LinkBulkOut], status_code=201)
def create_links(payload: LinkBulkCreate, request: Request, user: Writer, db: Db):
    """Bis zu 20 Adressen auf einmal. Ungültige Zeilen werden übersprungen und
    genannt; Obergrenze und Budget brechen den ganzen Aufruf ab."""
    urls = [u.strip() for u in payload.urls if u and u.strip()]
    if not urls:
        raise ValidationError("Bitte mindestens eine Adresse eingeben.", field="urls")
    if payload.folder_id is not None:
        links_service.own_folder(db, user.id, payload.folder_id)
    created: list[Link] = []
    skipped: list[LinkBulkSkipped] = []
    seen: set[str] = set()
    for raw in urls:
        try:
            clean, _host = links_service.normalize_url(raw, field="urls")
        except ValidationError as exc:
            skipped.append(LinkBulkSkipped(url=raw[:200], message=exc.detail["message"]
                                           if isinstance(exc.detail, dict) else str(exc.detail)))
            continue
        if clean in seen:
            continue
        seen.add(clean)
        created.append(
            links_service.create_link(db, user.user, url=clean, folder_id=payload.folder_id)
        )
    if created:
        _audit(db, request, user, "link.create", "link", created[0].id, {"count": len(created)})
    db.commit()
    for link in created:
        db.refresh(link)
    return envelope(LinkBulkOut(created=[_out(db, link) for link in created], skipped=skipped))


@router.post("/move", status_code=204)
def move_links(payload: LinkMove, request: Request, user: Writer, db: Db):
    if payload.folder_id is not None:
        links_service.own_folder(db, user.id, payload.folder_id)
    rows = db.execute(
        select(Link).where(
            Link.id.in_(set(payload.ids)), Link.user_id == user.id, Link.deleted_at.is_(None)
        ).order_by(Link.position, Link.id)
    ).scalars().all()
    if len(rows) != len(set(payload.ids)):
        raise AppError(404, "LINK_NOT_FOUND", "Mindestens ein Link wurde nicht gefunden.")
    position = links_service.next_position(db, user.id, payload.folder_id)
    now = _now()
    for link in rows:
        if link.folder_id == payload.folder_id:
            continue
        link.folder_id = payload.folder_id
        link.position = position
        link.updated_at = now
        position += 1
    db.commit()
    return Response(status_code=204)


@router.post("/reorder", status_code=204)
def reorder_links(payload: LinkReorder, user: Writer, db: Db):
    """Reihenfolge eines Ordners speichern: ``ids`` in der neuen Folge.
    Nicht genannte Links des Ordners rücken dahinter."""
    if payload.folder_id is not None:
        links_service.own_folder(db, user.id, payload.folder_id)
    if len(set(payload.ids)) != len(payload.ids):
        raise ValidationError("Jede ID darf nur einmal vorkommen.", field="ids")
    stmt = select(Link).where(Link.user_id == user.id, Link.deleted_at.is_(None))
    stmt = stmt.where(
        Link.folder_id.is_(None) if payload.folder_id is None
        else Link.folder_id == payload.folder_id
    )
    rows = {link.id: link for link in db.execute(stmt.order_by(Link.position, Link.id)).scalars()}
    if not set(payload.ids).issubset(rows):
        raise AppError(404, "LINK_NOT_FOUND", "Mindestens ein Link liegt nicht in diesem Ordner.")
    order = [*payload.ids, *[lid for lid in rows if lid not in set(payload.ids)]]
    for position, lid in enumerate(order):
        rows[lid].position = position
    db.commit()
    return Response(status_code=204)


@router.get("/{lid}", response_model=Envelope[LinkOut])
def get_link(lid: int, user: Reader, db: Db):
    return envelope(_out(db, links_service.own_link(db, user.id, lid, trashed=None)))


@router.put("/{lid}", response_model=Envelope[LinkOut])
def update_link(lid: int, payload: LinkUpdate, request: Request, user: Writer, db: Db):
    link = links_service.own_link(db, user.id, lid)
    fields = payload.model_fields_set
    if "url" in fields and payload.url is not None:
        links_service.change_url(db, user.user, link, payload.url)
    if "title" in fields:
        link.title = links_service.clean_text(payload.title, links_service.TITLE_MAX)
    if "note" in fields:
        link.note = links_service.clean_text(
            payload.note, links_service.NOTE_MAX, single_line=False
        )
    if "folder_id" in fields and payload.folder_id != link.folder_id:
        if payload.folder_id is not None:
            links_service.own_folder(db, user.id, payload.folder_id)
        link.folder_id = payload.folder_id
        link.position = links_service.next_position(db, user.id, payload.folder_id)
    if "image_mode" in fields and payload.image_mode is not None:
        if payload.image_mode == "custom" and "custom" not in (link.variants or []):
            raise ValidationError("Lade zuerst ein eigenes Bild hoch.", field="image_mode")
        link.image_mode = payload.image_mode
    link.updated_at = _now()
    db.commit()
    db.refresh(link)
    return envelope(_out(db, link))


@router.delete("/{lid}", status_code=204)
def delete_link(lid: int, request: Request, user: Writer, db: Db,
                permanent: bool = Query(default=False)):
    """In den Papierkorb. ``permanent``: aus dem Papierkorb endgültig löschen."""
    if permanent:
        link = links_service.own_link(db, user.id, lid, trashed=True)
        link_uuid = link.uuid
        db.delete(link)
        _audit(db, request, user, "link.purge", "link", lid)
        db.commit()
        links_service.remove_files([link_uuid])
        return Response(status_code=204)
    link = links_service.own_link(db, user.id, lid)
    links_service.trash_link(link)
    _audit(db, request, user, "link.delete", "link", lid)
    db.commit()
    return Response(status_code=204)


@router.post("/{lid}/restore", response_model=Envelope[LinkOut])
def restore_link(lid: int, request: Request, user: Writer, db: Db):
    link = links_service.own_link(db, user.id, lid, trashed=True)
    links_service.restore_link(db, link)
    _audit(db, request, user, "link.restore", "link", lid)
    db.commit()
    db.refresh(link)
    return envelope(_out(db, link))


@router.post("/{lid}/refresh", response_model=Envelope[LinkOut])
def refresh_link(lid: int, user: Writer, db: Db):
    """Vorschaubild und Titel neu holen."""
    link = links_service.own_link(db, user.id, lid)
    links_service.request_refresh(db, user.user, link)
    db.commit()
    db.refresh(link)
    return envelope(_out(db, link))


@router.get("/{lid}/image", include_in_schema=False)
def get_image(lid: int, user: Reader, db: Db):
    """Bild der Kachel (WebP). Die Oberfläche hängt ``?v=…`` an, deshalb darf
    der Browser lange cachen."""
    link = links_service.own_link(db, user.id, lid, trashed=None)
    path = links_service.image_path(db, link)
    if path is None:
        raise AppError(404, "LINK_IMAGE_NOT_READY", "Für diesen Link gibt es kein Bild.")
    return FileResponse(
        path, media_type="image/webp", headers={"Cache-Control": "private, max-age=86400"}
    )


@router.post("/{lid}/image", response_model=Envelope[LinkOut])
async def upload_image(lid: int, user: Writer, db: Db, file: UploadFile = File(...)):
    """Eigenes Bild für die Kachel (PNG, JPG, WebP; höchstens 5 MB)."""
    link = links_service.own_link(db, user.id, lid)
    content = await file.read(links_service.CUSTOM_MAX_BYTES + 1)
    if not content:
        raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
    links_service.save_custom(link, content, file.filename or "")
    link.updated_at = _now()
    db.commit()
    db.refresh(link)
    return envelope(_out(db, link))


@router.delete("/{lid}/image", response_model=Envelope[LinkOut])
def delete_image(lid: int, user: Writer, db: Db):
    link = links_service.own_link(db, user.id, lid)
    links_service.remove_custom(link)
    link.updated_at = _now()
    db.commit()
    db.refresh(link)
    return envelope(_out(db, link))
