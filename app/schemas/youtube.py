"""Schemata der YouTube-Seiten (services/youtube.py)."""
from __future__ import annotations

from pydantic import BaseModel, Field

# Zeiten als Text („2:30“, „150“, „2m30s“) oder Sekunden; leer = kein Wert.
Time = str | int | None


class YoutubePreviewIn(BaseModel):
    url: str = Field(min_length=1, max_length=2000)


class YoutubePreviewOut(BaseModel):
    video_id: str
    start_s: int | None = None
    title: str
    channel: str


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
