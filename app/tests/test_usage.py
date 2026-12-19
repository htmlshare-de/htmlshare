"""Statistik: Zählen, Takt, Fristen und Traffic-Grenze (Plan Statistik, §10).

Abgedeckt:

- Aufruf einer freigegebenen Seite zählt ``views`` und ``bytes_out`` für
  Besitzer, Gruppe und Seite; Assets zählen Traffic, aber keinen Aufruf.
- Teil-Anfrage zählt nur den Teil, 304 zählt nichts, die
  Ansicht auf der Hauptadresse (Besitzer) zählt keinen Traffic.
- Uploads zählen ``bytes_in``.
- Takt schreibt addierend, zweimal ohne Doppelzählung; scheitert das
  Schreiben, geht nichts verloren. 10 000 Aufrufe → eine Zeile.
- Tag in Ortszeit, Stunde in UTC.
- Speicherstand je Konto überschreibt statt zu addieren.
- Fristen für alle vier Tabellen; ``access_log`` in ganzen Tagen.
- Seiten-Statistik: gleiche Zahlen vor und nach dem Aufräumen.
- Traffic-Grenze: Warnung bei 80 % und 100 % genau einmal im Monat, an die
  Admins der Gruppe und die Superadmins; Bremse nur mit Schalter, 503,
  neuer Monat gibt frei; Werte der Maske wie ``usage_limits.LIMITS``.
"""
from __future__ import annotations

import io
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.models import AccessLog, Group, UsageAlert, UsageDaily, UsageHourly, User
from app.services import localtime, usage, usage_limits
from app.services import settings as settings_repo

MB = 1024 * 1024


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _upload(client, *, content=b"<h1>Hallo</h1>" * 50, filename="index.html", title="Seite"):
    mime = "application/zip" if filename.endswith(".zip") else "text/html"
    r = client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(content), mime)},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _flush(db):
    usage.flush(db)
    db.expire_all()


def _daily(db, metric, **where):
    q = select(func.coalesce(func.sum(UsageDaily.value), 0)).where(UsageDaily.metric == metric)
    for col, value in where.items():
        q = q.where(getattr(UsageDaily, col) == value)
    return int(db.execute(q).scalar_one())


def _hourly(db, metric):
    return int(db.execute(
        select(func.coalesce(func.sum(UsageHourly.value), 0)).where(UsageHourly.metric == metric)
    ).scalar_one())


def _admin_id(db) -> int:
    return db.execute(select(User.id).where(User.email == "admin@example.com")).scalar_one()


# --- Zählen ------------------------------------------------------------------------


def test_view_counts_views_and_bytes_for_owner_and_page(client, pages_client, completed_setup, db):
    page = _upload(client)
    usage.reset()  # Upload zählt bytes_in; hier geht es um die Auslieferung
    r = pages_client.get(f"/p/{page['primary_share_slug']}")
    assert r.status_code == 200
    _flush(db)
    uid = _admin_id(db)
    assert _daily(db, "views", user_id=uid, page_id=page["id"]) == 1
    assert _daily(db, "bytes_out", user_id=uid, page_id=page["id"]) == len(r.content)
    assert _hourly(db, "views") == 1
    assert _hourly(db, "bytes_out") == len(r.content)


def test_assets_count_traffic_but_no_view(client, pages_client, completed_setup, db):
    css = b"body { color: red; }" * 100
    page = _upload(client, filename="b.zip", content=_zip({
        "index.html": b'<link rel="stylesheet" href="style.css"><h1>B</h1>',
        "style.css": css,
    }))
    usage.reset()
    slug = page["primary_share_slug"]
    r = pages_client.get(f"/p/{slug}/style.css")
    assert r.status_code == 200
    _flush(db)
    assert _daily(db, "views") == 0
    assert _daily(db, "bytes_out", page_id=page["id"]) == len(css)


def test_range_and_304_count_only_what_was_sent(client, pages_client, completed_setup, db):
    css = b"x" * 5000
    page = _upload(client, filename="b.zip", content=_zip({"index.html": b"<h1>B</h1>", "style.css": css}))
    usage.reset()
    url = f"/p/{page['primary_share_slug']}/style.css"
    part = pages_client.get(url, headers={"Range": "bytes=0-99"})
    assert part.status_code == 206
    assert len(part.content) == 100
    pages_client.get(url)
    _flush(db)
    assert _daily(db, "bytes_out") == 100 + len(css)


