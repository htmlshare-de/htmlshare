"""Admin-Endpunkt-Schemata."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AdminStats(BaseModel):
    user_count: int
    page_count: int
    total_storage_bytes: int


class StorageDefaultPreview(BaseModel):
    """Wirkung einer (geplanten) Vorgabe auf die Konten ohne eigenen Wert."""

    default_storage_mb: int
    following_count: int  # Konten, die der Vorgabe folgen
    over_count: int  # davon lägen über dem Kontingent
    custom_count: int  # Konten mit eigenem Wert (unberührt)


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    occurred_at: datetime
    actor_user_id: int | None
    action: str
    target_type: str | None
    target_id: int | None
    payload: dict[str, Any] | None = None
    ip: str | None = None
    # Gruppe des Eintrags (ADR 0010); ``None`` ohne Gruppen und bei Einträgen,
    # die nur Superadmins sehen.
    group_id: int | None = None
    # Namen zu ``actor_user_id`` und (bei Konten) ``target_id``; Klartext der
    # Aktion für den Schnellfilter „Zugänge“.
    actor_name: str | None = None
    target_name: str | None = None
    action_label: str | None = None


class AppSettingsOut(BaseModel):
    """Alle nicht-sensiblen App-Settings für das Admin-UI.

    ``mail_password`` ist bewusst NICHT enthalten (Secrets nie ans
    Frontend). Host, Port, User, Absender und Verschlüsselung sind aber kein
    Geheimnis und werden zurückgegeben, damit das UI sie editieren kann.
    ``mail_auth`` sagt, ob Zugangsdaten hinterlegt sind; ``mail_starttls``
    bleibt für ältere Clients erhalten.
    """

    share_host: str | None = None
    pages_host: str | None = None
    app_name: str | None = None
    theme_color: str | None = None
    mail_configured: bool = False
    # Nur lesend: heute verschickte Mails der ganzen Instanz (Empfänger).
    mails_today: int = 0
    mail_host: str | None = None
    mail_port: int | None = None
    mail_user: str | None = None
    mail_from: str | None = None
    mail_starttls: bool = True
    mail_security: Literal["starttls", "ssl", "none"] = "starttls"
    mail_auth: bool = False
    user_token_invite_ttl_hours: int = 168
    user_token_reset_ttl_hours: int = 168
    api_token_default_ttl_days: int = 365
    setup_complete: bool = False
    # --- IServ-Anmeldung (ADR 0003) ---
    # Das Client-Secret verlässt den Server nie; das UI erfährt nur, *ob*
    # eines hinterlegt ist. ``iserv_configured`` wird bei jedem Aufruf aus
    # den tatsächlichen Werten berechnet — ein persistierter Bool lügt nach
    # einem versehentlichen Leeren der Felder.
    iserv_enabled: bool = False
    iserv_issuer: str | None = None
    iserv_client_id: str | None = None
    iserv_client_secret_set: bool = False
    iserv_autocreate: bool = False
    iserv_teacher_markers: str = "lehrer,teacher,kollegium"
    # Interne IServer, ein Host je Zeile (services/safe_fetch.py).
    iserv_internal_hosts: str = ""
    # Kontakt der Administration — steht in den Ablehnungstexten der
    # IServ-Anmeldung und ist damit ohne Anmeldung lesbar.
    admin_contact_name: str = ""
    admin_contact_email: str = ""
    iserv_configured: bool = False
    # Zum Kopieren in die IServ-Registrierung — muss dort exakt übereinstimmen.
    iserv_redirect_uri: str | None = None
    iserv_scopes: str | None = None
    # Scope für die Gruppen: ``iserv:groups`` oder ``iserv:auth:groups:v1``.
    iserv_groups_scope: str = "iserv:groups"
    # --- Speicherkontingent ---
    # Gilt für alle Konten ohne eigenen Wert (users.storage_mb IS NULL).
    default_storage_mb: int = 500
    # --- Versand an Kolleg:innen (Postkorb) ---
    transfers_enabled: bool = True
    transfer_ttl_days: int = 30
    transfer_max_pending_per_recipient: int = 50
    transfer_max_recipients: int = 20
    # --- Eingaben der Schüler:innen speichern (services/responses.py) ---
    responses_enabled: bool = False
    responses_retention_days: int = 90
    responses_max_per_share: int = 300
    responses_max_kb: int = 64
    # --- Selbstregistrierung, Infoseite, Rechtliches (ADR 0006) ---
    signup_codes_enabled: bool = False
    signup_default_quota_mb: int = 25
    landing_enabled: bool = False
    landing_share_id: int | None = None
    imprint_text: str = ""
    privacy_text: str = ""
    # --- Audit-Log: Löschfrist in Tagen, 0 = nie löschen ---
    audit_retention_days: int = 0
    # --- Papierkorb-Frist (Seiten, Ordner, Tags, Konten) in Tagen ---
    cleanup_soft_delete_days: int = 30
    # --- API-Tokens instanzweit (services/api_tokens.py) ---
    api_tokens_enabled: bool = True
    # --- MCP-Endpunkt (routers/mcp.py), nur zusammen mit API-Tokens ---
    mcp_enabled: bool = False
    # --- Skills und Aufräum-Werkzeuge über MCP (ADR 0011), nur mit mcp_enabled ---
    mcp_skills_enabled: bool = False
    # --- Partner-Apps (ADR 0008), nur zusammen mit API-Tokens ---
    partner_apps_enabled: bool = False
    # --- SCORM-Pakete (services/scorm.py) ---
    scorm_enabled: bool = False
    scorm_max_upload_mb: int = 50
    # --- Videos als eigene Seiten (services/video.py) ---
    video_enabled: bool = False
    video_max_upload_mb: int = 20
    # --- Video-Umwandlung (services/video_jobs.py, ADR 0013) ---
    video_convert_enabled: bool = False
    video_convert_max_input_mb: int = 500
    video_convert_max_minutes: int = 20
    video_convert_parallel: int = 1
    video_convert_threads: int = 1
    # --- YouTube-Seiten (services/youtube.py) ---
    youtube_enabled: bool = False
    youtube_offline_enabled: bool = False
    youtube_max_source_minutes: int = 60
    youtube_max_download_mb: int = 1500
    video_convert_work_max_mb: int = 2000
    # --- Linksammlung (services/links.py) ---
    links_enabled: bool = False
    links_max_per_account: int = 500
    # --- Wissensspeicher (services/knowledge.py) ---
    knowledge_enabled: bool = False
    knowledge_max_entries: int = 500
    knowledge_max_kb: int = 32
    knowledge_max_versions: int = 20
    # --- Datenschutz-Check (services/privacy_check.py) ---
    privacy_check_enabled: bool = True
    # --- Hilfe: Lehrkräfte-Video ohne Anmeldung (services/help.py) ---
    help_video_public: bool = False
    # --- Hilfe für Lehrkräfte ohne Anmeldung (/info/hilfe) ---
    help_public: bool = False
    # Nur lesbar: Schalter an UND Einrichtung fertig UND Impressum und
    # Datenschutz gefüllt (services/help.py ``public_active``).
    help_public_active: bool = False
    # --- Feedback-Knopf (services/feedback.py) ---
    feedback_enabled: bool = False
    feedback_recipient: str = ""
    # --- Link auf den Quellcode (AGPL §13); leer = kein Link ---
    source_url: str = ""
    # Ein Host pro Zeile; gilt wie share_host/pages_host als eigen.
    privacy_check_extra_hosts: str = ""
    # --- Ablauf-Erinnerungen per Mail (services/reminders.py) ---
    expiry_reminders_enabled: bool = False
    expiry_reminder_days: int = 7
    # --- Befristete Konten (services/account_expiry.py) ---
    account_expiry_notice_days: int = 14
    account_expiry_purge_days: int = 90
    account_expiry_note: str = ""
    # --- Sicherung je Konto (services/backups.py) ---
    backups_enabled: bool = False
    backup_retention_days: int = 7
    backup_max_mb: int = 0
    backup_max_per_day: int = 3
    # Mail „Sicherung bereit“ nach einer automatischen Sicherung.
    backup_reminders_enabled: bool = False
    backups_count_toward_quota: bool = False
    autobackup_enabled: bool = False
    autobackup_interval_days: int = 30
    backup_mail_download_link: bool = False
    # Eingaben der Schüler:innen in Sicherungen erlauben.
    backup_responses_allowed: bool = False
    # Nur lesend: belegter Platz unter uploads/_backups und offene Jobs.
    backup_used_bytes: int = 0
    backup_open_jobs: int = 0
    # --- Zwei-Faktor-Anmeldung für den Admin-Bereich (services/mfa.py) ---
    admin_2fa_policy: Literal["off", "optional", "required"] = "off"
    admin_2fa_window_minutes: int = 30
    # Nur lesend: Hat der aufrufende Admin 2FA eingerichtet und diese
    # Sitzung bestätigt? Voraussetzung für ``required`` (MFA_SETUP_FIRST).
    admin_2fa_self_ready: bool = False
    # Richtlinie für Superadmins (ADR 0009).
    superadmin_2fa_policy: Literal["off", "optional", "required"] = "off"
    # --- Updates aus dem Admin-Bereich (services/updates.py) ---
    updates_ui_enabled: bool = False
    # --- Verwaltung per API ---
    admin_api_enabled: bool = False
    admin_token_max_days: int = 90
    # --- Zugriffsgrenzen (services/throttle.py) ---
    limit_login_ip: int = 300
    limit_login_fail: int = 10
    limit_iserv_ip: int = 120
    limit_join_ip: int = 100
    limit_unlock_ip: int = 600
    limit_unlock_fail: int = 20
    limit_responses_join: int = 300
    limit_responses_read: int = 300
    limit_responses_fail: int = 20
    limit_report_ip: int = 5
    school_net_factor: int = 10
    school_networks: str = ""
    limits_observe_only: bool = False
    limits_mail_enabled: bool = False
    # --- Budget je Konto (services/throttle.py) ---
    budget_writes: int = 1500
    budget_uploads: int = 300
    budget_transfers: int = 30
    budget_links: int = 60
    budget_group_factor: int = 20
    budgets_observe_only: bool = True
    # --- Tagesgrenze für Mails (services/mail_limits.py), 0 = keine ---
    mail_max_per_day: int = 5000
    mail_max_per_day_group: int = 1000
    # --- Traffic-Grenze (services/usage_limits.py), 0 = keine ---
    traffic_month_mb_user: int = 0
    traffic_month_mb_group: int = 0
    traffic_block_enabled: bool = False
    # Nur lesend: Instanz-Schalter (für Admins, die sie nicht ändern dürfen)
    # und die Felder, die das aufrufende Konto ändern darf.
    features: dict[str, bool] = {}
    editable: list[str] = []


class AppSettingsUpdate(BaseModel):
    """Partial-Update auf die App-Settings (Admin-UI)."""

    share_host: str | None = None
    pages_host: str | None = None
    app_name: str | None = None
    theme_color: str | None = None
    mail_host: str | None = None
    mail_port: int | None = None
    mail_user: str | None = None
    mail_password: str | None = None  # wird verschlüsselt persistiert
    mail_from: str | None = None
    # Veraltet, weiter angenommen: true → STARTTLS, false → SSL/TLS.
    mail_starttls: bool | None = None
    mail_security: Literal["starttls", "ssl", "none"] | None = None
    # false = ohne Anmeldung versenden; löscht Benutzer und Passwort.
    mail_auth: bool | None = None
    user_token_invite_ttl_hours: int | None = None
    user_token_reset_ttl_hours: int | None = None
    api_token_default_ttl_days: int | None = None
    iserv_enabled: bool | None = None
    iserv_issuer: str | None = None
    iserv_client_id: str | None = None
    iserv_client_secret: str | None = None  # wird verschlüsselt persistiert
    iserv_autocreate: bool | None = None
    iserv_teacher_markers: str | None = None
    iserv_groups_scope: str | None = Field(default=None, max_length=40)
    iserv_internal_hosts: str | None = Field(default=None, max_length=5000)
    # Leerer Text löscht die Angabe (anders als bei den IServ-Zugangsdaten).
    admin_contact_name: str | None = None
    admin_contact_email: str | None = None
    default_storage_mb: int | None = None
    transfers_enabled: bool | None = None
    transfer_ttl_days: int | None = None
    transfer_max_pending_per_recipient: int | None = None
    transfer_max_recipients: int | None = None
    responses_enabled: bool | None = None
    responses_retention_days: int | None = None
    responses_max_per_share: int | None = None
    responses_max_kb: int | None = None
    signup_codes_enabled: bool | None = None
    signup_default_quota_mb: int | None = None
    landing_enabled: bool | None = None
    # 0 = keine Infoseite (None hieße hier „unverändert“).
    landing_share_id: int | None = None
    imprint_text: str | None = None
    privacy_text: str | None = None
    audit_retention_days: int | None = None
    cleanup_soft_delete_days: int | None = None
    api_tokens_enabled: bool | None = None
    mcp_enabled: bool | None = None
    mcp_skills_enabled: bool | None = None
    partner_apps_enabled: bool | None = None
    scorm_enabled: bool | None = None
    scorm_max_upload_mb: int | None = None
    video_enabled: bool | None = None
    video_max_upload_mb: int | None = None
    video_convert_enabled: bool | None = None
    video_convert_max_input_mb: int | None = None
    video_convert_max_minutes: int | None = None
    video_convert_parallel: int | None = None
    video_convert_threads: int | None = None
    video_convert_work_max_mb: int | None = None
    youtube_enabled: bool | None = None
    youtube_offline_enabled: bool | None = None
    youtube_max_source_minutes: int | None = None
    youtube_max_download_mb: int | None = None
    links_enabled: bool | None = None
    links_max_per_account: int | None = None
    knowledge_enabled: bool | None = None
    knowledge_max_entries: int | None = None
    knowledge_max_kb: int | None = None
    knowledge_max_versions: int | None = None
    privacy_check_enabled: bool | None = None
    help_video_public: bool | None = None
    help_public: bool | None = None
    feedback_enabled: bool | None = None
    feedback_recipient: str | None = None
    source_url: str | None = None
    # Leerer Text = keine Zusatz-Hosts (anders als bei den SMTP-Feldern).
    privacy_check_extra_hosts: str | None = None
    expiry_reminders_enabled: bool | None = None
    expiry_reminder_days: int | None = None
    account_expiry_notice_days: int | None = None
    account_expiry_purge_days: int | None = None
    # Leerer Text = kein Zusatztext.
    account_expiry_note: str | None = None
    backups_enabled: bool | None = None
    backup_retention_days: int | None = None
    # 0 = Kontingent der Person (+10 % und 50 MB).
    backup_max_mb: int | None = None
    backup_max_per_day: int | None = None
    backup_reminders_enabled: bool | None = None
    backups_count_toward_quota: bool | None = None
    autobackup_enabled: bool | None = None
    # 1–365, geprüft in routers/admin.py (BACKUP_LIMITS).
    autobackup_interval_days: int | None = None
    backup_mail_download_link: bool | None = None
    backup_responses_allowed: bool | None = None
    # off/optional/required; ``required`` nur, wenn der handelnde Admin selbst
    # eingerichtet und bestätigt hat (409 MFA_SETUP_FIRST).
    admin_2fa_policy: Literal["off", "optional", "required"] | None = None
    superadmin_2fa_policy: Literal["off", "optional", "required"] | None = None
    # Verwaltung per API
    admin_api_enabled: bool | None = None
    admin_token_max_days: int | None = Field(default=None, ge=1, le=90)
    # 5–480, geprüft in routers/admin.py.
    admin_2fa_window_minutes: int | None = None
    updates_ui_enabled: bool | None = None
    # Zugriffsgrenzen; Wertebereiche in services/throttle.py. Leerer Text bei
    # school_networks = kein Schulnetz.
    limit_login_ip: int | None = None
    limit_login_fail: int | None = None
    limit_iserv_ip: int | None = None
    limit_join_ip: int | None = None
    limit_unlock_ip: int | None = None
    limit_unlock_fail: int | None = None
    limit_responses_join: int | None = None
    limit_responses_read: int | None = None
    limit_responses_fail: int | None = None
    limit_report_ip: int | None = None
    school_net_factor: int | None = None
    school_networks: str | None = None
    limits_observe_only: bool | None = None
    limits_mail_enabled: bool | None = None
    budget_writes: int | None = None
    budget_uploads: int | None = None
    budget_transfers: int | None = None
    budget_links: int | None = None
    budget_group_factor: int | None = None
    budgets_observe_only: bool | None = None
    mail_max_per_day: int | None = None
    mail_max_per_day_group: int | None = None
    traffic_month_mb_user: int | None = None
    traffic_month_mb_group: int | None = None
    traffic_block_enabled: bool | None = None
    # Kein Setting: bestätigt eine neue App-Subdomain, die nicht der Host
    # ist, unter dem das Admin-UI gerade aufgerufen wird.
    confirm_host_mismatch: bool | None = None


class IservTestResult(BaseModel):
    """Ergebnis der Erreichbarkeits-Prüfung (kein Login-Versuch)."""

    ok: bool
    message: str
    authorization_endpoint: str | None = None
    userinfo_endpoint: str | None = None
    jwks_ok: bool = False
    scope_warning: str | None = None


# --- Konten endgültig löschen ---

class PurgeCountsOut(BaseModel):
    pages: int = 0
    page_versions: int = 0
    storage_bytes: int = 0
    folders: int = 0
    tags: int = 0
    shares: int = 0
    responses: int = 0
    scorm_attempts: int = 0
    backups: int = 0
    backup_bytes: int = 0
    transfers_pending_sent: int = 0
    transfers_pending_received: int = 0
    api_tokens: int = 0
    links: int = 0
    knowledge: int = 0


class PurgePreview(PurgeCountsOut):
    """Was das endgültige Löschen eines Kontos mitnimmt."""

    user_id: int
    display_name: str
    # Das muss der Admin zur Bestätigung abtippen (E-Mail bzw. „Konto #<id>“).
    confirm_label: str
    deleted_at: datetime
    purge_at: datetime


class PurgeConfirm(BaseModel):
    confirm: str


class PurgeResultOut(PurgeCountsOut):
    user_id: int
    files_removed: int = 0
    audit_rows_anonymized: int = 0
