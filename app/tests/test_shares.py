"""Page-Shares + Folder-Shares: CRUD, Limit, Slug-Konflikt, Public-Routing.

Seit Migration 0011 trägt die Page/der Folder selbst keine Sharing-Felder
mehr. Diese Tests prüfen die neue ``PageShare``/``FolderShare``-Resource.
"""
from __future__ import annotations

import io

from sqlalchemy import select

from app.models import FolderShare, PageShare
from app.schemas.share import MAX_SHARES_PER_ITEM
from app.services import shares as shares_service


# --- Helpers ----------------------------------------------------------------

def _upload(client, *, title="Demo", is_public="true"):
    files = {"file": ("index.html", io.BytesIO(b"<h1>Hi</h1>"), "text/html")}
    return client.post(
        "/api/v1/pages",
        files=files,
        data={"title": title, "is_public": is_public},
    ).json()["data"]


def _new_folder(client, name="Klasse 9a"):
    return client.post("/api/v1/folders", json={"name": name}).json()["data"]


# --- Page-Share-CRUD --------------------------------------------------------

def test_upload_creates_default_share(client, completed_setup):
    page = _upload(client)
    shares = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"]
    assert len(shares) == 1
    assert shares[0]["name"] == "Standard"
    assert shares[0]["is_public"] is True


def test_create_multiple_page_shares(client, completed_setup):
    page = _upload(client)
    r = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "Klasse 9a", "is_public": True, "password": "geheim"},
    )
    assert r.status_code == 201, r.text
    share = r.json()["data"]
    assert share["name"] == "Klasse 9a"
    assert share["has_password"] is True
    assert share["slug"]

    shares = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"]
    assert len(shares) == 2


def test_share_custom_slug_conflict(client, completed_setup):
    page = _upload(client)
    r1 = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "A", "custom_slug": "my-page"},
    )
    assert r1.status_code == 201, r1.text
    r2 = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "B", "custom_slug": "my-page"},
    )
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "SLUG_TAKEN"


def test_custom_slug_cannot_shadow_random_slug(client, db, completed_setup):
    """Ein custom_slug darf nicht den Zufalls-slug einer fremden Share treffen.

    Sonst würde der Resolver (or_(slug, custom_slug)) zwei Zeilen finden und
    /p/<slug> mit HTTP 500 quittieren. Uniqueness muss über BEIDE Spalten greifen.
    """
    page = _upload(client)
    sid = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]["id"]
    # Zufalls-slug der Default-Share auf einen bekannten, alphanumerischen Wert setzen
    db.get(PageShare, sid).slug = "fixedslug1"
    db.commit()
    r = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "Kollision", "custom_slug": "fixedslug1"},
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "SLUG_TAKEN"


def test_resolver_prefers_custom_slug_on_collision(client, db, completed_setup):
    """Altbestand-Schutz: treffen zwei lebende Shares denselben Pfad (eine per
    Zufalls-slug, eine per custom_slug), darf der Resolver nicht 500'en, sondern
    liefert deterministisch den deliberate custom_slug-Treffer.
    """
    page = _upload(client)
    default = db.execute(
        select(PageShare).where(PageShare.page_id == page["id"])
    ).scalars().one()
    # Default-Share spielt die "Zufalls-slug"-Rolle …
    default.slug = "collide"
    default.custom_slug = None
    # … und eine zweite Share kollidiert per custom_slug (direkt eingefügt,
    # umgeht bewusst die jetzt greifende Eingangs-Validierung).
    db.add(PageShare(
        page_id=page["id"], user_id=default.user_id, name="Custom",
        slug="randomxy0", custom_slug="collide", is_public=True,
    ))
    db.commit()

    found = shares_service.find_page_share_by_slug(db, "collide")
    assert found is not None
    assert found.custom_slug == "collide"  # custom_slug gewinnt, kein MultipleResultsFound


def test_page_share_limit(client, completed_setup):
    page = _upload(client)
    # Default-Share + (MAX-1) = MAX
    for i in range(MAX_SHARES_PER_ITEM - 1):
        r = client.post(
            f"/api/v1/pages/{page['id']}/shares",
            json={"name": f"Share {i}"},
        )
        assert r.status_code == 201, r.text
    # Eine weitere übersteigt das Limit
    over = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "über-Limit"},
    )
    assert over.status_code == 409
    assert over.json()["error"]["code"] == "SHARE_LIMIT_REACHED"


