"""Eingaben der Schüler:innen serverseitig speichern (Etappe A).

"""
from __future__ import annotations

import io
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.models import PageShare, ShareResponse
from app.services import responses as responses_service
from app.services import settings as settings_repo

HTML = b"<!doctype html><html><head><title>T</title></head><body><input name='a'></body></html>"
TAG = b"/static/js/htmlshare-data.js"


# --- Helpers ----------------------------------------------------------------

def _enable(db, **extra):
    settings_repo.set_value(db, "responses_enabled", True)
    for key, value in extra.items():
        settings_repo.set_value(db, key, value)
    db.commit()


def _upload(client, body=HTML, *, filename="index.html", mime="text/html", is_public="true"):
    r = client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(body), mime)},
        data={"title": "Demo", "is_public": is_public},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _share(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]


def _saving_share(client, db, body=HTML, **upload_kwargs):
    """Seite hochladen und an der Standard-Freigabe „Weitermachen“ einschalten."""
    _enable(db)
    page = _upload(client, body, **upload_kwargs)
    share = _share(client, page["id"])
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "resume"})
    assert r.status_code == 200, r.text
    return page, r.json()["data"]


def _join(pages_client, slug) -> str:
    r = pages_client.post(f"/p/{slug}/_hs/join", json={})
    assert r.status_code == 201, r.text
    return r.json()["data"]["code"]


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


@pytest.fixture
def limits_on():
    """Die Grenzen sind in Tests aus (DISABLE_RATE_LIMIT) — hier gezielt an."""
    from app.services import throttle

    throttle.reset()
    throttle.enabled = True
    yield
    throttle.enabled = False
    throttle.reset()


# --- Bausteine ohne HTTP ----------------------------------------------------

def test_normalize_code():
    assert responses_service.normalize_code("k7mq-4xtp") == "K7MQ4XTP"
    assert responses_service.normalize_code(" K7MQ 4XTP ") == "K7MQ4XTP"
    assert responses_service.normalize_code("K7MQ4XT") is None      # zu kurz
    assert responses_service.normalize_code("K7MQ4XT0") is None     # 0 gibt es nicht
    assert responses_service.normalize_code(None) is None


@pytest.mark.parametrize(
    "source, expected",
    [
        (b"<!doctype html><html><head><title>x</title></head>", b"<head>@<title>"),
        (b"<HTML lang='de'><body>x</body></HTML>", b"<HTML lang='de'>@<body>"),
        (b"<!DOCTYPE html><p>x</p>", b"<!DOCTYPE html>@<p>"),
        (b"<p>nackt</p>", b"@<p>nackt</p>"),
        # <header> ist kein <head>
        (b"<html><header>x</header></html>", b"<html>@<header>"),
    ],
)
def test_inject_script_position(source, expected):
    assert expected in responses_service.inject_script(source, b"@")


def test_script_tag_escapes_file_name():
    share = PageShare(id=7, slug="abc", custom_slug=None)
    tag = responses_service.script_tag(share, "resume", 'a"><b>.html')
    assert b'data-hs-file="a&quot;&gt;&lt;b&gt;.html"' in tag
    assert b'data-hs-base="/p/abc/_hs"' in tag


# --- Stufe an der Freigabe --------------------------------------------------

def test_mode_needs_system_switch(client, completed_setup):
    share = _share(client, _upload(client)["id"])
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "resume"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "RESPONSES_DISABLED"


def test_mode_needs_public_share(client, completed_setup, db):
    _enable(db)
    share = _share(client, _upload(client, is_public="false")["id"])
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "resume"})
    assert r.status_code == 422
    assert r.json()["error"]["field"] == "responses_mode"


def test_unknown_mode_rejected(client, completed_setup, db):
    _enable(db)
    share = _share(client, _upload(client)["id"])
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "alles"})
    assert r.status_code == 422


