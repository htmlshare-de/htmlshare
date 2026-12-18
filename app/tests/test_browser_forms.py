"""Fehler, die nur im echten Browser auffielen (0.12.0).

Der Test-Client aus ``conftest.py`` schickt bei jeder Anfrage den Kopf
``X-CSRF-Token`` mit. Ein schlichtes HTML-Formular kann das nicht — deshalb
prüfen diese Tests die Passwortabfrage mit einem Client **ohne** den Kopf.
"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from app.services import settings as settings_repo

TEMPLATES = Path("app/templates")


def _plain_pages_client() -> TestClient:
    """Wie ein Browser auf dem Seiten-Host: Cookies ja, kein X-CSRF-Token."""
    from app.main import app

    return TestClient(app, base_url="http://pages.example.org")


def _upload(client, title: str) -> dict:
    r = client.post(
        "/api/v1/pages",
        data={"title": title, "is_public": "true"},
        files={"file": ("index.html", b"<!doctype html><h1>Geheim</h1>", "text/html")},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def test_page_unlock_form_works_without_csrf_header(client, completed_setup):
    page = _upload(client, "Mit Passwort")
    share = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"password": "geheim-1234"})
    assert r.status_code == 200, r.text

    with _plain_pages_client() as browser:
        gate = browser.get(f"/p/{share['slug']}")
        assert "passwortgeschützt" in gate.text
        assert "X-CSRF-Token" not in browser.headers
        wrong = browser.post(f"/p/{share['slug']}/unlock", data={"password": "falsch"})
        assert wrong.status_code == 401  # Passwort falsch, nicht CSRF_INVALID
        ok = browser.post(
            f"/p/{share['slug']}/unlock", data={"password": "geheim-1234"}, follow_redirects=True
        )
        assert ok.status_code == 200
        assert "<h1>Geheim</h1>" in ok.text


def test_folder_unlock_form_works_without_csrf_header(client, completed_setup):
    folder = client.post("/api/v1/folders", json={"name": "Geschützt"}).json()["data"]
    r = client.post(
        f"/api/v1/folders/{folder['id']}/shares",
        json={"name": "Klasse", "is_public": True, "password": "geheim-1234"},
    )
    assert r.status_code == 201, r.text
    slug = r.json()["data"]["slug"]

    with _plain_pages_client() as browser:
        browser.get(f"/f/{slug}")
        wrong = browser.post(f"/f/{slug}/unlock", data={"password": "falsch"})
        assert wrong.status_code == 401
        ok = browser.post(f"/f/{slug}/unlock", data={"password": "geheim-1234"},
                          follow_redirects=False)
        assert ok.status_code == 303


def test_other_posts_still_need_csrf_header(client, completed_setup):
    """Die Ausnahme gilt nur für die Passwortabfrage."""
    with _plain_pages_client() as browser:
        browser.get("/healthz")
        assert browser.post("/p/abc/unlock/weiter", data={"password": "x"}).status_code == 403
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as plain:
        plain.cookies.update(client.cookies)
        r = plain.post("/api/v1/folders", json={"name": "ohne Kopf"})
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "CSRF_INVALID"


def test_no_modal_combines_d_block_with_x_show():
    """``.d-block`` ist ``display:block !important`` und schlägt Alpines x-show."""
    offenders = []
    for path in TEMPLATES.rglob("*.html"):
        for tag in re.findall(r"<[a-z]+[^>]*\bx-show=[^>]*>", path.read_text(encoding="utf-8")):
            classes = re.search(r'class="([^"]*)"', tag)
            if classes and "d-block" in classes.group(1).split():
                offenders.append(f"{path}: {tag[:90]}")
    assert not offenders, "\n".join(offenders)


def test_partner_dialog_is_closed_by_default(client, db, completed_setup):
    settings_repo.set_value(db, "partner_apps_enabled", True)
    db.commit()
    html = client.get("/admin/partner").text
    tag = re.search(r'<div class="modal"[^>]*data-hs="partner-form"[^>]*>', html, re.S)
    assert tag, "Dialog nicht gefunden"
    assert "d-block" not in tag.group(0)
    assert "formOpen ? 'display:block" in tag.group(0)


def test_audit_paging_labels_match_direction(client, completed_setup):
    """Neueste Einträge zuerst: weniger Versatz = neuer, mehr Versatz = älter."""
    html = client.get("/admin/audit").text
    newer = re.search(r"offset = Math\.max\(0, offset - limit\); load\(\)\">(.*?)</button>", html, re.S)
    older = re.search(r"offset \+= limit; load\(\)\">(.*?)</button>", html, re.S)
    assert newer and "Neuer" in newer.group(1)
    assert older and "Älter" in older.group(1)


def test_dashboard_shows_configured_trash_days(client, db, completed_setup):
    settings_repo.set_value(db, "cleanup_soft_delete_days", 45)
    db.commit()
    html = client.get("/dashboard").text
    assert "<strong>45 Tagen</strong>" in html
    assert "window.TRASH_DAYS = 45;" in html
    js = Path("app/static/js/dashboard.js").read_text(encoding="utf-8")
    assert "90 Tagen" not in js