def test_update_and_delete_page_share(client, completed_setup):
    page = _upload(client)
    share = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "Klasse 9a", "is_public": True, "password": "geheim"},
    ).json()["data"]
    sid = share["id"]

    # Update name + is_public
    r = client.put(f"/api/v1/page-shares/{sid}", json={"name": "Eltern", "is_public": False})
    assert r.status_code == 200, r.text
    updated = r.json()["data"]
    assert updated["name"] == "Eltern"
    assert updated["is_public"] is False

    # Passwort entfernen (leerer String)
    r2 = client.put(f"/api/v1/page-shares/{sid}", json={"password": ""})
    assert r2.status_code == 200
    assert r2.json()["data"]["has_password"] is False

    # Löschen
    r3 = client.delete(f"/api/v1/page-shares/{sid}")
    assert r3.status_code == 204
    # Liste enthält nur noch die Default-Share
    shares = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"]
    assert len(shares) == 1


# --- Folder-Share-CRUD ------------------------------------------------------

def test_folder_has_no_default_share(client, completed_setup):
    folder = _new_folder(client, "Mathe")
    shares = client.get(f"/api/v1/folders/{folder['id']}/shares").json()["data"]
    assert shares == []


def test_create_folder_share(client, completed_setup):
    folder = _new_folder(client)
    r = client.post(
        f"/api/v1/folders/{folder['id']}/shares",
        json={"name": "Klasse 9a", "is_public": True},
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["name"] == "Klasse 9a"


def test_folder_custom_slug_cannot_shadow_random_slug(client, db, completed_setup):
    """Wie test_custom_slug_cannot_shadow_random_slug, aber für Folder-Shares."""
    folder = _new_folder(client)
    s1 = client.post(
        f"/api/v1/folders/{folder['id']}/shares",
        json={"name": "A", "is_public": True},
    ).json()["data"]
    db.get(FolderShare, s1["id"]).slug = "folderfix1"
    db.commit()
    r = client.post(
        f"/api/v1/folders/{folder['id']}/shares",
        json={"name": "B", "custom_slug": "folderfix1"},
    )
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "SLUG_TAKEN"


# --- Public-Routing --------------------------------------------------------

def test_pages_host_serves_public_share(pages_client, client, completed_setup):
    """Ein public Share-Slug wird auf pages.X ausgeliefert."""
    page = _upload(client, is_public="true")
    shares = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"]
    slug = shares[0]["custom_slug"] or shares[0]["slug"]

    # pages_client hat KEIN Session-Cookie — Public-Aufruf
    r = pages_client.get(f"/p/{slug}")
    assert r.status_code == 200
    assert "<h1>Hi</h1>" in r.text


def test_pages_host_404_for_private_share(pages_client, client, completed_setup):
    """Eine Share mit is_public=false wird auf pages.X NICHT ausgeliefert."""
    page = _upload(client, is_public="false")
    shares = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"]
    slug = shares[0]["slug"]
    r = pages_client.get(f"/p/{slug}")
    assert r.status_code == 404


def test_share_host_redirects_public_to_pages_host(client, completed_setup):
    """share.X mit public Share → 301 zu pages.X."""
    page = _upload(client, is_public="true")
    shares = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"]
    slug = shares[0]["slug"]
    r = client.get(f"/p/{slug}", follow_redirects=False)
    assert r.status_code == 301
    assert "pages.example.org" in r.headers["location"]


def test_owner_preview_route(client, completed_setup):
    """Owner sieht eine private Page ohne Share via /preview/p/{id}."""
    page = _upload(client, is_public="false")
    hop = client.get(f"/preview/p/{page['id']}", follow_redirects=False)
    assert hop.status_code == 302
    assert hop.headers["location"].startswith("https://pages.example.org/pv/")
    r = client.get(hop.headers["location"])
    assert r.status_code == 200
    assert "<h1>Hi</h1>" in r.text


def test_owner_preview_requires_session(pages_client, client, completed_setup):
    """pages_client hat keine Session — /preview muss 404 antworten."""
    page = _upload(client, is_public="false")
    r = pages_client.get(f"/preview/p/{page['id']}")
    assert r.status_code == 404


def test_password_gate_pages_host(pages_client, client, completed_setup):
    """Share mit Passwort → 401 ohne Unlock-Cookie, 200 nach Unlock."""
    page = _upload(client, is_public="true")
    # Zweite Share mit Passwort
    share = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "Sicher", "is_public": True, "password": "geheim"},
    ).json()["data"]
    slug = share["slug"]

    r = pages_client.get(f"/p/{slug}")
    assert r.status_code == 401
    assert "Passwort" in r.text

    r2 = pages_client.post(
        f"/p/{slug}/unlock",
        data={"password": "geheim"},
        follow_redirects=False,
    )
    assert r2.status_code == 303
    assert f"unlock_s_{share['id']}" in r2.headers.get("set-cookie", "")
