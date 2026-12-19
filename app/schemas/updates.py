"""Schemata für Updates aus dem Admin-Bereich.

Der Release-Text (``notes``) kommt vom Host-Dienst und ist Markdown aus dem
CHANGELOG des Tags. Die Oberfläche zeigt ihn nur als Text (``x-text``), nie
als HTML.
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class UpdateCreateIn(BaseModel):
    """``POST /api/v1/admin/updates``.

    ``at`` ist Ortszeit (``APP_TIMEZONE``, Standard Europe/Berlin), z. B.
    ``2026-11-08T02:00`` aus einem ``datetime-local``-Feld. Ein Wert mit
    Zeitzone wird ebenfalls angenommen. ``code`` ist der sechsstellige Code
    aus der Authenticator-App; Wiederherstellungscodes gelten hier nicht
    (``recovery_code`` wird nur angenommen, um das klar abzulehnen).
    """

    target: str = Field(..., min_length=1, max_length=40)
    when: Literal["now", "at"] = "now"
    at: str | None = Field(default=None, max_length=40)
    banner: bool = True
    code: str | None = Field(default=None, max_length=20)
    recovery_code: str | None = Field(default=None, max_length=40)


class UpdateTargetOut(BaseModel):
    """Eine mögliche Zielversion aus ``releases.json``."""

    tag: str
    version: str
    date: str | None = None
    prerelease: bool = False
    min_from: str | None = None
    allowed: bool = False
    blocked_reason: str | None = None
    # Aus ``blocked_reason = "step_required:v0.7.0"``: erst diese Version.
    step_required: str | None = None
    notes: str = ""


class UpdateOut(BaseModel):
    """Ein Auftrag (Zeile ``app_updates``)."""

    uuid: str
    request_id: str
    kind: Literal["manual", "plan", "auto"]
    target_version: str
    from_version: str | None = None
    # Name des Auslösers; ``None`` bei nächtlichen Läufen oder gelöschtem Konto.
    requested_by: str | None = None
    requested_at: datetime
    scheduled_for: datetime | None = None
    status: str
    host_state: str | None = None
    host_step: str | None = None
    host_message: str | None = None
    backup_path: str | None = None
    finished_at: datetime | None = None
    cancellable: bool = False
    # Nur in ``GET /{uuid}``, solange ``status.json`` zu diesem Auftrag gehört.
    log_tail: str | None = None


class AutoUpdateIn(BaseModel):
    """``PUT /api/v1/admin/updates/auto`` — Zeitplan für automatische Updates.

    ``days``: 0 = Montag … 6 = Sonntag. ``time``: Ortszeit ``HH:MM``.
    ``scope``: ``patch`` = nur Fehlerbehebungen (gleiche erste und zweite
    Zahl), ``all`` = alle erlaubten Versionen. Geprüft wird in
    ``services/updates.validate_auto``, damit die Meldungen deutsch sind.
    """

    enabled: bool = False
    days: list[int] = Field(default_factory=list, max_length=7)
    time: str = Field(default="", max_length=5)
    scope: str = Field(default="patch", max_length=10)
    min_age_days: int = 2
    code: str | None = Field(default=None, max_length=20)
    recovery_code: str | None = Field(default=None, max_length=40)


class AutoSkippedOut(BaseModel):
    tag: str
    status: str
    at: datetime | None = None


class AutoUpdateOut(BaseModel):
    """Block ``auto`` in der Übersicht."""

    enabled: bool = False
    days: list[int] = []
    time: str = "16:00"
    scope: str = "patch"
    min_age_days: int = 2
    # Update-Dienst eingerichtet?
    available: bool = False
    next_slot: datetime | None = None
    next_target: str | None = None
    # Warum beim nächsten Termin nichts käme: disabled, updater_missing,
    # nothing, maturing (dann ``mature_at``), current_unknown.
    waiting: str | None = None
    mature_at: datetime | None = None
    skipped: list[AutoSkippedOut] = []


class UpdatesOverviewOut(BaseModel):
    """``GET /api/v1/admin/updates``."""

    running_version: str
    commit: str
    # Gibt es den Update-Dienst (Queue-Verzeichnis und releases.json)?
    updater: bool = False
    instance: str | None = None
    channel: str | None = None
    pinned: str | None = None
    current: str | None = None
    generated_at: datetime | None = None
    age_minutes: int | None = None
    targets: list[UpdateTargetOut] = []
    active: UpdateOut | None = None
    history: list[UpdateOut] = []
    # Darf der aufrufende Admin Updates starten (Recht + bestätigte 2FA)?
    can_update: bool = False
    has_update_right: bool = False
    mfa_ready: bool = False
    # Liegt schon ein Auftrag im Queue-Verzeichnis, den der Host noch nicht
    # übernommen hat?
    request_pending: bool = False
    auto: AutoUpdateOut | None = None
