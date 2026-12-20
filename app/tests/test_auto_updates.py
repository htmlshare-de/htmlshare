"""Zeitplan für automatische Updates (``services/updates.plan_auto``).

Gleiche Helfer wie ``test_admin_updates.py``: Queue-Verzeichnis in
``tmp_path``, angehaltene Uhr, abgefangene Mails.

Uhr: Freitag, 06.11.2026 12:00 UTC = 13:00 Uhr in Berlin (MEZ). Laufende
Version laut ``releases.json``: v0.6.0; ``v0.6.1`` erschien am selben Tag um
09:00 UTC, ``v0.7.0-rc1`` ohne Datum, ``v0.8.0`` braucht einen Zwischenstopp.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.exc import IntegrityError

from app import version as version_mod
from app.exceptions import ValidationError
from app.models import AppUpdate
from app.services import updates
from app.services import settings as settings_repo
from app.tests.test_admin_updates import (  # noqa: F401 — Fixtures
    BASE,
    _actions,
    _err,
    _fresh,
    _releases,
    _rows,
    _set,
    _status,
    clock,
    outbox,
    queue,
    ready,
)

UTC = timezone.utc


def _cfg(**kw) -> updates.AutoConfig:
    raw = {"enabled": True, "days": [0, 1, 2, 3, 4, 5, 6], "time": "16:00",
           "scope": "patch", "min_age_days": 2}
    raw.update(kw)
    return updates.validate_auto(raw)


def _auto(db, **kw) -> None:
    cfg = _cfg(**kw)
    for key, value in (
        ("auto_update_enabled", cfg.enabled),
        ("auto_update_days", list(cfg.days)),
        ("auto_update_time", cfg.time),
        ("auto_update_scope", cfg.scope),
        ("auto_update_min_age_days", cfg.min_age_days),
    ):
        settings_repo.set_value(db, key, value)
    db.commit()


@pytest.fixture(autouse=True)
def _running(monkeypatch):
    # Im Test-Container steht APP_VERSION auf der echten Version; hier zählt
    # der Stand aus releases.json.
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.6.0")


def _plan_rows(db) -> list[AppUpdate]:
    return [r for r in _rows(db) if r.kind == "plan"]


# --- Eingaben -------------------------------------------------------------------


@pytest.mark.parametrize("field,value", [
    ("days", []),
    ("days", [7]),
    ("days", [True]),
    ("time", "24:00"),
    ("time", "7 Uhr"),
    ("scope", "major"),
    ("min_age_days", 31),
    ("min_age_days", -1),
])
def test_validate_rejects_bad_values(field, value):
    with pytest.raises(ValidationError) as exc:
        _cfg(**{field: value})
    assert exc.value.detail["field"] == field


def test_defaults():
    d = settings_repo.DEFAULTS
    assert d["auto_update_enabled"] is False
    assert d["auto_update_time"] == "16:00"
    assert d["auto_update_scope"] == "patch"
    assert d["auto_update_min_age_days"] == 2


# --- Nächster Termin --------------------------------------------------------------


def test_next_slot_same_day_next_day_and_weekday():
    fri_noon = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)
    assert updates.next_slot(_cfg(), fri_noon) == datetime(2026, 11, 6, 15, 0, tzinfo=UTC)
    # Weniger als 5 Minuten vorher: nächster Tag.
    late = datetime(2026, 11, 6, 14, 57, tzinfo=UTC)
    assert updates.next_slot(_cfg(), late) == datetime(2026, 11, 7, 15, 0, tzinfo=UTC)
    # Nur sonntags.
    assert updates.next_slot(_cfg(days=[6]), fri_noon) == datetime(2026, 11, 8, 15, 0, tzinfo=UTC)
    # Sonntag kurz nach dem Termin: eine Woche später.
    sun = datetime(2026, 11, 8, 15, 1, tzinfo=UTC)
    assert updates.next_slot(_cfg(days=[6]), sun) == datetime(2026, 11, 15, 15, 0, tzinfo=UTC)


def test_next_slot_keeps_wall_clock_over_dst():
    # Ende der Sommerzeit am 25.10.2026: 16:00 Uhr MEZ = 15:00 UTC.
    sat = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
    assert updates.next_slot(_cfg(days=[6]), sat) == datetime(2026, 10, 25, 15, 0, tzinfo=UTC)
    # Beginn der Sommerzeit am 29.03.2026: 16:00 Uhr MESZ = 14:00 UTC.
    sat = datetime(2026, 3, 28, 12, 0, tzinfo=UTC)
    assert updates.next_slot(_cfg(days=[6]), sat) == datetime(2026, 3, 29, 14, 0, tzinfo=UTC)


# --- Auswahl ------------------------------------------------------------------------


def test_candidate_patch_respects_maturity(client, ready, db, clock):
    rel = updates.load_releases()
    slot = updates.next_slot(_cfg(), clock())
    item, reason, mature = updates.auto_candidate(db, rel, _cfg(), slot)
    assert item is None and reason == "maturing"
    assert mature == datetime(2026, 11, 8, 9, 0, tzinfo=UTC)
    item, reason, _ = updates.auto_candidate(db, rel, _cfg(min_age_days=0), slot)
    assert item["tag"] == "v0.6.1" and reason == "ok"


def test_candidate_all_takes_prerelease_only_without_maturity(client, ready, db, clock):
    rel = updates.load_releases()
    slot = updates.next_slot(_cfg(), clock())
    item, _, _ = updates.auto_candidate(db, rel, _cfg(scope="all", min_age_days=0), slot)
    assert item["tag"] == "v0.7.0-rc1"  # v0.8.0 ist nicht erlaubt (Zwischenstopp)
    # Mit Reifezeit fällt die Vorabversion ohne Datum weg.
    item, reason, _ = updates.auto_candidate(db, rel, _cfg(scope="all", min_age_days=2), slot)
    assert item is None and reason == "maturing"


def test_candidate_skips_failed_but_not_rescheduled(client, ready, db, clock):
    rel = updates.load_releases()
    slot = updates.next_slot(_cfg(), clock())
    row = AppUpdate(request_id="r-failed-0001", kind="plan", target_version="v0.6.1",
                    status="cancelled", host_message=updates.PLAN_RESCHEDULED,
                    requested_at=clock(), updated_at=clock())
    db.add(row)
    db.commit()
    item, _, _ = updates.auto_candidate(db, rel, _cfg(min_age_days=0), slot)
    assert item["tag"] == "v0.6.1"
    row.status = "failed"
    row.host_message = "kam nicht hoch"
    db.commit()
    item, reason, _ = updates.auto_candidate(db, rel, _cfg(min_age_days=0), slot)
    assert item is None and reason == "nothing"
    assert "v0.6.1" in updates.skipped_tags(db)


def test_candidate_ignores_what_is_already_running(client, ready, db, clock, monkeypatch):
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.6.1")
    rel = updates.load_releases()
    slot = updates.next_slot(_cfg(), clock())
    item, reason, _ = updates.auto_candidate(db, rel, _cfg(min_age_days=0), slot)
    assert item is None and reason == "nothing"


# --- Takt ---------------------------------------------------------------------------


def test_tick_plans_once_and_hands_over_at_slot(client, ready, db, clock, outbox):
    _auto(db, min_age_days=0)
    updates.run_once(db)
    rows = _plan_rows(db)
    assert len(rows) == 1
    row = rows[0]
    assert row.status == "scheduled" and row.target_version == "v0.6.1"
    assert row.scheduled_for == datetime(2026, 11, 6, 15, 0, tzinfo=UTC)
    assert row.requested_by_user_id is None
    assert row.banner_text  # Termin in weniger als 24 Stunden
    assert "update.requested" in _actions(db) and "update.scheduled" in _actions(db)
    # Weitere Takte planen nichts doppelt.
    updates.run_once(db)
    clock.advance(minutes=30)
    updates.run_once(db)
    assert len(_plan_rows(db)) == 1
    assert not (ready.queue / "request.json").exists()
    # Zum Termin geht es an den Host.
    clock.t = datetime(2026, 11, 6, 15, 0, tzinfo=UTC)
    updates.run_once(db)
    req = json.loads((ready.queue / "request.json").read_text(encoding="utf-8"))
    assert req["target"] == "v0.6.1"
    assert _plan_rows(db)[0].status == "queued"


def test_banner_only_24_hours_ahead(client, ready, db, clock):
    _auto(db, min_age_days=0, days=[6])
    updates.run_once(db)
    row = _plan_rows(db)[0]
    assert row.scheduled_for == datetime(2026, 11, 8, 15, 0, tzinfo=UTC)
    assert row.banner_text is None
    assert not settings_repo.get_scalar(db, "maintenance_banner_text", "")
    clock.t = datetime(2026, 11, 7, 15, 30, tzinfo=UTC)
    updates.run_once(db)
    db.expire_all()
    assert _plan_rows(db)[0].banner_text
    assert settings_repo.get_scalar(db, "maintenance_banner_text", "") == _plan_rows(db)[0].banner_text


def test_nothing_without_switches_or_with_open_request(client, ready, db, clock):
    _auto(db, min_age_days=0, enabled=False)
    updates.run_once(db)
    assert _plan_rows(db) == []
    _auto(db, min_age_days=0)
    (ready.queue / "request.json").write_text('{"request_id": "fremd"}', encoding="utf-8")
    updates.run_once(db)
    assert _plan_rows(db) == []
    (ready.queue / "request.json").unlink()
    _set(db, "updates_ui_enabled", False)
    updates.run_once(db)
    assert _plan_rows(db) == []


def test_missed_slot_is_planned_again(client, ready, db, clock):
    _auto(db, min_age_days=0)
    updates.run_once(db)
    clock.t = datetime(2026, 11, 6, 15, 31, tzinfo=UTC)  # App war zum Termin aus
    updates.run_once(db)
    rows = _plan_rows(db)
    assert rows[0].status == "cancelled" and rows[0].host_message == updates.PLAN_MISSED
    updates.run_once(db)
    rows = _plan_rows(db)
    assert len(rows) == 2 and rows[1].status == "scheduled"
    assert rows[1].scheduled_for == datetime(2026, 11, 7, 15, 0, tzinfo=UTC)


def test_failed_auto_update_is_not_retried(client, ready, db, clock):
    _auto(db, min_age_days=0)
    updates.run_once(db)
    clock.t = datetime(2026, 11, 6, 15, 0, tzinfo=UTC)
    updates.run_once(db)
    row = _plan_rows(db)[0]
    (ready.queue / "request.json").unlink()  # Host übernimmt
    _status(ready.queue, row.request_id, "rolled_back", message="kam nicht hoch")
    updates.run_once(db)
    assert _plan_rows(db)[0].status == "rolled_back"
    clock.advance(days=1)
    updates.run_once(db)
    assert len(_plan_rows(db)) == 1
    auto = client.get(BASE).json()["data"]["auto"]
    assert [s["tag"] for s in auto["skipped"]] == ["v0.6.1"]


def test_index_allows_one_open_manual_or_plan(client, ready, db, clock):
    _auto(db, min_age_days=0)
    updates.run_once(db)
    db.add(AppUpdate(request_id="manual-0001", kind="manual", target_version="v0.6.1",
                     status="scheduled", requested_at=clock(), updated_at=clock(),
                     scheduled_for=clock() + timedelta(hours=1)))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


# --- Endpunkt -----------------------------------------------------------------------


def _body(**kw) -> dict:
    body = {"enabled": True, "days": [6], "time": "16:00", "scope": "patch", "min_age_days": 0}
    body.update(kw)
    return body


def test_save_needs_fresh_code_and_valid_values(client, ready, db, clock):
    r = client.put(f"{BASE}/auto", json=_body(days=[]))
    assert r.status_code == 422 and r.json()["error"]["field"] == "days"
    r = client.put(f"{BASE}/auto", json=_body())
    assert r.status_code == 422 and r.json()["error"]["field"] == "code"
    r = client.put(f"{BASE}/auto", json=_body(recovery_code="abcd-efgh"))
    assert r.status_code == 422
    r = client.put(f"{BASE}/auto", json=_body(code=_fresh(ready.secret, clock)))
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["enabled"] is True and data["days"] == [6] and data["min_age_days"] == 0
    assert data["next_target"] == "v0.6.1"
    assert updates.auto_config(db).days == (6,)
    assert "updates.auto.updated" in _actions(db, "updates.")


def test_save_rejects_admin_without_right(client, completed_setup, db, clock, queue):
    _set(db, "updates_ui_enabled", True)  # Admin, aber kein Superadmin
    r = client.put(f"{BASE}/auto", json=_body(code="123456"))
    assert r.status_code == 403


def test_changes_withdraw_open_plan_without_skipping(client, ready, db, clock):
    _auto(db, min_age_days=0)
    updates.run_once(db)
    assert _plan_rows(db)[0].status == "scheduled"
    r = client.put(f"{BASE}/auto", json=_body(days=[6], code=_fresh(ready.secret, clock)))
    assert r.status_code == 200, r.text
    first = _plan_rows(db)[0]
    assert first.status == "cancelled" and first.host_message == updates.PLAN_RESCHEDULED
    updates.run_once(db)
    rows = _plan_rows(db)
    assert len(rows) == 2 and rows[1].scheduled_for == datetime(2026, 11, 8, 15, 0, tzinfo=UTC)
    # Ausschalten nimmt den offenen zurück; übersprungen wird nichts.
    r = client.put(f"{BASE}/auto", json=_body(enabled=False, code=_fresh(ready.secret, clock)))
    assert r.status_code == 200
    assert _plan_rows(db)[1].host_message == updates.PLAN_DISABLED
    assert updates.skipped_tags(db) == {}
    assert r.json()["data"]["waiting"] == "disabled"


def test_user_cancel_skips_version(client, ready, db, clock):
    _auto(db, min_age_days=0)
    updates.run_once(db)
    row = _plan_rows(db)[0]
    assert client.delete(f"{BASE}/{row.uuid}").status_code == 204
    updates.run_once(db)
    assert len(_plan_rows(db)) == 1
    assert "v0.6.1" in updates.skipped_tags(db)


def test_overview_and_card(client, ready, db, clock):
    auto = client.get(BASE).json()["data"]["auto"]
    assert auto["enabled"] is False and auto["waiting"] == "disabled"
    assert auto["available"] is True and auto["time"] == "16:00"
    html = client.get("/admin/updates").text
    assert 'data-hs="updates-auto"' in html and "/api/v1/admin/updates/auto" in html
    _auto(db, min_age_days=2)
    auto = client.get(BASE).json()["data"]["auto"]
    assert auto["waiting"] == "maturing" and auto["next_target"] is None


def test_mail_names_schedule_as_trigger(client, ready, db, clock):
    _auto(db, min_age_days=0)
    updates.run_once(db)
    row = _plan_rows(db)[0]
    _subject, _html, text = updates.render_mail(db, row, "scheduled")
    assert "Zeitplan (automatisch)" in text


def test_release_list_without_change_keeps_old_shape(client, ready, db, clock, queue):
    """releases.json bleibt das Format des Hosts (keine neuen Felder nötig)."""
    data = _releases()
    assert {"tag", "date", "allowed", "prerelease"} <= set(data["releases"][0])