@pytest.mark.parametrize("status,method,counted", [
    (200, "GET", 5), (206, "GET", 5), (304, "GET", 0), (404, "GET", 0), (200, "HEAD", 0),
])
async def test_middleware_counts_only_sent_2xx_bodies(status, method, counted):
    """Pure ASGI: 304, Fehler und HEAD zählen nichts; unmarkierte Antworten auch nicht."""
    async def app(scope, receive, send):
        usage.mark_delivery(type("R", (), {"scope": scope})(), user_id=7, page_id=None)
        await send({"type": "http.response.start", "status": status, "headers": []})
        await send({"type": "http.response.body", "body": b"ab", "more_body": True})
        await send({"type": "http.response.body", "body": b"cde"})

    async def unmarked(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"xyz"})

    async def noop(_msg):
        return None

    usage.reset()
    await usage.UsageMiddleware(app)({"type": "http", "method": method}, None, noop)
    await usage.UsageMiddleware(unmarked)({"type": "http", "method": "GET"}, None, noop)
    assert sum(n for k, n in usage.pending().items() if k[1] == "bytes_out") == counted


def test_owner_view_on_share_host_counts_no_traffic(client, completed_setup, db):
    page = _upload(client)
    usage.reset()
    r = client.get(f"/p/{page['primary_share_slug']}", follow_redirects=False)
    assert r.status_code in (200, 301, 302, 303, 307)
    _flush(db)
    assert _daily(db, "bytes_out") == 0


def test_upload_counts_bytes_in(client, completed_setup, db):
    content = b"<h1>Upload</h1>" * 300
    _upload(client, content=content)
    _flush(db)
    assert _daily(db, "bytes_in", user_id=_admin_id(db)) == len(content)


def test_add_ignores_zero_and_unknown_metric():
    usage.add("views", 0, user_id=1)
    usage.add("views", -5, user_id=1)
    assert usage.pending() == {}
    with pytest.raises(ValueError):
        usage.add("nonsense", 1, user_id=1)
    with pytest.raises(ValueError):
        usage.add("storage_bytes", 1, user_id=1)


# --- Takt --------------------------------------------------------------------------


def test_flush_is_additive_and_not_double(client, completed_setup, db):
    uid = _admin_id(db)
    usage.reset()
    usage.add("renders", 3, user_id=uid)
    _flush(db)
    _flush(db)  # leer: zählt nichts nach
    usage.add("renders", 2, user_id=uid)
    _flush(db)
    assert _daily(db, "renders", user_id=uid) == 5
    assert db.execute(
        select(func.count()).select_from(UsageDaily).where(UsageDaily.metric == "renders")
    ).scalar_one() == 1


def test_many_calls_make_one_row(client, completed_setup, db):
    uid = _admin_id(db)
    usage.reset()
    for _ in range(10_000):
        usage.add("api_requests", 1, user_id=uid)
    assert len(usage.pending()) == 1
    assert usage.flush(db) == 2  # eine Tageszeile, eine Stundenzeile
    assert _daily(db, "api_requests") == 10_000


def test_failed_flush_keeps_counts(client, completed_setup, db, monkeypatch):
    uid = _admin_id(db)
    usage.reset()
    usage.add("renders", 4, user_id=uid)

    def broken(*_a, **_k):
        raise RuntimeError("weg")

    monkeypatch.setattr(usage, "_groups_of", broken)
    with pytest.raises(RuntimeError):
        usage.flush(db)
    assert sum(usage.pending().values()) == 4
    monkeypatch.undo()
    _flush(db)
    assert _daily(db, "renders") == 4
    assert usage.pending() == {}


def test_day_is_local_and_hour_is_utc(client, completed_setup, db):
    uid = _admin_id(db)
    usage.reset()
    # 23:30 UTC ist in Berlin schon der nächste Tag (Winter- und Sommerzeit).
    at = datetime(2026, 1, 10, 23, 30, tzinfo=timezone.utc)
    usage.add("renders", 1, user_id=uid, at=at)
    _flush(db)
    row = db.execute(select(UsageDaily).where(UsageDaily.metric == "renders")).scalar_one()
    assert row.day == localtime.to_local(at).date()
    hour = db.execute(select(UsageHourly).where(UsageHourly.metric == "renders")).scalar_one()
    assert hour.hour == datetime(2026, 1, 10, 23, 0, tzinfo=timezone.utc)


