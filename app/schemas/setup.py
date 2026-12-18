"""Setup-Wizard-Schemata."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from .user import Role


class SetupAdminIn(BaseModel):
    """Schritt 2: ersten Admin-Account anlegen (siehe ADR 0002)."""

    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    email: EmailStr
    password: str = Field(..., min_length=10, max_length=200)


class SetupMailIn(BaseModel):
    """Schritt 3: SMTP konfigurieren + Test-Mail-Empfänger.

    Benutzer und Passwort sind optional, aber nur gemeinsam: Ein Relay im
    eigenen Netz nimmt ohne Anmeldung an. ``security`` ersetzt das frühere
    ``starttls``; wer nur ``starttls`` schickt, bekommt die alte Bedeutung
    (true → STARTTLS, false → SSL/TLS).
    """

    host: str = Field(..., min_length=1, max_length=200)
    port: int = Field(default=587, ge=1, le=65535)
    user: str = Field(default="", max_length=200)
    password: str = Field(default="", max_length=200)
    from_addr: EmailStr
    security: Literal["starttls", "ssl", "none"] | None = None
    starttls: bool = True
    test_to: EmailStr  # Wohin die Test-Mail gehen soll

    @field_validator("user")
    @classmethod
    def _strip_user(cls, v: str) -> str:
        return v.strip()

    @model_validator(mode="after")
    def _normalize(self) -> "SetupMailIn":
        if bool(self.user) != bool(self.password):
            raise ValueError(
                "Benutzer und Passwort bitte entweder beide ausfüllen "
                "oder beide leer lassen (Versand ohne Anmeldung)."
            )
        if self.security is None:
            self.security = "starttls" if self.starttls else "ssl"
        self.starttls = self.security == "starttls"
        return self


class SetupBrandingIn(BaseModel):
    """Schritt 5: App-Branding + Subdomain-Konfiguration."""

    share_host: str = Field(..., min_length=3, max_length=200)
    pages_host: str = Field(..., min_length=3, max_length=200)
    app_name: str = Field(..., min_length=1, max_length=80)
    theme_color: str = Field(default="#0d6efd")
    # Ausdrücklich bestätigt, dass ``share_host`` nicht der Host ist, unter
    # dem der Wizard gerade läuft (Aufruf per IP, DNS noch nicht umgestellt).
    confirm_host_mismatch: bool = False

    @field_validator("theme_color")
    @classmethod
    def _hex(cls, v: str) -> str:
        import re

        if not re.match(r"^#[0-9a-fA-F]{6}$", v):
            raise ValueError("theme_color muss als #RRGGBB übergeben werden.")
        return v


class SetupStatusOut(BaseModel):
    """Aktueller Wizard-Status für Stepper-UI."""

    current_step: int
    setup_complete: bool
    has_admin: bool
    has_mail: bool
    has_branding: bool


class MailTestResult(BaseModel):
    sent: bool
    error: str | None = None
