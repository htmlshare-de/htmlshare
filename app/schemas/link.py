"""Schemata der Linksammlung."""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal

from pydantic import BaseModel, ConfigDict, Field

ImageMode = Literal["auto", "screenshot", "site", "icon", "custom"]


class LinkFolderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    name: str
    created_at: datetime
    deleted_at: datetime | None = None
    # Links direkt im Ordner (ohne Unterordner), außerhalb des Papierkorbs.
    link_count: int = 0


class LinkFolderNode(LinkFolderOut):
    children: List["LinkFolderNode"] = Field(default_factory=list)


LinkFolderNode.model_rebuild()


class LinkFolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    parent_id: int | None = None


class LinkFolderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    parent_id: int | None = None


class LinkOut(BaseModel):
    id: int
    folder_id: int | None
    url: str
    host: str
    title: str | None
    fetched_title: str | None
    # Was die Kachel zeigt: ``title``, sonst ``fetched_title``, sonst ``host``.
    display_title: str
    note: str | None
    position: int
    image_mode: ImageMode
    # Vorhandene Bild-Arten: ``shot``, ``site``, ``icon``, ``custom``.
    variants: list[str]
    preview_state: Literal["pending", "ready", "failed"]
    preview_updated_at: datetime | None
    has_image: bool
    # Adresse zeigt auf eine Seite dieser Instanz.
    internal: bool
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime


class LinkCreate(BaseModel):
    url: str = Field(..., min_length=1, max_length=2100)
    title: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)
    folder_id: int | None = None


class LinkBulkCreate(BaseModel):
    """Mehrere Adressen auf einmal, je Zeile eine (höchstens 20)."""

    urls: list[str] = Field(..., min_length=1, max_length=20)
    folder_id: int | None = None


class LinkBulkSkipped(BaseModel):
    url: str
    message: str


class LinkBulkOut(BaseModel):
    created: list[LinkOut]
    skipped: list[LinkBulkSkipped]


class LinkUpdate(BaseModel):
    url: str | None = Field(default=None, min_length=1, max_length=2100)
    title: str | None = Field(default=None, max_length=200)
    note: str | None = Field(default=None, max_length=1000)
    folder_id: int | None = None
    image_mode: ImageMode | None = None


class LinkMove(BaseModel):
    ids: list[int] = Field(..., min_length=1, max_length=200)
    folder_id: int | None = None


class LinkReorder(BaseModel):
    """Neue Reihenfolge eines Ordners; ``folder_id`` leer = oberste Ebene."""

    folder_id: int | None = None
    ids: list[int] = Field(..., min_length=1, max_length=5000)


class LinkPreviewStatusOut(BaseModel):
    id: int
    preview_state: Literal["pending", "ready", "failed"]
    preview_updated_at: datetime | None
    has_image: bool
    display_title: str


class LinkUsageOut(BaseModel):
    """Bestand und Obergrenze des Kontos."""

    count: int
    limit: int