def test_deleted_user_count_stays_without_owner(client, completed_setup, db):
    usage.reset()
    usage.add("renders", 2, user_id=999_999)
    _flush(db)
    row = db.execute(select(UsageDaily).where(UsageDaily.metric == "renders")).scalar_one()
    assert row.user_id is None and row.group_id is None and row.value == 2


def test_storage_snapshot_overwrites(client, completed_setup, db):
    _upload(client, content=b"<h1>S</h1>" * 1000)
    assert usage.snapshot_storage(db) >= 1
    first = _daily(db, "storage_bytes", user_id=_admin_id(db))
    assert first > 0
    usage.snapshot_storage(db)
    db.expire_all()
    assert _daily(db, "storage_bytes", user_id=_admin_id(db)) == first


# --- Fristen -----------------------------------------------------------------------


def test_cleanup_retention_for_all_tables(client, completed_setup, db):
    page = _upload(client)
    uid = _admin_id(db)
    now = datetime.now(timezone.utc)
    today = localtime.to_local(now).date()
    old_ts = localtime.day_start(today - timedelta(days=91))
    new_ts = localtime.day_start(today - timedelta(days=89))
    db.add_all([
        AccessLog(page_id=page["id"], accessed_at=old_ts),
        AccessLog(page_id=page["id"], accessed_at=new_ts),
    ])
    db.add_all([
        UsageHourly(hour=now - timedelta(days=9), metric="views", value=1),
        UsageHourly(hour=now - timedelta(days=7), metric="views", value=1),
        UsageDaily(day=today - timedelta(days=401), metric="views", user_id=uid, value=1),
        UsageDaily(day=today - timedelta(days=399), metric="views", user_id=uid, value=1),
        UsageAlert(month=(today - timedelta(days=430)).replace(day=1), scope="user", ref=uid, level="near"),
        UsageAlert(month=today.replace(day=1), scope="user", ref=uid, level="near"),
    ])
    db.commit()

    out = usage.cleanup(db, now)
    db.commit()
    assert out == {"access_log": 1, "usage_hourly": 1, "usage_daily": 1, "usage_alerts": 1}
    assert usage.horizon(db) == today - timedelta(days=90)
    # Ein zweiter Lauf löscht nichts mehr und lässt den Horizont stehen.
    assert usage.cleanup(db, now)["access_log"] == 0


def test_page_stats_same_before_and_after_cleanup(client, completed_setup, db):
    page = _upload(client)
    now = datetime.now(timezone.utc)
    today = localtime.to_local(now).date()
    stamps = [localtime.day_start(today - timedelta(days=d)) + timedelta(hours=10)
              for d in (2, 20, 100, 200)]
    for ts in stamps:
        db.add(AccessLog(page_id=page["id"], accessed_at=ts))
    db.commit()
    # Wie die Migration: Tagessummen aus access_log übernehmen.
    for ts in stamps:
        db.add(UsageDaily(day=localtime.to_local(ts).date(), metric="views",
                          user_id=_admin_id(db), page_id=page["id"], value=1))
    db.commit()

    def totals():
        return [client.get(f"/api/v1/pages/{page['id']}/stats?days={d}").json()["data"]["total"]
                for d in (7, 30, 150, 365)]

    before = totals()
    assert before == [1, 2, 3, 4]
    usage.cleanup(db, now)
    db.commit()
    assert db.execute(select(func.count()).select_from(AccessLog)).scalar_one() == 2
    assert totals() == before


def test_migration_backfill_matches_access_log(client, completed_setup, db):
    """Die Übernahme der Migration als SQL, gegen echte Zeilen geprüft."""
    page = _upload(client)
    db.add_all([AccessLog(page_id=page["id"]) for _ in range(3)])
    db.commit()
    src = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0056_usage_statistik.py"
    sql = re.search(r'BACKFILL = """(.*?)"""', src.read_text(encoding="utf-8"), re.S)
    assert sql, "BACKFILL fehlt in 0056"
    db.execute(text(sql.group(1)), {"tz": "Europe/Berlin"})
    db.commit()
    assert _daily(db, "views", page_id=page["id"]) == 3


