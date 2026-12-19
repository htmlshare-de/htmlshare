"""Struktur-Import-API (`/api/v1/imports`).

``POST /api/v1/imports/zip`` nimmt zwei Arten von ZIPs an:

- **Paket** (``manifest.json`` im Wurzelverzeichnis, entsteht beim Export
  bzw. Versand) → ``services.packages.import_package``: Ordner und Seiten
  samt Assets und Titelbild.
- **Sicherung je Konto** (Paket mit Block ``backup``) → 422 ``IS_BACKUP``
  mit Verweis aufs Profil; eingespielt wird sie über ``/api/v1/me/backups/import``.
- **Beliebige ZIP** → Struktur-Import (``services.import_zip``): jeder
  Ordner-Pfad wird ein virtueller Folder, jede HTML-Datei eine eigene Page.
"""
from __future__ import annotations

import io
import zipfile
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_feature, require_scope
from ..exceptions import AppError
from ..schemas import Envelope, envelope
from ..schemas.import_zip import ImportSummary
from ..services import import_zip as import_service, packages, usage

router = APIRouter(prefix="/api/v1/imports", tags=["imports"], dependencies=[Depends(require_feature("feature.export_import"))])


@router.post("/zip", response_model=Envelope[ImportSummary])
async def import_zip(
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
    target_folder_id: Optional[int] = Form(None),
):
    """Paket oder ZIP-Struktur importieren (Erkennung über ``manifest.json``)."""
    name = (file.filename or "").lower()
    if not name.endswith(".zip"):
        raise AppError(415, "FILE_TYPE_NOT_ALLOWED", "Es wird eine ZIP-Datei erwartet.", field="file")

    content = await file.read()
    usage.add("bytes_in", len(content), user_id=user.id)
    if not content:
        raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")

    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            is_package = packages.is_package(zf)
            is_backup = is_package and packages.is_backup(zf)
    except zipfile.BadZipFile:
        is_package = is_backup = False  # Struktur-Import meldet den Fehler einheitlich
    if is_backup:
        # Sonst würde die Sicherung als normales Paket mit neuen öffentlichen
        # Freigaben eingespielt.
        raise AppError(
            422,
            "IS_BACKUP",
            "Das ist eine Sicherung deines Kontos, kein einzelnes Paket. Spiele sie im "
            "Profil unter „Sicherung einspielen“ ein: /profil#sicherung",
            field="file",
        )
    if is_package:
        max_bytes, _ = packages.import_caps()
        if len(content) > max_bytes:
            raise AppError(413, "IMPORT_TOO_LARGE", "Paket überschreitet die Maximalgröße für den Import.")
        summary = packages.import_package(
            db, user, source=io.BytesIO(content),
            target_folder_id=target_folder_id, request=request,
        )
        db.commit()
        return envelope(summary)

    summary = import_service.import_structure_zip(
        db, user, content=content, target_folder_id=target_folder_id, request=request
    )
    db.commit()
    return envelope(summary)
