"""Verwaltung der Partner-Apps und Zuordnungen (ADR 0008).

- Partner-Apps anlegen, ändern, Schlüssel erneuern, widerrufen:
  Recht ``system.partner_apps`` (nur Superadmin).
- Zuordnungen bestätigen, ablehnen, trennen: Recht ``admin.partner_links``.

Beides **nur im Browser** (kein Admin-Scope) — ein Partner-Schlüssel soll
nicht per Token-API ausgestellt werden können.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_permission
from ..exceptions import AppError
from ..models import PartnerApp, PartnerLink, User
from ..schemas import envelope
from ..services import audit
from ..services import groups as groups_service
from ..services import partner_apps as svc

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

APPS = require_permission("system.partner_apps")
LINKS = require_permission("admin.partner_links")


class PartnerAppCreate(BaseModel):
    name: str = Field(..., max_length=svc.NAME_MAX)
    actions: list[str] = Field(default_factory=lambda: list(svc.ACTIONS))
    expires_in_days: int = svc.MAX_DAYS


class PartnerAppUpdate(BaseModel):
    name: str | None = Field(None, max_length=svc.NAME_MAX)
    actions: list[str] | None = None
    expires_in_days: int | None = None


def _not_found(message: str) -> AppError:
    return AppError(404, "NOT_FOUND", message)


def _get_app(db: Session, app_id: int) -> PartnerApp:
    app = db.get(PartnerApp, app_id)
    if app is None:
        raise _not_found("Partner-App nicht gefunden.")
    return app


def _link_visible(db: Session, actor: CurrentUser, link: PartnerLink) -> bool:
    """Gruppen (ADR 0010): Zuordnungen nur für Konten der eigenen Gruppe.

    Maßgeblich ist das verbundene Konto, bei offenen Anfragen das Konto zur
    vorgeschlagenen Adresse. Anfragen ohne passendes Konto sieht nur, wer
    alle Gruppen sehen darf.
    """
    if groups_service.can_see_all(db, actor.user):
        return True
    owner = (
        db.get(User, link.user_id)
        if link.user_id
        else svc.matching_user(db, link.proposed_email)
    )
    return owner is not None and groups_service.is_visible(db, actor.user, owner)


def _get_link(db: Session, link_id: int, actor: CurrentUser) -> PartnerLink:
    link = db.get(PartnerLink, link_id)
    if link is None or not _link_visible(db, actor, link):
        raise _not_found("Zuordnung nicht gefunden.")
    return link


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _app_out(db: Session, app: PartnerApp, counts: dict | None = None) -> dict:
    if counts is None:
        counts = _link_counts(db, [app.id]).get(app.id, {})
    return {
        "id": app.id,
        "name": app.name,
        "key_prefix": app.key_prefix,
        "actions": list(app.actions or []),
        "status": svc.app_status(app),
        "expires_at": _iso(app.expires_at),
        "revoked_at": _iso(app.revoked_at),
        "key_rotated_at": _iso(app.key_rotated_at),
        "last_used_at": _iso(app.last_used_at),
        "use_count": app.use_count,
        "created_at": _iso(app.created_at),
        "links_confirmed": counts.get("confirmed", 0),
        "links_pending": counts.get("pending", 0),
    }


def _link_counts(db: Session, app_ids: list[int]) -> dict[int, dict[str, int]]:
    if not app_ids:
        return {}
    rows = db.execute(
        select(PartnerLink.partner_app_id, PartnerLink.status, func.count())
        .where(PartnerLink.partner_app_id.in_(app_ids))
        .group_by(PartnerLink.partner_app_id, PartnerLink.status)
    ).all()
    out: dict[int, dict[str, int]] = {}
    for app_id, status, n in rows:
        out.setdefault(app_id, {})[status] = n
    return out


def _user_brief(user: User | None) -> dict | None:
    if user is None:
        return None
    return {
        "id": user.id,
        "name": f"{user.first_name or ''} {user.last_name or ''}".strip() or user.email,
        "email": user.email,
        "role": user.role,
    }


# --- Partner-Apps -----------------------------------------------------------------


@router.get("/partner-apps")
def list_apps(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[CurrentUser, Depends(APPS)],
):
    apps = db.execute(
        select(PartnerApp).order_by(PartnerApp.revoked_at.is_not(None), PartnerApp.name)
    ).scalars().all()
    counts = _link_counts(db, [a.id for a in apps])
    return envelope({
        "enabled": svc.is_enabled(db),
        "setting_on": svc.setting_on(db),
        "apps": [_app_out(db, a, counts.get(a.id, {})) for a in apps],
    })


@router.post("/partner-apps", status_code=201)
def create_app(
    payload: PartnerAppCreate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[CurrentUser, Depends(APPS)],
):
    app, key = svc.create_app(
        db,
        name=payload.name,
        actions=payload.actions,
        expires_in_days=payload.expires_in_days,
        created_by=admin.id,
    )
    audit.write(
        db,
        action="partner.created",
        actor_user_id=admin.id,
        target_type="partner_app",
        target_id=app.id,
        payload={"partner_id": app.id, "name": app.name, "actions": list(app.actions),
                 "expires_at": _iso(app.expires_at)},
        request=request,
    )
    db.commit()
    db.refresh(app)
    return envelope({**_app_out(db, app), "key": key})


@router.patch("/partner-apps/{app_id}")
def update_app(
    app_id: int,
    payload: PartnerAppUpdate,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[CurrentUser, Depends(APPS)],
):
    app = _get_app(db, app_id)
    changes = svc.update_app(
        db, app, name=payload.name, actions=payload.actions,
        expires_in_days=payload.expires_in_days,
    )
    if changes:
        audit.write(
            db,
            action="partner.updated",
            actor_user_id=admin.id,
            target_type="partner_app",
            target_id=app.id,
            payload={"partner_id": app.id, "changes": changes},
            request=request,
        )
    db.commit()
    db.refresh(app)
    return envelope(_app_out(db, app))


@router.post("/partner-apps/{app_id}/rotate")
def rotate_key(
    app_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[CurrentUser, Depends(APPS)],
):
    app = _get_app(db, app_id)
    key = svc.rotate_key(db, app)
    audit.write(
        db,
        action="partner.key_rotated",
        actor_user_id=admin.id,
        target_type="partner_app",
        target_id=app.id,
        payload={"partner_id": app.id},
        request=request,
    )
    db.commit()
    db.refresh(app)
    return envelope({**_app_out(db, app), "key": key})


@router.post("/partner-apps/{app_id}/revoke")
def revoke_app(
    app_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[CurrentUser, Depends(APPS)],
):
    app = _get_app(db, app_id)
    if app.revoked_at is None:
        link_ids = svc.revoke_app(db, app)
        audit.write(
            db,
            action="partner.revoked",
            actor_user_id=admin.id,
            target_type="partner_app",
            target_id=app.id,
            payload={"partner_id": app.id, "links_disconnected": len(link_ids)},
            request=request,
        )
        for link_id in link_ids:
            audit.write(
                db,
                action="partner.link.disconnected",
                actor_user_id=admin.id,
                target_type="partner_link",
                target_id=link_id,
                payload={"partner_id": app.id, "link_id": link_id, "by": "admin"},
                request=request,
            )
        db.commit()
        db.refresh(app)
    return envelope(_app_out(db, app))


# --- Zuordnungen ------------------------------------------------------------------


@router.get("/partner-links")
def list_links(
    db: Annotated[Session, Depends(get_db)],
    _admin: Annotated[CurrentUser, Depends(LINKS)],
    status: Literal["pending", "confirmed", "all"] = Query("pending"),
):
    query = (
        select(PartnerLink, PartnerApp.name)
        .join(PartnerApp, PartnerApp.id == PartnerLink.partner_app_id)
        .order_by(PartnerLink.proposed_at.desc())
    )
    if status != "all":
        query = query.where(PartnerLink.status == status)
    rows = [
        (link, name)
        for link, name in db.execute(query.limit(500)).all()
        if _link_visible(db, _admin, link)
    ]
    user_ids = {link.user_id for link, _ in rows if link.user_id}
    users = (
        {u.id: u for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars()}
        if user_ids else {}
    )
    out = []
    for link, partner_name in rows:
        item = {
            "id": link.id,
            "partner_id": link.partner_app_id,
            "partner_name": partner_name,
            "status": link.status,
            "proposed_at": _iso(link.proposed_at),
            "decided_at": _iso(link.decided_at),
            "disconnected_at": _iso(link.disconnected_at),
            "disconnected_by": link.disconnected_by,
            "last_used_at": _iso(link.last_used_at),
            "proposed_email": link.proposed_email,
            "user": _user_brief(users.get(link.user_id)) if link.user_id else None,
        }
        if link.status == "pending":
            # Nur für die Verwaltung: Gibt es ein passendes Konto?
            item["match"] = _user_brief(svc.matching_user(db, link.proposed_email))
        out.append(item)
    return envelope({"enabled": svc.is_enabled(db), "links": out})


@router.post("/partner-links/{link_id}/confirm")
def confirm_link(
    link_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[CurrentUser, Depends(LINKS)],
):
    link = _get_link(db, link_id, admin)
    user = svc.confirm(db, link, actor_id=admin.id)
    audit.write(
        db,
        action="partner.link.confirmed",
        actor_user_id=admin.id,
        target_type="partner_link",
        target_id=link.id,
        payload={"partner_id": link.partner_app_id, "link_id": link.id, "user_id": user.id},
        request=request,
    )
    db.commit()
    return envelope({"id": link.id, "status": link.status, "user": _user_brief(user)})


@router.post("/partner-links/{link_id}/reject", status_code=204)
def reject_link(
    link_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[CurrentUser, Depends(LINKS)],
):
    link = _get_link(db, link_id, admin)
    svc.reject(db, link, actor_id=admin.id)
    audit.write(
        db,
        action="partner.link.rejected",
        actor_user_id=admin.id,
        target_type="partner_link",
        target_id=link.id,
        payload={"partner_id": link.partner_app_id, "link_id": link.id},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/partner-links/{link_id}/disconnect", status_code=204)
def disconnect_link(
    link_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    admin: Annotated[CurrentUser, Depends(LINKS)],
):
    link = _get_link(db, link_id, admin)
    if svc.disconnect(db, link, by="admin"):
        audit.write(
            db,
            action="partner.link.disconnected",
            actor_user_id=admin.id,
            target_type="partner_link",
            target_id=link.id,
            payload={"partner_id": link.partner_app_id, "link_id": link.id, "by": "admin"},
            request=request,
        )
        db.commit()
    return Response(status_code=204)
