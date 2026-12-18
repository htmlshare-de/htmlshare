"""Sortier-Verhalten von GET /api/v1/pages + Persistenz der User-Pref."""
from __future__ import annotations

import io
import time


def _upload(client, title, **form):
    return client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
        data={"title": title, "is_public": "true", **form},
    ).json()["data"]


def _titles(client, **params):
    qs = "&".join(f"{k}={v}" for k, v in params.items())
    url = "/api/v1/pages" + (f"?{qs}" if qs else "")
    return [p["title"] for p in client.get(url).json()["data"]]


def test_default_sort_is_title_asc(client, completed_setup):
    """Ohne order_by und ohne User-Pref liefert die API Titel A-Z (case-insensitive)."""
    _upload(client, title="Zebra")
    _upload(client, title="apfel")
    _upload(client, title="Maus")
    assert _titles(client) == ["apfel", "Maus", "Zebra"]


def test_order_by_title_desc(client, completed_setup):
    _upload(client, title="Alpha")
    _upload(client, title="beta")
    _upload(client, title="Gamma")
    assert _titles(client, order_by="title_desc") == ["Gamma", "beta", "Alpha"]


def test_order_by_updated_desc(client, completed_setup):
    _upload(client, title="Erste")
    time.sleep(0.02)
    _upload(client, title="Zweite")
    time.sleep(0.02)
    _upload(client, title="Dritte")
    assert _titles(client, order_by="updated_desc") == ["Dritte", "Zweite", "Erste"]


def test_trash_ignores_order_by(client, completed_setup):
    """Im Papierkorb wird order_by ignoriert; fix nach deleted_at DESC."""
    a = _upload(client, title="Aardvark")
    time.sleep(0.02)
    b = _upload(client, title="Banane")
    client.delete(f"/api/v1/pages/{a['id']}")
    time.sleep(0.02)
    client.delete(f"/api/v1/pages/{b['id']}")
    # Trotz title_asc-Hint: Banane wurde später gelöscht -> kommt zuerst.
    assert _titles(client, deleted="true", order_by="title_asc") == ["Banane", "Aardvark"]


def test_user_pref_used_as_fallback(client, completed_setup, db):
    """Wenn order_by im Request fehlt, gilt users.dashboard_sort."""
    from app.models import User
    _upload(client, title="Zebra")
    _upload(client, title="apfel")
    admin = db.query(User).filter(User.email == "admin@example.com").one()
    admin.dashboard_sort = "title_desc"
    db.commit()
    assert _titles(client) == ["Zebra", "apfel"]


def test_invalid_order_by_rejected(client, completed_setup):
    """FastAPI/Pydantic-Whitelist greift — kein SQLi via order_by."""
    r = client.get("/api/v1/pages?order_by=title;DROP")
    assert r.status_code == 422


def test_set_dashboard_sort_persists(client, completed_setup, db):
    from app.models import User
    r = client.post("/api/v1/me/dashboard-sort", data={"pref": "title_desc"})
    assert r.status_code == 204
    admin = db.query(User).filter(User.email == "admin@example.com").one()
    db.refresh(admin)
    assert admin.dashboard_sort == "title_desc"


def test_set_dashboard_sort_ignores_invalid(client, completed_setup, db):
    """Ungültige Werte werden still ignoriert (kein 4xx, kein DB-Schreib)."""
    from app.models import User
    r = client.post("/api/v1/me/dashboard-sort", data={"pref": "rm -rf"})
    assert r.status_code == 204
    admin = db.query(User).filter(User.email == "admin@example.com").one()
    db.refresh(admin)
    assert admin.dashboard_sort is None


def test_set_dashboard_sort_cookie_only(client, completed_setup):
    """Bearer-Tokens dürfen UI-Präferenzen nicht setzen (analog /me/theme)."""
    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "wild", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    client.cookies.delete("session")

    r = client.post(
        "/api/v1/me/dashboard-sort",
        data={"pref": "title_desc"},
        headers={"Authorization": f"Bearer {issued['token']}"},
    )
    assert r.status_code == 403
