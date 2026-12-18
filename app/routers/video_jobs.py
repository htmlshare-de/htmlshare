"""Aufträge der Video-Umwandlung (`/api/v1/video-jobs`), ADR 0013.

Sitzung (Dashboard) und Token (API) gleichermaßen; Scopes ``pages:write``
und ``pages:read``. Eine fremde Auftragsnummer sieht aus wie eine unbekannte
(404). Recht, Schalter und Dienst prüft ``services.video_jobs``.
"""
from __future__ import annotations

from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_scope
from ..exceptions import AppError
from ..schemas import Envelope, envelope
from ..services import video_jobs

router = APIRouter(prefix="/api/v1/video-jobs", tags=["video-jobs"])

Preset = Literal["klein", "mittel", "gross"]


class StartIn(BaseModel):
    """Wahl aus dem Dialog. Fehlt ein Feld, gilt der Wert vom Hochladen."""

    preset: Optional[Preset] = None
    target_mb: Optional[int] = Field(None, ge=1, le=100)
    title: Optional[str] = Field(None, max_length=200)
    folder_id: Optional[int] = None
    page_id: Optional[int] = None
    is_public: Optional[bool] = None
    notify_mail: Optional[bool] = None


class RetryIn(BaseModel):
    preset: Optional[Preset] = None
    target_mb: Optional[int] = Field(None, ge=1, le=100)


def _source(user: CurrentUser) -> str:
    return "web" if user.auth_method == "session" else "api"


@router.put("/upload", response_model=Envelope[dict], status_code=201)
async def upload(
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
    name: str = Query(..., min_length=1, max_length=255),
    title: Optional[str] = Query(None, max_length=200),
    folder_id: Optional[int] = Query(None),
    page_id: Optional[int] = Query(None),
    is_public: bool = Query(True),
    notify_mail: bool = Query(False),
    start: bool = Query(False),
    preset: Optional[Preset] = Query(None),
    target_mb: Optional[int] = Query(None, ge=1, le=100),
):
    """Original als roher Datenstrom (``Content-Type`` beliebig, z. B. ``curl -T``).

    Ohne ``start`` wartet der Auftrag nach dem Prüfen auf die Wahl der Größe
    (``POST /{id}/start``). Mit ``start=1`` reiht er sich gleich ein, mit
    ``preset`` oder ``target_mb``, sonst „Mittel“.
    """
    raw_length = request.headers.get("content-length")
    try:
        content_length = int(raw_length) if raw_length is not None else None
    except ValueError as exc:
        raise AppError(400, "BAD_LENGTH", "Content-Length ist ungültig.") from exc
    if start and preset is None and target_mb is None:
        preset = "mittel"
    if not start:
        preset = target_mb = None
    job = await video_jobs.receive_upload(
        db, user.user, request.stream(), filename=name, content_length=content_length,
        source=_source(user), title=title, folder_id=folder_id, page_id=page_id,
        is_public=is_public, notify_mail=notify_mail, preset=preset, target_mb=target_mb,
        api_token_id=user.token_id, request=request,
    )
    db.refresh(job)
    return envelope(video_jobs.view(db, job, with_suggestions=True))


@router.get("", response_model=Envelope[list[dict]])
def list_jobs(
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Eigene Aufträge: offene und die der letzten 7 Tage, neueste zuerst."""
    return envelope([video_jobs.view(db, j) for j in video_jobs.list_own(db, user.user)])


@router.get("/{job_uuid}", response_model=Envelope[dict])
def get_job(
    job_uuid: str,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    job = video_jobs.get_own(db, user.user, job_uuid)
    return envelope(video_jobs.view(db, job, with_suggestions=True))


@router.post("/{job_uuid}/start", response_model=Envelope[dict])
def start_job(
    job_uuid: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
    payload: StartIn | None = None,
):
    job = video_jobs.get_own(db, user.user, job_uuid)
    data = payload or StartIn()
    given = data.model_fields_set
    page_id = data.page_id if "page_id" in given else (job.target_page_id if job.wants_version else None)
    folder_id = data.folder_id if "folder_id" in given else job.target_folder_id
    job = video_jobs.start(
        db, user.user, job, preset=data.preset, target_mb=data.target_mb, title=data.title,
        folder_id=None if page_id is not None else folder_id, page_id=page_id,
        is_public=data.is_public, notify_mail=data.notify_mail, request=request,
    )
    return envelope(video_jobs.view(db, job))


@router.post("/{job_uuid}/cancel", response_model=Envelope[dict])
def cancel_job(
    job_uuid: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    job = video_jobs.get_own(db, user.user, job_uuid)
    return envelope(video_jobs.view(db, video_jobs.cancel(db, user.user, job, request=request)))


@router.post("/{job_uuid}/retry", response_model=Envelope[dict])
def retry_job(
    job_uuid: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
    payload: RetryIn | None = None,
):
    job = video_jobs.get_own(db, user.user, job_uuid)
    data = payload or RetryIn()
    job = video_jobs.retry(db, user.user, job, preset=data.preset, target_mb=data.target_mb,
                           request=request)
    return envelope(video_jobs.view(db, job))


@router.post("/{job_uuid}/seen", status_code=204)
def mark_seen(
    job_uuid: str,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Hinweis „Fertig“ oder „Gescheitert“ im Streifen ausblenden."""
    job = video_jobs.get_own(db, user.user, job_uuid)
    video_jobs.mark_seen(db, user.user, job)
    return Response(status_code=204)
