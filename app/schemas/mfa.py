"""Schemata der Zwei-Faktor-Anmeldung.

Das TOTP-Secret steht nur in ``MfaSetupOut`` — genau einmal, bei der
Einrichtung. Wiederherstellungscodes nur in ``MfaRecoveryCodesOut``, direkt
nach dem Erzeugen.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class MfaStatusOut(BaseModel):
    """``GET /api/v1/me/2fa`` — ohne Secret, ohne Codes."""

    enabled: bool
    # Einrichtung angefangen, aber noch nicht mit einem Code bestätigt.
    pending: bool = False
    confirmed_at: datetime | None = None
    recovery_left: int = 0
    policy: Literal["off", "optional", "required"]
    # 2FA ist für dieses Konto Pflicht (Richtlinie oder Pflicht je Konto).
    required_for_me: bool = False
    # Darf dieses Konto 2FA einrichten (Admin und Richtlinie nicht ``off``,
    # oder Admin mit dem Recht „Updates“)?
    available: bool = False
    # Admin mit dem Recht „Updates“: 2FA ist für Updates Pflicht, auch bei ``off``.
    update_right: bool = False
    has_password: bool = False
    # Bis wann diese Sitzung den Admin-Bereich ohne neue Abfrage betritt.
    verified_until: datetime | None = None
    locked_until: datetime | None = None


class MfaSetupIn(BaseModel):
    """Einrichtung beginnen; Passwort nur, wenn das Konto eines hat."""

    password: str | None = Field(default=None, max_length=200)


class MfaSetupOut(BaseModel):
    otpauth_uri: str
    # Schlüssel zum Abtippen, in Vierergruppen.
    secret: str
    # QR-Code als ``data:image/png;base64,…``.
    qr: str


class MfaCodeIn(BaseModel):
    code: str = Field(..., min_length=1, max_length=20)


class MfaVerifyIn(BaseModel):
    """Entweder ``code`` (Authenticator-App) oder ``recovery_code``."""

    code: str | None = Field(default=None, max_length=20)
    recovery_code: str | None = Field(default=None, max_length=40)


class MfaRecoveryCodesOut(BaseModel):
    recovery_codes: list[str]
    confirmed_at: datetime | None = None


class MfaVerifyOut(BaseModel):
    valid_until: datetime | None
    recovery_left: int
