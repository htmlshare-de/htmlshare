"""API-Token-Schemata."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, model_validator

# Lifecycle-Presets.
TTL_PRESETS: dict[str, int | None] = {
    "30d": 30,
    "90d": 90,
    "365d": 365,
    "unlimited": None,
}


class ApiTokenOut(BaseModel):
    """Listenansicht — kein Klartext.

    ``scopes`` ist die JSONB-Liste. ``is_legacy`` ist True,
    solange der Token noch den Wildcard ``["*"]`` aus der Migration trägt.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    prefix: str
    scopes: list[str]
    use_count: int = 0
    expires_at: datetime | None = None
    last_used_at: datetime | None = None
    revoked_at: datetime | None = None
    created_at: datetime

    @computed_field  # type: ignore[misc]
    @property
    def is_legacy(self) -> bool:
        return self.scopes == ["*"]


class CallerTokenOut(BaseModel):
    """Der Token, mit dem ``GET /api/v1/me`` gerade aufgerufen wurde.

    ``scopes`` sind die **wirksamen** Rechte (``token.scopes ∩
    ROLE_SCOPES[role]``, Wildcard → alle Scopes der Rolle) —
    dieselbe Rechnung wie ``require_scope``. ``granted_scopes`` ist die Liste,
    wie sie am Token gespeichert ist. Kein Hash, kein Klartext.
    """

    id: int
    name: str
    prefix: str
    scopes: list[str]
    granted_scopes: list[str]
    expires_at: datetime | None = None


class ApiTokenCreate(BaseModel):
    """Token-Erstellung. ``scopes`` ist Pflicht, ``expires_in_days``
    optional (None = unbegrenzt; sonst 1..3650).

    Die UI bietet die Preset-Werte ``TTL_PRESETS`` an, der Server akzeptiert
    aber jeden Integer im erlaubten Bereich.
    """

    name: str = Field(..., min_length=1, max_length=80)
    scopes: list[str] = Field(..., min_length=1)
    expires_in_days: int | None = Field(default=None, ge=1, le=3650)
    # Frischer TOTP-Code — Pflicht bei Admin-Scopes.
    mfa_code: str | None = Field(default=None, max_length=12)

    @model_validator(mode="after")
    def _no_wildcard_on_create(self) -> "ApiTokenCreate":
        if "*" in self.scopes:
            raise ValueError(
                "Wildcard '*' kann nicht neu vergeben werden — "
                "konkrete Scopes auswählen."
            )
        return self


class ApiTokenIssued(ApiTokenOut):
    """Antwort beim Erstellen — Klartext genau einmal."""

    token: str  # Klartext mit sk_-Prefix
