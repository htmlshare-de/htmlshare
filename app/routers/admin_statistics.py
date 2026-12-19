"""Statistik für Admins und Superadmins (Plan Statistik, §10.7).

- Recht ``admin.statistics``, nur in der Sitzung im Browser (kein Scope für
  Tokens in diesem Schritt).
- Ein Admin, der an seine Gruppe gebunden ist, sieht immer seine Gruppe.
  Fragt er eine andere Gruppe oder ``all`` an: 403 ``GROUP_FORBIDDEN`` wie bei
  allen Listen mit ``group`` (``groups.scope``). Konten fremder Gruppen: 404.
- Wer alle Gruppen sehen darf (``system.groups``): ohne Angabe oder mit
  ``all`` die Instanz mit Tabelle je Gruppe, mit einer ID die Gruppe mit
  Tabelle je Konto.
- Ohne Gruppen ist alles eine Gruppe: Tabelle je Konto für die Instanz.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, ensure_browser, require_permission
from ..exceptions import NotFound
from ..models import User
from ..schemas import Envelope, envelope
from ..services import groups as groups_service
from ..services import permissions, usage_report

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

STATS = require_permission("admin.statistics")


def _target(db: Session, actor: CurrentUser, group: str | None) -> tuple[int | None, bool]:
    """``(gid, Tabelle je Gruppe)`` für diese Rolle."""
    if not groups_service.enabled(db):
        return None, False
    if not groups_service.can_see_all(db, actor.user):
        # Eigene Gruppe; ohne Gruppe NO_GROUP (leere Zahlen); sonst 403.
        return groups_service.scope(db, actor, group), False
    wanted = (group or "").strip().lower()
    if wanted in ("", "all"):
        return None, True
    try:
        gid = int(wanted)
    except ValueError:
        raise NotFound("group", "Gruppe nicht gefunden.") from None
    groups_service.get(db, gid)
    return gid, False


def _flags(db: Session, actor: CurrentUser) -> dict:
    groups_on = groups_service.enabled(db)
    return {
        "can_edit_user_quota": permissions.has(db, actor.user, "admin.users"),
        "can_edit_group_limits": groups_on and permissions.has(db, actor.user, "system.groups"),
        "can_edit_instance_limits": permissions.has(db, actor.user, "system.settings"),
        "can_choose_group": groups_on and groups_service.can_see_all(db, actor.user),
    }


@router.get("/statistics", response_model=Envelope[dict])
def statistics(
    actor: Annotated[CurrentUser, Depends(STATS)],
    db: Annotated[Session, Depends(get_db)],
    range: str = Query("7d"),
    group: str | None = Query(None),
):
    """Kacheln, Reihen und Tabelle für den Zeitraum."""
    ensure_browser(actor)
    gid, per_group = _target(db, actor, group)
    data = usage_report.overview(db, range, gid, per_group=per_group)
    flags = _flags(db, actor)
    data.update(flags)
    data["group_id"] = gid
    data["group_name"] = groups_service.name_of(db, gid) if gid is not None else None
    if flags["can_choose_group"]:
        from sqlalchemy import select

        from ..models import Group

        data["groups"] = [
            {"id": g.id, "name": g.name}
            for g in db.execute(select(Group).order_by(Group.name)).scalars()
        ]
    else:
        data["groups"] = []
    return envelope(data)


@router.get("/statistics/users/{uid}", response_model=Envelope[dict])
def statistics_user(
    uid: int,
    actor: Annotated[CurrentUser, Depends(STATS)],
    db: Annotated[Session, Depends(get_db)],
    range: str = Query("7d"),
):
    """Summen eines Kontos und seine zehn meistgenutzten Seiten."""
    ensure_browser(actor)
    target = db.get(User, uid)
    if target is None or target.deleted_at is not None or target.is_system:
        raise NotFound("user", "User nicht gefunden.")
    groups_service.ensure_visible(db, actor.user, target)
    data = usage_report.user_detail(db, range, target)
    data.update(_flags(db, actor))
    return envelope(data)
