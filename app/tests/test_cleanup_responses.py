"""Aufräumen mit Eingaben und Ausnahmen, Balken zum Kontingent, Ordnerpfad.

Die Grundfälle des Aufräumens stehen in ``test_versions_cleanup.py``.
"""
from __future__ import annotations

import io
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.models import AuditLog, Page, PageShare, PageVersion, ScormAttempt, ShareResponse
from app.services import localtime, storage

SUMMARY = "/api/v1/me/versions/summary"
PREVIEW = "/api/v1/me/versions/cleanup-preview"
CLEANUP = "/api/v1/me/versions/cleanup"
STORAGE = "/api/v1/me/storage"
NO_RESPONSES = {"pages": 0, "count": 0, "bytes": 0}


# --- Helfer -------------------------------------------------------------------


def _page(client, title="Seite", versions=3) -> dict:
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>v1</h1>"), "text/html")},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    for n in range(2, versions + 1):
        r = client.post(
            f"/api/v1/pages/{page['id']}/upload",
            files={"file": ("index.html", io.BytesIO(f"<h1>v{n}</h1>".encode()), "text/html")},
        )
        assert r.status_code == 200, r.text
    return page


def _share(client, page_id) -> dict:
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]


def _responses(db, client, page_id, count=2, *, updated_at: datetime | None = None) -> list[int]:
    """``count`` gespeicherte Stände an der Standard-Freigabe der Seite (direkt in der DB)."""
    share = _share(client, page_id)
    rows = []
    for _ in range(count):
        n = (db.execute(select(func.count()).select_from(ShareResponse)).scalar_one()) + len(rows)
        row = ShareResponse(
            share_id=share["id"], code=f"CODE{n:04d}", state={"a": "1"}, size_bytes=10
        )
        if updated_at is not None:
            row.updated_at = updated_at
            row.created_at = updated_at
        rows.append(row)
        db.add(row)
    db.commit()
    return [r.id for r in rows]


def _count(db, page_id) -> int:
    db.expire_all()
    return db.execute(
        select(func.count(ShareResponse.id))
        .join(PageShare, PageShare.id == ShareResponse.share_id)
        .where(PageShare.page_id == page_id)
    ).scalar_one()


def _versions(db, page_id) -> list[int]:
    db.expire_all()
    return sorted(
        db.execute(select(PageVersion.version).where(PageVersion.page_id == page_id)).scalars()
    )


def _age_versions(db, page_id, numbers, when: datetime) -> None:
    for row in db.execute(
        select(PageVersion).where(
            PageVersion.page_id == page_id, PageVersion.version.in_(numbers)
        )
    ).scalars():
        row.created_at = when
    db.commit()


def _preview(client, **body) -> dict:
    r = client.post(PREVIEW, json=body)
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _cleanup(client, **body) -> dict:
    r = client.post(CLEANUP, json=body)
    assert r.status_code == 200, r.text
    return r.json()["data"]


# --- 1. Vorschau = Ausführung, in jeder Kombination -----------------------------


@pytest.mark.parametrize(
    "body",
    [
        {"keep_previous": False, "include_responses": True},
        {"keep_previous": True, "include_responses": True},
        {"keep_previous": False, "include_responses": True, "older_than": "TODAY"},
        {"keep_previous": False, "include_responses": True, "exclude": True},
        {"keep_previous": True, "include_responses": False, "exclude": True},
    ],
)
def test_preview_matches_cleanup(client, completed_setup, db, body):
    a = _page(client, "A", versions=3)
    b = _page(client, "B", versions=3)
    _responses(db, client, a["id"], 2)
    _responses(db, client, b["id"], 3)
    body = dict(body)
    if body.pop("exclude", False):
        body["exclude_page_ids"] = [b["id"]]
    if body.get("older_than") == "TODAY":
        body["older_than"] = (localtime.today() + timedelta(days=1)).isoformat()

    preview = _preview(client, **body)
    assert _cleanup(client, **body) == preview
    # Danach gibt es mit derselben Auswahl nichts mehr zu löschen.
    again = _preview(client, **body)
    assert again["versions"] == 0 and again["responses"] == NO_RESPONSES


# --- 2. Ohne Schalter bleibt jede Eingabe -----------------------------------------


def test_responses_kept_without_switch(client, completed_setup, db):
    page = _page(client, "Mit Eingaben", versions=3)
    _responses(db, client, page["id"], 4)

    assert client.get(SUMMARY).json()["data"]["responses"] == {
        "pages": 1, "count": 4, "bytes": 40,
    }
    # Vorgabe: aus. Vorschau und Ergebnis nennen dann keine Eingaben.
    assert _preview(client, keep_previous=False)["responses"] == NO_RESPONSES
    result = _cleanup(client, keep_previous=False)
    assert result["versions"] == 2 and result["responses"] == NO_RESPONSES
    assert _count(db, page["id"]) == 4

    result = _cleanup(client, keep_previous=False, include_responses=True)
    assert result["versions"] == 0
    assert result["responses"] == {"pages": 1, "count": 4, "bytes": 40}
    assert _count(db, page["id"]) == 0


