"""Papierkorb-Flow: Delete -> Restore -> Purge.

Pages werden seit Migration 0011 über ihre ``id`` adressiert.
"""
from __future__ import annotations

import io


def _upload(client, title="Page"):
    return client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
        data={"title": title, "is_public": "true"},
    ).json()["data"]


def test_soft_delete_visible_in_trash(client, completed_setup):
    page = _upload(client, "Bald weg")
    pid = page["id"]
    client.delete(f"/api/v1/pages/{pid}")
    assert len(client.get("/api/v1/pages").json()["data"]) == 0
    trash = client.get("/api/v1/pages?deleted=true").json()["data"]
    assert len(trash) == 1
    assert trash[0]["id"] == pid


def test_restore_brings_page_back(client, completed_setup, db):
    from app.models import Page

    page = _upload(client, "Comeback")
    pid = page["id"]
    client.delete(f"/api/v1/pages/{pid}")
    r = client.post(f"/api/v1/pages/{pid}/restore")
    assert r.status_code == 200
    normal = client.get("/api/v1/pages").json()["data"]
    assert any(p["id"] == pid for p in normal)
    row = db.query(Page).filter(Page.id == pid).first()
    assert row.deleted_at is None


def test_purge_removes_completely(client, completed_setup, db):
    from app.models import Page

    page = _upload(client, "Endgültig")
    pid = page["id"]
    client.delete(f"/api/v1/pages/{pid}")
    r = client.delete(f"/api/v1/pages/{pid}?purge=true")
    assert r.status_code == 204
    trash = client.get("/api/v1/pages?deleted=true").json()["data"]
    assert all(p["id"] != pid for p in trash)
    assert db.query(Page).filter(Page.id == pid).first() is None


def test_restore_fails_on_active_page(client, completed_setup):
    """Eine NICHT gelöschte Page lässt sich nicht restoren — 409."""
    page = _upload(client, "Aktiv")
    r = client.post(f"/api/v1/pages/{page['id']}/restore")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "PAGE_NOT_DELETED"
