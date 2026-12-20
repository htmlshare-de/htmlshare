"""App-weite Konfigurations- und Audit-Tabellen."""
from __future__ import annotations

import uuid as uuid_mod
from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class AppSetting(Base):
    """Key-Value-Store für Wizard-Ergebnisse + Laufzeit-Konfiguration.

    Sensible Werte (z. B. ``smtp_password``) werden als ``{"enc": "<aes-gcm>"}``
    abgelegt; der Service-Layer ver- und entschlüsselt sie.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class AuditLog(Base):
    """Sicherheits- und Aktionslog.

    ``payload`` darf KEINE Secrets enthalten — nur Username, Rolle, IP, UA.
    """

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String, nullable=False)
    target_type: Mapped[str | None] = mapped_column(String, nullable=True)
    target_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    ip: Mapped[str | None] = mapped_column(String, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String, nullable=True)
    # Gruppe, zu der der Eintrag gehört (Migration 0038): beim Schreiben
    # gesetzt, damit die Zuordnung gelöschte Konten übersteht. NULL = nur
    # für Superadmins sichtbar (Systemläufe, Anmeldung ohne Konto).
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="SET NULL"), nullable=True, index=True
    )


APP_UPDATE_STATUSES = (
    "scheduled",
    "queued",
    "running",
    "succeeded",
    "failed",
    "rolled_back",
    "rejected",
    "cancelled",
)


class AppUpdate(Base):
    """Ein Update-Auftrag aus dem Admin-Bereich (Migration 0029).

    Die App
    schreibt nur ``request.json`` ins Queue-Verzeichnis; was der Host-Dienst
    daraus macht, kommt über ``status.json`` zurück (``services/updates.py``).
    ``request_id`` ist die Kennung im Protokoll: bei Aufträgen aus der App
    ``str(uuid)``, bei nächtlichen Läufen des Host-Dienstes ``auto-…``
    (``kind='auto'``, ohne Auslöser). ``kind='plan'`` legt der Zeitplan der
    App an (Migration 0055), ebenfalls ohne Auslöser. Höchstens ein offener
    Auftrag aus der App (``manual`` und ``plan`` zusammen), erzwungen durch
    ``uq_app_updates_one_active`` (nur in der Migration, der Index hat einen
    konstanten Ausdruck).
    """

    __tablename__ = "app_updates"
    __table_args__ = (
        CheckConstraint(
            "status IN ('scheduled','queued','running','succeeded','failed',"
            "'rolled_back','rejected','cancelled')",
            name="status",
        ),
        CheckConstraint("kind IN ('manual','plan','auto')", name="kind"),
        Index("ix_app_updates_requested_at", "requested_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    uuid: Mapped[uuid_mod.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, unique=True, default=uuid_mod.uuid4
    )
    request_id: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="manual")
    target_version: Mapped[str] = mapped_column(String(40), nullable=False)
    from_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    requested_by_user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    requested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # NULL = sofort.
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # Letzter Stand aus status.json (accepted/rejected/running/…).
    host_state: Mapped[str | None] = mapped_column(String(20), nullable=True)
    host_step: Mapped[str | None] = mapped_column(String(200), nullable=True)
    host_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    backup_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Text des Wartungs-Banners, den dieser Auftrag gesetzt hat; zum Abräumen,
    # solange niemand ihn geändert hat.
    banner_text: Mapped[str | None] = mapped_column(String(500), nullable=True)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ThrottleEvent(Base):
    """Erreichte oder fast erreichte Zugriffsgrenze (Migration 0041).

    Eine Zeile je
    5-Minuten-Fenster, Grenze, Adresse und Sache, mit Zähler — ein Angriff
    füllt die Tabelle so nicht. Die Adresse steht im Klartext, damit ein
    Superadmin sie als Schulnetz eintragen kann; dafür löscht
    ``services/throttle_log.py`` alles nach ``RETENTION_DAYS`` Tagen.
    ``ip``, ``subject_kind`` und ``subject_ref`` sind leer statt NULL, damit
    die Eindeutigkeit greift.
    """

    __tablename__ = "throttle_events"
    __table_args__ = (
        UniqueConstraint(
            "bucket", "limit_name", "scope", "level", "blocked", "ip",
            "subject_kind", "subject_ref", name="uq_throttle_events_bucket",
        ),
        Index("ix_throttle_events_bucket", "bucket"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bucket: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    limit_name: Mapped[str] = mapped_column(String(40), nullable=False)
    # total | in | out | wide | key | const (services/throttle.py)
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    # hit = Grenze erreicht, near = zu 80 % verbraucht
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    # False bei „nur beobachten“ und bei ``near``
    blocked: Mapped[bool] = mapped_column(Boolean, nullable=False)
    ip: Mapped[str] = mapped_column(String(45), nullable=False, default="")
    # account | share | folder | user | ""
    subject_kind: Mapped[str] = mapped_column(String(12), nullable=False, default="")
    subject_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="SET NULL"), nullable=True
    )
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MailUsage(Base):
    """Zähler verschickter und gehaltener Mails (Migration 0043).

    Eine Zeile je
    Kalendertag (Ortszeit), Gruppe des Empfängers und Art der Mail; gezählt
    werden Empfänger. Keine Adressen, keine Betreffs. Eindeutig über den
    Index ``uq_mail_usage_day_group_kind`` (nur in der Migration, weil er
    einen Ausdruck hat: ``COALESCE(group_id, 0)``).
    """

    __tablename__ = "mail_usage"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="CASCADE"), nullable=True
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    sent: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    held: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")


class ShareReport(Base):
    """Meldung zu einer öffentlichen Freigabe (Migration 0044).

    ``share_id``
    zeigt je nach ``share_kind`` auf ``page_shares`` oder ``folder_shares``
    und hat deshalb keinen Fremdschlüssel; ``services/reports.cleanup``
    räumt verwaiste Zeilen auf. Die Adresse der meldenden Person steht nur
    als Prüfwert da (``ip_hash``), ``text`` wird nie als HTML ausgegeben.
    """

    __tablename__ = "share_reports"
    __table_args__ = (
        CheckConstraint("share_kind IN ('page', 'folder')", name="share_kind"),
        CheckConstraint("status IN ('open', 'dismissed', 'blocked')", name="status"),
        Index("ix_share_reports_share", "share_kind", "share_id", "status"),
        Index("ix_share_reports_status", "status", "group_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    share_kind: Mapped[str] = mapped_column(String(8), nullable=False)
    share_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="SET NULL"), nullable=True
    )
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    text: Mapped[str] = mapped_column(String(1000), nullable=False, default="", server_default="")
    contact_email: Mapped[str | None] = mapped_column(String(254), nullable=True)
    ip_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="open", server_default="open"
    )
    handled_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    handled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    note: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")


class VideoUploadLink(Base):
    """Einmal-Adresse zum Ablegen eines Videos (Migration 0048).

    Das MCP-Werkzeug
    ``video_upload_link`` legt die Zeile an, ``POST /vu/<token>`` verbraucht
    sie (``used_at``, ``page_id``). Der Token selbst wird nie gespeichert,
    nur sein SHA-256.
    """

    __tablename__ = "video_upload_links"
    __table_args__ = (
        UniqueConstraint("token_hash"),
        Index("ix_video_upload_links_user", "user_id", "expires_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    folder_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("folders.id", ondelete="SET NULL"), nullable=True
    )
    is_public: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    page_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="SET NULL"), nullable=True
    )
    api_token_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    # Video-Umwandlung (Migration 0054): Größe und Mail für den Auftrag, den
    # ``POST /vu/<token>`` anlegt, wenn die Umwandlung an ist.
    target_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preset: Mapped[str | None] = mapped_column(String(8), nullable=True)
    notify_mail: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Der Auftrag, den die Adresse angelegt hat (für ``GET /vu/<token>/status``).
    job_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("video_jobs.id", ondelete="SET NULL"), nullable=True
    )


class VideoJob(Base):
    """Auftrag der Video-Umwandlung (Migration 0054, ADR 0013).

    Siehe ADR 0013. Das Original
    liegt als ``<uuid>.orig`` im Arbeits-Volume ``video-in``, das Ergebnis
    kommt als ``<uuid>.mp4`` aus ``video-out``; ``services.video_jobs``
    legt daraus die Video-Seite an. Je Person ist höchstens ein Auftrag
    offen (``uq_video_jobs_one_open``).
    """

    __tablename__ = "video_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('fetching','uploaded','probed','queued','running','done','failed','cancelled')",
            name="status",
        ),
        CheckConstraint("source IN ('web','api','mcp')", name="source"),
        CheckConstraint("origin IN ('upload','youtube')", name="origin"),
        CheckConstraint(
            "rights_basis IS NULL OR rights_basis IN ('own','permission','license')",
            name="rights_basis",
        ),
        CheckConstraint(
            "preset IS NULL OR preset IN ('klein','mittel','gross','eigen')", name="preset"
        ),
        CheckConstraint("progress BETWEEN 0 AND 100", name="progress"),
        UniqueConstraint("uuid"),
        Index(
            "uq_video_jobs_one_open",
            "user_id",
            unique=True,
            postgresql_where=text("status IN ('fetching','uploaded','probed','queued','running')"),
        ),
        Index("ix_video_jobs_status_queued", "status", "queued_at"),
        Index("ix_video_jobs_user_created", "user_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    uuid: Mapped[uuid_mod.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid_mod.uuid4
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    group_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    source: Mapped[str] = mapped_column(String(8), nullable=False, default="web", server_default="web")
    # Herkunft des Originals: Upload der Lehrkraft oder YouTube (ytfetch,
    # Etappe 2 der YouTube-Seiten, Migration 0057). Bei 'youtube' steht der
    # Ausschnitt in clip_start_s/clip_end_s, die Grundlage der Bestätigung in
    # rights_basis.
    origin: Mapped[str] = mapped_column(String(8), nullable=False, default="upload", server_default="upload")
    youtube_id: Mapped[str | None] = mapped_column(String(11), nullable=True)
    clip_start_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    clip_end_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    rights_basis: Mapped[str | None] = mapped_column(String(12), nullable=True)
    status: Mapped[str] = mapped_column(
        String(12), nullable=False, default="uploaded", server_default="uploaded"
    )
    target_folder_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("folders.id", ondelete="SET NULL"), nullable=True
    )
    target_page_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="SET NULL"), nullable=True
    )
    wants_version: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="", server_default="")
    is_public: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    original_name: Mapped[str] = mapped_column(
        String(255), nullable=False, default="", server_default=""
    )
    original_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    probe: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    target_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    preset: Mapped[str | None] = mapped_column(String(8), nullable=True)
    params: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    notify_mail: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    progress: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default="0")
    eta_s: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    result_page_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="SET NULL"), nullable=True
    )
    result_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    api_token_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    probed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    queued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    progress_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    original_deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    mail_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class UsageDaily(Base):
    """Statistik: Summe je Tag (Ortszeit), Kennzahl, Gruppe, Konto und Seite (Migration 0056).

    ``page_id`` nur bei ``views`` und ``bytes_out``. Bei ``storage_bytes``
    steht der Stand des Tages statt einer Summe. Keine IP, keine Uhrzeit.
    Eindeutig über ``uq_usage_daily_key`` (nur in der Migration, mit
    ``COALESCE``). Schreiben: ``services/usage.py``; Frist 400 Tage.
    """

    __tablename__ = "usage_daily"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    day: Mapped[date] = mapped_column(Date, nullable=False)
    metric: Mapped[str] = mapped_column(String(20), nullable=False)
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="SET NULL"), nullable=True
    )
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    page_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("pages.id", ondelete="SET NULL"), nullable=True
    )
    value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")


class UsageHourly(Base):
    """Statistik je Stunde (UTC) und Gruppe, ohne Konto und Seite (Migration 0056).

    Nur für den Graphen „24 Stunden“; Frist 8 Tage.
    """

    __tablename__ = "usage_hourly"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    metric: Mapped[str] = mapped_column(String(20), nullable=False)
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="SET NULL"), nullable=True
    )
    value: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")


class UsageAlert(Base):
    """Schon verschickte Warnung der Traffic-Grenze (Migration 0056).

    Je Monat, Bezug (Konto oder Gruppe) und Stufe höchstens eine Zeile, damit
    jede Warnung einmal im Monat rausgeht.
    """

    __tablename__ = "usage_alerts"
    __table_args__ = (
        CheckConstraint("scope IN ('user','group')", name="scope"),
        CheckConstraint("level IN ('near','hit')", name="level"),
        UniqueConstraint("month", "scope", "ref", "level"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    month: Mapped[date] = mapped_column(Date, nullable=False)
    scope: Mapped[str] = mapped_column(String(8), nullable=False)
    ref: Mapped[int] = mapped_column(BigInteger, nullable=False)
    level: Mapped[str] = mapped_column(String(8), nullable=False)
    sent_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
