"""Share-Schemata (Page-Shares + Folder-Shares).

Eine ``Share`` ist eine vom User benannte, einzeln konfigurierbare öffentliche
oder private URL auf eine Page bzw. einen Folder. Pro Item sind mehrere
Shares möglich; jede trägt ihren eigenen Slug, Sichtbarkeitsstatus,
Passwort und Ablauf.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

CUSTOM_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_\-]{1,63}$")

MAX_SHARES_PER_ITEM = 20


def _validate_slug(v: str | None) -> str | None:
    if v in (None, ""):
        return None
    if not CUSTOM_SLUG_RE.match(v):
        raise ValueError(
            "Slug darf nur a-z, 0-9, '-' und '_' enthalten (2-64 Zeichen)."
        )
    return v


# ---------------------------------------------------------------------------
# Page-Shares
# ---------------------------------------------------------------------------


class PageShareOut(BaseModel):
    """Antwort-Schema für eine einzelne Page-Share."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    page_id: int
    name: str
    slug: str
    custom_slug: str | None = None
    is_public: bool
    has_password: bool = False
    expires_at: datetime | None = None
    # Eingaben der Schüler:innen speichern (services/responses.py)
    responses_mode: str = "off"
    responses_count: int = 0
    # Von der Administration gesperrt:
    # Die Adresse zeigt eine Hinweisseite; ändern geht nicht, löschen ja.
    blocked_at: datetime | None = None
    block_reason: str | None = None
    created_at: datetime
    updated_at: datetime


# off = nichts speichern · resume = Weitermachen (Lehrkraft sieht nichts)
# collect = Weitermachen und Einsammeln (Lehrkraft sieht die Eingaben)
ResponsesMode = Literal["off", "resume", "collect"]


class PageShareCreate(BaseModel):
    """POST-Body zum Anlegen einer neuen Page-Share."""

    name: str = Field(..., min_length=1, max_length=120)
    custom_slug: str | None = None
    is_public: bool = True
    password: str | None = Field(default=None, min_length=1, max_length=200)
    # NULL = vom Service auf default_expiry() gesetzt; explizit weglassen
    # heißt beim aktuellen Schema "Default". Wer "unbegrenzt" will, sendet
    # bewusst ``expires_at: null`` und sollte das per Modal-Toggle markieren.
    expires_at: datetime | None = None
    responses_mode: ResponsesMode = "off"

    @field_validator("custom_slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        return _validate_slug(v)


class PageShareUpdate(BaseModel):
    """PUT-Body für Partial-Update. Semantik via ``model_fields_set``:
    Felder, die nicht gesetzt sind, bleiben unverändert; ``null`` bedeutet
    "Wert entfernen" (gilt für ``password``, ``custom_slug``, ``expires_at``).
    """

    name: str | None = Field(default=None, min_length=1, max_length=120)
    custom_slug: str | None = None
    is_public: bool | None = None
    password: str | None = None
    expires_at: datetime | None = None
    responses_mode: ResponsesMode | None = None

    @field_validator("custom_slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        return _validate_slug(v)


# ---------------------------------------------------------------------------
# Folder-Shares
# ---------------------------------------------------------------------------


class FolderShareOut(BaseModel):
    """Antwort-Schema für eine einzelne Folder-Share."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    folder_id: int
    name: str
    slug: str
    custom_slug: str | None = None
    is_public: bool
    has_password: bool = False
    expires_at: datetime | None = None
    # Von der Administration gesperrt (siehe ``PageShareOut``).
    blocked_at: datetime | None = None
    block_reason: str | None = None
    created_at: datetime
    updated_at: datetime


class FolderShareCreate(BaseModel):
    """POST-Body zum Anlegen einer neuen Folder-Share."""

    name: str = Field(..., min_length=1, max_length=120)
    custom_slug: str | None = None
    is_public: bool = True
    password: str | None = Field(default=None, min_length=1, max_length=200)
    expires_at: datetime | None = None

    @field_validator("custom_slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        return _validate_slug(v)


class FolderShareUpdate(BaseModel):
    """PUT-Body für Partial-Update einer Folder-Share."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    custom_slug: str | None = None
    is_public: bool | None = None
    password: str | None = None
    expires_at: datetime | None = None

    @field_validator("custom_slug")
    @classmethod
    def _slug(cls, v: str | None) -> str | None:
        return _validate_slug(v)
