"""Tagesgrenze für Mails.

Jede Mail der App geht durch ``mail.send`` oder ``mail.send_broadcast`` und
wird hier gezählt: je Kalendertag (Ortszeit), Gruppe des Empfängers und Art.
Gezählt werden Empfänger, nicht Nachrichten. Zwei Grenzen:

- ``mail_max_per_day`` — die ganze Instanz (schützt das Postfach beim
  Anbieter, gilt auch ohne Gruppen),
- ``mail_max_per_day_group`` — je Gruppe, je Gruppe überschreibbar.

``0`` heißt keine Grenze. Was an der Grenze passiert, hängt an der Art:

- ``invite``, ``reset`` — die Mail geht nicht raus; die Oberfläche zeigt den
  Link zum Weitergeben (derselbe Rückfall wie bei gestörtem Versand).
- ``transfer`` — die Mail entfällt; die Sendung liegt trotzdem im Postkorb.
- ``reminder``, ``backup`` — wird gehalten; der Job markiert nichts und holt
  es am nächsten Tag nach.
- ``broadcast`` — die Rundmail wird vorab ganz abgelehnt (``remaining``).
- ``feedback`` — die Mail geht nicht raus; das Modal meldet es und behält
  den Inhalt (routers/feedback.py). Zählt nur gegen die Grenze der Instanz.
- ``account``, ``system`` — gehen immer raus und werden nur gezählt.

Solange „Budgets und Mail-Grenze nur beobachten“ an ist (Vorgabe), wird
gezählt und protokolliert, aber nichts gehalten.

Gezählt wird in einer eigenen kurzen Datenbank-Sitzung: Der Zähler soll
weder die Transaktion des Aufrufers festschreiben noch mit ihr verschwinden.
"""
from __future__ import annotations

import logging
from datetime import date, timedelta

from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from ..models import MailUsage
from . import localtime, throttle

log = logging.getLogger(__name__)

KINDS = (
    "invite", "reset", "transfer", "reminder", "backup", "broadcast", "account", "system",
    "feedback", "video",
)
# Gehen immer raus: kündigen eine Löschung an bzw. gehen an Superadmins.
ALWAYS = frozenset({"account", "system"})
RETENTION_DAYS = 90
INSTANCE_KEY = "mail_max_per_day"
GROUP_KEY = "mail_max_per_day_group"


def today() -> date:
    return localtime.today()


def _session():
    from ..db import SessionLocal

    return SessionLocal()


# --- Grenzen ----------------------------------------------------------------------


def instance_limit(db: Session) -> int:
    return int(throttle.mail_limit(db, INSTANCE_KEY, None))


def group_limit(db: Session, gid: int | None) -> int:
    """Grenze der Gruppe; 0 = keine. Ohne Gruppen oder ohne Gruppe: 0."""
    if gid is None or not throttle.groups_on(db):
        return 0
    return int(throttle.mail_limit(db, GROUP_KEY, gid))


def sent_today(gid: int | None = None, *, instance: bool = False) -> int:
    """Heute verschickte Empfänger: der Instanz (``instance``) oder einer Gruppe."""
    with _session() as s:
        stmt = select(func.coalesce(func.sum(MailUsage.sent), 0)).where(MailUsage.day == today())
        if not instance:
            stmt = stmt.where(MailUsage.group_id == gid)
        return int(s.execute(stmt).scalar_one())


def sent_today_by_group(group_ids: list[int]) -> dict[int, int]:
    if not group_ids:
        return {}
    with _session() as s:
        rows = s.execute(
            select(MailUsage.group_id, func.coalesce(func.sum(MailUsage.sent), 0))
            .where(MailUsage.day == today(), MailUsage.group_id.in_(group_ids))
            .group_by(MailUsage.group_id)
        ).all()
    return {gid: int(n) for gid, n in rows}


def remaining(db: Session, gid: int | None, *, skip_group: bool = False) -> int | None:
    """Wie viele Empfänger heute noch gehen; ``None`` = keine Grenze."""
    rest: list[int] = []
    total = instance_limit(db)
    if total:
        rest.append(max(0, total - sent_today(instance=True)))
    own = 0 if skip_group else group_limit(db, gid)
    if own:
        rest.append(max(0, own - sent_today(gid)))
    return min(rest) if rest else None


# --- Zählen -----------------------------------------------------------------------


def count(kind: str, gid: int | None, n: int, *, held: bool = False) -> None:
    """``n`` Empfänger als verschickt (oder gehalten) zählen. Fehler nur ins Log."""
    if n <= 0:
        return
    column = "held" if held else "sent"
    try:
        with _session() as s:
            s.execute(
                text(
                    "INSERT INTO mail_usage (day, group_id, kind, sent, held) "
                    "VALUES (:day, :gid, :kind, :sent, :held) "
                    "ON CONFLICT (day, (COALESCE(group_id, 0)), kind) DO UPDATE SET "
                    f"{column} = mail_usage.{column} + :n"
                ),
                {
                    "day": today(), "gid": gid, "kind": kind[:16], "n": n,
                    "sent": 0 if held else n, "held": n if held else 0,
                },
            )
            s.commit()
    except Exception:  # noqa: BLE001 — der Zähler darf keinen Versand verhindern
        log.exception("Mail-Zähler: Schreiben fehlgeschlagen")


def exceeded(db: Session, gid: int | None, n: int, *, skip_group: bool = False) -> str | None:
    """Welche Grenze ``n`` weitere Empfänger überschreiten würden: ``group`` | ``total``."""
    own = 0 if skip_group else group_limit(db, gid)
    if own and sent_today(gid) + n > own:
        return "group"
    total = instance_limit(db)
    if total and sent_today(instance=True) + n > total:
        return "total"
    return None


def check(
    db: Session, kind: str, gid: int | None, n: int, *, skip_group: bool = False
) -> bool:
    """Darf diese Mail raus? ``False`` = halten.

    Protokolliert einen Treffer unter „Erreichte Zugriffsgrenzen“, auch im
    Beobachtungsmodus. Arten aus ``ALWAYS`` gehen immer raus.
    """
    if kind in ALWAYS:
        return True
    which = exceeded(db, gid, n, skip_group=skip_group)
    if which is None:
        return True
    observe = throttle.budgets_observed(db)
    if which == "group":
        throttle.record_hit(GROUP_KEY, "group", not observe, ("group", str(gid)))
    else:
        throttle.record_hit(INSTANCE_KEY, "total", not observe, ("instance", "mail"))
    log.warning(
        "Tagesgrenze für Mails (%s) erreicht: Art %s, Gruppe %s%s",
        which, kind, gid, " — nur beobachtet" if observe else "",
    )
    if observe:
        return True
    count(kind, gid, n, held=True)
    return False


# --- Aufräumen und Anzeige -----------------------------------------------------------


def cleanup(db: Session) -> int:
    """Zeilen älter als ``RETENTION_DAYS`` löschen. Caller commitet."""
    cutoff = today() - timedelta(days=RETENTION_DAYS)
    return db.execute(delete(MailUsage).where(MailUsage.day < cutoff)).rowcount or 0
