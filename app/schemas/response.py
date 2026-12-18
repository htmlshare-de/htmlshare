"""Schemata für gespeicherte Eingaben der Schüler:innen (Sicht der Lehrkraft)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ScormSummaryOut(BaseModel):
    """SCORM-Seite: Fortschritt eines Codes (abgeschlossene Einheiten, Zeit)."""

    completed: int
    units: int
    time_s: int = 0


class ScormInteractionOut(BaseModel):
    id: str = ""
    type: str = ""
    description: str = ""
    response: str = ""
    correct: str = ""
    result: str = ""
    time: str = ""


class ScormUnitOut(BaseModel):
    key: str
    title: str
    completion: str | None = None
    success: str | None = None
    score_scaled: float | None = None
    score_raw: float | None = None
    score_max: float | None = None
    total_time_s: int | None = None
    updated_at: datetime | None = None
    interactions: list[ScormInteractionOut] = []


class ResponseOut(BaseModel):
    """Ein Stand in der Liste — ohne Inhalt."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    created_at: datetime
    updated_at: datetime
    page_version: int | None = None
    submitted_at: datetime | None = None
    score: float | None = None
    score_max: float | None = None
    size_bytes: int = 0
    # Nur bei SCORM-Seiten.
    scorm: ScormSummaryOut | None = None


class ResponseDetail(ResponseOut):
    """Ein Stand mit Inhalt (``{v, fields, app}``, siehe htmlshare-data.js)."""

    state: dict[str, Any]
    # Nur bei SCORM-Seiten: je Lerneinheit Status, Punkte, Zeit, Antworten.
    scorm_units: list[ScormUnitOut] | None = None


class ResponseViewLink(BaseModel):
    """Signierter, kurzlebiger Link zur Ansicht eines Stands auf pages.X."""

    url: str
