"""Admin-Menü neu gegliedert (Plan Admin-Menü, 0.42.0).

Abgedeckt:

- ``admin_nav.sections``: Abschnitte und Einträge je Rolle (Superadmin,
  Admin ohne Gruppen, Gruppen-Admin), leere Abschnitte fallen weg.
- Startseite ``/admin``: 200 für Admins, 403 für Lehrkräfte, Kacheln je
  Abschnitt, Zahlen der eigenen Gruppe, ohne ``releases.json``.
- Einstellungen als eine Seite mit Reitern: Karten nach Recht, „nur
  Superadmin“, leere Reiter fehlen.
- Weiterleitungen: ``/admin/system`` und ``/admin/wartung`` (301, je Rolle).
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.models import User
from app.services import admin_nav, crypto
from app.services import permissions as perms

PW = "admin-nav-test-pw-12345"


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str, password: str = PW) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


def _user(db, email: str, role: str, group_id: int | None = None) -> User:
    u = User(email=email, first_name=email.split("@")[0].title(), last_name="Test",
             password_hash=crypto.hash_password(PW), role=role, is_active=True, group_id=group_id)
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _keys(sections) -> dict[str, list[str]]:
    return {s.key: [e.key for e in s.entries] for s in sections}


# --- Gliederung -------------------------------------------------------------------


def test_sections_superadmin_without_groups():
    got = _keys(admin_nav.sections(perms.all_keys(), groups_on=False, instance_wide=True, updates_on=True))
    assert list(got) == ["people", "group", "watch", "messages", "instance"]
    assert got["people"] == ["users", "invites", "permissions"]
    assert got["group"] == ["groups"]
    assert got["watch"] == ["reports", "statistics", "audit"]
    assert got["messages"] == ["messages", "terms"]
    assert got["instance"] == ["settings", "updates", "partner"]


def test_sections_admin_without_groups(db, completed_setup):
    keys = perms.load_for_role(db, "admin")
    got = _keys(admin_nav.sections(keys, groups_on=False, instance_wide=True, updates_on=True))
    assert "group" not in got
    assert "updates" not in got.get("instance", [])
    assert "settings" in got["instance"]
    assert "users" in got["people"]


def test_sections_group_admin():
    keys = {"admin.users", "admin.signup_codes", "admin.group_settings", "admin.reports",
            "admin.statistics", "admin.audit", "admin.communication", "admin.partner_links"}
    got = _keys(admin_nav.sections(keys, groups_on=True, instance_wide=False, updates_on=True))
    assert got["people"] == ["users", "invites", "partner_links"]
    assert got["group"] == ["my_group"]
    assert got["messages"] == ["messages"]  # keine Nutzungsbedingungen: nur instanzweit
    assert "instance" not in got            # weder Einstellungen noch Updates


def test_updates_page_visible():
    assert admin_nav.updates_page_visible({"system.updates"}, updates_on=True)
    assert not admin_nav.updates_page_visible({"system.updates"}, updates_on=False)
    assert admin_nav.updates_page_visible({"system.maintenance"}, updates_on=False)
    assert not admin_nav.updates_page_visible({"admin.communication"}, updates_on=True)


# --- Startseite -------------------------------------------------------------------


def test_overview_page(client, completed_setup, db, login):
    r = client.get("/admin")
    assert r.status_code == 200, r.text
    for key in ("people", "group", "watch", "messages", "instance"):
        assert f'data-hs="admin-tile-{key}"' in r.text, key
    assert "aktive Konten" in r.text and "Version " in r.text
    assert 'data-hs="nav-admin-overview"' in r.text

    _user(db, "lehrer@example.com", "teacher")
    assert login("lehrer@example.com").get("/admin").status_code == 403


def test_overview_without_releases_file(client, completed_setup, db, monkeypatch):
    """Updates an, aber kein ``releases.json``: nur diese Zahl fehlt."""
    from app.services import updates

    assert client.put("/api/v1/admin/settings", json={"updates_ui_enabled": True}).status_code == 204
    monkeypatch.setattr(updates, "load_releases", lambda: None)
    r = client.get("/admin")
    assert r.status_code == 200 and "Neue Version verfügbar" not in r.text


def test_overview_survives_failing_source(client, completed_setup, monkeypatch):
    from app.services import throttle_log

    def boom(*a, **kw):
        raise RuntimeError("Quelle weg")

    monkeypatch.setattr(throttle_log, "hits_since", boom)
    r = client.get("/admin")
    assert r.status_code == 200
    assert 'data-hs="admin-tile-watch"' in r.text and "aktive Konten" in r.text


def test_overview_group_admin_sees_own_group(client, completed_setup, db, login):
    client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    b = client.post("/api/v1/admin/groups", json={"name": "Schule B"}).json()["data"]["id"]
    _user(db, "admin-b@example.com", "admin", b)
    _user(db, "lehrer-b@example.com", "teacher", b)
    page = login("admin-b@example.com").get("/admin")
    assert page.status_code == 200, page.text
    text = page.text
    assert "Alle Zahlen gelten für deine Gruppe Schule B." in text
    assert "2 aktive Konten" in text          # Admin B und Lehrkraft B, nicht die aus A
    assert "Meine Gruppe" in text and "Speicher:" in text
    assert 'data-hs="admin-tile-instance"' not in text
    assert "Schule A" not in text


# --- Einstellungen mit Reitern ----------------------------------------------------


def test_settings_tabs_superadmin(client, completed_setup):
    html = client.get("/admin/settings").text
    for tab in ("allgemein", "anmeldung", "funktionen", "grenzen", "mail", "sicherung", "api"):
        assert f'data-hs="settings-tab-{tab}"' in html, tab
    assert 'id="zugriffsgrenzen"' in html and 'data-hs="superadmin-only"' in html
    assert 'data-hs="storage-defaults"' in html
    # Der Schalter für Updates steht jetzt unter „Updates und Wartung“.
    assert 'data-hs="updates-settings"' not in html
    assert 'data-hs="updates-settings"' in client.get("/admin/updates").text


def test_settings_tabs_admin(client, completed_setup, db, login):
    _user(db, "a@example.com", "admin")
    html = login("a@example.com").get("/admin/settings").text
    assert 'data-hs="storage-defaults"' in html
    assert 'data-hs="superadmin-only"' not in html
    assert 'id="zugriffsgrenzen"' not in html and 'id="zwei-faktor"' not in html
    assert 'data-hs="settings-tab-mail"' not in html   # nur Superadmin-Karten


# --- Weiterleitungen --------------------------------------------------------------


def test_old_addresses_redirect(client, completed_setup, db, login):
    r = client.get("/admin/system", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/admin/settings"
    r = client.get("/admin/wartung", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/admin/updates"

    _user(db, "a@example.com", "admin")
    c = login("a@example.com")
    assert c.get("/admin/system", follow_redirects=False).status_code == 403
    r = c.get("/admin/wartung", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/admin/mitteilungen"
    assert c.get("/admin/updates").status_code == 403
