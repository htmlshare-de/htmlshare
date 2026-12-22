"""Page-Schemata (CRUD, Versionen, Stats, Embed).

Seit Migration 0011 (Multi-Share) trägt die Page selbst keine
Sharing-Felder mehr — ``is_public``, ``password``, ``expires_at``,
``slug``/``custom_slug`` wandern auf ``PageShare``. Diese Schemas
beschreiben nur noch den Inhalt der Page (Titel, Ordner, Tags, Cover).
"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .tag import TagOut


class PageOut(BaseModel):
    """Listenelement im Dashboard. ``share_count`` und ``primary_*``
    sind vom Router berechnete Hilfsfelder für Quick-Actions (Link
    kopieren, „erste" Vorschau-URL).
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    folder_id: int | None = None
    active_version: int
    downloads: int
    storage_bytes: int
    has_cover: bool = False  # True wenn cover_filename gesetzt; UI laedt /api/v1/pages/{id}/cover
    # Automatisches Vorschaubild: bei 'ready' lädt die UI
    # /api/v1/pages/{id}/preview?v=<preview_updated_at>.
    preview_state: Literal["pending", "ready", "failed"] = "pending"
    preview_updated_at: datetime | None = None
    deleted_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    tags: list[TagOut] = Field(default_factory=list)
    # Vorlage aus „Mein Wissen“ (ADR 0015): ohne Freigabe, Änderungen nur dort.
    is_template: bool = False
    # Art der Seite; bei 'scorm' Zahl der Lerneinheiten der aktiven Version.
    kind: Literal["html", "scorm", "video", "youtube"] = "html"
    sco_count: int | None = None
    # Nur bei 'video' (services/video.py): Adresse für ``<video src>`` aus der
    # ältesten öffentlichen Freigabe ohne Passwort; ``embed_state`` sagt, warum
    # es keine gibt (``private`` = keine öffentliche Freigabe, ``password``).
    # Bei 'youtube' dieselben Felder, aber für ein ``<iframe>`` der Abspielseite.
    embed_url: str | None = None
    embed_state: Literal["ok", "private", "password"] | None = None
    # Nur bei 'youtube' (services/youtube.py): Angaben der aktiven Version —
    # video_id, start_s, end_s, title, channel, license, mode.
    youtube: dict | None = None
    # Name der Partner-App, aus der die Seite kam (ADR 0008, Kennzeichen G4).
    partner_app_name: str | None = None
    # Reparierbare Links auf eigene Kopien.
    relink_pending: int = 0
    # „Als PDF speichern“-Knopf für Schüler:innen.
    pdf_enabled: bool = False

    # --- Aggregierte Sharing-Info -----------------------------------------
    share_count: int = 0
    public_share_count: int = 0
    # Slug der „ersten" (ältesten lebenden) public Share — Bequemlichkeit
    # fürs Dashboard-„Link kopieren". NULL, wenn keine public Share existiert.
    primary_share_slug: str | None = None
    primary_share_id: int | None = None

    # --- Datenschutz-Check der aktiven Version (services/privacy_check.py) ---
    # NULL, wenn der Check aus ist oder noch kein Bericht vorliegt.
    privacy_level: Literal["ok", "warn", "alert", "error"] | None = None
    privacy_hosts: list[str] | None = None
    # Inhalts-Signale (teacher | teacher_maybe | submission | name).
    # Leer bei Berichten vor Analyse-Version 3.
    privacy_signals: list[str] | None = None


class EmbeddedVideoOut(BaseModel):
    """Ein eigenes Video, das eine Auswahl einbettet (``POST /pages/embedded-videos``)."""

    id: int
    title: str
    size_bytes: int


class PreviewStatusOut(BaseModel):
    """Zustand des Vorschaubilds — fürs Nachfragen des Dashboards nach einem Upload."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    preview_state: Literal["pending", "ready", "failed"]
    preview_updated_at: datetime | None = None


class PageCreate(BaseModel):
    """Wird aus multipart-form parsed; Datei kommt als ``UploadFile``."""

    title: str = Field(..., min_length=1, max_length=200)
    folder_id: int | None = None


class PageUpdate(BaseModel):
    """Partial-Update der Page-Stammdaten. Sharing wandert auf PageShare."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    folder_id: int | None = None
    # „Als PDF speichern“ auf der Seite zeigen.
    pdf_enabled: bool | None = None


class PrivacyHostOut(BaseModel):
    host: str
    category: Literal["tracker", "fonts", "video", "cdn", "other"] | None = None
    count: int = 0
    sample: str = ""
    # True: nur als Adresse in einem Skript erwähnt, wird evtl. abgerufen.
    in_js: bool = False


class PrivacyBlobOut(BaseModel):
    file: str
    kb: int


class PrivacyMissingOut(BaseModel):
    ref: str
    file: str
    # None | "leading_slash" | "case"
    hint: str | None = None


class PrivacyStorageOut(BaseModel):
    # Speicher-API, die ein Skript der Seite verwendet (ADR 0005: gemeinsamer
    # Speicher aller Seiten einer Instanz).
    api: Literal["localStorage", "sessionStorage", "indexedDB", "cookie"]
    file: str
    count: int = 0


class PrivacyContentOut(BaseModel):
    # Inhalts-Signal mit dem Begriff aus der Liste in privacy_check.py —
    # nie der umgebende Seitentext.
    signal: Literal["teacher", "teacher_maybe", "submission", "name"]
    weight: Literal["strong", "title", "weak"] | None = None
    term: str
    file: str
    count: int = 0


class PrivacyReportOut(BaseModel):
    """Bericht des Datenschutz-Checks für eine Version. Informiert, blockiert nie."""

    v: int
    level: Literal["ok", "warn", "alert", "error"]
    hosts: list[PrivacyHostOut] = Field(default_factory=list)
    hosts_total: int = 0
    # Adressen mit http:// — der Browser blockiert sie (kein https).
    http_blocked: list[PrivacyHostOut] = Field(default_factory=list)
    blobs: list[PrivacyBlobOut] = Field(default_factory=list)
    missing: list[PrivacyMissingOut] = Field(default_factory=list)
    missing_total: int = 0
    # Fehlt in Berichten v1 — dann leer.
    storage: list[PrivacyStorageOut] = Field(default_factory=list)
    storage_total: int = 0
    # Fehlen in Berichten v1/v2 — dann leer.
    signals: list[Literal["teacher", "teacher_maybe", "submission", "name"]] = Field(
        default_factory=list
    )
    content: list[PrivacyContentOut] = Field(default_factory=list)
    content_total: int = 0
    truncated: bool = False


class PageVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    version: int
    entry_file: str
    size_bytes: int
    note: str | None = None
    source: str | None = None
    created_at: datetime
    # Ampel des Datenschutz-Checks; NULL = Check aus oder kein Bericht.
    privacy_level: Literal["ok", "warn", "alert", "error"] | None = None
    # Voller Bericht — nur in der Antwort auf einen Upload.
    privacy: PrivacyReportOut | None = None


class RollbackIn(BaseModel):
    version: int = Field(..., ge=1)


class EmbedOut(BaseModel):
    url: str
    snippet: str


class StatsPoint(BaseModel):
    date: str
    count: int


class StatsOut(BaseModel):
    total: int
    days: int
    series: list[StatsPoint]
