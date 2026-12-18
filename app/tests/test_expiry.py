"""Ablaufdatum + Default-365d-Logik + Visibility-Service.

Seit Migration 0011 (Multi-Share) gehört ``expires_at`` zur
``PageShare``/``FolderShare``, nicht mehr zum Item selbst.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _upload(client, *, title="Page", folder_id=None, is_public=True):
    files = {"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")}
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


def _page_share(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]


def _set_share_expired(db, model, share_id):
    obj = db.query(model).filter(model.id == share_id).first()
    obj.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    return obj


# ---------------------------------------------------------------------------
# Default-365d-Verhalten beim Create
# ---------------------------------------------------------------------------

def test_default_share_has_365d_expiry(client, completed_setup):
    """Default-Share auf neuer Page hat ~365d Ablauf."""
    page = _upload(client, title="Default-Ablauf").json()["data"]
    share = _page_share(client, page["id"])
    assert share["expires_at"] is not None

    expires = datetime.fromisoformat(share["expires_at"].replace("Z", "+00:00"))
    diff_days = (expires - datetime.now(timezone.utc)).days
    assert 363 <= diff_days <= 365, f"Erwartete ~365 Tage, war {diff_days}"


def test_explicit_expires_at_on_share_create(client, completed_setup):
    """Beim Anlegen einer manuellen Share kann ``expires_at`` mitgegeben werden."""
    page = _upload(client).json()["data"]
    explicit = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    r = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "Kurz", "expires_at": explicit},
    )
    assert r.status_code == 201
    got = datetime.fromisoformat(r.json()["data"]["expires_at"].replace("Z", "+00:00"))
    expected = datetime.fromisoformat(explicit)
    assert abs((got - expected).total_seconds()) < 2


def test_folder_share_has_default_365d(client, completed_setup):
    folder = _create_folder(client, "Mathe").json()["data"]
    share = _create_folder_share(client, folder["id"]).json()["data"]
    assert share["expires_at"] is not None
    diff_days = (
        datetime.fromisoformat(share["expires_at"].replace("Z", "+00:00"))
        - datetime.now(timezone.utc)
    ).days
    assert 363 <= diff_days <= 365


# ---------------------------------------------------------------------------
# Update auf "unbegrenzt"
# ---------------------------------------------------------------------------

def test_update_share_to_unlimited(client, completed_setup):
    """PUT mit ``expires_at=null`` räumt das Ablaufdatum ab."""
    page = _upload(client).json()["data"]
    share = _page_share(client, page["id"])
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"expires_at": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["expires_at"] is None


# ---------------------------------------------------------------------------
# Abgelaufen → 410
# ---------------------------------------------------------------------------

def test_expired_share_returns_410(client, pages_client, completed_setup, db):
    from app.models import PageShare
    page = _upload(client, title="LaeuftAb").json()["data"]
    share = _page_share(client, page["id"])
    _set_share_expired(db, PageShare, share["id"])

    r = pages_client.get(f"/p/{share['slug']}")
    assert r.status_code == 410
    body = r.text
    assert "Nicht mehr verfügbar" in body
    assert "LaeuftAb" not in body  # Owner-/Titel-Leak verhindern


def test_expired_folder_share_returns_410(client, pages_client, completed_setup, db):
    from app.models import FolderShare
    folder = _create_folder(client, "Mathe").json()["data"]
    share = _create_folder_share(client, folder["id"]).json()["data"]
    _set_share_expired(db, FolderShare, share["id"])

    r = pages_client.get(f"/f/{share['slug']}")
    assert r.status_code == 410
    assert "Nicht mehr verfügbar" in r.text


# ---------------------------------------------------------------------------
# Visibility-Service direkt
# ---------------------------------------------------------------------------

def test_visibility_get_expiring_soon_window(client, completed_setup, db):
    from app.models import PageShare, User
    from app.services import visibility

    p1 = _upload(client, title="In3Tagen").json()["data"]
    p2 = _upload(client, title="In20Tagen").json()["data"]
    p3 = _upload(client, title="Unbegrenzt").json()["data"]

    now = datetime.now(timezone.utc)
    db.query(PageShare).filter(PageShare.page_id == p1["id"]).first().expires_at = (
        now + timedelta(days=3)
    )
    db.query(PageShare).filter(PageShare.page_id == p2["id"]).first().expires_at = (
        now + timedelta(days=20)
    )
    db.query(PageShare).filter(PageShare.page_id == p3["id"]).first().expires_at = None
    db.commit()

    user = db.query(User).filter(User.email == "admin@example.com").first()
    items = visibility.get_expiring_soon(db, user.id, days=14, limit=5)
    titles = [s.item_title for s in items]
    assert "In3Tagen" in titles
    assert "In20Tagen" not in titles
    assert "Unbegrenzt" not in titles


def test_visibility_get_all_shares_sorting(client, completed_setup, db):
    from app.models import PageShare, User
    from app.services import visibility

    p_expired = _upload(client, title="Schon-weg").json()["data"]
    p_soon = _upload(client, title="In-5-Tagen").json()["data"]
    p_far = _upload(client, title="In-100-Tagen").json()["data"]
    p_unlimited = _upload(client, title="Unbegrenzt").json()["data"]

    now = datetime.now(timezone.utc)
    db.query(PageShare).filter(PageShare.page_id == p_expired["id"]).first().expires_at = (
        now - timedelta(days=2)
    )
    db.query(PageShare).filter(PageShare.page_id == p_soon["id"]).first().expires_at = (
        now + timedelta(days=5)
    )
    db.query(PageShare).filter(PageShare.page_id == p_far["id"]).first().expires_at = (
        now + timedelta(days=100)
    )
    db.query(PageShare).filter(PageShare.page_id == p_unlimited["id"]).first().expires_at = None
    db.commit()

    user = db.query(User).filter(User.email == "admin@example.com").first()
    items = visibility.get_all_shares(db, user.id)
    titles = [s.item_title for s in items]
    # Abgelaufene zuerst (älteste zuerst), dann aufsteigend, Unbegrenzte zuletzt
    assert titles == ["Schon-weg", "In-5-Tagen", "In-100-Tagen", "Unbegrenzt"]