# --- 3. Datum: Versionen nach Hochladedatum, Eingaben nach letzter Änderung --------


def test_older_than_splits_versions_and_responses(client, completed_setup, db):
    page = _page(client, "Datum", versions=4)
    cut = date(2026, 9, 1)
    start = localtime.day_start(cut)
    # v1 klar davor, v2 eine Sekunde vor Mitternacht Ortszeit, v3 genau um 0 Uhr.
    _age_versions(db, page["id"], [1], start - timedelta(days=30))
    _age_versions(db, page["id"], [2], start - timedelta(seconds=1))
    _age_versions(db, page["id"], [3], start)
    old = _responses(db, client, page["id"], 2, updated_at=start - timedelta(seconds=1))
    new = _responses(db, client, page["id"], 3, updated_at=start)

    body = {"keep_previous": False, "include_responses": True, "older_than": cut.isoformat()}
    preview = _preview(client, **body)
    assert preview["versions"] == 2
    assert preview["responses"]["count"] == 2
    assert _cleanup(client, **body) == preview

    assert _versions(db, page["id"]) == [3, 4]
    db.expire_all()
    left = set(db.execute(select(ShareResponse.id)).scalars())
    assert left == set(new) and not left & set(old)


def test_older_than_does_not_change_which_version_is_kept(client, completed_setup, db):
    """Die behaltene Vorversion wird vor dem Datum bestimmt."""
    page = _page(client, "Vorversion", versions=3)
    old = datetime.now(timezone.utc) - timedelta(days=400)
    _age_versions(db, page["id"], [1, 2], old)
    _cleanup(client, keep_previous=True, older_than=localtime.today().isoformat())
    assert _versions(db, page["id"]) == [2, 3]


def test_older_than_must_be_a_date(client, completed_setup):
    assert client.post(PREVIEW, json={"older_than": "gestern"}).status_code == 422
    assert client.post(CLEANUP, json={"older_than": "2026-13-40"}).status_code == 422


# --- 4. Ausgenommene Seiten; fremde und unbekannte IDs ------------------------------


def test_excluded_pages_keep_versions_and_responses(
    client, completed_setup, make_teacher, db
):
    keep = _page(client, "Bleibt", versions=3)
    gone = _page(client, "Geht", versions=3)
    _responses(db, client, keep["id"], 2)
    _responses(db, client, gone["id"], 2)
    teacher, _ = make_teacher()
    foreign = _page(teacher, "Fremd", versions=3)
    _responses(db, teacher, foreign["id"], 2)

    body = {
        "keep_previous": False,
        "include_responses": True,
        "exclude_page_ids": [keep["id"], foreign["id"], 999_999],
    }
    result = _cleanup(client, **body)
    assert result["pages"] == 1 and result["versions"] == 2
    assert result["responses"] == {"pages": 1, "count": 2, "bytes": 20}
    assert _versions(db, keep["id"]) == [1, 2, 3] and _count(db, keep["id"]) == 2
    assert _versions(db, gone["id"]) == [3] and _count(db, gone["id"]) == 0
    assert _versions(db, foreign["id"]) == [1, 2, 3] and _count(db, foreign["id"]) == 2


def test_exclude_list_is_limited(client, completed_setup):
    r = client.post(PREVIEW, json={"exclude_page_ids": list(range(1, 1002))})
    assert r.status_code == 422


# --- 5. Papierkorb und fremde Konten ---------------------------------------------


def test_trash_and_other_accounts_untouched(client, completed_setup, make_teacher, db):
    own = _page(client, "Eigene", versions=1)
    trashed = _page(client, "Papierkorb", versions=1)
    _responses(db, client, own["id"], 2)
    _responses(db, client, trashed["id"], 3)
    assert client.delete(f"/api/v1/pages/{trashed['id']}").status_code == 204
    teacher, _ = make_teacher()
    foreign = _page(teacher, "Fremd", versions=1)
    _responses(db, teacher, foreign["id"], 4)

    assert client.get(SUMMARY).json()["data"]["responses"]["count"] == 2
    result = _cleanup(client, include_responses=True)
    assert result["responses"]["count"] == 2
    assert _count(db, own["id"]) == 0
    assert _count(db, trashed["id"]) == 3
    assert _count(db, foreign["id"]) == 4


# --- 6. SCORM-Datensätze gehen mit der Code-Zeile ---------------------------------


def test_scorm_attempts_go_with_the_code(client, completed_setup, db):
    page = _page(client, "SCORM", versions=1)
    ids = _responses(db, client, page["id"], 2)
    for rid in ids:
        db.add(ScormAttempt(response_id=rid, sco_key="sco1", page_version=1, cmi={}, size_bytes=2))
    db.commit()

    _cleanup(client, include_responses=True)
    db.expire_all()
    assert db.execute(select(func.count(ScormAttempt.id))).scalar_one() == 0


# --- 7. Freigaben und Adressen bleiben --------------------------------------------


