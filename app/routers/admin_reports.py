"""Meldungen bearbeiten und Freigaben sperren.

- ``GET  /api/v1/admin/reports?status=open|done`` — gebündelt je Freigabe
- ``GET  /api/v1/admin/reports/summary`` — Zahl für den Zähler im Menü
- ``POST /api/v1/admin/reports/{id}/dismiss`` — offene Meldungen der Freigabe abweisen
- ``POST /api/v1/admin/reports/{id}/block`` — Freigabe sperren
- ``POST /api/v1/admin/shares/{kind}/{id}/block`` und ``…/unblock`` — auch ohne Meldung

Recht ``admin.reports``. Gruppen (ADR 0010): Admins sehen und bearbeiten nur
Meldungen und Freigaben der eigenen Gruppe; wer alle Gruppen sieht, sieht
alles. Nur im Browser.
"""
from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, ensure_browser, require_permission
from ..exceptions import NotFound
from ..models import ShareReport, User
from ..schemas import Envelope, envelope
from ..services import audit, groups as groups_service, localtime, mail, reports
from ..services import settings as settings_repo

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

REPORTS = require_permission("admin.reports")


class DismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: str = Field(default="", max_length=reports.NOTE_MAX)


class BlockIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Sieht die Lehrkraft.
    reason: str = Field(..., min_length=1, max_length=reports.NOTE_MAX)
    # Sieht nur die Administration.
    note: str = Field(default="", max_length=reports.NOTE_MAX)


def _gid(db: Session, actor: CurrentUser) -> int | None:
    """Eingrenzung der Liste: ``None`` = alle Gruppen."""
    if not groups_service.enabled(db) or groups_service.can_see_all(db, actor.user):
        return None
    return groups_service.scope(db, actor)


_NOT_FOUND = {"report": "Meldung nicht gefunden.", "share": "Freigabe nicht gefunden."}


def _ensure_owner_visible(
    db: Session, actor: CurrentUser, owner_id: int, what: str = "report"
) -> User:
    """Besitzer muss für ``actor`` sichtbar sein. Sonst derselbe Fehler wie für
    ein fehlendes Objekt (``what``), damit fremde IDs nicht erkennbar sind."""
    owner = db.get(User, owner_id)
    if owner is None or (
        groups_service.enabled(db) and not groups_service.is_visible(db, actor.user, owner)
    ):
        raise NotFound(what, _NOT_FOUND[what])
    return owner


def _load_report(db: Session, actor: CurrentUser, report_id: int) -> ShareReport:
    row = db.get(ShareReport, report_id)
    if row is None:
        raise NotFound("report", "Meldung nicht gefunden.")
    _ensure_owner_visible(db, actor, row.owner_id)
    return row


