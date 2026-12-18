"""Struktur-Import: ZIP → virtuelle Ordner + je HTML eine Page.

Gegenstück zu ``test_storage.py`` (Einzel-ZIP = eine Page). Hier wird die
komplette Ordnerstruktur gespiegelt und jede HTML-Datei zu einer eigenen
Page.
"""
from __future__ import annotations

import io
import zipfile


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _import_zip(client, blob: bytes, target_folder_id=None):
    data = {}
    if target_folder_id is not None:
        data["target_folder_id"] = str(target_folder_id)
    return client.post(
        "/api/v1/imports/zip",
        files={"file": ("site.zip", io.BytesIO(blob), "application/zip")},
        data=data,
    )


def test_structure_import_mirrors_folders(client, completed_setup, db):
    """Verschachtelte Ordner werden 1:1 gespiegelt, jede HTML wird eine Page."""
    from app.models import Folder, Page

    blob = _make_zip(
        {
            "kapitel1/a.html": b"<title>Seite A</title>",
            "kapitel1/b.html": b"<h1>B</h1>",
            "kapitel1/unter/c.html": b"<title>C tief</title>",
            "kapitel2/d.html": b"<h1>D</h1>",
            "root.html": b"<h1>Root</h1>",
        }
    )
    r = _import_zip(client, blob)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["pages_created"] == 5
    assert d["folders_created"] == 3  # kapitel1, kapitel1/unter, kapitel2

    assert db.query(Folder).count() == 3
    assert db.query(Page).count() == 5

    # Titel: aus <title>-Tag, Fallback = Dateiname ohne Endung.
    titles = {p.title for p in db.query(Page).all()}
    assert "Seite A" in titles
    assert "C tief" in titles
    assert "root" in titles

    # 'unter' muss Kind von 'kapitel1' sein.
    k1 = db.query(Folder).filter(Folder.name == "kapitel1").first()
    unter = db.query(Folder).filter(Folder.name == "unter").first()
    assert unter is not None and unter.parent_id == k1.id

    # Jede Seite bekommt wie beim Hochladen eine öffentliche Standard-Freigabe
    # mit eigenem Slug.
    from app.models import PageShare

    shares = db.query(PageShare).all()
    assert len(shares) == 5 and all(s.is_public and s.name == "Standard" for s in shares)
    assert len({s.slug for s in shares}) == 5


def test_structure_import_skips_non_html(client, completed_setup, db):
    from app.models import Page

    blob = _make_zip(
        {
            "a.html": b"<h1>A</h1>",
            "assets/style.css": b"body{}",
            "img/logo.png": b"\x89PNG",
        }
    )
    r = _import_zip(client, blob)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["pages_created"] == 1
    assert len(d["skipped"]) == 2
    assert db.query(Page).count() == 1


def test_structure_import_no_html_rejected(client, completed_setup):
    blob = _make_zip({"readme.txt": b"hi", "a.css": b"x"})
    r = _import_zip(client, blob)
    assert r.status_code == 422
    assert "html" in r.json()["error"]["message"].lower()


def test_structure_import_slip_rejected(client, completed_setup):
    """`../`-Pfade müssen abgelehnt werden (ZIP-Slip-Schutz)."""
    blob = _make_zip({"a.html": b"<h1>a</h1>", "../escape.html": b"x"})
    r = _import_zip(client, blob)
    assert r.status_code == 422


def test_structure_import_into_target_folder(client, completed_setup, db):
    """Import landet als Teilbaum unter dem gewählten Ziel-Ordner."""
    from app.models import Folder

    rf = client.post("/api/v1/folders", json={"name": "Ziel"})
    assert rf.status_code == 201, rf.text
    target_id = rf.json()["data"]["id"]

    blob = _make_zip({"sub/a.html": b"<h1>a</h1>"})
    r = _import_zip(client, blob, target_folder_id=target_id)
    assert r.status_code == 200, r.text

    sub = db.query(Folder).filter(Folder.name == "sub").first()
    assert sub is not None and sub.parent_id == target_id


def test_structure_import_non_zip_rejected(client, completed_setup):
    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("a.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
        data={},
    )
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"


def test_structure_import_macosx_ignored(client, completed_setup, db):
    """macOS-Resource-Forks erzeugen weder Pages noch 'skipped'-Lärm."""
    from app.models import Page

    blob = _make_zip(
        {
            "a.html": b"<h1>A</h1>",
            "__MACOSX/._a.html": b"junk",
            "._a.html": b"junk",
        }
    )
    r = _import_zip(client, blob)
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["pages_created"] == 1
    assert d["skipped"] == []
    assert db.query(Page).count() == 1


def test_structure_import_fills_privacy_report(client, completed_setup, db):
    """Struktur-Import läuft über write_new_version — jede Seite bekommt ihren Bericht."""
    from app.models import Page, PageVersion

    blob = _make_zip(
        {
            "a.html": b'<title>A</title><script src="https://www.googletagmanager.com/gtag/js"></script>',
            "b.html": b"<title>B</title><p>lokal</p>",
        }
    )
    r = _import_zip(client, blob)
    assert r.status_code in (200, 201), r.text
    db.expire_all()
    levels = {
        title: pv.privacy_report["level"]
        for title, pv in db.query(Page.title, PageVersion).join(
            PageVersion, PageVersion.page_id == Page.id
        )
    }
    assert levels == {"A": "alert", "B": "ok"}
