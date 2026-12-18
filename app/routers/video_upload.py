"""Einmal-Adresse zum Ablegen eines Videos.

- ``GET /vu/{token}`` — kleine Seite mit Dateiauswahl, ohne Anmeldung.
- ``POST /vu/{token}`` — nimmt genau eine ``.mp4`` an (multipart, Feld
  ``file``) und legt daraus eine Video-Seite im Konto an, für das das
  MCP-Werkzeug ``video_upload_link`` die Adresse ausgestellt hat.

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

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..db import get_db
from ..exceptions import AppError
from ..rate_limit import limiter
from ..services import settings as settings_repo
from ..services import storage
from ..services import video as video_service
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
    row, _user = found
    return _page(
        request, db, 200, state="form", error=None,
        title=row.title, max_mb=video_service.max_upload_bytes(db) // (1024 * 1024),
        is_public=row.is_public,
    )


@router.post("/vu/{token}")
@limiter.limit("20/hour")
async def upload_video(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    """Genau eine ``.mp4`` annehmen und als Video-Seite anlegen."""
    found = links.find(db, token, lock=True)
    if found is None:
        db.rollback()
        return _error(request, db, 410, GONE_CODE, GONE_MESSAGE)
    row, user = found
    form_ctx = {
        "title": row.title,
        "max_mb": video_service.max_upload_bytes(db) // (1024 * 1024),
        "is_public": row.is_public,
    }
    try:
        limit = video_service.max_upload_bytes(db)
        content = await storage.read_upload(file, limit)
        if len(content) > limit:
            raise video_service.too_large(limit)
        done = links.consume(
            db, row, user, content=content, filename=file.filename or "", request=request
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
