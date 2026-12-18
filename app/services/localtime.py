"""Deutsche Ortszeit für Mails, Notizen, Oberfläche und geplante Jobs.

Die Container laufen auf UTC (VM 117: Host Etc/UTC, ``TZ`` leer). Daten in
der Datenbank bleiben UTC; nur was Menschen lesen und wann die Morgenjobs
starten, richtet sich nach ``APP_TIMEZONE`` (Standard ``Europe/Berlin``).
Fehlen die Zonendaten im Image, wird auf UTC zurückgefallen statt
abzustürzen — wie beim Druckbogen der Einladungen.
"""
from __future__ import annotations

import os
from datetime import date, datetime, time, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _load_zone() -> tzinfo:
    name = (os.environ.get("APP_TIMEZONE") or "Europe/Berlin").strip()
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return timezone.utc


TZ: tzinfo = _load_zone()


def to_local(value: datetime) -> datetime:
    """Zeitpunkt in Ortszeit; naive Werte gelten als UTC."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(TZ)


def now() -> datetime:
    return datetime.now(TZ)


def today() -> date:
    return now().date()


def day_start(day: date) -> datetime:
    """0 Uhr Ortszeit dieses Tages als Zeitpunkt mit Zone (für Vergleiche mit UTC-Spalten)."""
    return datetime.combine(day, time.min, tzinfo=TZ)


def fmt_date(value: datetime) -> str:
    return to_local(value).strftime("%d.%m.%Y")


def fmt_datetime(value: datetime) -> str:
    """z. B. ``06.11.2026, 14:48 Uhr``."""
    return to_local(value).strftime("%d.%m.%Y, %H:%M Uhr")
