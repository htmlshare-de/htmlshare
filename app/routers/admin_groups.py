"""Gruppen verwalten (ADR 0010).

- ``GET /api/v1/admin/groups`` — jede verwaltende Person; ohne
  ``system.groups`` nur die eigene Gruppe.
- Anlegen, Ändern, Löschen: Recht ``system.groups`` (nur Superadmin), auch
  per Token mit Scope ``system:admin``.
- ``POST /api/v1/admin/groups/enable`` und ``…/disable`` — Gruppen ein- und
  ausschalten; nur im Browser.
- ``GET``/``PUT /api/v1/admin/groups/{id}/iserv``, ``POST …/iserv-test``,
  ``GET …/qr.png`` — IServ der Gruppe (Etappe B).
  ``system.groups`` für jede Gruppe; ``admin.group_settings`` für die eigene
  und dort nur Selbstanlage, Kennzeichen und Ansprechperson. Nur im Browser.

Solange ``groups_enabled`` aus ist, antworten die schreibenden Endpunkte
außer ``enable`` mit 404 ``FEATURE_DISABLED``.
"""
from __future__ import annotations

import io
from typing import Annotated

import qrcode
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, ensure_browser, require_admin, require_permission
from ..exceptions import AppError, NotFound
from ..models import Group
from ..schemas import Envelope, envelope
from ..schemas.admin import IservTestResult
from ..schemas.group import (
    GroupEnableIn,
    GroupIn,
    GroupIservIn,
    GroupIservOut,
    GroupListOut,
    GroupLockIn,
    GroupOut,
    GroupRulesIn,
    GroupRulesOut,
    GroupSettingsIn,
    GroupSettingsOut,
    GroupUpdate,
)
from ..services import audit
from ..services import group_lock, group_settings
from ..services import groups as svc
from ..services import iserv as iserv_service
from ..services import oidc, permissions, throttle

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

MANAGE = require_permission("system.groups", scope="system:admin")


def _require_enabled(db: Session) -> None:
    if not svc.enabled(db):
        raise AppError(
            404, "FEATURE_DISABLED", "Gruppen sind auf dieser Instanz ausgeschaltet."
        )


def _out(db: Session, gid: int) -> GroupOut:
    return GroupOut(**svc.listing(db, gid)[0])


def _previous_default(db: Session, actor: CurrentUser) -> str | None:
    from ..services import permissions

    if not permissions.has(db, actor.user, "system.groups"):
        return None
    group = svc.stored_default(db)
    return group.name if group is not None else None


