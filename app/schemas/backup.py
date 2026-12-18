"""Schemata für die Sicherung je Konto (``/api/v1/me/backups``)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict

BackupStatus = Literal["pending", "running", "ready", "failed", "expired", "applied"]


class BackupOut(BaseModel):
    """Eine Sicherung — ohne Datenbank-ID, adressiert über ``uuid``."""

    model_config = ConfigDict(from_attributes=True)

    uuid: UUID
    status: BackupStatus
    trigger: Literal["manual", "scheduled", "expiry"]
    size_bytes: Optional[int] = None
    page_count: Optional[int] = None
    folder_count: Optional[int] = None
    error: Optional[str] = None
    created_at: datetime
    ready_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    downloaded_at: Optional[datetime] = None
    # Extras: ältere Versionen, Eingaben der Schüler:innen.
    include_versions: bool = False
    include_responses: bool = False


class BackupRequestIn(BaseModel):
    """Body (optional) für ``POST /api/v1/me/backups``."""

    model_config = ConfigDict(extra="forbid")

    include_versions: bool = False
    include_responses: bool = False


class BackupEstimateOut(BaseModel):
    """Schätzung fürs Formular, entpackte Größen in Bytes."""

    base_bytes: int
    versions_bytes: int
    responses_bytes: int
    limit_bytes: int


class BackupApplyIn(BaseModel):
    """Body für ``POST /api/v1/me/backups/import/{uuid}/apply``."""

    model_config = ConfigDict(extra="forbid")

    # folder = in einen neuen Ordner „Wiederhergestellt am …“;
    # root = direkt ins Konto, nur solange es keine Seiten hat.
    mode: Literal["folder", "root"] = "folder"
    apply_profile: bool = False
