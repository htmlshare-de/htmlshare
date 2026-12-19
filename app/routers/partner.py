"""Partner-Endpunkte (``/api/v1/partner``) und Lehrkraft-Sicht (ADR 0008).

Partner-Anfragen kommen mit ``Authorization: Bearer sk_partner_…`` und — bei
allem, was eine Person betrifft — ``X-Partner-User: <ref>``. Sie werden hier
eigens aufgelöst (``PartnerContext``), **nicht** über ``get_current_user``:
außerhalb dieses Routers gilt ein Partner-Schlüssel nie als Benutzer (401).

Reihenfolge der Prüfungen: Kopf → Schalter → Schlüssel → Ablauf →
Rate-Limit → ``X-Partner-User`` → Zuordnung → Konto → Aktion → Kontorechte.
"""
from __future__ import annotations

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, Header, Request, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_browser_session
from ..exceptions import AppError
from ..models import Page, PageVersion, PartnerApp, PartnerLink, User
from ..schemas import envelope
from ..services import audit, group_lock, group_settings, storage, usage
from ..services import pages as pages_service
from ..services import partner_apps as svc
from ..services import scorm as scorm_service
from ..services import settings as settings_repo
from ..services import sliding_window
from ..services import throttle

router = APIRouter(prefix="/api/v1/partner", tags=["partner"])
me_router = APIRouter(prefix="/api/v1/me/partner-links", tags=["partner"])

# Rate-Limit je Partner-App (G3); Tests tauschen die Fenster aus.
RATE_LIMIT_ENABLED = sliding_window.ENABLED
request_limiter = sliding_window.SlidingWindow(svc.REQUESTS_PER_MINUTE)
write_limiter = sliding_window.SlidingWindow(svc.WRITES_PER_MINUTE)


# --- Auflösung ------------------------------------------------------------------


def _denied(db: Session, app: PartnerApp | None, reason: str, request: Request) -> None:
    """``partner.denied`` ohne Schlüssel, sofort committet (bleibt bei Rollback)."""
    audit.write(
        db,
        action="partner.denied",
        actor_user_id=None,
        target_type="partner_app",
        target_id=app.id if app else None,
        payload={"partner_id": app.id if app else None, "reason": reason,
                 "path": request.url.path},
        request=request,
    )
    db.commit()


def _rate_limit(key: str, app_id: int, limiter) -> None:
    if not RATE_LIMIT_ENABLED:
        return
    retry = limiter.hit((key, app_id))
    if retry is not None:
        err = AppError(
            429, "RATE_LIMITED", "Zu viele Anfragen dieser Partner-App. Bitte kurz warten."
        )
        err.headers = {"Retry-After": str(retry)}
        raise err


def partner_app(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
) -> svc.PartnerContext:
    """Schlüssel prüfen (ohne Person)."""
    raw = ""
    if authorization and authorization.lower().startswith("bearer "):
        raw = authorization.split(" ", 1)[1].strip()
    if not svc.is_partner_key(raw):
        raise AppError(401, "UNAUTHORIZED", "Partner-Schlüssel fehlt.")
    # Ohne Person: an für die Instanz oder irgendeine Gruppe.
    if not group_settings.scoped_or_any(db, svc.is_enabled):
        svc.ensure_enabled(db)
    app, reason = svc.lookup_key(db, raw)
    if reason == "not_found" or app is None:
        raise AppError(401, "PARTNER_KEY_INVALID", "Der Partner-Schlüssel ist ungültig.")
    if reason == "revoked":
        _denied(db, app, "revoked", request)
        raise AppError(401, "PARTNER_KEY_INVALID", "Der Partner-Schlüssel ist ungültig.")
    if reason == "expired":
        _denied(db, app, "expired", request)
        raise AppError(
            401, "PARTNER_KEY_EXPIRED",
            "Der Partner-Schlüssel ist abgelaufen. Bitte in HTMLShare verlängern.",
        )
    _rate_limit("all", app.id, request_limiter)
    svc.touch(db, app)
    db.commit()
    db.refresh(app)
    return svc.PartnerContext(app=app)


def partner_user(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_app)],
    x_partner_user: Annotated[str | None, Header()] = None,
) -> svc.PartnerContext:
    """Zusätzlich ``X-Partner-User``: bestätigte Zuordnung und aktives Konto."""
    ref = (x_partner_user or "").strip()
    if not ref:
        raise AppError(400, "PARTNER_USER_MISSING", "Kopf X-Partner-User fehlt.")
    link = svc.link_by_ref(db, ctx.app, ref)
    if link is None:
        _denied(db, ctx.app, "link_invalid", request)
        raise AppError(403, "PARTNER_LINK_INVALID", "Diese Zuordnung ist ungültig.")
    if link.status == "pending":
        raise AppError(
            403, "PARTNER_LINK_PENDING",
            "Die Zuordnung wartet noch auf Bestätigung in HTMLShare.",
        )
    if link.status != "confirmed":
        raise AppError(403, "PARTNER_LINK_DISCONNECTED", "Diese Verbindung ist getrennt.")
    user = db.get(User, link.user_id) if link.user_id else None
    if user is None or not user.is_active or user.deleted_at is not None:
        _denied(db, ctx.app, "account_inactive", request)
        raise AppError(403, "PARTNER_LINK_INVALID", "Diese Zuordnung ist ungültig.")
    # Ab hier gelten Schalter und Grenzen der Gruppe dieses Kontos.
    group_settings.apply_user(db, user)
    svc.ensure_enabled(db)
    ctx.link = link
    ctx.user = user
    return ctx


