"""Schemata rund um Login, Passwort und Token-Einlösung."""
from __future__ import annotations

from pydantic import BaseModel, EmailStr, Field


class LoginIn(BaseModel):
    """Login per Email + Passwort (siehe docs/adr/0002-email-as-username.md)."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=200)


class PasswordChangeIn(BaseModel):
    current_password: str = Field(..., min_length=1)
    new_password: str = Field(..., min_length=10, max_length=200)


class PasswordSetIn(BaseModel):
    """Verwendet von Invite- und Reset-Flows."""

    password: str = Field(..., min_length=10, max_length=200)


class IservLinkConfirmIn(BaseModel):
    """Bestätigung der Verknüpfung per bisherigem Passwort (ADR 0003).

    Kein E-Mail-Feld: Welches Konto gemeint ist, steht im verschlüsselten
    ``iserv_pending_link``-Cookie und nicht im Request — sonst könnte man
    die Bestätigung auf ein fremdes Konto umlenken.
    """

    password: str = Field(..., min_length=1, max_length=200)
