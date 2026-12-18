"""UI-Smoke-Test für das Sort-Dropdown im Dashboard.

Hintergrund: Backend (Migration 0010 + ``users.dashboard_sort`` + Endpoint
``POST /api/v1/me/dashboard-sort`` + ``order_by``-Query) war seit Mai 2026
da, aber das ``<select>`` im Template fehlte — User landeten immer auf
``title_asc``. Dieser Test verhindert eine Regression, falls jemand das
Steuerelement wieder rausnimmt.

Wir treiben keinen Browser; das reine HTML-Markup reicht, um die Verdrahtung
zu beweisen (Select da, Optionen da, Initialwert spiegelt User-Pref, JS-Glue
über ``window.DASHBOARD_SORT``).
"""
from __future__ import annotations


def _dashboard_html(client) -> str:
    r = client.get("/dashboard")
    assert r.status_code == 200, r.text
    return r.text


def test_dashboard_renders_sort_select(client, completed_setup):
    html = _dashboard_html(client)
    # Alpine-Binding muss da sein, sonst greift changeSort() nicht.
    assert 'x-model="filter.sort"' in html
    assert '@change="changeSort()"' in html
    # Alle 4 Whitelist-Werte als Optionen.
    for value in ("title_asc", "title_desc", "updated_desc", "updated_asc"):
        assert f'value="{value}"' in html
    # Im Papierkorb soll der Selector versteckt sein.
    assert 'x-show="!showTrash"' in html


def test_dashboard_injects_user_pref_into_window(client, completed_setup, db):
    """Initialwert kommt aus ``users.dashboard_sort`` (Fallback ``title_asc``)."""
    from app.models import User
    admin = db.query(User).filter(User.email == "admin@example.com").one()
    admin.dashboard_sort = "updated_desc"
    db.commit()

    html = _dashboard_html(client)
    assert 'window.DASHBOARD_SORT' in html
    assert '"updated_desc"' in html


def test_dashboard_window_falls_back_to_default(client, completed_setup):
    """Frischer Admin ohne Pref -> Default ``title_asc`` im window-Inject."""
    html = _dashboard_html(client)
    # Reihenfolge: window-Variable existiert, Default-Wert sichtbar.
    assert 'window.DASHBOARD_SORT' in html
    assert '"title_asc"' in html