def _not_found(message: str) -> AppError:
    """Einheitlich 404 ``NOT_FOUND`` — kein Hinweis, ob es das Ziel gibt."""
    return AppError(404, "NOT_FOUND", message)


def _write(ctx: svc.PartnerContext, db: Session | None = None) -> None:
    _rate_limit("write", ctx.app.id, write_limiter)
    # Notschalter „Gruppe sperren“: Partner-Apps lösen das Konto selbst auf
    # und laufen nicht durch ``deps.get_optional_user``.
    if db is not None and ctx.user is not None:
        group_lock.ensure_writable(db, ctx.user)
        throttle.hit_budget(db, "budget_writes", ctx.user)


# --- Antworten --------------------------------------------------------------------


def _share_host(db: Session) -> str:
    return settings_repo.get_scalar(db, "share_host", "") or ""


def _sco_count(db: Session, page: Page) -> int | None:
    manifest = db.execute(
        select(PageVersion.scorm).where(
            PageVersion.page_id == page.id, PageVersion.version == page.active_version
        )
    ).scalar_one_or_none()
    return scorm_service.sco_count(manifest) if manifest else None


def _link_out(link: PartnerLink) -> dict:
    return {
        "ref": link.ref,
        "status": link.status,
        "decided_at": link.decided_at.isoformat() if link.decided_at else None,
        "disconnected_at": link.disconnected_at.isoformat() if link.disconnected_at else None,
    }


class LinkProposal(BaseModel):
    email: str


# --- Partner-Endpunkte ------------------------------------------------------------


@router.get("/whoami")
def whoami(
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_app)],
):
    app = ctx.app
    return envelope({
        "name": app.name,
        "key_prefix": app.key_prefix,
        "expires_at": app.expires_at.isoformat(),
        "actions": list(app.actions or []),
        "scorm_enabled": scorm_service.is_enabled(db),
    })


@router.get("/limits")
def limits(
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_user)],
):
    assert ctx.user is not None
    quota_mb = storage.effective_quota_mb(db, ctx.user)
    used = storage.storage_used_bytes(db, ctx.user.id)
    mb = 1024 * 1024
    return envelope({
        "scorm_enabled": scorm_service.is_enabled(db),
        "scorm_max_upload_mb": scorm_service.max_upload_bytes(db) // mb,
        "max_upload_mb": storage.upload_limit_bytes(db) // mb,
        "quota_mb": quota_mb,
        "used_mb": round(used / mb, 1),
        "free_mb": max(0.0, round(quota_mb - used / mb, 1)),
        "actions": svc.effective_actions(db, ctx.app, ctx.user),
    })


@router.post("/links", status_code=202)
def propose_link(
    payload: LinkProposal,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_app)],
):
    """Vorschlag per E-Mail — immer 202 ``pending``, ob es das Konto gibt oder nicht."""
    _write(ctx)
    link, created = svc.propose(db, ctx.app, payload.email)
    if created:
        audit.write(
            db,
            action="partner.link.proposed",
            target_type="partner_link",
            target_id=link.id,
            payload={"partner_id": ctx.app.id, "link_id": link.id},
            request=request,
        )
    db.commit()
    return envelope({"ref": link.ref, "status": "pending"})


@router.get("/links/{ref}")
def get_link(
    ref: str,
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_app)],
):
    link = svc.link_by_ref(db, ctx.app, ref)
    if link is None:
        raise _not_found("Zuordnung nicht gefunden.")
    return envelope(_link_out(link))


@router.delete("/links/{ref}", status_code=204)
def delete_link(
    ref: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_app)],
):
    _write(ctx)
    link = svc.link_by_ref(db, ctx.app, ref)
    if link is None:
        raise _not_found("Zuordnung nicht gefunden.")
    if svc.disconnect(db, link, by="partner"):
        audit.write(
            db,
            action="partner.link.disconnected",
            actor_user_id=None,
            target_type="partner_link",
            target_id=link.id,
            payload={"partner_id": ctx.app.id, "link_id": link.id, "by": "partner"},
            request=request,
        )
        db.commit()
    return Response(status_code=204)


