"""Tag-Schemata."""
from __future__ import annotations

import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class TagOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    color: str
    created_at: datetime


class TagCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    color: str = "#0d6efd"

    @field_validator("color")
    @classmethod
    def _hex(cls, v: str) -> str:
        if not HEX_RE.match(v):
            raise ValueError("Farbe muss als #RRGGBB übergeben werden")
        return v


class PageTagsIn(BaseModel):
    """Tag-Liste für eine Page setzen."""

    tag_ids: list[int]
