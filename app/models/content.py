"""HTMLShare-spezifische Inhalts-Modelle (Pages, Folders, Tags, Shares, GitHub, Access-Log)."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class Folder(Base):
    """Ordnerbaum pro User. Reiner Container — Freigabe(n) modelliert ``FolderShare``.

    Seit Migration 0011 trägt der Folder selbst keine Sharing-Felder mehr.
    Public-Auslieferung läuft ausschließlich über ``folder_shares``.
    """

    __tablename__ = "folders"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("folders.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Page(Base):
    """Geteilte Seite. Freigabe(n) modelliert ``PageShare``.

    Seit Migration 0011 trägt die Page selbst keine Sharing-Felder mehr.
    Public-Auslieferung läuft ausschließlich über ``page_shares``.
    """

    __tablename__ = "pages"
    __table_args__ = (
        CheckConstraint(
            "preview_state IN ('pending','ready','failed')", name="preview_state"
        ),
        CheckConstraint("kind IN ('html','scorm','video','youtube')", name="kind"),
        Index("ix_pages_templates", "user_id", postgresql_where=text("is_template")),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    folder_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("folders.id", ondelete="SET NULL"), nullable=True
    )
    # Interne UUID für Filesystem-Pfade (unabhängig vom Slug; überlebt Slug-Umbenennen)
    uuid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    active_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    entry_file: Mapped[str] = mapped_column(String, nullable=False, default="index.html")
    # Art der Seite: 'html' (Datei/Bündel), 'scorm' (SCORM-Paket mit
    # Abspielseite, services/scorm.py; seit Migration 0025) oder 'video'
    # (eine ``video.mp4``, services/video.py; seit Migration 0047) oder
    # 'youtube' (``youtube.json`` mit Abspielseite, services/youtube.py; seit
    # Migration 0057).
    kind: Mapped[str] = mapped_column(
        String, nullable=False, default="html", server_default="html"
    )
    downloads: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    storage_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    # Optionales Cover-Bild für das Dashboard-Thumbnail. Pfad relativ zu
    # uploads/<uuid>/, also z.B. "_cover.png" oder "v1/foto.jpg".
    cover_filename: Mapped[str | None] = mapped_column(String, nullable=True)
    # Automatisches Vorschaubild (uploads/<uuid>/_preview.webp), erzeugt von
    # services/previews.py. Jede neue aktive Version setzt 'pending'
    # (Migration 0017; der Standard 'pending' reiht auch neue Seiten ein).
    preview_state: Mapped[str] = mapped_column(
        String, nullable=False, default="pending", server_default="pending"
    )
    preview_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preview_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    preview_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    # „Als PDF speichern“ für Schüler:innen.
    # Die Lehrkraft schaltet den Knopf je Seite ein; Vorgabe aus. Gilt für
    # alle Freigaben der Seite, auch innerhalb einer Ordner-Freigabe.
    pdf_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Angelegt über eine Partner-App (ADR 0008, Migration 0033). Nur solche
    # Seiten darf dieser Partner später aktualisieren.
    partner_app_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("partner_apps.id", ondelete="SET NULL"), nullable=True
    )
    # Herkunft aus einem Paket (Postkorb/Import, Migration 0034): alte Slugs
    # beim Absender und Quell-Hosts. NULL = keine Herkunft. ``relink_pending``
    # zählt die Links, die „Links reparieren“ umbiegen würde (services/relink.py).
    origin_slugs: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    origin_hosts: Mapped[list | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    relink_pending: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Vorlage aus „Mein Wissen“ (ADR 0015, Migration 0058): ohne Freigabe,
    # nicht in Listen, neue Versionen über API/MCP nur über den Wissensspeicher.
    is_template: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PageShare(Base):
    """Eine konkrete öffentliche/private URL auf eine Page.

    Pro Page sind 0..N Shares möglich (App-Layer-Limit 20). Jede Share
    trägt ihren eigenen Slug, Namen, Sichtbarkeitsstatus, Passwort und
    Ablaufdatum. Die URL-Auflösung in ``public_pages`` arbeitet
    ausschließlich auf dieser Tabelle.
    """

    __tablename__ = "page_shares"
    __table_args__ = (
        CheckConstraint("length(name) > 0", name="ck_page_shares_name_nonempty"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    page_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="CASCADE"), nullable=False
    )
    # Denormalisiert: gleicher Wert wie pages.user_id. Spart Joins in den
    # Sidebar-/Übersichts-Queries (visibility.get_*).
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    slug: Mapped[str] = mapped_column(String, nullable=False)
    custom_slug: Mapped[str | None] = mapped_column(String, nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Eingaben der Schüler:innen speichern: off | resume | collect
    # (services/responses.py). Constraint: ck_page_shares_responses_mode.
    responses_mode: Mapped[str] = mapped_column(
        String, nullable=False, default="off", server_default="off"
    )
    # Ablauf, zu dem zuletzt eine Erinnerungsmail ging (services/reminders.py,
    # Migration 0022). Weicht er von ``expires_at`` ab, wird erneut erinnert.
    reminder_sent_for: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Von der Administration gesperrt (Migration 0044). Kürzel und ``custom_slug`` bleiben
    # belegt und unverändert; die Adresse zeigt eine Hinweisseite.
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    blocked_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    block_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ShareResponse(Base):
    """Gespeicherter Stand einer Schülerin / eines Schülers zu einer Freigabe.

    Es gibt kein Konto: Wer den ``code`` kennt, liest und schreibt den Stand.
    ``state`` ist ein JSON-Objekt, dessen Form das eingefügte Skript
    (``static/js/htmlshare-data.js``) festlegt.
    """

    __tablename__ = "share_responses"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    share_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("page_shares.id", ondelete="CASCADE"), nullable=False
    )
    code: Mapped[str] = mapped_column(String, nullable=False)
    state: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    page_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FolderShare(Base):
    """Eine konkrete öffentliche/private URL auf einen Folder. Analog zu ``PageShare``."""

    __tablename__ = "folder_shares"
    __table_args__ = (
        CheckConstraint("length(name) > 0", name="ck_folder_shares_name_nonempty"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    folder_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("folders.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    slug: Mapped[str] = mapped_column(String, nullable=False)
    custom_slug: Mapped[str | None] = mapped_column(String, nullable=True)
    is_public: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Siehe PageShare.reminder_sent_for (Migration 0022).
    reminder_sent_for: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Von der Administration gesperrt (Migration 0044). Kürzel und ``custom_slug`` bleiben
    # belegt und unverändert; die Adresse zeigt eine Hinweisseite.
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    blocked_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    block_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PageVersion(Base):
    """Versionshistorie pro Page. Dateipfad: ``uploads/<uuid>/v<version>/<entry_file>``."""

    __tablename__ = "page_versions"
    __table_args__ = (
        CheckConstraint(
            "source IN ('upload','rollback','github','import','transfer','mcp','partner','relink')",
            name="source",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    page_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    entry_file: Mapped[str] = mapped_column(String, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    note: Mapped[str | None] = mapped_column(String, nullable=True)
    source: Mapped[str | None] = mapped_column(String, nullable=True)
    # Datenschutz-Check (services/privacy_check.py), seit Migration 0021.
    # NULL = noch nicht berechnet oder Check aus; wird beim Lesen nachgeholt.
    privacy_report: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Ausgewertetes imsmanifest.xml (services/scorm.parse_manifest), nur bei
    # Seiten der Art 'scorm'. Seit Migration 0025.
    scorm: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    # Ausgewertete youtube.json (services/youtube.parse_meta), nur bei Seiten
    # der Art 'youtube'. Seit Migration 0057.
    youtube: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ScormAttempt(Base):
    """SCORM-Datensatz eines Codes für eine Lerneinheit (SCO).

    Die Code-Zeile (``share_responses``) bleibt die Identität; je Einheit
    liegt hier der vollständige ``cmi``-Datensatz plus verdichtete Felder
    für die Übersicht der Lehrkraft. Seit Migration 0025.
    """

    __tablename__ = "scorm_attempts"
    __table_args__ = (
        UniqueConstraint("response_id", "sco_key", name="uq_scorm_attempts_response_sco"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    response_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("share_responses.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sco_key: Mapped[str] = mapped_column(String(100), nullable=False)
    page_version: Mapped[int] = mapped_column(Integer, nullable=False)
    cmi: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    completion: Mapped[str | None] = mapped_column(String(20), nullable=True)
    success: Mapped[str | None] = mapped_column(String(10), nullable=True)
    score_scaled: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_raw: Mapped[float | None] = mapped_column(Float, nullable=True)
    score_max: Mapped[float | None] = mapped_column(Float, nullable=True)
    total_time_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Tag(Base):
    """User-skalierte Tags fürs Dashboard."""

    __tablename__ = "tags"
    __table_args__ = (
        CheckConstraint("color ~ '^#[0-9a-fA-F]{6}$'", name="color_hex"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    color: Mapped[str] = mapped_column(String, nullable=False, default="#0d6efd")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PageTag(Base):
    """n:m-Verknüpfung Page<->Tag."""

    __tablename__ = "page_tags"

    page_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="CASCADE"), primary_key=True
    )
    tag_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True
    )


class GithubLink(Base):
    """GitHub-Anbindung pro Page. Token AES-GCM-verschlüsselt."""

    __tablename__ = "github_links"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    page_id: Mapped[int] = mapped_column(
        BigInteger,
        ForeignKey("pages.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    repo: Mapped[str] = mapped_column(String, nullable=False)
    branch: Mapped[str] = mapped_column(String, nullable=False, default="main")
    file_path: Mapped[str] = mapped_column(String, nullable=False, default="index.html")
    gh_token_enc: Mapped[str | None] = mapped_column(String, nullable=True)
    webhook_secret: Mapped[str] = mapped_column(String, nullable=False)
    auto_sync: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_synced_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # X-GitHub-Delivery der letzten Verarbeitung — verhindert Webhook-Replay.
    last_event_id: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AccessLog(Base):
    """Page-Zugriffe für die Stats-Zeitreihen. IP nur als SHA-256-Hash.

    ``share_id`` ist optional gesetzt: Public-Aufrufe über eine konkrete
    Share tragen die Share-ID, Owner-Vorschau-Aufrufe lassen das Feld NULL
    (zählen nicht in die öffentliche Statistik).
    """

    __tablename__ = "access_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    page_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="CASCADE"), nullable=False
    )
    share_id: Mapped[int | None] = mapped_column(
        BigInteger,
        ForeignKey("page_shares.id", ondelete="SET NULL"),
        nullable=True,
    )
    accessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ip_hash: Mapped[str | None] = mapped_column(String, nullable=True)


class TransferPackage(Base):
    """Schnappschuss einer Sendung an Kolleg:innen (``.htmlshare.zip``).

    Die Datei liegt unter ``uploads/_transfers/<uuid>.htmlshare.zip`` und
    zählt gegen kein Kontingent — begrenzt wird sie über die Import-Limits
    und den Ablauf der ``Transfer``-Zeilen. Sobald keine Sendung mehr offen
    ist, räumt ``cleanup`` Datei und Zeile weg.
    """

    __tablename__ = "transfer_packages"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    uuid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, unique=True, default=uuid.uuid4
    )
    sender_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String, nullable=False)
    page_count: Mapped[int] = mapped_column(Integer, nullable=False)
    folder_count: Mapped[int] = mapped_column(Integer, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    unpacked_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


TRANSFER_STATUSES = ("pending", "accepted", "declined", "withdrawn", "expired")


class Transfer(Base):
    """Eine Sendung an genau eine:n Empfänger:in (Postkorb-Eintrag)."""

    __tablename__ = "transfers"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','accepted','declined','withdrawn','expired')", name="status"
        ),
        CheckConstraint("sender_id <> recipient_id", name="not_self"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    package_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("transfer_packages.id", ondelete="CASCADE"), nullable=False
    )
    sender_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    recipient_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Import-Zusammenfassung nach dem Annehmen (IDs der neuen Ordner/Seiten).
    result: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


BACKUP_STATUSES = ("pending", "running", "ready", "failed", "expired", "applied", "deleted")


class UserBackup(Base):
    """Sicherung eines ganzen Kontos.

    Die Datei liegt unter ``uploads/_backups/<uuid>.zip``; gegen das
    Kontingent zählt sie nur, wenn der Admin ``backups_count_toward_quota``
    einschaltet (``services.backups.counted_bytes``). ``kind='export'`` baut
    der Job ``backups_tick`` im Hintergrund; ``kind='import'`` ist eine
    hochgeladene Sicherung (``services.backup_import``: ``pending`` bis zum
    Einspielen, danach ``applied`` mit ``<uuid>.links.json``). Je Person
    und Art ist höchstens eine Zeile offen
    (``pending``/``running``), erzwungen durch ``uq_user_backups_one_open``.
    ``deleted`` heißt: von der Person gelöscht — die Zeile bleibt für das
    Tageslimit stehen, bis der Aufräumlauf sie entfernt.
    """

    __tablename__ = "user_backups"
    __table_args__ = (
        CheckConstraint("kind IN ('export','import')", name="kind"),
        CheckConstraint(
            "status IN ('pending','running','ready','failed','expired','applied','deleted')",
            name="status",
        ),
        CheckConstraint("trigger IN ('manual','scheduled','expiry')", name="trigger"),
        Index("ix_user_backups_user_created", "user_id", "created_at"),
        Index("ix_user_backups_status_created", "status", "created_at"),
        Index(
            "uq_user_backups_one_open",
            "user_id",
            "kind",
            unique=True,
            postgresql_where=text("status IN ('pending','running')"),
        ),
        Index(
            "uq_user_backups_download_token_hash",
            "download_token_hash",
            unique=True,
            postgresql_where=text("download_token_hash IS NOT NULL"),
        ),
        Index(
            "ix_user_backups_unfetched",
            "user_id",
            postgresql_where=text(
                "kind = 'export' AND status = 'ready' AND downloaded_at IS NULL"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    uuid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, unique=True, default=uuid.uuid4
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String, nullable=False, default="export")
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    trigger: Mapped[str] = mapped_column(String, nullable=False, default="manual")
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    folder_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    downloaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Download-Link aus der Mail „Sicherung bereit“ (Migration 0027): nur der
    # SHA-256-Hash, 24 Stunden gültig, nach dem ersten Download geleert.
    download_token_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    download_token_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Extras (Migration 0036): ältere Versionen, Eingaben der
    # Schüler:innen. Mit mindestens einem Extra wird Format-Version 2 geschrieben.
    include_versions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    include_responses: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )


LINK_IMAGE_MODES = ("auto", "screenshot", "site", "icon", "custom")
LINK_VARIANTS = ("shot", "site", "icon", "custom")


class LinkFolder(Base):
    """Ordnerbaum der Linksammlung, je Konto.

    Bewusst getrennt von ``folders``: Die Seiten-Ordner tragen Freigaben
    (``/f/``), Postkorb und Sammelaktionen — nichts davon soll die
    Linksammlung berühren.
    """

    __tablename__ = "link_folders"
    __table_args__ = (
        Index("ix_link_folders_user_parent", "user_id", "parent_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    parent_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("link_folders.id", ondelete="CASCADE"), nullable=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Link(Base):
    """Ein Eintrag der Linksammlung: Adresse einer beliebigen Webseite.

    Bilder liegen unter ``uploads/_links/<uuid>/<variante>.webp``
    (``services/links.py``); ``variants`` nennt, welche vorliegen. Angezeigt
    wird ``title``, sonst ``fetched_title``, sonst ``host`` — der Job
    (``services/link_previews.py``) schreibt nur ``fetched_title``.
    """

    __tablename__ = "links"
    __table_args__ = (
        CheckConstraint("url ~ '^https?://'", name="url_scheme"),
        CheckConstraint(
            "image_mode IN ('auto','screenshot','site','icon','custom')", name="image_mode"
        ),
        CheckConstraint(
            "preview_state IN ('pending','ready','failed')", name="preview_state"
        ),
        Index("ix_links_user_folder", "user_id", "folder_id"),
        Index(
            "ix_links_preview_pending",
            "updated_at",
            postgresql_where=text("preview_state = 'pending' AND deleted_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    uuid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, unique=True, default=uuid.uuid4
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    folder_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("link_folders.id", ondelete="CASCADE"), nullable=True
    )
    url: Mapped[str] = mapped_column(String(2000), nullable=False)
    host: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    fetched_title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    note: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    image_mode: Mapped[str] = mapped_column(
        String, nullable=False, default="auto", server_default="auto"
    )
    variants: Mapped[list] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    preview_state: Mapped[str] = mapped_column(
        String, nullable=False, default="pending", server_default="pending"
    )
    preview_attempts: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, default=0, server_default="0"
    )
    preview_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Adresse zeigt auf eine Freigabe dieser Instanz: Bild kommt aus der
    # Vorschau der Seite, der Renderer wird nicht bemüht.
    internal_page_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class KnowledgeEntry(Base):
    """Ein Eintrag in „Mein Wissen“ (ADR 0015, ``services/knowledge.py``).

    ``kind``: ``rule`` (Hausregel), ``topic`` (Wissen zu einer Seitenart),
    ``template`` (Vorlage; ``page_id`` zeigt auf die Vorlagenseite). Derselbe
    ``key`` bündelt Wissen und Vorlage zu einem Thema. ``active_version`` ist
    die gültige Fassung (``NULL``: noch nie bestätigt), ``pending_version`` ein
    offener Vorschlag (höchstens einer, ein neuer ersetzt ihn).
    """

    __tablename__ = "knowledge_entries"
    __table_args__ = (
        UniqueConstraint("user_id", "kind", "key", name="uq_knowledge_entries_user_kind_key"),
        CheckConstraint("kind IN ('rule','topic','template')", name="kind"),
        CheckConstraint("key ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name="key_format"),
        CheckConstraint("(kind = 'template') = (page_id IS NOT NULL)", name="template_page"),
        CheckConstraint(
            "active_version IS NOT NULL OR pending_version IS NOT NULL", name="has_version"
        ),
        Index("ix_knowledge_entries_user_kind", "user_id", "kind"),
        Index("ix_knowledge_entries_page", "page_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    uuid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, unique=True, default=uuid.uuid4
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String, nullable=False)
    key: Mapped[str] = mapped_column(String(60), nullable=False)
    page_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="CASCADE"), nullable=True
    )
    active_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pending_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class KnowledgeVersion(Base):
    """Eine Fassung eines Eintrags, mit Herkunft.

    ``origin_label`` ist eine Kopie des Token- bzw. OAuth-Client-Namens
    („Browser“ bei eigener Eingabe), damit die Herkunft lesbar bleibt, wenn das
    Token gelöscht wird. ``flag`` sagt, warum die Fassung ein Vorschlag wurde.
    Bei Vorlagen steht der Text in der Seite; ``page_version`` nennt die
    zugehörige Seitenversion.
    """

    __tablename__ = "knowledge_versions"
    __table_args__ = (
        UniqueConstraint("entry_id", "version", name="uq_knowledge_versions_entry_version"),
        CheckConstraint("source IN ('browser','mcp','api','import','backup')", name="source"),
        CheckConstraint(
            "flag IS NULL OR flag IN ('rule','external','script','network')", name="flag"
        ),
        CheckConstraint(
            "decision IS NULL OR decision IN ('accepted','rejected')", name="decision"
        ),
        Index("ix_knowledge_versions_token", "token_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    entry_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("knowledge_entries.id", ondelete="CASCADE"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    use_when: Mapped[str] = mapped_column(String(300), nullable=False, default="", server_default="")
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    source: Mapped[str] = mapped_column(String, nullable=False)
    token_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("api_tokens.id", ondelete="SET NULL"), nullable=True
    )
    origin_label: Mapped[str] = mapped_column(
        String(120), nullable=False, default="", server_default=""
    )
    flag: Mapped[str | None] = mapped_column(String, nullable=True)
    decision: Mapped[str | None] = mapped_column(String, nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
