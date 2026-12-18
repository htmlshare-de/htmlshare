"""Fachlogik der IServ-Anmeldung — Konten, Verknüpfung, Selbstanlage.

Abgrenzung: ``services/oidc.py`` beherrscht das Protokoll (Discovery, PKCE,
Token-Tausch, Claims). Dieses Modul entscheidet, was aus den Claims wird —
und kennt dafür das HTMLShare-Datenmodell.

**Vier Wege, eine OIDC-Rundreise** (ADR 0003):

1. *Lokal anlegen* — unverändert Sache des Admins (Einladung + Passwort).
2. *Verknüpfen* — die angemeldete Person bindet ihr IServ-Konto an das
   bestehende Konto. Doppelt autorisiert: aktive Sitzung **und** erfolgreiche
   IServ-Anmeldung. Ohne das Erste könnte man mit einem beliebigen
   IServ-Konto fremde Konten übernehmen, indem man deren E-Mail behauptet.
3. *Anmelden* — Rückkehr von IServ, Konto über die UUID finden.
4. *Selbstanlage* — wer eine Lehrkraft-Kennung mitbringt, bekommt ein Konto
   ohne Passwort (Rolle immer ``teacher``, nie ``admin``).

Trifft die E-Mail aus IServ ein bestehendes, noch unverknüpftes Konto, wird
**nicht** automatisch verbunden und auch kein zweites Konto angelegt —
stattdessen fragt die App einmalig nach dem bisherigen Passwort. Das ist der
Migrationsweg für den Bestand, ohne Übernahme-Risiko.
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import Request
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..exceptions import AppError, ValidationError
from ..models import Group, User
from . import crypto, group_settings, groups, oidc, permissions
from . import settings as settings_repo

logger = logging.getLogger(__name__)

# --- Ergebniscodes der Anmeldung -------------------------------------------
OK = "ok"                          # Konto gefunden, Sitzung darf entstehen
NEEDS_PASSWORD = "needs_password"  # E-Mail-Treffer, Bestätigung nötig
PROVISIONED = "provisioned"        # Konto neu angelegt
NOT_LINKED = "not_linked"          # unbekannt, Selbstanlage aus
NO_TEACHER_ROLE = "no_teacher_role"
INACTIVE = "inactive"
NO_EMAIL = "no_email"
# Etappe B: Die Adresse gehört zu einem Konto einer anderen Gruppe.
OTHER_GROUP = "other_group"
# Die Gruppe hat ihre Höchstzahl an Konten erreicht: keine Selbstanlage.
GROUP_FULL = "group_full"

# --- Flow-Cookies -----------------------------------------------------------
# Zwei kurzlebige, AES-GCM-verschlüsselte Cookies tragen den Zustand über die
# Weiterleitung. Kein Server-State, keine Tabelle, kein Cleanup-Lauf.
# ``SameSite=Lax`` ist Pflicht: Die Rückkehr von IServ ist eine
# Top-Level-GET-Navigation — ``Strict`` würde das Cookie verwerfen und jede
# Anmeldung mit "state ungültig" abbrechen.
FLOW_COOKIE = "iserv_flow"
PENDING_COOKIE = "iserv_pending_link"
# Das Flow-Cookie wird nur beim Rücksprung gebraucht und bleibt deshalb auf
# ``/auth/iserv`` beschränkt. Das Pending-Cookie muss zusätzlich den
# Bestätigungs-Endpunkt unter ``/api/v1/...`` erreichen — ein Cookie wird nur
# an Pfade gesendet, die mit seinem ``Path`` beginnen, also gilt hier ``/``.
FLOW_COOKIE_PATH = "/auth/iserv"
PENDING_COOKIE_PATH = "/"
COOKIE_TTL_SECONDS = 600
# Merkt die zuletzt gewählte Gruppe (Schule) für den IServ-Knopf — nur das
# Kürzel, keine Personendaten. Gesetzt von ``/g/<kürzel>`` und der Auswahl.
GROUP_COOKIE = "hs_group"
GROUP_COOKIE_MAX_AGE = 365 * 24 * 3600


@dataclass(frozen=True)
class IservConfig:
    """Momentaufnahme der IServ-Einstellungen aus ``app_settings``."""

    enabled: bool
    issuer: str
    client_id: str
    client_secret: str
    autocreate: bool
    markers: list[str]
    # Gruppe, zu der diese Konfiguration gehört (``None`` ohne Gruppen).
    group_id: int | None = None
    # Scope für die Gruppen: alt ``iserv:groups``, bei neu angelegten
    # IServ-Clients ``iserv:auth:groups:v1`` (siehe ``oidc.GROUPS_SCOPES``).
    groups_scope: str = oidc.GROUPS_SCOPE

    @property
    def missing(self) -> list[str]:
        """Welche Pflichtangaben fehlen — für die Prüfschaltfläche im Admin-UI."""
        fehlt = []
        if not self.issuer:
            fehlt.append("die IServ-Adresse")
        if not self.client_id:
            fehlt.append("die Client-ID")
        if not self.client_secret:
            fehlt.append("das Client-Secret")
        return fehlt

    @property
    def configured(self) -> bool:
        return not self.missing

    @property
    def login_available(self) -> bool:
        """Darf der Anmelde-Knopf erscheinen?"""
        return self.enabled and self.configured


MARKERS_MAX = 20
MARKER_MIN_LEN = 2
MARKER_MAX_LEN = 60
CONTACT_NAME_MAX = 80
CONTACT_EMAIL_MAX = 254


def split_markers(raw: str) -> list[str]:
    """Kommatext in bereinigte Kennzeichen zerlegen (klein, ohne Doppelte)."""
    out: list[str] = []
    for teil in str(raw or "").split(","):
        marker = teil.strip().lower()
        if marker and marker not in out:
            out.append(marker)
    return out


def normalize_markers(raw: str) -> str:
    """Zugelassene IServ-Rollen/-Gruppen prüfen und einheitlich ablegen.

    Wirft ``ValueError`` mit einem Text für das Admin-UI. Die Untergrenze
    von zwei Zeichen ist kein Formalismus: Geprüft wird per Teilwort, ein
    einzelner Buchstabe würde praktisch jede Rolle zulassen.
    """
    markers = split_markers(raw)
    if len(markers) > MARKERS_MAX:
        raise ValueError(f"Höchstens {MARKERS_MAX} Rollen oder Gruppen sind möglich.")
    for marker in markers:
        if not (MARKER_MIN_LEN <= len(marker) <= MARKER_MAX_LEN):
            raise ValueError(
                f"„{marker[:MARKER_MAX_LEN]}“ passt nicht: Jeder Eintrag braucht "
                f"{MARKER_MIN_LEN} bis {MARKER_MAX_LEN} Zeichen."
            )
    return ",".join(markers)


def is_client_denial(error_description: str) -> bool:
    """Hat IServ das Konto abgewiesen, weil der Client für es gesperrt ist?

    IServ meldet das als ``error=invalid_request`` mit dem Text "The usage
    of this client is denied by your administrator." — der Fehlercode allein
    unterscheidet es nicht von anderen Abbrüchen, also zählt der Text.
    """
    return "denied by your administrator" in (error_description or "").lower()


def is_scope_rejection(error: str, error_description: str) -> bool:
    """Hat IServ die Anmeldung abgelehnt, weil der Client einen Scope nicht hat?

    Neu angelegte Clients bekommen ``iserv:groups`` nicht mehr; IServ meldet
    dann "Requested scope(s) "iserv:groups" not allowed for your client".
    """
    text = (error_description or "").lower()
    return error == "invalid_scope" or ("scope" in text and "not allowed" in text)


def clean_groups_scope(value) -> str:
    """Gespeicherten Wert lesen; alles Unbekannte gilt als die Vorgabe."""
    text = str(value or "").strip()
    return text if text in oidc.GROUPS_SCOPES else oidc.GROUPS_SCOPE


def validate_groups_scope(value) -> str:
    """Eingabe aus dem Admin-Bereich prüfen."""
    text = str(value or "").strip()
    if text not in oidc.GROUPS_SCOPES:
        raise ValidationError(
            "Der Scope für die Gruppen muss "
            + " oder ".join(oidc.GROUPS_SCOPES) + " sein.",
            field="iserv_groups_scope",
        )
    return text


def clean_issuer(value: str) -> str:
    """IServ-Adresse prüfen und ohne Schrägstrich am Ende ablegen."""
    adresse = str(value or "").strip().rstrip("/")
    if not (adresse.startswith("https://") or adresse.startswith("http://localhost")):
        raise ValidationError(
            "Die IServ-Adresse muss mit https:// beginnen, "
            "z. B. https://schule.example.org.",
            field="iserv_issuer",
        )
    return adresse


def clean_contact_name(value: str) -> str:
    name = " ".join(str(value or "").split())
    if len(name) > CONTACT_NAME_MAX:
        raise ValidationError(
            f"Der Name darf höchstens {CONTACT_NAME_MAX} Zeichen haben.",
            field="contact_name",
        )
    return name


def clean_contact_email(value: str) -> str:
    email = str(value or "").strip()
    if not email:
        return ""
    try:
        if len(email) > CONTACT_EMAIL_MAX:
            raise EmailNotValidError("zu lang")
        validate_email(email, check_deliverability=False)
    except EmailNotValidError as exc:
        raise ValidationError(
            "Bitte eine gültige E-Mail-Adresse angeben oder das Feld leer lassen.",
            field="contact_email",
        ) from exc
    return email


# --- Konfiguration je Gruppe -------------------------------
#
# Ohne Gruppen gibt es einen IServ je Instanz in ``app_settings``. Mit Gruppen
# hat jede Gruppe ihren eigenen — bis auf die Standardgruppe: Ihr IServ **ist**
# der der Instanz. So ändert sich für die Stammschule beim Ein- und
# Ausschalten der Gruppen nichts, und es gibt keine zweite Kopie der Werte.


def _default_group_id(db: Session) -> int | None:
    """Standardgruppe — auch aus einer früheren Einschaltung (Gruppen aus)."""
    group = groups.stored_default(db)
    return group.id if group is not None else None


def uses_instance_settings(db: Session, group: Group | None) -> bool:
    """Liegt der IServ dieser Gruppe in ``app_settings``?"""
    return group is None or group.id == _default_group_id(db)


_OFF = IservConfig(
    enabled=False, issuer="", client_id="", client_secret="", autocreate=False, markers=[]
)


def admin_contact(db: Session, group: Group | None = None) -> dict[str, str]:
    """Kontakt für Ablehnungstexte (beides darf leer sein).

    Eine Gruppe mit eigenem IServ nennt ihre eigene Ansprechperson; ohne
    Eintrag gilt der Kontakt der Instanz.
    """
    if not uses_instance_settings(db, group):
        name, email = group.contact_name.strip(), group.contact_email.strip()
        if name or email:
            return {"name": name, "email": email}
    return {
        "name": str(settings_repo.get_scalar(db, "admin_contact_name", "") or "").strip(),
        "email": str(settings_repo.get_scalar(db, "admin_contact_email", "") or "").strip(),
    }


def _secret_of(group: Group) -> str:
    if not group.iserv_client_secret_enc:
        return ""
    try:
        return crypto.decrypt(group.iserv_client_secret_enc)
    except Exception:
        # Schlüssel gewechselt oder Wert beschädigt: wie „nicht eingetragen“.
        logger.warning("IServ-Secret der Gruppe %s ist nicht lesbar.", group.id)
        return ""


def load_config(db: Session, group: Group | None = None) -> IservConfig:
    """IServ-Einstellungen lesen; das Secret wird dabei entschlüsselt.

    Ohne ``group`` und für die Standardgruppe aus ``app_settings``, für jede
    andere Gruppe aus ihren eigenen Spalten.
    """
    if not uses_instance_settings(db, group):
        return IservConfig(
            enabled=bool(group.iserv_enabled),
            issuer=str(group.iserv_issuer or "").rstrip("/"),
            client_id=str(group.iserv_client_id or "").strip(),
            client_secret=_secret_of(group),
            autocreate=bool(group.iserv_autocreate),
            markers=split_markers(group.iserv_teacher_markers),
            group_id=group.id,
            groups_scope=clean_groups_scope(group.iserv_groups_scope),
        )
    markers = split_markers(
        str(settings_repo.get_scalar(db, "iserv_teacher_markers", "") or "")
    )
    return IservConfig(
        enabled=bool(settings_repo.get_scalar(db, "iserv_enabled", False)),
        issuer=str(settings_repo.get_scalar(db, "iserv_issuer", "") or "").rstrip("/"),
        client_id=str(settings_repo.get_scalar(db, "iserv_client_id", "") or "").strip(),
        client_secret=str(settings_repo.get(db, "iserv_client_secret", "") or ""),
        autocreate=bool(settings_repo.get_scalar(db, "iserv_autocreate", False)),
        markers=markers,
        group_id=group.id if group is not None else None,
        groups_scope=clean_groups_scope(
            settings_repo.get_scalar(db, "iserv_groups_scope", oidc.GROUPS_SCOPE)
        ),
    )


def flow_gid(db: Session, group: Group | None) -> int | None:
    """Was das Flow-Cookie als Gruppe trägt: die ID, ohne Gruppen ``None``."""
    return group.id if (group is not None and groups.enabled(db)) else None


def group_of_gid(db: Session, gid) -> tuple[bool, Group | None]:
    """Gruppe aus dem Flow-Cookie auflösen: ``(gültig, Gruppe)``.

    Ungültig ist ein Cookie, das nicht zum Schalter passt (Gruppen wurden
    während des Rundgangs ein- oder ausgeschaltet) oder dessen Gruppe es
    nicht mehr gibt. Dann bricht der Rücksprung ab, statt gegen einen
    anderen IServ zu tauschen.
    """
    if not groups.enabled(db):
        return (gid is None, None)
    try:
        group = db.get(Group, int(gid)) if gid is not None else None
    except (TypeError, ValueError):
        group = None
    return (group is not None, group)


def group_by_slug(db: Session, slug: str | None) -> Group | None:
    """Gruppe zu einem Kürzel — nur mit eingeschalteten Gruppen."""
    value = str(slug or "").strip().lower()
    if not value or len(value) > groups.SLUG_MAX or not groups.enabled(db):
        return None
    return db.execute(select(Group).where(Group.slug == value)).scalar_one_or_none()


def listed_groups(db: Session) -> list[Group]:
    """Gruppen für die Auswahl „Schule wählen“: gelistet **und** IServ bereit."""
    if not groups.enabled(db):
        return []
    rows = db.execute(
        select(Group).where(Group.listed_on_login.is_(True)).order_by(func.lower(Group.name))
    ).scalars()
    return [g for g in rows if load_config(db, g).login_available]


def login_choice(db: Session, slug: str | None) -> dict:
    """Was die Anmeldeseite zum IServ-Knopf wissen muss.

    ``group``: die gemerkte Gruppe mit bereitem IServ (sonst ``None``);
    ``can_switch``: es gibt eine Auswahl mit weiteren Schulen.
    """
    if not groups.enabled(db):
        return {
            "available": load_config(db).login_available,
            "group": None,
            "can_switch": False,
        }
    listed = listed_groups(db)
    group = group_by_slug(db, slug)
    if group is not None and not load_config(db, group).login_available:
        group = None
    if group is not None:
        return {
            "available": True,
            "group": group,
            "can_switch": any(g.id != group.id for g in listed),
        }
    return {"available": bool(listed), "group": None, "can_switch": False}


def config_for_user(db: Session, user: User) -> IservConfig:
    """IServ, mit dem dieses Konto sich verknüpfen kann (Profil).

    Mit Gruppen der IServ der eigenen Gruppe. Ohne Gruppen der der Instanz —
    außer für Konten, die aus einer früheren Einschaltung in einer anderen
    als der Standardgruppe stehen: Deren IServ ruht.
    """
    if groups.enabled(db):
        group = db.get(Group, user.group_id) if user.group_id is not None else None
        return load_config(db, group) if group is not None else _OFF
    if user.group_id is None or user.group_id == _default_group_id(db):
        return load_config(db)
    return _OFF


def gid_for_user(db: Session, user: User) -> int | None:
    return user.group_id if groups.enabled(db) else None


# --- Werte der Gruppe lesen und schreiben (Admin → Gruppen → IServ) ----------

# Wohin die App Anfragen schickt und ob die Anmeldung an ist: Superadmin —
# oder der Admin der Gruppe, wenn der Superadmin es für diese Gruppe
# freigegeben hat (``groups.iserv_admin_may_connect``).
CONNECTION_FIELDS = frozenset(
    {
        "iserv_enabled", "iserv_issuer", "iserv_client_id", "iserv_client_secret",
        "iserv_groups_scope",
    }
)
# Sichtbarkeit auf der Anmeldeseite der ganzen Instanz und die Freigabe
# selbst: immer nur der Superadmin.
SUPERADMIN_FIELDS = frozenset({"listed_on_login", "admin_may_connect"})
# Was der Admin der Gruppe selbst regelt (Recht ``admin.group_settings``).
LOCAL_FIELDS = frozenset(
    {"iserv_autocreate", "iserv_teacher_markers", "contact_name", "contact_email"}
)
_INSTANCE_KEYS = {"contact_name": "admin_contact_name", "contact_email": "admin_contact_email"}
_KEEP_WHEN_EMPTY = frozenset(
    {"iserv_issuer", "iserv_client_id", "iserv_client_secret", "iserv_teacher_markers"}
)


def describe(db: Session, group: Group) -> dict:
    """Werte für die Karte „IServ“ einer Gruppe — nie das Secret selbst."""
    cfg = load_config(db, group)
    if uses_instance_settings(db, group):
        contact = admin_contact(db)
    else:
        contact = {"name": group.contact_name, "email": group.contact_email}
    return {
        "id": group.id,
        "name": group.name,
        "slug": group.slug,
        "is_default": uses_instance_settings(db, group),
        "iserv_enabled": cfg.enabled,
        "iserv_issuer": cfg.issuer,
        "iserv_client_id": cfg.client_id,
        "iserv_client_secret_set": bool(cfg.client_secret),
        "iserv_configured": cfg.configured,
        "iserv_autocreate": cfg.autocreate,
        "iserv_teacher_markers": ",".join(cfg.markers),
        "contact_name": contact["name"],
        "contact_email": contact["email"],
        "listed_on_login": bool(group.listed_on_login),
        "admin_may_connect": bool(group.iserv_admin_may_connect),
        "iserv_groups_scope": cfg.groups_scope,
        "iserv_scopes": oidc.scope_string(cfg.groups_scope),
        **linked_counts(db, group),
    }


def _linked_filter(db: Session, group: Group) -> list:
    return [User.iserv_uuid.is_not(None), User.deleted_at.is_(None), *realm(db, group.id)]


def linked_counts(db: Session, group: Group) -> dict[str, int]:
    """Wie viele Konten hängen am IServ der Gruppe — und wie viele davon
    kämen ohne ihn nicht mehr hinein (kein Passwort)?"""
    where = _linked_filter(db, group)
    total = db.execute(select(func.count()).select_from(User).where(*where)).scalar_one()
    locked = db.execute(
        select(func.count()).select_from(User).where(*where, User.password_hash.is_(None))
    ).scalar_one()
    return {"linked_accounts": int(total), "linked_without_password": int(locked)}


def unlink_instance_accounts(db: Session) -> int:
    """Wie ``unlink_accounts`` für den IServ der Instanz (Standardgruppe)."""
    rows = db.execute(
        select(User).where(
            User.iserv_uuid.is_not(None),
            User.deleted_at.is_(None),
            *realm(db, _default_group_id(db)),
        )
    ).scalars().all()
    for user in rows:
        user.iserv_uuid = None
        user.iserv_linked_at = None
    return len(rows)


def unlink_accounts(db: Session, group: Group) -> int:
    """IServ-Verknüpfungen der Konten der Gruppe lösen (neue IServ-Adresse).

    Die Kennung gehört zum alten IServ. Beim nächsten Anmelden über den
    neuen verknüpft die App über die E-Mail-Adresse neu. Kein Commit.
    """
    rows = db.execute(select(User).where(*_linked_filter(db, group))).scalars().all()
    for user in rows:
        user.iserv_uuid = None
        user.iserv_linked_at = None
    return len(rows)


def save(db: Session, group: Group, data: dict, *, actor_id: int | None) -> list[str]:
    """Werte der Gruppe ändern; gibt die geänderten Feldnamen zurück.

    Leere Angaben bei Adresse, Client-ID, Secret und Kennzeichen heißen
    „unverändert“ — wie in den System-Einstellungen. Für die Standardgruppe
    landen die Werte in ``app_settings``. Kein Commit.
    """
    instance = uses_instance_settings(db, group)
    changed: list[str] = []
    for field, raw in data.items():
        if raw is None:
            continue
        if field in _KEEP_WHEN_EMPTY and not str(raw).strip():
            continue
        if field == "iserv_issuer":
            value = clean_issuer(raw)
        elif field in {"iserv_client_id", "iserv_client_secret"}:
            # Beim Kopieren aus IServ kommt gern ein Leerzeichen mit.
            value = str(raw).strip()
        elif field == "iserv_teacher_markers":
            try:
                value = normalize_markers(str(raw))
            except ValueError as exc:
                raise ValidationError(str(exc), field=field) from exc
        elif field == "iserv_groups_scope":
            value = validate_groups_scope(raw)
        elif field == "contact_name":
            value = clean_contact_name(raw)
        elif field == "contact_email":
            value = clean_contact_email(raw)
        elif field in {"iserv_enabled", "iserv_autocreate", "listed_on_login", "admin_may_connect"}:
            value = bool(raw)
        else:
            continue

        if field == "admin_may_connect":
            if instance and value:
                raise AppError(
                    409,
                    "GROUP_IS_DEFAULT",
                    "Der IServ der Standardgruppe ist der IServ der Instanz. "
                    "Ihn richtet nur ein Superadmin ein.",
                    field=field,
                )
            if group.iserv_admin_may_connect != value:
                group.iserv_admin_may_connect = value
                changed.append(field)
            continue
        if field == "listed_on_login":
            if group.listed_on_login != value:
                group.listed_on_login = value
                changed.append(field)
            continue
        if instance:
            key = _INSTANCE_KEYS.get(field, field)
            if field == "iserv_client_secret":
                old = settings_repo.get(db, key, "") or ""
            else:
                old = settings_repo.get_scalar(db, key, None)
            if old != value:
                settings_repo.set_value(db, key, value, actor_user_id=actor_id)
                changed.append(field)
            continue
        if field == "iserv_client_secret":
            if _secret_of(group) != value:
                group.iserv_client_secret_enc = crypto.encrypt(value)
                changed.append(field)
            continue
        if getattr(group, field) != value:
            setattr(group, field, value)
            changed.append(field)

    db.flush()
    cfg = load_config(db, group)
    if cfg.enabled and not cfg.configured:
        raise ValidationError(
            "Die IServ-Anmeldung lässt sich erst einschalten, wenn die "
            "Zugangsdaten vollständig sind. Es fehlt noch: " + ", ".join(cfg.missing) + ".",
            field="iserv_enabled",
        )
    if "iserv_issuer" in changed:
        # Die Kennungen der Konten gehören zum alten IServ.
        unlink_accounts(db, group)
    if changed:
        # Adresse geändert? Dann sind die gemerkten Endpunkte von gestern.
        oidc.reset_cache()
    return changed


def iserv_only_accounts(db: Session, group_ids: list[int]) -> dict[int, int]:
    """Je Gruppe: Konten, die nur über IServ hineinkommen (kein Passwort)."""
    if not group_ids:
        return {}
    rows = db.execute(
        select(User.group_id, func.count(User.id))
        .where(
            User.group_id.in_(group_ids),
            User.deleted_at.is_(None),
            User.iserv_uuid.is_not(None),
            User.password_hash.is_(None),
        )
        .group_by(User.group_id)
    ).all()
    return {gid: int(n) for gid, n in rows}


def redirect_uri(db: Session, request: Request) -> str:
    """Weiterleitungs-URI, exakt wie sie in IServ hinterlegt sein muss.

    Quelle ist ``share_host`` — nicht der Host-Header des Requests. Sonst
    würde ein manipulierter Header eine fremde Rücksprungadresse erzeugen,
    und im Dev-Setup entstünde je nach Aufruf eine andere URI (IServ
    verlangt exakte Übereinstimmung).
    """
    host = str(settings_repo.get_scalar(db, "share_host", "") or "").strip()
    if not host:
        # Vor dem Setup bzw. im lokalen Test: aus dem Request ableiten.
        return str(request.url_for("iserv_callback"))
    schema = "http" if host.startswith("localhost") else "https"
    return f"{schema}://{host}/auth/iserv/callback"


# --- Flow-Cookies: packen und auspacken -------------------------------------

def pack(payload: dict) -> str:
    """Zustand für ein Flow-Cookie verschlüsseln (inkl. eigener Ablaufzeit).

    ``exp`` steckt **im** Klartext und wird beim Auspacken geprüft. Auf
    ``Max-Age`` allein ist kein Verlass — ein zurückgespieltes Cookie käme
    sonst beliebig spät wieder an.
    """
    data = {**payload, "exp": int(time.time()) + COOKIE_TTL_SECONDS}
    return crypto.encrypt(json.dumps(data, separators=(",", ":")))


def unpack(blob: str | None) -> dict | None:
    """Flow-Cookie entschlüsseln; ``None`` bei ungültig oder abgelaufen."""
    if not blob:
        return None
    try:
        data = json.loads(crypto.decrypt(blob))
    except Exception:
        # Falscher Schlüssel, manipuliert, kein JSON — in jedem Fall wertlos.
        return None
    if not isinstance(data, dict) or int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


# --- Konten finden ----------------------------------------------------------

def realm(db: Session, gid: int | None) -> list:
    """Filter: unter welchen Konten gilt eine IServ-Kennung?

    Mit Gruppen die Konten genau dieser Gruppe — dieselbe Kennung darf es in
    zwei Gruppen geben, weil dahinter zwei IServ stehen. Ohne Gruppen
    alle Konten; waren Gruppen schon einmal an, nur die der Standardgruppe
    und die ohne Gruppe, denn der IServ der Instanz ist der der Standardgruppe.
    """
    if groups.enabled(db):
        return [User.group_id == gid] if gid is not None else [User.group_id.is_(None)]
    default = _default_group_id(db)
    if default is None:
        return []
    return [or_(User.group_id.is_(None), User.group_id == default)]


def in_realm(db: Session, user: User, gid: int | None) -> bool:
    if groups.enabled(db):
        return user.group_id == gid
    default = _default_group_id(db)
    return default is None or user.group_id in (None, default)


def find_by_uuid(db: Session, uuid: str, gid: int | None = None) -> User | None:
    """Aktives Konto zu einer IServ-Kennung, innerhalb der Gruppe ``gid``."""
    return db.execute(
        select(User).where(User.iserv_uuid == uuid, User.deleted_at.is_(None), *realm(db, gid))
    ).scalar_one_or_none()


def find_by_email(db: Session, email: str) -> User | None:
    """Aktives Konto zu einer E-Mail-Adresse (case-insensitiv, alle Gruppen)."""
    if not email:
        return None
    return db.execute(
        select(User).where(
            func.lower(User.email) == email.lower(), User.deleted_at.is_(None)
        )
    ).scalar_one_or_none()


def uuid_taken_by_other(db: Session, uuid: str, user_id: int, gid: int | None = None) -> bool:
    """Hängt diese IServ-Kennung in der Gruppe schon an einem anderen Konto?"""
    other = find_by_uuid(db, uuid, gid)
    return other is not None and other.id != user_id


# --- Anmeldung auflösen -----------------------------------------------------

@dataclass
class LoginResult:
    """Ergebnis der Kette aus ADR 0003 §2.3."""

    status: str
    user: User | None = None


def resolve_login(
    db: Session, claims: dict, cfg: IservConfig, gid: int | None = None
) -> LoginResult:
    """Entscheiden, was aus einer IServ-Anmeldung wird.

    Reihenfolge ist wesentlich: Ein E-Mail-Treffer schlägt die Selbstanlage.
    Andernfalls entstünde neben dem vorhandenen Konto ein zweites — und der
    Unique-Index auf ``email`` würde die Anmeldung mit einem Datenbankfehler
    statt einer Erklärung beenden.

    ``gid`` ist die Gruppe des IServ, über den die Person kam (``None`` ohne
    Gruppen). Die Kennung zählt nur innerhalb dieser Gruppe. Gehört die
    E-Mail zu einem Konto einer anderen Gruppe, gibt es weder eine
    Verknüpfung noch ein zweites Konto (``OTHER_GROUP``).
    """
    uuid = oidc.subject_of(claims)
    if not uuid:
        return LoginResult(NOT_LINKED)

    user = find_by_uuid(db, uuid, gid)
    if user is not None:
        # Wegen Ablauf gesperrte Konten dürfen sich anmelden — ihre Sitzung
        # öffnet nur die Abschiedsseite (services/account_expiry.py).
        if not (user.is_active or user.is_expired):
            return LoginResult(INACTIVE, user)
        return LoginResult(OK, user)

    bestehend = find_by_email(db, oidc.email_of(claims))
    if bestehend is not None:
        if not in_realm(db, bestehend, gid):
            return LoginResult(OTHER_GROUP)
        # Auch inaktive Konten laufen hier durch: Die Bestätigungsseite
        # verlangt das Passwort, und der Login-Pfad danach prüft is_active
        # wie bei jeder anderen Anmeldung.
        return LoginResult(NEEDS_PASSWORD, bestehend)

    if not cfg.autocreate:
        return LoginResult(NOT_LINKED)
    if not oidc.looks_like_teacher(claims, cfg.markers):
        return LoginResult(NO_TEACHER_ROLE)
    if not oidc.email_of(claims):
        # Ohne Adresse gäbe es keinen Weg für Einladungen, Passwort-Reset
        # oder Rundmails. Eine erfundene Adresse wie <uuid>@iserv.local würde
        # das still und leise brechen — lieber einmal deutlich scheitern.
        return LoginResult(NO_EMAIL)
    # Die Höchstzahl der Gruppe gilt auch hier (geändert am
    # 2026-11-25). Wer schon ein Konto hat, kam oben längst zum Zug.
    if groups.is_full(db, gid):
        return LoginResult(GROUP_FULL)

    return LoginResult(PROVISIONED, provision_teacher(db, claims, cfg, gid))


def provision_teacher(
    db: Session, claims: dict, cfg: IservConfig, gid: int | None = None
) -> User:
    """Konto per Selbstanlage erzeugen.

    Kein Passwort: Wer so entsteht, meldet sich über IServ an. Ein Passwort
    lässt sich später über den Admin-Reset nachtragen. Rolle ist immer
    ``teacher`` — IServ vergibt keine Admin-Rechte.

    Das Konto entsteht in der Gruppe des IServ. Die Höchstzahl der Gruppe
    prüft ``resolve_login`` vorher.
    """
    first, last = oidc.name_parts(claims)
    target_gid = gid if groups.enabled(db) else None
    with group_settings.scope(db, target_gid):
        ui_mode = permissions.new_account_ui_mode(db)
    user = User(
        email=oidc.email_of(claims),
        first_name=first[:80],
        last_name=last[:80],
        password_hash=None,
        role="teacher",
        is_active=True,
        iserv_uuid=oidc.subject_of(claims),
        iserv_linked_at=datetime.now(timezone.utc),
        ui_mode=ui_mode,
        group_id=target_gid,
    )
    db.add(user)
    db.flush()  # ID für Audit-Einträge des Aufrufers
    return user


# --- Verknüpfen und Lösen ---------------------------------------------------

def link(user: User, uuid: str) -> None:
    """IServ-Kennung an ein bestehendes Konto binden."""
    user.iserv_uuid = uuid
    user.iserv_linked_at = datetime.now(timezone.utc)


def can_unlink(user: User) -> bool:
    """Bliebe nach dem Lösen ein Weg ins Konto?

    Ohne Passwort wäre die Verknüpfung der einzige Zugang — das Lösen würde
    die Person aussperren.
    """
    return user.password_hash is not None


def unlink(user: User) -> None:
    """Verknüpfung entfernen (Aufrufer prüft vorher ``can_unlink``)."""
    user.iserv_uuid = None
    user.iserv_linked_at = None
    user.iserv_last_login_at = None


def touch_login(user: User) -> None:
    """Zeitpunkt der letzten IServ-Anmeldung festhalten."""
    user.iserv_last_login_at = datetime.now(timezone.utc)


# --- Benachrichtigung der Superadmins ----------------------------------------------

_FIELD_LABELS = {
    "iserv_issuer": "IServ-Adresse",
    "iserv_client_id": "Client-ID",
    "iserv_client_secret": "Client-Secret",
    "iserv_enabled": "Anmeldung ein- oder ausgeschaltet",
}


async def notify_superadmins(
    *,
    group_id: int,
    actor_id: int,
    fields: list[str],
    old_issuer: str,
    new_issuer: str,
    was_enabled: bool,
    now_enabled: bool,
    unlinked: int,
) -> None:
    """Mail an alle Superadmins: Der Admin einer Gruppe hat die Verbindung
    zum IServ geändert (BackgroundTask nach dem Commit).

    Wer die Adresse setzt, bestimmt, wer sich als Konto der Gruppe anmelden
    kann — deshalb sollen die Superadmins es zeitnah erfahren. Nie Werte von
    Client-ID oder Secret. Fehler werden geloggt, die Änderung bleibt.
    """
    from ..db import SessionLocal
    from . import mail

    with SessionLocal() as db:
        if not settings_repo.get_scalar(db, "mail_configured", False):
            return
        group = db.get(Group, group_id)
        actor = db.get(User, actor_id)
        if group is None:
            return
        recipients = [
            email
            for email in db.execute(
                select(User.email).where(
                    User.role == "superadmin",
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                    User.email.is_not(None),
                )
            ).scalars()
            if email
        ]
        if not recipients:
            return
        share_host = settings_repo.get_scalar(db, "share_host", "")
        ctx = {
            "subject": f"IServ der Gruppe „{group.name}“ wurde geändert",
            "group_name": group.name,
            "actor_name": actor.display_name if actor else "Ein Admin",
            "actor_email": (actor.email or "") if actor else "",
            "changes": [_FIELD_LABELS[f] for f in fields if f in _FIELD_LABELS],
            "issuer_changed": "iserv_issuer" in fields,
            "old_issuer": old_issuer or "(leer)",
            "new_issuer": new_issuer or "(leer)",
            "enabled_changed": was_enabled != now_enabled,
            "now_enabled": now_enabled,
            "unlinked": unlinked,
            "groups_url": f"https://{share_host}/admin/gruppen" if share_host else "",
            "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare"),
        }
        env = mail._mail_templates.env
        for recipient in recipients:
            try:
                await mail.send(
                    db,
                    subject=ctx["subject"],
                    recipients=[recipient],
                    body_html=env.get_template("mail/iserv_changed.html").render(**ctx),
                    body_text=env.get_template("mail/iserv_changed.txt").render(**ctx),
                    kind="system",
                )
            except Exception as exc:  # noqa: BLE001 — Versand ist best effort
                logger.warning("IServ-Hinweis an Superadmin fehlgeschlagen: %s", exc)
