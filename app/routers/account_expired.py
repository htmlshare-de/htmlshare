"""Abschiedsseite für wegen Ablauf gesperrte Konten.

- ``GET  /konto-abgelaufen`` — die einzige Seite, die ein abgelaufenes Konto
  noch sieht: Löschdatum, Zusatztext des Betreibers, Sicherung.
- ``GET  /api/v1/account-expired/backup`` — Stand der neuesten Sicherung
- ``POST /api/v1/account-expired/backup`` — Sicherung anfordern
- ``GET  /api/v1/account-expired/backup/{uuid}/download`` — herunterladen

Alle Routen hängen an ``deps.get_expired_user`` (nur Cookie, nur Konten mit
``expired_at``). Die normale Zugangsprüfung weist diese Konten weiter ab —
damit bleibt der Rest der App gesperrt. Die Sicherung geht hier auch, wenn
Sicherungen auf der Instanz sonst ausgeschaltet sind; Tageslimit und
Größengrenze gelten.
"""
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, get_expired_user, get_expired_user_optional
from ..schemas import Envelope, envelope
from ..schemas.backup import BackupOut
from ..services import account_expiry, backups, localtime

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory="app/templates")

_NO_STORE = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex"}


@router.get(account_expiry.EXPIRED_PATH, response_class=HTMLResponse)
def expired_page(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[Optional[CurrentUser], Depends(get_expired_user_optional)] = None,
):
    """Abschiedsseite. Ohne passende Sitzung zurück zur Startseite."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    from .web import _ctx  # späte Einbindung wie in routers/signup.py

    purge = account_expiry.purge_at(db, user.user)
    response = templates.TemplateResponse(
        "konto_abgelaufen.html",
        {
            **_ctx(request, db),
            "account": user.user,
            "valid_until_text": (
                account_expiry.fmt(user.user.valid_until) if user.user.valid_until else ""
            ),
            "purge_text": localtime.fmt_date(purge) if purge else "",
            "note": account_expiry.note(db),
            "page_count": account_expiry.live_page_count(db, user.id),
            "backup_fetched": account_expiry.backup_fetched(db, user.user),
        },
    )
    response.headers.update(_NO_STORE)
    return response


@router.get("/api/v1/account-expired/backup", response_model=Envelope[Optional[BackupOut]])
def backup_status(
    user: Annotated[CurrentUser, Depends(get_expired_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Neueste Sicherung des Kontos oder ``null``."""
    row = account_expiry.latest_backup(db, user.id)
    return envelope(BackupOut.model_validate(row) if row is not None else None)


@router.post(
    "/api/v1/account-expired/backup", status_code=202, response_model=Envelope[BackupOut]
)
def backup_request(
    request: Request,
    user: Annotated[CurrentUser, Depends(get_expired_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sicherung anfordern — Seiten, Ordner und Tags, ohne Zusätze."""
    row = backups.request_backup(db, user, request=request)
    db.commit()
    db.refresh(row)
    return envelope(BackupOut.model_validate(row))


@router.get("/api/v1/account-expired/backup/{backup_uuid}/download")
def backup_download(
    backup_uuid: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(get_expired_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Fertige Sicherung herunterladen; vermerkt den Download."""
    row, path = backups.open_download(db, user, backup_uuid, request=request, via="expired")
    name = backups.download_name(db, row)
    db.commit()
    return FileResponse(path, media_type="application/zip", filename=name, headers=_NO_STORE)
