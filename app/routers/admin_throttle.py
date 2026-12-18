"""Protokoll der Zugriffsgrenzen.

- ``GET  /api/v1/admin/throttle/events``     — Zeitverlauf und Listen
- ``GET  /api/v1/admin/throttle/summary``    — Zahl für den Zähler im Menü
- ``POST /api/v1/admin/throttle/reset``      — Sperre aufheben
- ``POST /api/v1/admin/throttle/school-net`` — Adresse als Schulnetz eintragen

Superadmins (``system.settings``) sehen alles, mit Adressen. Bei
eingeschalteten Gruppen sieht der Admin einer Gruppe (``admin.group_settings``)
die Treffer zu Konten und Freigaben der eigenen Gruppe — ohne Adressen — und
darf dort Sperren aufheben.
"""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, ensure_browser, require_admin, require_permission
from ..exceptions import AppError, ValidationError
from ..models import ThrottleEvent
from ..schemas import Envelope, envelope
from ..services import audit, groups as groups_service, permissions, throttle, throttle_log

router = APIRouter(prefix="/api/v1/admin/throttle", tags=["admin"])

SYSTEM = require_permission("system.settings", scope="system:admin")


class ResetIn(BaseModel):
    ip: str | None = Field(default=None, max_length=45)
    subject_kind: Literal["account", "share", "folder", "user", "group"] | None = None
    subject_ref: str | None = Field(default=None, max_length=255)


class SchoolNetIn(BaseModel):
    ip: str = Field(max_length=45)
    # ``None`` = Netze der Instanz
    group_id: int | None = None


def _access(db: Session, actor: CurrentUser) -> tuple[bool, int | None]:
    """``(alles sehen?, eigene Gruppe)`` — 403, wenn das Konto nichts sehen darf."""
    if permissions.has(db, actor.user, "system.settings"):
        return True, actor.user.group_id
    if (
        groups_service.enabled(db)
        and actor.user.group_id is not None
        and permissions.has(db, actor.user, "admin.group_settings")
    ):
        return False, actor.user.group_id
    raise AppError(403, "PERMISSION_DENIED", "Dafür fehlt deinem Konto die Berechtigung.")


@router.get("/events", response_model=Envelope[dict])
def events(
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    range_name: Annotated[Literal["24h", "7d"], Query(alias="range")] = "24h",
):
    full, gid = _access(db, actor)
    throttle_log.flush(db)
    return envelope(throttle_log.overview(db, range_name=range_name, full=full, gid=gid))


@router.get("/summary", response_model=Envelope[dict])
def summary(
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """Treffer der letzten 24 Stunden — nur für Superadmins, sonst 0."""
    if not permissions.has(db, actor.user, "system.settings"):
        return envelope({"hits_24h": 0})
    return envelope({"hits_24h": throttle_log.hits_since(db, 24)})


@router.post("/reset", status_code=204)
def reset(
    payload: ResetIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sperre aufheben: frische Zähler für eine Adresse und/oder eine Sache."""
    ensure_browser(actor)
    full, gid = _access(db, actor)
    subject = None
    if payload.subject_kind and payload.subject_ref:
        subject = (payload.subject_kind, payload.subject_ref.strip().lower()[:255])
    ip = (payload.ip or "").strip() or None
    if ip is None and subject is None:
        raise ValidationError("Bitte eine Adresse oder ein Konto bzw. eine Freigabe angeben.")
    if not full:
        # Der Admin einer Gruppe hebt nur auf, was im Protokoll seiner Gruppe steht.
        if ip is not None or subject is None:
            raise AppError(403, "PERMISSION_DENIED", "Dafür fehlt deinem Konto die Berechtigung.")
        throttle_log.flush(db)
        known = db.execute(
            select(ThrottleEvent.id).where(
                ThrottleEvent.group_id == gid,
                ThrottleEvent.subject_kind == subject[0],
                ThrottleEvent.subject_ref == subject[1],
            ).limit(1)
        ).first()
        if known is None:
            raise AppError(404, "NOT_FOUND", "Dazu gibt es in deiner Gruppe keinen Eintrag.")
    throttle.reset_counters(ip, subject)
    audit.write(
        db,
        action="limits.reset",
        actor_user_id=actor.id,
        target_type="app",
        payload={"ip": bool(ip), "subject_kind": subject[0] if subject else None,
                 "subject_ref": subject[1] if subject else None},
        request=request,
        group_id=None if full else gid,
    )
    db.commit()


@router.post("/school-net", response_model=Envelope[dict])
def school_net(
    payload: SchoolNetIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(SYSTEM)],
    db: Annotated[Session, Depends(get_db)],
):
    """Adresse aus dem Protokoll als Schulnetz eintragen — nur Superadmins."""
    ensure_browser(actor)
    group = None
    if payload.group_id is not None:
        if not groups_service.enabled(db):
            raise AppError(404, "NOT_FOUND", "Gruppen sind ausgeschaltet.")
        group = groups_service.get(db, payload.group_id)
    result = throttle_log.add_school_net(db, payload.ip.strip(), group, actor_id=actor.id)
    if result["changed"]:
        if group is None:
            audit.write(
                db,
                action="settings.limits.updated",
                actor_user_id=actor.id,
                target_type="app",
                payload={throttle.NETWORKS_KEY: result["new"]},
                request=request,
            )
        else:
            permissions.invalidate_cache()
            audit.write(
                db,
                action="group.settings_updated",
                actor_user_id=actor.id,
                target_type="group",
                target_id=group.id,
                payload={
                    "name": group.name,
                    "changes": {
                        throttle.NETWORKS_KEY: {"old": result["old"] or None, "new": result["new"]}
                    },
                },
                request=request,
                group_id=group.id,
            )
    # Die Adresse war eben noch gebremst: gleich mit frischen Zählern weiter.
    throttle.reset_counters(payload.ip.strip(), None)
    db.commit()
    throttle.invalidate()
    return envelope({"networks": result["new"], "group_id": payload.group_id})
