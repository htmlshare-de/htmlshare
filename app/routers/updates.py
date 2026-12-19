"""Updates aus dem Admin-Bereich.

- ``GET    /api/v1/admin/updates``         — Stand, Ziele, Verlauf (``require_admin``)
- ``POST   /api/v1/admin/updates``         — Update jetzt oder geplant (Recht + frischer Code)
- ``GET    /api/v1/admin/updates/{uuid}``  — Stand eines Auftrags (Abfrage alle 3 s)
- ``DELETE /api/v1/admin/updates/{uuid}``  — geplanten Auftrag abbrechen (Recht, ohne Code)
- ``PUT    /api/v1/admin/updates/auto``    — Zeitplan für automatische Updates (Recht + frischer Code)

Nur Cookie-Sitzung (``require_admin``), 404 ``UPDATE_DISABLED`` solange
``updates_ui_enabled`` aus ist. Die App schreibt nur ``request.json``; ob und
wie das Update läuft, entscheidet der Update-Dienst auf dem Host
(``services/updates.py``).

Hinweis: ``from __future__ import annotations`` ist hier NICHT aktiv — wie in
``routers/mfa.py`` bricht slowapis ``@limiter.limit`` sonst die Auflösung der
Pydantic-Schemas.
"""
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_update_right, require_updates_enabled
from ..exceptions import AppError, NotFound, ValidationError
from ..rate_limit import limiter
from ..schemas import Envelope, envelope
from ..schemas.updates import (
    AutoUpdateIn,
    AutoUpdateOut,
    UpdateCreateIn,
    UpdateOut,
    UpdatesOverviewOut,
)
from ..services import audit, mfa
from ..services import updates as updates_service

router = APIRouter(prefix="/api/v1/admin/updates", tags=["admin", "updates"])

MSG_TOTP_ONLY = (
    "Für ein Update zählt nur der Code aus der Authenticator-App. "
    "Wiederherstellungscodes gelten hier nicht."
)


def _code_failed(db: Session, user: CurrentUser, target: str, reason: str, request: Request) -> None:
    audit.write(
        db,
        action="update.code_failed",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"to": target, "reason": reason},
        request=request,
    )
    db.commit()


@router.get("", response_model=Envelope[UpdatesOverviewOut])
def overview(
    user: Annotated[CurrentUser, Depends(require_updates_enabled)],
    db: Annotated[Session, Depends(get_db)],
    background_tasks: BackgroundTasks,
):
    """Laufende Version, Kanal, Sperre, mögliche Ziele und die letzten 20 Aufträge."""
    background_tasks.add_task(updates_service.send_events, updates_service.sync_status(db))
    mfa_ready = mfa.confirmed_totp(db, user.id) is not None
    return envelope(UpdatesOverviewOut(**updates_service.overview(db, user.user, mfa_ready=mfa_ready)))


@router.post("", response_model=Envelope[UpdateOut], status_code=201)
@limiter.limit("10/5minutes")
def create(
    request: Request,
    payload: UpdateCreateIn,
    background_tasks: BackgroundTasks,
    user: Annotated[CurrentUser, Depends(require_update_right)],
    db: Annotated[Session, Depends(get_db)],
):
    """Update auf ``target`` jetzt oder zu ``at`` (Ortszeit) — nur mit frischem TOTP-Code."""
    target = payload.target.strip()
    rel = updates_service.load_releases()
    if rel is None:
        raise AppError(409, "UPDATER_MISSING", updates_service.MSG_UPDATER_MISSING)
    if not updates_service.valid_tag(target):
        raise AppError(
            422,
            "UPDATE_TARGET_UNKNOWN",
            "Ungültiger Versionsname (erwartet z. B. v0.6.1 oder v0.7.0-rc1).",
            field="target",
        )
    scheduled_for = None
    if payload.when == "at":
        scheduled_for = updates_service.parse_local_at(payload.at)
    updates_service.ensure_idle(db)
    updates_service.check_target(rel, target)

    # Frischer Code aus der App — erst nach allen anderen Prüfungen, damit
    # ein Tippfehler im Datum keinen Versuch kostet.
    if payload.recovery_code and payload.recovery_code.strip():
        _code_failed(db, user, target, "recovery_code", request)
        raise ValidationError(MSG_TOTP_ONLY, field="code")
    code = (payload.code or "").strip()
    if not code:
        raise ValidationError("Bitte den Code aus der Authenticator-App eingeben.", field="code")
    totp = mfa.confirmed_totp(db, user.id)
    try:
        mfa.check_totp(db, user.user, totp, code, request)
    except AppError as exc:
        _code_failed(db, user, target, str(exc.detail.get("code", "invalid")), request)
        raise

    row, events = updates_service.create(
        db,
        user=user.user,
        target=target,
        scheduled_for=scheduled_for,
        banner=payload.banner,
        rel=rel,
        request=request,
    )
    db.commit()
    db.refresh(row)
    background_tasks.add_task(updates_service.send_events, events)
    return envelope(UpdateOut(**updates_service.row_out(db, row)))