def test_collect_only_without_existing_states(client, pages_client, completed_setup, db):
    """Unter „Weitermachen“ Gespeichertes darf nie nachträglich sichtbar werden."""
    _page, share = _saving_share(client, db)
    url = f"/api/v1/page-shares/{share['id']}"
    _join(pages_client, share["slug"])

    r = client.put(url, json={"responses_mode": "collect"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RESPONSES_EXIST"

    # Auch nicht über den Umweg „Aus“ — die Stände liegen dann ja noch da.
    assert client.put(url, json={"responses_mode": "off"}).status_code == 200
    assert client.put(url, json={"responses_mode": "collect"}).status_code == 409

    assert client.delete(f"{url}/responses").status_code == 204
    r = client.put(url, json={"responses_mode": "collect"})
    assert r.status_code == 200
    assert r.json()["data"]["responses_mode"] == "collect"


def test_share_out_reports_mode_and_count(client, pages_client, completed_setup, db):
    page, share = _saving_share(client, db)
    assert share["responses_mode"] == "resume"
    assert share["responses_count"] == 0
    _join(pages_client, share["slug"])
    assert _share(client, page["id"])["responses_count"] == 1


# --- Skript einfügen --------------------------------------------------------

def test_script_injected_when_on(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    r = pages_client.get(f"/p/{share['slug']}")
    assert r.status_code == 200
    assert r.content.startswith(b"<!doctype html><html><head><script src=")
    assert f'data-hs-base="/p/{share["slug"]}/_hs"'.encode() in r.content
    assert b'data-hs-mode="resume"' in r.content
    assert r.headers["cache-control"] == "no-store"


def test_script_not_injected_when_off(client, pages_client, completed_setup, db):
    _enable(db)
    share = _share(client, _upload(client)["id"])
    assert TAG not in pages_client.get(f"/p/{share['slug']}").content


def test_script_gone_when_system_switched_off(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    settings_repo.set_value(db, "responses_enabled", False)
    db.commit()
    assert TAG not in pages_client.get(f"/p/{share['slug']}").content
    assert pages_client.post(f"/p/{share['slug']}/_hs/join", json={}).status_code == 404


def test_script_not_in_owner_preview(client, pages_client, completed_setup, db):
    page, _share_out = _saving_share(client, db)
    hop = client.get(f"/preview/p/{page['id']}", follow_redirects=False)
    path = hop.headers["location"].removeprefix("https://pages.example.org")
    assert TAG not in pages_client.get(path).content


def test_script_in_bundle_subpage_but_not_in_assets(client, pages_client, completed_setup, db):
    blob = _zip({"index.html": HTML, "teil/zwei.html": b"<html><head></head></html>",
                 "style.css": b"body{}"})
    _page, share = _saving_share(client, db, blob, filename="b.zip", mime="application/zip")
    sub = pages_client.get(f"/p/{share['slug']}/teil/zwei.html")
    assert b'data-hs-file="teil/zwei.html"' in sub.content
    assert pages_client.get(f"/p/{share['slug']}/style.css").content == b"body{}"


def test_zip_with_reserved_folder_rejected(client, completed_setup):
    blob = _zip({"index.html": HTML, "_hs/state": b"x"})
    r = client.post(
        "/api/v1/pages",
        files={"file": ("b.zip", io.BytesIO(blob), "application/zip")},
        data={"title": "Demo", "is_public": "true"},
    )
    assert r.status_code == 422
    assert "_hs" in r.json()["error"]["message"]


# --- Schnittstelle für die Seiten --------------------------------------------

def test_join_save_load_roundtrip(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    base = f"/p/{share['slug']}/_hs"
    code = _join(pages_client, share["slug"])
    assert responses_service.normalize_code(code) == code

    state = {"v": 1, "fields": {"": {"a": "Paris"}}, "app": {"punkte": 7}}
    r = pages_client.put(f"{base}/state", json={"state": state}, headers={"X-HS-Code": code})
    assert r.status_code == 200, r.text

    # Eingabe mit Bindestrich und Kleinbuchstaben findet denselben Stand.
    typed = f"{code[:4]}-{code[4:]}".lower()
    r = pages_client.get(f"{base}/state", headers={"X-HS-Code": typed})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["state"] == state
    assert data["page_version"] == 1
    assert r.headers["cache-control"] == "no-store"

    row = db.query(ShareResponse).one()
    assert row.size_bytes > 0 and row.submitted_at is None


def test_works_without_csrf_token(client, completed_setup, db):
    """Schüler:innen haben kein CSRF-Cookie — die Ausnahme muss greifen."""
    from app.main import app

    _page, share = _saving_share(client, db)
    with TestClient(app, base_url="http://pages.example.org") as bare:
        r = bare.post(f"/p/{share['slug']}/_hs/join", json={})
        assert r.status_code == 201, r.text
        # … aber nur dort und bei der Passwortabfrage (test_browser_forms.py):
        # jeder andere POST unter /p/ bleibt geschützt.
        assert bare.post(f"/p/{share['slug']}/_anderes", data={"x": "1"}).status_code == 403
        assert bare.post(f"/p/{share['slug']}/unlock/weiter", data={"password": "x"}).status_code == 403


def test_unknown_or_missing_code(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    base = f"/p/{share['slug']}/_hs"
    for headers in ({}, {"X-HS-Code": "AAAAAAAA"}, {"X-HS-Code": "kaputt"}):
        r = pages_client.get(f"{base}/state", headers=headers)
        assert r.status_code == 404
        assert r.json()["error"]["code"] == "CODE_UNKNOWN"


def test_code_is_bound_to_its_share(client, pages_client, completed_setup, db):
    """Ein Code der einen Freigabe öffnet nichts in einer anderen."""
    page, share = _saving_share(client, db)
    other = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "9b", "is_public": True, "responses_mode": "resume"},
    ).json()["data"]
    code = _join(pages_client, share["slug"])
    r = pages_client.get(f"/p/{other['slug']}/_hs/state", headers={"X-HS-Code": code})
    assert r.status_code == 404


def test_state_too_large(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    settings_repo.set_value(db, "responses_max_kb", 1)
    db.commit()
    code = _join(pages_client, share["slug"])
    r = pages_client.put(
        f"/p/{share['slug']}/_hs/state",
        json={"state": {"app": "x" * 2000}},
        headers={"X-HS-Code": code},
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "STATE_TOO_LARGE"


def test_state_must_be_object(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    code = _join(pages_client, share["slug"])
    for body in ({"state": [1, 2]}, {"nix": 1}):
        r = pages_client.put(
            f"/p/{share['slug']}/_hs/state", json=body, headers={"X-HS-Code": code}
        )
        assert r.status_code == 422


def test_join_stops_at_share_limit(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    settings_repo.set_value(db, "responses_max_per_share", 2)
    db.commit()
    _join(pages_client, share["slug"])
    _join(pages_client, share["slug"])
    r = pages_client.post(f"/p/{share['slug']}/_hs/join", json={})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "RESPONSES_FULL"


def test_submit_sets_result(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    code = _join(pages_client, share["slug"])
    r = pages_client.post(
        f"/p/{share['slug']}/_hs/submit",
        json={"score": 7, "max": 10},
        headers={"X-HS-Code": code},
    )
    assert r.status_code == 200, r.text
    row = db.query(ShareResponse).one()
    assert row.submitted_at is not None
    assert (row.score, row.score_max) == (7.0, 10.0)


def test_password_share_needs_unlock(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    client.put(f"/api/v1/page-shares/{share['id']}", json={"password": "geheim"})
    slug = share["slug"]

    r = pages_client.post(f"/p/{slug}/_hs/join", json={})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "PASSWORD_REQUIRED"

    unlock = pages_client.post(
        f"/p/{slug}/unlock", data={"password": "geheim"}, follow_redirects=False
    )
    assert unlock.status_code == 303
    assert pages_client.post(f"/p/{slug}/_hs/join", json={}).status_code == 201


def test_expired_share(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    row = db.get(PageShare, share["id"])
    row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    r = pages_client.post(f"/p/{share['slug']}/_hs/join", json={})
    assert r.status_code == 410


def test_private_share_and_wrong_host(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    # Auf share.X gibt es die Schnittstelle nicht.
    assert client.post(f"/p/{share['slug']}/_hs/join", json={}).status_code == 404
    # Wird die Freigabe privat, ist Schluss — auch wenn die Stufe noch gesetzt ist.
    row = db.get(PageShare, share["id"])
    row.is_public = False
    db.commit()
    assert pages_client.post(f"/p/{share['slug']}/_hs/join", json={}).status_code == 404


# --- Grenzen ------------------------------------------------------------------

def test_bad_codes_lock_out(client, pages_client, completed_setup, db, limits_on):
    _page, share = _saving_share(client, db)
    base = f"/p/{share['slug']}/_hs"
    good = _join(pages_client, share["slug"])
    for _ in range(20):
        assert pages_client.get(f"{base}/state", headers={"X-HS-Code": "AAAAAAAA"}).status_code == 404
    # Danach ist auch ein richtiger Code von dieser Adresse vorerst gesperrt.
    r = pages_client.get(f"{base}/state", headers={"X-HS-Code": good})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"


def test_bad_codes_lock_only_that_share(client, pages_client, completed_setup, db, limits_on):
    """Eine Schule teilt sich eine Adresse: Falsche Codes bei einer Freigabe
    sperren die anderen Freigaben nicht."""
    _page, locked = _saving_share(client, db)
    _page2, other = _saving_share(client, db)
    good = _join(pages_client, other["slug"])
    for _ in range(20):
        r = pages_client.get(f"/p/{locked['slug']}/_hs/state", headers={"X-HS-Code": "AAAAAAAA"})
        assert r.status_code == 404
    assert pages_client.post(f"/p/{locked['slug']}/_hs/join", json={}).status_code == 201
    r = pages_client.get(f"/p/{other['slug']}/_hs/state", headers={"X-HS-Code": good})
    assert r.status_code == 200


def test_reads_limited_per_code_not_per_address(
    client, pages_client, completed_setup, db, limits_on
):
    """Lesen zählt je Code: Ein Gerät, das pausenlos fragt, bremst nur sich."""
    from app.services import settings as settings_repo, throttle

    settings_repo.set_value(db, "limit_responses_read", 30)
    db.commit()
    throttle.invalidate()
    _page, share = _saving_share(client, db)
    url = f"/p/{share['slug']}/_hs/state"
    first, second = _join(pages_client, share["slug"]), _join(pages_client, share["slug"])
    for _ in range(30):
        assert pages_client.get(url, headers={"X-HS-Code": first}).status_code == 200
    assert pages_client.get(url, headers={"X-HS-Code": first}).status_code == 429
    assert pages_client.get(url, headers={"X-HS-Code": second}).status_code == 200


def test_joins_limited_per_share_and_address(
    client, pages_client, completed_setup, db, limits_on
):
    from app.services import settings as settings_repo, throttle

    settings_repo.set_value(db, "limit_responses_join", 10)
    db.commit()
    throttle.invalidate()
    _page, full = _saving_share(client, db)
    _page2, other = _saving_share(client, db)
    for _ in range(10):
        assert pages_client.post(f"/p/{full['slug']}/_hs/join", json={}).status_code == 201
    assert pages_client.post(f"/p/{full['slug']}/_hs/join", json={}).status_code == 429
    # Die Nachbarklasse mit ihrer eigenen Freigabe kommt weiter hinein.
    assert pages_client.post(f"/p/{other['slug']}/_hs/join", json={}).status_code == 201


def test_writes_limited_per_code_not_per_address(
    client, pages_client, completed_setup, db, limits_on
):
    """Eine Klasse teilt sich eine IP — ein Code darf den anderen nicht ausbremsen."""
    _page, share = _saving_share(client, db)
    url = f"/p/{share['slug']}/_hs/state"
    first, second = _join(pages_client, share["slug"]), _join(pages_client, share["slug"])
    for _ in range(30):
        assert pages_client.put(url, json={"state": {}}, headers={"X-HS-Code": first}).status_code == 200
    assert pages_client.put(url, json={"state": {}}, headers={"X-HS-Code": first}).status_code == 429
    assert pages_client.put(url, json={"state": {}}, headers={"X-HS-Code": second}).status_code == 200


# --- Lehrkraft: löschen ---------------------------------------------------------

def test_delete_all_owner_only(client, pages_client, make_teacher, db):
    teacher, _teacher_id = make_teacher()
    _page, share = _saving_share(teacher, db)
    _join(pages_client, share["slug"])
    url = f"/api/v1/page-shares/{share['id']}/responses"

    # Admin ist nicht Besitzerin → 404, nichts gelöscht.
    assert client.delete(url).status_code == 404
    assert db.query(ShareResponse).count() == 1

    assert teacher.delete(url).status_code == 204
    assert db.query(ShareResponse).count() == 0


def test_delete_all_refuses_api_token(client, completed_setup, db):
    from app.main import app

    _page, share = _saving_share(client, db)
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "cli", "scopes": ["pages:write"], "expires_in_days": None},
    )
    assert r.status_code == 201, r.text
    plain = r.json()["data"]["token"]
    with TestClient(app, base_url="http://share.example.org") as bare:
        r = bare.delete(
            f"/api/v1/page-shares/{share['id']}/responses",
            headers={"Authorization": f"Bearer {plain}"},
        )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "SESSION_REQUIRED"


def test_states_go_with_the_share(client, pages_client, completed_setup, db):
    _page, share = _saving_share(client, db)
    _join(pages_client, share["slug"])
    assert client.delete(f"/api/v1/page-shares/{share['id']}").status_code == 204
    assert db.query(ShareResponse).count() == 0


# --- Aufbewahrung ----------------------------------------------------------------

def test_cleanup_removes_states_after_retention(client, pages_client, completed_setup, db):
    from app.services.cleanup import run_cleanup

    _page, share = _saving_share(client, db)
    old, fresh = _join(pages_client, share["slug"]), _join(pages_client, share["slug"])
    row = db.query(ShareResponse).filter(ShareResponse.code == old).one()
    row.updated_at = datetime.now(timezone.utc) - timedelta(days=91)
    db.commit()

    counts = run_cleanup()
    assert counts["expired_share_responses"] == 1
    db.expire_all()
    assert [r.code for r in db.query(ShareResponse).all()] == [fresh]


# --- Admin-Einstellungen -----------------------------------------------------------

def test_admin_settings_roundtrip_and_limits(client, completed_setup):
    assert client.get("/api/v1/admin/settings").json()["data"]["responses_enabled"] is False
    r = client.put(
        "/api/v1/admin/settings",
        json={"responses_enabled": True, "responses_retention_days": 30},
    )
    assert r.status_code == 204
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["responses_enabled"] is True
    assert data["responses_retention_days"] == 30

    r = client.put("/api/v1/admin/settings", json={"responses_max_kb": 9999})
    assert r.status_code == 422
    assert r.json()["error"]["field"] == "responses_max_kb"


def test_dashboard_exposes_switch(client, completed_setup, db):
    assert "window.RESPONSES_ENABLED = false" in client.get("/dashboard").text
    _enable(db)
    assert "window.RESPONSES_ENABLED = true" in client.get("/dashboard").text


def test_share_manager_wiring(client, completed_setup):
    """Auswahl im Freigaben-Manager und Admin-Karte sind verdrahtet."""
    html = client.get("/dashboard").text
    assert 'x-model="shareMgr.form.responses_mode"' in html
    assert "deleteShareResponses()" in html
    js = client.get("/static/js/dashboard.js").text
    assert "async deleteShareResponses()" in js
    assert "body.responses_mode = mode" in js
    admin = client.get("/admin/settings").text
    assert 'x-model="form.responses_enabled"' in admin


# --- Etappe B: Einsammeln ---------------------------------------------------------

def _collecting_share(client, db, body=HTML):
    _enable(db)
    page = _upload(client, body)
    share = _share(client, page["id"])
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "collect"})
    assert r.status_code == 200, r.text
    return page, r.json()["data"]


def _filled(pages_client, slug, state) -> str:
    code = _join(pages_client, slug)
    r = pages_client.put(
        f"/p/{slug}/_hs/state", json={"state": state}, headers={"X-HS-Code": code}
    )
    assert r.status_code == 200, r.text
    return code


def test_collect_mode_is_announced_to_the_page(client, pages_client, completed_setup, db):
    _page, share = _collecting_share(client, db)
    assert b'data-hs-mode="collect"' in pages_client.get(f"/p/{share['slug']}").content


def test_list_and_detail(client, pages_client, completed_setup, db):
    _page, share = _collecting_share(client, db)
    state = {"v": 1, "fields": {"": {"a": "Paris"}}, "app": None}
    code = _filled(pages_client, share["slug"], state)
    base = f"/api/v1/page-shares/{share['id']}/responses"

    rows = client.get(base).json()["data"]
    assert [r["code"] for r in rows] == [code]
    assert "state" not in rows[0]
    assert rows[0]["page_version"] == 1

    detail = client.get(f"{base}/{rows[0]['id']}").json()["data"]
    assert detail["state"] == state
    assert client.get(f"{base}/99999").status_code == 404


def test_reading_needs_collect_mode(client, pages_client, completed_setup, db):
    """In der Stufe „Weitermachen“ kommt die Lehrkraft nicht an die Eingaben."""
    _page, share = _saving_share(client, db)
    _join(pages_client, share["slug"])
    rid = db.query(ShareResponse).one().id
    base = f"/api/v1/page-shares/{share['id']}/responses"
    for method, url in (
        ("get", base),
        ("get", f"{base}/{rid}"),
        ("get", f"{base}/export"),
        ("post", f"{base}/{rid}/view"),
    ):
        r = getattr(client, method)(url)
        assert r.status_code == 403, url
        assert r.json()["error"]["code"] == "RESPONSES_NOT_COLLECTED"
    # Löschen geht trotzdem.
    assert client.delete(f"{base}/{rid}").status_code == 204
    assert db.query(ShareResponse).count() == 0


def test_only_the_owner_reads(client, pages_client, make_teacher, db):
    teacher, _teacher_id = make_teacher()
    _page, share = _collecting_share(teacher, db)
    _filled(pages_client, share["slug"], {"fields": {"": {"a": "x"}}})
    rid = db.query(ShareResponse).one().id
    base = f"/api/v1/page-shares/{share['id']}/responses"

    # Der Admin ist nicht Besitzerin.
    assert client.get(base).status_code == 404
    assert client.get(f"{base}/export").status_code == 404
    assert client.post(f"{base}/{rid}/view").status_code == 404
    assert client.delete(f"{base}/{rid}").status_code == 404
    assert client.get(f"/ergebnisse/{share['id']}", follow_redirects=False).status_code == 303

    assert teacher.get(base).status_code == 200
    assert teacher.get(f"/ergebnisse/{share['id']}").status_code == 200


def test_reading_refuses_api_token(client, completed_setup, db):
    from app.main import app

    _page, share = _collecting_share(client, db)
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "cli", "scopes": ["pages:read"], "expires_in_days": None},
    )
    plain = r.json()["data"]["token"]
    with TestClient(app, base_url="http://share.example.org") as bare:
        r = bare.get(
            f"/api/v1/page-shares/{share['id']}/responses",
            headers={"Authorization": f"Bearer {plain}"},
        )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "SESSION_REQUIRED"


def test_export_csv_and_json(client, pages_client, completed_setup, db):
    _page, share = _collecting_share(client, db)
    slug = share["slug"]
    one = _filled(pages_client, slug, {
        "fields": {"": {"stadt": "Paris", "fertig": True, "tiere": ["wal", "hai"]},
                   "teil2.html": {"notiz": "=1+1"}},
        "app": {"punkte": 3},
    })
    two = _filled(pages_client, slug, {"fields": {"": {"stadt": "Rom"}}})
    pages_client.post(f"/p/{slug}/_hs/submit", json={"score": 7, "max": 10},
                      headers={"X-HS-Code": two})
    base = f"/api/v1/page-shares/{share['id']}/responses/export"

    r = client.get(base)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("\ufeff")                     # BOM für Excel
    lines = text.lstrip("\ufeff").split("\r\n")
    assert lines[0] == "code;geaendert;abgegeben;punkte;max;version;fertig;stadt;tiere;teil2.html:notiz;klicks;app"
    by_code = {line.split(";")[0]: line for line in lines[1:] if line}
    first = by_code[f"{one[:4]}-{one[4:]}"]
    assert ";ja;Paris;wal, hai;" in first
    assert ";'=1+1;" in first                            # keine Formel in der Tabelle
    assert ";7;10;1;;Rom;" in by_code[f"{two[:4]}-{two[4:]}"]

    data = client.get(base, params={"format": "json"}).json()
    assert {row["code"] for row in data} == {one, two}
    assert any(row["state"].get("app") == {"punkte": 3} for row in data)


def test_delete_single_state(client, pages_client, completed_setup, db):
    _page, share = _collecting_share(client, db)
    keep = _filled(pages_client, share["slug"], {})
    _filled(pages_client, share["slug"], {})
    base = f"/api/v1/page-shares/{share['id']}/responses"
    victim = next(r for r in client.get(base).json()["data"] if r["code"] != keep)
    assert client.delete(f"{base}/{victim['id']}").status_code == 204
    assert [r["code"] for r in client.get(base).json()["data"]] == [keep]


# --- Ansicht eines Stands (/rv/) ----------------------------------------------------

def _view_path(client, share_id, rid) -> str:
    r = client.post(f"/api/v1/page-shares/{share_id}/responses/{rid}/view")
    assert r.status_code == 200, r.text
    url = r.json()["data"]["url"]
    assert url.startswith("https://pages.example.org/rv/")
    return url.removeprefix("https://pages.example.org")


def test_view_shows_page_with_state_read_only(client, pages_client, completed_setup, db):
    _page, share = _collecting_share(client, db)
    state = {"v": 1, "fields": {"": {"a": "Paris"}}, "app": None}
    code = _filled(pages_client, share["slug"], state)
    rid = db.query(ShareResponse).one().id
    path = _view_path(client, share["id"], rid)

    doc = pages_client.get(path)
    assert doc.status_code == 200
    assert b'data-hs-mode="view"' in doc.content
    assert f'data-hs-base="{path}_hs"'.encode() in doc.content
    assert doc.headers["cache-control"] == "no-store"

    data = pages_client.get(f"{path}_hs/state").json()["data"]
    assert data["state"] == state and data["code"] == code

    # Nur lesend: es gibt dort keinen Schreibweg.
    assert pages_client.put(f"{path}_hs/state", json={"state": {}}).status_code in (404, 405)
    # Und nur auf pages.X.
    assert client.get(path).status_code == 404


def test_view_link_checked_live(client, pages_client, completed_setup, db):
    _page, share = _collecting_share(client, db)
    _filled(pages_client, share["slug"], {})
    rid = db.query(ShareResponse).one().id
    path = _view_path(client, share["id"], rid)

    # Stufe zurück auf „Weitermachen“ → der Link ist sofort tot.
    client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "resume"})
    assert pages_client.get(path).status_code == 404
    assert pages_client.get(f"{path}_hs/state").status_code == 404


def test_view_token_tampered_or_wrong_kind(client, pages_client, completed_setup, db):
    from app.services import preview_tokens

    page, share = _collecting_share(client, db)
    _filled(pages_client, share["slug"], {})
    rid = db.query(ShareResponse).one().id

    token = preview_tokens.issue_response(share["id"], rid, 1)
    assert preview_tokens.verify_response(token) == (share["id"], rid, 1)
    bad = token[:-1] + ("1" if token[-1] == "0" else "0")
    assert pages_client.get(f"/rv/{bad}/").status_code == 403
    # Abgelaufen
    old = preview_tokens.issue_response(share["id"], rid, 1, now=1.0)
    assert pages_client.get(f"/rv/{old}/").status_code == 403
    # Ein Vorschau-Token ist kein Stand-Token und umgekehrt.
    assert pages_client.get(f"/rv/{preview_tokens.issue(page['id'], 1)}/").status_code == 403
    assert pages_client.get(f"/pv/{token}/").status_code == 403
    # Token eines anderen Kontos (nicht Besitzerin) öffnet nichts.
    foreign = preview_tokens.issue_response(share["id"], rid, 999)
    assert pages_client.get(f"/rv/{foreign}/").status_code == 404


def test_ergebnisse_page(client, completed_setup, db):
    _page, share = _collecting_share(client, db)
    html = client.get(f"/ergebnisse/{share['id']}").text
    assert 'x-data="ergebnisse()"' in html
    assert f"/api/v1/page-shares/{share['id']}/responses/export?format=csv" in html
    # Link aus dem Freigaben-Manager
    assert "/ergebnisse/${shareMgr.form.id}" in client.get("/dashboard").text


def test_export_lists_clicked_buttons(client, pages_client, completed_setup, db):
    """Klickfolge (Seiten mit Knöpfen statt Formularfeldern) als lesbare Spalte."""
    from app.routers.responses import CLICKS_MAX_CHARS

    _page, share = _collecting_share(client, db)
    slug = share["slug"]
    short = _filled(pages_client, slug, {
        "seed": 7,
        "fields": {"": {"~textarea:0": "Lieber Rudi"}},
        "clicks": {
            "": {"v": 1, "seq": [1, 0, 1, 9, "x"],
                 "locs": [{"id": "kuh", "x": "Kuh"},
                          {"a": "main", "p": [0], "t": "BUTTON", "x": "=beide", "n": 0, "c": "Frage"}]},
            "teil2.html": {"v": 1, "locs": [{"id": "ok", "x": ""}], "seq": [0]},
        },
    })
    long = _filled(pages_client, slug, {
        "clicks": {"": {"v": 1, "locs": [{"id": "a", "x": "Antwort"}], "seq": [0] * 400}},
    })

    text = client.get(f"/api/v1/page-shares/{share['id']}/responses/export").content.decode("utf-8")
    lines = text.lstrip("\ufeff").split("\r\n")
    header = lines[0].split(";")
    assert header[-2:] == ["klicks", "app"]
    assert "~textarea:0" in header
    by_code = {line.split(";")[0]: line.split(";") for line in lines[1:] if line}

    # Reihenfolge, ungültige Nummern übersprungen, Formel-Schutz, zweite Datei benannt
    cell = by_code[f"{short[:4]}-{short[4:]}"][-2]
    assert cell == "'=beide › Kuh › =beide | teil2.html: ?"
    assert by_code[f"{short[:4]}-{short[4:]}"][header.index("~textarea:0")] == "Lieber Rudi"

    cut = by_code[f"{long[:4]}-{long[4:]}"][-2]
    assert len(cut) == CLICKS_MAX_CHARS + 1 and cut.endswith("…")