# --- Traffic-Grenze ----------------------------------------------------------------


def _traffic(db, uid, mb, day=None):
    at = localtime.day_start(day or localtime.today()) + timedelta(hours=12)
    usage.add("bytes_out", int(mb * MB), user_id=uid, at=min(at, datetime.now(timezone.utc)))
    _flush(db)


def test_limit_fields_match_ui():
    html = (Path(__file__).resolve().parents[1] / "templates" / "admin" / "settings.html").read_text(
        encoding="utf-8")
    block = html.split("trafficFields: [", 1)[1].split("],", 1)[0]
    found = {k: (int(lo), int(hi)) for k, lo, hi in
             re.findall(r"key: '(\w+)'.*?low: (\d+), high: (\d+)", block)}
    assert found == {k: (lo, hi) for k, (lo, hi, _label) in usage_limits.LIMITS.items()}
    from app.services import group_settings
    for key, (lo, hi, _label) in usage_limits.LIMITS.items():
        spec = group_settings.SPECS[key]
        assert (spec.low, spec.high) == (lo, hi)
        assert settings_repo.DEFAULTS[key] == 0
    assert settings_repo.DEFAULTS["traffic_block_enabled"] is False


def test_no_limit_no_alert_no_block(client, completed_setup, db):
    uid = _admin_id(db)
    _traffic(db, uid, 5000)
    assert usage_limits.check(db) == []
    assert not usage_limits.blocked(uid)


def test_user_limit_warns_once_at_80_and_100(client, completed_setup, db):
    uid = _admin_id(db)
    settings_repo.set_value(db, usage_limits.USER_KEY, 100)
    db.commit()
    _traffic(db, uid, 79)
    assert usage_limits.check(db) == []
    _traffic(db, uid, 2)
    alerts = usage_limits.check(db)
    assert [(a.scope, a.level, a.ref) for a in alerts] == [("user", "near", uid)]
    assert usage_limits.check(db) == []  # einmal im Monat
    _traffic(db, uid, 30)
    alerts = usage_limits.check(db)
    assert [(a.level, a.used_mb, a.limit_mb) for a in alerts] == [("hit", 111, 100)]
    assert usage_limits.check(db) == []
    assert not usage_limits.blocked(uid)  # ohne Schalter keine Bremse


def test_jump_straight_to_hit_sends_only_hit(client, completed_setup, db):
    uid = _admin_id(db)
    settings_repo.set_value(db, usage_limits.USER_KEY, 10)
    db.commit()
    _traffic(db, uid, 50)
    assert [a.level for a in usage_limits.check(db)] == ["hit"]
    assert db.execute(select(func.count()).select_from(UsageAlert)).scalar_one() == 2


def test_last_month_does_not_count(client, completed_setup, db):
    uid = _admin_id(db)
    settings_repo.set_value(db, usage_limits.USER_KEY, 10)
    settings_repo.set_value(db, usage_limits.BLOCK_KEY, True)
    db.commit()
    first = localtime.today().replace(day=1)
    _traffic(db, uid, 50, day=first - timedelta(days=1))
    assert usage_limits.check(db) == []
    assert not usage_limits.blocked(uid)


def test_brake_only_with_switch_and_gives_503(client, pages_client, completed_setup, db):
    page = _upload(client)
    uid = _admin_id(db)
    settings_repo.set_value(db, usage_limits.USER_KEY, 1)
    db.commit()
    _traffic(db, uid, 2)
    usage_limits.check(db)
    assert pages_client.get(f"/p/{page['primary_share_slug']}").status_code == 200

    settings_repo.set_value(db, usage_limits.BLOCK_KEY, True)
    db.commit()
    usage_limits.check(db)
    usage.reset()
    r = pages_client.get(f"/p/{page['primary_share_slug']}")
    assert r.status_code == 503
    assert 'data-hs="traffic-limit"' in r.text
    assert r.headers["cache-control"] == "no-store"
    # Hinweisseite zählt weder Aufruf noch Traffic.
    _flush(db)
    assert _daily(db, "views", page_id=page["id"]) == 0
    assert db.execute(select(func.count()).select_from(UsageDaily).where(
        UsageDaily.metric == "bytes_out", UsageDaily.page_id == page["id"])).scalar_one() == 0
    # Anmeldung und Hilfe der Hauptadresse sind nie gebremst.
    assert client.get("/anmelden").status_code == 200
    assert client.get(f"/p/{page['primary_share_slug']}", follow_redirects=False).status_code != 503

    # Grenze angehoben: beim nächsten Takt frei.
    settings_repo.set_value(db, usage_limits.USER_KEY, 1000)
    db.commit()
    usage_limits.check(db)
    assert pages_client.get(f"/p/{page['primary_share_slug']}").status_code == 200


