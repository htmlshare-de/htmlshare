"""Statistik: Zähler im Arbeitsspeicher, je Minute in Tages- und Stundenzeilen.

Gezählt wird ohne Datenbankzugriff je Aufruf: ``add`` erhöht einen Zähler im
Speicher, der Takt ``tick`` schreibt ihn jede Minute per UPSERT in
``usage_daily`` (Tag in Ortszeit, Kennzahl, Gruppe, Konto, Seite) und
``usage_hourly`` (Stunde in UTC, Kennzahl, Gruppe). Weil nur addiert wird,
schadet ein zweiter Prozess nicht. Scheitert das Schreiben, kommt der Zähler
zurück und geht beim nächsten Takt mit.

Die Gruppe eines Kontos löst erst der Takt auf (eine Abfrage je Takt), damit
die Zählstellen keine Sitzung brauchen. Maßgeblich ist die Gruppe zum
Zeitpunkt des Schreibens.

Kennzahlen: siehe ``METRICS``. ``page_id`` tragen nur ``views`` und
``bytes_out``. ``storage_bytes`` ist ein Stand, den ``snapshot_storage``
einmal am Tag schreibt (überschreibt statt addiert).

Den ausgelieferten Traffic zählt ``UsageMiddleware``: Routen markieren eine
Antwort mit ``mark_delivery``, die Middleware zählt die tatsächlich
gesendeten Bytes (Teil-Anfragen nur den Teil, 304 nichts).
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Iterable

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import User
from . import localtime

log = logging.getLogger(__name__)

METRICS = (
    "views",          # Aufrufe freigegebener Seiten
    "bytes_out",      # ausgelieferte Bytes (pages-Host)
    "bytes_in",       # hochgeladene Bytes
    "renders",        # Läufe des Renderers (Vorschaubilder, Linksammlung)
    "video_seconds",  # Arbeitszeit der Video-Umwandlung
    "api_requests",   # Anfragen mit Token (API, KI-Assistenten)
    "storage_bytes",  # Stand des belegten Speichers (einmal am Tag)
)
PAGE_METRICS = frozenset({"views", "bytes_out"})
STATE_KEY = "hs_usage"

# Schlüssel im Speicher: (Stunde UTC, Kennzahl, Konto, Seite) → Summe
_Key = tuple[datetime, str, "int | None", "int | None"]
_lock = threading.Lock()
_counts: dict[_Key, int] = defaultdict(int)


def now() -> datetime:
    return datetime.now(timezone.utc)


def _hour(at: datetime) -> datetime:
    at = at.astimezone(timezone.utc)
    return at.replace(minute=0, second=0, microsecond=0)


def add(
    metric: str,
    value: int,
    *,
    user_id: int | None,
    page_id: int | None = None,
    at: datetime | None = None,
) -> None:
    """Zähler erhöhen. Billig und ohne Datenbank; Fehler fallen nie nach außen."""
    if metric not in METRICS or metric == "storage_bytes":
        raise ValueError(metric)
    try:
        n = int(value)
    except (TypeError, ValueError):
        return
    if n <= 0:
        return
    key = (_hour(at or now()), metric, user_id, page_id if metric in PAGE_METRICS else None)
    with _lock:
        _counts[key] += n


def pending() -> dict[_Key, int]:
    """Kopie der noch nicht geschriebenen Zähler (für Tests und die 24-Stunden-Sicht)."""
    with _lock:
        return dict(_counts)


def _take() -> dict[_Key, int]:
    with _lock:
        taken = dict(_counts)
        _counts.clear()
    return taken


def _give_back(taken: dict[_Key, int]) -> None:
    with _lock:
        for key, n in taken.items():
            _counts[key] += n


def reset() -> None:
    """Zähler leeren (Tests)."""
    with _lock:
        _counts.clear()


def _groups_of(db: Session, user_ids: Iterable[int]) -> dict[int, int | None]:
    ids = sorted({u for u in user_ids if u is not None})
    if not ids:
        return {}
    rows = db.execute(select(User.id, User.group_id).where(User.id.in_(ids))).all()
    return {uid: gid for uid, gid in rows}


def _existing_pages(db: Session, page_ids: Iterable[int | None]) -> set[int]:
    from ..models import Page

    ids = sorted({p for p in page_ids if p is not None})
    if not ids:
        return set()
    return set(db.execute(select(Page.id).where(Page.id.in_(ids))).scalars())


_DAILY_SQL = text(
    "INSERT INTO usage_daily (day, metric, group_id, user_id, page_id, value) "
    "VALUES (:day, :metric, :gid, :uid, :pid, :n) "
    "ON CONFLICT (day, metric, (COALESCE(group_id, 0)), (COALESCE(user_id, 0)), "
    "(COALESCE(page_id, 0))) DO UPDATE SET value = usage_daily.value + EXCLUDED.value"
)
_HOURLY_SQL = text(
    "INSERT INTO usage_hourly (hour, metric, group_id, value) "
    "VALUES (:hour, :metric, :gid, :n) "
    "ON CONFLICT (hour, metric, (COALESCE(group_id, 0))) "
    "DO UPDATE SET value = usage_hourly.value + EXCLUDED.value"
)


def flush(db: Session) -> int:
    """Zähler in die Tabellen schreiben. Gibt die Zahl der Zeilen zurück."""
    taken = _take()
    if not taken:
        return 0
    try:
        groups = _groups_of(db, (k[2] for k in taken))
        pages = _existing_pages(db, (k[3] for k in taken))
        daily: dict[tuple, int] = defaultdict(int)
        hourly: dict[tuple, int] = defaultdict(int)
        for (hour, metric, uid, pid), n in taken.items():
            # Gelöschte Konten: Zahl bleibt ohne Konto und Gruppe stehen.
            known = uid in groups
            gid = groups.get(uid) if known else None
            uid_db = uid if known else None
            # Seite inzwischen gelöscht: Zahl bleibt ohne Seite stehen.
            pid = pid if pid in pages else None
            day = localtime.to_local(hour).date()
            daily[(day, metric, gid, uid_db, pid)] += n
            hourly[(hour, metric, gid)] += n
        for (day, metric, gid, uid, pid), n in daily.items():
            db.execute(_DAILY_SQL, {"day": day, "metric": metric, "gid": gid,
                                    "uid": uid, "pid": pid, "n": n})
        for (hour, metric, gid), n in hourly.items():
            db.execute(_HOURLY_SQL, {"hour": hour, "metric": metric, "gid": gid, "n": n})
        db.commit()
        return len(daily) + len(hourly)
    except Exception:
        db.rollback()
        _give_back(taken)
        raise


def _flush_safely(db: Session) -> None:
    try:
        flush(db)
    except Exception:
        log.exception("Statistik: Zähler konnten nicht geschrieben werden, nächster Versuch im nächsten Takt.")


def run_once(db: Session, at: datetime | None = None) -> list:
    """Zähler schreiben, dann die Traffic-Grenzen prüfen. Gibt neue Warnungen zurück."""
    from . import usage_limits

    _flush_safely(db)
    try:
        return usage_limits.check(db, at)
    except Exception:
        db.rollback()
        log.exception("Statistik: Prüfung der Traffic-Grenzen gescheitert.")
        return []


def _run_once_new_session() -> list:
    with SessionLocal() as db:
        return run_once(db)


async def tick() -> None:
    """Job-Einstieg (APScheduler, jede Minute). Die Datenbankarbeit läuft im Thread."""
    import asyncio

    from . import usage_limits

    alerts = await asyncio.to_thread(_run_once_new_session)
    await usage_limits.send(alerts)


def shutdown() -> None:
    """Beim Herunterfahren ein letztes Mal schreiben."""
    with SessionLocal() as db:
        _flush_safely(db)


def snapshot_storage(db: Session, at: datetime | None = None) -> int:
    """Speicherstand je Konto als ``storage_bytes`` für den Tag schreiben."""
    from . import storage

    day = localtime.to_local(at or now()).date()
    rows = db.execute(
        select(User.id, User.group_id).where(User.deleted_at.is_(None), User.is_system.is_(False))
    ).all()
    used = storage.storage_used_by_users(db, [r[0] for r in rows])
    # Nach einem Gruppenwechsel am selben Tag stünde der Stand sonst doppelt da.
    db.execute(
        text("DELETE FROM usage_daily WHERE day = :day AND metric = 'storage_bytes'"),
        {"day": day},
    )
    for uid, gid in rows:
        db.execute(
            text(
                "INSERT INTO usage_daily (day, metric, group_id, user_id, page_id, value) "
                "VALUES (:day, 'storage_bytes', :gid, :uid, NULL, :n) "
                "ON CONFLICT (day, metric, (COALESCE(group_id, 0)), (COALESCE(user_id, 0)), "
                "(COALESCE(page_id, 0))) DO UPDATE SET value = EXCLUDED.value"
            ),
            {"day": day, "gid": gid, "uid": uid, "n": int(used.get(uid, 0))},
        )
    db.commit()
    return len(rows)


def storage_tick() -> None:
    """Job-Einstieg (APScheduler, täglich 03:30)."""
    with SessionLocal() as db:
        try:
            snapshot_storage(db)
        except Exception:
            db.rollback()
            log.exception("Statistik: Speicherstand konnte nicht geschrieben werden.")


# --- Traffic der Auslieferung ----------------------------------------------------


def mark_delivery(request, *, user_id: int | None, page_id: int | None = None) -> None:
    """Antwort dieser Anfrage als Auslieferung von ``user_id`` zählen."""
    try:
        request.scope.setdefault("state", {})[STATE_KEY] = (user_id, page_id)
    except Exception:  # nie die Auslieferung stören
        pass


class UsageMiddleware:
    """Zählt die gesendeten Bytes markierter Antworten (``mark_delivery``)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        # Vorher anlegen, damit Kopien des Scope denselben Zustand teilen.
        state = scope.setdefault("state", {})
        sent = 0
        status = 0

        async def counting_send(message):
            nonlocal sent, status
            if message.get("type") == "http.response.start":
                status = int(message.get("status") or 0)
            elif message.get("type") == "http.response.body":
                sent += len(message.get("body") or b"")
            await send(message)

        try:
            await self.app(scope, receive, counting_send)
        finally:
            mark = state.get(STATE_KEY)
            if mark is not None and sent and 200 <= status < 300 and scope.get("method") != "HEAD":
                user_id, page_id = mark
                try:
                    add("bytes_out", sent, user_id=user_id, page_id=page_id)
                except Exception:
                    pass


