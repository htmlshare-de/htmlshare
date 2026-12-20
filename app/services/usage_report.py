"""Statistik lesen: Kacheln, Reihen für die Graphen, Tabellen (Plan Statistik, §10.4).

Zeiträume:

- ``24h``: 24 Stunden bis zur laufenden Stunde aus ``usage_hourly`` (nur je
  Gruppe). Tabellen je Konto und die Konto-Ansicht nehmen dann heute und
  gestern aus ``usage_daily`` („seit gestern 0 Uhr“).
- ``7d`` und ``30d``: Tage in Ortszeit bis heute aus ``usage_daily``.
- ``12m``: Monate bis zum laufenden aus ``usage_daily``.

``gid`` ist die Gruppe, auf die eingegrenzt wird; ``None`` heißt Instanz.
Wer was sehen darf, entscheidet der Router (``routers/admin_statistics.py``).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import Date, DateTime, cast, func, select
from sqlalchemy.orm import Session

from ..exceptions import ValidationError
from ..models import Group, MailUsage, Page, UsageAlert, UsageDaily, UsageHourly, User
from . import group_settings, localtime, storage, usage_limits
from . import settings as settings_repo

RANGES = ("24h", "7d", "30d", "12m")
SUM_METRICS = ("views", "bytes_out", "bytes_in", "renders", "video_seconds", "api_requests")
TOP_GROUPS = 5
TOP_PAGES = 10


@dataclass(frozen=True)
class Window:
    key: str
    unit: str                 # hour | day | month
    buckets: list             # datetime (hour, UTC) oder date
    labels: list[str]
    first_day: date           # für Summen aus usage_daily
    first_hour: datetime | None

    @property
    def since_yesterday(self) -> bool:
        return self.key == "24h"


def window(key: str, at: datetime | None = None) -> Window:
    if key not in RANGES:
        raise ValidationError("Unbekannter Zeitraum.", field="range")
    at = at or datetime.now(timezone.utc)
    local = localtime.to_local(at)
    today = local.date()
    if key == "24h":
        top = at.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)
        hours = [top - timedelta(hours=h) for h in range(23, -1, -1)]
        labels = [localtime.to_local(h).strftime("%H") + " Uhr" for h in hours]
        return Window(key, "hour", hours, labels, today - timedelta(days=1), hours[0])
    if key in ("7d", "30d"):
        n = 7 if key == "7d" else 30
        days = [today - timedelta(days=d) for d in range(n - 1, -1, -1)]
        return Window(key, "day", days, [d.strftime("%d.%m.") for d in days], days[0], None)
    months = []
    y, m = today.year, today.month
    for _ in range(12):
        months.append(date(y, m, 1))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    months.reverse()
    return Window(key, "month", months, [d.strftime("%m/%Y") for d in months], months[0], None)


def _month_of(col):
    """Erster Tag des Monats als ``date``, ohne Umweg über die Zeitzone der Sitzung."""
    return cast(func.date_trunc("month", cast(col, DateTime)), Date)


def _daily_scope(q, gid: int | None, user_id: int | None = None):
    if user_id is not None:
        return q.where(UsageDaily.user_id == user_id)
    if gid is not None:
        return q.where(UsageDaily.group_id == gid)
    return q


def _series(db: Session, win: Window, gid: int | None, metrics) -> dict[str, list[int]]:
    """Summe je Zeitpunkt und Kennzahl."""
    index = {b: i for i, b in enumerate(win.buckets)}
    out = {m: [0] * len(win.buckets) for m in metrics}
    if win.unit == "hour":
        q = select(UsageHourly.hour, UsageHourly.metric, func.sum(UsageHourly.value)).where(
            UsageHourly.hour >= win.first_hour, UsageHourly.metric.in_(list(metrics))
        )
        if gid is not None:
            q = q.where(UsageHourly.group_id == gid)
        for hour, metric, value in db.execute(q.group_by(UsageHourly.hour, UsageHourly.metric)):
            i = index.get(hour.astimezone(timezone.utc))
            if i is not None:
                out[metric][i] += int(value or 0)
        return out
    bucket = UsageDaily.day if win.unit == "day" else _month_of(UsageDaily.day)
    q = select(bucket, UsageDaily.metric, func.sum(UsageDaily.value)).where(
        UsageDaily.day >= win.buckets[0], UsageDaily.metric.in_(list(metrics))
    )
    q = _daily_scope(q, gid)
    for b, metric, value in db.execute(q.group_by(bucket, UsageDaily.metric)):
        key = b.date() if isinstance(b, datetime) else b
        i = index.get(key)
        if i is not None:
            out[metric][i] += int(value or 0)
    return out


def _storage_series(db: Session, win: Window, gid: int | None) -> list[int] | None:
    """Speicherstand: je Tag die Summe, je Monat der letzte Tag mit Stand."""
    if win.unit == "hour":
        return None
    q = select(UsageDaily.day, func.sum(UsageDaily.value)).where(
        UsageDaily.metric == "storage_bytes", UsageDaily.day >= win.buckets[0]
    )
    q = _daily_scope(q, gid).group_by(UsageDaily.day)
    per_day = {d: int(v or 0) for d, v in db.execute(q)}
    if win.unit == "day":
        return [per_day.get(d, 0) for d in win.buckets]
    last: dict[date, int] = {}
    for d in sorted(per_day):
        last[d.replace(day=1)] = per_day[d]
    return [last.get(m, 0) for m in win.buckets]


def _group_traffic(db: Session, win: Window) -> dict:
    """Traffic der fünf größten Gruppen je Zeitpunkt, der Rest als „übrige“."""
    totals: dict[int | None, int] = defaultdict(int)
    if win.unit == "hour":
        rows = db.execute(
            select(UsageHourly.group_id, UsageHourly.hour, func.sum(UsageHourly.value))
            .where(UsageHourly.metric == "bytes_out", UsageHourly.hour >= win.first_hour)
            .group_by(UsageHourly.group_id, UsageHourly.hour)
        ).all()
        norm = [(g, h.astimezone(timezone.utc), int(v or 0)) for g, h, v in rows]
    else:
        bucket = UsageDaily.day if win.unit == "day" else _month_of(UsageDaily.day)
        rows = db.execute(
            select(UsageDaily.group_id, bucket, func.sum(UsageDaily.value))
            .where(UsageDaily.metric == "bytes_out", UsageDaily.day >= win.buckets[0])
            .group_by(UsageDaily.group_id, bucket)
        ).all()
        norm = [(g, b.date() if isinstance(b, datetime) else b, int(v or 0)) for g, b, v in rows]
    for g, _b, v in norm:
        totals[g] += v
    top = [g for g, _ in sorted(totals.items(), key=lambda kv: -kv[1]) if g is not None][:TOP_GROUPS]
    names = {g.id: g.name for g in db.execute(select(Group).where(Group.id.in_(top))).scalars()}
    index = {b: i for i, b in enumerate(win.buckets)}
    series: dict[str, list[int]] = {names.get(g, f"Gruppe {g}"): [0] * len(win.buckets) for g in top}
    rest = [0] * len(win.buckets)
    for g, b, v in norm:
        i = index.get(b)
        if i is None:
            continue
        if g in top:
            series[names.get(g, f"Gruppe {g}")][i] += v
        else:
            rest[i] += v
    if any(rest):
        series["übrige"] = rest
    return series


def _mails(db: Session, win: Window, gid: int | None) -> int:
    q = select(func.coalesce(func.sum(MailUsage.sent), 0)).where(MailUsage.day >= win.first_day)
    if gid is not None:
        q = q.where(MailUsage.group_id == gid)
    return int(db.execute(q).scalar_one())


def _users_in(db: Session, gid: int | None) -> list[User]:
    q = select(User).where(User.deleted_at.is_(None), User.is_system.is_(False))
    if gid is not None:
        q = q.where(User.group_id == gid)
    return list(db.execute(q.order_by(User.id)).scalars())


def _sums_by(db: Session, column, win: Window, gid: int | None) -> dict:
    """Summen je Konto oder Gruppe über den Zeitraum."""
    q = select(column, UsageDaily.metric, func.sum(UsageDaily.value)).where(
        UsageDaily.day >= win.first_day, UsageDaily.metric.in_(SUM_METRICS)
    )
    q = _daily_scope(q, gid).group_by(column, UsageDaily.metric)
    out: dict = defaultdict(lambda: {m: 0 for m in SUM_METRICS})
    for key, metric, value in db.execute(q):
        out[key][metric] += int(value or 0)
    return out


def _alerts_hit(db: Session, gid: int | None, user_ids: list[int]) -> int:
    month = usage_limits.month_start()
    q = select(func.count()).select_from(UsageAlert).where(
        UsageAlert.month == month, UsageAlert.level == "hit"
    )
    if gid is not None:
        from sqlalchemy import and_, or_

        q = q.where(or_(
            and_(UsageAlert.scope == "group", UsageAlert.ref == gid),
            and_(UsageAlert.scope == "user", UsageAlert.ref.in_(user_ids or [0])),
        ))
    return int(db.execute(q).scalar_one())


def month_traffic(db: Session, gid: int | None, user_id: int | None = None) -> int:
    """Ausgelieferte Bytes seit Monatsanfang (Ortszeit), ohne den Zähler im Speicher."""
    q = select(func.coalesce(func.sum(UsageDaily.value), 0)).where(
        UsageDaily.metric == "bytes_out", UsageDaily.day >= usage_limits.month_start()
    )
    return int(db.execute(_daily_scope(q, gid, user_id)).scalar_one())


def overview(db: Session, range_key: str, gid: int | None, *, per_group: bool) -> dict:
    """Alles für die Seite: Kacheln, Reihen, Tabelle.

    ``per_group``: Tabelle je Gruppe (Instanz-Ansicht mit Gruppen), sonst je Konto.
    """
    win = window(range_key)
    series = _series(db, win, gid, SUM_METRICS)
    users = _users_in(db, gid)
    ids = [u.id for u in users]
    used = storage.storage_used_by_users(db, ids)
    totals = {m: sum(series[m]) for m in SUM_METRICS}
    totals["storage_bytes"] = sum(used.values())
    totals["mails"] = _mails(db, win, gid)
    totals["limits_hit"] = _alerts_hit(db, gid, ids)

    if gid is not None:
        with group_settings.scope(db, gid):
            group_mb = int(settings_repo.get_scalar(db, usage_limits.GROUP_KEY, 0) or 0)
            user_mb = int(settings_repo.get_scalar(db, usage_limits.USER_KEY, 0) or 0)
    else:
        group_mb, user_mb = 0, usage_limits.values(db)[usage_limits.USER_KEY]
    month = {"used_bytes": month_traffic(db, gid), "limit_mb": group_mb}

    if per_group:
        sums = _sums_by(db, UsageDaily.group_id, win, None)
        groups = list(db.execute(select(Group).order_by(Group.name)).scalars())
        members: dict[int | None, list[int]] = defaultdict(list)
        for u in users:
            members[u.group_id].append(u.id)
        rows = []
        for g in groups:
            s = sums.get(g.id, {m: 0 for m in SUM_METRICS})
            rows.append({
                "kind": "group", "id": g.id, "name": g.name, "members": len(members.get(g.id, [])),
                **s, "storage_bytes": sum(used.get(uid, 0) for uid in members.get(g.id, [])),
            })
        if None in members or None in sums:
            s = sums.get(None, {m: 0 for m in SUM_METRICS})
            rows.append({
                "kind": "group", "id": None, "name": "ohne Gruppe", "members": len(members.get(None, [])),
                **s, "storage_bytes": sum(used.get(uid, 0) for uid in members.get(None, [])),
            })
    else:
        sums = _sums_by(db, UsageDaily.user_id, win, gid)
        rows = []
        for u in users:
            s = sums.get(u.id, {m: 0 for m in SUM_METRICS})
            rows.append({
                "kind": "user", "id": u.id,
                "name": " ".join(p for p in (u.first_name, u.last_name) if p) or u.email or f"Konto {u.id}",
                "email": u.email, "role": u.role, **s, "storage_bytes": used.get(u.id, 0),
            })
    rows.sort(key=lambda r: -r["bytes_out"])

    return {
        "range": win.key,
        "unit": win.unit,
        "labels": win.labels,
        "series": series,
        "storage_series": _storage_series(db, win, gid),
        "group_traffic": _group_traffic(db, win) if per_group else None,
        "totals": totals,
        "month_traffic": month,
        "user_limit_mb": user_mb,
        "table_kind": "group" if per_group else "user",
        "table_since_yesterday": win.since_yesterday,
        "rows": rows,
    }


def user_detail(db: Session, range_key: str, user: User) -> dict:
    """Summen eines Kontos und seine meistgenutzten Seiten (nur Summen, keine Reihen)."""
    win = window(range_key)
    sums = _sums_by(db, UsageDaily.user_id, win, None).get(user.id, {m: 0 for m in SUM_METRICS})
    totals = dict(sums)
    totals["storage_bytes"] = storage.storage_used_by_users(db, [user.id]).get(user.id, 0)
    rows = db.execute(
        select(UsageDaily.page_id, UsageDaily.metric, func.sum(UsageDaily.value))
        .where(
            UsageDaily.user_id == user.id,
            UsageDaily.page_id.is_not(None),
            UsageDaily.metric.in_(("views", "bytes_out")),
            UsageDaily.day >= win.first_day,
        )
        .group_by(UsageDaily.page_id, UsageDaily.metric)
    ).all()
    per_page: dict[int, dict[str, int]] = defaultdict(lambda: {"views": 0, "bytes_out": 0})
    for pid, metric, value in rows:
        per_page[pid][metric] += int(value or 0)
    top = sorted(per_page.items(), key=lambda kv: (-kv[1]["bytes_out"], -kv[1]["views"]))[:TOP_PAGES]
    pages = {
        p.id: p for p in db.execute(
            select(Page).where(Page.id.in_([pid for pid, _ in top]), Page.user_id == user.id)
        ).scalars()
    }
    titles = []
    for pid, s in top:
        page = pages.get(pid)
        if page is None:
            continue
        titles.append({"page_id": pid, "title": page.title, "deleted": page.deleted_at is not None, **s})
    month_used = month_traffic(db, None, user.id)
    return {
        "range": win.key,
        "since_yesterday": win.since_yesterday,
        "user": {
            "id": user.id,
            "name": " ".join(p for p in (user.first_name, user.last_name) if p) or user.email,
            "email": user.email,
            "group_id": user.group_id,
        },
        "totals": totals,
        "month_traffic": {"used_bytes": month_used},
        "top_pages": titles,
    }
