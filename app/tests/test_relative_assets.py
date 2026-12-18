"""Relative Asset-Pfade in ZIP-Bündeln (Bug: fehlende Basis-URL).

Ein ZIP-Bündel liefert ``index.html`` samt Unterordnern aus. Referenziert
die HTML ein Asset relativ (``<link href="assets/style.css">``), löst der
Browser das gegen die **Basis-URL** des Dokuments auf. Unter ``/p/{slug}``
(ohne Trailing-Slash) ist diese Basis ``/p/`` — der Browser fordert also
``/p/assets/style.css`` an und landet auf einer fremden Slug-Route.

Diese Tests halten das erwartete Verhalten fest: die Auslieferung muss
eine Basis setzen, unter der relative Pfade auf den eigenen Slug zeigen.
"""
from __future__ import annotations

import io
import zipfile

INDEX_HTML = (
    b'<!doctype html><html><head>'
    b'<link rel="stylesheet" href="assets/style.css">'
    b'</head><body><h1>Bundle</h1>'
    b'<img src="img/logo.png"></body></html>'
)
STYLE_CSS = b"body { color: red; }"


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _bundle_zip() -> bytes:
    return _make_zip(
        {
            "index.html": INDEX_HTML,
            "assets/style.css": STYLE_CSS,
            "img/logo.png": b"\x89PNG\r\n\x1a\n",
        }
    )


def _upload(client, blob, *, filename="bundle.zip", is_public="true", title="Bundle"):
    return client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(blob), "application/zip")},
        data={"title": title, "is_public": is_public},
    )


def _first_share_slug(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]["slug"]


# --- Reproduktion des Bugs -------------------------------------------------

def test_zip_bundle_asset_reachable_under_own_slug(pages_client, client, completed_setup):
    """Das Asset ist unter dem korrekten, slug-relativen Pfad erreichbar."""
    r = _upload(client, _bundle_zip())
    assert r.status_code == 201, r.text
    slug = _first_share_slug(client, r.json()["data"]["id"])

    asset = pages_client.get(f"/p/{slug}/assets/style.css")
    assert asset.status_code == 200
    assert asset.content == STYLE_CSS


def test_browser_resolved_relative_path_resolves(pages_client, client, completed_setup):
    """Der Pfad, den der Browser tatsächlich anfordert, muss funktionieren.

    Ohne Trailing-Slash ist die Dokument-Basis von ``/p/{slug}`` gleich
    ``/p/`` — der Browser fordert ``/p/assets/style.css`` an. Damit das
    nicht ins Leere läuft, muss die Auslieferung entweder auf
    ``/p/{slug}/`` umleiten oder eine ``<base>``-URL setzen.
    """
    r = _upload(client, _bundle_zip())
    slug = _first_share_slug(client, r.json()["data"]["id"])

    doc = pages_client.get(f"/p/{slug}", follow_redirects=True)
    assert doc.status_code == 200

    # Die effektive Basis-URL des ausgelieferten Dokuments bestimmen.
    body = doc.text
    if "<base " in body:
        # Variante B: injiziertes <base href="...">
        base = body.split('<base href="', 1)[1].split('"', 1)[0]
    else:
        # Variante A: Redirect auf /p/{slug}/ — Basis ist der Request-Pfad
        # bis zum letzten "/".
        path = doc.url.path
        base = path.rsplit("/", 1)[0] + "/"

    resolved = base.rstrip("/") + "/assets/style.css"
    asset = pages_client.get(resolved, follow_redirects=True)
    assert asset.status_code == 200, (
        f"Relatives Asset nicht erreichbar: Browser fordert {resolved} an "
        f"(Dokument-URL: {doc.url})"
    )
    assert asset.content == STYLE_CSS


# --- Auslieferungsweg 1: public auf pages.X --------------------------------

def test_bundle_redirects_to_trailing_slash_on_pages_host(
    pages_client, client, completed_setup
):
    r = _upload(client, _bundle_zip())
    slug = _first_share_slug(client, r.json()["data"]["id"])

    hop = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert hop.status_code == 301
    assert hop.headers["location"] == f"/p/{slug}/"

    doc = pages_client.get(f"/p/{slug}/")
    assert doc.status_code == 200
    assert b"<h1>Bundle</h1>" in doc.content


