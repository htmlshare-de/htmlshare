"""Pydantic-Schemata für Wartungs-Banner und Wartungs-Mail-Broadcast."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator


class MaintenanceBannerIn(BaseModel):
    """Admin-Update für den globalen In-App-Banner.

    Leerer ``text`` deaktiviert den Banner (auch wenn Start/End gesetzt sind).
    Bei nicht-leerem Text müssen Start- und End-Zeit gesetzt sein und
    ``start_at < end_at`` gelten.
    """

    text: str = Field(default="", max_length=500)
    start_at: datetime | None = None
    end_at: datetime | None = None

    @model_validator(mode="after")
    def _check_window(self) -> "MaintenanceBannerIn":
        if self.text.strip():
            if self.start_at is None or self.end_at is None:
                raise ValueError(
                    "Bei nicht-leerem Text sind Start- und End-Zeit Pflicht."
                )
            if self.start_at >= self.end_at:
                raise ValueError("Start muss vor Ende liegen.")
        return self


class MaintenanceBannerOut(BaseModel):
    """Aktueller Banner-State + serverberechnetes Aktiv-Flag."""

    text: str
    start_at: datetime | None
    end_at: datetime | None
    active_now: bool


class MaintenanceBroadcastIn(BaseModel):
    """Eingabe für Vorschau, Test-Versand und Broadcast.

    Empfängerwahl ist fest: alle aktiven, nicht-pending, nicht-gelöschten,
    nicht-System-User. Kein freier Mail-Body — Template wird serverseitig
    aus diesen Feldern gerendert.
    """

    subject: str = Field(min_length=3, max_length=120)
    window_start: datetime
    window_end: datetime
    note: str | None = Field(default=None, max_length=2000)
    # Gruppen (ADR 0010): leer = eigene Gruppe; ``all`` oder eine ID nur mit
    # dem Recht ``system.groups``.
    group: str | None = Field(default=None, max_length=20)

    @model_validator(mode="after")
    def _check_window(self) -> "MaintenanceBroadcastIn":
        if self.window_start >= self.window_end:
            raise ValueError("Wartungs-Start muss vor dem Ende liegen.")
        return self


class MaintenanceBroadcastPreview(BaseModel):
    """Vorschau der gerenderten Mail + Empfängerzahl."""

    subject: str
    html: str
    text: str
    recipient_count: int
    # Wie viele Mails heute noch gehen; ``None`` = keine Grenze.
    remaining_today: int | None = None


class MaintenanceBroadcastResult(BaseModel):
    """Antwort von ``/broadcast/send`` — Versand läuft danach im Background."""

    accepted: bool
    recipient_count: int
    estimated_seconds: int


class MaintenanceBroadcastStatus(BaseModel):
    """Status des letzten Broadcasts — für die UI-Anzeige nach Reload."""

    last: dict[str, Any] | None


class ChangelogBroadcastIn(BaseModel):
    """Eingabe für Vorschau, Test-Versand und Broadcast einer Update-Info.

    Kein Wartungsfenster — die Mail beschreibt neue Funktionen seit dem
    letzten Update (Changelog). ``body`` ist der freie Changelog-Text; jede
    nicht-leere Zeile wird in der Mail als Aufzählungspunkt gerendert.
    Empfängerwahl ist identisch zum Wartungs-Broadcast.
    """

    subject: str = Field(min_length=3, max_length=120)
    body: str = Field(default="", max_length=4000)
    # Gruppen (ADR 0010): wie beim Wartungs-Broadcast.
    group: str | None = Field(default=None, max_length=20)
    # Gestaltete Vorlage: Kennung
    # wie ``0.36.0-ki-assistent``. Mit Vorlage entfällt ``body``.
    template: str | None = Field(
        default=None, max_length=60, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+-[a-z0-9-]{1,40}$"
    )

    @model_validator(mode="after")
    def _check_body(self) -> "ChangelogBroadcastIn":
        if self.template is None and len(self.body.strip()) < 3:
            raise ValueError("Ohne Vorlage braucht die Update-Info mindestens 3 Zeichen Text.")
        return self


class ChangelogTemplateOut(BaseModel):
    """Eine wählbare Vorlage für die Update-Info."""

    id: str
    titel: str
    betreff: str


class ChangelogBroadcastPreview(BaseModel):
    """Vorschau der gerenderten Update-Info-Mail + Empfängerzahl."""

    subject: str
    html: str
    text: str
    recipient_count: int
    # Wie viele Mails heute noch gehen; ``None`` = keine Grenze.
    remaining_today: int | None = None


class ChangelogBroadcastResult(BaseModel):
    """Antwort von ``/changelog/send`` — Versand läuft danach im Background."""

    accepted: bool
    recipient_count: int
    estimated_seconds: int


class ChangelogBroadcastStatus(BaseModel):
    """Status des letzten Changelog-Versands — für die UI-Anzeige nach Reload."""

    last: dict[str, Any] | None


class PreviewAdminStatus(BaseModel):
    """Stand der automatischen Vorschaubilder für die Wartungsseite."""

    enabled: bool
    renderer_ok: bool
    pending: int
    ready: int
    failed: int


class PreviewRebuildResult(BaseModel):
    """Antwort von ``/maintenance/previews/rebuild``."""

    queued: int