@router.get("/groups", response_model=Envelope[GroupListOut])
def list_groups(
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """Gruppen für Filter und Auswahl. Ohne Gruppen: ``enabled`` false, Liste leer."""
    on = svc.enabled(db)
    can_manage = on and svc.can_see_all(db, actor.user)
    rows: list[dict] = []
    if on:
        own = actor.user.group_id
        rows = svc.listing(db, None if can_manage else (own if own is not None else svc.NO_GROUP))
    return envelope(
        GroupListOut(
            enabled=on,
            can_manage=can_manage,
            own_group_id=actor.user.group_id if on else None,
            groups=[GroupOut(**r) for r in rows],
            previous_default_name=_previous_default(db, actor) if not on else None,
        )
    )


@router.post("/groups/enable", response_model=Envelope[GroupOut], status_code=201)
def enable_groups(
    payload: GroupEnableIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Gruppen einschalten: erste Gruppe anlegen und alle Konten zuordnen.

    Nach einem Ausschalten lebt der frühere Stand wieder auf.
    """
    ensure_browser(actor)
    group = svc.enable(db, name=payload.name, slug=payload.slug, actor_id=actor.id)
    group_lock.invalidate()
    throttle.invalidate()
    audit.write(
        db,
        action="groups.enabled",
        actor_user_id=actor.id,
        target_type="group",
        target_id=group.id,
        payload={"name": group.name, "slug": group.slug},
        request=request,
    )
    db.commit()
    return envelope(_out(db, group.id))


@router.post("/groups/disable", status_code=204)
def disable_groups(
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Gruppen ausschalten. Zuordnungen und Regeln bleiben, wirken aber nicht."""
    ensure_browser(actor)
    counts = svc.disable(db, actor_id=actor.id)
    group_lock.invalidate()
    throttle.invalidate()
    audit.write(
        db,
        action="groups.disabled",
        actor_user_id=actor.id,
        payload=counts,
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/groups", response_model=Envelope[GroupOut], status_code=201)
def create_group(
    payload: GroupIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    _require_enabled(db)
    group = svc.create(db, name=payload.name, slug=payload.slug, actor_id=actor.id)
    audit.write(
        db,
        action="group.created",
        actor_user_id=actor.id,
        target_type="group",
        target_id=group.id,
        payload={"name": group.name, "slug": group.slug},
        request=request,
    )
    db.commit()
    return envelope(_out(db, group.id))


@router.patch("/groups/{group_id}", response_model=Envelope[GroupOut])
def update_group(
    group_id: int,
    payload: GroupUpdate,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    _require_enabled(db)
    group = svc.get(db, group_id)
    changes = svc.update_group(db, group, name=payload.name, slug=payload.slug)
    if changes:
        audit.write(
            db,
            action="group.updated",
            actor_user_id=actor.id,
            target_type="group",
            target_id=group.id,
            payload=changes,
            request=request,
        )
    db.commit()
    return envelope(_out(db, group.id))


@router.get("/groups/{group_id}/rules", response_model=Envelope[GroupRulesOut])
def get_rules(
    group_id: int,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Regeln der Gruppe: gesperrte Rechte, Speicher-Vorgabe, Höchstzahl."""
    _require_enabled(db)
    return envelope(GroupRulesOut(**svc.rules(db, svc.get(db, group_id))))


@router.put("/groups/{group_id}/rules", response_model=Envelope[GroupRulesOut])
def put_rules(
    group_id: int,
    payload: GroupRulesIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Regeln setzen, die der Admin der Gruppe nicht ändern kann."""
    _require_enabled(db)
    group = svc.get(db, group_id)
    changes = svc.set_rules(
        db,
        group,
        fields=set(payload.model_fields_set),
        denied=payload.denied,
        default_storage_mb=payload.default_storage_mb,
        max_users=payload.max_users,
        max_storage_mb=payload.max_storage_mb,
        actor_id=actor.id,
    )
    if changes:
        audit.write(
            db,
            action="group.rules_changed",
            actor_user_id=actor.id,
            target_type="group",
            target_id=group.id,
            payload=changes,
            request=request,
        )
    db.commit()
    return envelope(GroupRulesOut(**svc.rules(db, group)))


# --- Notschalter --------------------------


@router.post("/groups/{group_id}/lock", response_model=Envelope[GroupOut])
def lock_group(
    group_id: int,
    payload: GroupLockIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Gruppe sperren: „Nur lesen“ oder „Offline“. Nichts wird gelöscht."""
    _require_enabled(db)
    group = svc.get(db, group_id)
    if group.id == svc.default_id(db) and not payload.confirm_default:
        raise AppError(
            409,
            "CONFIRM_DEFAULT_GROUP",
            "Das ist die Standardgruppe. Bitte bestätige ausdrücklich, dass sie "
            "gesperrt werden soll.",
            field="confirm_default",
        )
    was_locked = group.lock_mode is not None
    changes = group_lock.lock(
        db, group, mode=payload.mode, note=payload.note, actor_id=actor.id
    )
    if changes:
        audit.write(
            db,
            action="group.lock_changed" if was_locked else "group.locked",
            actor_user_id=actor.id,
            target_type="group",
            target_id=group.id,
            payload={"name": group.name, "mode": group.lock_mode, "note": group.lock_note},
            request=request,
        )
    db.commit()
    group_lock.invalidate()
    return envelope(_out(db, group.id))


@router.delete("/groups/{group_id}/lock", response_model=Envelope[GroupOut])
def unlock_group(
    group_id: int,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sperre aufheben. Danach ist alles wie vor der Sperre."""
    _require_enabled(db)
    group = svc.get(db, group_id)
    before = group_lock.unlock(db, group)
    if before:
        audit.write(
            db,
            action="group.unlocked",
            actor_user_id=actor.id,
            target_type="group",
            target_id=group.id,
            payload={"name": group.name, **before},
            request=request,
        )
    db.commit()
    group_lock.invalidate()
    return envelope(_out(db, group.id))


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(
    group_id: int,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    _require_enabled(db)
    group = svc.get(db, group_id)
    name, slug = group.name, group.slug
    svc.delete(db, group)
    group_lock.invalidate()
    audit.write(
        db,
        action="group.deleted",
        actor_user_id=actor.id,
        target_type="group",
        target_id=group_id,
        payload={"name": name, "slug": slug},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# --- Einstellungen je Gruppe (Etappe C) --------------------------------


@router.get("/groups/{group_id}/settings", response_model=Envelope[GroupSettingsOut])
def get_group_settings(
    group_id: int,
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """Einstellungen der Gruppe: Wert der Instanz, Abweichung, wirksamer Wert.

    Superadmins sehen jede Gruppe und dürfen ändern; der Admin sieht die
    eigene (``admin.group_settings``), lesend.
    """
    group, full = _iserv_group(db, actor, group_id)
    return envelope(GroupSettingsOut(**group_settings.describe(db, group), can_edit=full))


@router.put("/groups/{group_id}/settings", response_model=Envelope[GroupSettingsOut])
def put_group_settings(
    group_id: int,
    payload: GroupSettingsIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(MANAGE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Abweichungen setzen oder zurücknehmen — nur Superadmins."""
    ensure_browser(actor)
    _require_enabled(db)
    group = svc.get(db, group_id)
    changes = group_settings.save(db, group, payload.values, actor_id=actor.id)
    if changes:
        permissions.invalidate_cache()
        audit.write(
            db,
            action="group.settings_updated",
            actor_user_id=actor.id,
            target_type="group",
            target_id=group.id,
            payload={"name": group.name, "changes": changes},
            request=request,
            group_id=group.id,
        )
    db.commit()
    throttle.invalidate()  # Schulnetz der Gruppe kann sich geändert haben
    return envelope(GroupSettingsOut(**group_settings.describe(db, group), can_edit=True))


# --- IServ je Gruppe (Etappe B) -------------------------------------------------


def _iserv_group(db: Session, actor: CurrentUser, group_id: int) -> tuple[Group, bool]:
    """Gruppe laden und klären, was das Konto daran darf: ``(Gruppe, alles)``.

    ``alles`` heißt Superadmin-Sicht (``system.groups``): Adresse,
    Zugangsdaten, Sichtbarkeit und die Freigabe für den Admin der Gruppe.
    Mit ``admin.group_settings`` gibt es nur die eigene Gruppe; eine fremde
    ist 404, als gäbe es sie nicht. Ob so ein Admin
    die Verbindung selbst einrichten darf, sagt ``_may_connect``.
    """
    _require_enabled(db)
    if permissions.has(db, actor.user, "system.groups"):
        return svc.get(db, group_id), True
    if not permissions.has(db, actor.user, "admin.group_settings"):
        raise AppError(
            403, "PERMISSION_DENIED", "Dafür fehlt deinem Konto die Berechtigung."
        )
    if actor.user.group_id != group_id:
        raise NotFound("group", "Gruppe nicht gefunden.")
    return svc.get(db, group_id), False


def _may_connect(db: Session, group: Group, full: bool) -> bool:
    """Darf das Konto Adresse, Zugangsdaten und das Einschalten ändern?

    Der Superadmin immer. Der Admin der Gruppe nur mit Freigabe — und nie
    für die Standardgruppe, deren IServ der der Instanz ist.
    """
    if full:
        return True
    return bool(group.iserv_admin_may_connect) and not iserv_service.uses_instance_settings(
        db, group
    )


def _group_url(db: Session, request: Request, group: Group) -> str:
    base = iserv_service.redirect_uri(db, request).rsplit("/auth/iserv/callback", 1)[0]
    return f"{base}/g/{group.slug}"


def _iserv_out(db: Session, request: Request, group: Group, full: bool) -> GroupIservOut:
    return GroupIservOut(
        **iserv_service.describe(db, group),
        redirect_uri=iserv_service.redirect_uri(db, request),
        group_url=_group_url(db, request, group),
        can_edit_connection=_may_connect(db, group, full),
        can_edit_listing=full,
    )


@router.get("/groups/{group_id}/iserv", response_model=Envelope[GroupIservOut])
def get_group_iserv(
    group_id: int,
    request: Request,
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """IServ der Gruppe — ohne das Secret."""
    group, full = _iserv_group(db, actor, group_id)
    return envelope(_iserv_out(db, request, group, full))


@router.put("/groups/{group_id}/iserv", response_model=Envelope[GroupIservOut])
def put_group_iserv(
    group_id: int,
    payload: GroupIservIn,
    request: Request,
    background: BackgroundTasks,
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """IServ der Gruppe ändern.

    Wohin die App Anfragen schickt (Adresse, Client-ID, Secret) und ob der
    IServ eingeschaltet ist, entscheidet der Superadmin — oder der Admin der
    Gruppe, wenn der Superadmin es für diese Gruppe freigegeben hat. Ob die
    Gruppe in der Auswahl erscheint und die Freigabe selbst bleiben beim
    Superadmin.
    """
    group, full = _iserv_group(db, actor, group_id)
    data = payload.model_dump(exclude_unset=True)
    if not full and set(data) & iserv_service.SUPERADMIN_FIELDS:
        raise AppError(
            403,
            "SUPERADMIN_REQUIRED",
            "Die Auswahl „Schule wählen“ und die Freigabe für den Admin der "
            "Gruppe ändert nur ein Superadmin.",
        )
    if set(data) & iserv_service.CONNECTION_FIELDS and not _may_connect(db, group, full):
        raise AppError(
            403,
            "SUPERADMIN_REQUIRED",
            "Adresse, Zugangsdaten und Sichtbarkeit des IServ ändert nur ein Superadmin. "
            "Er kann die Einrichtung für deine Gruppe freigeben.",
        )
    before = iserv_service.load_config(db, group)
    old_issuer, was_enabled = before.issuer, before.enabled
    unlinked = iserv_service.linked_counts(db, group)["linked_accounts"]
    changed = iserv_service.save(db, group, data, actor_id=actor.id)
    connection_changed = sorted(set(changed) & iserv_service.CONNECTION_FIELDS)
    if connection_changed and not full:
        after = iserv_service.load_config(db, group)
        background.add_task(
            iserv_service.notify_superadmins,
            group_id=group.id,
            actor_id=actor.id,
            fields=connection_changed,
            old_issuer=old_issuer,
            new_issuer=after.issuer,
            was_enabled=was_enabled,
            now_enabled=after.enabled,
            unlinked=unlinked if "iserv_issuer" in changed else 0,
        )
    if changed:
        audit.write(
            db,
            action="group.iserv_updated",
            actor_user_id=actor.id,
            target_type="group",
            target_id=group.id,
            # Nur Feldnamen — nie Werte, schon gar nicht das Secret.
            payload={
                "fields": sorted(changed),
                "name": group.name,
                **({"by_group_admin": True} if not full else {}),
                **({"unlinked_accounts": unlinked} if "iserv_issuer" in changed else {}),
            },
            request=request,
            group_id=group.id,
        )
    db.commit()
    return envelope(_iserv_out(db, request, group, full))


@router.post("/groups/{group_id}/iserv-test", response_model=Envelope[IservTestResult])
def test_group_iserv(
    group_id: int,
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """Erreichbarkeit des IServ dieser Gruppe prüfen — ohne Anmeldeversuch."""
    group, _full = _iserv_group(db, actor, group_id)
    cfg = iserv_service.load_config(db, group)
    oidc.reset_cache()
    ok, message, details = oidc.test_connection(cfg.issuer, cfg.missing)
    return envelope(
        IservTestResult(
            ok=ok,
            message=message,
            authorization_endpoint=details.get("authorization_endpoint"),
            userinfo_endpoint=details.get("userinfo_endpoint"),
            jwks_ok=bool(details.get("jwks_ok")),
            scope_warning=details.get("scope_warning"),
        )
    )


@router.get("/groups/{group_id}/qr.png", include_in_schema=False)
def group_qr(
    group_id: int,
    request: Request,
    actor: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
):
    """QR-Code der Anmeldeadresse der Gruppe (``/g/<kürzel>``)."""
    group, _full = _iserv_group(db, actor, group_id)
    buf = io.BytesIO()
    qrcode.make(_group_url(db, request, group), border=2).save(buf, format="PNG")
    return Response(
        content=buf.getvalue(),
        media_type="image/png",
        headers={"Cache-Control": "private, no-store"},
    )