# --- Auslieferungsweg 2: private auf share.X → signierte Vorschau ---------

def _follow_to_pages(pages_client, location: str) -> str:
    """``https://pages.example.org/pv/…`` → Pfad für den pages_client."""
    assert location.startswith("https://pages.example.org/pv/"), location
    return location.removeprefix("https://pages.example.org")


def test_private_bundle_redirects_on_share_host(client, pages_client, completed_setup):
    """Private Bündel laufen über ``pages.X/pv/{token}/`` — Assets relativ dazu."""
    r = _upload(client, _bundle_zip(), is_public="false", title="Privat")
    slug = _first_share_slug(client, r.json()["data"]["id"])

    hop = client.get(f"/p/{slug}", follow_redirects=False)
    assert hop.status_code == 302
    path = _follow_to_pages(pages_client, hop.headers["location"])
    assert path.endswith("/")

    doc = pages_client.get(path)
    assert doc.status_code == 200
    asset = pages_client.get(path + "assets/style.css")
    assert asset.status_code == 200
    assert asset.content == STYLE_CSS


def test_public_bundle_on_share_host_redirects_once(client, completed_setup):
    """share.X → pages.X bringt den Slash gleich mit (kein doppelter Hop)."""
    r = _upload(client, _bundle_zip())
    slug = _first_share_slug(client, r.json()["data"]["id"])

    hop = client.get(f"/p/{slug}", follow_redirects=False)
    assert hop.status_code == 301
    assert hop.headers["location"] == f"https://pages.example.org/p/{slug}/"


# --- Auslieferungsweg 3: Owner-Vorschau ------------------------------------

def test_owner_preview_bundle_redirects_and_serves_assets(
    client, pages_client, completed_setup
):
    r = _upload(client, _bundle_zip())
    page_id = r.json()["data"]["id"]

    hop = client.get(f"/preview/p/{page_id}", follow_redirects=False)
    assert hop.status_code == 302
    path = _follow_to_pages(pages_client, hop.headers["location"])

    doc = pages_client.get(path)
    assert doc.status_code == 200
    assert b"<h1>Bundle</h1>" in doc.content

    asset = pages_client.get(path + "assets/style.css")
    assert asset.status_code == 200
    assert asset.content == STYLE_CSS


# --- Auslieferungsweg 4: Ordner-Index --------------------------------------

def test_folder_index_link_reaches_bundle_with_assets(
    client, pages_client, completed_setup
):
    """Der Index verlinkt ``/p/{slug}``; von dort muss das Bündel tragen."""
    folder = client.post("/api/v1/folders", json={"name": "Kurs"}).json()["data"]
    r = client.post(
        "/api/v1/pages",
        files={"file": ("bundle.zip", io.BytesIO(_bundle_zip()), "application/zip")},
        data={"title": "Bundle", "is_public": "true", "folder_id": str(folder["id"])},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])
    folder_share = client.post(
        f"/api/v1/folders/{folder['id']}/shares",
        json={"name": "Standard", "is_public": True},
    ).json()["data"]

    index = pages_client.get(f"/f/{folder_share['slug']}")
    assert index.status_code == 200
    assert f'/p/{slug}"' in index.text

    doc = pages_client.get(f"/p/{slug}", follow_redirects=True)
    assert doc.status_code == 200
    assert doc.url.path == f"/p/{slug}/"
    assert pages_client.get(f"/p/{slug}/assets/style.css").status_code == 200


# --- Keine Änderung für Einzeldatei-Uploads --------------------------------

def test_single_file_upload_still_served_without_redirect(
    pages_client, client, completed_setup
):
    """Einzeldatei-Uploads (nur ``index.html``) bleiben unverändert."""
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Solo</h1>"), "text/html")},
        data={"title": "Solo", "is_public": "true"},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])

    doc = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert doc.status_code == 200
    assert b"<h1>Solo</h1>" in doc.content


