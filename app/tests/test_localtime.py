"""Deutsche Ortszeit (services/localtime.py) und Zeitzone der Morgenjobs."""
from __future__ import annotations

from datetime import datetime, timezone

from app.services import localtime


def test_formats_in_berlin_time_winter_and_summer():
    winter = datetime(2026, 11, 6, 13, 48, tzinfo=timezone.utc)
    assert localtime.fmt_datetime(winter) == "06.11.2026, 14:48 Uhr"
    summer = datetime(2026, 7, 1, 22, 30, tzinfo=timezone.utc)
    assert localtime.fmt_datetime(summer) == "02.07.2026, 00:30 Uhr"
    assert localtime.fmt_date(summer) == "02.07.2026"


def test_naive_values_count_as_utc():
    assert localtime.fmt_datetime(datetime(2026, 11, 6, 23, 30)) == "07.11.2026, 00:30 Uhr"


def test_scheduler_runs_in_local_zone():
    from app.main import scheduler

    assert str(scheduler.timezone) == str(localtime.TZ) == "Europe/Berlin"


def test_fallback_to_utc_on_unknown_zone(monkeypatch):
    monkeypatch.setenv("APP_TIMEZONE", "Nirgendwo/Gibtsnicht")
    assert localtime._load_zone() is timezone.utc
