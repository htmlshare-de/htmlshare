"""Paket-Export (``*.htmlshare.zip``) für Seiten und Ordner.

- ``GET  /api/v1/pages/{page_id}/export``   — eine Seite
- ``GET  /api/v1/folders/{fid}/export``     — ein Ordner, rekursiv
- ``POST /api/v1/exports``                  — Mehrfachauswahl aus dem Dashboard

Die ZIP entsteht in einer Temp-Datei (nicht im RAM) und wird nach dem
Senden gelöscht. Wieder eingespielt wird sie über ``POST /api/v1/imports/zip``.
"""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from ..db import get_db
from ..deps import CurrentUser, require_feature, require_scope
from ..schemas.package import ExportRequest
from ..services import audit, packages

router = APIRouter(prefix="/api/v1", tags=["exports"], dependencies=[Depends(require_feature("feature.export_import"))])


def _download(
    db: Session, user: CurrentUser, request: Request, *, page_ids: list[int], folder_ids: list[int]
) -> FileResponse:
    built = packages.build_package(
        db, user.id,
        page_ids=page_ids, folder_ids=folder_ids,
        exported_by=user.user.display_name,
    )
    audit.write(
        db,
        action="package.exported",
        actor_user_id=user.id,
        payload={
            "pages": built.page_count,
            "folders": built.folder_count,
            "bytes": built.unpacked_bytes,
        },
        request=request,
    )
    db.commit()
    return FileResponse(
        built.path,
        media_type="application/zip",
        filename=built.download_name,
        background=BackgroundTask(built.path.unlink, missing_ok=True),
    )


@router.get("/pages/{page_id}/export")
def export_page(
    page_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Eine Seite als Paket herunterladen."""
    return _download(db, user, request, page_ids=[page_id], folder_ids=[])


@router.get("/folders/{fid}/export")
def export_folder(
    fid: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Einen Ordner samt Unterordnern und Seiten als Paket herunterladen."""
    return _download(db, user, request, page_ids=[], folder_ids=[fid])


@router.post("/exports")
def export_selection(
    body: ExportRequest,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    _folders: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Mehrfachauswahl (Seiten und/oder Ordner) als ein Paket herunterladen."""
    return _download(db, user, request, page_ids=body.page_ids, folder_ids=body.folder_ids)
