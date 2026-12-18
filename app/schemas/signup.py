"""Schemata für Einladungscodes (ADR 0006)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class SignupInviteIn(BaseModel):
    kind: Literal["batch", "pool"]
    label: str = Field(..., min_length=1, max_length=120)
    # Stapel: Zahl der Codes. Kontingent-Code: Zahl der Registrierungen.
    count: int = Field(..., ge=1, le=200)
    storage_mb: int | None = Field(default=None, ge=1, le=10000)
    expires_at: datetime | None = None
    # Konten aus dieser Einladung gelten bis einschließlich diesem Tag.
    # Leer = unbefristet.
    account_valid_until: date | None = None
    # Gruppen (ADR 0010): Gruppe, in der die Konten landen. Leer = Gruppe
    # des Handelnden. ``new_group_name`` legt die Gruppe gleich mit an; beides
    # nur mit dem Recht ``system.groups``.
    group_id: int | None = None
    new_group_name: str | None = Field(default=None, min_length=1, max_length=80)


class SignupCodeOut(BaseModel):
    id: int
    prefix: str
    max_uses: int
    used_count: int
    status: str
    # Nur für den Admin: Klartext-Link zum Einlösen (aus ``token_enc``).
    url: str | None = None


class SignupAccountOut(BaseModel):
    id: int
    display_name: str
    has_credentials: bool
    is_active: bool
    valid_until: date | None = None
    expired_at: datetime | None = None
    created_at: datetime


class SignupInviteOut(BaseModel):
    id: int
    kind: str
    label: str
    storage_mb: int
    expires_at: datetime | None
    account_valid_until: date | None = None
    created_at: datetime
    revoked_at: datetime | None
    status: str
    used: int
    capacity: int
    group_id: int | None = None
    group_name: str | None = None


class SignupInviteDetail(SignupInviteOut):
    codes: list[SignupCodeOut]
    accounts: list[SignupAccountOut]


class LandingCandidateOut(BaseModel):
    share_id: int
    label: str


class CredentialsIn(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=10, max_length=200)
    password_repeat: str = Field(..., min_length=1, max_length=200)
