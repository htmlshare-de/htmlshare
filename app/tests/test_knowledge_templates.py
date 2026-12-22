"""Mein Wissen: Vorlagen (ADR 0015, K2, K3, K4, L2).

Abgedeckt:

- Vorlage aus HTML und aus einer eigenen Seite: ohne Freigabe, ohne Ordner;
  das Original behält Inhalt, Freigaben und ``/p/``-Adresse
- Vorschlag einer Vorlage: Seitenversion oberhalb der aktiven, die Seite
  bleibt unverändert, bis die Lehrkraft bestätigt; Verwerfen löscht die
  Seitenversion; ein neuerer Vorschlag ersetzt den alten
- Nur den Titel ändern übernimmt kein vorgeschlagenes HTML
- Offener Vorschlag überlebt „Ältere Versionen aufräumen“ und das Kürzen
- Zurückholen, Papierkorb und Wiederherstellen
"""
from __future__ import annotations

import io

import pytest
from sqlalchemy import select

from app.models import Page, PageShare, PageVersion
from app.services import permissions as perms
from app.services import settings as settings_repo
from app.services import storage

API = "/api/v1/knowledge"
QUIZ = "<!doctype html><html><body><h1>Quiz</h1><script>let a = 1;</script></body></html>"
EXTERNAL = '<!doctype html><html><body><img src="https://cdn.example.org/x.png"></body></html>'


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    perms.invalidate_cache()


@pytest.fixture(autouse=True)
def _on(db):
    _set(db, knowledge_enabled=True)


def _code(r) -> str:
    return r.json()["error"]["code"]


def _token(client, scopes=("knowledge:read", "knowledge:write", "pages:read")):
    r = client.post("/api/v1/api-tokens",
                    json={"name": "Claude", "scopes": list(scopes), "expires_in_days": 30})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['data']['token']}"}


def _template(c, html=QUIZ, key="quiz", headers=None):
    r = c.post(API, json={"kind": "template", "key": key, "title": "Quiz-Vorlage",
                          "use_when": "Abfragen", "html": html}, headers=headers or {})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _upload(c, title="Original", html=b"<h1>Original</h1>"):
    r = c.post("/api/v1/pages", files={"file": ("index.html", io.BytesIO(html), "text/html")},
               data={"title": title, "is_public": "true"})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _page(db, page_id) -> Page:
    db.expire_all()
    return db.get(Page, page_id)


def _files(db, page: Page, version: int) -> bytes:
    return (storage._version_dir(page.uuid, version) / "index.html").read_bytes()


def test_template_from_html_has_no_share(client, completed_setup, db):
    w = _template(client)
    assert w["status"] == "active"  # Inline-Skript allein ist kein Vorschlag (K3)
    page = _page(db, w["entry"]["page_id"])
    assert page.is_template and page.folder_id is None and page.active_version == 1
    assert db.execute(select(PageShare).where(PageShare.page_id == page.id)).first() is None
    assert _files(db, page, 1).decode() == QUIZ


def test_template_from_page_keeps_original(client, completed_setup, db):
    original = _upload(client)
    share_before = client.get(f"/api/v1/pages/{original['id']}/shares").json()["data"]
    r = client.post(f"/api/v1/pages/{original['id']}/as-template",
                    json={"key": "arbeitsblatt", "use_when": "Arbeitsblätter"})
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["status"] == "active" and data["entry"]["active"]["title"] == "Original"
    copy = _page(db, data["entry"]["page_id"])
    assert copy.id != original["id"] and copy.is_template
    assert _files(db, copy, 1) == b"<h1>Original</h1>"
    assert client.get(f"/api/v1/pages/{original['id']}/shares").json()["data"] == share_before
    orig = _page(db, original["id"])
    assert not orig.is_template and orig.active_version == 1

    # Keine Vorlage aus einer Vorlage, keine aus fremden Seiten.
    r = client.post(f"/api/v1/pages/{copy.id}/as-template", json={"key": "x"})
    assert r.status_code == 422


def test_proposal_does_not_switch_the_page(client, completed_setup, db):
    w = _template(client)
    eid, pid = w["entry"]["id"], w["entry"]["page_id"]
    token = _token(client)
    r = client.put(f"{API}/{eid}", headers=token, json={"expected_version": 1, "html": EXTERNAL})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["status"] == "proposed"
    page = _page(db, pid)
    assert page.active_version == 1 and _files(db, page, 2).decode() == EXTERNAL

    # Nur den Titel ändern: Die Prüfregel liest das HTML des Vorschlags.
    r = client.put(f"{API}/{eid}", headers=token, json={"expected_version": 2, "title": "Neu"})
    assert r.json()["data"]["status"] == "proposed"
    assert _page(db, pid).active_version == 1

    # Ein sauberer Vorschlag ersetzt den alten; dessen Seitenversion fällt weg.
    r = client.put(f"{API}/{eid}", headers=token, json={"expected_version": 3, "html": QUIZ + " "})
    assert r.json()["data"]["status"] == "active"
    page = _page(db, pid)
    assert page.active_version == 3
    versions = {v for (v,) in db.execute(
        select(PageVersion.version).where(PageVersion.page_id == pid)).all()}
    assert 2 not in versions