def test_new_month_releases_brake(client, completed_setup, db):
    uid = _admin_id(db)
    settings_repo.set_value(db, usage_limits.USER_KEY, 1)
    settings_repo.set_value(db, usage_limits.BLOCK_KEY, True)
    db.commit()
    _traffic(db, uid, 5)
    usage_limits.check(db)
    assert usage_limits.blocked(uid)
    next_month = (localtime.today().replace(day=1) + timedelta(days=32)).replace(day=1)
    usage_limits.check(db, at=localtime.day_start(next_month) + timedelta(hours=1))
    assert not usage_limits.blocked(uid)


def test_group_limit_warns_group_admins_and_superadmins(client, completed_setup, db):
    """Empfänger: Admins der Gruppe und Superadmins, keine Lehrkraft, kein fremder Admin."""
    from app.services import crypto

    settings_repo.set_value(db, "groups_enabled", True)
    ga = Group(name="Schule A", slug="schule-a")
    gb = Group(name="Schule B", slug="schule-b")
    db.add_all([ga, gb])
    db.flush()

    def user(email, role, gid):
        u = User(email=email, first_name="X", last_name="Y", role=role, group_id=gid,
                 password_hash=crypto.hash_password("pw-12345678"), is_active=True)
        db.add(u)
        db.flush()
        return u

    t = user("lehrer-a@example.com", "teacher", ga.id)
    user("admin-a@example.com", "admin", ga.id)
    user("admin-b@example.com", "admin", gb.id)
    db.commit()
    from app.models import GroupSetting

    db.add(GroupSetting(group_id=ga.id, key=usage_limits.GROUP_KEY, value={"v": 10}))
    db.commit()
    _traffic(db, t.id, 20)
    alerts = usage_limits.check(db)
    assert [(a.scope, a.level, a.ref) for a in alerts] == [("group", "hit", ga.id)]
    got = usage_limits._recipients(db, ga.id)
    assert "admin-a@example.com" in got
    assert "admin@example.com" in got  # Superadmin der Einrichtung
    assert "admin-b@example.com" not in got
    assert "lehrer-a@example.com" not in got
    subject, html, body = usage_limits.render(db, alerts[0])
    assert "Schule A" in subject and "20 MB" in body and "10 MB" in body


def test_deleted_page_does_not_block_flush(client, completed_setup, db):
    """Seite gelöscht, bevor der Takt schreibt: Zahl bleibt ohne Seite, nichts hängt."""
    page = _upload(client)
    uid = _admin_id(db)
    usage.reset()
    usage.add("views", 1, user_id=uid, page_id=page["id"])
    db.execute(text("DELETE FROM pages WHERE id = :id"), {"id": page["id"]})
    db.commit()
    _flush(db)
    assert usage.pending() == {}
    row = db.execute(select(UsageDaily).where(UsageDaily.metric == "views")).scalar_one()
    assert row.page_id is None and row.user_id == uid and row.value == 1


def test_storage_snapshot_after_group_change_counts_once(client, completed_setup, db):
    _upload(client, content=b"<h1>S</h1>" * 1000)
    uid = _admin_id(db)
    usage.snapshot_storage(db)
    g = Group(name="Neu", slug="neu-gruppe")
    db.add(g)
    db.flush()
    db.get(User, uid).group_id = g.id
    db.commit()
    usage.snapshot_storage(db)
    db.expire_all()
    rows = db.execute(select(UsageDaily).where(
        UsageDaily.metric == "storage_bytes", UsageDaily.user_id == uid)).scalars().all()
    assert len(rows) == 1 and rows[0].group_id == g.id
