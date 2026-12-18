"""GitHub-Link-Schemata."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class GithubLinkOut(BaseModel):
    """Konfiguration ohne Token-Klartext."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    repo: str
    branch: str
    file_path: str
    auto_sync: bool
    has_token: bool = False
    last_synced_at: datetime | None = None
    webhook_url: str | None = None


class GithubLinkUpsert(BaseModel):
    repo: str = Field(..., min_length=3, max_length=120)
    branch: str = Field(default="main", min_length=1, max_length=80)
    file_path: str = Field(default="index.html", min_length=1, max_length=200)
    gh_token: str | None = None  # Klartext-PAT — wird verschlüsselt persistiert
    auto_sync: bool = False

    @field_validator("repo")
    @classmethod
    def _repo(cls, v: str) -> str:
        if "/" not in v or v.startswith("/") or v.endswith("/"):
            raise ValueError("Repo muss als 'owner/name' angegeben werden.")
        return v
