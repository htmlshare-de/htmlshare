"""Einmal-Adresse zum Ablegen eines Videos.

- ``GET /vu/{token}`` — kleine Seite mit Dateiauswahl, ohne Anmeldung.
- ``POST /vu/{token}`` — nimmt genau ein Video an (multipart, Feld ``file``)
  und legt daraus eine Video-Seite im Konto an, für das das MCP-Werkzeug
  ``video_upload_link`` die Adresse ausgestellt hat.
- ``PUT /vu/{token}`` — dasselbe als roher Datenstrom (``curl -T``).
- ``GET /vu/{token}/status`` — nach dem Upload: Stand der Umwandlung.

Ist für das Konto die Video-Umwandlung an (ADR 0013), nehmen ``POST`` und
``PUT`` auch ``.mov`` und ``.m4v`` an, gestreamt bis zur Grenze für
Originale, und legen einen Auftrag an (Antwort 202). Sonst nur ``.mp4`` wie
bisher (201 mit der Seite).

Nur auf dem ``share_host`` (``HostDispatchMiddleware`` lässt ``/vu/`` auf dem
Pages-Host nicht durch). Der Token gilt 15 Minuten und für einen
erfolgreichen Upload. Unbekannt, abgelaufen und verbraucht ergeben dieselbe
Antwort mit Status 410 — wer rät, erfährt nichts. Die Adresse liest nichts
und ändert nichts Bestehendes.

Antwort: JSON für Programme (``curl``), eine HTML-Seite, wenn der Aufrufer
``text/html`` annimmt (Browser).

Hinweis: ``from __future__ import annotations`` ist hier — wie in
``routers/backup_links.py`` — NICHT aktiv, weil slowapi's
``@limiter.limit``-Wrapper sonst die Auflösung der Annotationen bricht.
"""
from typing import Annotated

from typing import Optional

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..db import get_db
from ..exceptions import AppError
from ..rate_limit import limiter
from ..services import settings as settings_repo
from ..services import storage
from ..services import group_settings
from ..services import video as video_service
from ..services import video_jobs
from ..services import video_upload_links as links

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory="app/templates")

_HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
}
GONE_CODE = "UPLOAD_LINK_GONE"
GONE_MESSAGE = (
    "Diese Hochlade-Adresse ist abgelaufen oder wurde schon benutzt. "
    "Bitte eine neue anfordern."
)


def _wants_html(request: Request) -> bool:
    return "text/html" in (request.headers.get("accept") or "").lower()


def _page(request: Request, db: Session, status_code: int, **ctx):
    response = templates.TemplateResponse(
        "video_upload.html",
        {
            "request": request,
            "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare",
            "theme_color": settings_repo.get_scalar(db, "theme_color", "#0d6efd"),
            **ctx,
        },
        status_code=status_code,
    )
    response.headers.update(_HEADERS)
    return response


def _error(request: Request, db: Session, status_code: int, code: str, message: str, **ctx):
    if _wants_html(request):
        state = "gone" if status_code == 410 else "form"
        return _page(request, db, status_code, state=state, error=message, **ctx)
    return JSONResponse(
        {"error": {"code": code, "message": message, "field": None}},
        status_code=status_code,
        headers=_HEADERS,
    )


_MB = 1024 * 1024


def _form_ctx(db: Session, row, user) -> dict:
    """Was die Seite zeigt: Titel, Grenze, ob umgewandelt wird."""
    convert = links.converts(db, user)
    with group_settings.scope_user(db, user):
        max_mb = (video_jobs.max_input_bytes(db) if convert else video_service.max_upload_bytes(db)) // _MB
    return {
        "title": row.title,
        "max_mb": max_mb,
        "is_public": row.is_public,
        "convert": convert,
        "notify_mail": bool(row.notify_mail) and convert,
    }


def _job_result(db: Session, job) -> dict:
    """Stand eines Auftrags für die Einmal-Adresse: nur dieser Auftrag, keine Kontodaten."""
    data = video_jobs.view(db, job)
    out = {
        "job": data["id"],
        "status": data["status"],
        "title": data["title"],
        "progress": data["progress"],
        "eta_s": data["eta_s"],
        "position": data["position"],
        "disturbed": data["disturbed"],
        "error": data["error"],
        "page_id": data["result_page_id"],
        "embed_url": None,
        "embed_state": None,
    }
    if job.status == "done" and job.result_page_id:
        from ..models import Page

        page = db.get(Page, job.result_page_id)
        if page is not None and page.deleted_at is None:
            url, state = video_service.embed_info(db, [page]).get(page.id, (None, "private"))
            out["embed_url"], out["embed_state"] = url, state
    return out


def _job_accepted(request: Request, db: Session, token: str, job):
    result = {**_job_result(db, job), "status_url": f"/vu/{token}/status"}
    result["hinweis"] = (
        "Das Video wird jetzt umgewandelt und erscheint danach als Seite im Konto. "
        "Den Stand zeigt status_url (oder video_job_status im KI-Assistenten)."
    )
    if _wants_html(request):
        # ``error`` ist in der Seite der Formularfehler; ein frischer Auftrag hat keinen.
        ctx = {k: v for k, v in result.items() if k != "error"}
        return _page(request, db, 202, state="converting", error=None, token=token, **ctx)
    return JSONResponse({"data": result}, status_code=202, headers=_HEADERS)


