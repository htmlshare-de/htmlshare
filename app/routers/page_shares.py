"""Page-Shares-API.

Pfade:

- ``GET   /api/v1/pages/{page_id}/shares``             — Liste
- ``POST  /api/v1/pages/{page_id}/shares``             — Anlegen
- ``GET   /api/v1/page-shares/{share_id}``             — Einzel-Lesen
- ``PUT   /api/v1/page-shares/{share_id}``             — Update
- ``DELETE /api/v1/page-shares/{share_id}``            — Löschen (hard)
- ``GET   /api/v1/page-shares/{share_id}/qr``          — QR-PNG
- ``GET   /api/v1/page-shares/{share_id}/embed``       — Iframe-Snippet
- ``GET   /api/v1/page-shares/{share_id}/stats``       — Stats nur dieser Share
"""
from __future__ import annotations

import io
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Annotated

import qrcode
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, can_see_others, ensure_feature, others_for, require_scope
from ..exceptions import AppError, NotFound
from ..models import AccessLog, Page, PageShare
from ..schemas import Envelope, envelope
from ..schemas.page import EmbedOut, StatsOut, StatsPoint
from ..schemas.share import PageShareCreate, PageShareOut, PageShareUpdate
from ..services import (
    audit,
    relink,
    responses as responses_service,
    settings as settings_repo,
    shares as shares_service,
    visibility,
)
from ..services.crypto import hash_password

# Zwei Router: Liste pro Page + Einzeloperationen am Share
from ..services import reports as reports_service
from ..services import knowledge as knowledge_service