# --- Fristen (services/cleanup.py) ---------------------------------------------

ACCESS_LOG_DAYS = 90
HOURLY_DAYS = 8
DAILY_DAYS = 400
ALERT_DAYS = 400
_BATCH = 10_000
# Erster Tag (Ortszeit), ab dem ``access_log`` noch vollständig ist; davor
# zählen die Tageszeilen. Leer, solange das Aufräumen nie gelöscht hat.
HORIZON_KEY = "access_log_complete_from"


def horizon(db: Session) -> date | None:
    from . import settings as settings_repo

    value = settings_repo.get_scalar(db, HORIZON_KEY, "") or ""
    try:
        return date.fromisoformat(str(value)) if value else None
    except ValueError:
        return None


def cleanup(db: Session, at: datetime) -> dict[str, int]:
    """Alte Zeilen löschen (ohne Commit). ``access_log`` in Stapeln, ganze Tage."""
    from . import settings as settings_repo

    today = localtime.to_local(at).date()
    keep_from = today - timedelta(days=ACCESS_LOG_DAYS)
    cut = localtime.day_start(keep_from)
    out = {"access_log": 0}
    while True:
        n = db.execute(
            text(
                "DELETE FROM access_log WHERE id IN ("
                "SELECT id FROM access_log WHERE accessed_at < :cut LIMIT :n)"
            ),
            {"cut": cut, "n": _BATCH},
        ).rowcount or 0
        out["access_log"] += n
        if n < _BATCH:
            break
    before = horizon(db)
    if before is None or before < keep_from:
        settings_repo.set_value(db, HORIZON_KEY, keep_from.isoformat())
    out["usage_hourly"] = db.execute(
        text("DELETE FROM usage_hourly WHERE hour < :cut"),
        {"cut": at - timedelta(days=HOURLY_DAYS)},
    ).rowcount or 0
    out["usage_daily"] = db.execute(
        text("DELETE FROM usage_daily WHERE day < :cut"),
        {"cut": today - timedelta(days=DAILY_DAYS)},
    ).rowcount or 0
    out["usage_alerts"] = db.execute(
        text("DELETE FROM usage_alerts WHERE month < :cut"),
        {"cut": today - timedelta(days=ALERT_DAYS)},
    ).rowcount or 0
    return out


