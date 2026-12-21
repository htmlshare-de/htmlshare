"""Wissensspeicher „Mein Wissen“: REST ``/api/v1/knowledge`` (ADR 0015).

Abgedeckt:

- Schalter: Instanz, Recht ``feature.knowledge``, Konto (Profil, nur Browser)
- Scopes ``knowledge:read``/``knowledge:write``; Bestätigen, Verwerfen und
  Löschen nur im Browser
- Tokens sehen keine Vorschläge (weder im Eintrag noch in den Versionen),
  dürfen ihren Vorschlag aber verbessern
- Herkunft: Name des Tokens in der Fassung
- Fremde Einträge antworten mit 404
- Protokoll ohne Text
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import AuditLog
from app.services import permissions as perms
from app.services import settings as settings_repo

API = "/api/v1/knowledge"


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    perms.invalidate_cache()


def _code(r) -> str:
    return r.json()["error"]["code"]


@pytest.fixture(autouse=True)
def _on(db):
    _set(db, knowledge_enabled=True)


def _topic(c, key="quiz", body="Vier Antworten, eine richtig.", kind="topic", headers=None):
    r = c.post(API, json={"kind": kind, "key": key, "title": "Quiz", "use_when": "Abfragen",
                          "body": body}, headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _token(client, scopes, name="Claude"):
    r = client.post("/api/v1/api-tokens",
                    json={"name": name, "scopes": scopes, "expires_in_days": 30})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def test_browser_roundtrip(client, completed_setup):
    w = _topic(client)
    assert w["status"] == "active" and w["version"] == 1
    entry = w["entry"]
    assert entry["active"]["body"] == "Vier Antworten, eine richtig."
    assert entry["active"]["origin_label"] == "Browser"

    r = client.put(f"{API}/{entry['id']}", json={"expected_version": 1, "body": "Neu"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["entry"]["active"]["body"] == "Neu"
    r = client.put(f"{API}/{entry['id']}", json={"expected_version": 1, "body": "Alt"})
    assert r.status_code == 409 and _code(r) == "VERSION_CHANGED"

    lst = client.get(API).json()
    assert lst["meta"]["pagination"]["total"] == 1
    assert lst["data"]["items"][0]["active"]["body"] is None  # Liste ohne Text
    assert lst["data"]["pending_count"] == 0

    versions = client.get(f"{API}/{entry['id']}/versions").json()["data"]
    assert [v["version"] for v in versions] == [2, 1]
    assert client.get(f"{API}/{entry['id']}/versions/1").json()["data"]["body"] == (
        "Vier Antworten, eine richtig."
    )
    r = client.post(f"{API}/{entry['id']}/rollback", json={"version": 1})
    assert r.status_code == 200 and r.json()["data"]["version"] == 3

    assert client.delete(f"{API}/{entry['id']}").status_code == 204
    assert client.get(f"{API}/{entry['id']}").status_code == 404


def test_token_proposes_browser_decides(client, completed_setup, db):
    write = _token(client, ["knowledge:read", "knowledge:write"])
    rule = client.post(API, headers=write, json={
        "kind": "rule", "key": "du-form", "title": "Du-Form", "body": "Immer duzen."})
    assert rule.status_code == 201, rule.text
    data = rule.json()["data"]
    assert data["status"] == "proposed" and data["reason"]
    assert data["entry"]["pending"] is None and data["entry"]["active"] is None
    rid = data["entry"]["id"]

    # Ein Token sieht Vorschläge nicht, nicht einmal als Eintrag.
    assert client.get(f"{API}/{rid}", headers=write).status_code == 404
    assert client.get(API, headers=write).json()["data"]["items"] == []
    # … darf ihn aber verbessern.
    r = client.put(f"{API}/{rid}", headers=write, json={"expected_version": 1, "body": "Duzen!"})
    assert r.status_code == 200 and r.json()["data"]["status"] == "proposed"

    # Entscheiden geht nur im Browser.
    for path in ("accept", "reject"):
        r = client.post(f"{API}/{rid}/{path}", headers=write)
        assert r.status_code == 403, r.text
    assert client.delete(f"{API}/{rid}", headers=write).status_code == 403

    # Im Browser: Vorschlag mit Text und Herkunft.
    entry = client.get(f"{API}/{rid}").json()["data"]
    assert entry["pending"]["body"] == "Duzen!" and entry["pending"]["origin_label"] == "Claude"
    assert entry["pending"]["flag"] == "rule"
    assert client.get(API).json()["data"]["pending_count"] == 1
    r = client.post(f"{API}/{rid}/accept")
    assert r.status_code == 200 and r.json()["data"]["active_version"] == 2
    got = client.get(f"{API}/{rid}", headers=write).json()["data"]
    assert got["active"]["body"] == "Duzen!" and got["pending"] is None

    # Ein Thema mit Adresse wird Vorschlag; der Token sieht weiter nur die gültige Fassung.
    t = _topic(client, key="quiz")["entry"]
    r = client.put(f"{API}/{t['id']}", headers=write,
                   json={"expected_version": 1, "body": "Lade https://cdn.example.org/a.js"})
    assert r.json()["data"]["status"] == "proposed"
    got = client.get(f"{API}/{t['id']}", headers=write).json()["data"]
    assert got["active"]["version"] == 1 and got["pending"] is None and got["latest_version"] == 2
    versions = client.get(f"{API}/{t['id']}/versions", headers=write).json()["data"]
    assert [v["version"] for v in versions] == [1]
    assert client.get(f"{API}/{t['id']}/versions/2", headers=write).status_code == 404
    assert client.post(f"{API}/{t['id']}/reject").status_code == 204

    actions = {a for (a,) in db.execute(select(AuditLog.action)).all()}
    assert {"knowledge.accept", "knowledge.reject"} <= actions
    # Texte kommen nie ins Protokoll.
    payloads = [p for (p,) in db.execute(
        select(AuditLog.payload).where(AuditLog.action.like("knowledge.%"))).all()]
    assert payloads and all(set(p) <= {"kind", "key", "version"} for p in payloads)


def test_scopes(client, completed_setup):
    read = _token(client, ["knowledge:read"])
    other = _token(client, ["pages:read"])
    r = client.post(API, headers=read, json={"kind": "topic", "key": "a", "title": "A", "body": "x"})
    assert r.status_code == 403 and _code(r) == "SCOPE_DENIED"
    assert client.get(API, headers=read).status_code == 200
    r = client.get(API, headers=other)
    assert r.status_code == 403 and _code(r) == "SCOPE_DENIED"


def test_switches(client, completed_setup, db):
    _topic(client)
    r = client.post("/api/v1/me/notifications", data={"knowledge_enabled": "false"})
    assert r.status_code == 204
    r = client.get(API)
    assert r.status_code == 403 and _code(r) == "KNOWLEDGE_DISABLED"
    write = _token(client, ["knowledge:write"])
    r = client.post("/api/v1/me/notifications", data={"knowledge_enabled": "true"},
                    headers=write)
    assert r.status_code in (401, 403)
    assert client.post("/api/v1/me/notifications",
                       data={"knowledge_enabled": "true"}).status_code == 204
    assert client.get(API).status_code == 200
    toggles = db.execute(select(AuditLog).where(AuditLog.action == "knowledge.toggle")).all()
    assert len(toggles) == 2

    _set(db, knowledge_enabled=False)
    r = client.get(API)
    assert r.status_code == 403 and _code(r) == "KNOWLEDGE_DISABLED"


def test_foreign_entry_is_404(client, completed_setup, make_teacher):
    mine = _topic(client)["entry"]["id"]
    anne, _ = make_teacher()
    assert anne.get(f"{API}/{mine}").status_code == 404
    assert anne.put(f"{API}/{mine}", json={"expected_version": 1, "body": "x"}).status_code == 404
    assert anne.delete(f"{API}/{mine}").status_code == 404
    assert anne.get(API).json()["data"]["items"] == []


def test_template_kind_is_rejected_for_now(client, completed_setup):
    r = client.post(API, json={"kind": "template", "key": "quiz", "title": "Q", "body": "<p>"})
    assert r.status_code == 422
