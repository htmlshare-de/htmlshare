"""Statistik lesen: Zeiträume, Sichten je Rolle, Isolation (Plan Statistik, §10.4, §10.7).

Abgedeckt:

- Zeiträume 24h, 7d, 30d, 12m: Zahl der Punkte, Tag in Ortszeit, Monate;
  unbekannter Zeitraum gibt 422.
- Superadmin: Instanz mit Tabelle je Gruppe und Traffic der größten Gruppen,
  eine Gruppe mit Tabelle je Konto.
- Admin: immer die eigene Gruppe; ``group=`` einer fremden Gruppe oder ``all``
  gibt 403; Konto einer fremden Gruppe 404 wie ein fehlendes.
- Konto-Ansicht: nur Summen, die zehn meistgenutzten Seiten, 24 Stunden
  „seit gestern“.
- Recht ``admin.statistics``: Lehrkraft 403, gesperrt je Gruppe 403;
  Seite und Menüeintrag.
- Ohne Gruppen: Tabelle je Konto für die Instanz.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.models import Page, UsageDaily, User
from app.services import crypto, localtime, usage, usage_report

ADMIN_EMAIL = "admin@example.com"
PW = "statistik-test-pw-12345"
MB = 1024 * 1024


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": PW})
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


def _user(db, email, role="teacher", group_id=None) -> User:
    u = User(email=email, first_name=email.split("@")[0].title(), last_name="Test",
             password_hash=crypto.hash_password(PW), role=role, is_active=True, group_id=group_id)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _page(db, owner: User, title: str) -> Page:
    p = Page(user_id=owner.id, title=title, uuid=uuid.uuid4())
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _count(db, metric, value, user, page=None, at=None):
    usage.add(metric, value, user_id=user.id, page_id=page.id if page else None, at=at)
    usage.flush(db)
    db.expire_all()


@pytest.fixture
def world(client, completed_setup, db, login):
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    a = r.json()["data"]["id"]
    r = client.post("/api/v1/admin/groups", json={"name": "Schule B"})
    assert r.status_code == 201, r.text
    b = r.json()["data"]["id"]
    w = {
        "a": a, "b": b,
        "admin_a": _user(db, "admin-a@example.com", "admin", a),
        "teacher_a": _user(db, "lehrkraft-a@example.com", "teacher", a),
        "admin_b": _user(db, "admin-b@example.com", "admin", b),
        "teacher_b": _user(db, "lehrkraft-b@example.com", "teacher", b),
    }
    w["page_a"] = _page(db, w["teacher_a"], "Seite-von-A")
    w["page_b"] = _page(db, w["teacher_b"], "Geheim-B")
    _count(db, "views", 3, w["teacher_a"], w["page_a"])
    _count(db, "bytes_out", 5 * MB, w["teacher_a"], w["page_a"])
    _count(db, "views", 7, w["teacher_b"], w["page_b"])
    _count(db, "bytes_out", 9 * MB, w["teacher_b"], w["page_b"])
    w["root"] = client
    w["admin_a_client"] = login("admin-a@example.com")
    w["admin_b_client"] = login("admin-b@example.com")
    w["teacher_a_client"] = login("lehrkraft-a@example.com")
    return w


def _get(c, url, status=200):
    r = c.get(url)
    assert r.status_code == status, r.text
    return r.json().get("data")


# --- Zeiträume ---------------------------------------------------------------------


def test_windows_have_right_buckets():
    at = datetime(2026, 3, 29, 12, 0, tzinfo=timezone.utc)  # Tag der Zeitumstellung
    w24 = usage_report.window("24h", at)
    assert len(w24.buckets) == 24 and w24.buckets[-1] == at.replace(minute=0)
    assert w24.labels[-1] == "14 Uhr"  # Sommerzeit: UTC+2
    w7 = usage_report.window("7d", at)
    assert [d.isoformat() for d in (w7.buckets[0], w7.buckets[-1])] == ["2026-03-23", "2026-03-29"]
    assert len(usage_report.window("30d", at).buckets) == 30
    w12 = usage_report.window("12m", at)
    assert [d.isoformat() for d in (w12.buckets[0], w12.buckets[-1])] == ["2025-04-01", "2026-03-01"]
    from app.exceptions import ValidationError

    with pytest.raises(ValidationError):
        usage_report.window("1w", at)


def test_series_sum_per_bucket(world, db):
    data = _get(world["root"], f"/api/v1/admin/statistics?range=7d&group={world['a']}")
    assert data["series"]["views"][-1] == 3
    assert data["totals"]["views"] == 3
    assert data["totals"]["bytes_out"] == 5 * MB
    for key in ("24h", "30d", "12m"):
        d = _get(world["root"], f"/api/v1/admin/statistics?range={key}&group={world['a']}")
        assert d["totals"]["views"] == 3, key
        assert len(d["labels"]) == len(d["series"]["views"])
    _get(world["root"], "/api/v1/admin/statistics?range=1w", 422)


def test_old_days_and_months(world, db):
    t = world["teacher_a"]
    today = localtime.today()
    old = localtime.day_start(today - timedelta(days=40)) + timedelta(hours=12)
    _count(db, "renders", 4, t, at=old)
    assert _get(world["root"], f"/api/v1/admin/statistics?range=30d&group={world['a']}")["totals"]["renders"] == 0
    d = _get(world["root"], f"/api/v1/admin/statistics?range=12m&group={world['a']}")
    assert d["totals"]["renders"] == 4
    assert d["unit"] == "month"


def test_storage_series_takes_last_snapshot_per_month(world, db):
    t = world["teacher_a"]
    today = localtime.today()
    if today.day == 1:
        pytest.skip("am Monatsersten gibt es nur einen Tag im Monat")
    db.add_all([
        UsageDaily(day=today.replace(day=1), metric="storage_bytes", group_id=world["a"],
                   user_id=t.id, value=100),
        UsageDaily(day=today, metric="storage_bytes", group_id=world["a"], user_id=t.id, value=300),
    ])
    db.commit()
    d = _get(world["root"], f"/api/v1/admin/statistics?range=12m&group={world['a']}")
    assert d["storage_series"][-1] == 300
    d = _get(world["root"], f"/api/v1/admin/statistics?range=30d&group={world['a']}")
    assert d["storage_series"][-1] == 300
    assert _get(world["root"], "/api/v1/admin/statistics?range=24h&group=all")["storage_series"] is None


# --- Sichten je Rolle --------------------------------------------------------------


def test_superadmin_instance_view_per_group(world):
    d = _get(world["root"], "/api/v1/admin/statistics?range=7d&group=all")
    assert d["table_kind"] == "group"
    rows = {r["name"]: r for r in d["rows"]}
    assert rows["Schule A"]["views"] == 3 and rows["Schule B"]["views"] == 7
    assert d["rows"][0]["name"] == "Schule B"  # Vorgabe: Traffic absteigend
    assert set(d["group_traffic"]) == {"Schule A", "Schule B"}
    assert d["totals"]["views"] == 10
    assert d["can_choose_group"] and {g["name"] for g in d["groups"]} == {"Schule A", "Schule B"}
    assert d["can_edit_instance_limits"] and d["can_edit_group_limits"]


def test_superadmin_group_view_per_user(world):
    d = _get(world["root"], f"/api/v1/admin/statistics?range=7d&group={world['b']}")
    assert d["table_kind"] == "user"
    assert {r["email"] for r in d["rows"]} == {"admin-b@example.com", "lehrkraft-b@example.com"}
    assert d["totals"]["views"] == 7
    assert d["group_name"] == "Schule B"
    _get(world["root"], "/api/v1/admin/statistics?group=999999", 404)


def test_admin_sees_only_own_group(world):
    c = world["admin_b_client"]
    for q in (f"&group={world['a']}", "&group=all"):
        r = c.get("/api/v1/admin/statistics?range=7d" + q)
        assert r.status_code == 403, q
        assert r.json()["error"]["code"] == "GROUP_FORBIDDEN"
        assert "Seite-von-A" not in r.text
    for q in ("", f"&group={world['b']}"):
        d = _get(c, "/api/v1/admin/statistics?range=7d" + q)
        assert d["group_id"] == world["b"], q
        assert d["table_kind"] == "user"
        assert d["totals"]["views"] == 7
        assert d["groups"] == [] and not d["can_choose_group"]
        emails = {r["email"] for r in d["rows"]}
        assert "lehrkraft-a@example.com" not in emails
        assert "Seite-von-A" not in str(d)
    assert not d["can_edit_instance_limits"] and not d["can_edit_group_limits"]


def test_admin_cannot_open_user_of_other_group(world):
    c = world["admin_b_client"]
    foreign = c.get(f"/api/v1/admin/statistics/users/{world['teacher_a'].id}")
    missing = c.get("/api/v1/admin/statistics/users/999999999")
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["error"]["code"] == missing.json()["error"]["code"]
    own = _get(c, f"/api/v1/admin/statistics/users/{world['teacher_b'].id}")
    assert [p["title"] for p in own["top_pages"]] == ["Geheim-B"]


def test_user_detail_sums_and_top_pages(world, db):
    t = world["teacher_a"]
    pages = [_page(db, t, f"P{i}") for i in range(12)]
    for i, p in enumerate(pages):
        _count(db, "bytes_out", (i + 1) * 1000, t, p)
    d = _get(world["root"], f"/api/v1/admin/statistics/users/{t.id}?range=30d")
    assert len(d["top_pages"]) == 10
    assert d["top_pages"][0]["title"] == "Seite-von-A"  # 5 MB vor allen anderen
    assert d["top_pages"][1]["title"] == "P11"
    assert "series" not in d  # nur Summen je Konto
    assert d["totals"]["views"] == 3
    assert not d["since_yesterday"]
    assert _get(world["root"], f"/api/v1/admin/statistics/users/{t.id}?range=24h")["since_yesterday"]


def test_24h_table_counts_since_yesterday(world, db):
    t = world["teacher_a"]
    yesterday = localtime.day_start(localtime.today() - timedelta(days=1)) + timedelta(minutes=5)
    _count(db, "api_requests", 2, t, at=yesterday)
    d = _get(world["root"], f"/api/v1/admin/statistics?range=24h&group={world['a']}")
    assert d["table_since_yesterday"]
    row = next(r for r in d["rows"] if r["id"] == t.id)
    assert row["api_requests"] == 2


# --- Recht und Seite ---------------------------------------------------------------


def test_teacher_and_denied_admin_get_403(world):
    assert world["teacher_a_client"].get("/api/v1/admin/statistics").status_code == 403
    assert world["teacher_a_client"].get("/admin/statistik").status_code == 403
    r = world["root"].put(f"/api/v1/admin/groups/{world['b']}/rules",
                          json={"denied": ["admin.statistics"]})
    assert r.status_code == 200, r.text
    assert world["admin_b_client"].get("/api/v1/admin/statistics").status_code == 403
    assert world["admin_a_client"].get("/api/v1/admin/statistics").status_code == 200


def test_page_and_nav_entry(world):
    page = world["admin_a_client"].get("/admin/statistik")
    assert page.status_code == 200
    assert 'data-hs="statistics-page"' in page.text
    assert "nicht dafür gedacht, die Arbeit" in page.text
    assert 'data-hs="nav-admin-entry-statistics"' in page.text
    assert 'data-hs="nav-admin-entry-statistics"' not in world["teacher_a_client"].get("/dashboard").text


def test_without_groups_table_per_user(client, completed_setup, db):
    t = _user(db, "solo@example.com")
    _count(db, "views", 2, t, _page(db, t, "Solo"))
    d = _get(client, "/api/v1/admin/statistics?range=7d")
    assert d["table_kind"] == "user" and d["group_id"] is None
    assert not d["can_choose_group"]
    assert {r["email"] for r in d["rows"]} >= {"solo@example.com", ADMIN_EMAIL}
    assert d["totals"]["views"] == 2


def test_token_cannot_read_statistics(client, completed_setup):
    """Nur die Sitzung im Browser (kein Scope für Tokens in diesem Schritt)."""
    r = client.post("/api/v1/api-tokens", json={"name": "t", "scopes": ["pages:read"]})
    if r.status_code != 201:
        pytest.skip("Tokens auf dieser Instanz aus")
    plain = r.json()["data"]["token"]
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as c:
        r = c.get("/api/v1/admin/statistics", headers={"Authorization": f"Bearer {plain}"})
    assert r.status_code in (401, 403)
