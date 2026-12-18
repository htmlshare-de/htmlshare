"""Folder-Sharing nach Migration 0011 (Multi-Share).

Die Sharing-Eigenschaften wandern auf ``FolderShare``; der Folder ist
ein reiner Container. Diese Tests prüfen das Zusammenspiel zwischen
``FolderShare`` und dem Host-Dispatch.
"""
from __future__ import annotations

import io


def _upload(client, *, title="Page", folder_id=None, is_public=True):
    files = {"file": ("index.html", io.BytesIO(b"<h1>" + title.encode() + b"</h1>"), "text/html")}
    data = {"title": title, "is_public": "true" if is_public else "false"}
    if folder_id:
        data["folder_id"] = str(folder_id)
    return client.post("/api/v1/pages", files=files, data=data)


def _create_folder(client, name, parent_id=None):
    body = {"name": name}
    if parent_id is not None:
        body["parent_id"] = parent_id
    return client.post("/api/v1/folders", json=body)


def _create_folder_share(client, folder_id, **fields):
    body = {"name": fields.pop("name", "Standard"), "is_public": True, **fields}
    return client.post(f"/api/v1/folders/{folder_id}/shares", json=body)


def test_new_folder_has_no_share(client, completed_setup):
    """Bei Anlage hat der Folder keine Shares (privat / kein Public-Link)."""
    r = _create_folder(client, "Klasse 8a")
    assert r.status_code == 201, r.text
    folder = r.json()["data"]
    assert folder["share_count"] == 0
    assert folder["public_share_count"] == 0


def test_make_folder_public_and_serve_on_pages_host(client, pages_client, completed_setup):
    """Mit FolderShare(is_public=true) liefert pages.X einen Index."""
    folder = _create_folder(client, "Mathe").json()["data"]
    _upload(client, title="Bruchrechnung", folder_id=folder["id"])
    _upload(client, title="Geometrie",     folder_id=folder["id"])

    share = _create_folder_share(client, folder["id"]).json()["data"]

    index = pages_client.get(f"/f/{share['slug']}")
    assert index.status_code == 200
    body = index.text
    assert "Bruchrechnung" in body
    assert "Geometrie" in body
    assert "Mathe" in body


def test_no_share_404_on_pages_host(client, pages_client, completed_setup):
    """Folder ohne Share kann auf pages.X gar nicht aufgerufen werden."""
    folder = _create_folder(client, "Privat").json()["data"]
    # Es gibt kein Share, also keinen öffentlichen Slug — beliebiger Slug
    # muss 404 ergeben.
    r = pages_client.get(f"/f/{folder['id']}-doesnotexist")
    assert r.status_code == 404


def test_public_folder_redirects_from_share_host(client, completed_setup):
    """Public FolderShare auf share.X → 301 zu pages.X (Cookie-Isolation)."""
    folder = _create_folder(client, "Public").json()["data"]
    share = _create_folder_share(client, folder["id"]).json()["data"]
    r = client.get(f"/f/{share['slug']}", follow_redirects=False)
    assert r.status_code == 301
    assert r.headers["location"].startswith("https://pages.example.org/f/")


def test_owner_preview_folder(client, completed_setup):
    """Owner sieht /preview/f/{id} für privaten Folder ohne Share."""
    folder = _create_folder(client, "OwnerOnly").json()["data"]
    r = client.get(f"/preview/f/{folder['id']}")
    assert r.status_code == 200
    assert "OwnerOnly" in r.text


def test_public_index_only_lists_pages_with_public_share(
    client, pages_client, completed_setup
):
    """Im public Folder-Index erscheinen nur Pages mit mind. einer public Share."""
    folder = _create_folder(client, "Mix").json()["data"]
    _upload(client, title="Öffentlich",  folder_id=folder["id"], is_public=True)
    _upload(client, title="Geheim",       folder_id=folder["id"], is_public=False)
    share = _create_folder_share(client, folder["id"]).json()["data"]

    r = pages_client.get(f"/f/{share['slug']}")
    assert r.status_code == 200
    assert "Öffentlich" in r.text
    assert "Geheim" not in r.text


def test_custom_slug_collision_rejected(client, completed_setup):
    """Zweiter FolderShare mit demselben Custom-Slug → 409."""
    a = _create_folder(client, "A").json()["data"]
    b = _create_folder(client, "B").json()["data"]
    r1 = _create_folder_share(client, a["id"], custom_slug="mathe")
    assert r1.status_code == 201
    r2 = _create_folder_share(client, b["id"], custom_slug="mathe")
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "SLUG_TAKEN"
