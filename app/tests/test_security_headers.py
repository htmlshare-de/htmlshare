"""Globale Security-Header und ``Secure`` an Cookies.

Die übrige Suite läuft über
``http://`` (wie der Setup-Wizard per IP); hier sprechen eigene Clients die
App über ``https://`` an, so wie sie hinter dem Proxy ankommt.
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient

from app.version import APP_VERSION

SHARE = "share.example.org"
PAGES = "pages.example.org"


@pytest.fixture
def https_client():
    from app.main import app

    with TestClient(app, base_url=f"https://{SHARE}") as c:
        yield c


@pytest.fixture
def https_pages_client():
    from app.main import app

    with TestClient(app, base_url=f"https://{PAGES}") as c:
        yield c


def _cookies(response) -> dict[str, str]:
    """``Set-Cookie``-Köpfe der Antwort, nach Cookie-Name."""
    return {
        raw.split("=", 1)[0]: raw for raw in response.headers.get_list("set-cookie")
    }


def _has_secure(raw: str) -> bool:
    return any(part.strip().lower() == "secure" for part in raw.split(";")[1:])


def _login(c: TestClient, creds: dict):
    c.get("/healthz")
    c.headers["X-CSRF-Token"] = c.cookies.get("csrftoken")
    r = c.post("/api/v1/auth/login", json=creds)
    assert r.status_code == 200, r.text
    return r


def _public_slug(client) -> str:
    files = {"file": ("index.html", io.BytesIO(b"<h1>Hi</h1>"), "text/html")}
    page = client.post(
        "/api/v1/pages", files=files, data={"title": "Demo", "is_public": "true"}
    ).json()["data"]
    shares = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"]
    return shares[0]["slug"]


# --- Cookies ----------------------------------------------------------------

def test_https_cookies_are_secure(completed_setup, https_client):
    r = https_client.get("/healthz")
    assert _has_secure(_cookies(r)["csrftoken"])

    r = _login(https_client, completed_setup)
    assert _has_secure(_cookies(r)["session"])
    # Der Browser schickt das Cookie über https auch wieder mit.
    assert https_client.get("/api/v1/me").status_code == 200


def test_http_cookies_stay_plain(completed_setup):
    """Wizard und Direktzugriff per IP laufen über http: kein ``Secure``."""
    from app.main import app

    with TestClient(app, base_url=f"http://{SHARE}") as c:
        r = c.get("/healthz")
        assert not _has_secure(_cookies(r)["csrftoken"])
        r = _login(c, completed_setup)
        assert not _has_secure(_cookies(r)["session"])
        assert c.get("/api/v1/me").status_code == 200


# --- Header -----------------------------------------------------------------

def test_hsts_only_over_https(client, https_client, https_pages_client):
    assert https_client.get("/healthz").headers["Strict-Transport-Security"] == (
        "max-age=31536000"
    )
    assert "Strict-Transport-Security" in https_pages_client.get("/healthz").headers
    assert "Strict-Transport-Security" not in client.get("/healthz").headers


def test_base_headers_on_page_and_api(client, completed_setup):
    anon = TestClient(client.app, base_url=f"http://{SHARE}")
    for r in (client.get("/dashboard"), anon.get("/api/v1/me"), anon.get("/anmelden")):
        assert r.headers["X-Content-Type-Options"] == "nosniff"
        assert r.headers["Referrer-Policy"] == "same-origin"
        assert r.headers["X-Frame-Options"] == "SAMEORIGIN"
        assert r.headers["Content-Security-Policy"] == "frame-ancestors 'self'"


def test_headers_on_csrf_rejection(completed_setup):
    """Auch Antworten der inneren Middlewares tragen die Header."""
    from app.main import app

    with TestClient(app, base_url=f"http://{SHARE}") as c:
        r = c.post("/api/v1/auth/login", json=completed_setup)
        assert r.status_code == 403
        assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_shared_page_stays_embeddable(client, pages_client, completed_setup):
    """Freigaben dürfen in fremde Seiten eingebettet werden und behalten ihre CSP."""
    slug = _public_slug(client)
    r = pages_client.get(f"/p/{slug}")
    assert r.status_code == 200, r.text
    assert "X-Frame-Options" not in r.headers
    assert "frame-ancestors" not in r.headers["Content-Security-Policy"]
    assert r.headers["Content-Security-Policy"].startswith("default-src")
    assert r.headers["Referrer-Policy"] == "no-referrer"
    assert r.headers["X-Content-Type-Options"] == "nosniff"


# --- Version ----------------------------------------------------------------

def test_openapi_reports_app_version(client):
    assert client.get("/openapi.json").json()["info"]["version"] == APP_VERSION
