"""Ältere Versionen aufräumen (Profil → Speicher).

Die Vorschau ist seit 0.29.0 ein ``POST``
mit dem Body des Löschens; Eingaben und Ausnahmen prüft
``test_cleanup_responses.py``.
"""
from __future__ import annotations

import io
import shutil

from sqlalchemy import select

from app.models import AuditLog, Page, PageVersion
from app.services import storage

SUMMARY = "/api/v1/me/versions/summary"
PREVIEW = "/api/v1/me/versions/cleanup-preview"
CLEANUP = "/api/v1/me/versions/cleanup"
NO_RESPONSES = {"pages": 0, "count": 0, "bytes": 0}


def _preview(client, **body) -> dict:
    r = client.post(PREVIEW, json=body)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _page(client, title="Seite", versions=3) -> dict:
    """Seite mit ``versions`` Versionen (v1 … vN, aktiv = vN)."""
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>v1</h1>"), "text/html")},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    for n in range(2, versions + 1):
        body = f"<h1>v{n} {'x' * 100 * n}</h1>".encode()
        r = client.post(
            f"/api/v1/pages/{page['id']}/upload",
            files={"file": ("index.html", io.BytesIO(body), "text/html")},
        )
        assert r.status_code == 200, r.text
    return page


def _versions(db, page_id) -> list[int]:
    db.expire_all()
    return sorted(
        db.execute(select(PageVersion.version).where(PageVersion.page_id == page_id)).scalars()
    )


def _bytes(db, page_id, numbers) -> int:
    db.expire_all()
    return sum(
        db.execute(
            select(PageVersion.size_bytes).where(
                PageVersion.page_id == page_id, PageVersion.version.in_(numbers)
            )
        ).scalars()
    )


def _set_active(db, page_id, version) -> Page:
    """Wie nach einem Rollback: aktive Version ist nicht die höchste."""
    page = db.get(Page, page_id)
    page.active_version = version
    db.commit()
    return page


# --- 1. Vorschau = Ausführung ---------------------------------------------------


def test_preview_matches_cleanup(client, completed_setup, db):
    a = _page(client, "A", versions=4)
    b = _page(client, "B", versions=2)
    _page(client, "C", versions=1)
    for keep in (False, True):
        _preview(client, keep_previous=keep)
    preview = _preview(client, keep_previous=False)
    expected_bytes = _bytes(db, a["id"], [1, 2, 3]) + _bytes(db, b["id"], [1])
    assert preview == {
        "pages": 2, "versions": 4, "bytes": expected_bytes, "responses": NO_RESPONSES,
    }
    assert client.get(SUMMARY).json()["data"] == preview

    r = client.post(CLEANUP, json={"keep_previous": False})
    assert r.status_code == 200, r.text
    assert r.json()["data"] == preview
    assert client.get(SUMMARY).json()["data"] == {
        "pages": 0, "versions": 0, "bytes": 0, "responses": NO_RESPONSES,
    }


# --- 2./3. Aktive Version bleibt, keep_previous -----------------------------------


def test_active_kept_after_rollback_and_keep_previous(client, completed_setup, db):
    page = _page(client, "Rollback", versions=4)
    _set_active(db, page["id"], 2)

    preview = _preview(client, keep_previous=True)
    assert preview["versions"] == 2  # v3, v4 weg; v2 aktiv; v1 = letzte Vorversion bleibt
    r = client.post(CLEANUP, json={"keep_previous": True})
    assert r.json()["data"] == preview
    assert _versions(db, page["id"]) == [1, 2]

    r = client.post(CLEANUP, json={"keep_previous": False})
    assert r.json()["data"]["versions"] == 1
    assert _versions(db, page["id"]) == [2]
    assert db.get(Page, page["id"]).active_version == 2


def test_keep_previous_without_previous_keeps_nothing_extra(client, completed_setup, db):
    page = _page(client, "Erste aktiv", versions=3)
    _set_active(db, page["id"], 1)  # keine Vorversion unterhalb der aktiven
    preview = _preview(client, keep_previous=True)
    assert preview["versions"] == 2
    client.post(CLEANUP, json={"keep_previous": True})
    assert _versions(db, page["id"]) == [1]


def test_default_keep_previous_is_on(client, completed_setup, db):
    page = _page(client, "Standard", versions=3)
    assert _preview(client)["versions"] == 1
    r = client.post(CLEANUP, json={})
    assert r.status_code == 200, r.text
    assert _versions(db, page["id"]) == [2, 3]


# --- 4. Papierkorb und fremde Konten ----------------------------------------------