def test_accept_and_reject_template(client, completed_setup, db):
    w = _template(client)
    eid, pid = w["entry"]["id"], w["entry"]["page_id"]
    token = _token(client)
    client.put(f"{API}/{eid}", headers=token, json={"expected_version": 1, "html": EXTERNAL})
    assert client.post(f"{API}/{eid}/accept").status_code == 200
    page = _page(db, pid)
    assert page.active_version == 2 and page.preview_state == "pending"

    client.put(f"{API}/{eid}", headers=token, json={"expected_version": 2, "html": EXTERNAL + " "})
    assert client.post(f"{API}/{eid}/reject").status_code == 204
    page = _page(db, pid)
    assert page.active_version == 2
    assert not storage._version_dir(page.uuid, 3).exists()


def test_reject_never_valid_template_removes_page(client, completed_setup, db):
    w = _template(client, html=EXTERNAL, headers=_token(client))
    assert w["status"] == "proposed"
    pid = w["entry"]["page_id"]
    assert client.post(f"{API}/{w['entry']['id']}/reject").status_code == 204
    assert _page(db, pid) is None


def test_pending_survives_cleanup_and_pruning(client, completed_setup, db, monkeypatch):
    w = _template(client)
    eid, pid = w["entry"]["id"], w["entry"]["page_id"]
    client.put(f"{API}/{eid}", headers=_token(client),
               json={"expected_version": 1, "html": EXTERNAL})
    # „Ältere Versionen“ sehen Vorlagen gar nicht.
    assert storage.versions_summary(db, completed_setup_user(db).id)["versions"] == 0

    # Kürzen: höchstens zwei Versionen, der Vorschlag bleibt.
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "max_versions", 2)
    page = _page(db, pid)
    for n in range(3):
        storage.write_new_version(db, page, content=f"<p>{n}</p>".encode(),
                                  upload_filename="index.html")
        db.flush()
    db.commit()
    versions = {v for (v,) in db.execute(
        select(PageVersion.version).where(PageVersion.page_id == pid)).all()}
    assert 2 in versions and _page(db, pid).active_version in versions


def completed_setup_user(db):
    from app.models import User

    return db.execute(select(User).where(User.email == "admin@example.com")).scalar_one()


def test_rollback_and_trash(client, completed_setup, db):
    w = _template(client)
    eid, pid = w["entry"]["id"], w["entry"]["page_id"]
    client.put(f"{API}/{eid}", json={"expected_version": 1, "html": "<p>Zwei</p>"})
    r = client.post(f"{API}/{eid}/rollback", json={"version": 1})
    assert r.status_code == 200, r.text
    page = _page(db, pid)
    assert _files(db, page, page.active_version).decode() == QUIZ

    assert client.delete(f"{API}/{eid}").status_code == 204
    assert client.get(f"{API}/{eid}").status_code == 404
    assert _page(db, pid).deleted_at is not None
    assert client.post(f"/api/v1/pages/{pid}/restore").status_code in (200, 204)
    assert client.get(f"{API}/{eid}").status_code == 200


# --- Schutz und Ausblenden (2.3) ---------------------------------------------------

def test_template_cannot_be_shared_or_changed_directly(client, completed_setup, db):
    w = _template(client)
    pid = w["entry"]["page_id"]
    r = client.post(f"/api/v1/pages/{pid}/shares", json={"name": "Klasse 7"})
    assert r.status_code == 409 and _code(r) == "TEMPLATE_NO_SHARE"
    r = client.put(f"/api/v1/pages/{pid}", json={"title": "Anders"})
    assert r.status_code == 409 and _code(r) == "TEMPLATE_USE_KNOWLEDGE"
    r = client.post(f"/api/v1/pages/{pid}/upload",
                    files={"file": ("index.html", io.BytesIO(b"<p>x</p>"), "text/html")})
    assert r.status_code == 409 and _code(r) == "TEMPLATE_USE_KNOWLEDGE"
    r = client.post(f"/api/v1/pages/{pid}/rollback", json={"version": 1})
    assert r.status_code == 409 and _code(r) == "TEMPLATE_USE_KNOWLEDGE"
    # Per Token auch kein Löschen.
    token = _token(client, ("pages:read", "pages:write"))
    r = client.delete(f"/api/v1/pages/{pid}", headers=token)
    assert r.status_code == 409 and _code(r) == "TEMPLATE_USE_KNOWLEDGE"
    assert db.execute(select(PageShare).where(PageShare.page_id == pid)).first() is None


