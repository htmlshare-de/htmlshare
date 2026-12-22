"""Mein Wissen: Wissensblöcke einfügen und Markdown-Export (ADR 0015, K9, §9.9)."""
from __future__ import annotations

import io
import zipfile

import pytest

from app.services import knowledge as knowledge_service
from app.services import permissions as perms
from app.services import settings as settings_repo

API = "/api/v1/knowledge"

BLOCKS = """Hier ist, was ich gelernt habe:

```htmlshare-wissen
art: thema
schluessel: vokabelabfrage
titel: Vokabelabfrage
wann: Seiten zum Üben von Vokabeln
---
Karten umdrehbar, falsche Antworten am Ende wiederholen.
```

```htmlshare-wissen
art: hausregel
schluessel: du-form
titel: Duzen
---
- Sprich die Klasse mit du an.
```

```htmlshare-wissen
art: vorlage
schluessel: quiz
titel: Quiz
---
<html>
```
"""


@pytest.fixture(autouse=True)
def _on(db):
    settings_repo.set_value(db, "knowledge_enabled", True)
    db.commit()
    perms.invalidate_cache()


def test_parse_blocks():
    blocks = knowledge_service.parse_blocks(BLOCKS)
    assert [(b.kind, b.key, b.error is None) for b in blocks] == [
        ("topic", "vokabelabfrage", True), ("rule", "du-form", True), (None, None, False)]
    assert blocks[0].use_when == "Seiten zum Üben von Vokabeln"
    assert blocks[0].body == "Karten umdrehbar, falsche Antworten am Ende wiederholen."
    assert blocks[1].body == "- Sprich die Klasse mit du an."
    assert "hausregel oder thema" in blocks[2].error


def test_preview_then_save(client, completed_setup, db):
    r = client.post(f"{API}/import-block", json={"text": BLOCKS})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["dry_run"] is True and data["saved"] == 0
    assert [b["action"] for b in data["blocks"]] == ["new", "new", "error"]
    assert client.get(API).json()["data"]["items"] == []

    r = client.post(f"{API}/import-block", json={"text": BLOCKS, "dry_run": False})
    data = r.json()["data"]
    assert data["saved"] == 2 and [b["status"] for b in data["blocks"]] == ["active", "active", None]
    items = {i["key"]: i for i in client.get(API).json()["data"]["items"]}
    assert items["vokabelabfrage"]["active"]["origin_label"] == "Wissensblock"

    # Gleicher Schlüssel: neue Version statt Fehler.
    again = BLOCKS.replace("Karten umdrehbar", "Karten mit Bild")
    data = client.post(f"{API}/import-block", json={"text": again}).json()["data"]
    assert data["blocks"][0]["action"] == "update"
    client.post(f"{API}/import-block", json={"text": again, "dry_run": False})
    entry = client.get(f"{API}/{items['vokabelabfrage']['id']}").json()["data"]
    assert entry["active_version"] == 2 and "Karten mit Bild" in entry["active"]["body"]

    # Adresse im Text → Vorschlag, wie überall.
    link = BLOCKS.replace("Karten umdrehbar", "Siehe https://example.org")
    data = client.post(f"{API}/import-block", json={"text": link, "dry_run": False}).json()["data"]
    assert data["blocks"][0]["status"] == "proposed"


def test_import_rejects_garbage_and_tokens(client, completed_setup):
    r = client.post(f"{API}/import-block", json={"text": "kein Block"})
    assert r.status_code == 422
    r = client.post("/api/v1/api-tokens", json={"name": "KI", "scopes": ["knowledge:write"],
                                                "expires_in_days": 30})
    token = r.json()["data"]["token"]
    r = client.post(f"{API}/import-block", json={"text": BLOCKS},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def test_markdown_export(client, completed_setup, db):
    client.post(f"{API}/import-block", json={"text": BLOCKS, "dry_run": False})
    client.post(API, json={"kind": "template", "key": "quiz", "title": "Quiz-Vorlage",
                           "html": "<!doctype html><p>Quiz</p>"})
    r = client.get(f"{API}/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    zf = zipfile.ZipFile(io.BytesIO(r.content))
    names = set(zf.namelist())
    assert names == {"LIESMICH.md", "themen/vokabelabfrage.md", "hausregeln/du-form.md",
                     "vorlagen/quiz.html", "vorlagen/quiz.md"}
    topic = zf.read("themen/vokabelabfrage.md").decode()
    assert topic.startswith("---\nart: \"thema\"\n") and "titel: \"Vokabelabfrage\"" in topic
    assert "Karten umdrehbar" in topic and "herkunft: \"Wissensblock\"" in topic
    assert zf.read("vorlagen/quiz.html").decode() == "<!doctype html><p>Quiz</p>"

    # Auch bei abgeschaltetem Konto geht der Export (Daten mitnehmen).
    client.post("/api/v1/me/notifications", data={"knowledge_enabled": "false"})
    assert client.get(f"{API}/export").status_code == 200
    assert client.get(API).status_code == 403


def test_import_page(client, completed_setup):
    html = client.get("/wissen/einfuegen").text
    assert 'data-hs="knowledge-import"' in html
    assert 'data-hs="knowledge-import-link"' in client.get("/wissen").text