async def notify_owner(owner_id: int, kind: str, share_id: int) -> None:
    """Mail an die Lehrkraft (Hintergrund-Aufgabe nach der Antwort).

    Eigene Datenbank-Sitzung: Die des Requests ist dann schon geschlossen.
    Art ``account``: geht auch an der Tagesgrenze für Mails raus. Fehler nur
    ins Log — die Sperre gilt auch ohne Mail, und der Dialog wartet nicht
    auf den Mailserver.
    """
    from ..db import SessionLocal

    with SessionLocal() as db:
        owner = db.get(User, owner_id)
        share = db.get(reports._model(kind), share_id)
        if owner is None or share is None or share.blocked_at is None or not owner.email:
            return
        app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
        share_host = settings_repo.get_scalar(db, "share_host", "") or ""
        info = reports._share_info(db, kind, share.id)
        ctx = {
            "subject": f"Eine deiner Freigaben in {app_name} wurde gesperrt",
            "first_name": owner.first_name,
            "app_name": app_name,
            "share_name": share.name,
            "item_title": info["title"],
            "is_folder": kind == reports.FOLDER,
            "url": info["url"],
            "reason": share.block_reason or "",
            "day": localtime.fmt_datetime(share.blocked_at),
            # Hebt die Zeile in der Übersicht hervor (wie die Ablauf-Erinnerung).
            "shares_url": (
                f"https://{share_host}/freigaben?markiert={kind}-{share.id}"
                if share_host else None
            ),
        }
        env = mail._mail_templates.env
        try:
            await mail.send(
                db,
                subject=ctx["subject"],
                recipients=[owner.email],
                body_html=env.get_template("mail/share_blocked.html").render(**ctx),
                body_text=env.get_template("mail/share_blocked.txt").render(**ctx),
                kind="account",
                group_id=owner.group_id,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("Mail „Freigabe gesperrt“ an User %s fehlgeschlagen: %s", owner.id, exc)


def _block(
    db: Session, actor: CurrentUser, request: Request, kind: str, share, payload: BlockIn,
    background: BackgroundTasks,
) -> dict:
    owner = _ensure_owner_visible(db, actor, share.user_id, "share")
    was_blocked = share.blocked_at is not None
    closed = reports.block(
        db, kind, share, reason=payload.reason, note=payload.note, actor_id=actor.id
    )
    audit.write(
        db,
        action="share.blocked",
        actor_user_id=actor.id,
        target_type=f"{kind}_share",
        target_id=share.id,
        payload={
            "owner_id": owner.id, "reason": share.block_reason, "reports_closed": closed,
            "slug": share.custom_slug or share.slug,
        },
        request=request,
        group_id=owner.group_id if groups_service.enabled(db) else None,
    )
    db.commit()
    db.refresh(share)
    # Mail erst nach der Antwort: Ein langsamer Mailserver hält den Dialog nicht auf.
    queued = bool(
        not was_blocked
        and owner.email
        and settings_repo.get_scalar(db, "mail_configured", False)
    )
    if queued:
        background.add_task(notify_owner, owner.id, kind, share.id)
    return {"blocked": True, "reports_closed": closed, "owner_notified": queued}


# --- Liste ---------------------------------------------------------------------------


@router.get("/reports", response_model=Envelope[dict])
def list_reports(
    actor: Annotated[CurrentUser, Depends(REPORTS)],
    db: Annotated[Session, Depends(get_db)],
    status: Annotated[Literal["open", "done"], Query()] = "open",
):
    gid = _gid(db, actor)
    items = reports.listing(db, gid, reports.OPEN if status == "open" else "done")
    group_names: dict = {}
    if gid is None and groups_service.enabled(db):
        # Wer alle Gruppen sieht, bekommt den Namen der Gruppe dazu.
        group_names = groups_service.names(db, {i["group_id"] for i in items if i["group_id"]})
    return envelope(
        {
            "status": status,
            "items": items,
            "open_count": reports.open_count(db, gid),
            "group_names": group_names,
        }
    )


@router.get("/reports/summary", response_model=Envelope[dict])
def reports_summary(
    actor: Annotated[CurrentUser, Depends(REPORTS)],
    db: Annotated[Session, Depends(get_db)],
):
    return envelope({"open_count": reports.open_count(db, _gid(db, actor))})


# --- Bearbeiten ----------------------------------------------------------------------


@router.post("/reports/{report_id}/dismiss", response_model=Envelope[dict])
def dismiss_report(
    report_id: int,
    payload: DismissIn,
    request: Request,
    actor: Annotated[CurrentUser, Depends(REPORTS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Alle offenen Meldungen zu dieser Freigabe abweisen. Die Seite bleibt, wie sie ist."""
    ensure_browser(actor)
    row = _load_report(db, actor, report_id)
    closed = reports.dismiss(db, row, note=payload.note, actor_id=actor.id)
    audit.write(
        db,
        action="report.dismissed",
        actor_user_id=actor.id,
        target_type=f"{row.share_kind}_share",
        target_id=row.share_id,
        payload={"owner_id": row.owner_id, "reports_closed": closed},
        request=request,
        group_id=row.group_id,
    )
    db.commit()
    return envelope({"reports_closed": closed})


@router.post("/reports/{report_id}/block", response_model=Envelope[dict])
def block_reported_share(
    report_id: int,
    payload: BlockIn,
    request: Request,
    background: BackgroundTasks,
    actor: Annotated[CurrentUser, Depends(REPORTS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Die gemeldete Freigabe sperren. Kürzel und Adresse bleiben belegt."""
    ensure_browser(actor)
    row = _load_report(db, actor, report_id)
    share = reports.load_share(db, row.share_kind, row.share_id)
    return envelope(_block(db, actor, request, row.share_kind, share, payload, background))


@router.post("/shares/{kind}/{share_id}/block", response_model=Envelope[dict])
def block_share(
    kind: Literal["page", "folder"],
    share_id: int,
    payload: BlockIn,
    request: Request,
    background: BackgroundTasks,
    actor: Annotated[CurrentUser, Depends(REPORTS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Eine Freigabe ohne Meldung sperren."""
    ensure_browser(actor)
    share = reports.load_share(db, kind, share_id)
    return envelope(_block(db, actor, request, kind, share, payload, background))


@router.post("/shares/{kind}/{share_id}/unblock", response_model=Envelope[dict])
def unblock_share(
    kind: Literal["page", "folder"],
    share_id: int,
    request: Request,
    actor: Annotated[CurrentUser, Depends(REPORTS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sperre aufheben. Die Adresse liefert danach wieder dieselbe Seite."""
    ensure_browser(actor)
    share = reports.load_share(db, kind, share_id, include_deleted=True)
    owner = _ensure_owner_visible(db, actor, share.user_id, "share")
    reason = share.block_reason
    changed = reports.unblock(db, share)
    if changed:
        audit.write(
            db,
            action="share.unblocked",
            actor_user_id=actor.id,
            target_type=f"{kind}_share",
            target_id=share.id,
            payload={
                "owner_id": owner.id, "reason": reason,
                "slug": share.custom_slug or share.slug,
            },
            request=request,
            group_id=owner.group_id if groups_service.enabled(db) else None,
        )
    db.commit()
    return envelope({"blocked": False, "changed": changed})