def test_share_addresses_survive_cleanup(client, pages_client, completed_setup, db):
    page = _page(client, "Adresse", versions=3)
    before = _share(client, page["id"])
    _responses(db, client, page["id"], 2)
    assert pages_client.get(f"/p/{before['slug']}").status_code == 200

    _cleanup(client, keep_previous=False, include_responses=True)

    after = _share(client, page["id"])
    for key in ("id", "slug", "custom_slug", "is_public", "responses_mode"):
        assert after[key] == before[key], key
    r = pages_client.get(f"/p/{before['slug']}")
    assert r.status_code == 200
    assert "v3" in r.text
    db.expire_all()
    assert db.get(Page, page["id"]).active_version == 3


# --- 8. Nur Browser; Protokoll ohne Titel und ohne Seiten-IDs -----------------------


def test_audit_names_numbers_only(client, completed_setup, db):
    page = _page(client, "Geheimer Titel", versions=3)
    other = _page(client, "Ausgenommen", versions=2)
    _responses(db, client, page["id"], 3)
    _cleanup(
        client,
        keep_previous=False,
        include_responses=True,
        older_than="2099-01-01",
        exclude_page_ids=[other["id"]],
    )
    db.expire_all()
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "page.versions_purged")
    ).scalar_one()
    assert entry.payload == {
        "pages": 1, "versions": 2, "bytes": entry.payload["bytes"],
        "keep_previous": False, "include_responses": True, "responses_count": 3,
        "older_than": "2099-01-01", "excluded_pages": 1,
    }
    assert "Geheimer Titel" not in str(entry.payload)


def test_storage_and_preview_need_browser_session(client, completed_setup):
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "t", "scopes": ["pages:read", "pages:write"], "expires_in_days": None},
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer {r.json()['data']['token']}"}
    client.cookies.clear()
    assert client.get(STORAGE, headers=headers).status_code == 403
    assert client.post(PREVIEW, json={}, headers=headers).status_code == 403


# --- 9. Balken: Endpunkt, Stufen, Profil und Übersicht ------------------------------


@pytest.mark.parametrize(
    "used, quota, percent, width, level",
    [
        (0, 100, 0, 0, "ok"),
        (79, 100, 79, 79, "ok"),
        (80, 100, 80, 80, "warn"),
        (94, 100, 94, 94, "warn"),
        (95, 100, 95, 95, "full"),
        (250, 100, 250, 100, "full"),
        (0, 0, 0, 0, "ok"),
        (1, 0, 100, 100, "full"),
    ],
)
def test_usage_bar_levels(used, quota, percent, width, level):
    bar = storage.usage_bar(used, quota)
    assert (bar["percent"], bar["width"], bar["level"]) == (percent, width, level)


def test_storage_endpoint_matches_profile(client, completed_setup, db):
    _page(client, "Belegt", versions=2)
    data = client.get(STORAGE).json()["data"]
    user_id = db.execute(select(Page.user_id)).scalars().first()
    assert data["used_bytes"] == storage.storage_used_bytes(db, user_id) > 0
    assert data["quota_bytes"] > 0

    html = client.get("/profil").text
    assert 'data-hs="quota-bar"' in html
    assert 'data-level="ok"' in html
    assert f"{data['quota_bytes'] // (1024 * 1024)} MB belegt" in html

    html = client.get("/dashboard").text
    assert 'data-hs="storage-bar"' in html
    assert "window.STORAGE = " in html
    assert f'"quota_bytes": {data["quota_bytes"]}' in html


# --- 10. Das alte GET der Vorschau gibt es nicht mehr -------------------------------


def test_preview_is_post_only(client, completed_setup):
    assert client.get(PREVIEW).status_code == 405


# --- 11. Profil: Knopf auch nur mit Eingaben; Schalter und Ausnahmen im Dialog ------


def test_profile_offers_cleanup_with_responses_only(client, completed_setup, db):
    page = _page(client, "Nur Eingaben", versions=1)
    assert 'data-hs="old-versions"' not in client.get("/profil").text

    _responses(db, client, page["id"], 1)
    html = client.get("/profil").text
    assert 'data-hs="old-versions"' in html
    assert "Aufräumen …" in html
    assert "Gespeicherte Eingaben der Schüler:innen mit löschen" in html
    assert 'data-hs="cleanup-older-than"' in html
    assert 'data-hs="cleanup-exclude-search"' in html
    # Der Schalter ist beim Öffnen aus.
    assert "includeResponses: false" in html


# --- 12. Übersicht: Ordnerpfad auf der Kachel ---------------------------------------


def test_dashboard_has_folder_path_on_tile(client, completed_setup):
    html = client.get("/dashboard").text
    assert 'data-hs="tile-folder-path"' in html
    assert 'x-show="!showTrash &amp;&amp; folderPath(p)"' in html or (
        'x-show="!showTrash && folderPath(p)"' in html
    )
    js = client.get("/static/js/dashboard.js").text
    assert "folderPath(p)" in js and "_buildFolderPaths" in js
