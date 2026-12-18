"""GitHub-Link-Verwaltung + Webhook-Empfänger."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, can_see_others, require_feature, require_scope
from ..exceptions import AppError, NotFound
from ..models import GithubLink, Page
from ..schemas import Envelope, envelope
from ..schemas.github import GithubLinkOut, GithubLinkUpsert
from ..services import audit, github, settings as settings_repo, storage
from ..services.crypto import encrypt, generate_webhook_secret

# Zwei Router: User-API mit Prefix + Webhook ohne Prefix.
# Pages werden seit Migration 0011 über page_id identifiziert (Slug gehört zur Share).
router = APIRouter(prefix="/api/v1/pages/{page_id}/github", tags=["github"], dependencies=[Depends(require_feature("feature.github"))])
webhook_router = APIRouter(prefix="/webhooks", tags=["github"])


def _load_page(db: Session, user: CurrentUser, page_id: int) -> Page:
    page = db.get(Page, page_id)
    if page is None or page.deleted_at is not None:
        raise NotFound("page", "Seite nicht gefunden.")
    if page.user_id != user.id and not can_see_others(db, user, page.user_id):
        raise NotFound("page", "Seite nicht gefunden.")
    return page


def _serialize(link: GithubLink, base_url: str) -> GithubLinkOut:
    return GithubLinkOut(
        id=link.id,
        repo=link.repo,
        branch=link.branch,
        file_path=link.file_path,
        auto_sync=link.auto_sync,
        has_token=bool(link.gh_token_enc),
        last_synced_at=link.last_synced_at,
        webhook_url=f"{base_url.rstrip('/')}/webhooks/github?token={link.webhook_secret}",
    )


@router.get("", response_model=Envelope[GithubLinkOut])
def get_link(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    link = db.execute(
        select(GithubLink).where(GithubLink.page_id == page.id)
    ).scalar_one_or_none()
    if link is None:
        raise NotFound("github_link", "Keine GitHub-Verknüpfung.")
    return envelope(_serialize(link, _public_base(db, request)))


@router.post("", response_model=Envelope[GithubLinkOut])
def upsert_link(
    page_id: int,
    payload: GithubLinkUpsert,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Neue Verknüpfung anlegen oder bestehende aktualisieren."""
    page = _load_page(db, user, page_id)
    link = db.execute(
        select(GithubLink).where(GithubLink.page_id == page.id)
    ).scalar_one_or_none()

    is_new = link is None
    if is_new:
        link = GithubLink(
            page_id=page.id,
            repo=payload.repo,
            branch=payload.branch,
            file_path=payload.file_path,
            webhook_secret=generate_webhook_secret(),
            auto_sync=payload.auto_sync,
            gh_token_enc=encrypt(payload.gh_token) if payload.gh_token else None,
        )
        db.add(link)
    else:
        link.repo = payload.repo
        link.branch = payload.branch
        link.file_path = payload.file_path
        link.auto_sync = payload.auto_sync
        if payload.gh_token is not None:
            link.gh_token_enc = encrypt(payload.gh_token) if payload.gh_token else None
        link.updated_at = datetime.now(timezone.utc)

    audit.write(
        db,
        action="github.linked",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={
            "repo": payload.repo,
            "branch": payload.branch,
            "auto_sync": payload.auto_sync,
            "is_new": is_new,
        },
        request=request,
    )
    db.commit()
    db.refresh(link)
    return envelope(_serialize(link, _public_base(db, request)))


