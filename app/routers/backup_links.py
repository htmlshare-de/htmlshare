"""Download-Link aus der Mail „Sicherung bereit“.

- ``GET /b/{token}`` — fertige Sicherung ohne Anmeldung herunterladen.

Nur auf dem ``share_host`` (``HostDispatchMiddleware`` lässt ``/b/`` auf dem
Pages-Host nicht durch) und nur, solange die Admin-Option
``backup_mail_download_link`` an ist. Der Token gilt 24 Stunden ab Versand
und für genau einen Download. Unbekannt, abgelaufen oder benutzt ergeben
dieselbe Seite mit Status 410 — wer rät, erfährt nichts. Keine Zwischen-
speicherung, kein Referrer.

Hinweis: ``from __future__ import annotations`` ist hier — wie in
``routers/auth.py`` — NICHT aktiv, weil slowapi's ``@limiter.limit``-Wrapper
sonst die Auflösung der Annotationen bricht.
"""
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..db import get_db
from ..rate_limit import limiter
from ..services import backups
from ..services import settings as settings_repo

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory="app/templates")

_HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
}


@router.get("/b/{token}")
@limiter.limit("20/hour")
def download_by_token(
    token: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Sicherung per Link aus der Mail — ein Download, 24 Stunden gültig."""
    found = backups.open_token_download(db, token, request=request)
    # Auch ohne Treffer committen: Ein abgelaufener Token wird dabei geleert.
    db.commit()
    if found is None:
        response = templates.TemplateResponse(
            "backup_link_expired.html",
            {
                "request": request,
                "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare",
                "theme_color": settings_repo.get_scalar(db, "theme_color", "#0d6efd"),
            },
            status_code=410,
        )
        response.headers.update(_HEADERS)
        return response
    row, path = found
    return FileResponse(
        path,
        media_type="application/zip",
        filename=backups.download_name(db, row),
        headers=_HEADERS,
    )