@router.get("/vu/{token}/status")
@limiter.limit("600/hour")
def upload_status(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Stand der Umwandlung nach dem Upload (JSON). Unbekannt → 410 wie oben."""
    found = links.find_status(db, token)
    if found is None:
        return JSONResponse(
            {"error": {"code": GONE_CODE, "message": GONE_MESSAGE, "field": None}},
            status_code=410, headers=_HEADERS,
        )
    _row, job = found
    return JSONResponse({"data": _job_result(db, job)}, headers=_HEADERS)


async def _upload_job(request: Request, db: Session, token: str, row, user, chunks,
                      *, filename: str, content_length: Optional[int]):
    try:
        job = await links.consume_as_job(
            db, row, user, chunks, filename=filename, content_length=content_length,
            request=request,
        )
    except AppError as exc:
        db.rollback()
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return _error(
            request, db, exc.status_code,
            detail.get("code", "ERROR"), detail.get("message", str(exc.detail)),
            **_form_ctx(db, row, user),
        )
    db.refresh(job)
    return _job_accepted(request, db, token, job)


@router.get("/vu/{token}")
@limiter.limit("60/hour")
def upload_form(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Seite mit Dateiauswahl — zeigt nur Titel und Grenze, keine Kontodaten."""
    found = links.find(db, token)
    if found is None:
        return _page(request, db, 410, state="gone", error=None)
    row, user = found
    return _page(request, db, 200, state="form", error=None, **_form_ctx(db, row, user))


@router.post("/vu/{token}")
@limiter.limit("20/hour")
async def upload_video(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    """Genau ein Video annehmen: als Seite (``.mp4``) oder als Auftrag (Umwandlung)."""
    found = links.find(db, token, lock=True)
    if found is None:
        db.rollback()
        return _error(request, db, 410, GONE_CODE, GONE_MESSAGE)
    row, user = found
    if links.converts(db, user):
        async def chunks():
            while True:
                part = await file.read(1024 * 1024)
                if not part:
                    return
                yield part

        return await _upload_job(request, db, token, row, user, chunks(),
                                 filename=file.filename or "", content_length=None)
    return await _store_page(request, db, row, user, filename=file.filename or "",
                             read=lambda limit: storage.read_upload(file, limit))


@router.put("/vu/{token}")
@limiter.limit("20/hour")
async def upload_video_stream(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    name: Optional[str] = Query(None, max_length=255),
):
    """Roher Datenstrom, z. B. ``curl -T video.mov "<adresse>?name=video.mov"``.

    Ohne ``name`` gilt ``video.mov`` (mit Umwandlung) bzw. ``video.mp4``;
    geprüft wird ohnehin der Inhalt.
    """
    found = links.find(db, token, lock=True)
    if found is None:
        db.rollback()
        return _error(request, db, 410, GONE_CODE, GONE_MESSAGE)
    row, user = found
    raw_length = request.headers.get("content-length")
    try:
        content_length = int(raw_length) if raw_length is not None else None
    except ValueError:
        content_length = None
    if links.converts(db, user):
        return await _upload_job(request, db, token, row, user, request.stream(),
                                 filename=name or "video.mov", content_length=content_length)

    async def read(limit: int) -> bytes:
        if content_length is not None and content_length > limit:
            raise video_service.too_large(limit)
        buf = bytearray()
        async for part in request.stream():
            buf.extend(part)
            if len(buf) > limit:
                raise video_service.too_large(limit)
        return bytes(buf)

    return await _store_page(request, db, row, user, filename=name or "video.mp4", read=read)


async def _store_page(request: Request, db: Session, row, user, *, filename: str, read):
    """Bisheriger Weg ohne Umwandlung: ``.mp4`` direkt als Video-Seite."""
    form_ctx = _form_ctx(db, row, user)
    try:
        limit = video_service.max_upload_bytes(db)
        content = await read(limit)
        if len(content) > limit:
            raise video_service.too_large(limit)
        done = links.consume(
            db, row, user, content=content, filename=filename, request=request
        )
        page_id = done.page.id
        info = video_service.embed_info(db, [done.page]).get(page_id, (None, "private"))
        db.commit()
    except AppError as exc:
        db.rollback()
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        return _error(
            request, db, exc.status_code,
            detail.get("code", "ERROR"), detail.get("message", str(exc.detail)),
            **form_ctx,
        )

    pages_host = settings_repo.get_scalar(db, "pages_host", "") or ""
    share_url = info[0]
    if share_url is None:
        from ..services import shares as shares_service

        slug = (shares_service.page_share_aggregates(db, [page_id]).get(page_id) or {}).get(
            "primary_share_slug"
        )
        share_url = f"https://{pages_host}/p/{slug}" if slug and pages_host else None
    result = {
        "page_id": page_id,
        "title": row.title,
        "size_bytes": done.size_bytes,
        "is_public": done.is_public,
        "share_url": share_url,
        "embed_url": info[0],
        "embed_state": info[1],
    }
    if _wants_html(request):
        return _page(request, db, 201, state="done", error=None, **result)
    return JSONResponse({"data": result}, status_code=201, headers=_HEADERS)
