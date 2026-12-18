"""Setup-Wizard-Tests."""
from __future__ import annotations


def test_wizard_happy_path(client):
    """Komplett-Durchlauf legt Admin, Branding, Setup-Flag korrekt an."""
    assert client.get("/api/v1/setup/status").json()["data"]["current_step"] == 1

    r = client.post("/api/v1/setup/welcome")
    assert r.status_code == 200
    assert r.json()["data"]["current_step"] == 2

    r = client.post(
        "/api/v1/setup/admin",
        json={
            "first_name": "Alex",
            "last_name": "Muster",
            "email": "alex@example.com",
            "password": "super-secret-pw",
        },
    )
    assert r.status_code == 200
    assert r.json()["data"]["has_admin"] is True
    # Auto-Login nach Step 2 (Entscheidung vom 2026-05-16)
    assert "session" in r.cookies

    r = client.post(
        "/api/v1/setup/branding",
        json={
            "share_host": "share.example.org",
            "pages_host": "pages.example.org",
            "app_name": "HTMLShare",
            "theme_color": "#0d6efd",
        },
    )
    assert r.status_code == 200
    assert r.json()["data"]["has_branding"] is True

    client.post("/api/v1/setup/mail/skip")
    r = client.post("/api/v1/setup/finish")
    assert r.status_code == 200
    assert r.json()["data"]["setup_complete"] is True


def test_wizard_rejects_second_admin(client):
    """Schritt 2 ist nur einmal benutzbar."""
    client.post("/api/v1/setup/welcome")
    r1 = client.post(
        "/api/v1/setup/admin",
        json={
            "first_name": "Alex",
            "last_name": "Muster",
            "email": "alex@example.com",
            "password": "super-secret-pw",
        },
    )
    assert r1.status_code == 200

    r2 = client.post(
        "/api/v1/setup/admin",
        json={
            "first_name": "Anne",
            "last_name": "Beispiel",
            "email": "anne@example.com",
            "password": "another-secret-pw",
        },
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "ADMIN_ALREADY_EXISTS"


def test_wizard_blocks_after_completion(client, completed_setup):
    """Nach finish darf der Wizard keine weiteren Schritte annehmen."""
    r = client.post("/api/v1/setup/welcome")
    assert r.status_code == 410
    assert r.json()["error"]["code"] == "SETUP_COMPLETED"


def test_wizard_finish_requires_admin_and_branding(client):
    """Step 6 verweigert ohne komplette Konfiguration."""
    client.post("/api/v1/setup/welcome")
    r = client.post("/api/v1/setup/finish")
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "WIZARD_INCOMPLETE"
