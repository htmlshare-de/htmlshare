"""Einstellungen je Gruppe (ADR 0010).

Der Superadmin gibt einer Gruppe für eine feste Liste von Einstellungen
(``SPECS``) einen eigenen Wert. Ohne eigenen Wert folgt die Gruppe der
Instanz. Sind Gruppen ausgeschaltet, ruhen alle Abweichungen.

So wirkt es: Die Abweichungen einer Gruppe hängen als Wörterbuch an der
Datenbank-Sitzung (``db.info``). ``services/settings.py`` schaut beim Lesen
zuerst dort nach. Gesetzt wird das Wörterbuch,

- sobald ein Request sein Konto kennt (``deps.py``) — es gilt die Gruppe des
  angemeldeten Kontos;
- ausdrücklich mit ``scope(db, gid)`` bzw. ``scope_user(db, user)``, wo es um
  ein *anderes* Konto geht: öffentliche Seiten (Konto, dem die Seite gehört),
  Hintergrund-Jobs (je Konto), Partner-Apps, Anmeldung, Einlösen eines Codes.

``instance(db)`` blendet die Abweichungen aus — für die Masken, die die
Werte der Instanz selbst zeigen und ändern.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..exceptions import ValidationError
from ..models import Group, GroupSetting, User
from . import hosts
from . import settings as settings_repo

INFO_KEY = settings_repo.GROUP_INFO_KEY
# Mit welcher Gruppe die Sitzung gerade liest — erspart ``scope_user`` die
# Abfragen, wenn es ohnehin um die Gruppe des angemeldeten Kontos geht.
GID_KEY = "hs_group_settings_gid"
_UNSET = object()

BOOL, INT, CHOICE, TEXT, HOSTS, NETS = "bool", "int", "choice", "text", "hosts", "networks"

EXTRA_HOSTS_MAX = 50


@dataclass(frozen=True)
class Spec:
    section: str
    label: str
    kind: str
    low: int | None = None
    high: int | None = None
    choices: tuple[str, ...] = ()
    max_chars: int | None = None
    hint: str = ""


SECTIONS: tuple[tuple[str, str], ...] = (
    ("transfers", "Postkorb"),
    ("responses", "Eingaben der Schüler:innen"),
    ("signup", "Einladungscodes"),
    ("api", "API-Tokens, KI-Assistent, Partner-Apps"),
    ("scorm", "SCORM-Pakete"),
    ("video", "Videos"),
    ("youtube", "YouTube-Videos"),
    ("links", "Linksammlung"),
    ("knowledge", "Mein Wissen (Wissensspeicher)"),
    ("privacy", "Datenschutz-Prüfung"),
    ("reminders", "Erinnerung vor Ablauf"),
    ("expiry", "Befristete Konten"),
    ("backups", "Sicherung"),
    ("mfa", "Zwei-Faktor für Admins"),
    ("ui", "Oberfläche"),
    ("limits", "Zugriffsgrenzen"),
)

# Wertebereiche wie in der Maske der Instanz (routers/admin.py); ein Test
# hält beide gleich.
SPECS: dict[str, Spec] = {
    # --- Postkorb ---------------------------------------------------------
    "transfers_enabled": Spec("transfers", "Senden an Kolleg:innen erlauben", BOOL),
    "transfer_ttl_days": Spec("transfers", "Abholfrist (Tage)", INT, 1, 365),
    "transfer_max_pending_per_recipient": Spec(
        "transfers", "Offene Sendungen pro Person", INT, 1, 500
    ),
    "transfer_max_recipients": Spec("transfers", "Empfänger:innen pro Sendung", INT, 1, 50),
    # --- Eingaben ---------------------------------------------------------
    "responses_enabled": Spec("responses", "Eingaben speichern erlauben", BOOL),
    "responses_retention_days": Spec("responses", "Aufbewahrung (Tage)", INT, 1, 730),
    "responses_max_per_share": Spec("responses", "Stände je Freigabe", INT, 1, 2000),
    "responses_max_kb": Spec("responses", "Größe eines Stands (KB)", INT, 1, 512),
    # --- Einladungscodes --------------------------------------------------
    "signup_codes_enabled": Spec("signup", "Einladungscodes erlauben", BOOL),
    "signup_default_quota_mb": Spec(
        "signup", "Speicher für Selbstregistrierte (MB)", INT, 1, 10000
    ),
    # --- API --------------------------------------------------------------
    "api_tokens_enabled": Spec("api", "API-Tokens erlauben", BOOL),
    "mcp_enabled": Spec(
        "api", "KI-Assistent (MCP) erlauben", BOOL, hint="Wirkt nur zusammen mit API-Tokens."
    ),
    "partner_apps_enabled": Spec(
        "api", "Partner-Apps erlauben", BOOL, hint="Wirkt nur zusammen mit API-Tokens."
    ),
    "api_token_max_days_teacher": Spec(
        "api", "Höchstlaufzeit Tokens, Lehrkräfte (Tage, 0 = keine Grenze)", INT, 0, 3650
    ),
    "api_token_max_days_admin": Spec(
        "api", "Höchstlaufzeit Tokens, Admins (Tage, 0 = keine Grenze)", INT, 0, 3650
    ),
    "api_token_max_active_teacher": Spec(
        "api", "Aktive Tokens je Konto, Lehrkräfte (0 = keine Grenze)", INT, 0, 1000
    ),
    "api_token_max_active_admin": Spec(
        "api", "Aktive Tokens je Konto, Admins (0 = keine Grenze)", INT, 0, 1000
    ),
    # --- SCORM ------------------------------------------------------------
    "scorm_enabled": Spec("scorm", "SCORM-Pakete erlauben", BOOL),
    "scorm_max_upload_mb": Spec("scorm", "Größe eines Pakets (MB)", INT, 1, 500),
    "scorm_max_scos": Spec("scorm", "Lerneinheiten je Paket", INT, 1, 1000),
    # --- Videos (ADR 0013): Umwandlung je Gruppe abschaltbar ---------------
    "video_convert_enabled": Spec(
        "video", "Videos umwandeln lassen", BOOL,
        hint="Wirkt nur, wenn Videos auf der Instanz erlaubt sind. Belegt Rechenzeit des Servers.",
    ),
    # --- YouTube-Seiten (services/youtube.py) -------------------------------
    "youtube_enabled": Spec(
        "youtube", "YouTube-Videos teilen", BOOL,
        hint="Abspielseite mit Zwei-Klick: Bis zum Klick geht nichts an YouTube.",
    ),
    "youtube_offline_enabled": Spec(
        "youtube", "YouTube-Videos offline vorhalten", BOOL,
        hint="Der Server lädt ein Video nach Bestätigung der Rechte herunter. "
             "Wirkt nur, wenn YouTube-Videos an sind und der Dienst ytfetch läuft.",
    ),
    # --- Linksammlung -----------------------------------------------------
    "links_enabled": Spec("links", "Linksammlung erlauben", BOOL),
    "links_max_per_account": Spec("links", "Links je Konto", INT, 10, 5000),
    "knowledge_enabled": Spec("knowledge", "Mein Wissen (Wissensspeicher) erlauben", BOOL),
    "knowledge_max_entries": Spec("knowledge", "Einträge je Konto", INT, 10, 5000),
    "knowledge_max_kb": Spec("knowledge", "Größe eines Textes (KB)", INT, 1, 256),
    # --- Datenschutz-Prüfung ----------------------------------------------
    "privacy_check_enabled": Spec("privacy", "Datenschutz-Prüfung nach dem Hochladen", BOOL),
    "privacy_check_extra_hosts": Spec(
        "privacy", "Eigene Hosts (einer pro Zeile)", HOSTS,
        hint="Zum Beispiel der IServ der Schule. Ersetzt die Liste der Instanz.",
    ),
    # --- Erinnerung vor Ablauf ----------------------------------------------
    "expiry_reminders_enabled": Spec(
        "reminders", "Erinnerungsmail vor dem Ablauf von Freigaben und Tokens", BOOL
    ),
    "expiry_reminder_days": Spec("reminders", "Vorlauf (Tage)", INT, 1, 60),
    # --- Befristete Konten -------------------------------------------------
    "account_expiry_notice_days": Spec("expiry", "Vorlauf für Hinweis und Mail (Tage)", INT, 1, 60),
    "account_expiry_purge_days": Spec("expiry", "Löschfrist nach der Sperre (Tage)", INT, 14, 365),
    "account_expiry_note": Spec("expiry", "Zusatztext", TEXT, max_chars=1000),
    # --- Sicherung ---------------------------------------------------------
    "backups_enabled": Spec("backups", "Sicherung des eigenen Kontos erlauben", BOOL),
    "autobackup_enabled": Spec(
        "backups", "Automatische Sicherung erlauben", BOOL,
        hint="Wirkt nur zusammen mit der Sicherung.",
    ),
    "backup_reminders_enabled": Spec("backups", "Mail „Sicherung bereit“", BOOL),
    "backup_mail_download_link": Spec("backups", "Download-Link in der Mail", BOOL),
    "backups_count_toward_quota": Spec("backups", "Sicherungen zählen zum Speicher", BOOL),
    "backup_responses_allowed": Spec("backups", "Eingaben in Sicherungen erlauben", BOOL),
    "backup_retention_days": Spec("backups", "Aufbewahrung (Tage)", INT, 1, 30),
    "backup_max_mb": Spec("backups", "Größe einer Sicherung (MB, 0 = Kontingent)", INT, 0, 10240),
    "backup_max_per_day": Spec("backups", "Sicherungen je Person in 24 Stunden", INT, 1, 20),
    "autobackup_interval_days": Spec(
        "backups", "Abstand der automatischen Sicherung (Tage)", INT, 1, 365
    ),
    # --- Zwei-Faktor -------------------------------------------------------
    "admin_2fa_policy": Spec(
        "mfa", "Zwei-Faktor-Anmeldung für Admins", CHOICE,
        choices=("off", "optional", "required"),
    ),
    "admin_2fa_window_minutes": Spec("mfa", "Gültigkeit der Bestätigung (Minuten)", INT, 5, 480),
    # --- Oberfläche --------------------------------------------------------
    "ui_mode_default": Spec(
        "ui", "Modus neuer Konten", CHOICE, choices=("standard", "expert")
    ),
    # --- Zugriffsgrenzen ---------------------------------------------------
    "school_networks": Spec(
        "limits", "Schulnetz (eine Adresse oder ein Netz je Zeile)", NETS,
        hint="Ausgangsadressen der Schule, z. B. 203.0.113.7 oder 203.0.113.0/24. "
        "Für sie gelten die Grenzen je Adresse mit dem Faktor der Instanz. "
        "Kommt zu den Netzen der Instanz hinzu.",
    ),
    # Budget je Konto. Wertebereiche
    # wie ``throttle.BUDGETS``; ein Test hält beide gleich.
    "budget_writes": Spec("limits", "Änderungen je Konto in 5 Minuten", INT, 100, 50000),
    "budget_uploads": Spec("limits", "Uploads je Konto pro Stunde", INT, 20, 10000),
    "budget_links": Spec("limits", "Neue Links je Konto pro Stunde", INT, 5, 5000),
    "budget_transfers": Spec(
        "limits", "Sendungen im Postkorb je Konto pro Stunde", INT, 5, 1000,
        hint="Für alle Konten der Gruppe zusammen gilt das Vielfache mit dem Faktor der Instanz.",
    ),
    # Tagesgrenze für Mails; Wertebereich wie ``throttle.MAIL_LIMITS``.
    "mail_max_per_day_group": Spec(
        "limits", "Mails je Tag, je Gruppe", INT, 0, 100000,
        hint="Empfänger je Kalendertag für diese Gruppe; 0 = keine Grenze.",
    ),
    # Traffic-Grenze je Kalendermonat; Wertebereich wie ``usage_limits.LIMITS``.
    "traffic_month_mb_user": Spec(
        "limits", "Traffic je Konto und Monat (MB)", INT, 0, 10_000_000,
        hint="Ausgelieferte Seiten je Konto; 0 = keine Grenze. Bei 80 % und 100 % kommt eine Mail.",
    ),
    "traffic_month_mb_group": Spec(
        "limits", "Traffic je Gruppe und Monat (MB)", INT, 0, 100_000_000,
        hint="Alle Konten der Gruppe zusammen; 0 = keine Grenze.",
    ),
    "traffic_block_enabled": Spec(
        "limits", "An der Traffic-Grenze bremsen", BOOL,
        hint="Aus: nur warnen. An: Seiten über der Grenze zeigen bis Monatsende einen Hinweis.",
    ),
}

KEYS = frozenset(SPECS)

# Bewusst instanzweit. Ein Test verlangt, dass jeder Schlüssel
# aus ``settings.DEFAULTS`` hier oder in ``SPECS`` steht — wer eine neue
# Einstellung anlegt, muss sich entscheiden.
INSTANCE_ONLY = frozenset(
    {
        # Einrichtung, Hosts, Mail, Erscheinungsbild, Texte, Startseite
        "setup_complete", "share_host", "pages_host", "app_name", "theme_color",
        "mail_configured", "landing_enabled", "landing_share_id",
        "imprint_text", "privacy_text", "help_video_public", "help_public",
        # Feedback-Knopf
        "feedback_enabled", "feedback_recipient",
        # Link auf den Quellcode (AGPL §13): gilt für die ganze Instanz
        "source_url",
        # Skills und Aufräum-Werkzeuge über MCP (ADR 0011): ein Schalter für
        # die Instanz; ob ein Konto MCP nutzen darf, regelt weiter mcp_enabled.
        "mcp_skills_enabled",
        # Videos als eigene Seiten: vorerst
        # ein Schalter für die Instanz; je Konto regelt es das Recht feature.video.
        "video_enabled", "video_max_upload_mb",
        # Video-Umwandlung: Rechenzeit und Platte gehören der Instanz; je
        # Gruppe gibt es nur den Schalter video_convert_enabled (SPECS).
        "video_convert_max_input_mb", "video_convert_max_minutes", "video_convert_parallel",
        "video_convert_threads", "video_convert_work_max_mb",
        # Offline-Kopie von YouTube: Grenzen gehören der Instanz; je Gruppe
        # gibt es nur den Schalter youtube_offline_enabled (SPECS).
        "youtube_max_source_minutes", "youtube_max_download_mb",
        # Wissensspeicher: Zahl der Versionen je Eintrag gilt für die Instanz.
        "knowledge_max_versions",
        # Ausnahmeliste interner IServer (services/safe_fetch.py)
        "iserv_internal_hosts",
        # Fristen der Einladungs- und Rücksetz-Links
        "user_token_invite_ttl_hours", "user_token_reset_ttl_hours",
        # IServ der Instanz (Etappe B) und ihre Ansprechperson
        "iserv_enabled", "iserv_issuer", "iserv_client_id", "iserv_autocreate",
        "iserv_teacher_markers", "iserv_groups_scope",
        "admin_contact_name", "admin_contact_email",
        # Vorgabe der Instanz; je Gruppe: Spalte ``groups.default_storage_mb``
        "default_storage_mb",
        # Löschfristen aus der Datenschutzerklärung der Instanz
        "audit_retention_days", "cleanup_soft_delete_days",
        # Betrieb und Superadmins
        "updates_ui_enabled", "superadmin_2fa_policy",
        "auto_update_enabled", "auto_update_days", "auto_update_time",
        "auto_update_scope", "auto_update_min_age_days",
        "admin_api_enabled", "admin_token_max_days",
        # Rechte-Matrix und Standardmodus
        "permissions_known_keys", "permissions_new_keys", "ui_standard_items",
        # Gruppen selbst
        "groups_enabled", "groups_default_id",
        # Zugriffsgrenzen: Zahlen und Faktor gelten für die ganze Instanz;
        # je Gruppe gibt es nur das Schulnetz (``school_networks`` in SPECS).
        "limit_login_ip",
        "limit_login_fail",
        "limit_iserv_ip",
        "limit_join_ip",
        "limit_unlock_ip",
        "limit_unlock_fail",
        "limit_responses_join",
        "limit_responses_read",
        "limit_responses_fail",
        "limit_report_ip",
        "school_net_factor",
        "limits_observe_only", "limits_mail_enabled",
        # Budget je Konto: Faktor und „nur beobachten“ gelten für die Instanz.
        "budget_group_factor", "budgets_observe_only",
        # Tagesgrenze für Mails: die Summe der Instanz.
        "mail_max_per_day",
        # Statistik: Stand des Aufräumens.
        "access_log_complete_from",
    }
)

CHOICE_LABELS = {
    "off": "aus",
    "optional": "freiwillig",
    "required": "Pflicht",
    "standard": "Standardmodus",
    "expert": "Expertenmodus",
}


# --- Lesen --------------------------------------------------------------------


def groups_on(db: Session) -> bool:
    return bool(settings_repo.get_scalar(db, "groups_enabled", False))


def overrides(db: Session, gid: int | None) -> dict[str, Any]:
    """Abweichungen der Gruppe als ``{key: {"v": wert}}``; leer ohne Gruppen."""
    if gid is None or not groups_on(db):
        return {}
    rows = db.execute(
        select(GroupSetting.key, GroupSetting.value).where(GroupSetting.group_id == gid)
    ).all()
    return {key: value for key, value in rows if key in KEYS}


def apply(db: Session, gid: int | None) -> None:
    """Ab jetzt liest diese Sitzung mit den Abweichungen der Gruppe."""
    db.info[INFO_KEY] = overrides(db, gid)
    db.info[GID_KEY] = gid


def apply_user(db: Session, user: User | None) -> None:
    apply(db, user.group_id if user is not None else None)


def group_id_of(db: Session, user_id: int | None) -> int | None:
    if user_id is None or not groups_on(db):
        return None
    return db.execute(select(User.group_id).where(User.id == user_id)).scalar_one_or_none()


def apply_user_id(db: Session, user_id: int | None) -> None:
    apply(db, group_id_of(db, user_id))


def user_filter(gid: int | None, excluded: list[int]):
    """Bedingung auf ``User`` für eine Partition aus ``partitions``; ``None`` = alle."""
    if gid is not None:
        return User.group_id == gid
    if not excluded:
        return None
    return or_(User.group_id.is_(None), User.group_id.notin_(excluded))


@contextmanager
def scope(db: Session, gid: int | None) -> Iterator[None]:
    """Vorübergehend mit den Werten einer (anderen) Gruppe lesen."""
    if db.info.get(GID_KEY, _UNSET) == gid:
        yield  # liest schon mit dieser Gruppe
        return
    before = {k: db.info[k] for k in (INFO_KEY, GID_KEY) if k in db.info}
    db.info[INFO_KEY] = overrides(db, gid)
    db.info[GID_KEY] = gid
    try:
        yield
    finally:
        db.info.pop(INFO_KEY, None)
        db.info.pop(GID_KEY, None)
        db.info.update(before)


@contextmanager
def scope_user(db: Session, user: User | None) -> Iterator[None]:
    with scope(db, user.group_id if user is not None else None):
        yield


@contextmanager
def scope_user_id(db: Session, user_id: int | None) -> Iterator[None]:
    with scope(db, group_id_of(db, user_id)):
        yield


@contextmanager
def instance(db: Session) -> Iterator[None]:
    """Die Werte der Instanz lesen, ohne Abweichung einer Gruppe."""
    with scope(db, None):
        yield


def group_ids_with(db: Session, *keys: str) -> list[int]:
    """Gruppen, die bei einem dieser Schlüssel abweichen (für Jobs)."""
    if not groups_on(db):
        return []
    stmt = select(GroupSetting.group_id).distinct()
    if keys:
        stmt = stmt.where(GroupSetting.key.in_(keys))
    return sorted(db.execute(stmt).scalars().all())


def partitions(db: Session, *keys: str) -> list[tuple[int | None, list[int]]]:
    """Für Jobs, die nach einer Frist aufräumen: ``(gid, ausgenommen)``.

    Zuerst ``(None, [abweichende Gruppen])`` — alle Konten, die der Instanz
    folgen —, danach je abweichender Gruppe ``(gid, [])``.
    """
    special = group_ids_with(db, *keys)
    return [(None, special)] + [(gid, []) for gid in special]


def each_partition(db: Session, *keys: str) -> Iterator[Any]:
    """Für Jobs über alle Konten: je Partition einmal durchlaufen.

    Setzt die Werte der Partition an die Sitzung und liefert die passende
    Bedingung auf ``User`` (``None`` = alle Konten). Ohne ``keys`` zählt jede
    Gruppe mit irgendeiner Abweichung als eigene Partition. Am Ende gelten
    wieder die Werte der Instanz.
    """
    try:
        for gid, excluded in partitions(db, *keys):
            db.info[INFO_KEY] = overrides(db, gid)
            # Kein GID_KEY: Die Partition „Instanz“ umfasst mehrere Gruppen.
            db.info.pop(GID_KEY, None)
            yield user_filter(gid, excluded)
    finally:
        db.info.pop(INFO_KEY, None)
        db.info.pop(GID_KEY, None)


def any_scope(db: Session, predicate) -> bool:
    """Gilt ``predicate(db)`` für die Instanz oder für irgendeine Gruppe?"""
    for gid in [None, *group_ids_with(db)]:
        with scope(db, gid):
            if predicate(db):
                return True
    return False


def scoped_or_any(db: Session, predicate) -> bool:
    """Für Zugänge, die das Konto erst später kennen (Token, OAuth, Partner).

    Liest die Sitzung schon mit einer Gruppe, zählt deren Wert. Sonst genügt
    es, dass ``predicate`` für die Instanz oder irgendeine Gruppe gilt — die
    genaue Prüfung folgt, sobald das Konto feststeht.
    """
    if GID_KEY in db.info:
        return bool(predicate(db))
    return any_scope(db, predicate)


# --- Beschreiben und Schreiben ------------------------------------------------


def _unwrap(value: Any) -> Any:
    return value["v"] if isinstance(value, dict) and "v" in value else value


def describe(db: Session, group: Group) -> dict:
    """Alle Einstellungen mit Wert der Instanz, Abweichung und wirksamem Wert."""
    own = {
        key: _unwrap(value)
        for key, value in db.execute(
            select(GroupSetting.key, GroupSetting.value).where(GroupSetting.group_id == group.id)
        ).all()
        if key in KEYS
    }
    with instance(db):
        base = {key: settings_repo.get_scalar(db, key) for key in SPECS}
    items = []
    for key, spec in SPECS.items():
        items.append(
            {
                "key": key,
                "section": spec.section,
                "label": spec.label,
                "kind": spec.kind,
                "low": spec.low,
                "high": spec.high,
                "choices": [
                    {"value": c, "label": CHOICE_LABELS.get(c, c)} for c in spec.choices
                ],
                "max_chars": spec.max_chars,
                "hint": spec.hint,
                "instance": base[key],
                "value": own.get(key),
                "overridden": key in own,
                "effective": own[key] if key in own else base[key],
            }
        )
    return {
        "group_id": group.id,
        "name": group.name,
        "sections": [{"key": k, "label": label} for k, label in SECTIONS],
        "items": items,
        "overridden_count": len(own),
    }


def count_by_group(db: Session, group_ids: list[int]) -> dict[int, int]:
    if not group_ids:
        return {}
    out: dict[int, int] = {}
    rows = db.execute(
        select(GroupSetting.group_id, GroupSetting.key).where(
            GroupSetting.group_id.in_(group_ids)
        )
    ).all()
    for gid, key in rows:
        if key in KEYS:
            out[gid] = out.get(gid, 0) + 1
    return out


def clean(key: str, value: Any) -> Any:
    """Wert prüfen und in die gespeicherte Form bringen; 422 bei Fehlern."""
    spec = SPECS.get(key)
    if spec is None:
        raise ValidationError(
            f"„{key}“ lässt sich je Gruppe nicht einstellen.", field=key
        )
    if spec.kind == BOOL:
        if not isinstance(value, bool):
            raise ValidationError(f"{spec.label}: bitte „ein“ oder „aus“ wählen.", field=key)
        return value
    if spec.kind == INT:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValidationError(f"{spec.label}: bitte eine ganze Zahl eingeben.", field=key)
        if not (spec.low <= value <= spec.high):
            raise ValidationError(
                f"{spec.label}: bitte einen Wert zwischen {spec.low} und {spec.high} eingeben.",
                field=key,
            )
        return value
    if spec.kind == CHOICE:
        if value not in spec.choices:
            raise ValidationError(f"{spec.label}: unbekannte Auswahl.", field=key)
        return value
    if not isinstance(value, str):
        raise ValidationError(f"{spec.label}: bitte Text eingeben.", field=key)
    if spec.kind == TEXT:
        text = "\n".join(value.splitlines()).strip()
        if spec.max_chars and len(text) > spec.max_chars:
            raise ValidationError(
                f"{spec.label}: höchstens {spec.max_chars} Zeichen.", field=key
            )
        return text
    if spec.kind == NETS:
        from . import throttle  # spät: vermeidet einen Import-Kreis

        return throttle.clean_networks(value, key)
    # HOSTS: ein Host pro Zeile, geprüft wie share_host.
    from . import privacy_check  # spät: vermeidet einen Import-Kreis

    entries = privacy_check.parse_extra_hosts(value)
    if len(entries) > EXTRA_HOSTS_MAX:
        raise ValidationError(f"Höchstens {EXTRA_HOSTS_MAX} Hosts.", field=key)
    out = []
    for entry in entries:
        try:
            out.append(hosts.normalize_host(entry, key))
        except ValidationError as exc:
            raise ValidationError(
                f"„{entry[:80]}“ ist kein gültiger Host. Bitte je Zeile nur einen "
                "Hostnamen eintragen, ohne https://, Pfad oder Port.",
                field=key,
            ) from exc
    return "\n".join(out)


def save(
    db: Session, group: Group, data: dict[str, Any], *, actor_id: int | None
) -> dict[str, dict]:
    """Abweichungen setzen (``None`` = wieder wie Instanz). Gibt Änderungen zurück."""
    rows = {
        row.key: row
        for row in db.execute(
            select(GroupSetting).where(GroupSetting.group_id == group.id)
        ).scalars()
    }
    changes: dict[str, dict] = {}
    for key, raw in data.items():
        if key not in SPECS:
            raise ValidationError(
                f"„{key}“ lässt sich je Gruppe nicht einstellen.", field=key
            )
        row = rows.get(key)
        old = _unwrap(row.value) if row is not None else None
        if raw is None:
            if row is not None:
                db.delete(row)
                changes[key] = {"old": old, "new": None}
            continue
        value = clean(key, raw)
        if row is None:
            db.add(GroupSetting(group_id=group.id, key=key, value={"v": value}, updated_by=actor_id))
            changes[key] = {"old": None, "new": value}
        elif old != value:
            row.value = {"v": value}
            row.updated_by = actor_id
            changes[key] = {"old": old, "new": value}
    db.flush()
    return changes
