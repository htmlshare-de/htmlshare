"""Sicherung je Konto: anfordern, Liste, Download, Löschen (Etappe 1).

- ``POST   /api/v1/me/backups``                 — Sicherung anfordern (202), optional
  mit ``{"include_versions", "include_responses"}`` (Etappe 5)
- ``GET    /api/v1/me/backups/estimate``        — Größenschätzung fürs Formular
- ``GET    /api/v1/me/backups``                 — eigene Sicherungen mit Status
- ``GET    /api/v1/me/backups/{uuid}/download`` — fertige Sicherung herunterladen
- ``DELETE /api/v1/me/backups/{uuid}``          — Sicherung löschen

Sicherung einspielen (Etappe 3, ``services.backup_import``):

- ``POST /api/v1/me/backups/import``                    — Datei hochladen (gestreamt)
- ``GET  /api/v1/me/backups/import/{uuid}/preview``     — Probelauf
- ``POST /api/v1/me/backups/import/{uuid}/apply``       — einspielen
- ``GET  /api/v1/me/backups/import/{uuid}/links.csv``   — alter Link → neuer Link

Alle Routen nur mit Browser-Anmeldung (``cookie_only``): Ein API-Token soll
nicht das ganze Konto samt Passwort-Hashes der Freigaben abziehen können.
Ist ``backups_enabled`` aus, antworten sie mit 404. Gebaut wird im
Hintergrund (``services.backups.tick``).
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Request, Response
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.formparsers import MultiPartException

from ..db import get_db
from ..deps import CurrentUser, cookie_only, require_feature
from ..exceptions import AppError
from ..schemas import Envelope, envelope
from ..schemas.backup import BackupApplyIn, BackupEstimateOut, BackupOut, BackupRequestIn
from ..services import backup_import, backups, usage

router = APIRouter(prefix="/api/v1/me/backups", tags=["backups"], dependencies=[Depends(require_feature("feature.backups"))])


@router.post("", status_code=202, response_model=Envelope[BackupOut])
def request_backup(
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
    payload: Annotated[BackupRequestIn | None, Body()] = None,
):
    """Sicherung des ganzen Kontos anfordern; sie entsteht im Hintergrund.

    ``include_responses`` ohne Admin-Schalter oder Recht → 403
    ``BACKUP_RESPONSES_FORBIDDEN``.
    """
    backups.require_enabled(db)
    payload = payload or BackupRequestIn()
    row = backups.request_backup(
        db, user, request=request,
        include_versions=payload.include_versions,
        include_responses=payload.include_responses,
    )
    db.commit()
    db.refresh(row)
    return envelope(BackupOut.model_validate(row))


@router.get("/estimate", response_model=Envelope[BackupEstimateOut])
def estimate_backup(
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Geschätzte Größe einer Sicherung mit und ohne Extras, dazu die Grenze."""
    backups.require_enabled(db)
    return envelope(BackupEstimateOut(**backups.estimate(db, user.user)))


@router.get("", response_model=Envelope[list[BackupOut]])
def list_backups(
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Eigene Sicherungen, neueste zuerst (ohne gelöschte)."""
    backups.require_enabled(db)
    rows = backups.list_backups(db, user.id)
    return envelope([BackupOut.model_validate(r) for r in rows])


@router.get("/{backup_uuid}/download")
def download_backup(
    backup_uuid: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Fertige Sicherung herunterladen — nur die Eigentümerin, fremde UUID → 404."""
    backups.require_enabled(db)
    row, path = backups.open_download(db, user, backup_uuid, request=request)
    name = backups.download_name(db, row)
    db.commit()
    return FileResponse(path, media_type="application/zip", filename=name)


@router.delete("/{backup_uuid}", status_code=204)
def delete_backup(
    backup_uuid: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sicherung löschen (Datei weg; offene Anforderung wird verworfen)."""
    backups.require_enabled(db)
    backups.delete_backup(db, user, backup_uuid, request=request)
    db.commit()
    return Response(status_code=204)


# --- Sicherung einspielen (Etappe 3) ----------------------------------------


@router.post("/import", status_code=201, response_model=Envelope[BackupOut])
async def upload_import(
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sicherungsdatei hochladen (Feld ``file``). Sie wird blockweise auf die
    Platte geschrieben; zu große Dateien werden abgewiesen, ohne dass etwas liegen bleibt."""
    backups.require_enabled(db)
    limit = backup_import.upload_limit_bytes(db, user)
    backup_import.check_content_length(request, limit)
    try:
        form = await request.form(max_files=1, max_fields=5)
    except MultiPartException as exc:
        raise AppError(400, "FIELD_INVALID", "Ungültiger Upload.", field="file") from exc
    try:
        upload = form.get("file")
        if not isinstance(upload, StarletteUploadFile):
            raise AppError(422, "FIELD_REQUIRED", "Bitte eine Sicherungsdatei auswählen.", field="file")
        new_uuid, size = await backup_import.store_upload(db, user, upload, limit)
    finally:
        await form.close()
    row = backup_import.register_upload(db, user, new_uuid, size, request=request)
    db.commit()
    db.refresh(row)
    usage.add("bytes_in", size, user_id=user.id)
    return envelope(BackupOut.model_validate(row))


@router.get("/import/{backup_uuid}/preview", response_model=Envelope[dict])
def preview_import(
    backup_uuid: str,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Probelauf: was beim Einspielen entstünde — schreibt nichts außer dem Audit-Eintrag."""
    backups.require_enabled(db)
    result = backup_import.preview(db, user, backup_uuid, request=request)
    db.commit()
    return envelope(result)


@router.post("/import/{backup_uuid}/apply", response_model=Envelope[dict])
def apply_import(
    backup_uuid: str,
    payload: BackupApplyIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sicherung einspielen: Modus ``folder`` (neuer Ordner) oder ``root`` (nur leeres Konto)."""
    backups.require_enabled(db)
    result = backup_import.apply(
        db, user, backup_uuid,
        mode=payload.mode, apply_profile=payload.apply_profile, request=request,
    )
    return envelope(result)


@router.get("/import/{backup_uuid}/links.csv")
def import_links_csv(
    backup_uuid: str,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Liste „alter Link → neuer Link“ als CSV (Semikolon, BOM für Excel)."""
    backups.require_enabled(db)
    name, text = backup_import.links_csv(db, user, backup_uuid)
    return Response(
        "\ufeff" + text,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
