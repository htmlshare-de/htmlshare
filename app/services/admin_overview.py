"""Zahlen für die Kacheln der Startseite ``/admin``.

Nur aus dem, was die App schon hat; nichts wird neu gezählt. Eingegrenzt wie
überall: Ein an seine Gruppe gebundenes Konto bekommt nur Zahlen seiner Gruppe
(``groups.scope``). Scheitert eine Quelle (etwa ``releases.json`` ohne
Update-Dienst), fällt nur diese Zahl weg.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import version as version_info
from ..models import Group, User
from . import account_expiry, group_settings, localtime, reports, storage, throttle_log
from . import groups as groups_service
from . import settings as settings_repo
from . import updates, usage_limits, usage_report

if TYPE_CHECKING:
    from ..deps import CurrentUser

log = logging.getLogger(__name__)

MB = 1024 * 1024


@dataclass(frozen=True)
class Fact:
    text: str
    # ok | warn | muted: Farbe auf der Kachel
    tone: str = "ok"


def _mb(value: int) -> str:
    mb = value / MB
    return f"{mb:,.0f}".replace(",", ".") if mb >= 10 else f"{mb:.1f}".replace(".", ",")


def _users_q(gid: int | None):
    q = select(func.count(User.id)).where(
        User.deleted_at.is_(None), User.is_system.is_(False), User.is_active.is_(True)
    )
    return q if gid is None else q.where(User.group_id == gid)


def _people(db: Session, gid: int | None) -> list[Fact]:
    active = int(db.execute(_users_q(gid)).scalar_one())
    facts = [Fact(f"{active} aktive Konten")]
    today = localtime.today()
    soon = today + timedelta(days=account_expiry.notice_days(db))
    q = _users_q(gid).where(
        User.valid_until.is_not(None), User.valid_until >= today, User.valid_until <= soon,
        User.expired_at.is_(None),
    )
    expiring = int(db.execute(q).scalar_one())
    if expiring:
        facts.append(Fact(f"{expiring} laufen bis {localtime.fmt_date(localtime.day_start(soon))} ab", "warn"))
    return facts


def _group(db: Session, gid: int | None) -> list[Fact]:
    if gid is None:
        n = int(db.execute(select(func.count(Group.id))).scalar_one())
        return [Fact(f"{n} Gruppen")]
    group = db.get(Group, gid)
    if group is None:
        return []
    used = storage.group_used_bytes(db, gid)
    if group.max_storage_mb:
        share = used / (group.max_storage_mb * MB)
        tone = "warn" if share >= 0.8 else "ok"
        return [Fact(f"Speicher: {_mb(used)} von {group.max_storage_mb:,} MB".replace(",", "."), tone)]
    return [Fact(f"Speicher: {_mb(used)} MB, ohne Grenze", "muted")]


def _watch(db: Session, gid: int | None, perms: set[str]) -> list[Fact]:
    facts: list[Fact] = []
    if "admin.reports" in perms:
        open_ = reports.open_count(db, gid)
        facts.append(Fact(f"{open_} offene Meldungen", "warn" if open_ else "ok"))
    if "admin.statistics" in perms:
        used = usage_report.month_traffic(db, gid)
        if gid is not None:
            with group_settings.scope(db, gid):
                limit_mb = int(settings_repo.get_scalar(db, usage_limits.GROUP_KEY, 0) or 0)
        else:
            limit_mb = 0
        if limit_mb:
            tone = "warn" if used >= 0.8 * limit_mb * MB else "ok"
            facts.append(Fact(f"Traffic im Monat: {_mb(used)} von {limit_mb:,} MB".replace(",", "."), tone))
        else:
            facts.append(Fact(f"Traffic im Monat: {_mb(used)} MB", "muted"))
    hits = throttle_log.hits_since(db, 24, group_id=gid)
    if hits:
        facts.append(Fact(f"{hits} erreichte Zugriffsgrenzen in 24 Stunden", "warn"))
    return facts


def _messages(db: Session) -> list[Fact]:
    text = (settings_repo.get_scalar(db, "maintenance_banner_text", "") or "").strip()
    if not text:
        return [Fact("Kein Banner", "muted")]
    try:
        start = datetime.fromisoformat(settings_repo.get_scalar(db, "maintenance_banner_start", "") or "")
        end = datetime.fromisoformat(settings_repo.get_scalar(db, "maintenance_banner_end", "") or "")
    except ValueError:
        return [Fact("Kein Banner", "muted")]
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    end = end if end.tzinfo else end.replace(tzinfo=timezone.utc)
    now = datetime.now(timezone.utc)
    if end < now:
        return [Fact("Kein Banner", "muted")]
    if start <= now:
        return [Fact(f"Banner sichtbar bis {localtime.fmt_datetime(end)}", "warn")]
    return [Fact(f"Banner geplant ab {localtime.fmt_datetime(start)}")]


def _instance(db: Session, perms: set[str]) -> list[Fact]:
    facts = [Fact(f"Version {version_info.APP_VERSION}", "muted")]
    if "system.updates" in perms and updates.is_enabled(db):
        row = updates.active_row(db)
        if row is not None:
            when = localtime.fmt_datetime(row.scheduled_for) if row.scheduled_for else "jetzt"
            facts.append(Fact(f"Update auf {row.target_version} geplant: {when}", "warn"))
        else:
            rel = updates.load_releases()
            newer = [r for r in (rel.releases if rel else []) if r["allowed"]]
            if newer:
                facts.append(Fact(f"Neue Version verfügbar: {newer[0]['version']}", "warn"))
    if "system.settings" in perms and not settings_repo.get_scalar(db, "mail_configured", False):
        facts.append(Fact("Kein Mailversand eingerichtet", "warn"))
    return facts


def tiles(db: Session, actor: "CurrentUser", perms: set[str]) -> dict[str, list[Fact]]:
    """Zahlen je Abschnitt (Schlüssel wie in ``admin_nav.sections``)."""
    gid = groups_service.scope(db, actor, None) if not groups_service.can_see_all(db, actor.user) else None
    jobs = {
        "people": lambda: _people(db, gid),
        "group": lambda: _group(db, gid),
        "watch": lambda: _watch(db, gid, perms),
        "messages": lambda: _messages(db),
        "instance": lambda: _instance(db, perms),
    }
    out: dict[str, list[Fact]] = {}
    for key, job in jobs.items():
        try:
            out[key] = job()
        except Exception:  # eine fehlende Quelle soll die Seite nicht kippen
            log.warning("admin_overview: %s fehlgeschlagen", key, exc_info=True)
            db.rollback()
            out[key] = []
    return out
