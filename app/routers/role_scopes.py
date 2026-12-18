"""Berechtigungen: Katalog, Matrix je Rolle, Grenzen, Abweichung je Konto.

- ``GET /api/v1/scopes`` — API-Scopes für das Token-Formular (wirksam für
  das Konto).
- ``GET /api/v1/permissions/catalog`` — der ganze Katalog.
- ``GET/PUT /api/v1/permissions/matrix`` — Rechte je Rolle. Admins ändern die
  Spalte Lehrkraft, Superadmins zusätzlich die Spalte Admin.
- ``PUT /api/v1/permissions/limits`` — Token-Grenzen je Rolle.
- ``DELETE /api/v1/permissions/orphans/{key}`` — verwaisten Schlüssel entfernen.
- ``GET/PUT /api/v1/permissions/ui`` — Standardmodus: Modus neuer Konten und
  die im Standardmodus sichtbaren Punkte.
- ``GET/PUT /api/v1/admin/users/{uid}/permissions`` — Abweichungen je Konto.

Verwaltung auch per Token mit Scope ``permissions:admin``. Ein Token
ändert nie das eigene Konto oder die Spalte der eigenen Rolle.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, get_current_user, require_permission
from ..exceptions import AppError, Conflict, NotFound
from ..models import User
from ..schemas import Envelope, envelope
from ..schemas.role_scope import (
    LimitUpdate,
    MatrixOut,
    MatrixUpdate,
    MatrixUpdateResult,
    PermissionInfo,
    ScopeInfo,
    TokenLimits,
    UiConfigIn,
    UiConfigOut,
    UiItemInfo,
    UserPermissionItem,
    UserPermissionsOut,
    UserPermissionUpdate,
)
from ..services import audit
from ..services import group_settings
from ..services import groups as groups_service
from ..services import permissions as perms

router = APIRouter(prefix="/api/v1", tags=["permissions"])

MANAGE = require_permission(
    ("admin.permissions", "system.permissions"), scope="permissions:admin"
)
MANAGE_USERS = require_permission(
    ("admin.user_permissions", "system.permissions"), scope="permissions:admin"
)
SYSTEM_PERMS = require_permission("system.permissions", scope="permissions:admin")


def _info(db: Session, key: str) -> PermissionInfo:
    p = perms.CATALOG[key]
    return PermissionInfo(
        key=p.key,
        group=p.group,
        label=p.label,
        min_role=p.min_role,
        locked=p.locked,
        admin_scope=p.admin_scope,
        setting=p.setting,
        requires=list(p.requires),
        available=perms.available(db, key),
    )


def _editable_roles(db: Session, actor: CurrentUser) -> list[str]:
    eff = perms.effective(db, actor.user)
    out = []
    if "system.permissions" in eff:
        out.append("admin")
    if "admin.permissions" in eff:
        out.append("teacher")
    return out


def _ensure_role_editable(db: Session, actor: CurrentUser, role: str) -> None:
    if role == "superadmin":
        raise AppError(409, "SUPERADMIN_LOCKED", "Superadmins haben immer alle Rechte.")
    if role not in perms.MATRIX_ROLES:
        raise AppError(400, "ROLE_UNKNOWN", f"Rolle „{role}“ ist nicht bekannt.")
    if actor.auth_method == "bearer" and actor.user.role == role:
        raise Conflict("SELF_FORBIDDEN", "Ein API-Token ändert nie die Rechte der eigenen Rolle.")
    if role not in _editable_roles(db, actor):
        raise AppError(
            403,
            "SUPERADMIN_REQUIRED",
            "Die Rechte der Admins ändert nur ein Superadmin.",
        )


@router.get("/scopes", response_model=Envelope[list[ScopeInfo]])
def list_scopes(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """API-Scopes, die das Konto einem Token geben kann.

    Admin-Scopes nur, solange ``admin_api_enabled`` an ist.
    """
    if user.auth_method != "session":
        raise AppError(403, "SESSION_REQUIRED", "Nur im Browser verfügbar.")
    granted = perms.effective(db, user.user)
    admin_api = perms.admin_api_enabled(db)
    items = []
    for key in sorted(perms.api_scope_keys()):
        if key not in granted:
            continue
        entry = perms.CATALOG[key]
        if entry.admin_scope and not admin_api:
            continue
        items.append(
            ScopeInfo(
                key=key,
                label=entry.label,
                admin_only=entry.min_role != "teacher",
                admin_scope=entry.admin_scope,
            )
        )
    return envelope(items)


@router.get("/permissions/catalog", response_model=Envelope[list[PermissionInfo]])
def catalog(
    _user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    return envelope([_info(db, k) for k in perms.CATALOG])


@router.get("/permissions/matrix", response_model=Envelope[MatrixOut])
def get_matrix(
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    # Maske der Instanz: ohne die Abweichungen der eigenen Gruppe.
    group_settings.apply(db, None)
    view = perms.matrix(db)
    return envelope(
        MatrixOut(
            roles=list(perms.MATRIX_ROLES),
            editable_roles=_editable_roles(db, actor),
            catalog=[_info(db, k) for k in perms.CATALOG],
            grants=view["grants"],
            limits={r: TokenLimits(**perms.token_limits(db, r)) for r in perms.MATRIX_ROLES},
            new_in_code=perms.recently_added(db),
            orphans=view["orphans"],
            admin_token_max_days=perms.admin_token_max_days(db),
        )
    )


@router.put("/permissions/matrix", response_model=Envelope[MatrixUpdateResult])
def put_matrix(
    payload: MatrixUpdate,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    _ensure_role_editable(db, actor, payload.role)
    result = perms.set_grant(
        db,
        role=payload.role,
        key=payload.key,
        granted=payload.granted,
        actor_user_id=actor.id,
    )
    audit.write(
        db,
        action="permission.changed",
        actor_user_id=actor.id,
        target_type="role_scope",
        target_id=None,
        payload={
            "role": result.role,
            "scope": result.key,
            "granted": result.granted,
            "affected_users": result.affected_users,
            "affected_active_tokens": result.affected_active_tokens,
        },
        request=request,
    )
    db.commit()
    return envelope(
        MatrixUpdateResult(
            role=result.role,
            key=result.key,
            granted=result.granted,
            affected_users=result.affected_users,
            affected_active_tokens=result.affected_active_tokens,
            changed_at=datetime.now(timezone.utc),
        )
    )


@router.put("/permissions/limits", response_model=Envelope[TokenLimits])
def put_limit(
    payload: LimitUpdate,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    # Maske der Instanz: ohne die Abweichungen der eigenen Gruppe.
    group_settings.apply(db, None)
    _ensure_role_editable(db, actor, payload.role)
    old = perms.set_token_limit(
        db, role=payload.role, key=payload.key, value=payload.value, actor_user_id=actor.id
    )
    audit.write(
        db,
        action="permission.limit_changed",
        actor_user_id=actor.id,
        target_type="role_scope",
        target_id=None,
        payload={"role": payload.role, "key": payload.key, "old": old, "new": payload.value},
        request=request,
    )
    db.commit()
    return envelope(TokenLimits(**perms.token_limits(db, payload.role)))


def _ui_config(db: Session) -> UiConfigOut:
    return UiConfigOut(
        default_mode=perms.ui_mode_default(db),
        standard_items=perms.ui_standard_items(db),
        items=[
            UiItemInfo(
                key=i.key,
                label=i.label,
                hint=i.hint,
                requires=i.requires,
                requires_label=perms.label_of(i.requires),
                default_standard=i.standard,
                available=perms.available(db, i.requires),
            )
            for i in perms.UI_ITEMS
        ],
        defaults=perms.default_standard_items(),
    )


@router.get("/permissions/ui", response_model=Envelope[UiConfigOut])
def get_ui_config(
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Standardmodus der Instanz (Reiter „Standardmodus“ unter Berechtigungen)."""
    # Maske der Instanz: ohne die Abweichungen der eigenen Gruppe.
    group_settings.apply(db, None)
    return envelope(_ui_config(db))


