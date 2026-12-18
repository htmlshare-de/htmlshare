"""Zugriffsgrenzen für ganze Schulen.

Abgedeckt:

- Anmeldung: Fehlversuche je Konto und Adresse — ein Konto sperrt nicht die
  Kolleg:innen hinter derselben Adresse aus; je Konto auch über Adressen.
- Zwei-Faktor: je Konto statt je Adresse.
- Schulnetz: Adressen der Instanz und der Gruppen bekommen den Faktor;
  Gruppen aus → Netze der Gruppen ruhen.
- Einstellungen: Wertebereiche, nur Superadmin, Prüfung der Netze, Audit.
- Die Maske kennt dieselben Grenzen wie ``throttle.LIMITS``.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import select

from app.exceptions import AppError, ValidationError
from app.models import AuditLog
from app.services import group_settings, settings as settings_repo, throttle
from app.tests.test_groups import (  # noqa: F401 — Fixtures und Helfer
    PW,
    _err,
    _user,
    login,
    world,
)

SCHOOL_IP = "203.0.113.7"
OTHER_IP = "198.51.100.9"


@pytest.fixture
def limits_on():
    """Die Grenzen sind in Tests aus (DISABLE_RATE_LIMIT) — hier gezielt an."""
    throttle.reset()
    throttle.enabled = True
    yield
    throttle.enabled = False
    throttle.reset()


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    throttle.invalidate()


def _try_login(c, email, password="falsch-falsch-falsch"):
    return c.post("/api/v1/auth/login", json={"email": email, "password": password})


def _blocked(fn, *args, **kwargs) -> bool:
    try:
        fn(*args, **kwargs)
    except AppError as exc:
        assert exc.status_code == 429 and exc.detail["code"] == "RATE_LIMITED"
        return True
    return False


# --- Anmeldung ------------------------------------------------------------------


def test_failed_logins_lock_the_account_not_the_school(
    client, completed_setup, db, login, limits_on
):
    _user(db, "kollegin@example.com")
    _user(db, "kollege@example.com")
    db.commit()
    fails = throttle.LIMITS["limit_login_fail"].default
    c = login()
    for _ in range(fails):
        assert _try_login(c, "kollegin@example.com").status_code == 401
    # Dieses Konto ist von dieser Adresse aus vorerst gesperrt, auch mit dem
    # richtigen Passwort …
    r = _try_login(c, "kollegin@example.com", PW)
    assert r.status_code == 429 and _err(r) == "RATE_LIMITED"
    # … der Kollege am Nachbarplatz (dieselbe Adresse) meldet sich an.
    assert _try_login(login(), "kollege@example.com", PW).status_code == 200


def test_login_total_per_address_is_configurable(
    client, completed_setup, db, login, limits_on
):
    _user(db, "kollegin@example.com")
    db.commit()
    _set(db, limit_login_ip=12)
    for _ in range(12):
        assert _try_login(login(), "kollegin@example.com", PW).status_code == 200
    assert _try_login(login(), "kollegin@example.com", PW).status_code == 429


def test_failed_logins_count_per_account_across_addresses(db, completed_setup, limits_on):
    """Raten von vielen Adressen aus trifft trotzdem dasselbe Konto."""
    fails = throttle.LIMITS["limit_login_fail"].default
    account = "opfer@example.com"
    for n in range(fails * throttle.OUTER):
        ip = f"198.51.100.{n % 200 + 1}"
        assert not _blocked(throttle.check_fails, db, "limit_login_fail", ip, account, wide=account)
        throttle.note_fail(db, "limit_login_fail", ip, account, wide=account)
    assert _blocked(throttle.check_fails, db, "limit_login_fail", "192.0.2.1", account, wide=account)
    # Ein anderes Konto von einer frischen Adresse ist nicht betroffen.
    assert not _blocked(
        throttle.check_fails, db, "limit_login_fail", "192.0.2.1", "andere@example.com",
        wide="andere@example.com",
    )


def test_outer_counter_stops_switching_the_subject(db, completed_setup, limits_on):
    """Wer die Freigabe wechselt, läuft in den Zähler je Adresse (OUTER-fach)."""
    fails = throttle.LIMITS["limit_unlock_fail"].default
    for n in range(fails * throttle.OUTER):
        throttle.note_fail(db, "limit_unlock_fail", OTHER_IP, "s", str(n))
    assert _blocked(throttle.check_fails, db, "limit_unlock_fail", OTHER_IP, "s", "neu")
    assert not _blocked(throttle.check_fails, db, "limit_unlock_fail", "192.0.2.1", "s", "neu")


# --- Zwei-Faktor ----------------------------------------------------------------


def test_mfa_counts_per_account(client, completed_setup, db, login, limits_on):
    """Fünf Versuche je Konto — der Admin am Nachbarplatz hat seine eigenen."""
    for _ in range(5):
        r = client.post("/api/v1/auth/2fa/verify", json={"code": "000000"})
        assert r.status_code != 429, r.text
    r = client.post("/api/v1/auth/2fa/verify", json={"code": "000000"})
    assert r.status_code == 429 and _err(r) == "RATE_LIMITED"
    _user(db, "admin-zwei@example.com", "admin")
    db.commit()
    other = login("admin-zwei@example.com")
    r = other.post("/api/v1/auth/2fa/verify", json={"code": "000000"})
    assert r.status_code != 429, r.text


# --- Schulnetz ------------------------------------------------------------------


def test_school_network_gets_the_factor(db, completed_setup, limits_on):
    _set(db, limit_join_ip=10, school_net_factor=3, school_networks="203.0.113.0/24\n2001:db8:1::/48")
    assert throttle.in_school_net(db, SCHOOL_IP)
    assert throttle.in_school_net(db, "2001:db8:1::5")
    assert throttle.in_school_net(db, "::ffff:203.0.113.7")
    assert not throttle.in_school_net(db, OTHER_IP)
    assert not throttle.in_school_net(db, "testclient")

    for _ in range(10):
        throttle.hit_total(db, "limit_join_ip", OTHER_IP)
    assert _blocked(throttle.hit_total, db, "limit_join_ip", OTHER_IP)
    for _ in range(30):
        throttle.hit_total(db, "limit_join_ip", SCHOOL_IP)
    assert _blocked(throttle.hit_total, db, "limit_join_ip", SCHOOL_IP)


def test_school_network_does_not_widen_the_narrow_counter(db, completed_setup, limits_on):
    """Der Faktor gilt je Adresse — Fehlversuche je Freigabe bleiben knapp."""
    _set(db, school_networks=SCHOOL_IP, school_net_factor=50)
    fails = throttle.LIMITS["limit_unlock_fail"].default
    for _ in range(fails):
        throttle.note_fail(db, "limit_unlock_fail", SCHOOL_IP, "s", "7")
    assert _blocked(throttle.check_fails, db, "limit_unlock_fail", SCHOOL_IP, "s", "7")
    assert not _blocked(throttle.check_fails, db, "limit_unlock_fail", SCHOOL_IP, "s", "8")


def test_school_network_per_group(world, db, limits_on):
    root, b = world["root_client"], world["b"]
    r = root.put(
        f"/api/v1/admin/groups/{b}/settings",
        json={"values": {"school_networks": " 203.0.113.7 \n203.0.113.64/26\n203.0.113.7"}},
    )
    assert r.status_code == 200, r.text
    item = next(i for i in r.json()["data"]["items"] if i["key"] == "school_networks")
    assert item["kind"] == "networks" and item["value"] == "203.0.113.7\n203.0.113.64/26"
    assert throttle.in_school_net(db, SCHOOL_IP) and throttle.in_school_net(db, "203.0.113.100")
    assert not throttle.in_school_net(db, OTHER_IP)

    # Der Admin der Gruppe darf das nicht setzen.
    r = world["admin_b_client"].put(
        f"/api/v1/admin/groups/{b}/settings", json={"values": {"school_networks": OTHER_IP}}
    )
    assert r.status_code == 403

    # Gruppen aus: Die Netze der Gruppen ruhen, die der Instanz gelten weiter.
    assert root.post("/api/v1/admin/groups/disable").status_code == 204
    throttle.invalidate()
    assert not throttle.in_school_net(db, SCHOOL_IP)
    _set(db, school_networks=OTHER_IP)
    assert throttle.in_school_net(db, OTHER_IP)


@pytest.mark.parametrize(
    "bad",
    ["kein-netz", "203.0.113.0/8", "0.0.0.0/0", "2001:db8::/16", "\n".join(f"192.0.2.{n}" for n in range(21))],
)
def test_networks_are_validated(bad):
    with pytest.raises(ValidationError):
        throttle.clean_networks(bad)


def test_networks_are_normalized():
    assert throttle.clean_networks("203.0.113.9/24, 2001:DB8::1\n\n203.0.113.5/32") == (
        "203.0.113.0/24\n2001:db8::1\n203.0.113.5"
    )


# --- Einstellungen --------------------------------------------------------------


def test_limits_in_the_settings_mask(world, db):
    root, admin_a = world["root_client"], world["admin_a_client"]
    data = root.get("/api/v1/admin/settings").json()["data"]
    for key, spec in throttle.LIMITS.items():
        assert data[key] == spec.default, key
        assert key in data["editable"]
    assert data["school_net_factor"] == 10 and data["school_networks"] == ""

    r = root.put(
        "/api/v1/admin/settings",
        json={"limit_login_fail": 5, "school_net_factor": 20, "school_networks": "203.0.113.0/24"},
    )
    assert r.status_code == 204, r.text
    data = root.get("/api/v1/admin/settings").json()["data"]
    assert (data["limit_login_fail"], data["school_net_factor"]) == (5, 20)
    assert data["school_networks"] == "203.0.113.0/24"
    eintrag = db.execute(
        select(AuditLog).where(AuditLog.action == "settings.limits.updated")
    ).scalars().one()
    assert eintrag.payload["limit_login_fail"] == 5

    for bad in (
        {"limit_login_fail": 0},
        {"limit_login_ip": 10 ** 6},
        {"school_net_factor": 0},
        {"school_networks": "10.0.0.0/8"},
    ):
        r = root.put("/api/v1/admin/settings", json=bad)
        assert r.status_code == 422, (bad, r.text)

    # Admins einer Gruppe sehen und ändern die Grenzen nicht.
    r = admin_a.get("/api/v1/admin/settings")
    assert r.status_code == 403 or "limit_login_fail" not in r.json()["data"]
    r = admin_a.put("/api/v1/admin/settings", json={"limit_login_fail": 50})
    assert r.status_code == 403


def test_numbers_are_instance_wide_only():
    for key in (*throttle.LIMITS, throttle.FACTOR_KEY):
        assert key in group_settings.INSTANCE_ONLY and key not in group_settings.SPECS
        assert key in settings_repo.DEFAULTS
    assert group_settings.SPECS[throttle.NETWORKS_KEY].kind == group_settings.NETS
    assert {k: settings_repo.DEFAULTS[k] for k in throttle.LIMITS} == {
        k: spec.default for k, spec in throttle.LIMITS.items()
    }


def test_mask_matches_the_limits():
    html = Path("app/templates/admin/settings.html").read_text(encoding="utf-8")
    found = re.findall(r"\{ key: '(limit_\w+)', label: '[^']+', low: (\d+), high: (\d+) \}", html)
    assert {k: (int(low), int(high)) for k, low, high in found} == {
        k: (spec.low, spec.high) for k, spec in throttle.LIMITS.items()
    }
