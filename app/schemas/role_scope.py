"""Schemata für Rechte-Katalog, Matrix und Abweichungen je Konto.

ADR 0009 (vorher nur die Rollen-Scope-Matrix).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class ScopeInfo(BaseModel):
    """Ein API-Scope für das Token-Formular."""

    key: str           # z. B. "pages:read"
    label: str         # User-lesbar
    admin_only: bool   # nur an Admin/Superadmin vergebbar
    admin_scope: bool = False  # Verwaltung per API: TOTP, Ablauf ≤ 90 Tage


class PermissionInfo(BaseModel):
    """Ein Eintrag aus dem Rechte-Katalog (``services/permissions.CATALOG``)."""

    key: str
    group: Literal["feature", "api", "admin", "system"]
    label: str
    min_role: Literal["superadmin", "admin", "teacher"]
    locked: bool = False
    admin_scope: bool = False
    setting: str | None = None
    requires: list[str] = []
    available: bool = True  # Instanz-Schalter offen


class TokenLimits(BaseModel):
    token_max_days: int  # 0 = keine Grenze
    token_max_active: int  # 0 = keine Grenze


class MatrixOut(BaseModel):
    """Sicht für ``/admin/permissions``."""

    roles: list[str]                    # ["admin", "teacher"]
    editable_roles: list[str]           # was das aufrufende Konto ändern darf
    catalog: list[PermissionInfo]
    grants: dict[str, list[str]]        # role -> [keys]
    limits: dict[str, TokenLimits]      # role -> Grenzen
    new_in_code: list[str]              # beim letzten Start neu hinzugekommen
    orphans: list[str]                  # DB-Schlüssel ohne Katalog-Eintrag
    admin_token_max_days: int


class MatrixUpdate(BaseModel):
    role: str = Field(..., min_length=1, max_length=40)
    key: str = Field(..., min_length=1, max_length=80)
    granted: bool


class MatrixUpdateResult(BaseModel):
    role: str
    key: str
    granted: bool
    affected_users: int
    affected_active_tokens: int
    changed_at: datetime


class LimitUpdate(BaseModel):
    role: str = Field(..., min_length=1, max_length=40)
    key: Literal["token_max_days", "token_max_active"]
    value: int = Field(..., ge=0, le=3650)


class UserPermissionItem(BaseModel):
    key: str
    group: str
    label: str
    role_default: bool
    override: bool | None
    effective: bool
    available: bool
    grantable: bool
    locked: bool
    # In der Gruppe des Kontos gesperrt (ADR 0010): lässt sich nicht gewähren.
    group_denied: bool = False


class UserPermissionsOut(BaseModel):
    user_id: int
    role: str
    items: list[UserPermissionItem]


class UserPermissionUpdate(BaseModel):
    key: str = Field(..., min_length=1, max_length=80)
    granted: bool | None  # None = zurück auf die Rolle


# --- Standard- und Expertenmodus ----------------------


class UiItemInfo(BaseModel):
    key: str
    label: str
    hint: str
    requires: str
    requires_label: str
    # Vorgabe aus dem Code (``UiItem.standard``).
    default_standard: bool
    # Instanz-Schalter des zugehörigen Rechts an?
    available: bool


class UiConfigOut(BaseModel):
    default_mode: Literal["standard", "expert"]
    standard_items: list[str]
    items: list[UiItemInfo]
    defaults: list[str]


class UiConfigIn(BaseModel):
    default_mode: Literal["standard", "expert"]
    # Unbekannte Schlüssel lehnt ``permissions.set_ui_config`` mit 422 ab.
    standard_items: list[str] = Field(default_factory=list, max_length=100)
