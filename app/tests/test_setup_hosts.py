"""Hosts im Wizard und in den Admin-Einstellungen.

Regression vom 04.11.2026 (zweite Instanz): Der Wizard belegte die
App-Subdomain mit ``share.example.org`` vor. Bestätigt man den Schritt
unverändert, hält ``HostDispatchMiddleware`` nach dem Abschluss den eigenen
Host für fremd und beantwortet ``/static/*`` mit 421.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.services import settings as settings_repo

from .conftest import _prime_csrf

ADMIN = {
    "first_name": "Alex",
    "last_name": "Muster",
    "email": "alex@example.com",
    "password": "super-secret-pw",
}


def _branding(share: str, pages: str, **extra) -> dict:
    return {
        "share_host": share,
        "pages_host": pages,
        "app_name": "HTMLShare",
        "theme_color": "#0d6efd",
        **extra,
    }


@pytest.fixture
def other_client():
    """Client unter einer Domain, die nicht die der Bestands-Fixtures ist."""
    from app.main import app

    with TestClient(app, base_url="http://share.example.net") as c:
        _prime_csrf(c)
        yield c


def _wizard_branding_data(html: str) -> str:
    match = re.search(r"branding:\s*\{(.*?)\},", html, re.S)
    assert match, "branding-Objekt im Wizard nicht gefunden"
    return match.group(1)


def _start_wizard(c: TestClient) -> None:
    c.post("/api/v1/setup/welcome")
    r = c.post("/api/v1/setup/admin", json=ADMIN)
    assert r.status_code == 200, r.text


# --- Vorbelegung im Wizard ---------------------------------------------------


def test_wizard_prefills_share_host_from_request_host(other_client):
    html = other_client.get("/setup").text
    branding = _wizard_branding_data(html)
    assert 'share_host: "share.example.net"' in branding
    assert 'pages_host: ""' in branding


def test_wizard_has_no_foreign_instance_hosts_as_values(other_client):
    """Die Adressen der anderen Instanz dürfen nirgends als Wert vorkommen."""
    branding = _wizard_branding_data(other_client.get("/setup").text)
    assert "example.org" not in branding


def test_wizard_leaves_share_host_empty_when_called_by_ip(client):
    html = client.get("/setup", headers={"Host": "192.168.100.23:8000"}).text
    assert 'share_host: ""' in _wizard_branding_data(html)


def test_wizard_prefers_already_saved_hosts(other_client):
    """Ein Reload nach dem Branding-Schritt zeigt die gespeicherten Werte."""
    _start_wizard(other_client)
    r = other_client.post(
        "/api/v1/setup/branding",
        json=_branding("share.example.net", "public.example.net"),
    )
    assert r.status_code == 200, r.text
    # Wizard bleibt bis zum Abschluss erreichbar.
    branding = _wizard_branding_data(other_client.get("/setup").text)
    assert 'pages_host: "public.example.net"' in branding


# --- Schutz im Branding-Schritt ---------------------------------------------


def test_branding_rejects_share_host_other_than_request_host(other_client, db):
    _start_wizard(other_client)
    r = other_client.post(
        "/api/v1/setup/branding",
        json=_branding("share.example.org", "pages.example.org"),
    )
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "HOST_MISMATCH"
    assert err["field"] == "share_host"
    assert "share.example.net" in err["message"]
    assert settings_repo.get_scalar(db, "share_host") == ""
    assert settings_repo.get_scalar(db, "setup_step") == 3


def test_branding_accepts_mismatch_when_confirmed(client, db):
    """Aufruf per IP vor dem DNS-Eintrag: mit Bestätigung erlaubt."""
    _start_wizard(client)
    r = client.post(
        "/api/v1/setup/branding",
        headers={"Host": "192.168.100.23:8000"},
        json=_branding(
            "share.example.net", "public.example.net", confirm_host_mismatch=True
        ),
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    assert settings_repo.get_scalar(db, "share_host") == "share.example.net"


def test_branding_ignores_port_and_case_of_request_host(client):
    _start_wizard(client)
    r = client.post(
        "/api/v1/setup/branding",
        headers={"Host": "Share.Example.Net:443"},
        json=_branding(" SHARE.example.net ", "public.example.net"),
    )
    assert r.status_code == 200, r.text


@pytest.mark.parametrize(
    "bad", ["https://share.example.net", "share.example.net/", "share.example.net:8000", "share beispiel"]
)
def test_branding_rejects_non_hostnames(other_client, bad):
    _start_wizard(other_client)
    r = other_client.post(
        "/api/v1/setup/branding", json=_branding(bad, "public.example.net")
    )
    assert r.status_code == 422
    assert r.json()["error"]["field"] == "share_host"


def test_completed_setup_under_own_host_serves_static(other_client):
    """Der eigentliche Fehler: nach dem Abschluss lädt /static wieder."""
    _start_wizard(other_client)
    branding_data = _wizard_branding_data(other_client.get("/setup").text)
    share = re.search(r'share_host: "([^"]*)"', branding_data).group(1)
    r = other_client.post(
        "/api/v1/setup/branding", json=_branding(share, "public.example.net")
    )
    assert r.status_code == 200, r.text
    other_client.post("/api/v1/setup/mail/skip")
    assert other_client.post("/api/v1/setup/finish").status_code == 200

    r = other_client.get("/static/css/homelab.css")
    assert r.status_code == 200


# --- Admin-Einstellungen -----------------------------------------------------


def test_admin_settings_ignore_empty_hosts(client, completed_setup, db):
    """Formular nicht geladen → leere Felder dürfen nichts überschreiben."""
    r = client.put(
        "/api/v1/admin/settings",
        json={"share_host": "", "pages_host": "  ", "app_name": "", "theme_color": "#0d6efd"},
    )
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get_scalar(db, "share_host") == "share.example.org"
    assert settings_repo.get_scalar(db, "pages_host") == "pages.example.org"
    assert settings_repo.get_scalar(db, "app_name") == "HTMLShare"
    assert client.get("/static/css/homelab.css").status_code == 200


def test_admin_settings_reject_share_host_change_to_foreign_host(client, completed_setup, db):
    r = client.put("/api/v1/admin/settings", json={"share_host": "share.example.net"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "HOST_MISMATCH"
    db.expire_all()
    assert settings_repo.get_scalar(db, "share_host") == "share.example.org"


def test_admin_settings_accept_confirmed_share_host_change(client, completed_setup, db):
    r = client.put(
        "/api/v1/admin/settings",
        json={"share_host": "share.example.net", "confirm_host_mismatch": True},
    )
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get_scalar(db, "share_host") == "share.example.net"
    assert settings_repo.get_scalar(db, "confirm_host_mismatch") is None


def test_admin_settings_unchanged_share_host_saves_from_other_host(client, completed_setup, db):
    """Per IP aufgerufen: App-Name ändern, ohne die Subdomain anzufassen."""
    r = client.put(
        "/api/v1/admin/settings",
        headers={"Host": "192.168.100.23:8000"},
        json={
            "share_host": "share.example.org",
            "pages_host": "pages.example.org",
            "app_name": "Schul-Share",
        },
    )
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get_scalar(db, "app_name") == "Schul-Share"


def test_admin_settings_reject_invalid_pages_host(client, completed_setup):
    r = client.put("/api/v1/admin/settings", json={"pages_host": "https://pages.example.org/"})
    assert r.status_code == 422
    assert r.json()["error"]["field"] == "pages_host"
