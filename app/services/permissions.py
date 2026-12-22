"""Rechte-Katalog und wirksame Rechte (ADR 0009).

Drei feste Rollen:

- ``superadmin`` betreibt die Installation und hat **immer alle** Rechte.
- ``admin`` verwaltet die Instanz (Konten, Codes, Instanz-Einstellungen).
- ``teacher`` nutzt die freigegebenen Funktionen.

Quelle der Wahrheit:

- **Code** (``CATALOG``): welche Rechte es gibt, an welche Rolle sie höchstens
  vergebbar sind (``min_role``), welcher Instanz-Schalter sie nach außen
  begrenzt (``setting``) und welche Rollen sie standardmäßig haben.
- **DB** ``role_scopes``: welche Rolle welches Recht hat (nur ``admin`` und
  ``teacher``; Superadmin steht nie in der Tabelle).
- **DB** ``user_permissions``: Abweichung je Konto — kein Eintrag = folgt
  der Rolle (Muster „Vorgabe mit Abweichung“ wie beim Speicher).

Wirksam in der Oberfläche: Schalter an **und** Recht. Bei Tokens zusätzlich
``token.scopes ∩ wirksame Rechte`` („Bounded by Role“).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import ApiToken, GroupDeniedPermission, RoleScope, User, UserPermission
from . import settings as settings_repo

# --- Rollen -------------------------------------------------------------------

ROLES = ("superadmin", "admin", "teacher")
STAFF_ROLES = frozenset({"superadmin", "admin"})
# Rollen mit Zeilen in ``role_scopes`` — Superadmin hat implizit alles.
MATRIX_ROLES = ("admin", "teacher")
ROLE_RANK = {"teacher": 0, "admin": 1, "superadmin": 2}
ROLE_LABELS = {"superadmin": "Superadmin", "admin": "Admin", "teacher": "Lehrkraft"}

GROUPS = ("feature", "api", "admin", "system")
GROUP_LABELS = {
    "feature": "Funktionen",
    "api": "API-Tokens",
    "admin": "Verwaltung",
    "system": "System (nur Superadmin)",
}

WILDCARD = "*"


def rank(role: str | None) -> int:
    return ROLE_RANK.get(role or "", -1)


def is_staff(role: str | None) -> bool:
    return role in STAFF_ROLES


# --- Katalog ------------------------------------------------------------------

T = "teacher"
A = "admin"
S = "superadmin"


@dataclass(frozen=True)
class Permission:
    key: str
    group: str
    label: str
    min_role: str = T
    defaults: frozenset = field(default_factory=frozenset)
    # Instanz-Schalter als äußere Grenze (Schlüssel in ``app_settings``).
    setting: str | None = None
    # Grundfunktion: immer an, nur Anzeige in der Matrix.
    locked: bool = False
    # Admin-Scope: wirkt nur bei ``admin_api_enabled``, nie über ``*``.
    admin_scope: bool = False
    # Recht(e), das/die das Konto für diesen Admin-Scope zusätzlich braucht.
    requires: tuple[str, ...] = ()


_TA = frozenset({T, A})
_A = frozenset({A})
_NONE: frozenset = frozenset()

_ENTRIES: list[Permission] = [
    # --- Funktionen ----------------------------------------------------------
    Permission("feature.pages", "feature", "Seiten hochladen, HTML einfügen, Versionen",
               defaults=_TA, locked=True),
    Permission("feature.folders_tags", "feature", "Ordner und Tags", defaults=_TA),
    Permission("feature.shares", "feature",
               "Freigaben (öffentlich, mit Passwort, mit Ablauf)", defaults=_TA),
    Permission("feature.custom_slug", "feature", "Eigene Freigabe-Adresse", defaults=_TA),
    Permission("feature.stats", "feature", "Statistik der Aufrufe", defaults=_TA),
    Permission("feature.export_import", "feature", "Export, Import und Pakete", defaults=_TA),
    Permission("feature.github", "feature", "GitHub-Anbindung", defaults=_TA),
    Permission("feature.transfers", "feature", "Postkorb (an Kolleg:innen senden)",
               defaults=_TA, setting="transfers_enabled"),
    Permission("feature.responses", "feature", "Eingaben der Schüler:innen speichern",
               defaults=_TA, setting="responses_enabled"),
    Permission("feature.scorm", "feature", "SCORM-Pakete", defaults=_TA, setting="scorm_enabled"),
    # Videos als eigene Seiten.
    Permission("feature.video", "feature", "Videos hochladen", defaults=_TA,
               setting="video_enabled"),
    # Video-Umwandlung (ADR 0013). Wirkt nur zusammen
    # mit feature.video (services/video_jobs.allowed).
    Permission("feature.video_convert", "feature", "Videos umwandeln lassen", defaults=_TA,
               setting="video_convert_enabled"),
    # YouTube-Videos als eigene Seiten mit Zwei-Klick (services/youtube.py).
    Permission("feature.youtube", "feature", "YouTube-Videos teilen", defaults=_TA,
               setting="youtube_enabled"),
    # Offline-Kopie von YouTube-Videos (ADR 0014), nur mit feature.youtube.
    Permission("feature.youtube_offline", "feature", "YouTube-Videos offline vorhalten",
               defaults=_TA, setting="youtube_offline_enabled"),
    Permission("feature.backups", "feature", "Sicherung des eigenen Kontos",
               defaults=_TA, setting="backups_enabled"),
    Permission("feature.autobackup", "feature", "Automatische Sicherung",
               defaults=_TA, setting="autobackup_enabled"),
    Permission("feature.ki_prompt", "feature", "KI-Prompt für Seiten", defaults=_TA),
    Permission("feature.previews", "feature", "Vorschaubilder im Dashboard", defaults=_TA),
    # Linksammlung.
    Permission("feature.links", "feature", "Linksammlung", defaults=_TA,
               setting="links_enabled"),
    # Wissensspeicher (ADR 0015).
    Permission("feature.knowledge", "feature", "Mein Wissen (Wissensspeicher)", defaults=_TA,
               setting="knowledge_enabled"),
    # Feedback-Knopf.
    Permission("feature.feedback", "feature", "Feedback", defaults=_TA,
               setting="feedback_enabled"),
    # --- API-Tokens ----------------------------------------------------------
    Permission("tokens.create", "api", "API-Tokens anlegen", defaults=_TA,
               setting="api_tokens_enabled"),
    Permission("tokens.mcp", "api", "KI-Assistent verbinden (MCP, OAuth)", defaults=_TA,
               setting="mcp_enabled"),
    # Partner-Apps (ADR 0008): eine bestätigte Partner-App darf für das Konto
    # SCORM-Pakete anlegen bzw. aktualisieren.
    Permission("tokens.partner", "api",
               "Partner-Apps (z. B. Scormit) dürfen SCORM-Pakete in dieses Konto senden",
               defaults=_TA, setting="partner_apps_enabled"),
    Permission("pages:read", "api", "Scope: Seiten auflisten und lesen", defaults=_TA),
    Permission("pages:write", "api", "Scope: Seiten anlegen, ändern, löschen", defaults=_TA),
    Permission("pages:upload", "api", "Scope: nur neue Version hochladen", defaults=_TA),
    Permission("folders:read", "api", "Scope: Ordner lesen", defaults=_TA),
    Permission("folders:write", "api", "Scope: Ordner anlegen, ändern, löschen", defaults=_TA),
    Permission("links:read", "api", "Scope: Linksammlung lesen", defaults=_TA),
    Permission("links:write", "api", "Scope: Links und Link-Ordner anlegen, ändern, löschen",
               defaults=_TA),
    Permission("knowledge:read", "api", "Scope: Mein Wissen lesen", defaults=_TA),
    Permission("knowledge:write", "api",
               "Scope: Mein Wissen schreiben (Vorschläge, nie bestätigen oder löschen)",
               defaults=_TA),
    Permission("tags:read", "api", "Scope: Tags lesen", defaults=_TA),
    Permission("tags:write", "api", "Scope: Tags anlegen, ändern, löschen", defaults=_TA),
    Permission("stats:read", "api", "Scope: Statistik abrufen", defaults=_TA),
    Permission("transfers:read", "api", "Scope: Postkorb einsehen (nur Browser)", defaults=_TA),
    Permission("transfers:write", "api", "Scope: Postkorb senden/annehmen (nur Browser)",
               defaults=_TA),
    # Admin-Scopes — Standard aus, Superadmin gibt sie der Rolle Admin frei.
    Permission("users:admin", "api", "Admin-Scope: Konten verwalten", min_role=A,
               admin_scope=True, requires=("admin.users",), setting="admin_api_enabled"),
    Permission("permissions:admin", "api", "Admin-Scope: Berechtigungen verwalten", min_role=A,
               admin_scope=True, requires=("admin.permissions",), setting="admin_api_enabled"),
    Permission("settings:admin", "api", "Admin-Scope: Instanz-Einstellungen", min_role=A,
               admin_scope=True, requires=("admin.settings",), setting="admin_api_enabled"),
    Permission("audit:read", "api", "Admin-Scope: Audit-Log lesen", min_role=A,
               admin_scope=True, requires=("admin.audit",), setting="admin_api_enabled"),
    Permission("signups:admin", "api", "Admin-Scope: Einladungscodes", min_role=A,
               admin_scope=True, requires=("admin.signup_codes",), setting="admin_api_enabled"),
    Permission("notices:admin", "api",
               "Admin-Scope: Nutzungsbedingungen, Banner, Info-Mail", min_role=A,
               admin_scope=True, requires=("admin.communication",), setting="admin_api_enabled"),
    Permission("system:admin", "api", "Admin-Scope: System-Einstellungen und Wartung",
               min_role=S, admin_scope=True, requires=("system.settings",),
               setting="admin_api_enabled"),
    # --- Verwaltung ----------------------------------------------------------
    Permission("admin.users", "admin", "Lehrkräfte einladen, bearbeiten, sperren",
               min_role=A, defaults=_A),
    Permission("admin.user_permissions", "admin", "Rechte einzelner Lehrkräfte abweichen lassen",
               min_role=A, defaults=_A),
    Permission("admin.signup_codes", "admin", "Einladungscodes verwalten", min_role=A,
               defaults=_A, setting="signup_codes_enabled"),
    Permission("admin.permissions", "admin", "Berechtigungen der Lehrkräfte (Matrix, Grenzen)",
               min_role=A, defaults=_A),
    Permission("admin.audit", "admin", "Audit-Log lesen", min_role=A, defaults=_A),
    Permission("admin.settings", "admin", "Instanz-Einstellungen", min_role=A, defaults=_A),
    Permission("admin.communication", "admin", "Nutzungsbedingungen, Banner, Info-Mail",
               min_role=A, defaults=_A),
    Permission("admin.partner_links", "admin",
               "Zuordnungen von Partner-Apps zu Konten bestätigen, ablehnen, trennen",
               min_role=A, defaults=_A, setting="partner_apps_enabled"),
    # Gruppen, Etappe B: was der Admin am IServ der eigenen Gruppe regelt —
    # Selbstanlage, zugelassene Rollen, Ansprechperson. Adresse und
    # Zugangsdaten bleiben beim Superadmin (``system.groups``).
    Permission("admin.group_settings", "admin",
               "IServ der eigenen Gruppe: Selbstanlage, zugelassene Rollen, Ansprechperson",
               min_role=A, defaults=_A, setting="groups_enabled"),
    # „Seite melden“: Meldungen der
    # eigenen Gruppe bearbeiten und einzelne Freigaben sperren.
    Permission("admin.reports", "admin",
               "Meldungen bearbeiten und Freigaben sperren", min_role=A, defaults=_A),
    Permission("admin.statistics", "admin",
               "Statistik: Last und Traffic der Gruppe ansehen", min_role=A, defaults=_A),
    Permission("admin.content_others", "admin",
               "Inhalte anderer Konten einsehen und bearbeiten (nie per Token)", min_role=A),
    # --- System (nur Superadmin) --------------------------------------------
    Permission("system.settings", "system",
               "System-Einstellungen (Hosts, Mail, IServ, Schalter, 2FA)", min_role=S),
    Permission("system.permissions", "system",
               "Berechtigungen der Admins und Abweichungen an Admin-Konten", min_role=S),
    Permission("system.superadmins", "system", "Superadmins ernennen und verwalten", min_role=S),
    Permission("system.updates", "system", "Updates starten", min_role=S,
               setting="updates_ui_enabled"),
    Permission("system.maintenance", "system", "Wartung (Vorschaubilder, Aufräumen)", min_role=S),
    Permission("system.partner_apps", "system",
               "Partner-Apps anlegen, Schlüssel erneuern, widerrufen", min_role=S),
    # Gruppen (ADR 0010): ohne dieses Recht sieht ein Konto nur die eigene Gruppe.
    Permission("system.groups", "system",
               "Gruppen anlegen, ändern, löschen; Konten umhängen; alle Gruppen sehen",
               min_role=S, setting="groups_enabled"),
]

CATALOG: dict[str, Permission] = {p.key: p for p in _ENTRIES}


def all_keys() -> set[str]:
    return set(CATALOG)


def is_known(key: str) -> bool:
    return key in CATALOG


def get(key: str) -> Permission:
    return CATALOG[key]


def label_of(key: str) -> str:
    entry = CATALOG.get(key)
    return entry.label if entry else key


def api_scope_keys() -> set[str]:
    """Alles, was ein Token tragen kann (``<resource>:<action>``)."""
    return {k for k, p in CATALOG.items() if p.group == "api" and ":" in k}


def admin_scope_keys() -> set[str]:
    return {k for k, p in CATALOG.items() if p.admin_scope}


def grantable_to(key: str, role: str) -> bool:
    entry = CATALOG.get(key)
    return entry is not None and rank(role) >= rank(entry.min_role)


def default_keys_for_role(role: str) -> set[str]:
    if role == S:
        return all_keys()
    return {k for k, p in CATALOG.items() if role in p.defaults and grantable_to(k, role)}


def locked_keys() -> set[str]:
    return {k for k, p in CATALOG.items() if p.locked}


# --- Instanz-Schalter -------------------------------------------------------


def available(db: Session, key: str) -> bool:
    """Ist die äußere Grenze (Instanz-Schalter) für dieses Recht offen?"""
    entry = CATALOG.get(key)
    if entry is None:
        return False
    if entry.setting is None:
        return True
    if not bool(settings_repo.get_scalar(db, entry.setting)):
        return False
    # MCP und Admin-Scopes wirken nur zusammen mit API-Tokens.
    if (
        entry.setting in ("mcp_enabled", "admin_api_enabled", "partner_apps_enabled")
        or key == "tokens.create"
    ):
        return bool(settings_repo.get_scalar(db, "api_tokens_enabled"))
    return True


def admin_api_enabled(db: Session) -> bool:
    return bool(settings_repo.get_scalar(db, "admin_api_enabled")) and bool(
        settings_repo.get_scalar(db, "api_tokens_enabled")
    )


# --- Rollen-Zeilen (Cache) --------------------------------------------------

# Ein uvicorn-Worker reicht im Homelab-Maßstab; jeder Schreibzugriff leert.
_CACHE: dict[str, frozenset] = {}


def invalidate_cache() -> None:
    _CACHE.clear()
    _GROUP_DENIED.clear()


# --- Gruppen (ADR 0010) ---------------------------

# Instanzweite Verwaltung: Mit eingeschalteten Gruppen hat sie nur der
# Superadmin — sonst änderte der Admin einer Gruppe die Matrix oder die
# Einstellungen für alle Gruppen.
INSTANCE_WIDE_KEYS = frozenset({"admin.settings", "admin.permissions"})

_GROUP_DENIED: dict[int, frozenset] = {}


def groups_on(db: Session) -> bool:
    return bool(settings_repo.get_scalar(db, "groups_enabled", False))


def deniable_keys() -> set[str]:
    """Rechte, die der Superadmin einer Gruppe nehmen kann.

    Alles, was an Admins oder Lehrkräfte vergebbar ist — ohne Grundfunktionen
    und ohne die instanzweite Verwaltung (die haben Gruppen-Konten ohnehin nicht).
    """
    return {
        k
        for k, p in CATALOG.items()
        if p.group != "system" and not p.locked and p.min_role != S
        and k not in INSTANCE_WIDE_KEYS
    }


def group_denied(db: Session, group_id: int | None) -> frozenset:
    """In dieser Gruppe gesperrte Rechte (gecacht wie die Matrix)."""
    if group_id is None:
        return frozenset()
    if group_id not in _GROUP_DENIED:
        rows = db.execute(
            select(GroupDeniedPermission.key).where(GroupDeniedPermission.group_id == group_id)
        ).scalars().all()
        _GROUP_DENIED[group_id] = frozenset(rows)
    return _GROUP_DENIED[group_id]


def set_group_denied(
    db: Session, *, group_id: int, keys: Iterable[str], actor_user_id: int | None
) -> tuple[list[str], list[str]]:
    """Gesperrte Rechte einer Gruppe ersetzen; gibt ``(alt, neu)`` zurück."""
    wanted = set(keys)
    unknown = sorted(wanted - deniable_keys())
    if unknown:
        raise AppError(
            422, "PERMISSION_NOT_DENIABLE",
            f"Diese Rechte lassen sich je Gruppe nicht sperren: {', '.join(unknown)}.",
            field="denied",
        )
    rows = db.execute(
        select(GroupDeniedPermission).where(GroupDeniedPermission.group_id == group_id)
    ).scalars().all()
    old = {r.key for r in rows}
    for row in rows:
        if row.key not in wanted:
            db.delete(row)
    for key in sorted(wanted - old):
        db.add(GroupDeniedPermission(group_id=group_id, key=key, set_by=actor_user_id))
    db.flush()
    invalidate_cache()
    return sorted(old), sorted(wanted)


def load_for_role(db: Session, role: str) -> set[str]:
    """Gewährte Schlüssel einer Rolle laut Matrix (Superadmin: alle)."""
    if role == S:
        return all_keys()
    if role not in _CACHE:
        rows = db.execute(select(RoleScope.scope).where(RoleScope.role == role)).scalars().all()
        _CACHE[role] = frozenset(rows)
    return set(_CACHE[role])


def load_overrides(db: Session, user_id: int) -> dict[str, bool]:
    rows = db.execute(
        select(UserPermission.key, UserPermission.granted).where(UserPermission.user_id == user_id)
    ).all()
    return {k: bool(g) for k, g in rows}


def effective(db: Session, user: User) -> set[str]:
    """Wirksame Rechte des Kontos (ohne Instanz-Schalter)."""
    if user.role == S:
        return all_keys()
    keys = load_for_role(db, user.role)
    for key, granted in load_overrides(db, user.id).items():
        if granted:
            keys.add(key)
        else:
            keys.discard(key)
    keys = {k for k in keys if grantable_to(k, user.role)}
    keys |= locked_keys() & default_keys_for_role(user.role)
    # Gruppen (ADR 0010): instanzweite Verwaltung nur für Superadmins, dazu
    # die Sperren der eigenen Gruppe als äußere Grenze.
    if groups_on(db):
        keys -= INSTANCE_WIDE_KEYS
        keys -= group_denied(db, user.group_id)
    return keys


def has(db: Session, user: User, key: str) -> bool:
    return key in effective(db, user)


def feature_on(db: Session, user: User, key: str) -> bool:
    """Schalter an und Recht vorhanden — was die Oberfläche anzeigen darf."""
    return available(db, key) and has(db, user, key)


def token_scopes(db: Session, user: User, token_scopes_raw: Iterable[str]) -> set[str]:
    """Wirksame Scopes eines Tokens: ``token.scopes ∩ Konto``.

    Die Wildcard ``*`` (Alt-Tokens) umfasst nur Nicht-Admin-Scopes —
    Admin-Scopes müssen ausdrücklich am Token stehen.
    """
    granted = effective(db, user) & api_scope_keys()
    raw = set(token_scopes_raw or [])
    if WILDCARD in raw:
        return granted - admin_scope_keys()
    return raw & granted


# --- Anzeige: Standard- und Expertenmodus ----------------------------------
#
# Der Modus ist **nur Anzeige**: Er blendet Einstiege aus, entzieht aber kein
# Recht. Server-Prüfungen (``require_feature``, Scopes) fragen nie danach.
# Die Punkte sind feiner als die Rechte (Ordner und Tags hängen an einem
# Recht, sind aber zwei Anzeige-Punkte).

UI_MODES = ("standard", "expert")
UI_MODE_LABELS = {"standard": "Standardmodus", "expert": "Expertenmodus"}
UI_MODE_DEFAULT_SETTING = "ui_mode_default"
UI_STANDARD_ITEMS_SETTING = "ui_standard_items"


@dataclass(frozen=True)
class UiItem:
    key: str
    label: str
    # Recht, ohne das der Punkt in keinem Modus erscheint.
    requires: str
    # Vorgabe: im Standardmodus sichtbar?
    standard: bool
    # Kurz, was er ein- und ausblendet (Admin-Reiter „Standardmodus“).
    hint: str


UI_ITEMS: tuple[UiItem, ...] = (
    UiItem("ui.folders", "Ordner", "feature.folders_tags", True,
           "„Neuer Ordner“, Unterordner, Verschieben"),
    UiItem("ui.tags", "Tags", "feature.folders_tags", False,
           "Tag-Leiste, Reiter „Tags“, Tag-Filter"),
    UiItem("ui.shares", "Freigaben", "feature.shares", True,
           "Link, QR-Code, Passwort, Ablauf, Einbetten"),
    UiItem("ui.custom_slug", "Eigene Freigabe-Adresse", "feature.custom_slug", False,
           "Feld „eigene Adresse“ in der Freigabe"),
    UiItem("ui.stats", "Statistik", "feature.stats", False, "Menüpunkt und Dialog Statistik"),
    UiItem("ui.export_import", "Export, Import und Pakete", "feature.export_import", False,
           "Exportieren, „Paket / ZIP importieren“"),
    UiItem("ui.github", "GitHub-Anbindung", "feature.github", False, "Menüpunkt GitHub"),
    UiItem("ui.transfers_send", "An Kolleg:innen senden", "feature.transfers", False,
           "Senden und Postkorb im Menü (ein wartender Eingang bleibt sichtbar)"),
    UiItem("ui.responses", "Eingaben der Schüler:innen speichern", "feature.responses", False,
           "Auswahl „Eingaben speichern“ in der Freigabe"),
    UiItem("ui.scorm_upload", "SCORM hochladen", "feature.scorm", False,
           "Knopf „SCORM-Paket“, SCORM-Hinweis in der Ablage"),
    UiItem("ui.video_upload", "Videos hochladen", "feature.video", True,
           "Videos (.mp4) in der Ablage, „Einbettcode kopieren“"),
    UiItem("ui.video_convert", "Videos umwandeln", "feature.video_convert", True,
           "Videos als .mov/.m4v/.mp4 mit Größenwahl, Streifen „Videos in Arbeit“"),
    UiItem("ui.youtube", "YouTube-Videos", "feature.youtube", True,
           "„Neu → YouTube-Video“, Einbettcode an der Kachel"),
    UiItem("ui.backups", "Sicherung", "feature.backups", True, "Karte „Sicherung“ im Profil"),
    UiItem("ui.ki_prompt", "KI-Prompt", "feature.ki_prompt", True,
           "KI-Prompt im Hilfe-Menü und in der Ablage"),
    UiItem("ui.previews", "Vorschaubilder", "feature.previews", True,
           "Knopf Vorschaubilder im Dashboard"),
    UiItem("ui.knowledge", "Mein Wissen", "feature.knowledge", True,
           "Eintrag „Mein Wissen“ im Menü des Kontos, Bereich „Vorlagen“ im Dashboard"),
    UiItem("ui.links", "Linksammlung", "feature.links", True,
           "Eintrag „Linksammlung“ in der Seitenleiste"),
    # Seit 0.27.2 schon im Standardmodus: Rückmeldungen sollen von allen kommen.
    UiItem("ui.feedback", "Feedback-Knopf", "feature.feedback", True,
           "Knopf „Feedback“ oben in der Navigation"),
    UiItem("ui.tokens", "API-Tokens", "tokens.create", False,
           "Anlegen neuer API-Tokens unter „KI & Verbindungen“"),
    # Seit 0.36.0 im Standardmodus: Lehrkräfte fanden die
    # Karte sonst nicht. Gespeicherte Listen ergänzt Migration 0051.
    UiItem("ui.mcp", "KI-Assistent verbinden (MCP)", "tokens.mcp", True,
           "Karte „Mit KI-Assistenten verbinden“"),
    UiItem("ui.partner", "Partner-Apps", "tokens.partner", False,
           "Karte „Verbundene Partner-Apps“ (bei Verbindungen immer sichtbar)"),
)

UI_CATALOG: dict[str, UiItem] = {i.key: i for i in UI_ITEMS}


def ui_keys() -> set[str]:
    return set(UI_CATALOG)


def default_standard_items() -> list[str]:
    """Vorgabe aus dem Code: Punkte mit ``standard=True`` (Reihenfolge wie Katalog)."""
    return [i.key for i in UI_ITEMS if i.standard]


def ui_mode_default(db: Session) -> str:
    value = settings_repo.get_scalar(db, UI_MODE_DEFAULT_SETTING, "standard")
    return value if value in UI_MODES else "standard"


def ui_standard_items(db: Session) -> list[str]:
    """Im Standardmodus sichtbare Punkte dieser Instanz (``None`` = Vorgabe)."""
    value = settings_repo.get_scalar(db, UI_STANDARD_ITEMS_SETTING, None)
    if not isinstance(value, list):
        return default_standard_items()
    chosen = set(value)
    return [i.key for i in UI_ITEMS if i.key in chosen]


def new_account_ui_mode(db: Session) -> str:
    """Modus für ein neu angelegtes Konto (Admin, Einladung, IServ, Partner).

    Das erste Konto im Setup startet im Expertenmodus und ruft
    diese Funktion nicht auf.
    """
    return ui_mode_default(db)


def set_ui_config(
    db: Session,
    *,
    default_mode: str,
    standard_items: Iterable[str],
    actor_user_id: int | None,
) -> tuple[dict, dict]:
    """Instanz-Vorgaben speichern; gibt ``(alt, neu)`` für das Audit zurück."""
    if default_mode not in UI_MODES:
        raise AppError(
            422, "FIELD_INVALID", "Modus muss „standard“ oder „expert“ sein.",
            field="default_mode",
        )
    items = list(dict.fromkeys(standard_items))
    unknown = sorted(set(items) - ui_keys())
    if unknown:
        raise AppError(
            422, "UI_ITEM_UNKNOWN",
            f"Unbekannte Anzeige-Punkte: {', '.join(unknown)}.",
            field="standard_items",
        )
    old = {"default_mode": ui_mode_default(db), "standard_items": ui_standard_items(db)}
    settings_repo.set_value(db, UI_MODE_DEFAULT_SETTING, default_mode, actor_user_id=actor_user_id)
    ordered = [i.key for i in UI_ITEMS if i.key in set(items)]
    settings_repo.set_value(db, UI_STANDARD_ITEMS_SETTING, ordered, actor_user_id=actor_user_id)
    return old, {"default_mode": default_mode, "standard_items": ordered}


def user_ui_mode(user: User) -> str:
    mode = getattr(user, "ui_mode", None)
    return mode if mode in UI_MODES else "expert"


def visible_items(db: Session, user: User, *, mode: str | None = None) -> set[str]:
    """Sichtbare Anzeige-Punkte: Recht **und** Instanz-Schalter, im
    Standardmodus zusätzlich nur die Punkte aus ``ui_standard_items``.

    Ohne Recht ist ein Punkt auch im Expertenmodus weg.
    ``mode`` rechnet für einen anderen Modus als den des Kontos (``/hilfe``
    zeigt so, was erst im Expertenmodus erscheint).
    """
    granted = effective(db, user)
    keys = {i.key for i in UI_ITEMS if i.requires in granted and available(db, i.requires)}
    if (mode or user_ui_mode(user)) == "standard":
        keys &= set(ui_standard_items(db))
    return keys


# --- Abgleich Code ↔ DB -----------------------------------------------------

KNOWN_KEYS_SETTING = "permissions_known_keys"
NEW_KEYS_SETTING = "permissions_new_keys"


def _known_keys(db: Session) -> set[str]:
    value = settings_repo.get_scalar(db, KNOWN_KEYS_SETTING) or []
    return set(value) if isinstance(value, list) else set()


def seed_initial(db: Session) -> bool:
    """Leere Matrix (Neuinstallation) aus den Katalog-Defaults befüllen."""
    if db.execute(select(RoleScope.role).limit(1)).first() is not None:
        return False
    for role in MATRIX_ROLES:
        for key in sorted(default_keys_for_role(role)):
            db.add(RoleScope(role=role, scope=key, granted_by=None))
    settings_repo.set_value(db, KNOWN_KEYS_SETTING, sorted(all_keys()))
    db.flush()
    invalidate_cache()
    return True


@dataclass
class SyncReport:
    added: list[str]
    orphans: list[str]


def sync_code_to_db(db: Session) -> SyncReport:
    """Neue Katalog-Schlüssel mit ihren Defaults eintragen (beim Start).

    Ein Schlüssel gilt als neu, solange er nicht in ``permissions_known_keys``
    steht — so wird ein neues Recht mit Default „aus“ nicht bei jedem Start
    erneut vorgeschlagen. Verwaiste DB-Schlüssel bleiben stehen (kein stiller
    Datenverlust); die Matrix bietet „Entfernen“ an.
    """
    known = _known_keys(db)
    code = all_keys()
    added = sorted(code - known)
    if added:
        existing = set(db.execute(select(RoleScope.role, RoleScope.scope)).all())
        for key in added:
            for role in MATRIX_ROLES:
                if key in default_keys_for_role(role) and (role, key) not in existing:
                    db.add(RoleScope(role=role, scope=key, granted_by=None))
        settings_repo.set_value(db, KNOWN_KEYS_SETTING, sorted(known | code))
        settings_repo.set_value(db, NEW_KEYS_SETTING, added)
        db.flush()
        invalidate_cache()
    db_keys = set(db.execute(select(RoleScope.scope.distinct())).scalars().all())
    return SyncReport(added=added, orphans=sorted(db_keys - code))


def recently_added(db: Session) -> list[str]:
    """Für den Hinweis „Neu — bitte prüfen“: Schlüssel aus dem letzten Abgleich."""
    value = settings_repo.get_scalar(db, NEW_KEYS_SETTING) or []
    return [k for k in value if k in CATALOG] if isinstance(value, list) else []


# --- Ändern -----------------------------------------------------------------


def editor_may_edit_role(actor: User, role: str) -> bool:
    """Admin bearbeitet die Spalte Lehrkraft, Superadmin zusätzlich Admin."""
    if role == T:
        return is_staff(actor.role)
    if role == A:
        return actor.role == S
    return False


def _check_grantable(key: str, role: str, granted: bool) -> None:
    if role == S:
        raise AppError(409, "SUPERADMIN_LOCKED", "Superadmins haben immer alle Rechte.")
    if role not in MATRIX_ROLES:
        raise AppError(400, "ROLE_UNKNOWN", f"Rolle „{role}“ ist nicht bekannt.")
    entry = CATALOG.get(key)
    if entry is None:
        raise AppError(400, "PERMISSION_UNKNOWN", f"Recht „{key}“ gibt es nicht.")
    if entry.locked:
        raise AppError(409, "PERMISSION_LOCKED", "Diese Grundfunktion lässt sich nicht abschalten.")
    if granted and not grantable_to(key, role):
        raise AppError(
            409,
            "PERMISSION_ROLE_FORBIDDEN",
            f"„{entry.label}“ ist an die Rolle {ROLE_LABELS[role]} nicht vergebbar.",
        )


@dataclass
class GrantResult:
    role: str
    key: str
    granted: bool
    affected_users: int
    affected_active_tokens: int


def set_grant(
    db: Session, *, role: str, key: str, granted: bool, actor_user_id: int | None
) -> GrantResult:
    """Ein Recht einer Rolle setzen oder entziehen (Matrix)."""
    _check_grantable(key, role, granted)
    existing = db.execute(
        select(RoleScope).where(RoleScope.role == role, RoleScope.scope == key)
    ).scalar_one_or_none()
    affected_tokens = 0 if granted else _count_affected_tokens(db, role, key)
    affected_users = _count_role_users(db, role)
    if granted and existing is None:
        db.add(RoleScope(role=role, scope=key, granted_by=actor_user_id))
    elif not granted and existing is not None:
        db.delete(existing)
    db.flush()
    invalidate_cache()
    return GrantResult(role, key, granted, affected_users, affected_tokens)


def remove_orphan(db: Session, key: str) -> int:
    if is_known(key):
        raise AppError(
            400, "PERMISSION_STILL_IN_CODE",
            "Dieses Recht gibt es noch im Katalog — es ist nicht verwaist.",
        )
    rows = db.execute(select(RoleScope).where(RoleScope.scope == key)).scalars().all()
    for row in rows:
        db.delete(row)
    db.execute(delete(UserPermission).where(UserPermission.key == key))
    db.flush()
    invalidate_cache()
    return len(rows)


def set_override(
    db: Session, *, target: User, key: str, granted: bool | None, actor_user_id: int | None
) -> tuple[bool | None, bool | None]:
    """Abweichung je Konto setzen; ``None`` = zurück auf die Rolle.

    Gibt ``(alt, neu)`` zurück. Rechte über der Rolle des Kontos sind auch
    als Abweichung nicht vergebbar.
    """
    if target.role == S:
        raise AppError(409, "SUPERADMIN_LOCKED", "Superadmins haben immer alle Rechte.")
    entry = CATALOG.get(key)
    if entry is None:
        raise AppError(400, "PERMISSION_UNKNOWN", f"Recht „{key}“ gibt es nicht.")
    if entry.locked:
        raise AppError(409, "PERMISSION_LOCKED", "Diese Grundfunktion lässt sich nicht abschalten.")
    if granted and not grantable_to(key, target.role):
        raise AppError(
            409,
            "PERMISSION_ROLE_FORBIDDEN",
            f"„{entry.label}“ ist an die Rolle {ROLE_LABELS[target.role]} nicht vergebbar.",
        )
    row = db.get(UserPermission, (target.id, key))
    old = None if row is None else bool(row.granted)
    if granted is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(UserPermission(user_id=target.id, key=key, granted=granted, set_by=actor_user_id))
    else:
        row.granted = granted
        row.set_by = actor_user_id
        row.set_at = datetime.now(timezone.utc)
    db.flush()
    return old, granted


def drop_overrides_above_role(db: Session, user: User) -> list[str]:
    """Beim Herabstufen: Abweichungen entfernen, die die neue Rolle nicht haben darf."""
    rows = db.execute(select(UserPermission).where(UserPermission.user_id == user.id)).scalars().all()
    dropped = []
    for row in rows:
        if user.role == S or not grantable_to(row.key, user.role):
            dropped.append(row.key)
            db.delete(row)
    db.flush()
    return sorted(dropped)


def users_with_overrides(db: Session, user_ids: list[int]) -> set[int]:
    if not user_ids:
        return set()
    return set(
        db.execute(
            select(UserPermission.user_id.distinct()).where(UserPermission.user_id.in_(user_ids))
        ).scalars()
    )


def _count_role_users(db: Session, role: str) -> int:
    from sqlalchemy import func

    return int(
        db.execute(
            select(func.count(User.id)).where(User.role == role, User.deleted_at.is_(None))
        ).scalar_one()
    )


def _count_affected_tokens(db: Session, role: str, key: str) -> int:
    if key not in api_scope_keys():
        return 0
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(ApiToken)
        .join(User, User.id == ApiToken.user_id)
        .where(User.role == role, User.deleted_at.is_(None), ApiToken.revoked_at.is_(None))
    ).scalars().all()
    count = 0
    for token in rows:
        if token.expires_at is not None and token.expires_at <= now:
            continue
        scopes = token.scopes or []
        if key in scopes or (WILDCARD in scopes and key not in admin_scope_keys()):
            count += 1
    return count


# --- Matrix-Sicht ------------------------------------------------------------


def matrix(db: Session) -> dict:
    rows = db.execute(select(RoleScope.role, RoleScope.scope)).all()
    grants: dict[str, set[str]] = {r: set() for r in MATRIX_ROLES}
    db_keys: set[str] = set()
    for role, key in rows:
        grants.setdefault(role, set()).add(key)
        db_keys.add(key)
    return {
        "grants": {r: sorted(s) for r, s in grants.items()},
        "orphans": sorted(db_keys - all_keys()),
    }


# --- Token-Grenzen je Rolle -------------------------------------------------

LIMIT_KEYS = ("token_max_days", "token_max_active")
LIMIT_MAX = {"token_max_days": 3650, "token_max_active": 1000}
ADMIN_TOKEN_MAX_DAYS_KEY = "admin_token_max_days"
ADMIN_TOKEN_MAX_DAYS_CAP = 90


def _limit_setting(role: str, key: str) -> str:
    base = "api_token_max_days" if key == "token_max_days" else "api_token_max_active"
    return f"{base}_{role}"


def token_limits(db: Session, role: str) -> dict[str, int]:
    """``{"token_max_days": n, "token_max_active": m}``; 0 = keine Grenze."""
    if role == S:
        return {"token_max_days": 0, "token_max_active": 0}
    out = {}
    for key in LIMIT_KEYS:
        try:
            value = int(settings_repo.get_scalar(db, _limit_setting(role, key), 0) or 0)
        except (TypeError, ValueError):
            value = 0
        out[key] = max(0, min(value, LIMIT_MAX[key]))
    return out


def set_token_limit(db: Session, *, role: str, key: str, value: int, actor_user_id: int | None) -> int:
    if role not in MATRIX_ROLES:
        raise AppError(400, "ROLE_UNKNOWN", f"Rolle „{role}“ ist nicht bekannt.")
    if key not in LIMIT_KEYS:
        raise AppError(400, "LIMIT_UNKNOWN", f"Grenze „{key}“ gibt es nicht.")
    if not (0 <= int(value) <= LIMIT_MAX[key]):
        raise AppError(
            422, "FIELD_INVALID",
            f"Bitte einen Wert zwischen 0 und {LIMIT_MAX[key]} eingeben (0 = keine Grenze).",
            field="value",
        )
    old = token_limits(db, role)[key]
    settings_repo.set_value(db, _limit_setting(role, key), int(value), actor_user_id=actor_user_id)
    return old


def admin_token_max_days(db: Session) -> int:
    try:
        value = int(settings_repo.get_scalar(db, ADMIN_TOKEN_MAX_DAYS_KEY, ADMIN_TOKEN_MAX_DAYS_CAP))
    except (TypeError, ValueError):
        value = ADMIN_TOKEN_MAX_DAYS_CAP
    return max(1, min(value, ADMIN_TOKEN_MAX_DAYS_CAP))


# --- Einstellungen nach Zuständigkeit ---------------------------

_INSTANCE = "admin.settings"
_SYSTEM = "system.settings"

# Jedes Feld aus ``schemas.admin.AppSettingsUpdate`` (Test prüft Vollständigkeit).
SETTING_OWNER: dict[str, str] = {
    # Branding
    "app_name": _INSTANCE,
    "theme_color": _INSTANCE,
    "share_host": _SYSTEM,
    "pages_host": _SYSTEM,
    "confirm_host_mismatch": _SYSTEM,
    # Mail
    "mail_host": _SYSTEM,
    "mail_port": _SYSTEM,
    "mail_user": _SYSTEM,
    "mail_password": _SYSTEM,
    "mail_from": _SYSTEM,
    "mail_starttls": _SYSTEM,
    "mail_security": _SYSTEM,
    "mail_auth": _SYSTEM,
    # Links und Tokens
    "user_token_invite_ttl_hours": _INSTANCE,
    "user_token_reset_ttl_hours": _INSTANCE,
    "api_token_default_ttl_days": _SYSTEM,
    "api_tokens_enabled": _SYSTEM,
    "mcp_enabled": _SYSTEM,
    "mcp_skills_enabled": _SYSTEM,
    "partner_apps_enabled": _SYSTEM,
    "admin_api_enabled": _SYSTEM,
    "admin_token_max_days": _SYSTEM,
    # IServ
    "iserv_enabled": _SYSTEM,
    "iserv_issuer": _SYSTEM,
    "iserv_client_id": _SYSTEM,
    "iserv_client_secret": _SYSTEM,
    "iserv_groups_scope": _SYSTEM,
    "iserv_internal_hosts": _SYSTEM,
    "iserv_autocreate": _INSTANCE,
    "iserv_teacher_markers": _INSTANCE,
    "admin_contact_name": _INSTANCE,
    "admin_contact_email": _INSTANCE,
    # Speicher
    "default_storage_mb": _INSTANCE,
    # Feedback-Knopf
    "feedback_enabled": _SYSTEM,
    "feedback_recipient": _SYSTEM,
    # Link auf den Quellcode (AGPL §13)
    "source_url": _SYSTEM,
    # Postkorb
    "transfers_enabled": _SYSTEM,
    "transfer_ttl_days": _INSTANCE,
    "transfer_max_pending_per_recipient": _INSTANCE,
    "transfer_max_recipients": _INSTANCE,
    # Eingaben speichern
    "responses_enabled": _SYSTEM,
    "responses_retention_days": _INSTANCE,
    "responses_max_per_share": _SYSTEM,
    "responses_max_kb": _SYSTEM,
    # Registrierung, Startseite, Rechtliches
    "signup_codes_enabled": _SYSTEM,
    "signup_default_quota_mb": _INSTANCE,
    "landing_enabled": _INSTANCE,
    "landing_share_id": _INSTANCE,
    "imprint_text": _INSTANCE,
    "privacy_text": _INSTANCE,
    # Aufbewahrung
    "audit_retention_days": _SYSTEM,
    "cleanup_soft_delete_days": _INSTANCE,
    # Linksammlung
    "links_enabled": _SYSTEM,
    "links_max_per_account": _SYSTEM,
    # Wissensspeicher
    "knowledge_enabled": _SYSTEM,
    "knowledge_max_entries": _SYSTEM,
    "knowledge_max_kb": _SYSTEM,
    "knowledge_max_versions": _SYSTEM,
    # SCORM
    "scorm_enabled": _SYSTEM,
    "scorm_max_upload_mb": _SYSTEM,
    # Videos
    "video_enabled": _SYSTEM,
    "video_max_upload_mb": _SYSTEM,
    "video_convert_enabled": _SYSTEM,
    "video_convert_max_input_mb": _SYSTEM,
    "video_convert_max_minutes": _SYSTEM,
    "video_convert_parallel": _SYSTEM,
    "video_convert_threads": _SYSTEM,
    "video_convert_work_max_mb": _SYSTEM,
    # YouTube-Seiten
    "youtube_enabled": _SYSTEM,
    "youtube_offline_enabled": _SYSTEM,
    "youtube_max_source_minutes": _SYSTEM,
    "youtube_max_download_mb": _SYSTEM,
    # Datenschutz-Check, Erinnerungen
    "privacy_check_enabled": _INSTANCE,
    "help_video_public": _INSTANCE,
    # Hilfe ohne Anmeldung: macht Inhalte für alle lesbar und für
    # Suchmaschinen auffindbar — Entscheidung des Betreibers. Bewusst nicht
    # in FEATURE_SWITCHES: Admins sehen den Schalter auch lesend nicht.
    "help_public": _SYSTEM,
    "privacy_check_extra_hosts": _INSTANCE,
    "expiry_reminders_enabled": _INSTANCE,
    "expiry_reminder_days": _INSTANCE,
    "account_expiry_notice_days": _INSTANCE,
    "account_expiry_purge_days": _INSTANCE,
    "account_expiry_note": _INSTANCE,
    # Sicherungen
    "backups_enabled": _SYSTEM,
    "backup_retention_days": _SYSTEM,
    "backup_max_mb": _SYSTEM,
    "backup_max_per_day": _SYSTEM,
    "backup_reminders_enabled": _SYSTEM,
    "backups_count_toward_quota": _SYSTEM,
    "autobackup_enabled": _SYSTEM,
    "autobackup_interval_days": _SYSTEM,
    "backup_mail_download_link": _SYSTEM,
    "backup_responses_allowed": _SYSTEM,
    # Zwei-Faktor, Updates
    "admin_2fa_policy": _SYSTEM,
    "admin_2fa_window_minutes": _SYSTEM,
    "superadmin_2fa_policy": _SYSTEM,
    "updates_ui_enabled": _SYSTEM,
    # Zugriffsgrenzen (services/throttle.py)
    "limit_login_ip": _SYSTEM,
    "limit_login_fail": _SYSTEM,
    "limit_iserv_ip": _SYSTEM,
    "limit_join_ip": _SYSTEM,
    "limit_unlock_ip": _SYSTEM,
    "limit_unlock_fail": _SYSTEM,
    "limit_responses_join": _SYSTEM,
    "limit_responses_read": _SYSTEM,
    "limit_responses_fail": _SYSTEM,
    "limit_report_ip": _SYSTEM,
    "school_net_factor": _SYSTEM,
    "school_networks": _SYSTEM,
    "limits_observe_only": _SYSTEM,
    "limits_mail_enabled": _SYSTEM,
    # Budget je Konto (services/throttle.py)
    "budget_writes": _SYSTEM,
    "budget_uploads": _SYSTEM,
    "budget_transfers": _SYSTEM,
    "budget_links": _SYSTEM,
    "budget_group_factor": _SYSTEM,
    "budgets_observe_only": _SYSTEM,
    # Tagesgrenze für Mails (services/mail_limits.py)
    "mail_max_per_day": _SYSTEM,
    "mail_max_per_day_group": _SYSTEM,
    # Traffic-Grenze (services/usage_limits.py)
    "traffic_month_mb_user": _SYSTEM,
    "traffic_month_mb_group": _SYSTEM,
    "traffic_block_enabled": _SYSTEM,
}

# Nur-Lese-Felder aus ``AppSettingsOut``, die kein Update-Feld sind.
SETTING_OUT_OWNER: dict[str, str | None] = {
    "mail_configured": _SYSTEM,
    "mails_today": _SYSTEM,
    "setup_complete": None,  # für alle Verwaltenden lesbar
    "iserv_client_secret_set": _SYSTEM,
    "iserv_configured": _SYSTEM,
    "iserv_redirect_uri": _SYSTEM,
    "iserv_scopes": _SYSTEM,
    "backup_used_bytes": _SYSTEM,
    "backup_open_jobs": _SYSTEM,
    "admin_2fa_self_ready": _SYSTEM,
    "superadmin_2fa_self_ready": _SYSTEM,
    "help_public_active": _SYSTEM,
}

# Instanz-Schalter, die Admins (lesend) auf der Instanz-Seite sehen.
FEATURE_SWITCHES = (
    "transfers_enabled",
    "responses_enabled",
    "scorm_enabled",
    "video_enabled",
    "video_convert_enabled",
    "youtube_enabled",
    "youtube_offline_enabled",
    "backups_enabled",
    "autobackup_enabled",
    "signup_codes_enabled",
    "api_tokens_enabled",
    "mcp_enabled",
    "partner_apps_enabled",
    "admin_api_enabled",
    "iserv_enabled",
    "updates_ui_enabled",
    "groups_enabled",
    "feedback_enabled",
    "links_enabled",
    "knowledge_enabled",
)


def setting_owner(field_name: str) -> str | None:
    if field_name in SETTING_OWNER:
        return SETTING_OWNER[field_name]
    return SETTING_OUT_OWNER.get(field_name, _SYSTEM)
