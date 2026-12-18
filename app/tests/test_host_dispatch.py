"""Host-Dispatch und Cookie-Isolation (R2 + R4).

Überprüft, dass:
- ``pages.X`` keine API/Admin-Endpoints erreicht
- ``share.X`` mit public Page einen 301-Redirect auf pages.X liefert
- Auf ``pages.X`` werden bei Login-Versuchen **keine Session-Cookies** gesetzt
  (CSRF-Cookie ist erlaubt, aber kein ``session``-Cookie)
"""
from __future__ import annotations

import io


def test_pages_host_blocks_api(pages_client, completed_setup):
    """API-Routen sind auf pages.X nicht erreichbar."""
    r = pages_client.get("/api/v1/pages")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "NOT_FOUND"


def test_pages_host_blocks_admin(pages_client, completed_setup):
    r = pages_client.get("/admin/users")
    assert r.status_code == 404


def _first_share_slug(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]["slug"]


def test_share_host_public_page_redirects_to_pages(client, completed_setup):
    """Public Share auf share.X wird auf pages.X umgeleitet (R2)."""
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Hi</h1>"), "text/html")},
        data={"title": "Public", "is_public": "true"},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])
    follow = client.get(f"/p/{slug}", follow_redirects=False)
    assert follow.status_code == 301
    assert follow.headers["location"].startswith("https://pages.example.org/p/")


def test_pages_host_serves_public(pages_client, client, completed_setup):
    """Public Share auf pages.X wird ausgeliefert."""
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Public!</h1>"), "text/html")},
        data={"title": "Public", "is_public": "true"},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])
    page = pages_client.get(f"/p/{slug}")
    assert page.status_code == 200
    assert b"Public!" in page.content


def test_private_page_hidden_on_pages_host(pages_client, client, completed_setup):
    """Private Share (is_public=false) ist auf pages.X 404."""
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Secret</h1>"), "text/html")},
        data={"title": "Private", "is_public": "false"},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])
    page = pages_client.get(f"/p/{slug}")
    assert page.status_code == 404


def test_private_page_served_on_share_host(client, completed_setup):
    """Private Share: share.X prüft den Owner und leitet auf die signierte
    Vorschau ``pages.X/pv/…`` um — nie Auslieferung im Cookie-Origin."""
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Secret</h1>"), "text/html")},
        data={"title": "Private", "is_public": "false"},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])
    hop = client.get(f"/p/{slug}", follow_redirects=False)
    assert hop.status_code == 302
    assert hop.headers["location"].startswith("https://pages.example.org/pv/")
    page = client.get(hop.headers["location"])
    assert page.status_code == 200
    assert b"Secret" in page.content


def test_pages_host_serves_static_css(pages_client, completed_setup):
    """Eigene CSS muss auf pages.X erreichbar sein — sonst Schüler-Templates ungestylt."""
    r = pages_client.get("/static/css/homelab.css")
    assert r.status_code == 200
    assert "text/css" in r.headers["content-type"]


def test_pages_host_serves_vendor_bootstrap(pages_client, completed_setup):
    """Vendor-Bundle (Bootstrap) muss auf pages.X erreichbar sein."""
    r = pages_client.get("/static/vendor/bootstrap/bootstrap.min.css")
    assert r.status_code == 200


def test_pages_host_static_does_not_set_session_cookie(pages_client, completed_setup):
    """Cookie-Isolation bleibt: /static darf kein session-Cookie setzen."""
    r = pages_client.get("/static/css/homelab.css")
    assert "session" not in r.cookies
