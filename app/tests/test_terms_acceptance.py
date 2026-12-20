"""Tests für die ToS-Re-Acceptance-Funktion.

Deckt ab:
- Lazy-Seed der Default-Bedingungen beim ersten Aufruf
- Versionierung: Hash-basiert, Trivial-Korrektur, Versionsbump
- Acceptance-Flow inkl. Stale-Version-Race-Schutz
- Reject-Flow löscht Session sofort
- Enforcement-Middleware blockt Mutations, GETs gehen durch
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models import AuditLog, User
from app.services import legal


@pytest.fixture(autouse=True)
def _enable_terms_enforcement(monkeypatch):
    """Globaler Test-Bypass deaktiviert die Middleware (siehe conftest);
    für dieses Test-File brauchen wir das echte Verhalten."""
    monkeypatch.delenv("DISABLE_TERMS_ENFORCEMENT", raising=False)


def _login(client: TestClient, email: str, password: str) -> None:
    r = client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert r.status_code == 200, r.text


def _accept_admin_terms(client: TestClient) -> None:
    """Helper: aktuelle Bedingungen abrufen und sofort akzeptieren."""
    r = client.get("/api/v1/me/terms")
    assert r.status_code == 200, r.text
    version = r.json()["data"]["version"]
    r = client.post("/api/v1/me/accept-terms", json={"version": version})
    assert r.status_code == 204, r.text


def test_lazy_seed_creates_default_terms(client: TestClient, completed_setup: dict, db: Session):
    """Erstes /me/terms-Lesen seedet den Default in app_settings."""
    _login(client, completed_setup["email"], completed_setup["password"])
    r = client.get("/api/v1/me/terms")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["version"].startswith("v-")
    assert "Nutzungsbedingungen" in data["text"]
    # Frischer Admin hat noch nicht zugestimmt → modal-pflichtig.
    assert data["needs_acceptance"] is True


def test_accept_flow_marks_user_and_writes_audit(
    client: TestClient, completed_setup: dict, db: Session
):
    _login(client, completed_setup["email"], completed_setup["password"])
    r = client.get("/api/v1/me/terms")
    version = r.json()["data"]["version"]

    r = client.post("/api/v1/me/accept-terms", json={"version": version})
    assert r.status_code == 204

    # User-Spalten gesetzt
    user = db.query(User).filter_by(email=completed_setup["email"]).one()
    assert user.terms_accepted_version == version
    assert user.terms_accepted_at is not None

    # Erneut abfragen — needs_acceptance ist False
    r = client.get("/api/v1/me/terms")
    assert r.json()["data"]["needs_acceptance"] is False

    # Audit-Log enthält terms.accepted
    rows = db.query(AuditLog).filter_by(action="terms.accepted").all()
    assert len(rows) >= 1
    assert rows[-1].payload["version"] == version


def test_stale_version_rejects_accept(
    client: TestClient, completed_setup: dict, db: Session
):
    """Wenn die Version sich zwischen Modal-Load und Accept ändert,
    muss der Server mit 409 STALE_TERMS_VERSION antworten."""
    _login(client, completed_setup["email"], completed_setup["password"])
    r = client.get("/api/v1/me/terms")
    assert r.status_code == 200

    r = client.post("/api/v1/me/accept-terms", json={"version": "v-deadbeef"})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "STALE_TERMS_VERSION"


def test_reject_invalidates_session(
    client: TestClient, completed_setup: dict, db: Session
):
    _login(client, completed_setup["email"], completed_setup["password"])
    r = client.get("/api/v1/me/terms")
    version = r.json()["data"]["version"]
    r = client.post("/api/v1/me/reject-terms", json={"version": version})
    assert r.status_code == 204
    # Session-Cookie ist gelöscht — nächster /me ist 401.
    r = client.get("/api/v1/me")
    assert r.status_code == 401

    rows = db.query(AuditLog).filter_by(action="terms.rejected").all()
    assert len(rows) >= 1


def test_compute_version_is_deterministic_and_short():
    a = legal.compute_version("Hallo Welt")
    b = legal.compute_version("Hallo Welt")
    assert a == b
    assert a.startswith("v-")
    assert len(a) == 10  # 'v-' + 8 Hex


def test_compute_version_changes_with_text():
    a = legal.compute_version("Version A")
    b = legal.compute_version("Version B")
    assert a != b


def test_default_has_foreign_scripts_section_and_clean_numbering():
    """§ 4 „Fremde Skripte“ (ADR 0005), Paragraphen lückenlos 1–10."""
    import re

    text = legal.DEFAULT_TERMS_TEXT
    assert "§ 4 Fremde Skripte" in text
    assert "Datenschutz-Checks" in text
    numbers = [int(n) for n in re.findall(r"^§ (\d+) ", text, re.M)]
    assert numbers == list(range(1, 11))
    # Die aktuelle Vorlage darf nie als „frühere“ gelten, sonst Endlosschleife.
    assert legal.compute_version(text) not in legal.PREVIOUS_DEFAULT_VERSIONS


def test_default_makes_user_responsible_for_all_rights():
    """§ 2: Die Lehrkraft verantwortet die Einhaltung aller Rechte, auch bei
    fremdem Material wie offline vorgehaltenen YouTube-Videos."""
    text = " ".join(legal.DEFAULT_TERMS_TEXT.split())
    section = text.split("§ 2 ", 1)[1].split("§ 3 ", 1)[0]
    assert "dass bei deinen Inhalten alle Rechte eingehalten werden" in section
    assert "Urheber-, Nutzungs- und Lizenzrechte" in section
    assert "YouTube-Video, das du offline vorhältst" in section
    # Die Fassung bis v0.43.0 wird auf unveränderten Instanzen ersetzt.
    assert "v-3d23eec3" in legal.PREVIOUS_DEFAULT_VERSIONS


def _store_terms(db: Session, text: str) -> None:
    from app.services import settings as settings_repo

    settings_repo.set_value(db, "terms_text", text)
    settings_repo.set_value(db, "terms_version", legal.compute_version(text))
    db.commit()


def test_unchanged_previous_default_is_replaced(db: Session, monkeypatch):
    old = "Nutzungsbedingungen (alte Vorlage)"
    monkeypatch.setattr(
        legal, "PREVIOUS_DEFAULT_VERSIONS", frozenset({legal.compute_version(old)})
    )
    _store_terms(db, old)
    state = legal.get_current_terms(db)
    db.commit()
    assert state.text == legal.DEFAULT_TERMS_TEXT
    assert state.version == legal.compute_version(legal.DEFAULT_TERMS_TEXT)
    # Gespeichert, nicht nur geliefert
    again = legal.get_current_terms(db)
    assert again.text == legal.DEFAULT_TERMS_TEXT


def test_customized_terms_are_kept(db: Session, monkeypatch):
    old = "Nutzungsbedingungen (alte Vorlage)"
    monkeypatch.setattr(
        legal, "PREVIOUS_DEFAULT_VERSIONS", frozenset({legal.compute_version(old)})
    )
    custom = old + "\n§ 11 Hausordnung der Schule"
    _store_terms(db, custom)
    state = legal.get_current_terms(db)
    assert state.text == custom
    assert state.version == legal.compute_version(custom)


def test_trivial_update_keeps_version(
    client: TestClient, completed_setup: dict, db: Session
):
    """Änderung mit ``trivial=True`` bumpt die Version NICHT."""
    _login(client, completed_setup["email"], completed_setup["password"])
    # Erst aktuelle Version holen
    r = client.get("/api/v1/admin/legal/terms")
    assert r.status_code == 200
    state = r.json()["data"]
    old_version = state["version"]
    new_text = state["text"] + "\n(Tippfehler behoben)"

    r = client.put(
        "/api/v1/admin/legal/terms",
        json={"text": new_text, "interval_days": state["interval_days"], "trivial": True},
    )
    assert r.status_code == 204

    r = client.get("/api/v1/admin/legal/terms")
    new_state = r.json()["data"]
    assert new_state["version"] == old_version
    assert new_state["text"] == new_text

    rows = db.query(AuditLog).filter_by(action="terms.updated_trivial").all()
    assert len(rows) >= 1


def test_non_trivial_update_bumps_version_and_forces_reaccept(
    client: TestClient, completed_setup: dict, db: Session
):
    _login(client, completed_setup["email"], completed_setup["password"])
    _accept_admin_terms(client)

    # Aktuelle Version holen, dann mit substantielle Text-Änderung speichern.
    r = client.get("/api/v1/admin/legal/terms")
    state = r.json()["data"]
    old_version = state["version"]
    new_text = state["text"] + "\n\n§ 10 Neue Klausel\nIrgendetwas Substantielles."

    r = client.put(
        "/api/v1/admin/legal/terms",
        json={"text": new_text, "interval_days": state["interval_days"], "trivial": False},
    )
    assert r.status_code == 204

    r = client.get("/api/v1/admin/legal/terms")
    new_state = r.json()["data"]
    assert new_state["version"] != old_version

    # Der Admin selbst muss jetzt neu zustimmen — auch er.
    r = client.get("/api/v1/me/terms")
    assert r.json()["data"]["needs_acceptance"] is True

    rows = db.query(AuditLog).filter_by(action="terms.updated").all()
    assert len(rows) >= 1
    assert rows[-1].payload["old_version"] == old_version
    assert rows[-1].payload["new_version"] == new_state["version"]


def test_enforcement_blocks_mutations_until_accepted(
    client: TestClient, completed_setup: dict
):
    """Admin ist eingeloggt, hat aber noch nicht zugestimmt → POST/PUT → 403."""
    _login(client, completed_setup["email"], completed_setup["password"])
    # Profil-Update ist eine schreibende Operation auf /api/v1/me
    r = client.put(
        "/api/v1/me",
        json={"first_name": "Test", "last_name": "Update"},
    )
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "TERMS_NOT_ACCEPTED"

    # Nach Zustimmung geht es durch.
    _accept_admin_terms(client)
    r = client.put(
        "/api/v1/me",
        json={"first_name": "Test", "last_name": "Update"},
    )
    assert r.status_code == 200


def test_enforcement_lets_get_requests_through(
    client: TestClient, completed_setup: dict
):
    """GETs müssen durchgehen, sonst kann das Modal nicht geladen werden."""
    _login(client, completed_setup["email"], completed_setup["password"])
    r = client.get("/api/v1/me")
    assert r.status_code == 200
    r = client.get("/api/v1/me/terms")
    assert r.status_code == 200


def test_interval_based_reacceptance(
    client: TestClient, completed_setup: dict, db: Session
):
    """Nach Intervall-Ablauf muss der User erneut zustimmen."""
    _login(client, completed_setup["email"], completed_setup["password"])
    _accept_admin_terms(client)

    # Intervall auf 1 Tag setzen und User-Acceptance auf vorgestern manipulieren.
    r = client.get("/api/v1/admin/legal/terms")
    state = r.json()["data"]
    r = client.put(
        "/api/v1/admin/legal/terms",
        json={"text": state["text"], "interval_days": 1, "trivial": True},
    )
    assert r.status_code == 204

    user = db.query(User).filter_by(email=completed_setup["email"]).one()
    user.terms_accepted_at = datetime.now(timezone.utc) - timedelta(days=2)
    db.commit()

    r = client.get("/api/v1/me/terms")
    assert r.json()["data"]["needs_acceptance"] is True
