"""Repo für ``app_settings`` — Key-Value-Store mit optionaler Verschlüsselung.

Sensible Werte (z. B. ``mail_password``) werden als ``{"enc": "<aes-gcm>"}``
abgelegt; ``get`` und ``set_sensitive`` kümmern sich um die Symmetrie. So
liegt nie Klartext in der DB.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import delete as sa_delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..models import AppSetting
from . import crypto

SENSITIVE_KEYS = {"mail_password", "iserv_client_secret"}

# Einstellungen je Gruppe (ADR 0010): Unter
# diesem Schlüssel hängt ``services/group_settings.py`` die Abweichungen der
# Gruppe an die Sitzung (``db.info``), ``get`` und ``get_many`` lesen sie zuerst.
GROUP_INFO_KEY = "hs_group_settings"
_MISSING = object()

# Das Originalprojekt. Der Verweis darauf ist auf jeder Instanz sichtbar und
# lässt sich über keine Einstellung abschalten.
ORIGINAL_SOURCE_URL = "https://github.com/htmlshare-de/htmlshare"


# Pflicht-Defaults — werden vom Setup-Wizard überschrieben. Die Hosts sind
# bewusst leer: dieselbe Codebasis läuft auf mehreren Instanzen
# auf eigenen Domains, keine darf die Adresse einer anderen erben.
DEFAULTS: dict[str, Any] = {
    "setup_complete": False,
    "share_host": "",
    "pages_host": "",
    "app_name": "HTMLShare",
    "theme_color": "#0d6efd",
    "user_token_invite_ttl_hours": 24 * 7,
    "user_token_reset_ttl_hours": 24 * 7,
    "mail_configured": False,
    # IServ-Anmeldung (ADR 0003). Aus bis der Admin sie einschaltet — eine
    # halb konfigurierte Anbindung soll keinen Anmelde-Knopf zeigen.
    "iserv_enabled": False,
    "iserv_issuer": "",
    "iserv_client_id": "",
    "iserv_autocreate": False,
    "iserv_teacher_markers": "lehrer,teacher,kollegium",
    # Scope für die Gruppen; neu angelegte IServ-Clients: iserv:auth:groups:v1.
    "iserv_groups_scope": "iserv:groups",
    # IServer, die nur im internen Netz stehen (services/safe_fetch.py): ein
    # Host je Zeile. Für sie entfällt die Prüfung „nur öffentliche
    # Adressen“. Leer = keine Ausnahme. Nur Superadmin.
    "iserv_internal_hosts": "",
    # Kontakt der Administration: erscheint in Ablehnungstexten der
    # IServ-Anmeldung. Leer = "die Administration dieser Instanz".
    "admin_contact_name": "",
    "admin_contact_email": "",
    # Speicherkontingent aller Konten ohne eigenen Wert (users.storage_mb
    # IS NULL, Migration 0030). Ersetzt die frühere IServ-Vorgabe.
    "default_storage_mb": 500,
    # Versand an Kolleg:innen (Postkorb), siehe services/transfers.py.
    "transfers_enabled": True,
    "transfer_ttl_days": 30,
    "transfer_max_pending_per_recipient": 50,
    "transfer_max_recipients": 20,
    # Eingaben der Schüler:innen speichern, siehe services/responses.py.
    # Aus, bis der Admin es einschaltet (Datenschutz, ADR 0005).
    "responses_enabled": False,
    "responses_retention_days": 90,
    "responses_max_per_share": 300,
    "responses_max_kb": 64,
    # Selbstregistrierung per Einladungscode (ADR 0006). Aus, bis der Admin
    # sie einschaltet.
    "signup_codes_enabled": False,
    "signup_default_quota_mb": 25,
    # Öffentliche Infoseite statt Anmeldeseite auf "/".
    "landing_enabled": False,
    "landing_share_id": None,
    # Impressum/Datenschutz; leer = keine Seite und kein Link.
    "imprint_text": "",
    "privacy_text": "",
    # Löschfrist für audit_log (IP, User-Agent) in Tagen; 0 = nie löschen.
    # Standard 0, damit bestehende Instanzen sich unverändert verhalten.
    "audit_retention_days": 0,
    # Papierkorb-Frist in Tagen: Seiten, Ordner, Tags und gelöschte Konten
    # werden danach endgültig gelöscht (services/cleanup.py, user_purge.py).
    "cleanup_soft_delete_days": 30,
    # API-Tokens instanzweit. An, damit bestehende Instanzen sich
    # unverändert verhalten; aus = keine neuen Tokens, vorhandene werden
    # abgewiesen, aber nicht gelöscht.
    "api_tokens_enabled": True,
    # MCP-Endpunkt für KI-Assistenten (routers/mcp.py). Aus, bis der Admin
    # ihn einschaltet; wirksam nur zusammen mit api_tokens_enabled.
    "mcp_enabled": False,
    # Skills und Werkzeuge zum Sortieren und Aufräumen über MCP (ADR 0011,
    # services/mcp_skills.py). Aus, bis ein Superadmin sie einschaltet;
    # wirksam nur zusammen mit mcp_enabled.
    "mcp_skills_enabled": False,
    # Partner-Apps (ADR 0008, services/partner_apps.py): Fremd-Apps wie
    # Scormit senden SCORM-Pakete in bestätigte Konten. Aus, bis ein
    # Superadmin sie einschaltet; wirksam nur zusammen mit api_tokens_enabled.
    "partner_apps_enabled": False,
    # SCORM-Pakete (services/scorm.py). Aus, bis
    # der Admin es einschaltet.
    "scorm_enabled": False,
    "scorm_max_upload_mb": 50,
    "scorm_max_scos": 200,
    # Videos als eigene Seiten (services/video.py).
    # Aus, bis ein Superadmin es einschaltet. Größe je Video in MB (1–100).
    "video_enabled": False,
    "video_max_upload_mb": 20,
    # Video-Umwandlung (services/video_jobs.py, ADR 0013). Aus, bis ein Superadmin es einschaltet; je Gruppe abweichend.
    "video_convert_enabled": False,
    "video_convert_max_input_mb": 500,
    "video_convert_max_minutes": 20,
    "video_convert_parallel": 1,
    "video_convert_threads": 1,
    "video_convert_work_max_mb": 2000,
    # YouTube-Seiten (services/youtube.py): Abspielseite mit Zwei-Klick.
    # Aus, bis ein Superadmin es einschaltet; je Gruppe abweichend.
    "youtube_enabled": False,
    # Offline-Kopie (ADR 0014): Server lädt das Video nach Bestätigung der
    # Rechte. Aus, bis ein Superadmin es einschaltet; je Gruppe abweichend.
    "youtube_offline_enabled": False,
    "youtube_max_source_minutes": 60,
    "youtube_max_download_mb": 1500,
    # Datenschutz-Check nach jedem Upload (services/privacy_check.py). An:
    # Er ruft nichts ab, speichert nichts Personenbezogenes und blockiert
    # nichts. Zusatz-Hosts gelten wie share_host/pages_host als eigen
    # (ein Host pro Zeile, z. B. der IServ der Schule).
    "privacy_check_enabled": True,
    # Erklärvideos für Lehrkräfte ohne Anmeldung unter /info/video/<name>
    # (services/help.py). Aus, bis ein Admin es einschaltet; das Admin-Video
    # bleibt immer hinter der Anmeldung.
    "help_video_public": False,
    # Hilfe für Lehrkräfte ohne Anmeldung unter /info/hilfe (services/help.py).
    # Aus, bis ein Superadmin es
    # einschaltet; wirksam nur mit Impressum und Datenschutz
    # (``help.public_active``). Der Admin-Bereich bleibt immer hinter der
    # Anmeldung.
    "help_public": False,
    # Feedback-Knopf (routers/feedback.py). Aus, bis ein Superadmin es einschaltet;
    # den Empfänger trägt jede Instanz selbst ein (ohne ihn kein Versand;
    # bestehende Instanzen behalten die alte Vorgabe, Migration 0052).
    "feedback_enabled": False,
    "feedback_recipient": "",
    # Adresse des Quellcodes auf der Seite /ueber und in den Fußzeilen
    # (AGPL §13). Wer eine veränderte Fassung betreibt, trägt hier die
    # Adresse seines Quellcodes ein; das Originalprojekt bleibt daneben
    # verlinkt. Leer = Originalprojekt.
    "source_url": ORIGINAL_SOURCE_URL,
    "privacy_check_extra_hosts": "",
    # Linksammlung (services/links.py). Aus, bis ein Admin sie einschaltet: Für
    # Vorschaubilder ruft der Renderer fremde Seiten ab. Bestehende Instanzen
    # behalten „an“ (Migration 0053).
    # Obergrenze je Konto zählt Links außerhalb des Papierkorbs (10–5000).
    "links_enabled": False,
    "links_max_per_account": 500,
    # Erinnerungsmail vor dem Ablauf öffentlicher Freigaben und API-Tokens
    # (services/reminders.py). Aus, bis der Admin sie einschaltet; Vorlauf
    # in Tagen (1–60).
    "expiry_reminders_enabled": False,
    "expiry_reminder_days": 7,
    # Befristete Konten (services/account_expiry.py):
    # Vorlauf für Banner und Mail (1–60 Tage), Löschfrist nach der Sperre
    # (14–365 Tage) und ein freier Zusatztext für Banner, Abschiedsseite
    # und Mails (reiner Text, höchstens 1000 Zeichen).
    "account_expiry_notice_days": 14,
    "account_expiry_purge_days": 90,
    "account_expiry_note": "",
    # Sicherung je Konto (services/backups.py).
    # Aus, bis der Admin sie einschaltet.
    # backup_max_mb 0 = Kontingent der Person (+10 % und 50 MB).
    "backups_enabled": False,
    "backup_retention_days": 7,
    "backup_max_mb": 0,
    "backup_max_per_day": 3,
    # Seit Etappe 4: Mail „Sicherung bereit“ nach einer automatischen
    # Sicherung (der Schlüssel heißt aus Kompatibilität weiter so).
    "backup_reminders_enabled": False,
    # Automatische Sicherung: erlaubt ja/nein, Häufigkeit global
    # in Tagen (1–365), Mail mit Download-Link (24 h, ein Download).
    "autobackup_enabled": False,
    "autobackup_interval_days": 30,
    "backup_mail_download_link": False,
    # Gespeicherte Sicherungen (fertige und hochgeladene, noch nicht
    # eingespielte) zählen gegen das Kontingent der Person.
    "backups_count_toward_quota": False,
    # Eingaben der Schüler:innen in Sicherungen erlauben (Entscheidung A).
    # Zusätzlich braucht das Konto das Recht ``feature.responses``.
    "backup_responses_allowed": False,
    # Zwei-Faktor-Anmeldung für den Admin-Bereich (services/mfa.py):
    # off/optional/required. Aus, damit bestehende
    # Instanzen sich unverändert verhalten.
    # Gültigkeit der Bestätigung in Minuten (5–480), gleitend.
    "admin_2fa_policy": "off",
    "admin_2fa_window_minutes": 30,
    # Updates aus dem Admin-Bereich (services/updates.py). Aus, bis der Admin sie
    # einschaltet; ohne Update-Dienst auf dem Host bleibt die Karte leer.
    "updates_ui_enabled": False,
    # Zeitplan für automatische Updates (services/updates.plan_auto). Nur über
    # PUT /api/v1/admin/updates/auto mit frischem TOTP-Code änderbar.
    "auto_update_enabled": False,
    "auto_update_days": [0, 1, 2, 3, 4, 5, 6],  # 0 = Montag … 6 = Sonntag
    "auto_update_time": "16:00",  # Ortszeit (APP_TIMEZONE)
    "auto_update_scope": "patch",  # "patch" = nur Fehlerbehebungen, "all" = alle
    "auto_update_min_age_days": 2,
    # Rollen und Berechtigungen (services/permissions.py, ADR 0009).
    # Richtlinie für Superadmins wie
    # admin_2fa_policy (die gilt seitdem nur für Admins).
    "superadmin_2fa_policy": "off",
    # Token-Grenzen je Rolle; 0 = keine Grenze. Bestandsinstanzen bekommen
    # in Migration 0032 die 0 (wie bisher), Neuinstallationen diese Werte.
    "api_token_max_days_teacher": 365,
    "api_token_max_days_admin": 365,
    "api_token_max_active_teacher": 10,
    "api_token_max_active_admin": 10,
    # Verwaltung per API: aus, bis ein Superadmin sie einschaltet;
    # wirkt nur zusammen mit api_tokens_enabled. Admin-Tokens laufen
    # höchstens so viele Tage (1–90, Pflicht-Ablauf).
    "admin_api_enabled": False,
    "admin_token_max_days": 90,
    # Abgleich Katalog ↔ Matrix beim Start (permissions.sync_code_to_db).
    "permissions_known_keys": [],
    "permissions_new_keys": [],
    # Standard- und Expertenmodus: Modus neuer Konten
    # und die im Standardmodus sichtbaren Anzeige-Punkte. ``None`` = Vorgabe
    # aus ``permissions.UI_ITEMS`` (``standard=True``).
    "ui_mode_default": "standard",
    "ui_standard_items": None,
    # Gruppen (ADR 0010, services/groups.py): eine Instanz für mehrere
    # Schulen und Kurse. Aus, bis ein Superadmin sie einschaltet.
    # ``groups_default_id`` ist die Gruppe für Konten ohne Gruppenbezug
    # (IServ-Selbstanlage, CLI).
    "groups_enabled": False,
    "groups_default_id": None,
    # Zugriffsgrenzen (services/throttle.py):
    # Zahl der Vorgänge je festem Zeitfenster; Schulnetze (eine Adresse oder
    # ein Netz je Zeile) bekommen bei Zählern je Adresse den Faktor.
    "limit_login_ip": 300,
    "limit_login_fail": 10,
    "limit_iserv_ip": 120,
    "limit_join_ip": 100,
    "limit_unlock_ip": 600,
    "limit_unlock_fail": 20,
    "limit_responses_join": 300,
    "limit_responses_read": 300,
    "limit_responses_fail": 20,
    "limit_report_ip": 5,
    "school_net_factor": 10,
    "school_networks": "",
    # Protokoll der Zugriffsgrenzen (services/throttle_log.py): nur
    # beobachten = protokollieren, aber nicht sperren; Tagesmail an die
    # Superadmins, wenn es Treffer gab.
    "limits_observe_only": False,
    "limits_mail_enabled": False,
    # Budget je Konto: ändernde
    # Zugriffe je Konto; je Gruppe das ``budget_group_factor``-Fache. Nach dem
    # Update schreiben die Budgets nur mit (``budgets_observe_only``).
    "budget_writes": 1500,
    "budget_uploads": 300,
    "budget_transfers": 30,
    # Linksammlung: neue Links, geänderte Adressen und „Vorschaubild neu
    # erzeugen“ zusammen — jeder davon kostet einen Durchgang im Renderer.
    "budget_links": 60,
    "budget_group_factor": 20,
    "budgets_observe_only": True,
    # Tagesgrenze für Mails (services/mail_limits.py): Empfänger je
    # Kalendertag, 0 = keine Grenze.
    "mail_max_per_day": 5000,
    "mail_max_per_day_group": 1000,
    # Traffic-Grenze (services/usage_limits.py): MB je Kalendermonat,
    # 0 = keine Grenze; Bremse nur mit dem Schalter.
    "traffic_month_mb_user": 0,
    "traffic_month_mb_group": 0,
    "traffic_block_enabled": False,
    # Statistik (services/usage.py): erster Tag, ab dem access_log vollständig
    # ist. Setzt nur das Aufräumen; nicht in der Maske.
    "access_log_complete_from": "",
}


def _decrypt_if_needed(key: str, value: Any) -> Any:
    """Wenn Wert als ``{"enc": "..."}`` markiert, transparent entschlüsseln."""
    if isinstance(value, dict) and "enc" in value:
        return crypto.decrypt(value["enc"])
    return value


def _group_value(db: Session, key: str) -> Any:
    """Abweichung der Gruppe, mit der diese Sitzung liest, oder ``_MISSING``."""
    overrides = db.info.get(GROUP_INFO_KEY)
    if overrides and key in overrides:
        return overrides[key]
    return _MISSING


def get(db: Session, key: str, default: Any = None) -> Any:
    """Wert lesen. Default kommt aus ``DEFAULTS`` oder dem expliziten Argument.

    Weicht die Gruppe ab, mit der die Sitzung liest, gewinnt deren Wert
    (``services/group_settings.py``).
    """
    own = _group_value(db, key)
    if own is not _MISSING:
        return own
    row =db.execute(select(AppSetting).where(AppSetting.key == key)).scalar_one_or_none()
    if row is None:
        return DEFAULTS.get(key, default)
    return _decrypt_if_needed(key, row.value)


def get_many(db: Session, keys: list[str]) -> dict[str, Any]:
    """Mehrere Keys auf einmal lesen — befüllt fehlende mit ``DEFAULTS``."""
    rows = db.execute(
        select(AppSetting).where(AppSetting.key.in_(keys))
    ).scalars().all()
    out = {key: DEFAULTS.get(key) for key in keys}
    for row in rows:
        out[row.key] = _decrypt_if_needed(row.key, row.value)
    for key in keys:
        own = _group_value(db, key)
        if own is not _MISSING:
            out[key] = own
    return out


def set_value(
    db: Session,
    key: str,
    value: Any,
    *,
    actor_user_id: int | None = None,
) -> None:
    """Schreibe einen Setting-Wert; verschlüsselt sensible Keys automatisch."""
    if key in SENSITIVE_KEYS and value is not None:
        stored = {"enc": crypto.encrypt(str(value))}
    else:
        stored = value if isinstance(value, dict) else {"v": value}
    # UPSERT (Postgres ON CONFLICT DO UPDATE)
    stmt = (
        pg_insert(AppSetting)
        .values(key=key, value=stored, updated_by=actor_user_id)
        .on_conflict_do_update(
            index_elements=[AppSetting.key],
            set_={"value": stored, "updated_by": actor_user_id},
        )
    )
    db.execute(stmt)


def delete(db: Session, key: str) -> None:
    """Setting entfernen; danach gilt wieder der Default aus ``DEFAULTS``."""
    db.execute(sa_delete(AppSetting).where(AppSetting.key == key))


def get_scalar(db: Session, key: str, default: Any = None) -> Any:
    """Lese einen skalaren Wert, der entweder als ``{"v": x}`` oder direkt abgelegt ist."""
    val = get(db, key, default)
    if isinstance(val, dict) and "v" in val:
        return val["v"]
    return val


SOURCE_URL_MAX = 500


def normalize_source_url(value: Any) -> str:
    """Prüft die Adresse des Quellcodes: leer oder ``https://host/…``.

    Wirft ``ValueError`` mit einer Meldung für die Oberfläche.
    """
    from urllib.parse import urlsplit

    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) > SOURCE_URL_MAX or any(ch.isspace() for ch in text):
        raise ValueError("Die Adresse ist zu lang oder enthält Leerzeichen.")
    parts = urlsplit(text)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("Bitte eine Adresse mit https:// angeben oder das Feld leer lassen.")
    return text


def source_url(db: Session) -> str:
    """Adresse des Quellcodes dieser Instanz, nie leer.

    Ohne eigene (gültige) Adresse ist es das Originalprojekt.
    """
    try:
        own = normalize_source_url(get_scalar(db, "source_url", DEFAULTS["source_url"]))
    except ValueError:
        own = ""
    return own or ORIGINAL_SOURCE_URL


def source_context(db: Session) -> dict[str, str | None]:
    """Template-Variablen für ``/ueber`` und die Fußzeilen.

    ``source_original`` ist nur gesetzt, wenn die Instanz eine eigene Adresse
    nennt; dann steht das Originalprojekt zusätzlich daneben.
    """
    url = source_url(db)

    def key(address: str) -> str:
        return address.lower().rstrip("/").removesuffix(".git")

    modified = key(url) != key(ORIGINAL_SOURCE_URL)
    return {
        "source_url": url,
        "source_original": ORIGINAL_SOURCE_URL if modified else None,
    }


def is_setup_complete(db: Session) -> bool:
    """Wird vom Host-Dispatch und vom Wizard-Redirect ausgewertet."""
    return bool(get_scalar(db, "setup_complete", False))


def mark_setup_complete(db: Session, actor_user_id: int | None = None) -> None:
    set_value(db, "setup_complete", True, actor_user_id=actor_user_id)
