"""Protokoll der Zugriffsgrenzen.

Abgedeckt:

- Erreichte Grenzen landen gesammelt in ``throttle_events``; die Übersicht
  nennt Adresse, Konto und eine Einordnung.
- „Fast erreicht“ ab 80 % einer Grenze je Adresse.
- „Nur beobachten“: mitschreiben, aber nicht sperren.
- „Sperre aufheben“ für ein Konto und für eine Adresse.
- „Als Schulnetz eintragen“ für die Instanz und für eine Gruppe.
- Admin einer Gruppe: nur die eigene Gruppe, ohne Adressen.
- Zähler im Menü, Löschfrist, Tagesmail, Schalter in der Maske.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import AuditLog, GroupSetting, ThrottleEvent
from app.services import settings as settings_repo, throttle, throttle_log
from app.tests.test_groups import (  # noqa: F401 — Fixtures und Helfer
    PW,
    _err,
    _user,
    login,
    world,
)

SCHOOL_IP = "203.0.113.7"
OTHER_IP = "198.51.100.9"
FAILS = throttle.LIMITS["limit_login_fail"].default


@pytest.fixture
def limits_on():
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


def _lock(c, email):
    for _ in range(FAILS):
        assert _try_login(c, email).status_code == 401
    assert _try_login(c, email, PW).status_code == 429


def _events(db):
    throttle_log.flush(db)
    db.expire_all()
    return list(db.execute(select(ThrottleEvent).order_by(ThrottleEvent.id)).scalars())


def _overview(c, range_name="24h"):
    r = c.get(f"/api/v1/admin/throttle/events?range={range_name}")
    assert r.status_code == 200, r.text
    return r.json()["data"]


# --- Schreiben und Lesen ----------------------------------------------------------


def test_reached_limit_is_logged_and_explained(client, completed_setup, db, login, limits_on):
    _user(db, "kollegin@example.com")
    db.commit()
    c = login()
    _lock(c, "kollegin@example.com")
    assert _try_login(c, "kollegin@example.com", PW).status_code == 429

    rows = _events(db)
    assert len(rows) == 1, [(r.limit_name, r.scope, r.level) for r in rows]
    row = rows[0]
    assert (row.limit_name, row.scope, row.level, row.blocked) == ("limit_login_fail", "in", "hit", True)
    assert (row.subject_kind, row.subject_ref, row.ip) == ("account", "kollegin@example.com", "testclient")
    assert row.count == 2 and row.group_id is None

    data = _overview(client)
    assert data["full"] is True and data["total_hits"] == 2 and data["observe_only"] is False
    assert len(data["series"]) == 24 and data["step_hours"] == 1
    assert sum(sum(s["hits"].values()) for s in data["series"]) == 2
    assert data["limits"] == [
        {"name": "limit_login_fail", "label": throttle.LIMITS["limit_login_fail"].label}
    ]
    subject = data["subjects"][0]
    assert subject["label"] == "kollegin@example.com" and subject["hits"] == 2
    assert subject["hint"] == "account_typo" and subject["hint_text"]
    address = data["addresses"][0]
    assert address["ip"] == "testclient" and address["hits"] == 2
    assert address["in_school_net"] is False and address["hint"] == "address_typo"

    week = _overview(client, "7d")
    assert len(week["series"]) == 28 and week["step_hours"] == 6 and week["total_hits"] == 2
    assert client.get("/api/v1/admin/throttle/summary").json()["data"]["hits_24h"] == 2


def test_attack_from_many_addresses_is_named(client, completed_setup, db, limits_on):
    account = "opfer@example.com"
    for n in range(FAILS * throttle.OUTER):
        throttle.note_fail(db, "limit_login_fail", f"198.51.100.{n % 200 + 1}", account, wide=account)
    for n in range(3):
        with pytest.raises(Exception):
            throttle.check_fails(db, "limit_login_fail", f"192.0.2.{n + 1}", account, wide=account)
    data = _overview(client)
    subject = data["subjects"][0]
    assert subject["hint"] == "account_attack" and subject["addresses"] == 3

    # Eine Adresse probiert viele Konten: der äußere Zähler schlägt an.
    throttle.reset()
    db.execute(ThrottleEvent.__table__.delete())
    db.commit()
    for n in range(FAILS * throttle.OUTER):
        throttle.note_fail(db, "limit_login_fail", OTHER_IP, f"konto{n}@example.com")
    with pytest.raises(Exception):
        throttle.check_fails(db, "limit_login_fail", OTHER_IP, "neu@example.com")
    data = _overview(client)
    assert data["addresses"][0]["ip"] == OTHER_IP and data["addresses"][0]["hint"] == "spray"


def test_near_is_logged_from_eighty_percent(client, completed_setup, db, limits_on):
    _set(db, limit_join_ip=10)
    for _ in range(7):
        throttle.hit_total(db, "limit_join_ip", OTHER_IP)
    assert _events(db) == []
    throttle.hit_total(db, "limit_join_ip", OTHER_IP)  # 8 von 10
    rows = _events(db)
    assert [(r.level, r.scope, r.blocked, r.ip) for r in rows] == [("near", "total", False, OTHER_IP)]
    data = _overview(client)
    assert data["total_hits"] == 0 and data["total_near"] == 1
    assert data["addresses"][0]["near"] == 1 and data["addresses"][0]["hint"] == "school_likely"
    # „Fast erreicht“ zählt nicht für den Zähler im Menü.
    assert client.get("/api/v1/admin/throttle/summary").json()["data"]["hits_24h"] == 0


def test_observe_only_logs_but_does_not_block(client, completed_setup, db, login, limits_on):
    _user(db, "kollegin@example.com")
    db.commit()
    _set(db, limits_observe_only=True)
    c = login()
    for _ in range(FAILS + 3):
        assert _try_login(c, "kollegin@example.com").status_code == 401
    assert _try_login(c, "kollegin@example.com", PW).status_code == 200
    rows = _events(db)
    assert rows and all(r.level == "hit" and r.blocked is False for r in rows)
    assert _overview(client)["observe_only"] is True

    # Feste Grenzen sperren trotzdem (Zwei-Faktor je Konto).
    for _ in range(5):
        assert client.post("/api/v1/auth/2fa/verify", json={"code": "000000"}).status_code != 429
    assert client.post("/api/v1/auth/2fa/verify", json={"code": "000000"}).status_code == 429
    mfa = [r for r in _events(db) if r.limit_name == "mfa-verify"]
    assert mfa and mfa[0].blocked is True and mfa[0].subject_kind == "user"
    labels = {s["label"] for s in _overview(client)["subjects"]}
    assert "admin@example.com" in labels


# --- Sperre aufheben --------------------------------------------------------------


def test_reset_lifts_the_lock(client, completed_setup, db, login, limits_on):
    _user(db, "kollegin@example.com")
    db.commit()
    c = login()
    _lock(c, "kollegin@example.com")
    r = client.post(
        "/api/v1/admin/throttle/reset",
        json={"subject_kind": "account", "subject_ref": "Kollegin@Example.com"},
    )
    assert r.status_code == 204, r.text
    assert _try_login(c, "kollegin@example.com", PW).status_code == 200
    eintrag = db.execute(select(AuditLog).where(AuditLog.action == "limits.reset")).scalars().one()
    assert eintrag.payload["subject_ref"] == "kollegin@example.com"

    assert client.post("/api/v1/admin/throttle/reset", json={}).status_code == 422

    # Adresse: Der Zähler je Adresse beginnt neu.
    _set(db, limit_join_ip=10)
    for _ in range(10):
        throttle.hit_total(db, "limit_join_ip", OTHER_IP)
    with pytest.raises(Exception):
        throttle.hit_total(db, "limit_join_ip", OTHER_IP)
    assert client.post("/api/v1/admin/throttle/reset", json={"ip": OTHER_IP}).status_code == 204
    throttle.hit_total(db, "limit_join_ip", OTHER_IP)


# --- Als Schulnetz eintragen --------------------------------------------------------


def test_add_school_net_for_the_instance(client, completed_setup, db, limits_on):
    _set(db, limit_join_ip=10, school_net_factor=3)
    for _ in range(10):
        throttle.hit_total(db, "limit_join_ip", SCHOOL_IP)
    with pytest.raises(Exception):
        throttle.hit_total(db, "limit_join_ip", SCHOOL_IP)
    assert _overview(client)["addresses"][0]["in_school_net"] is False

    r = client.post("/api/v1/admin/throttle/school-net", json={"ip": SCHOOL_IP, "group_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["networks"] == SCHOOL_IP
    assert client.get("/api/v1/admin/settings").json()["data"]["school_networks"] == SCHOOL_IP
    address = _overview(client)["addresses"][0]
    assert address["in_school_net"] is True and address["hint"] == "school_known"
    # Sofort frische Zähler und der Faktor: 30 statt 10.
    for _ in range(30):
        throttle.hit_total(db, "limit_join_ip", SCHOOL_IP)
    with pytest.raises(Exception):
        throttle.hit_total(db, "limit_join_ip", SCHOOL_IP)

    # Zweimal eintragen ändert nichts; Unsinn ist 422.
    r = client.post("/api/v1/admin/throttle/school-net", json={"ip": SCHOOL_IP})
    assert r.status_code == 200 and r.json()["data"]["networks"] == SCHOOL_IP
    assert client.post("/api/v1/admin/throttle/school-net", json={"ip": "testclient"}).status_code == 422
    assert client.post(
        "/api/v1/admin/throttle/school-net", json={"ip": OTHER_IP, "group_id": 1}
    ).status_code == 404  # Gruppen sind aus


def test_add_school_net_for_a_group(world, db, limits_on):
    root, b = world["root_client"], world["b"]
    r = root.post("/api/v1/admin/throttle/school-net", json={"ip": SCHOOL_IP, "group_id": b})
    assert r.status_code == 200, r.text
    row = db.execute(
        select(GroupSetting).where(GroupSetting.group_id == b, GroupSetting.key == "school_networks")
    ).scalars().one()
    assert row.value == {"v": SCHOOL_IP}
    assert throttle.network_group(db, SCHOOL_IP) == (True, b)
    eintrag = db.execute(
        select(AuditLog).where(AuditLog.action == "group.settings_updated")
    ).scalars().one()
    assert eintrag.group_id == b
    assert eintrag.payload["changes"]["school_networks"] == {"old": None, "new": SCHOOL_IP}

    # Treffer ohne Konto aus diesem Netz gehören zur Gruppe.
    _set(db, limit_join_ip=10, school_net_factor=1)
    for _ in range(11):
        try:
            throttle.hit_total(db, "limit_join_ip", SCHOOL_IP)
        except Exception:  # noqa: BLE001
            pass
    hit = [r for r in _events(db) if r.level == "hit"]
    assert hit and hit[0].group_id == b

    assert world["admin_b_client"].post(
        "/api/v1/admin/throttle/school-net", json={"ip": OTHER_IP, "group_id": b}
    ).status_code == 403


# --- Sicht des Admins einer Gruppe -------------------------------------------------


def test_group_admin_sees_own_group_without_addresses(world, db, login, limits_on):
    root, admin_a, admin_b = world["root_client"], world["admin_a_client"], world["admin_b_client"]
    c = login()
    _lock(c, "lehrkraft-b@example.com")

    rows = _events(db)
    assert rows[0].group_id == world["b"]

    own = _overview(admin_b)
    assert own["full"] is False and own["addresses"] == []
    assert own["total_hits"] == 1 and own["total_near"] == 0
    assert [s["label"] for s in own["subjects"]] == ["lehrkraft-b@example.com"]
    assert "ip" not in own["subjects"][0]

    other = _overview(admin_a)
    assert other["total_hits"] == 0 and other["subjects"] == []
    assert _overview(root)["addresses"][0]["ip"] == "testclient"
    assert admin_b.get("/api/v1/admin/throttle/summary").json()["data"]["hits_24h"] == 0
    assert root.get("/api/v1/admin/throttle/summary").json()["data"]["hits_24h"] == 1

    # Aufheben: nur was im Protokoll der eigenen Gruppe steht, nie eine Adresse.
    body = {"subject_kind": "account", "subject_ref": "lehrkraft-b@example.com"}
    assert admin_a.post("/api/v1/admin/throttle/reset", json=body).status_code == 404
    assert admin_b.post("/api/v1/admin/throttle/reset", json={"ip": "testclient"}).status_code == 403
    assert _try_login(c, "lehrkraft-b@example.com", PW).status_code == 429
    assert admin_b.post("/api/v1/admin/throttle/reset", json=body).status_code == 204
    assert _try_login(c, "lehrkraft-b@example.com", PW).status_code == 200

    teacher = login("lehrkraft-a@example.com")
    assert teacher.get("/api/v1/admin/throttle/events").status_code == 403


def test_admin_without_groups_sees_nothing(client, completed_setup, db, login):
    _user(db, "admin-zwei@example.com", "admin")
    db.commit()
    admin = login("admin-zwei@example.com")
    assert admin.get("/api/v1/admin/throttle/events").status_code == 403
    assert admin.get("/api/v1/admin/throttle/summary").json()["data"]["hits_24h"] == 0


# --- Löschfrist, Mail, Maske --------------------------------------------------------


def test_events_are_purged_after_the_retention(db, completed_setup):
    now = datetime.now(timezone.utc)
    for age in (throttle_log.RETENTION_DAYS + 1, 1):
        at = now - timedelta(days=age)
        db.add(ThrottleEvent(
            bucket=at, limit_name="limit_join_ip", scope="total", level="hit", blocked=True,
            ip=OTHER_IP, subject_kind="", subject_ref="", count=3, last_at=at,
        ))
    db.commit()
    assert throttle_log.purge(db) == 1
    db.commit()
    assert db.execute(select(ThrottleEvent)).scalars().one().count == 3


def test_daily_mail(client, completed_setup, db, limits_on, monkeypatch):
    from app.services import mail

    sent: list[dict] = []

    async def fake_send(_db, **kwargs):
        sent.append(kwargs)

    monkeypatch.setattr(mail, "send", fake_send)
    monkeypatch.setattr(mail, "is_configured", lambda _values: True)

    _set(db, limit_join_ip=10)
    for _ in range(12):
        try:
            throttle.hit_total(db, "limit_join_ip", OTHER_IP)
        except Exception:  # noqa: BLE001
            pass

    # Schalter aus: keine Mail.
    assert asyncio.run(throttle_log.run_mail()) == {"sent": 0, "failed": 0}
    _set(db, limits_mail_enabled=True)
    assert asyncio.run(throttle_log.run_mail()) == {"sent": 1, "failed": 0}
    assert sent[0]["recipients"] == ["admin@example.com"]
    assert "2 erreichte Zugriffsgrenzen" in sent[0]["subject"]
    assert OTHER_IP in sent[0]["body_text"] and OTHER_IP in sent[0]["body_html"]
    assert throttle.LIMITS["limit_join_ip"].label in sent[0]["body_text"]

    # Ohne Treffer keine Mail.
    db.execute(ThrottleEvent.__table__.delete())
    db.commit()
    assert asyncio.run(throttle_log.run_mail()) == {"sent": 0, "failed": 0}


def test_switches_in_the_settings_mask(client, completed_setup, db):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["limits_observe_only"] is False and data["limits_mail_enabled"] is False
    assert {"limits_observe_only", "limits_mail_enabled"} <= set(data["editable"])
    r = client.put("/api/v1/admin/settings", json={"limits_observe_only": True})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["limits_observe_only"] is True
    assert throttle.observe_only(db) is True


def test_pages_embed_the_monitor(world, client):
    html = client.get("/admin/system").text
    assert 'data-hs="limits-monitor"' in html and "limitsMonitor(true)" in html
    assert 'id="hs-limits-badge"' in html
    own = world["admin_b_client"].get("/admin/gruppen").text
    assert "limitsMonitor(false)" in own and 'id="hs-limits-badge"' not in own
    assert "limitsMonitor(" not in client.get("/admin/gruppen").text


def test_menu_counter_never_redirects_to_the_2fa_page():
    """Regression 0.19.0: Endlosschleife an ``/admin/bestaetigen`` (414).

    Der Zähler im Menü läuft auf jeder Seite. Er darf bei fehlender
    Zwei-Faktor-Bestätigung nicht umleiten, und von der Bestätigungsseite aus
    leitet ``HS.fetch`` grundsätzlich nicht um.
    """
    from pathlib import Path

    js = Path("app/static/js/app.js").read_text(encoding="utf-8")
    assert "'/api/v1/admin/throttle/summary', { noMfaRedirect: true }" in js
    guard = js.index("location.pathname === '/admin/bestaetigen') return r;")
    assert guard < js.index("location.href = '/admin/bestaetigen'")
    # Jede andere Hintergrund-Abfrage in app.js, die auf jeder Seite läuft,
    # darf keinen Admin-Endpunkt treffen.
    import re

    calls = re.findall(r"HS\.fetch\('(/api/v1/admin/[^']+)'(, \{ noMfaRedirect: true \})?", js)
    assert calls and all(flag for _url, flag in calls), calls
