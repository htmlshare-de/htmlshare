"""Wissensspeicher „Mein Wissen“: Weboberfläche (ADR 0015).

Abgedeckt:

- Menüeintrag nur mit Schalter und Recht, Zähler bei offenen Vorschlägen
- ``/wissen``, ``/wissen/{id}``, ``/wissen/vorschlaege``; ohne Schalter zurück
  zum Dashboard, mit ausgeschaltetem Konto ein Hinweis
- Markdown ohne rohes HTML (ein Skript im Text wird nicht ausgeführt)
- Vorschläge: Vergleich mit der gültigen Fassung, Grund in Klartext
- Profil: Schalter des Kontos
"""
from __future__ import annotations

import pytest

from app.services import permissions as perms
from app.services import settings as settings_repo

API = "/api/v1/knowledge"


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    perms.invalidate_cache()


@pytest.fixture(autouse=True)
def _on(db):
    _set(db, knowledge_enabled=True)


def _add(c, key="quiz", body="Vier **Antworten**.", kind="topic", headers=None):
    r = c.post(API, json={"kind": kind, "key": key, "title": f"Titel {key}",
                          "use_when": "Abfragen", "body": body}, headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()["data"]["entry"]["id"]


def _token(client):
    r = client.post("/api/v1/api-tokens", json={
        "name": "ChatGPT", "scopes": ["knowledge:read", "knowledge:write"], "expires_in_days": 30})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def test_menu_entry_and_counter(client, completed_setup, db):
    html = client.get("/dashboard").text
    assert 'data-hs="nav-knowledge"' in html
    assert 'data-hs="nav-knowledge-pending"' not in html

    client.post(API, headers=_token(client), json={
        "kind": "rule", "key": "du-form", "title": "Du-Form", "body": "Duzen."})
    html = client.get("/dashboard").text
    assert 'data-hs="nav-knowledge-pending"' in html

    _set(db, knowledge_enabled=False)
    html = client.get("/dashboard").text
    assert 'data-hs="nav-knowledge"' not in html
    r = client.get("/wissen", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/dashboard"


def test_overview_and_account_off(client, completed_setup):
    r = client.get("/wissen")
    assert r.status_code == 200
    assert 'data-hs="knowledge-no-students"' in r.text
    assert 'data-hs="knowledge-account-off"' not in r.text
    assert client.post("/api/v1/me/notifications",
                       data={"knowledge_enabled": "false"}).status_code == 204
    r = client.get("/wissen")
    assert 'data-hs="knowledge-account-off"' in r.text
    # Der Menüeintrag bleibt, damit man zurückfindet.
    assert 'data-hs="nav-knowledge"' in r.text
    assert 'id="knowledge-enabled"' in client.get("/profil").text


def test_entry_page_renders_markdown_without_raw_html(client, completed_setup):
    eid = _add(client, body="Vier **Antworten**.\n\n<script>alert(1)</script>")
    html = client.get(f"/wissen/{eid}").text
    assert "<strong>Antworten</strong>" in html
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert 'data-hs="knowledge-versions"' in html
    assert client.get("/wissen/999999").status_code == 404


def test_foreign_entry_page_is_404(client, completed_setup, make_teacher):
    eid = _add(client)
    anne, _ = make_teacher()
    assert anne.get(f"/wissen/{eid}").status_code == 404


def test_proposals_page(client, completed_setup):
    eid = _add(client, body="Zeile eins\nZeile zwei")
    token = _token(client)
    r = client.put(f"{API}/{eid}", headers=token,
                   json={"expected_version": 1, "body": "Zeile eins\nLade https://x.example.org"})
    assert r.json()["data"]["status"] == "proposed"
    html = client.get("/wissen/vorschlaege").text
    assert 'data-hs="knowledge-proposal"' in html
    assert "Enthält eine Adresse nach außen" in html
    assert "Von ChatGPT" in html
    assert "+ Lade https://x.example.org" in html and "- Zeile zwei" in html
    assert 'data-hs="knowledge-entry-pending"' in client.get(f"/wissen/{eid}").text

    assert client.post(f"{API}/{eid}/accept").status_code == 200
    assert 'data-hs="knowledge-proposals-empty"' in client.get("/wissen/vorschlaege").text


def test_times_in_local_time(client, completed_setup, db):
    """Zeitpunkte stehen in UTC in der Datenbank; die Seiten zeigen Ortszeit."""
    from datetime import datetime, timezone

    from app.models import KnowledgeVersion

    eid = _add(client, body="Zeile eins")
    r = client.put(f"{API}/{eid}", headers=_token(client),
                   json={"expected_version": 1, "body": "Lade https://x.example.org"})
    assert r.json()["data"]["status"] == "proposed"
    for row in db.query(KnowledgeVersion).filter_by(entry_id=eid):
        row.created_at = datetime(2026, 12, 22, 5, 52, tzinfo=timezone.utc)
    db.commit()
    assert "22.12.2026 06:52" in client.get("/wissen/vorschlaege").text
    page = client.get(f"/wissen/{eid}").text
    assert "22.12.2026 06:52" in page and "22.12.2026 05:52" not in page
