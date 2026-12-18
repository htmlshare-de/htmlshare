"""Folder-Shares-API.

Pfade analog zu page_shares:

- ``GET   /api/v1/folders/{folder_id}/shares``         — Liste
- ``POST  /api/v1/folders/{folder_id}/shares``         — Anlegen
- ``GET   /api/v1/folder-shares/{share_id}``           — Einzel-Lesen
- ``PUT   /api/v1/folder-shares/{share_id}``           — Update
- ``DELETE /api/v1/folder-shares/{share_id}``          — Löschen (hard)
- ``GET   /api/v1/folder-shares/{share_id}/qr``        — QR-PNG
- ``GET   /api/v1/folder-shares/{share_id}/embed``     — Iframe-Snippet

Folder-Stats werden nicht pro Share, sondern auf Folder-Ebene
aggregiert (alle Page-Aufrufe im Subtree, über alle Shares) — siehe
``GET /api/v1/folders/{fid}/stats`` in ``routers/folders.py``.
"""
from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Annotated

import qrcode
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, can_see_others, ensure_feature, others_for, require_scope
from ..exceptions import NotFound
from ..models import Folder, FolderShare
from ..schemas import Envelope, envelope
from ..schemas.page import EmbedOut
from ..schemas.share import (
    FolderShareCreate,
    FolderShareOut,
    FolderShareUpdate,
)
from ..services import audit, settings as settings_repo, shares as shares_service, visibility
from ..services.crypto import hash_password

from ..services import reports as reports_service

