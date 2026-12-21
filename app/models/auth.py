"""User, Session, Invite/Reset-Tokens, API-Tokens, Role-Scope-Matrix
"""
from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..db import Base


class User(Base):
    """Konto einer Lehrkraft, eines Admins oder Superadmins.

    Rollen (Migration 0032, ADR 0009):
    ``superadmin`` (Betrieb, immer alle Rechte), ``admin`` (Instanz),
    ``teacher``. Rechte: ``services/permissions.py``.

    Schüler:innen haben keine Accounts — sie öffnen nur Page-Links auf
    ``pages.example.org``.
    """

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("role IN ('superadmin','admin','teacher')", name="role"),
        CheckConstraint("theme_pref IN ('light','dark')", name="theme_pref"),
        CheckConstraint(
            "dashboard_sort IS NULL OR dashboard_sort IN "
            "('title_asc','title_desc','updated_desc','updated_asc')",
            name="dashboard_sort",
        ),
        CheckConstraint(
            "storage_mb IS NULL OR storage_mb BETWEEN 0 AND 10240", name="storage_mb"
        ),
        CheckConstraint(
            "backup_interval IN ('off','weekly','monthly','quarterly')",
            name="backup_interval",
        ),
        CheckConstraint("backup_mode IN ('off','create')", name="backup_mode"),
        CheckConstraint("ui_mode IN ('standard','expert')", name="ui_mode"),
        CheckConstraint(
            "expired_at IS NULL OR valid_until IS NOT NULL", name="expired_needs_date"
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # NULL nur bei selbst registrierten Konten ohne Zugangsdaten
    # (Migration 0019, ADR 0006). Eindeutig über ``uq_users_email_active``.
    email: Mapped[str | None] = mapped_column(String, nullable=True)
    # Anzeige-Felder. Siehe docs/adr/0002-email-as-username.md — username
    # wurde durch first_name+last_name (Anzeige) und email (Login) ersetzt.
    first_name: Mapped[str] = mapped_column(String, nullable=False, default="")
    last_name: Mapped[str] = mapped_column(String, nullable=False, default="")
    # System-User (z. B. interne Service-Accounts) werden in Admin-Listen
    # ausgeblendet. Ersetzt die alte _-Prefix-Heuristik.
    is_system: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # NULL solange Invite noch nicht eingelöst (Pending-Login-Sperre).
    password_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    role: Mapped[str] = mapped_column(String, nullable=False, default="teacher")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    must_change_pw: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Speicherkontingent in MB. NULL = folgt der app-weiten Vorgabe
    # ``default_storage_mb``; eine Zahl = eigener Wert (Migration 0030).
    # Wirksamer Wert: ``services.storage.effective_quota_mb``.
    storage_mb: Mapped[int | None] = mapped_column(Integer, nullable=True, default=None)
    theme_pref: Mapped[str | None] = mapped_column(String, nullable=True)
    # Sortier-Präferenz für die Dashboard-Kacheln. NULL = Default 'title_asc'
    # im API-Layer (siehe routers/pages.list_pages).
    dashboard_sort: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Dashboard-Seitenleiste (ab lg) eingeklappt — pro User in der DB, damit
    # die Einstellung Logout/Login übersteht (Migration 0014).
    sidebar_collapsed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Geführter Rundgang: höchste gesehene Version (services/tour.TOUR_VERSION).
    # NULL = nie gesehen → Auto-Start des kompletten Rundgangs (Migration 0016).
    tour_seen_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Kachelbilder im Dashboard anzeigen (automatische Vorschau und Titelbild
    # von Hand). Erzeugt werden die Vorschauen unabhängig davon (Migration 0017).
    show_previews: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # Standard- oder Expertenmodus (Migration 0035): nur
    # Anzeige, kein Recht. Neue Konten bekommen ``ui_mode_default``
    # (``permissions.new_account_ui_mode``); der Spalten-Default ``expert``
    # gilt für Bestandskonten und Konten ohne ausdrückliche Wahl.
    ui_mode: Mapped[str] = mapped_column(
        String(10), nullable=False, default="expert", server_default="expert"
    )
    # Mail bei neuer Sendung im Postkorb (nur wenn Mail konfiguriert).
    notify_transfers: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # „Mein Wissen“ für KI-Assistenten (ADR 0014, Migration 0058). Opt-out:
    # wirkt nur, wenn Instanz bzw. Gruppe und Recht den Speicher erlauben.
    knowledge_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # Mail, bevor eigene Freigaben oder API-Tokens ablaufen (Migration 0022;
    # nur wenn der Admin die Erinnerungen eingeschaltet hat).
    notify_expiry: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="true"
    )
    # Sicherung je Konto (Migration 0026/0027, services/backups.py):
    # ``backup_mode`` = ``create`` schaltet die automatische Sicherung ein
    # (Häufigkeit global: ``autobackup_interval_days``), ``off`` aus.
    # ``backup_interval`` bleibt ungenutzt; ``backup_last_notified_at``
    # ist der Versand der letzten Mail „Sicherung bereit“.
    backup_interval: Mapped[str] = mapped_column(
        String(20), nullable=False, default="off", server_default="off"
    )
    backup_mode: Mapped[str] = mapped_column(
        String(20), nullable=False, default="off", server_default="off"
    )
    backup_last_notified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Automatische Sicherung nimmt ältere Versionen mit (Migration 0036).
    backup_auto_versions: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    invited_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Nutzungsbedingungen — letzte Zustimmung (Host-Provider-Schutz).
    # ``terms_accepted_version`` ist NULL solange der User noch nicht
    # zugestimmt hat; beim nächsten Login schlägt das Modal an.
    terms_accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    terms_accepted_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # IServ-Verknüpfung (ADR 0003). ``iserv_uuid`` ist der Claim
    # ``iserv:uuid`` — bewusst nicht ``sub``: Die UUID bleibt stabil, auch
    # wenn sich der IServ-Anmeldename ändert. Eindeutig je Gruppe über den
    # Partial-Index ``uq_users_group_iserv_uuid_active`` (Migration 0039).
    iserv_uuid: Mapped[str | None] = mapped_column(String, nullable=True)
    iserv_linked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    iserv_last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Herkunft selbst registrierter Konten (Migration 0019, ADR 0006).
    signup_code_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("signup_codes.id", ondelete="SET NULL"), nullable=True
    )
    # Zwei-Faktor-Pflicht nur für dieses Konto (Migration 0028): wirkt bei
    # der Richtlinie ``optional`` wie ``required``; bei ``off`` ohne Wirkung.
    mfa_required: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Früheres Einzelrecht „Updates“ (Migration 0029). Seit 0032 geht es im
    # Superadmin auf und wird nicht mehr gelesen; die Spalte bleibt für den
    # Rückweg der Migration stehen.
    can_update: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false"
    )
    # Befristete Konten (Migration 0037,
    # services/account_expiry.py). ``valid_until`` ist der letzte gültige
    # Kalendertag in Ortszeit, NULL = unbefristet. ``expired_at`` setzt der
    # Nachtlauf, wenn er das Konto wegen Ablauf sperrt — ab dann läuft die
    # Löschfrist, und das Konto kommt nur noch an seine Sicherung.
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    expired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Merker für die Mails: ``valid_until``, zu dem vorab gewarnt wurde, und
    # der Versand der letzten Mail nach der Sperre.
    expiry_warned_for: Mapped[date | None] = mapped_column(Date, nullable=True)
    expiry_reminded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # Gruppe des Kontos (Migration 0038, ADR 0010, services/groups.py). NULL,
    # solange ``groups_enabled`` aus ist; danach hat jedes Konto genau eine.
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    @property
    def is_expired(self) -> bool:
        """Wegen Ablauf gesperrt (nicht: von Hand deaktiviert)."""
        return self.expired_at is not None

    @property
    def has_credentials(self) -> bool:
        """Konto kann sich wieder anmelden — per Passwort oder IServ."""
        return self.password_hash is not None or self.iserv_uuid is not None

    @property
    def is_pending(self) -> bool:
        """Einladung noch nicht eingelöst (Pending-Sperre).

        Ein per IServ angelegtes Konto hat ebenfalls kein Passwort, ist aber
        **nicht** ausstehend — es meldet sich über IServ an. Ohne die
        zweite Bedingung stünde jede IServ-Lehrkraft dauerhaft als
        „ausstehend" in der Admin-Liste. Selbst registrierte Konten ohne
        Zugangsdaten sind ebenfalls nicht ausstehend (``is_credentialless``).
        """
        return not self.has_credentials and self.signup_code_id is None

    @property
    def is_credentialless(self) -> bool:
        """Per Einladungscode registriert, ohne E-Mail/Passwort (ADR 0006).

        Solche Konten leben nur in ihrer Sitzung — sie bekommen eine längere,
        gleitende Sitzungsdauer und einen Hinweis „Zugangsdaten nachtragen".
        """
        return not self.has_credentials and self.signup_code_id is not None

    @property
    def is_iserv_linked(self) -> bool:
        """Konto ist an ein IServ-Konto gebunden."""
        return self.iserv_uuid is not None

    @property
    def display_name(self) -> str:
        """Vor- + Nachname zusammengefügt; fällt auf Email bzw. Konto-Nr. zurück."""
        full = f"{self.first_name} {self.last_name}".strip()
        return full or self.email or f"Konto #{self.id}"


