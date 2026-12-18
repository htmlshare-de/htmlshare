"""Gruppen: eine Instanz für mehrere Schulen und Kurse (ADR 0010).


Eine Gruppe ist ein Verwaltungsbereich, kein Mandant. Dieses Modul ist die
**eine Stelle**, die entscheidet, wer welche Gruppe sieht:

- ``scope`` liefert die Gruppen-ID für Listen (``None`` = keine Eingrenzung).
- ``ensure_visible`` weist ein Konto einer fremden Gruppe mit 404 ab.
- ``same_group`` prüft den Postkorb und „Inhalte anderer“.

Ohne den Schalter ``groups_enabled`` greift nichts davon: ``scope`` liefert
``None``, ``ensure_visible`` lässt alles durch, alle ``group_id`` sind leer.

Wer alle Gruppen sehen darf, entscheidet das Recht ``system.groups`` (nur
Superadmin). Alle anderen sind an ihre eigene Gruppe gebunden.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..exceptions import AppError, Conflict, NotFound, ValidationError
from ..models import AuditLog, Group, SignupInvite, User
from . import permissions
from . import settings as settings_repo

if TYPE_CHECKING:
    from ..deps import CurrentUser

ENABLED_SETTING = "groups_enabled"
DEFAULT_SETTING = "groups_default_id"
ALL = "all"
# Trifft keine Zeile: für ein an seine Gruppe gebundenes Konto ohne Gruppe.
NO_GROUP = 0

NAME_MAX = 80
SLUG_MIN = 3
SLUG_MAX = 40
_SLUG_RE = re.compile(r"^[a-z0-9-]{3,40}$")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})


# --- Schalter ---------------------------------------------------------------


def enabled(db: Session) -> bool:
    return bool(settings_repo.get_scalar(db, ENABLED_SETTING, False))


def default_id(db: Session) -> int | None:
    """Gruppe für Konten ohne Gruppenbezug; ``None`` ohne Gruppen."""
    if not enabled(db):
        return None
    try:
        value = int(settings_repo.get_scalar(db, DEFAULT_SETTING) or 0)
    except (TypeError, ValueError):
        return None
    return value or None


def can_see_all(db: Session, user: User) -> bool:
    """Darf das Konto über die eigene Gruppe hinaussehen?"""
    return not enabled(db) or permissions.has(db, user, "system.groups")


# --- Eingrenzung ------------------------------------------------------------


def scope(db: Session, actor: CurrentUser, requested: str | int | None = None) -> int | None:
    """Gruppen-ID, auf die eine Liste einzugrenzen ist; ``None`` = alle.

    - Ohne Gruppen: immer ``None``.
    - Gebundenes Konto (Admin): immer die eigene Gruppe. Fragt es eine andere
      oder ``all`` an: 403 ``GROUP_FORBIDDEN``.
    - Mit ``system.groups``: ohne Angabe die eigene Gruppe, ``all`` = alle,
      eine ID = diese Gruppe.
    """
    if not enabled(db):
        return None
    own = actor.user.group_id
    wanted = str(requested).strip().lower() if requested not in (None, "") else ""
    may_all = can_see_all(db, actor.user)
    if not wanted:
        if own is not None:
            return own
        return None if may_all else NO_GROUP
    if wanted == ALL:
        if not may_all:
            raise _forbidden()
        return None
    try:
        gid = int(wanted)
    except ValueError:
        raise ValidationError("Unbekannte Gruppe.", field="group") from None
    if gid == own:
        return gid
    if not may_all:
        raise _forbidden()
    get(db, gid)
    return gid


def _forbidden() -> AppError:
    return AppError(
        403, "GROUP_FORBIDDEN", "Du kannst nur deine eigene Gruppe verwalten."
    )


def user_clauses(gid: int | None) -> list:
    """Filter für Abfragen auf ``users`` (leer = keine Eingrenzung)."""
    return [] if gid is None else [User.group_id == gid]


def user_ids_subquery(gid: int):
    return select(User.id).where(User.group_id == gid)


def is_visible(db: Session, actor: User, target: User) -> bool:
    if can_see_all(db, actor):
        return True
    return actor.group_id is not None and target.group_id == actor.group_id


def ensure_visible(db: Session, actor: User, target: User) -> None:
    """404 für Konten fremder Gruppen — als gäbe es sie nicht."""
    if not is_visible(db, actor, target):
        raise NotFound("user", "User nicht gefunden.")


def same_group(db: Session, actor: User, owner_id: int | None) -> bool:
    """Gehört ``owner_id`` in den Sichtbereich von ``actor``?

    Für „Inhalte anderer“: mit Gruppen nur Konten der eigenen Gruppe, außer
    der Handelnde darf alle sehen. Ohne ``owner_id`` gilt bei aktiven Gruppen
    „nein“ — eine vergessene Aufrufstelle verweigert, statt zu öffnen.
    """
    if can_see_all(db, actor):
        return True
    if owner_id is None or actor.group_id is None:
        return False
    owner = db.get(User, owner_id)
    return owner is not None and owner.group_id == actor.group_id


def recipient_clauses(db: Session, sender: User) -> list:
    """Postkorb: nur Konten der eigenen Gruppe — auch für Superadmins (G7)."""
    if not enabled(db):
        return []
    return [User.group_id == (sender.group_id if sender.group_id is not None else NO_GROUP)]


# --- Gruppe für neue Konten und Einladungen ---------------------------------


def for_new_account(db: Session, actor: CurrentUser | None, requested: int | None) -> int | None:
    """Gruppe eines Kontos oder einer Einladung, die ``actor`` anlegt.

    Gebundene Konten setzen immer die eigene Gruppe; eine andere Angabe ist
    403 ``GROUP_FORBIDDEN``. Wer alle Gruppen sieht, darf wählen; ohne Angabe
    gilt die eigene, sonst die Standardgruppe.
    """
    if not enabled(db):
        return None
    if actor is None:
        return default_id(db)
    own = actor.user.group_id
    if not can_see_all(db, actor.user):
        if requested is not None and requested != own:
            raise _forbidden()
        if own is None:
            raise _forbidden()
        return own
    if requested is not None:
        return get(db, requested).id
    return own if own is not None else default_id(db)


# --- Lesen ------------------------------------------------------------------


def get(db: Session, gid: int) -> Group:
    group = db.get(Group, gid)
    if group is None:
        raise NotFound("group", "Gruppe nicht gefunden.")
    return group


def name_of(db: Session, gid: int | None) -> str | None:
    if gid is None:
        return None
    group = db.get(Group, gid)
    return group.name if group is not None else None


def names(db: Session, ids) -> dict[int, str]:
    wanted = {i for i in ids if i is not None}
    if not wanted:
        return {}
    rows = db.execute(select(Group.id, Group.name).where(Group.id.in_(wanted))).all()
    return {gid: name for gid, name in rows}


def listing(db: Session, gid: int | None) -> list[dict]:
    """Gruppen mit Zahl der Konten und Einladungen (``gid`` grenzt ein)."""
    stmt = select(Group).order_by(func.lower(Group.name))
    if gid is not None:
        stmt = stmt.where(Group.id == gid)
    groups = list(db.execute(stmt).scalars())
    ids = [g.id for g in groups]
    users = _counts(db, User.group_id, ids, User.deleted_at.is_(None), User.is_system.is_(False))
    invites = _counts(db, SignupInvite.group_id, ids, SignupInvite.revoked_at.is_(None))
    default = default_id(db)
    # Spät importiert: ``iserv`` baut selbst auf diesem Modul auf.
    from . import iserv

    from . import group_settings

    from . import group_lock, mail_limits, storage

    iserv_only = iserv.iserv_only_accounts(db, ids)
    own_settings = group_settings.count_by_group(db, ids)
    locked = group_lock.modes(db)
    mails = mail_limits.sent_today_by_group(ids)
    return [
        {
            "id": g.id,
            "name": g.name,
            "slug": g.slug,
            "created_at": g.created_at,
            "is_default": g.id == default,
            "user_count": users.get(g.id, 0),
            "invite_count": invites.get(g.id, 0),
            "default_storage_mb": g.default_storage_mb,
            "max_users": g.max_users,
            "denied_count": len(permissions.group_denied(db, g.id)),
            "iserv_enabled": iserv.load_config(db, g).login_available,
            "iserv_only_count": iserv_only.get(g.id, 0),
            "listed_on_login": bool(g.listed_on_login),
            "settings_count": own_settings.get(g.id, 0),
            # Stufe aus dem Vorrat: so zeigt die Liste, was gerade wirkt.
            "lock_mode": locked.get(g.id),
            "locked_at": g.locked_at if g.id in locked else None,
            "lock_note": (g.lock_note or "") if g.id in locked else "",
            "max_storage_mb": g.max_storage_mb,
            "storage_used_mb": _mb(storage.group_used_bytes(db, g.id)),
            "mails_today": mails.get(g.id, 0),
            "mail_max_per_day": mail_limits.group_limit(db, g.id),
        }
        for g in groups
    ]


def _mb(n: int) -> float:
    return round(n / (1024 * 1024), 1)


def _counts(db: Session, column, ids: list[int], *where) -> dict[int, int]:
    if not ids:
        return {}
    rows = db.execute(
        select(column, func.count()).where(column.in_(ids), *where).group_by(column)
    ).all()
    return {gid: int(n) for gid, n in rows}


# --- Anlegen, Ändern, Löschen ------------------------------------------------


def slugify(name: str) -> str:
    """Kürzel aus dem Namen: klein, Umlaute ausgeschrieben, sonst ``a-z0-9-``."""
    value = (name or "").strip().lower().translate(_UMLAUTS)
    value = re.sub(r"[^a-z0-9]+", "-", value).strip("-")[:SLUG_MAX].strip("-")
    if len(value) < SLUG_MIN:
        value = (value + "-gruppe").strip("-")
    return value


def _clean_name(name: str) -> str:
    value = " ".join((name or "").split())
    if not (1 <= len(value) <= NAME_MAX):
        raise ValidationError(
            f"Der Name braucht 1 bis {NAME_MAX} Zeichen.", field="name"
        )
    return value


def _name_taken(db: Session, name: str, exclude_id: int | None = None) -> bool:
    stmt = select(Group.id).where(func.lower(Group.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(Group.id != exclude_id)
    return db.execute(stmt).first() is not None


def _slug_taken(db: Session, slug: str, exclude_id: int | None = None) -> bool:
    stmt = select(Group.id).where(Group.slug == slug)
    if exclude_id is not None:
        stmt = stmt.where(Group.id != exclude_id)
    return db.execute(stmt).first() is not None


def _free_slug(db: Session, base: str) -> str:
    """Vorgeschlagenes Kürzel, bei Bedarf mit ``-2``, ``-3`` … eindeutig gemacht."""
    slug, n = base, 1
    while _slug_taken(db, slug):
        n += 1
        suffix = f"-{n}"
        slug = base[: SLUG_MAX - len(suffix)].rstrip("-") + suffix
    return slug


def _check_slug(db: Session, slug: str, exclude_id: int | None = None) -> str:
    value = (slug or "").strip().lower()
    if not _SLUG_RE.match(value):
        raise ValidationError(
            f"Das Kürzel braucht {SLUG_MIN} bis {SLUG_MAX} Zeichen aus a–z, 0–9 und Bindestrich.",
            field="slug",
        )
    if _slug_taken(db, value, exclude_id):
        raise Conflict("GROUP_SLUG_TAKEN", "Dieses Kürzel ist schon vergeben.", field="slug")
    return value


def create(db: Session, *, name: str, slug: str | None = None, actor_id: int | None) -> Group:
    """Gruppe anlegen. Kein Commit."""
    clean = _clean_name(name)
    if _name_taken(db, clean):
        raise Conflict("GROUP_NAME_TAKEN", "Eine Gruppe mit diesem Namen gibt es schon.", field="name")
    final_slug = _check_slug(db, slug) if slug else _free_slug(db, slugify(clean))
    group = Group(name=clean, slug=final_slug, created_by=actor_id)
    db.add(group)
    db.flush()
    return group


def update_group(
    db: Session, group: Group, *, name: str | None = None, slug: str | None = None
) -> dict:
    """Name und/oder Kürzel ändern; gibt die Änderungen fürs Audit zurück."""
    changes: dict = {}
    if name is not None:
        clean = _clean_name(name)
        if clean != group.name:
            if _name_taken(db, clean, group.id):
                raise Conflict(
                    "GROUP_NAME_TAKEN", "Eine Gruppe mit diesem Namen gibt es schon.", field="name"
                )
            changes["name"] = {"old": group.name, "new": clean}
            group.name = clean
    if slug is not None:
        value = _check_slug(db, slug, group.id)
        if value != group.slug:
            changes["slug"] = {"old": group.slug, "new": value}
            group.slug = value
    db.flush()
    return changes


def delete(db: Session, group: Group) -> None:
    """Nur leere Gruppen; die Standardgruppe nie."""
    if group.id == default_id(db):
        raise Conflict(
            "GROUP_IS_DEFAULT",
            "Die Standardgruppe lässt sich nicht löschen.",
        )
    has_users = db.execute(select(User.id).where(User.group_id == group.id).limit(1)).first()
    has_invites = db.execute(
        select(SignupInvite.id).where(SignupInvite.group_id == group.id).limit(1)
    ).first()
    if has_users or has_invites:
        raise Conflict(
            "GROUP_NOT_EMPTY",
            "In dieser Gruppe gibt es noch Konten oder Einladungen. Hänge die "
            "Konten zuerst um.",
        )
    db.delete(group)
    db.flush()


def stored_default(db: Session) -> Group | None:
    """Standardgruppe aus einer früheren Einschaltung — auch wenn Gruppen aus sind."""
    try:
        existing = int(settings_repo.get_scalar(db, DEFAULT_SETTING) or 0)
    except (TypeError, ValueError):
        return None
    return db.get(Group, existing) if existing else None


def enable(
    db: Session, *, name: str | None, slug: str | None, actor_id: int | None
) -> Group:
    """Gruppen einschalten: erste Gruppe anlegen, alles zuordnen.

    Alle Konten und alle Einladungen ohne Gruppe kommen in die neue Gruppe;
    sie wird Standardgruppe. Bestehende Audit-Einträge bleiben ohne Gruppe.
    Waren Gruppen schon einmal an, gilt die
    frühere Standardgruppe weiter und ``name`` wird nicht gebraucht: Alte
    Zuordnungen und Regeln leben wieder auf, Konten aus der Zwischenzeit
    kommen in die Standardgruppe. Kein Commit.
    """
    if enabled(db):
        raise Conflict("GROUPS_ALREADY_ENABLED", "Gruppen sind schon eingeschaltet.")
    group = stored_default(db)
    if group is None:
        if not (name or "").strip():
            raise ValidationError("Bitte einen Namen für die erste Gruppe angeben.", field="name")
        group = create(db, name=name, slug=slug, actor_id=actor_id)
    db.execute(
        update(User)
        .where(User.group_id.is_(None))
        .values(group_id=group.id)
        .execution_options(synchronize_session=False)
    )
    db.execute(
        update(SignupInvite)
        .where(SignupInvite.group_id.is_(None))
        .values(group_id=group.id)
        .execution_options(synchronize_session=False)
    )
    settings_repo.set_value(db, DEFAULT_SETTING, group.id, actor_user_id=actor_id)
    settings_repo.set_value(db, ENABLED_SETTING, True, actor_user_id=actor_id)
    db.flush()
    db.expire_all()
    return group


def disable(db: Session, *, actor_id: int | None) -> dict:
    """Gruppen ausschalten. Nichts wird gelöscht.

    Gruppen, Zuordnungen und Regeln bleiben in der Datenbank, wirken aber
    nicht mehr: kein Filter, keine Sperren, keine Speicher-Vorgabe und
    keine Höchstzahl je Gruppe; Admins haben wieder die instanzweiten
    Rechte ihrer Rolle. Wieder einschalten stellt den alten Stand her.
    Kein Commit.
    """
    if not enabled(db):
        raise Conflict("GROUPS_NOT_ENABLED", "Gruppen sind schon ausgeschaltet.")
    counts = {
        "groups": int(db.execute(select(func.count(Group.id))).scalar_one()),
        "users": int(
            db.execute(
                select(func.count(User.id)).where(User.group_id.is_not(None))
            ).scalar_one()
        ),
    }
    settings_repo.set_value(db, ENABLED_SETTING, False, actor_user_id=actor_id)
    db.flush()
    permissions.invalidate_cache()
    return counts


def move_user(db: Session, target: User, group: Group) -> tuple[int | None, int, bool]:
    """Konto in eine andere Gruppe hängen; gibt ``(alt, neu, IServ gelöst)`` zurück.

    Zugestellte Sendungen bleiben erhalten. Eine IServ-Verknüpfung wird
    gelöst: Sie gehört zum IServ der alten
    Gruppe und würde in der neuen ins Leere zeigen oder mit einer fremden
    Kennung zusammenfallen. Hat das Konto kein Passwort, wäre es danach
    ausgesperrt — dann 409 ``NEEDS_PASSWORD``.
    """
    old = target.group_id
    ensure_capacity(db, group.id)
    unlinked = False
    if target.iserv_uuid is not None:
        if target.password_hash is None:
            raise Conflict(
                "NEEDS_PASSWORD",
                "Dieses Konto meldet sich nur über IServ an. Beim Umhängen wird "
                "die Verknüpfung gelöst — setze zuerst ein Passwort (Konto "
                "bearbeiten → Passwort zurücksetzen).",
            )
        target.iserv_uuid = None
        target.iserv_linked_at = None
        target.iserv_last_login_at = None
        unlinked = True
    target.group_id = group.id
    db.flush()
    return old, group.id, unlinked


# --- Regeln je Gruppe ----------------------------------------------

STORAGE_MAX_MB = 10240
# Speicher aller Konten einer Gruppe zusammen (A5).
GROUP_STORAGE_MAX_MB = 10_000_000
MAX_USERS_CAP = 100000


def ensure_instance_wide(db: Session, actor: User) -> None:
    """403, wenn ein an seine Gruppe gebundenes Konto Instanzweites ändern will.

    Für Aktionen, die an einem geteilten Recht hängen (Nutzungsbedingungen
    und Banner unter ``admin.communication``): Mit Gruppen gelten sie für
    alle Gruppen und sind Sache des Superadmins.
    """
    if not can_see_all(db, actor):
        raise AppError(
            403,
            "SUPERADMIN_REQUIRED",
            "Das gilt für alle Gruppen und ist deshalb Superadmins vorbehalten.",
        )


def member_count(db: Session, gid: int) -> int:
    return int(
        db.execute(
            select(func.count(User.id)).where(
                User.group_id == gid, User.deleted_at.is_(None), User.is_system.is_(False)
            )
        ).scalar_one()
    )


def is_full(db: Session, gid: int | None) -> bool:
    if gid is None or not enabled(db):
        return False
    group = db.get(Group, gid)
    if group is None or group.max_users is None:
        return False
    return member_count(db, gid) >= group.max_users


def ensure_capacity(db: Session, gid: int | None) -> None:
    """409 ``GROUP_FULL``, wenn die Gruppe ihre Höchstzahl an Konten erreicht hat."""
    if is_full(db, gid):
        group = db.get(Group, gid)
        raise Conflict(
            "GROUP_FULL",
            f"Die Gruppe „{group.name}“ hat ihre Höchstzahl von {group.max_users} "
            "Konten erreicht.",
        )


def rules(db: Session, group: Group) -> dict:
    """Regeln einer Gruppe für den Dialog des Superadmins."""
    from . import storage

    from . import group_settings

    denied = permissions.group_denied(db, group.id)
    # „Verfügbar“ mit den Schaltern dieser Gruppe.
    with group_settings.scope(db, group.id):
        available = {k: permissions.available(db, k) for k in permissions.deniable_keys()}
    items = []
    for key, p in permissions.CATALOG.items():
        if key not in permissions.deniable_keys():
            continue
        items.append(
            {
                "key": key,
                "group": p.group,
                "label": p.label,
                "min_role": p.min_role,
                "allowed": key not in denied,
                "available": available[key],
            }
        )
    return {
        "id": group.id,
        "name": group.name,
        "default_storage_mb": group.default_storage_mb,
        "instance_default_storage_mb": storage.default_quota_mb(db),
        "max_users": group.max_users,
        "user_count": member_count(db, group.id),
        "max_storage_mb": group.max_storage_mb,
        "storage_used_mb": _mb(storage.group_used_bytes(db, group.id)),
        "denied": sorted(denied),
        "items": items,
    }


def set_rules(
    db: Session,
    group: Group,
    *,
    fields: set[str],
    denied: list[str] | None,
    default_storage_mb: int | None,
    max_users: int | None,
    actor_id: int | None,
    max_storage_mb: int | None = None,
) -> dict:
    """Regeln ändern; nur Felder aus ``fields``. Gibt die Änderungen zurück."""
    changes: dict = {}
    if "max_storage_mb" in fields and max_storage_mb != group.max_storage_mb:
        if max_storage_mb is not None and not (1 <= max_storage_mb <= GROUP_STORAGE_MAX_MB):
            raise ValidationError(
                f"Die Speichergrenze muss zwischen 1 und {GROUP_STORAGE_MAX_MB} MB liegen.",
                field="max_storage_mb",
            )
        changes["max_storage_mb"] = {"old": group.max_storage_mb, "new": max_storage_mb}
        group.max_storage_mb = max_storage_mb
    if "default_storage_mb" in fields and default_storage_mb != group.default_storage_mb:
        if default_storage_mb is not None and not (0 <= default_storage_mb <= STORAGE_MAX_MB):
            raise ValidationError(
                f"Der Speicher muss zwischen 0 und {STORAGE_MAX_MB} MB liegen.",
                field="default_storage_mb",
            )
        changes["default_storage_mb"] = {"old": group.default_storage_mb, "new": default_storage_mb}
        group.default_storage_mb = default_storage_mb
    if "max_users" in fields and max_users != group.max_users:
        if max_users is not None and not (1 <= max_users <= MAX_USERS_CAP):
            raise ValidationError(
                f"Die Höchstzahl muss zwischen 1 und {MAX_USERS_CAP} liegen.", field="max_users"
            )
        changes["max_users"] = {"old": group.max_users, "new": max_users}
        group.max_users = max_users
    if "denied" in fields and denied is not None:
        old, new = permissions.set_group_denied(
            db, group_id=group.id, keys=denied, actor_user_id=actor_id
        )
        if old != new:
            changes["denied"] = {
                "added": sorted(set(new) - set(old)),
                "removed": sorted(set(old) - set(new)),
            }
    db.flush()
    return changes


# --- Audit ------------------------------------------------------------------


def audit_group_id(
    db: Session, *, actor_user_id: int | None, target_type: str | None, target_id: int | None
) -> int | None:
    """Gruppe eines Audit-Eintrags: die des Ziel-Kontos, sonst des Handelnden.

    Das Ziel geht vor, damit der Admin einer Gruppe sieht, was mit seinen
    Konten geschieht — auch wenn ein Superadmin einer anderen Gruppe handelt.
    Was ein Superadmin sonst tut (System-Einstellungen, Matrix, Updates),
    bleibt ohne Gruppe und damit nur für Superadmins sichtbar.
    """
    gid: int | None = None
    if target_type == "user" and target_id is not None:
        target = db.get(User, target_id)
        if target is not None:
            gid = target.group_id
    if gid is None and actor_user_id is not None:
        actor = db.get(User, actor_user_id)
        if actor is not None and actor.role != "superadmin":
            gid = actor.group_id
    # Ausgeschaltete Gruppen stempeln nichts mehr.
    if gid is not None and not enabled(db):
        return None
    return gid


def audit_clauses(gid: int | None) -> list:
    return [] if gid is None else [AuditLog.group_id == gid]


def ungrouped_users(db: Session) -> int:
    """Start-Check: Konten ohne Gruppe trotz eingeschalteter Gruppen."""
    if not enabled(db):
        return 0
    return int(
        db.execute(
            select(func.count(User.id)).where(
                User.group_id.is_(None), User.is_system.is_(False), User.deleted_at.is_(None)
            )
        ).scalar_one()
    )
