"""Dashboard-Einstellungen pro User überstehen Logout/Login.

- Sortierung (``users.dashboard_sort``, ``POST /api/v1/me/dashboard-sort``)
- Eingeklappte Seitenleiste (``users.sidebar_collapsed``, ``POST /api/v1/me/sidebar``)

Beides liegt in der DB, nicht im Browser — ein neuer Login (auch auf einem
anderen Gerät) rendert den gespeicherten Zustand direkt ins Dashboard.
"""
from __future__ import annotations


def _relogin(client, setup):
    client.post("/api/v1/auth/logout")
    r = client.post(
        "/api/v1/auth/login",
        json={"email": setup["email"], "password": setup["password"]},
    )
    assert r.status_code < 400, r.text


def _dashboard(client) -> str:
    r = client.get("/dashboard")
    assert r.status_code == 200, r.text
    return r.text


def test_sidebar_default_expanded(client, completed_setup):
    html = _dashboard(client)
    assert "window.SIDEBAR_COLLAPSED = false" in html
    assert 'class="row g-3 hl-sidebar-collapsed"' not in html


def test_sidebar_collapsed_survives_relogin(client, completed_setup):
    r = client.post("/api/v1/me/sidebar", data={"collapsed": "true"})
    assert r.status_code == 204, r.text

    _relogin(client, completed_setup)
    html = _dashboard(client)
    assert "window.SIDEBAR_COLLAPSED = true" in html
    # Serverseitig vorgerendert, damit die Leiste beim Laden nicht aufblitzt.
    assert 'class="row g-3 hl-sidebar-collapsed"' in html

    client.post("/api/v1/me/sidebar", data={"collapsed": "false"})
    assert "window.SIDEBAR_COLLAPSED = false" in _dashboard(client)


def test_sort_survives_relogin(client, completed_setup):
    r = client.post("/api/v1/me/dashboard-sort", data={"pref": "updated_desc"})
    assert r.status_code == 204, r.text

    _relogin(client, completed_setup)
    assert 'window.DASHBOARD_SORT = "updated_desc"' in _dashboard(client)
    # API ohne order_by nutzt ebenfalls die gespeicherte Wahl.
    assert client.get("/api/v1/pages").status_code == 200


def test_toolbar_single_row_upload_menu(client, completed_setup):
    """Code einfügen + Struktur-Import sitzen im Menü neben „Hochladen“."""
    html = _dashboard(client)
    assert "dropdown-toggle-split" in html
    assert "flex-wrap gap-2 justify-content-md-end" not in html