list_router = APIRouter(prefix="/api/v1/folders/{folder_id}/shares", tags=["folder_shares"])
share_router = APIRouter(prefix="/api/v1/folder-shares", tags=["folder_shares"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_folder(db: Session, user: CurrentUser, folder_id: int) -> Folder:
    folder = db.execute(
        select(Folder).where(Folder.id == folder_id, Folder.deleted_at.is_(None))
    ).scalar_one_or_none()
    if folder is None or (folder.user_id != user.id and not can_see_others(db, user, folder.user_id)):
        raise NotFound("folder", "Ordner nicht gefunden.")
    return folder


def _to_out(share: FolderShare) -> FolderShareOut:
    out = FolderShareOut.model_validate(share)
    out.has_password = share.password_hash is not None
    return out


# ---------------------------------------------------------------------------
# Liste / Anlegen
# ---------------------------------------------------------------------------

@list_router.get("", response_model=Envelope[list[FolderShareOut]])
def list_shares(
    folder_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    folder = _load_folder(db, user, folder_id)
    rows = db.execute(
        select(FolderShare).where(
            FolderShare.folder_id == folder.id, FolderShare.deleted_at.is_(None)
        ).order_by(FolderShare.created_at.asc(), FolderShare.id.asc())
    ).scalars().all()
    return envelope([_to_out(r) for r in rows])


@list_router.post("", response_model=Envelope[FolderShareOut], status_code=201)
def create_share(
    folder_id: int,
    payload: FolderShareCreate,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("folders:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    ensure_feature(db, user, "feature.shares")
    folder = _load_folder(db, user, folder_id)
    # Solange eine Freigabe dieses Ordners gesperrt ist: keine neue Adresse.
    reports_service.ensure_item_free(db, reports_service.FOLDER, folder.id)
    shares_service.assert_under_limit(
        db, FolderShare, FolderShare.folder_id, folder.id
    )
    custom = (payload.custom_slug or "").strip() or None
    if custom:
        ensure_feature(db, user, "feature.custom_slug")
    shares_service.ensure_slug_unique(db, FolderShare, custom)

    fields = payload.model_fields_set
    if "expires_at" in fields:
        effective_expires_at = payload.expires_at
    else:
        effective_expires_at = visibility.default_expiry()

    share = FolderShare(
        folder_id=folder.id,
        user_id=folder.user_id,
        name=payload.name.strip(),
        slug=shares_service.fresh_slug(db, FolderShare),
        custom_slug=custom,
        is_public=payload.is_public,
        password_hash=hash_password(payload.password) if payload.password else None,
        expires_at=effective_expires_at,
    )
    db.add(share)
    db.flush()
    audit.write(
        db,
        action="folder_share.create",
        actor_user_id=user.id,
        target_type="folder_share",
        target_id=share.id,
        payload={
            "folder_id": folder.id,
            "name": share.name,
            "is_public": share.is_public,
            "custom_slug": share.custom_slug,
        },
        request=request,
    )
    db.commit()
    db.refresh(share)
    return envelope(_to_out(share))


# ---------------------------------------------------------------------------
# Einzeloperationen
# ---------------------------------------------------------------------------

@share_router.get("/{share_id}", response_model=Envelope[FolderShareOut])
def get_share(
    share_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_folder_share(db, share_id, user.id, others_for(db, user))
    return envelope(_to_out(share))


@share_router.put("/{share_id}", response_model=Envelope[FolderShareOut])
def update_share(
    share_id: int,
    payload: FolderShareUpdate,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("folders:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_folder_share(db, share_id, user.id, others_for(db, user))
    reports_service.ensure_editable(share)
    fields = payload.model_fields_set
    ensure_feature(db, user, "feature.shares")
    if "custom_slug" in fields and payload.custom_slug:
        ensure_feature(db, user, "feature.custom_slug")
    changes: dict = {}

    if "name" in fields and payload.name is not None:
        share.name = payload.name.strip()
        changes["name"] = share.name
    if "custom_slug" in fields:
        new_slug = payload.custom_slug or None
        shares_service.ensure_slug_unique(
            db, FolderShare, new_slug, exclude_id=share.id
        )
        share.custom_slug = new_slug
        changes["custom_slug"] = new_slug
    if "is_public" in fields and payload.is_public is not None:
        share.is_public = payload.is_public
        changes["is_public"] = share.is_public
    if "password" in fields:
        share.password_hash = (
            hash_password(payload.password) if payload.password else None
        )
        changes["password_changed"] = True
    if "expires_at" in fields:
        share.expires_at = payload.expires_at
        changes["expires_at"] = (
            payload.expires_at.isoformat() if payload.expires_at else None
        )

    share.updated_at = datetime.now(timezone.utc)
    if changes:
        audit.write(
            db,
            action="folder_share.update",
            actor_user_id=user.id,
            target_type="folder_share",
            target_id=share.id,
            payload={"changes": changes},
            request=request,
        )
    db.commit()
    db.refresh(share)
    return envelope(_to_out(share))


@share_router.delete("/{share_id}", status_code=204)
def delete_share(
    share_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("folders:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_folder_share(db, share_id, user.id, others_for(db, user))
    audit.write(
        db,
        action="folder_share.delete",
        actor_user_id=user.id,
        target_type="folder_share",
        target_id=share.id,
        payload={
            "folder_id": share.folder_id,
            "name": share.name,
            "slug": share.slug,
        },
        request=request,
    )
    if share.blocked_at is not None:
        # Wie bei Seiten-Freigaben: gesperrt heißt ausblenden statt löschen.
        share.deleted_at = datetime.now(timezone.utc)
    else:
        db.delete(share)
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# QR
# ---------------------------------------------------------------------------

@share_router.get("/{share_id}/qr")
def qr_png(
    share_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_folder_share(db, share_id, user.id, others_for(db, user))
    pages_host = settings_repo.get_scalar(db, "pages_host", "")
    url = f"https://{pages_host}/f/{share.custom_slug or share.slug}"
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


# ---------------------------------------------------------------------------
# Embed-Snippet pro Folder-Share. Wird auch für nicht-public Shares
# zurückgegeben — der iframe-Empfänger sieht dann nichts, aber der Owner
# darf das Snippet vorbereiten; die UI zeigt einen Hinweis-Alert in dem Fall.
# ---------------------------------------------------------------------------

@share_router.get("/{share_id}/embed", response_model=Envelope[EmbedOut])
def embed(
    share_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_folder_share(db, share_id, user.id, others_for(db, user))
    pages_host = settings_repo.get_scalar(db, "pages_host", "")
    url = f"https://{pages_host}/f/{share.custom_slug or share.slug}"
    snippet = (
        f'<iframe src="{url}" width="100%" height="600" '
        'style="border:0;border-radius:8px" loading="lazy"></iframe>'
    )
    return envelope(EmbedOut(url=url, snippet=snippet))