class Group(Base):
    """Gruppe von Konten auf einer Instanz (ADR 0010, Migration 0038).

    Ein Verwaltungsbereich, kein Mandant: Konten, Einladungen, die Sicht des
    Admins und der Postkorb hängen an der Gruppe; Hosts, Mail, Rechte-Matrix
    und Nutzungsbedingungen bleiben instanzweit. ``slug`` ist das Kürzel für
    die Gruppen-Adresse ``/g/<slug>`` (Etappe B). Der Name ist ohne
    Groß-/Kleinschreibung eindeutig (``uq_groups_name_lower``, nur in der
    Migration, weil der Index einen Ausdruck hat).
    """

    __tablename__ = "groups"
    __table_args__ = (
        CheckConstraint("length(name) BETWEEN 1 AND 80", name="name_length"),
        CheckConstraint("slug ~ '^[a-z0-9-]{3,40}$'", name="slug_format"),
        CheckConstraint(
            "default_storage_mb IS NULL OR default_storage_mb BETWEEN 0 AND 10240",
            name="default_storage_mb",
        ),
        CheckConstraint("max_users IS NULL OR max_users BETWEEN 1 AND 100000", name="max_users"),
        CheckConstraint(
            "lock_mode IS NULL OR lock_mode IN ('readonly', 'offline')", name="lock_mode"
        ),
        CheckConstraint("length(lock_note) <= 500", name="lock_note_length"),
        CheckConstraint(
            "max_storage_mb IS NULL OR max_storage_mb BETWEEN 1 AND 10000000",
            name="max_storage_mb",
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    slug: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    # Regeln je Gruppe (ADR 0010), nur der Superadmin setzt
    # sie. NULL = keine Regel: Speicher folgt der Instanz-Vorgabe, die Zahl
    # der Konten ist unbegrenzt.
    default_storage_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    max_users: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Schutz je Gruppe, Etappe A (Migration 0042).
    # ``lock_mode`` NULL = nicht gesperrt;
    # lesen über ``services/group_lock`` (hält einen Vorrat). Die Sperre hält
    # nur an: Tokens, Sitzungen, Kürzel und Dateien bleiben unberührt.
    lock_mode: Mapped[str | None] = mapped_column(String, nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    lock_note: Mapped[str] = mapped_column(
        String, nullable=False, default="", server_default=""
    )
    # Speicher aller Konten der Gruppe zusammen; NULL = keine Grenze.
    max_storage_mb: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # IServ je Gruppe (Etappe B, Migration 0039). Die
    # Standardgruppe nutzt die ``iserv_*``-Spalten und die Ansprechperson
    # nicht: Ihr IServ ist der der Instanz in ``app_settings``. Lesen und
    # Schreiben deshalb nur über ``services/iserv`` (``load_config``).
    iserv_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    iserv_issuer: Mapped[str] = mapped_column(
        String, nullable=False, default="", server_default=""
    )
    iserv_client_id: Mapped[str] = mapped_column(
        String, nullable=False, default="", server_default=""
    )
    # AES-GCM wie die sensiblen Einstellungen (``crypto.encrypt``).
    iserv_client_secret_enc: Mapped[str | None] = mapped_column(String, nullable=True)
    iserv_autocreate: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    iserv_teacher_markers: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="lehrer,teacher,kollegium",
        server_default="lehrer,teacher,kollegium",
    )
    # Scope für die Gruppen (Migration 0049): neu angelegte IServ-Clients
    # bekommen nur noch ``iserv:auth:groups:v1``.
    iserv_groups_scope: Mapped[str] = mapped_column(
        String, nullable=False, default="iserv:groups", server_default="iserv:groups"
    )
    contact_name: Mapped[str] = mapped_column(
        String, nullable=False, default="", server_default=""
    )
    contact_email: Mapped[str] = mapped_column(
        String, nullable=False, default="", server_default=""
    )
    # Erscheint in der Auswahl „Schule wählen“ der Anmeldeseite — nur mit
    # eingeschaltetem IServ. Ohne Haken führt allein ``/g/<slug>`` hin.
    listed_on_login: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    # Der Admin der Gruppe darf Adresse und Zugangsdaten selbst eintragen und
    # die Anmeldung einschalten (Migration 0045). Setzt nur ein Superadmin.
    iserv_admin_may_connect: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )


class GroupDeniedPermission(Base):
    """Recht, das es in einer Gruppe nicht gibt (ADR 0010).

    Äußere Grenze je Gruppe: Ein Eintrag nimmt das Recht allen Konten der
    Gruppe außer Superadmins — unabhängig von Rolle und Abweichung je Konto.
    Kein Eintrag = es gilt die Matrix.
    """

    __tablename__ = "group_denied_permissions"

    group_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String, primary_key=True)
    set_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    set_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class GroupSetting(Base):
    """Einstellung, mit der eine Gruppe von der Instanz abweicht.

    Keine Zeile = die Gruppe folgt der Instanz. ``value`` ist wie in
    ``app_settings`` als ``{"v": x}`` abgelegt.
    """

    __tablename__ = "group_settings"

    group_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String, primary_key=True)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
    updated_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class UserSession(Base):
    """Server-seitig gespeicherte Cookie-Session (statt signed cookie).

    Tabellen-Name bleibt ``sessions``; Klassen-Name vermeidet Namenskollision
    mit ``sqlalchemy.orm.Session`` in den Routern.
    """

    __tablename__ = "sessions"

    token: Mapped[str] = mapped_column(String, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ip_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String, nullable=True)
    # Zwei-Faktor-Bestätigung für den Admin-Bereich (services/mfa.py,
    # Migration 0028): bis dahin gilt die Sitzung als bestätigt; jede
    # Admin-Anfrage verlängert gleitend. NULL = nicht bestätigt.
    mfa_valid_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class UserTotp(Base):
    """TOTP-Secret eines Kontos (Migration 0028).

    Das Secret liegt nur verschlüsselt in ``secret_enc`` (``crypto.encrypt``).
    ``confirmed_at`` NULL = Einrichtung angefangen, noch nicht bestätigt —
    dann gilt 2FA für das Konto noch nicht. ``last_counter`` ist der
    Zeitschritt des zuletzt angenommenen Codes (Replay-Schutz).
    """

    __tablename__ = "user_totp"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    secret_enc: Mapped[str] = mapped_column(String, nullable=False)
    confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_counter: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    failed_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    locked_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserRecoveryCode(Base):
    """Wiederherstellungscode für die Zwei-Faktor-Anmeldung — nur als SHA-256."""

    __tablename__ = "user_recovery_codes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class UserToken(Base):
    """Invite- oder Passwort-Reset-Token.

    In DB liegt **nur** der SHA-256-Hex des Klartextes; das Plain-Token
    geht ausschließlich in den Mail-Link bzw. UI-Fallback.
    """

    __tablename__ = "user_tokens"
    __table_args__ = (
        CheckConstraint("kind IN ('invite','password_reset')", name="kind"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class SignupInvite(Base):
    """Einladung zur Selbstregistrierung (ADR 0006, Migration 0019).

    ``batch`` = Stapel einzelner Codes (je eine Nutzung, Druckbogen),
    ``pool`` = ein Kontingent-Code für bis zu N Registrierungen.
    """

    __tablename__ = "signup_invites"
    __table_args__ = (
        CheckConstraint("kind IN ('batch','pool')", name="kind"),
        CheckConstraint("length(label) > 0", name="label_nonempty"),
        CheckConstraint("storage_mb BETWEEN 1 AND 10000", name="storage_mb"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[str] = mapped_column(String, nullable=False)
    storage_mb: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Konten aus dieser Einladung gelten bis einschließlich diesem Tag
    # (Migration 0037). Getrennt von ``expires_at``, dem Ablauf der Codes.
    account_valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Gruppe, in der eingelöste Konten landen (Migration 0038). NULL ohne Gruppen.
    group_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("groups.id", ondelete="RESTRICT"), nullable=True, index=True
    )

    codes: Mapped[list["SignupCode"]] = relationship(
        back_populates="invite", cascade="all, delete-orphan", order_by="SignupCode.id"
    )


class SignupCode(Base):
    """Einlösbarer Einladungscode. Klartext nur verschlüsselt (``token_enc``)."""

    __tablename__ = "signup_codes"
    __table_args__ = (
        CheckConstraint("max_uses BETWEEN 1 AND 200", name="max_uses"),
        CheckConstraint("used_count >= 0 AND used_count <= max_uses", name="used_count"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    invite_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("signup_invites.id", ondelete="CASCADE"), nullable=False
    )
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    token_enc: Mapped[str] = mapped_column(String, nullable=False)
    prefix: Mapped[str] = mapped_column(String(12), nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False)
    used_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    invite: Mapped[SignupInvite] = relationship(back_populates="codes")


class ApiToken(Base):
    """M2M-Token mit ``sk_``-Prefix.

    Klartext wird genau einmal beim Erzeugen ausgegeben; in der DB liegt
    nur der SHA-256-Hex. ``scopes`` ist eine JSONB-Liste von Resource:Action-
    Strings aus dem Code-Katalog (``services/scopes.py``). Wildcard ``["*"]``
    markiert Legacy-Tokens aus der Migration. ``revoked_at`` markiert
    Soft-Delete; ``expires_at`` und ``revoked_at`` werden im Auth-Layer
    getrennt geprüft.
    """

    __tablename__ = "api_tokens"
    __table_args__ = (
        CheckConstraint("length(name) > 0", name="name_nonempty"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String, nullable=False)
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    prefix: Mapped[str] = mapped_column(String, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    use_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Ablauf, zu dem zuletzt erinnert wurde (services/reminders.py, Migration 0022).
    reminder_sent_for: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # OAuth-Verbindung (Migration 0024, ADR 0007 Phase 2): Die Zeile steht
    # für eine verbundene App; ``token_hash``/``expires_at`` gehören zum
    # jeweils aktuellen, kurzlebigen Zugriffstoken und rotieren beim Refresh.
    # ``resource`` bindet das Token an genau diese Ressource (RFC 8707) —
    # ``deps._from_bearer`` lehnt es auf allen anderen Pfaden ab.
    oauth_client_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("oauth_clients.id", ondelete="CASCADE"), nullable=True
    )
    resource: Mapped[str | None] = mapped_column(String, nullable=True)

    @property
    def is_oauth(self) -> bool:
        return self.oauth_client_id is not None


class RoleScope(Base):
    """Welche Rolle welches Recht hat.

    Der Katalog (``services/permissions.CATALOG``) definiert, was es **gibt**;
    diese Tabelle, wer was **darf**. ``scope`` nimmt alle Rechte-Schlüssel
    auf (``feature.*``, ``tokens.*``, ``admin.*`` und die API-Scopes). Zeilen
    gibt es nur für ``admin`` und ``teacher`` — Superadmins haben alles.
    """

    __tablename__ = "role_scopes"

    role: Mapped[str] = mapped_column(String, primary_key=True)
    scope: Mapped[str] = mapped_column(String, primary_key=True)
    granted_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    granted_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


class UserPermission(Base):
    """Abweichung je Konto (Migration 0032).

    Kein Eintrag = folgt der Rolle. ``granted`` true = zusätzlich erlaubt,
    false = für dieses Konto verboten.
    """

    __tablename__ = "user_permissions"

    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String, primary_key=True)
    granted: Mapped[bool] = mapped_column(Boolean, nullable=False)
    set_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    set_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
