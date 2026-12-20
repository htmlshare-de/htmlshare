"""Schemata der YouTube-Seiten (services/youtube.py)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

# Zeiten als Text („2:30“, „150“, „2m30s“) oder Sekunden; leer = kein Wert.
Time = str | int | None


class YoutubePreviewIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class YoutubeOfflineInfo(BaseModel):
    """Teil „Offline vorhalten“ im Dialog (ADR 0014); fehlt, wenn es nicht erlaubt ist."""

    allowed: bool
    reason: str | None = None
    code: str | None = None
    duration_s: int | None = None
    max_clip_s: int | None = None  # höchstens so viel wird gespeichert (Umwandlung)
    license: str | None = None
    heights: list[int] = []
    clip_ok: bool | None = None
    confirm_text: str | None = None


class YoutubePreviewOut(BaseModel):
    video_id: str
    start_s: int | None = None
    title: str
    channel: str
    offline: YoutubeOfflineInfo | None = None


class YoutubeCreate(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    title: str | None = Field(default=None, max_length=200)
    start: Time = None
    end: Time = None
    folder_id: int | None = None
    is_public: bool = False


class YoutubeClipUpdate(BaseModel):
    start: Time = None
    end: Time = None


class YoutubeOfflineIn(BaseModel):
    """Offline vorhalten: Größe, Grundlage und Bestätigung der Rechte (Pflicht)."""

    preset: Literal["klein", "mittel", "gross"] = "mittel"
    rights_basis: Literal["own", "permission", "license"]
    confirm: bool = False
    notify_mail: bool = False