def test_template_is_hidden_from_page_lists(client, completed_setup, db):
    original = _upload(client)
    w = _template(client)
    pid = w["entry"]["page_id"]
    ids = [p["id"] for p in client.get("/api/v1/pages").json()["data"]]
    assert ids == [original["id"]]
    only = client.get("/api/v1/pages", params={"templates": "only"}).json()["data"]
    assert [p["id"] for p in only] == [pid] and only[0]["is_template"] is True
    both = client.get("/api/v1/pages", params={"templates": "include"}).json()["data"]
    assert {p["id"] for p in both} == {original["id"], pid}
    # Einzeln abrufbar (Besitzer-Vorschau, get_html).
    assert client.get(f"/api/v1/pages/{pid}").status_code == 200
    # Im Papierkorb erscheint sie, damit sie sich zurückholen lässt.
    client.delete(f"{API}/{w['entry']['id']}")
    trash = client.get("/api/v1/pages", params={"deleted": "true"}).json()["data"]
    assert pid in [p["id"] for p in trash]


# --- Pakete, Sicherung, Postkorb (2.4) ----------------------------------------------

def test_backup_roundtrip_brings_template_back(client, completed_setup, db):
    from app.models import KnowledgeEntry
    from app.tests.test_backups import _enable
    from app.tests.test_backups_import import _apply, _backup_blob, _uploaded

    _enable(db)
    _upload(client)
    w = _template(client)
    blob = _backup_blob(client)

    # Ins selbe Konto: Schlüssel vergeben, also eine normale Seite ohne Freigabe.
    res = _apply(client, _uploaded(client, blob))
    assert res.status_code == 200, res.text
    db.expire_all()
    assert db.execute(select(KnowledgeEntry).where(KnowledgeEntry.kind == "template")).scalars().all().__len__() == 1

    # Vorlage weg (Papierkorb und endgültig), dann einspielen: Vorlage kommt zurück.
    eid, pid = w["entry"]["id"], w["entry"]["page_id"]
    client.delete(f"{API}/{eid}")
    assert client.delete(f"/api/v1/pages/{pid}", params={"purge": "true"}).status_code == 204
    res = _apply(client, _uploaded(client, blob))
    assert res.status_code == 200, res.text
    items = client.get(API, params={"kind": "template"}).json()["data"]["items"]
    assert [i["key"] for i in items] == ["quiz"]
    restored = items[0]
    assert restored["active"]["title"] == "Quiz-Vorlage"
    assert restored["active"]["use_when"] == "Abfragen"
    page = _page(db, restored["page_id"])
    assert page.is_template and page.folder_id is None
    assert db.execute(select(PageShare).where(PageShare.page_id == page.id)).first() is None
    assert _files(db, page, page.active_version).decode() == QUIZ


def test_transfer_of_template_arrives_as_normal_page(client, completed_setup, make_teacher, db):
    from app.tests.test_transfers import _send

    anne, anne_id = make_teacher()
    w = _template(client)
    r = _send(client, [anne_id], page_ids=[w["entry"]["page_id"]])
    assert r.status_code == 201, r.text
    (item,) = anne.get("/api/v1/transfers/inbox").json()["data"]
    assert anne.post(f"/api/v1/transfers/{item['id']}/accept", json={}).status_code == 200
    (got,) = anne.get("/api/v1/pages").json()["data"]
    assert got["is_template"] is False and got["share_count"] == 1
    _set(db, knowledge_enabled=True)
    assert anne.get(API).json()["data"]["items"] == []


# --- Oberfläche (2.5) ---------------------------------------------------------------

def _account_on(client):
    assert client.post("/api/v1/me/notifications",
                       data={"knowledge_enabled": "true"}).status_code == 204


def test_dashboard_shows_template_area_only_when_on(client, completed_setup, db):
    # Konto aus: kein Bereich, kein Menüpunkt.
    assert client.post("/api/v1/me/notifications",
                       data={"knowledge_enabled": "false"}).status_code == 204
    html = client.get("/dashboard").text
    assert 'data-hs="templates-entry"' not in html and 'data-hs="menu-as-template"' not in html
    _account_on(client)
    html = client.get("/dashboard").text
    assert 'data-hs="templates-entry"' in html and 'data-hs="templates-area"' in html
    assert 'data-hs="menu-as-template"' in html and "templates_area.js" in html
    _set(db, knowledge_enabled=False)
    assert 'data-hs="templates-entry"' not in client.get("/dashboard").text


def test_entry_page_for_template(client, completed_setup, db):
    _account_on(client)
    w = _template(client)
    eid = w["entry"]["id"]
    client.put(f"{API}/{eid}", headers=_token(client),
               json={"expected_version": 1, "html": EXTERNAL})
    html = client.get(f"/wissen/{eid}").text
    assert 'data-hs="knowledge-template-view"' in html
    assert 'data-hs="knowledge-template-preview"' in html
    assert '&lt;img src=&#34;https://cdn.example.org/x.png&#34;&gt;' in html  # escaped in srcdoc
    assert "Vorlage in den Papierkorb" in html

    page = client.get("/wissen/vorschlaege").text
    assert "cdn.example.org" in page  # HTML-Vergleich, nicht nur Titel

    r = client.get(f"{API}/{eid}/versions/2")
    assert r.json()["data"]["html"] == EXTERNAL
    assert 'data-hs="knowledge-tab-templates"' in client.get("/wissen?art=vorlage").text