@router.put("/auto", response_model=Envelope[AutoUpdateOut])
@limiter.limit("10/5minutes")
def save_auto(
    request: Request,
    payload: AutoUpdateIn,
    background_tasks: BackgroundTasks,
    user: Annotated[CurrentUser, Depends(require_update_right)],
    db: Annotated[Session, Depends(get_db)],
):
    """Zeitplan speichern — nur mit frischem TOTP-Code, wie ein Update."""
    cfg = updates_service.validate_auto(payload.model_dump())
    if payload.recovery_code and payload.recovery_code.strip():
        _code_failed(db, user, "auto", "recovery_code", request)
        raise ValidationError(MSG_TOTP_ONLY, field="code")
    code = (payload.code or "").strip()
    if not code:
        raise ValidationError("Bitte den Code aus der Authenticator-App eingeben.", field="code")
    totp = mfa.confirmed_totp(db, user.id)
    try:
        mfa.check_totp(db, user.user, totp, code, request)
    except AppError as exc:
        _code_failed(db, user, "auto", str(exc.detail.get("code", "invalid")), request)
        raise
    events = updates_service.save_auto(db, cfg, actor_user_id=user.id, request=request)
    db.commit()
    background_tasks.add_task(updates_service.send_events, events)
    out = updates_service.auto_overview(db, updates_service.load_releases(), updates_service.now())
    return envelope(AutoUpdateOut(**out))


@router.get("/{update_uuid}", response_model=Envelope[UpdateOut])
def status(
    update_uuid: str,
    _user: Annotated[CurrentUser, Depends(require_updates_enabled)],
    db: Annotated[Session, Depends(get_db)],
    background_tasks: BackgroundTasks,
):
    """Stand eines Auftrags; überträgt vorher ``status.json`` (für die Fortschrittsanzeige)."""
    background_tasks.add_task(updates_service.send_events, updates_service.sync_status(db))
    row = updates_service.find(db, update_uuid)
    if row is None:
        raise NotFound("update", "Diesen Update-Auftrag gibt es nicht.")
    return envelope(UpdateOut(**updates_service.row_out(db, row, with_log=True)))


@router.delete("/{update_uuid}", status_code=204)
def cancel(
    update_uuid: str,
    request: Request,
    background_tasks: BackgroundTasks,
    user: Annotated[CurrentUser, Depends(require_update_right)],
    db: Annotated[Session, Depends(get_db)],
):
    """Geplanten Auftrag abbrechen — ohne Code, weil dabei nichts verändert wird."""
    row = updates_service.find(db, update_uuid, lock=True)
    if row is None:
        raise NotFound("update", "Diesen Update-Auftrag gibt es nicht.")
    events = updates_service.cancel(db, row, actor_user_id=user.id, request=request)
    db.commit()
    background_tasks.add_task(updates_service.send_events, events)
    return Response(status_code=204)