def test_trash_and_other_accounts_untouched(client, completed_setup, make_teacher, db):
    own = _page(client, "Eigene", versions=3)
    trashed = _page(client, "Papierkorb", versions=3)
    assert client.delete(f"/api/v1/pages/{trashed['id']}").status_code == 204
    teacher, _ = make_teacher()
    foreign = _page(teacher, "Fremd", versions=3)

    r = client.post(CLEANUP, json={"keep_previous": False})
    assert r.json()["data"]["versions"] == 2
    assert _versions(db, own["id"]) == [3]
    assert _versions(db, trashed["id"]) == [1, 2, 3]
    assert _versions(db, foreign["id"]) == [1, 2, 3]


# --- 5. Verzeichnisse ---------------------------------------------------------------


def test_directories_removed_missing_dir_is_no_error(client, completed_setup, db):
    page = _page(client, "Dateien", versions=3)
    row = db.get(Page, page["id"])
    v1, v2 = storage._version_dir(row.uuid, 1), storage._version_dir(row.uuid, 2)
    assert v1.is_dir() and v2.is_dir()
    shutil.rmtree(v1)  # fehlt schon vorher

    r = client.post(CLEANUP, json={"keep_previous": False})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["versions"] == 2
    assert not v1.exists() and not v2.exists()
    assert storage._version_dir(row.uuid, 3).is_dir()


# --- 6. Versionsliste und Rollback danach -------------------------------------------


def test_version_list_and_rollback_after_cleanup(client, pages_client, completed_setup, db):
    page = _page(client, "Danach", versions=4)
    client.post(CLEANUP, json={"keep_previous": True})
    listed = client.get(f"/api/v1/pages/{page['id']}/versions").json()["data"]
    assert sorted(v["version"] for v in listed) == [3, 4]
    r = client.post(f"/api/v1/pages/{page['id']}/rollback", json={"version": 3})
    assert r.status_code == 204, r.text
    assert db.get(Page, page["id"]).active_version == 5


# --- 7. Nur Browser, Audit ohne Titel -------------------------------------------------


def test_api_token_rejected_and_audit_without_title(client, completed_setup, db):
    _page(client, "Geheimer Titel", versions=3)
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "t", "scopes": ["pages:read", "pages:write"], "expires_in_days": None},
    )
    assert r.status_code == 201, r.text
    token = r.json()["data"]["token"]
    headers = {"Authorization": f"Bearer {token}"}
    with_cookie = dict(client.cookies)
    client.cookies.clear()
    for method, url, kwargs in (
        ("get", SUMMARY, {}),
        ("post", PREVIEW, {"json": {}}),
        ("post", CLEANUP, {"json": {"keep_previous": False}}),
    ):
        r = getattr(client, method)(url, headers=headers, **kwargs)
        assert r.status_code == 403, (url, r.text)
    for key, value in with_cookie.items():
        client.cookies.set(key, value)

    r = client.post(CLEANUP, json={"keep_previous": False})
    assert r.status_code == 200, r.text
    db.expire_all()
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "page.versions_purged")
    ).scalar_one()
    assert entry.payload == {
        "pages": 1, "versions": 2, "bytes": entry.payload["bytes"],
        "keep_previous": False, "include_responses": False, "responses_count": 0,
        "older_than": None, "excluded_pages": 0,
    }
    assert entry.payload["bytes"] > 0
    assert "Geheimer Titel" not in str(entry.payload)


def test_body_rejects_unknown_fields(client, completed_setup):
    r = client.post(CLEANUP, json={"keep_previous": True, "alle": True})
    assert r.status_code == 422


# --- 8. Profil-Zeile nur bei N > 0 ----------------------------------------------------


def test_profile_shows_line_only_with_old_versions(client, completed_setup, db):
    _page(client, "Eine", versions=1)
    html = client.get("/profil").text
    assert 'data-hs="old-versions"' not in html
    assert "Aufräumen …" not in html

    _page(client, "Mehrere", versions=3)
    html = client.get("/profil").text
    assert 'data-hs="old-versions"' in html
    assert "Aufräumen …" in html
    assert "Sie zählen nicht zu deinem Kontingent." in html
    assert "Endgültig löschen" in html
    assert "Je Seite die letzte Vorversion behalten" in html


def test_profile_line_in_standard_mode(client, completed_setup, db):
    _page(client, "Mehrere", versions=2)
    r = client.post("/api/v1/me/ui-mode", json={"mode": "standard"})
    assert r.status_code == 204, r.text
    assert 'data-hs="old-versions"' in client.get("/profil").text
