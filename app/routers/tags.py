"""Tags-API (`/api/v1/tags`) — User-skalierte Tags."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_feature, require_scope
from ..exceptions import Conflict, NotFound
from ..models import Tag
from ..schemas import Envelope, envelope
from ..schemas.tag import TagCreate, TagOut

router = APIRouter(prefix="/api/v1/tags", tags=["tags"])


@router.get("", response_model=Envelope[list[TagOut]])
def list_tags(
    user: Annotated[CurrentUser, Depends(require_scope("tags:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    rows = db.execute(
        select(Tag).where(Tag.user_id == user.id, Tag.deleted_at.is_(None)).order_by(Tag.name)
    ).scalars().all()
    return envelope([TagOut.model_validate(r) for r in rows])


@router.post("", response_model=Envelope[TagOut], status_code=201, dependencies=[Depends(require_feature("feature.folders_tags"))])
def create_tag(
    payload: TagCreate,
    user: Annotated[CurrentUser, Depends(require_scope("tags:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    name = payload.name.strip()
    existing = db.execute(
        select(Tag.id).where(
            Tag.user_id == user.id,
            Tag.deleted_at.is_(None),
            Tag.name.ilike(name),
        )
    ).first()
    if existing:
        raise Conflict("TAG_TAKEN", "Ein Tag mit diesem Namen existiert bereits.", field="name")
    tag = Tag(user_id=user.id, name=name, color=payload.color)
    db.add(tag)
    db.commit()
    db.refresh(tag)
    return envelope(TagOut.model_validate(tag))


@router.delete("/{tid}", status_code=204, dependencies=[Depends(require_feature("feature.folders_tags"))])
def delete_tag(
    tid: int,
    user: Annotated[CurrentUser, Depends(require_scope("tags:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    tag = db.execute(
        select(Tag).where(Tag.id == tid, Tag.user_id == user.id, Tag.deleted_at.is_(None))
    ).scalar_one_or_none()
    if tag is None:
        raise NotFound("tag", "Tag nicht gefunden.")
    tag.deleted_at = datetime.now(timezone.utc)
    db.commit()
    return Response(status_code=204)