@router.put("/permissions/ui", response_model=Envelope[UiConfigOut])
def put_ui_config(
    payload: UiConfigIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Modus neuer Konten und sichtbare Punkte speichern. Wirkt sofort.

    Nur Anzeige: Kein Recht ändert sich.
    """
    # Maske der Instanz: ohne die Abweichungen der eigenen Gruppe.
    group_settings.apply(db, None)
    old, new = perms.set_ui_config(
        db,
        default_mode=payload.default_mode,
        standard_items=payload.standard_items,
        actor_user_id=actor.id,
    )
    audit.write(
        db,
        action="permission.ui_changed",
        actor_user_id=actor.id,
        target_type="role_scope",
        target_id=None,
        payload={"old": old, "new": new},
        request=request,
    )
    db.commit()
    return envelope(_ui_config(db))


@router.delete("/permissions/orphans/{key}", status_code=204)
def remove_orphan(
    key: str,
    request: Request,
    actor: Annotated[CurrentUser, Depends(SYSTEM_PERMS)],
    db: Annotated[Session, Depends(get_db)],
):
    deleted = perms.remove_orphan(db, key)
    audit.write(
        db,
        action="permission.changed",
        actor_user_id=actor.id,
        target_type="role_scope",
        target_id=None,
        payload={"scope": key, "removed_orphan": True, "rows_deleted": deleted},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# --- Abweichung je Konto ------------------------------------------------------


def _load_target(db: Session, actor: CurrentUser, uid: int, *, write: bool) -> User:
    target = db.get(User, uid)
    if target is None or target.is_system:
        raise NotFound("user", "User nicht gefunden.")
    # Gruppen (ADR 0010): Konten fremder Gruppen sind 404.
    groups_service.ensure_visible(db, actor.user, target)
    eff = perms.effective(db, actor.user)
    if target.role == "superadmin":
        if write:
            raise AppError(409, "SUPERADMIN_LOCKED", "Superadmins haben immer alle Rechte.")
        return target
    needed = "system.permissions" if target.role == "admin" else "admin.user_permissions"
    if needed not in eff:
        raise AppError(
            403,
            "SUPERADMIN_REQUIRED",
            "Die Rechte von Admin-Konten ändert nur ein Superadmin.",
        )
    if write and target.id == actor.id:
        raise Conflict("SELF_FORBIDDEN", "Die eigenen Rechte lassen sich nicht ändern.")
    return target


def _user_items(db: Session, target: User) -> list[UserPermissionItem]:
    # „Verfügbar“ richtet sich nach den Schaltern der Gruppe dieses Kontos.
    group_settings.apply_user(db, target)
    role_keys = perms.load_for_role(db, target.role)
    overrides = perms.load_overrides(db, target.id)
    eff = perms.effective(db, target)
    denied = perms.group_denied(db, target.group_id) if perms.groups_on(db) else frozenset()
    items = []
    for key, p in perms.CATALOG.items():
        if p.group == "system":
            continue
        items.append(
            UserPermissionItem(
                key=key,
                group=p.group,
                label=p.label,
                role_default=key in role_keys or (p.locked and target.role != "superadmin"),
                override=overrides.get(key),
                effective=key in eff,
                available=perms.available(db, key),
                grantable=perms.grantable_to(key, target.role),
                locked=p.locked,
                group_denied=key in denied,
            )
        )
    return items


@router.get("/admin/users/{uid}/permissions", response_model=Envelope[UserPermissionsOut])
def get_user_permissions(
    uid: int,
    actor: Annotated[CurrentUser, Depends(MANAGE_USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    target = _load_target(db, actor, uid, write=False)
    return envelope(
        UserPermissionsOut(user_id=target.id, role=target.role, items=_user_items(db, target))
    )


@router.put("/admin/users/{uid}/permissions", response_model=Envelope[UserPermissionsOut])
def put_user_permission(
    uid: int,
    payload: UserPermissionUpdate,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE_USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    target = _load_target(db, actor, uid, write=True)
    if (
        payload.granted
        and perms.groups_on(db)
        and payload.key in perms.group_denied(db, target.group_id)
    ):
        raise AppError(
            409,
            "PERMISSION_GROUP_DENIED",
            "Dieses Recht ist für die Gruppe des Kontos gesperrt.",
        )
    old, new = perms.set_override(
        db, target=target, key=payload.key, granted=payload.granted, actor_user_id=actor.id
    )
    if old != new:
        audit.write(
            db,
            action="permission.user_changed",
            actor_user_id=actor.id,
            target_type="user",
            target_id=target.id,
            payload={"key": payload.key, "old": old, "new": new},
            request=request,
        )
    db.commit()
    return envelope(
        UserPermissionsOut(user_id=target.id, role=target.role, items=_user_items(db, target))
    )