list_router = APIRouter(prefix="/api/v1/pages/{page_id}/shares", tags=["page_shares"])
share_router = APIRouter(prefix="/api/v1/page-shares", tags=["page_shares"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_page(db: Session, user: CurrentUser, page_id: int) -> Page:
    page = db.execute(
        select(Page).where(Page.id == page_id, Page.deleted_at.is_(None))
    ).scalar_one_or_none()
    if page is None or (page.user_id != user.id and not can_see_others(db, user, page.user_id)):
        raise NotFound("page", "Seite nicht gefunden.")
    return page


def _to_out(db: Session, share: PageShare, count: int | None = None) -> PageShareOut:
    out = PageShareOut.model_validate(share)
    out.has_password = share.password_hash is not None
    out.responses_count = (
        responses_service.count(db, share.id) if count is None else count
    )
    return out


# ---------------------------------------------------------------------------
# Liste / Anlegen
# ---------------------------------------------------------------------------

@list_router.get("", response_model=Envelope[list[PageShareOut]])
def list_shares(
    page_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Alle Shares dieser Page (älteste zuerst)."""
    page = _load_page(db, user, page_id)
    rows = db.execute(
        select(PageShare).where(
            PageShare.page_id == page.id, PageShare.deleted_at.is_(None)
        ).order_by(PageShare.created_at.asc(), PageShare.id.asc())
    ).scalars().all()
    counts = responses_service.counts(db, [r.id for r in rows])
    return envelope([_to_out(db, r, counts.get(r.id, 0)) for r in rows])


@list_router.post("", response_model=Envelope[PageShareOut], status_code=201)
def create_share(
    page_id: int,
    payload: PageShareCreate,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Neue Share für eine Page anlegen.

    ``expires_at`` darf ``null`` heißen "unbegrenzt"; nicht gesetzt =
    Default-Ablauf (365d). Custom-Slug wird auf Konflikt geprüft.
    """
    ensure_feature(db, user, "feature.shares")
    page = _load_page(db, user, page_id)
    knowledge_service.ensure_shareable(page)
    # Solange eine Freigabe dieser Seite gesperrt ist: keine neue Adresse.
    reports_service.ensure_item_free(db, reports_service.PAGE, page.id)
    shares_service.assert_under_limit(db, PageShare, PageShare.page_id, page.id)

    custom = (payload.custom_slug or "").strip() or None
    if custom:
        ensure_feature(db, user, "feature.custom_slug")
    shares_service.ensure_slug_unique(db, PageShare, custom)

    fields = payload.model_fields_set
    if "expires_at" in fields:
        effective_expires_at = payload.expires_at
    else:
        effective_expires_at = visibility.default_expiry()

    share = PageShare(
        page_id=page.id,
        user_id=page.user_id,
        name=payload.name.strip(),
        slug=shares_service.fresh_slug(db, PageShare),
        custom_slug=custom,
        is_public=payload.is_public,
        password_hash=hash_password(payload.password) if payload.password else None,
        expires_at=effective_expires_at,
    )
    db.add(share)
    db.flush()
    responses_service.set_mode(db, share, payload.responses_mode)

    audit.write(
        db,
        action="page_share.create",
        actor_user_id=user.id,
        target_type="page_share",
        target_id=share.id,
        payload={
            "page_id": page.id,
            "name": share.name,
            "is_public": share.is_public,
            "custom_slug": share.custom_slug,
            "responses_mode": share.responses_mode,
        },
        request=request,
    )
    relink.refresh_user(db, share.user_id)
    db.commit()
    db.refresh(share)
    return envelope(_to_out(db, share))


# ---------------------------------------------------------------------------
# Einzeloperationen
# ---------------------------------------------------------------------------

@share_router.get("/{share_id}", response_model=Envelope[PageShareOut])
def get_share(
    share_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_page_share(db, share_id, user.id, others_for(db, user))
    return envelope(_to_out(db, share))


@share_router.put("/{share_id}", response_model=Envelope[PageShareOut])
def update_share(
    share_id: int,
    payload: PageShareUpdate,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Partial-Update einer Share. Semantik via ``model_fields_set``:
    nicht gesetzte Felder bleiben; ``null`` entfernt Passwort/Slug/Ablauf.
    """
    share = shares_service.load_page_share(db, share_id, user.id, others_for(db, user))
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
            db, PageShare, new_slug, exclude_id=share.id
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
        # NIE Passwort-Inhalt loggen — nur Fact-of-Change.
        changes["password_changed"] = True
    if "expires_at" in fields:
        share.expires_at = payload.expires_at
        changes["expires_at"] = (
            payload.expires_at.isoformat() if payload.expires_at else None
        )
    # Nach is_public — die Stufe hängt davon ab, ob die Freigabe öffentlich ist.
    if "responses_mode" in fields and payload.responses_mode is not None:
        if payload.responses_mode != share.responses_mode:
            changes["responses_mode"] = payload.responses_mode
        responses_service.set_mode(db, share, payload.responses_mode)

    share.updated_at = datetime.now(timezone.utc)
    if changes:
        audit.write(
            db,
            action="page_share.update",
            actor_user_id=user.id,
            target_type="page_share",
            target_id=share.id,
            payload={"changes": changes},
            request=request,
        )
    relink.refresh_user(db, share.user_id)
    db.commit()
    db.refresh(share)
    return envelope(_to_out(db, share))


@share_router.delete("/{share_id}", status_code=204)
def delete_share(
    share_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Hard-Delete der Share. Public-URL ist sofort 404.

    AccessLog-Zeilen bleiben (FK ist ON DELETE SET NULL) — historische
    Statistik bleibt für die zugehörige Page erhalten, ohne dass die
    gelöschte Share über das Audit-Log nochmal auftauchen muss.
    """
    share = shares_service.load_page_share(db, share_id, user.id, others_for(db, user))
    audit.write(
        db,
        action="page_share.delete",
        actor_user_id=user.id,
        target_type="page_share",
        target_id=share.id,
        payload={
            "page_id": share.page_id,
            "name": share.name,
            "slug": share.slug,
        },
        request=request,
    )
    owner_id = share.user_id
    if share.blocked_at is not None:
        # Von der Administration gesperrt: Die Zeile bleibt (ausgeblendet),
        # damit die Seite gebunden ist und keine neue Adresse bekommt
        # (D3).
        share.deleted_at = datetime.now(timezone.utc)
    else:
        db.delete(share)
    relink.refresh_user(db, owner_id)
    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# QR / Embed
# ---------------------------------------------------------------------------

@share_router.get("/{share_id}/qr")
def qr_png(
    share_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_page_share(db, share_id, user.id, others_for(db, user))
    pages_host = settings_repo.get_scalar(db, "pages_host", "")
    url = f"https://{pages_host}/p/{share.custom_slug or share.slug}"
    img = qrcode.make(url)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png")


@share_router.get("/{share_id}/embed", response_model=Envelope[EmbedOut])
def embed(
    share_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = shares_service.load_page_share(db, share_id, user.id, others_for(db, user))
    pages_host = settings_repo.get_scalar(db, "pages_host", "")
    url = f"https://{pages_host}/p/{share.custom_slug or share.slug}"
    # Eine YouTube-Seite bettet selbst einen Player ein; ohne ``allow`` ginge
    # dort im fremden System (Moodle, IServ) kein Vollbild.
    allow = (
        ' allow="fullscreen; autoplay; encrypted-media; picture-in-picture" allowfullscreen'
        if getattr(db.get(Page, share.page_id), "kind", None) == "youtube"
        else ""
    )
    snippet = (
        f'<iframe src="{url}" width="100%" height="600" '
        f'style="border:0;border-radius:8px" loading="lazy"{allow}></iframe>'
    )
    return envelope(EmbedOut(url=url, snippet=snippet))


# ---------------------------------------------------------------------------
# Stats pro Share (filtert AccessLog auf share_id)
# ---------------------------------------------------------------------------

@share_router.get("/{share_id}/stats", response_model=Envelope[StatsOut])
def stats(
    share_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("stats:read"))],
    db: Annotated[Session, Depends(get_db)],
    days: int = Query(30, ge=1, le=365),
):
    share = shares_service.load_page_share(db, share_id, user.id, others_for(db, user))
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(AccessLog.accessed_at).where(
            AccessLog.share_id == share.id, AccessLog.accessed_at >= since
        )
    ).scalars().all()
    buckets: dict[str, int] = defaultdict(int)
    for ts in rows:
        buckets[ts.date().isoformat()] += 1
    return envelope(
        StatsOut(
            total=len(rows),
            days=days,
            series=[StatsPoint(date=d, count=c) for d, c in sorted(buckets.items())],
        )
    )
