"""Folder-Schemata (Tree-Antwort, CRUD).

Seit Migration 0011 (Multi-Share) trägt der Folder selbst keine
Sharing-Felder mehr — diese wandern auf ``FolderShare``. Hier nur noch
Stammdaten + aggregierte Share-Info für das Dashboard.
"""
from __future__ import annotations

from datetime import datetime
from typing import List

from pydantic import BaseModel, ConfigDict, Field

# Max. Ordner-Tiefe (Root = Tiefe 0). Schützt Breadcrumb-Renderer und
# rekursive Hilfsfunktionen vor pathologischen Bäumen.
MAX_FOLDER_DEPTH = 16


class FolderOut(BaseModel):
    """Listenelement + Tree-Knoten. ``share_count`` ist aggregiert."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    name: str
    created_at: datetime

    # --- Aggregierte Sharing-Info -----------------------------------------
    share_count: int = 0
    public_share_count: int = 0
    primary_share_slug: str | None = None
    primary_share_id: int | None = None
    # Summe der reparierbaren Links im Teilbaum.
    relink_pending: int = 0


class FolderNode(FolderOut):
    """Folder mit Kindern für Tree-Darstellung."""

    children: List["FolderNode"] = Field(default_factory=list)


FolderNode.model_rebuild()


class FolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    parent_id: int | None = None


class FolderUpdate(BaseModel):
    """Partial-Update der Folder-Stammdaten. Sharing wandert auf FolderShare."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: int | None = None


# ---------------------------------------------------------------------------
# Breadcrumb
# ---------------------------------------------------------------------------

class BreadcrumbItem(BaseModel):
    """Ein Segment des Breadcrumb-Pfads von Root zum aktiven Ordner."""

    id: int
    name: str


# ---------------------------------------------------------------------------
# Selektives Löschen: Tree-Preview + Request-Body
# ---------------------------------------------------------------------------

class FolderTreePreviewPage(BaseModel):
    """Page-Eintrag im Lösch-Modal."""

    id: int
    title: str
    path: str               # menschenlesbarer Pfad (z.B. "Test 2 › Sub")
    public_share_count: int = 0


class FolderTreePreviewFolder(BaseModel):
    """Ordner-Knoten im Lösch-Modal, rekursiv."""

    id: int
    name: str
    path: str
    children: List["FolderTreePreviewFolder"] = Field(default_factory=list)
    pages: List[FolderTreePreviewPage] = Field(default_factory=list)


FolderTreePreviewFolder.model_rebuild()


class FolderTreePreviewOut(BaseModel):
    """Wurzel des Lösch-Preview-Baums (der zu löschende Ordner)."""

    root: FolderTreePreviewFolder


class FolderDeleteRequest(BaseModel):
    """Selektives Soft-Delete.

    ``delete_folder_ids`` MUSS die geklickte Folder-ID (URL-Pfad) enthalten —
    sonst 400 ``FOLDER_ROOT_MUST_BE_DELETED``. Nicht aufgeführte Pages werden
    auf Root verschoben; nicht aufgeführte überlebende Folders bleiben mit
    next-surviving-ancestor als parent_id erhalten.
    """

    delete_folder_ids: List[int] = Field(default_factory=list)
    delete_page_ids: List[int] = Field(default_factory=list)