def test_zip_without_assets_not_redirected(pages_client, client, completed_setup):
    """Ein ZIP ohne Assets hat nichts relativ aufzulösen — kein Redirect."""
    r = _upload(client, _make_zip({"index.html": b"<h1>Nur Index</h1>"}))
    slug = _first_share_slug(client, r.json()["data"]["id"])

    doc = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert doc.status_code == 200


def test_pdf_upload_not_redirected(pages_client, client, completed_setup):
    r = client.post(
        "/api/v1/pages",
        files={"file": ("skript.pdf", io.BytesIO(b"%PDF-1.4\n"), "application/pdf")},
        data={"title": "Skript", "is_public": "true"},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])

    doc = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert doc.status_code == 200
    assert doc.headers["content-type"].startswith("application/pdf")


# --- Neue Version, gleicher Link: nichts Altes aus dem Browser-Speicher ----

def test_files_must_be_revalidated(pages_client, client, completed_setup):
    """PDF und Bündel-Assets tragen ``no-cache``.

    Ohne Vorgabe hält der Browser eine Datei nach eigenem Ermessen vor; nach
    „Neue Version hochladen“ blieb unter demselben Link das alte PDF stehen.
    """
    r = client.post(
        "/api/v1/pages",
        files={"file": ("skript.pdf", io.BytesIO(b"%PDF-1.4\n"), "application/pdf")},
        data={"title": "Skript", "is_public": "true"},
    )
    slug = _first_share_slug(client, r.json()["data"]["id"])
    assert pages_client.get(f"/p/{slug}").headers["cache-control"] == "no-cache"

    r = _upload(client, _bundle_zip())
    slug = _first_share_slug(client, r.json()["data"]["id"])
    for asset in ("assets/style.css", "img/logo.png"):
        got = pages_client.get(f"/p/{slug}/{asset}")
        assert got.status_code == 200
        assert got.headers["cache-control"] == "no-cache", asset


def test_owner_preview_assets_must_be_revalidated(client, pages_client, completed_setup):
    """Auch die eigene Vorschau zeigt nach einer neuen Version die neue Datei."""
    r = _upload(client, _bundle_zip())
    hop = client.get(f"/preview/p/{r.json()['data']['id']}", follow_redirects=False)
    path = _follow_to_pages(pages_client, hop.headers["location"])

    asset = pages_client.get(path + "assets/style.css")
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "no-cache"


# --- Access-Log: Redirect darf nicht doppelt zählen ------------------------

def test_bundle_access_counted_once(pages_client, client, completed_setup, db):
    """Ein Seitenaufruf = ein Zugriff; Assets zählen weiterhin nicht mit."""
    from app.models import Page

    r = _upload(client, _bundle_zip())
    page_id = r.json()["data"]["id"]
    slug = _first_share_slug(client, page_id)

    pages_client.get(f"/p/{slug}", follow_redirects=True)
    pages_client.get(f"/p/{slug}/assets/style.css")
    pages_client.get(f"/p/{slug}/img/logo.png")

    db.expire_all()
    assert db.get(Page, page_id).downloads == 1


# --- Passwort-Gate bleibt vor der Umleitung --------------------------------

def test_password_protected_bundle_unlocks_and_serves_assets(
    pages_client, client, completed_setup
):
    r = _upload(client, _bundle_zip())
    page_id = r.json()["data"]["id"]
    share = client.post(
        f"/api/v1/pages/{page_id}/shares",
        json={"name": "Sicher", "is_public": True, "password": "geheim-1234"},
    ).json()["data"]
    slug = share["slug"]

    gate = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert gate.status_code == 401

    unlock = pages_client.post(
        f"/p/{slug}/unlock", data={"password": "geheim-1234"}, follow_redirects=True
    )
    assert unlock.status_code == 200
    assert b"<h1>Bundle</h1>" in unlock.content
    assert unlock.url.path == f"/p/{slug}/"

    asset = pages_client.get(f"/p/{slug}/assets/style.css")
    assert asset.status_code == 200
