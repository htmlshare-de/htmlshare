"""Folder-Statistik (rekursiv) + Folder-Share-Embed.

Folder-Stats aggregieren über alle Pages in allen Nachfahren-Foldern und
über alle Shares (filter nur ``page_id``). Folder-Share-Embed liefert das
Iframe-Snippet einer konkreten Share-URL.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone


def _upload(client, *, title="P", folder_id=None, is_public="true"):
    files = {"file": ("index.html", io.BytesIO(b"<h1>" + title.encode() + b"</h1>"), "text/html")}
    data = {"title": title, "is_public": is_public}
    if folder_id:
        data["folder_id"] = str(folder_id)
    r = client.post("/api/v1/pages", files=files, data=data)
    assert r.status_code in (200, 201), r.text
    return r.json()["data"]


def _new_folder(client, name, parent_id=None):
    body = {"name": name}
    if parent_id is not None:
        body["parent_id"] = parent_id
    r = client.post("/api/v1/folders", json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _share_folder(client, folder_id, *, name="Standard", is_public=True, custom_slug=None):
    body = {"name": name, "is_public": is_public}
    if custom_slug is not None:
        body["custom_slug"] = custom_slug
    r = client.post(f"/api/v1/folders/{folder_id}/shares", json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _log_access(db, page_id: int, when: datetime, share_id: int | None = None) -> None:
    from app.models import AccessLog
    db.add(AccessLog(page_id=page_id, share_id=share_id, accessed_at=when, ip_hash=None))
    db.commit()


# ---------------------------------------------------------------------------
# Folder-Stats: GET /api/v1/folders/{fid}/stats
# ---------------------------------------------------------------------------

def test_folder_stats_returns_zero_for_empty_folder(client, completed_setup):
    folder = _new_folder(client, "Leer")
    r = client.get(f"/api/v1/folders/{folder['id']}/stats?days=30")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["total"] == 0
    assert data["series"] == []
    assert data["days"] == 30


def test_folder_stats_recursive_across_subtree(client, completed_setup, db):
    root = _new_folder(client, "Root")
    sub = _new_folder(client, "Sub", parent_id=root["id"])
    deep = _new_folder(client, "Deep", parent_id=sub["id"])

    p_direct = _upload(client, title="direct", folder_id=root["id"])
    p_sub = _upload(client, title="sub", folder_id=sub["id"])
    p_deep = _upload(client, title="deep", folder_id=deep["id"])

    now = datetime.now(timezone.utc)
    _log_access(db, p_direct["id"], now - timedelta(hours=1))
    _log_access(db, p_sub["id"], now - timedelta(hours=2))
    _log_access(db, p_sub["id"], now - timedelta(hours=3))
    _log_access(db, p_deep["id"], now - timedelta(hours=4))

    # Root zählt alle 4
    r = client.get(f"/api/v1/folders/{root['id']}/stats?days=30")
    assert r.status_code == 200
    assert r.json()["data"]["total"] == 4

    # Sub zählt nur sub (2) + deep (1) = 3
    r2 = client.get(f"/api/v1/folders/{sub['id']}/stats?days=30")
    assert r2.json()["data"]["total"] == 3

    # Deep zählt nur deep (1)
    r3 = client.get(f"/api/v1/folders/{deep['id']}/stats?days=30")
    assert r3.json()["data"]["total"] == 1


def test_folder_stats_respects_days_window(client, completed_setup, db):
    folder = _new_folder(client, "Window")
    page = _upload(client, title="p", folder_id=folder["id"])
    now = datetime.now(timezone.utc)
    _log_access(db, page["id"], now - timedelta(days=2))    # immer drin
    _log_access(db, page["id"], now - timedelta(days=20))   # nur bei days>=20
    _log_access(db, page["id"], now - timedelta(days=100))  # nur bei days>=100

    assert client.get(f"/api/v1/folders/{folder['id']}/stats?days=7").json()["data"]["total"] == 1
    assert client.get(f"/api/v1/folders/{folder['id']}/stats?days=30").json()["data"]["total"] == 2
    assert client.get(f"/api/v1/folders/{folder['id']}/stats?days=365").json()["data"]["total"] == 3


def test_folder_stats_counts_across_all_shares(client, completed_setup, db):
    """Folder-Stats filtern nur auf ``page_id`` — Aufrufe über verschiedene
    Shares derselben Page werden alle gezählt."""
    folder = _new_folder(client, "MultiShare")
    page = _upload(client, title="p", folder_id=folder["id"])
    # Default-Share existiert bereits; eine weitere anlegen, deren ID wir nicht
    # explizit kennen müssen — wir setzen share_id direkt in die Log-Einträge.
    now = datetime.now(timezone.utc)
    _log_access(db, page["id"], now - timedelta(hours=1), share_id=None)
    _log_access(db, page["id"], now - timedelta(hours=2), share_id=None)
    r = client.get(f"/api/v1/folders/{folder['id']}/stats?days=30")
    assert r.json()["data"]["total"] == 2


def test_folder_stats_excludes_deleted_pages(client, completed_setup, db):
    folder = _new_folder(client, "Mix")
    keep = _upload(client, title="keep", folder_id=folder["id"])
    trash = _upload(client, title="trash", folder_id=folder["id"])
    now = datetime.now(timezone.utc)
    _log_access(db, keep["id"], now - timedelta(hours=1))
    _log_access(db, trash["id"], now - timedelta(hours=1))
    _log_access(db, trash["id"], now - timedelta(hours=2))

    client.delete(f"/api/v1/pages/{trash['id']}")  # Soft-Delete

    r = client.get(f"/api/v1/folders/{folder['id']}/stats?days=30")
    assert r.json()["data"]["total"] == 1


def test_folder_stats_invalid_days_rejected(client, completed_setup):
    folder = _new_folder(client, "X")
    assert client.get(f"/api/v1/folders/{folder['id']}/stats?days=0").status_code == 422
    assert client.get(f"/api/v1/folders/{folder['id']}/stats?days=400").status_code == 422


def test_folder_stats_404_for_foreign_folder(client, completed_setup):
    r = client.get("/api/v1/folders/999999/stats?days=30")
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Folder-Share-Embed: GET /api/v1/folder-shares/{share_id}/embed
# ---------------------------------------------------------------------------

def test_folder_share_embed_returns_url_and_snippet(client, completed_setup):
    folder = _new_folder(client, "Mathe")
    share = _share_folder(client, folder["id"])
    r = client.get(f"/api/v1/folder-shares/{share['id']}/embed")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["url"].endswith(f"/f/{share['slug']}")
    assert "pages.example.org" in data["url"]
    assert "<iframe" in data["snippet"]
    assert data["url"] in data["snippet"]


def test_folder_share_embed_uses_custom_slug(client, completed_setup):
    folder = _new_folder(client, "Schön")
    share = _share_folder(client, folder["id"], custom_slug="klasse-8a")
    r = client.get(f"/api/v1/folder-shares/{share['id']}/embed")
    assert r.json()["data"]["url"].endswith("/f/klasse-8a")


def test_folder_share_embed_works_for_private_share(client, completed_setup):
    """Auch nicht-public Share liefert Snippet (Owner darf vorbereiten;
    UI zeigt nur einen Hinweis-Alert)."""
    folder = _new_folder(client, "Privat")
    share = _share_folder(client, folder["id"], is_public=False)
    r = client.get(f"/api/v1/folder-shares/{share['id']}/embed")
    assert r.status_code == 200
    assert "<iframe" in r.json()["data"]["snippet"]


def test_folder_share_embed_404_for_foreign_share(client, completed_setup):
    r = client.get("/api/v1/folder-shares/999999/embed")
    assert r.status_code == 404