@router.post("/pages", status_code=201)
async def create_page(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_user)],
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=200),
):
    """Neue SCORM-Seite im Konto der Person — immer nicht öffentlich."""
    assert ctx.user is not None and ctx.link is not None
    _write(ctx, db)
    svc.ensure_action(db, ctx, svc.ACTION_CREATE)
    content = await storage.read_upload(file, storage.upload_limit_bytes(db))
    usage.add("bytes_in", len(content), user_id=ctx.user.id if ctx.user else None)
    filename = file.filename or "paket.zip"
    kind = pages_service.resolve_kind(
        db, requested="scorm", content=content, upload_filename=filename
    )
    created = pages_service.create_page(
        db,
        user_id=ctx.user.id,
        quota_mb=storage.effective_quota_mb(db, ctx.user),
        title=title,
        content=content,
        upload_filename=filename,
        is_public=False,
        password=None,
        source="partner",
        kind=kind,
    )
    page, written = created.page, created.written
    page.partner_app_id = ctx.app.id
    svc.touch_link(ctx.link)
    audit.write(
        db,
        action="page.created",
        actor_user_id=ctx.user.id,
        target_type="page",
        target_id=page.id,
        payload={
            "size_bytes": written.size_bytes, "kind": page.kind, "version": written.version,
            "partner_id": ctx.app.id, "link_id": ctx.link.id,
        },
        request=request,
    )
    db.commit()
    db.refresh(page)
    return envelope({
        "page_id": page.id,
        "version": written.version,
        "title": page.title,
        "kind": page.kind,
        "sco_count": _sco_count(db, page),
        "size_bytes": written.size_bytes,
        "manage_url": f"https://{_share_host(db)}/dashboard",
    })


@router.post("/pages/{page_id}/versions", status_code=201)
async def upload_version(
    page_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    ctx: Annotated[svc.PartnerContext, Depends(partner_user)],
    file: UploadFile = File(...),
    note: Optional[str] = Form(None, max_length=200),
):
    """Neue Version — nur auf Seiten, die dieser Partner für diese Person angelegt hat."""
    assert ctx.user is not None and ctx.link is not None
    _write(ctx, db)
    svc.ensure_action(db, ctx, svc.ACTION_UPDATE)
    page = db.get(Page, page_id)
    if (
        page is None
        or page.user_id != ctx.user.id
        or page.partner_app_id != ctx.app.id
        or page.kind != "scorm"
        or page.deleted_at is not None
    ):
        raise _not_found("Seite nicht gefunden.")
    content = await storage.read_upload(file, storage.upload_limit_bytes(db))
    usage.add("bytes_in", len(content), user_id=ctx.user.id if ctx.user else None)
    if not content:
        raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
    storage.check_quota(db, ctx.user.id, storage.effective_quota_mb(db, ctx.user), len(content))
    written = storage.write_new_version(
        db, page, content=content, upload_filename=file.filename or "paket.zip",
        source="partner", note=note, kind="scorm",
    )
    svc.touch_link(ctx.link)
    audit.write(
        db,
        action="page.version.uploaded",
        actor_user_id=ctx.user.id,
        target_type="page",
        target_id=page.id,
        payload={
            "version": written.version, "size_bytes": written.size_bytes, "note": note,
            "partner_id": ctx.app.id, "link_id": ctx.link.id,
        },
        request=request,
    )
    db.commit()
    db.refresh(page)
    return envelope({
        "page_id": page.id,
        "version": written.version,
        "sco_count": _sco_count(db, page),
        "size_bytes": written.size_bytes,
    })


# --- Lehrkraft: „Verbundene Apps“ ------------------------------------------


@me_router.get("")
def my_links(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_browser_session)],
):
    """Eigene Verbindungen und offene Vorschläge zur eigenen Adresse (G1)."""
    rows = db.execute(
        select(PartnerLink, PartnerApp.name)
        .join(PartnerApp, PartnerApp.id == PartnerLink.partner_app_id)
        .where(PartnerLink.user_id == user.id, PartnerLink.status == "confirmed")
        .order_by(PartnerLink.decided_at.desc())
    ).all()
    pending = []
    if user.user.email:
        pending = db.execute(
            select(PartnerLink, PartnerApp.name)
            .join(PartnerApp, PartnerApp.id == PartnerLink.partner_app_id)
            .where(
                PartnerLink.status == "pending",
                PartnerLink.proposed_email == user.user.email.strip().lower(),
                PartnerApp.revoked_at.is_(None),
            )
            .order_by(PartnerLink.proposed_at.desc())
        ).all()

    def out(link: PartnerLink, name: str) -> dict:
        return {
            "id": link.id,
            "partner_name": name,
            "status": link.status,
            "since": (link.decided_at or link.proposed_at).isoformat(),
            "last_used_at": link.last_used_at.isoformat() if link.last_used_at else None,
        }

    return envelope({
        "enabled": svc.is_enabled(db),
        "links": [out(link, name) for link, name in rows],
        "pending": [out(link, name) for link, name in pending],
    })


@me_router.post("/{link_id}/disconnect", status_code=204)
def my_disconnect(
    link_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_browser_session)],
):
    """Selbst trennen — geht auch bei ausgeschaltetem Schalter."""
    link = db.get(PartnerLink, link_id)
    if link is None or link.user_id != user.id:
        raise _not_found("Verbindung nicht gefunden.")
    if svc.disconnect(db, link, by="user"):
        audit.write(
            db,
            action="partner.link.disconnected",
            actor_user_id=user.id,
            target_type="partner_link",
            target_id=link.id,
            payload={"partner_id": link.partner_app_id, "link_id": link.id, "by": "user"},
            request=request,
        )
        db.commit()
    return Response(status_code=204)
