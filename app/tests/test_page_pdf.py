"""„Als PDF speichern“ je Seite (services/page_pdf.py, Migration 0050).


- Der Schalter steckt an der Seite, Vorgabe aus; ``PUT`` setzt und löscht ihn
- Das Skript-Tag kommt nur bei eingeschaltetem Schalter in die Seite, in jede
  HTML-Datei eines Bündels, und auch in die Vorschau der Lehrkraft
- Mit „Eingaben speichern“ stehen beide Skripte drin, der PDF-Knopf gestapelt
- Paket-Export und -Import nehmen den Schalter mit
"""
from __future__ import annotations

import io
import zipfile
from urllib.parse import urlsplit

import pytest
from fastapi.testclient import TestClient

from app.models import Page
from app.services import responses as responses_service
from app.services import settings as settings_repo

HTML = b"<!doctype html><html><head><title>T</title></head><body><input name='a'></body></html>"
PDF_TAG = b"/static/js/htmlshare-print.js"
DATA_TAG = b"/static/js/htmlshare-data.js"


# --- Helfer -----------------------------------------------------------------

def _upload(client, body=HTML, *, filename="index.html", mime="text/html"):
    r = client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(body), mime)},
        data={"title": "Demo", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _share(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]


def _set_pdf(client, page_id, value):
    r = client.put(f"/api/v1/pages/{page_id}", json={"pdf_enabled": value})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _bundle(names=("index.html", "teil2.html", "bild.png")) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in names:
            zf.writestr(name, HTML if name.endswith(".html") else b"\x89PNG\r\n")
    return buf.getvalue()


# --- Schalter und API -------------------------------------------------------

def test_default_is_off(client: TestClient, completed_setup):
    page = _upload(client)
    assert page["pdf_enabled"] is False


def test_put_sets_and_clears(client: TestClient, completed_setup, db):
    page = _upload(client)
    assert _set_pdf(client, page["id"], True)["pdf_enabled"] is True
    db.expire_all()
    assert db.get(Page, page["id"]).pdf_enabled is True

    assert _set_pdf(client, page["id"], False)["pdf_enabled"] is False
    db.expire_all()
    assert db.get(Page, page["id"]).pdf_enabled is False


def test_other_fields_keep_the_switch(client: TestClient, completed_setup):
    """Ein Umbenennen darf den Knopf nicht ausschalten (Partial-Update)."""
    page = _upload(client)
    _set_pdf(client, page["id"], True)
    r = client.put(f"/api/v1/pages/{page['id']}", json={"title": "Neuer Titel"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["pdf_enabled"] is True


# --- Auslieferung -----------------------------------------------------------

def test_tag_only_when_enabled(client: TestClient, pages_client, completed_setup):
    page = _upload(client)
    slug = _share(client, page["id"])["slug"]

    assert PDF_TAG not in pages_client.get(f"/p/{slug}").content

    _set_pdf(client, page["id"], True)
    body = pages_client.get(f"/p/{slug}").content
    assert PDF_TAG in body
    # Ohne Eingaben-Skript steht der Knopf unten rechts, also nicht gestapelt.
    assert b'data-hs-stack' not in body


def test_tag_in_every_html_of_a_bundle(client: TestClient, pages_client, completed_setup):
    page = _upload(client, _bundle(), filename="seite.zip", mime="application/zip")
    _set_pdf(client, page["id"], True)
    slug = _share(client, page["id"])["slug"]

    assert PDF_TAG in pages_client.get(f"/p/{slug}/").content
    assert PDF_TAG in pages_client.get(f"/p/{slug}/teil2.html").content
    # In ein Bild wird nichts eingesetzt.
    assert PDF_TAG not in pages_client.get(f"/p/{slug}/bild.png").content


def test_stacked_with_responses(client: TestClient, pages_client, completed_setup, db):
    settings_repo.set_value(db, "responses_enabled", True)
    db.commit()
    page = _upload(client)
    _set_pdf(client, page["id"], True)
    share = _share(client, page["id"])
    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "resume"})
    assert r.status_code == 200, r.text

    body = pages_client.get(f"/p/{share['slug']}").content
    assert DATA_TAG in body
    assert PDF_TAG in body
    assert b'data-hs-stack="1"' in body
    # Das Eingaben-Skript muss vor der Seite laufen und steht deshalb zuerst.
    assert body.index(DATA_TAG) < body.index(PDF_TAG)


def test_owner_preview_has_the_button(client: TestClient, pages_client, completed_setup):
    """Die Lehrkraft soll das Blatt in der Vorschau prüfen können."""
    page = _upload(client)
    _set_pdf(client, page["id"], True)
    r = client.get(f"/preview/p/{page['id']}", follow_redirects=False)
    if r.status_code in (301, 302):
        # Signierte Vorschau: der Weg geht über pages.X/pv/{token}/
        path = urlsplit(r.headers["location"]).path
        r = pages_client.get(path, follow_redirects=True)
    assert r.status_code == 200, r.text
    assert PDF_TAG in r.content


def test_scorm_player_without_the_button(client: TestClient, pages_client, completed_setup, db):
    """SCORM hat seine eigene Abspielseite — dort kein PDF-Knopf."""
    page = _upload(client)
    db.expire_all()
    row = db.get(Page, page["id"])
    row.kind = "scorm"
    row.pdf_enabled = True
    db.commit()
    slug = _share(client, page["id"])["slug"]
    assert PDF_TAG not in pages_client.get(f"/p/{slug}").content


def test_cache_headers_unchanged(client: TestClient, pages_client, completed_setup):
    """Das Tag ist statisch — anders als beim Eingaben-Skript kein no-store."""
    page = _upload(client)
    _set_pdf(client, page["id"], True)
    slug = _share(client, page["id"])["slug"]
    r = pages_client.get(f"/p/{slug}")
    assert "no-store" not in r.headers.get("cache-control", "")


# --- Paket ------------------------------------------------------------------

def test_package_carries_the_switch(client: TestClient, completed_setup, db):
    page = _upload(client)
    _set_pdf(client, page["id"], True)

    r = client.post("/api/v1/exports", json={"page_ids": [page["id"]]})
    assert r.status_code == 200, r.text
    blob = r.content

    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(blob), "application/zip")},
    )
    assert r.status_code in (200, 201), r.text

    db.expire_all()
    copies = [p for p in db.query(Page).all() if p.id != page["id"]]
    assert copies, "Import hat keine Seite angelegt"
    assert all(p.pdf_enabled for p in copies)
