"""YouTube-Seiten: ``/api/v1/youtube`` (Plan 2026-12-20-youtube-teilen).

Hinter Schalter ``youtube_enabled`` und Recht ``feature.youtube``; Scope
``pages:write``. Ändern nur an eigenen Seiten. Die Seite selbst lesen,
umbenennen, verschieben, freigeben und löschen geht wie bei jeder Seite über
``/api/v1/pages``.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_scope
from ..exceptions import NotFound
from ..models import Page
from ..schemas import Envelope, envelope
from ..schemas.page import PageOut
from ..schemas.youtube import YoutubeClipUpdate, YoutubeCreate, YoutubePreviewIn, YoutubePreviewOut
from ..services import audit, shares as shares_service
from ..services import youtube as youtube_service
from .pages import _to_out

router = APIRouter(prefix="/api/v1/youtube", tags=["youtube"])

Writer = Annotated[CurrentUser, Depends(require_scope("pages:write"))]
Db = Annotated[Session, Depends(get_db)]


def _own_youtube_page(db: Session, user: CurrentUser, page_id: int) -> Page:
    page = db.get(Page, page_id)
    if page is None or page.deleted_at is not None or page.user_id != user.id:
        raise NotFound("page", "Seite nicht gefunden.")
    return page


def _out(db: Session, page: Page) -> PageOut:
    share_map = shares_service.page_share_aggregates(db, [page.id])
    return _to_out(page, [], share_map.get(page.id), None)


@router.post("/preview", response_model=Envelope[YoutubePreviewOut])
def preview(body: YoutubePreviewIn, user: Writer, db: Db):
    """Titel und Kanal zu einer Adresse, für den Dialog. Legt nichts an."""
    youtube_service.require_allowed(db, user.user)
    return envelope(YoutubePreviewOut(**youtube_service.preview(body.url)))


@router.post("", response_model=Envelope[PageOut], status_code=201)
def create(body: YoutubeCreate, request: Request, user: Writer, db: Db):
    """Neue YouTube-Seite mit Freigabe. Startbild und Titel holt der Server."""
    created = youtube_service.create(
        db, user.user, url=body.url, title=body.title, start=body.start, end=body.end,
        folder_id=body.folder_id, is_public=body.is_public,
    )
    page = created.page
    meta = youtube_service.meta_of(db, page) or {}
    audit.write(
        db,
        action="page.created",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={"size_bytes": created.written.size_bytes, "kind": page.kind,
                 "video_id": meta.get("video_id")},
        request=request,
    )
    db.commit()
    db.refresh(page)
    return envelope(_out(db, page))


@router.put("/{page_id}", response_model=Envelope[PageOut])
def update_clip(page_id: int, body: YoutubeClipUpdate, request: Request, user: Writer, db: Db):
    """Neuer Ausschnitt (neue Version, die alte wird gelöscht; Adresse bleibt)."""
    page = _own_youtube_page(db, user, page_id)
    written = youtube_service.update_clip(db, user.user, page, start=body.start, end=body.end)
    audit.write(
        db,
        action="page.version.uploaded",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={"version": written.version, "kind": page.kind, "note": "Ausschnitt"},
        request=request,
    )
    db.commit()
    db.refresh(page)
    return envelope(_out(db, page))
