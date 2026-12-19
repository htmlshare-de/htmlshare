"""Traffic-Grenze je Konto und Gruppe (Plan Statistik, §10.5).

Grenzen in MB je Kalendermonat (Ortszeit), Wert der Instanz mit Abweichung
je Gruppe (``group_settings.SPECS``). 0 heißt keine Grenze.

Der Takt der Statistik (``usage.tick``) rechnet nach dem Schreiben die
Monatssummen von ``bytes_out`` nach. Bei 80 % und bei 100 % geht je Monat
genau einmal eine Warnung an die Admins der Gruppe und die Superadmins
(``usage_alerts``). Die Lehrkraft bekommt keine Mail.

Die Bremse greift nur mit ``traffic_block_enabled``: Dann merkt sich der Takt
die Konten über ihrer Grenze (oder in einer Gruppe über deren Grenze), und
``blocked`` beantwortet die Auslieferung ohne Datenbankzugriff. Ab dem
Monatsersten oder sobald die Grenze steigt, ist das Konto beim nächsten Takt
wieder frei.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..exceptions import ValidationError
from ..models import Group, User
from . import group_settings, localtime, mail
from . import settings as settings_repo

log = logging.getLogger(__name__)

_MB = 1024 * 1024
USER_KEY = "traffic_month_mb_user"
GROUP_KEY = "traffic_month_mb_group"
BLOCK_KEY = "traffic_block_enabled"
NEAR = 0.8

# Schlüssel → (kleinster, größter Wert, Bezeichnung); wie in group_settings.SPECS.
LIMITS: dict[str, tuple[int, int, str]] = {
    USER_KEY: (0, 10_000_000, "Traffic je Konto und Monat (MB)"),
    GROUP_KEY: (0, 100_000_000, "Traffic je Gruppe und Monat (MB)"),
}
SETTING_KEYS = (*LIMITS, BLOCK_KEY)

_lock = threading.Lock()
_blocked: frozenset[int] = frozenset()


def check_setting(field: str, value: Any) -> Any:
    """Eingabe der Instanz-Maske prüfen; 422 bei Fehlern."""
    if field == BLOCK_KEY:
        if not isinstance(value, bool):
            raise ValidationError("Bitte „ein“ oder „aus“ wählen.", field=field)
        return value
    low, high, label = LIMITS[field]
    if isinstance(value, bool) or not isinstance(value, int) or not (low <= value <= high):
        raise ValidationError(f"{label} muss zwischen {low} und {high} liegen.", field=field)
    return value


def values(db: Session) -> dict[str, Any]:
    """Werte der Instanz für die Maske (ohne Abweichungen einer Gruppe)."""
    with group_settings.scope(db, None):
        return {
            USER_KEY: int(settings_repo.get_scalar(db, USER_KEY, 0) or 0),
            GROUP_KEY: int(settings_repo.get_scalar(db, GROUP_KEY, 0) or 0),
            BLOCK_KEY: bool(settings_repo.get_scalar(db, BLOCK_KEY, False)),
        }


def month_start(at: datetime | None = None) -> date:
    return localtime.to_local(at or datetime.now(timezone.utc)).date().replace(day=1)


@dataclass(frozen=True)
class Alert:
    scope: str          # user | group
    ref: int
    level: str          # near | hit
    group_id: int | None
    used_mb: int
    limit_mb: int
    name: str


def _limits_for(db: Session, gid: int | None) -> tuple[int, int, bool]:
    with group_settings.scope(db, gid):
        user_mb = int(settings_repo.get_scalar(db, USER_KEY, 0) or 0)
        group_mb = int(settings_repo.get_scalar(db, GROUP_KEY, 0) or 0)
        block = bool(settings_repo.get_scalar(db, BLOCK_KEY, False))
    return user_mb, group_mb, block


def _any_limit(db: Session) -> bool:
    """Gibt es überhaupt eine Grenze (Instanz oder Gruppe)? Sonst nichts rechnen."""
    from ..models import GroupSetting

    inst = values(db)
    if inst[USER_KEY] > 0 or inst[GROUP_KEY] > 0:
        return True
    if not group_settings.groups_on(db):
        return False
    rows = db.execute(
        select(GroupSetting.value).where(GroupSetting.key.in_(list(LIMITS)))
    ).scalars().all()
    for value in rows:
        try:
            if int(value.get("v", 0) if isinstance(value, dict) else value) > 0:
                return True
        except (TypeError, ValueError):
            continue
    return False


def _level(used: int, limit_mb: int) -> str | None:
    if limit_mb <= 0:
        return None
    if used >= limit_mb * _MB:
        return "hit"
    if used >= NEAR * limit_mb * _MB:
        return "near"
    return None


def _record(db: Session, month: date, scope: str, ref: int, level: str) -> bool:
    """Warnung vormerken; ``True``, wenn sie in diesem Monat neu ist."""
    row = db.execute(
        text(
            "INSERT INTO usage_alerts (month, scope, ref, level) VALUES (:m, :s, :r, :l) "
            "ON CONFLICT (month, scope, ref, level) DO NOTHING RETURNING id"
        ),
        {"m": month, "s": scope, "r": ref, "l": level},
    ).first()
    return row is not None


def check(db: Session, at: datetime | None = None) -> list[Alert]:
    """Monatssummen prüfen, neue Warnungen vormerken, Bremse neu setzen."""
    global _blocked
    if not _any_limit(db):
        with _lock:
            _blocked = frozenset()
        return []
    month = month_start(at)
    users = db.execute(
        text(
            "SELECT user_id, group_id, sum(value) FROM usage_daily "
            "WHERE metric = 'bytes_out' AND day >= :m AND user_id IS NOT NULL "
            "GROUP BY user_id, group_id"
        ),
        {"m": month},
    ).all()
    per_group: dict[int | None, int] = {}
    per_user: dict[int, tuple[int | None, int]] = {}
    current = dict(db.execute(
        select(User.id, User.group_id).where(User.id.in_({r[0] for r in users} or {0}))
    ).all())
    for uid, gid, used in users:
        used = int(used or 0)
        # Die Gruppe zählt, in der der Traffic entstand; Grenze und Bremse
        # des Kontos richten sich nach seiner Gruppe heute.
        prev = per_user.get(uid, (None, 0))[1]
        per_user[uid] = (current.get(uid, gid), prev + used)
        per_group[gid] = per_group.get(gid, 0) + used
    alerts: list[Alert] = []
    blocked: set[int] = set()
    cache: dict[int | None, tuple[int, int, bool]] = {}

    def limits(gid):
        if gid not in cache:
            cache[gid] = _limits_for(db, gid)
        return cache[gid]

    blocked_groups: list[int] = []
    for gid, used in per_group.items():
        if gid is None:  # ohne Gruppe gibt es keine Grenze je Gruppe
            continue
        _user_mb, group_mb, block = limits(gid)
        level = _level(used, group_mb)
        if level is None:
            continue
        if level == "hit" and block:
            blocked_groups.append(gid)
        for lv in (("near", "hit") if level == "hit" else ("near",)):
            if _record(db, month, "group", gid, lv) and lv == level:
                group = db.get(Group, gid)
                name = group.name if group is not None else f"Gruppe {gid}"
                alerts.append(Alert("group", gid, lv, gid, used // _MB, group_mb, name))
    for uid, (gid, used) in per_user.items():
        user_mb, _group_mb, block = limits(gid)
        level = _level(used, user_mb)
        if level is None:
            continue
        if level == "hit" and block:
            blocked.add(uid)
        for lv in (("near", "hit") if level == "hit" else ("near",)):
            if _record(db, month, "user", uid, lv) and lv == level:
                u = db.get(User, uid)
                name = (u.email if u is not None else f"Konto {uid}") or f"Konto {uid}"
                alerts.append(Alert("user", uid, lv, gid, used // _MB, user_mb, name))
    if blocked_groups:
        blocked |= set(
            db.execute(select(User.id).where(User.group_id.in_(blocked_groups))).scalars()
        )
    db.commit()
    with _lock:
        _blocked = frozenset(blocked)
    return alerts


def blocked(user_id: int | None) -> bool:
    """Ist die Auslieferung für dieses Konto gebremst? Ohne Datenbank."""
    if user_id is None:
        return False
    with _lock:
        return user_id in _blocked


def reset() -> None:
    """Bremse leeren (Tests)."""
    global _blocked
    with _lock:
        _blocked = frozenset()


def _recipients(db: Session, gid: int | None) -> list[str]:
    from sqlalchemy import or_

    conds = [User.role == "superadmin"]
    if gid is not None:
        conds.append((User.role == "admin") & (User.group_id == gid))
    rows = db.execute(
        select(User.email).where(
            or_(*conds),
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            User.is_system.is_(False),
            User.email.is_not(None),
        )
    ).all()
    return sorted({r[0] for r in rows if r[0]})


def render(db: Session, alert: Alert) -> tuple[str, str, str]:
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    share_host = settings_repo.get_scalar(db, "share_host", "") or ""
    what = "Das Konto" if alert.scope == "user" else "Die Gruppe"
    reached = "erreicht" if alert.level == "hit" else "zu 80 % erreicht"
    subject = f"{app_name}: Traffic-Grenze {reached} ({alert.name})"
    ctx = {
        "app_name": app_name,
        "subject": subject,
        "what": what,
        "name": alert.name,
        "reached": reached,
        "used_mb": alert.used_mb,
        "limit_mb": alert.limit_mb,
        "hit": alert.level == "hit",
        "url": f"https://{share_host}/admin/statistik" if share_host else "/admin/statistik",
    }
    env = mail._mail_templates.env
    return (
        subject,
        env.get_template("mail/traffic_limit.html").render(**ctx),
        env.get_template("mail/traffic_limit.txt").render(**ctx),
    )


async def send(alerts: list[Alert]) -> None:
    """Warnungen verschicken; Fehler nur ins Log."""
    if not alerts:
        return
    from ..db import SessionLocal

    with SessionLocal() as db:
        if not mail.is_configured(mail.load_settings(db)):
            return
        for alert in alerts:
            subject, html, body_text = render(db, alert)
            for address in _recipients(db, alert.group_id):
                try:
                    await mail.send(
                        db, subject=subject, recipients=[address], body_html=html,
                        body_text=body_text, kind="system",
                    )
                except Exception as exc:  # noqa: BLE001 — eine Adresse stoppt nichts
                    log.warning("Warnung zur Traffic-Grenze an %s fehlgeschlagen: %s", address, exc)