# --- Statistik je Seite (Lehrkraft) -----------------------------------------------


def page_views(db: Session, page_ids: list[int], days: int, at: datetime | None = None):
    """Aufrufe der Seiten je Tag über ``days`` Tage: ``(summe, {datum: zahl})``.

    Ab dem Horizont (``HORIZON_KEY``) kommen die Aufrufe roh aus
    ``access_log`` (sofort aktuell), davor aus den Tageszeilen (``views``).
    So bleibt die Statistik über 365 Tage voll, obwohl ``access_log`` nach
    90 Tagen weg ist, und kein Aufruf zählt doppelt.
    """
    from ..models import AccessLog, UsageDaily

    if not page_ids:
        return 0, {}
    at = at or now()
    since = at - timedelta(days=days)
    edge = horizon(db)
    raw_from = since if edge is None else max(since, localtime.day_start(edge))
    buckets: dict[str, int] = defaultdict(int)
    for ts in db.execute(
        select(AccessLog.accessed_at).where(
            AccessLog.page_id.in_(page_ids),
            AccessLog.accessed_at >= raw_from,
        )
    ).scalars():
        buckets[localtime.to_local(ts).date().isoformat()] += 1
    if edge is not None and localtime.to_local(since).date() < edge:
        rows = db.execute(
            select(UsageDaily.day, UsageDaily.value).where(
                UsageDaily.metric == "views",
                UsageDaily.page_id.in_(page_ids),
                UsageDaily.day >= localtime.to_local(since).date(),
                UsageDaily.day < edge,
            )
        ).all()
        for day, value in rows:
            buckets[day.isoformat()] += int(value)
    return sum(buckets.values()), dict(buckets)
