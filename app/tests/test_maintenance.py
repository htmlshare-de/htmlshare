"""Tests für das Wartungs-Feature (Banner + Mail-Broadcast).

Mail-Versand selbst ist nicht abgedeckt (kein SMTP-Server im CI). Wir testen
die Vorschau (rein lesend, kein Versand) und die Banner-Logik vollständig.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import AuditLog


def _login_and_accept(client: TestClient, email: str, password: str) -> None:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    r = client.get("/api/v1/me/terms")
    assert r.status_code == 200
    version = r.json()["data"]["version"]
    r = client.post("/api/v1/me/accept-terms", json={"version": version})
    assert r.status_code == 204


def test_banner_save_and_activation(client: TestClient, completed_setup: dict, db: Session):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])

    now = datetime.now(timezone.utc)
    body = {
        "text": "Wartung am Mittwoch 18:00–18:30",
        "start_at": (now - timedelta(minutes=10)).isoformat(),
        "end_at": (now + timedelta(hours=1)).isoformat(),
    }
    r = client.put("/api/v1/admin/maintenance/banner", json=body)
    assert r.status_code == 204, r.text

    r = client.get("/api/v1/admin/maintenance/banner")
    data = r.json()["data"]
    assert data["text"] == body["text"]
    assert data["active_now"] is True

    rows = db.query(AuditLog).filter_by(action="maintenance.banner_updated").all()
    assert len(rows) >= 1


def test_banner_auto_hide_when_window_passed(
    client: TestClient, completed_setup: dict
):
    """End-Zeit in der Vergangenheit → active_now=False."""
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])

    now = datetime.now(timezone.utc)
    body = {
        "text": "Alter Wartungstext",
        "start_at": (now - timedelta(days=2)).isoformat(),
        "end_at": (now - timedelta(days=1)).isoformat(),
    }
    r = client.put("/api/v1/admin/maintenance/banner", json=body)
    assert r.status_code == 204

    r = client.get("/api/v1/admin/maintenance/banner")
    assert r.json()["data"]["active_now"] is False


def test_banner_clear_with_empty_text(
    client: TestClient, completed_setup: dict, db: Session
):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])

    r = client.put(
        "/api/v1/admin/maintenance/banner",
        json={"text": "", "start_at": None, "end_at": None},
    )
    assert r.status_code == 204

    r = client.get("/api/v1/admin/maintenance/banner")
    assert r.json()["data"]["text"] == ""
    assert r.json()["data"]["active_now"] is False

    rows = db.query(AuditLog).filter_by(action="maintenance.banner_cleared").all()
    assert len(rows) >= 1


def test_banner_rejects_start_after_end(client: TestClient, completed_setup: dict):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    now = datetime.now(timezone.utc)
    r = client.put(
        "/api/v1/admin/maintenance/banner",
        json={
            "text": "Quatsch-Fenster",
            "start_at": (now + timedelta(hours=2)).isoformat(),
            "end_at": now.isoformat(),
        },
    )
    assert r.status_code == 422


def test_broadcast_preview_renders_and_counts(
    client: TestClient, completed_setup: dict
):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    now = datetime.now(timezone.utc)
    r = client.post(
        "/api/v1/admin/maintenance/broadcast/preview",
        json={
            "subject": "Wartungs-Update",
            "window_start": now.isoformat(),
            "window_end": (now + timedelta(hours=1)).isoformat(),
            "note": "Bitte achtet auf Fehler nach dem Update.",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert "Wartungs-Update" in data["subject"]
    assert "<h2" in data["html"]
    assert "Wartung" in data["text"]
    # Der Admin selbst zählt als aktiver User → recipient_count >= 1
    assert data["recipient_count"] >= 1


def test_broadcast_send_returns_accepted_and_audits(
    client: TestClient, completed_setup: dict, db: Session
):
    """Versand wird angenommen, auch wenn SMTP nicht konfiguriert ist —
    der Background-Task verbucht das später als 'failed'."""
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    now = datetime.now(timezone.utc)
    r = client.post(
        "/api/v1/admin/maintenance/broadcast/send",
        json={
            "subject": "Wartung",
            "window_start": now.isoformat(),
            "window_end": (now + timedelta(hours=1)).isoformat(),
            "note": None,
        },
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["accepted"] is True
    assert r.json()["data"]["recipient_count"] >= 1


def test_status_endpoint_is_safe_when_nothing_sent_yet(
    client: TestClient, completed_setup: dict
):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    r = client.get("/api/v1/admin/maintenance/broadcast/status")
    assert r.status_code == 200
    assert r.json()["data"]["last"] is None


def test_changelog_preview_renders_lines_as_bullets(
    client: TestClient, completed_setup: dict
):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    r = client.post(
        "/api/v1/admin/maintenance/changelog/preview",
        json={
            "subject": "Neue Funktionen",
            "body": "Kacheln einzeln updatebar\nZIP-Import mit Ordnern\nMobiles Scrollen verbessert",
        },
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert "Neue Funktionen" in data["subject"]
    # Jede Zeile wird zum Listenpunkt
    assert data["html"].count("<li") == 3
    assert "Kacheln einzeln updatebar" in data["html"]
    assert "- ZIP-Import mit Ordnern" in data["text"]
    assert data["recipient_count"] >= 1


def test_changelog_send_returns_accepted_and_audits(
    client: TestClient, completed_setup: dict, db: Session
):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    r = client.post(
        "/api/v1/admin/maintenance/changelog/send",
        json={"subject": "Update-Info", "body": "Eine neue Funktion ist da."},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["accepted"] is True
    assert r.json()["data"]["recipient_count"] >= 1

    # Der Background-Task läuft im TestClient synchron nach der Antwort.
    # Ohne SMTP schlägt der Versand fehl — Audit und Status entstehen trotzdem,
    # und zwar unter eigenem Präfix/Key (nicht als Wartungs-Broadcast).
    actions = {a.action for a in db.query(AuditLog).all()}
    assert {"changelog.broadcast_started", "changelog.broadcast_finished"} <= actions
    assert not {a for a in actions if a.startswith("maintenance.broadcast")}
    last = client.get("/api/v1/admin/maintenance/changelog/status").json()["data"]["last"]
    assert last["subject"] == "Update-Info" and last["sent_count"] == 0
    assert client.get("/api/v1/admin/maintenance/broadcast/status").json()["data"]["last"] is None


def test_broadcast_recipients_include_iserv_accounts_without_password(
    client: TestClient, completed_setup: dict, db: Session
):
    """Per IServ angelegte Konten haben kein Passwort, sind aber aktiv."""
    from app.models import User

    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    db.add_all([
        User(email="iserv@example.com", first_name="Ina", last_name="IServ",
             role="teacher", is_active=True, iserv_uuid="uuid-1"),
        User(email="pending@example.com", first_name="Pia", last_name="Pending",
             role="teacher", is_active=True),
    ])
    db.commit()
    r = client.post(
        "/api/v1/admin/maintenance/changelog/preview",
        json={"subject": "Neue Funktionen", "body": "Eine Zeile"},
    )
    # Admin + IServ-Konto; die noch nicht eingelöste Einladung zählt nicht.
    assert r.json()["data"]["recipient_count"] == 2


def test_changelog_rejects_too_short_body(client: TestClient, completed_setup: dict):
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    r = client.post(
        "/api/v1/admin/maintenance/changelog/preview",
        json={"subject": "Neue Funktionen", "body": "x"},
    )
    assert r.status_code == 422


def test_changelog_status_is_independent_from_maintenance(
    client: TestClient, completed_setup: dict
):
    """Changelog-Status hat einen eigenen Settings-Key."""
    _login_and_accept(client, completed_setup["email"], completed_setup["password"])
    r = client.get("/api/v1/admin/maintenance/changelog/status")
    assert r.status_code == 200
    assert r.json()["data"]["last"] is None