@router.delete("", status_code=204)
def delete_link(
    page_id: int,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    link = db.execute(
        select(GithubLink).where(GithubLink.page_id == page.id)
    ).scalar_one_or_none()
    if link is None:
        raise NotFound("github_link", "Keine GitHub-Verknüpfung.")
    db.delete(link)
    db.commit()
    return Response(status_code=204)


@router.post("/sync", response_model=Envelope[dict])
async def manual_sync(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:upload"))],
    db: Annotated[Session, Depends(get_db)],
):
    page = _load_page(db, user, page_id)
    link = db.execute(
        select(GithubLink).where(GithubLink.page_id == page.id)
    ).scalar_one_or_none()
    if link is None:
        raise NotFound("github_link", "Keine GitHub-Verknüpfung.")
    result = await _sync_from_link(db, link, page, user.id, request)
    return envelope(result)


# --- Webhook ---------------------------------------------------------------

@webhook_router.post("/github")
async def github_webhook(
    request: Request,
    token: Annotated[str, Query(...)],
    db: Annotated[Session, Depends(get_db)],
):
    """Push-Webhook von GitHub.

    Verifikationskette:
    1. Token im Query-Param muss eine github_links-Row finden
    2. ``X-Hub-Signature-256`` muss per HMAC matchen
    3. ``X-GitHub-Delivery`` (Event-ID) darf nicht der zuletzt verarbeiteten entsprechen
    4. ``ref`` aus Payload muss zum konfigurierten Branch passen
    5. Wenn ``auto_sync=true``: Pull ausführen
    """
    body = await request.body()
    link = db.execute(
        select(GithubLink).where(GithubLink.webhook_secret == token)
    ).scalar_one_or_none()
    if link is None:
        raise NotFound("webhook", "Unbekannter Webhook.")

    signature = request.headers.get("x-hub-signature-256")
    if not github.verify_webhook(link.webhook_secret, body, signature):
        raise AppError(401, "WEBHOOK_SIGNATURE_INVALID", "Signatur ungültig.")

    event = request.headers.get("x-github-event", "")
    delivery = request.headers.get("x-github-delivery", "")

    if event == "ping":
        return {"data": {"pong": True}, "meta": {"version": "v1"}}
    if event != "push":
        return {"data": {"ignored": event}, "meta": {"version": "v1"}}

    if delivery and link.last_event_id == delivery:
        return {"data": {"duplicate": True}, "meta": {"version": "v1"}}

    payload = await request.json()
    ref = payload.get("ref", "")
    if not ref.endswith(f"/{link.branch}"):
        return {"data": {"ignored_branch": ref}, "meta": {"version": "v1"}}

    page = db.get(Page, link.page_id)
    if page is None or page.deleted_at is not None:
        raise NotFound("page", "Zielseite nicht verfügbar.")

    if not link.auto_sync:
        link.last_event_id = delivery or link.last_event_id
        db.commit()
        return {"data": {"auto_sync_disabled": True}, "meta": {"version": "v1"}}

    result = await _sync_from_link(db, link, page, actor_user_id=None, request=request)
    link.last_event_id = delivery or link.last_event_id
    db.commit()
    return {"data": result, "meta": {"version": "v1"}}


# --- Helper ----------------------------------------------------------------

def _public_base(db: Session, request: Request) -> str:
    """Bevorzugt konfigurierte share_host-URL, fallback auf Request-Base."""
    share_host = settings_repo.get_scalar(db, "share_host")
    if share_host:
        return f"https://{share_host}"
    return str(request.base_url).rstrip("/")


async def _sync_from_link(
    db: Session,
    link: GithubLink,
    page: Page,
    actor_user_id: int | None,
    request: Request,
) -> dict:
    """Holt Datei von GitHub, schreibt neue Version, aktualisiert link.last_synced_at."""
    gh_file = await github.fetch_file(
        repo=link.repo,
        branch=link.branch,
        file_path=link.file_path,
        encrypted_token=link.gh_token_enc,
    )
    written = storage.write_new_version(
        db,
        page,
        content=gh_file.content,
        upload_filename=gh_file.filename,
        source="github",
        note=f"github:{link.branch}",
    )
    link.last_synced_at = datetime.now(timezone.utc)
    audit.write(
        db,
        action="github.sync",
        actor_user_id=actor_user_id,
        target_type="page",
        target_id=page.id,
        payload={"version": written.version, "branch": link.branch, "repo": link.repo},
        request=request,
    )
    db.commit()
    return {
        "version": written.version,
        "size_bytes": written.size_bytes,
        "last_synced_at": link.last_synced_at.isoformat(),
    }
