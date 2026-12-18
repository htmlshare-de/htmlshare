"""Inhalts-Pakete (``*.htmlshare.zip``): Export → Import, auch kontoübergreifend.

Geprüft wird der Rundlauf (Struktur, Dateien, Titelbild), was bewusst
**nicht** mitwandert (Freigaben, ältere Versionen) und dass manipulierte
Pakete vor dem ersten Schreibzugriff abgewiesen werden.
"""
from __future__ import annotations

import hashlib
import io
import json
import zipfile

INDEX_HTML = b'<!doctype html><link rel="stylesheet" href="css/s.css"><h1>Bundle</h1>'
STYLE = b"h1{color:red}"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _upload_bundle(client, title="Bruchrechnen", folder_id=None):
    data = {"title": title, "is_public": "true"}
    if folder_id is not None:
        data["folder_id"] = str(folder_id)
    r = client.post(
        "/api/v1/pages",
        files={"file": ("b.zip", io.BytesIO(_zip({"index.html": INDEX_HTML, "css/s.css": STYLE})), "application/zip")},
        data=data,
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _upload_html(client, title, folder_id=None, body=b"<h1>x</h1>"):
    data = {"title": title, "is_public": "false"}
    if folder_id is not None:
        data["folder_id"] = str(folder_id)
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(body), "text/html")},
        data=data,
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _folder(client, name, parent_id=None):
    body = {"name": name}
    if parent_id is not None:
        body["parent_id"] = parent_id
    r = client.post("/api/v1/folders", json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _import(client, blob, target_folder_id=None):
    data = {} if target_folder_id is None else {"target_folder_id": str(target_folder_id)}
    return client.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(blob), "application/zip")},
        data=data,
    )


def _manifest(blob: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return json.loads(zf.read("manifest.json"))


def _rewrite(blob: bytes, *, manifest=None, drop=(), add=None, replace=None) -> bytes:
    """Paket gezielt manipulieren (für die Abweisungs-Tests)."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            if info.filename in drop:
                continue
            if info.filename == "manifest.json" and manifest is not None:
                dst.writestr("manifest.json", json.dumps(manifest))
            elif replace and info.filename in replace:
                dst.writestr(info.filename, replace[info.filename])
            else:
                dst.writestr(info, src.read(info))
        for name, content in (add or {}).items():
            dst.writestr(name, content)
    return out.getvalue()


# --- Export ---------------------------------------------------------------

def test_export_page_contains_manifest_files_and_cover(client, completed_setup):
    page = _upload_bundle(client)
    client.post(
        f"/api/v1/pages/{page['id']}/cover",
        files={"file": ("c.png", io.BytesIO(PNG), "image/png")},
    )
    r = client.get(f"/api/v1/pages/{page['id']}/export")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert "Bruchrechnen.htmlshare.zip" in r.headers["content-disposition"]

    m = _manifest(r.content)
    assert m["format"] == "htmlshare-package" and m["format_version"] == 1
    assert m["exported_by"] == "Anna Admin"
    (item,) = m["items"]
    assert item["type"] == "page" and item["path"] == "Bruchrechnen"
    assert item["entry_file"] == "index.html"
    assert {f["path"] for f in item["files"]} == {"index.html", "css/s.css"}
    assert item["files"][0]["sha256"] == hashlib.sha256(
        {"index.html": INDEX_HTML, "css/s.css": STYLE}[item["files"][0]["path"]]
    ).hexdigest()
    assert item["cover"] == ".htmlshare/covers/p1.png"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert zf.read("Bruchrechnen/css/s.css") == STYLE
        assert zf.read(".htmlshare/covers/p1.png") == PNG


def test_export_only_active_version(client, completed_setup):
    page = _upload_html(client, "Quiz", body=b"<h1>alt</h1>")
    client.post(
        f"/api/v1/pages/{page['id']}/upload",
        files={"file": ("index.html", io.BytesIO(b"<h1>neu</h1>"), "text/html")},
    )
    blob = client.get(f"/api/v1/pages/{page['id']}/export").content
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        assert zf.read("Quiz/index.html") == b"<h1>neu</h1>"


def test_export_folder_recursive_skips_trash(client, completed_setup):
    root = _folder(client, "Mathe")
    sub = _folder(client, "Brüche", root["id"])
    _upload_html(client, "A", root["id"])
    _upload_html(client, "B", sub["id"])
    gone = _upload_html(client, "Weg", sub["id"])
    client.delete(f"/api/v1/pages/{gone['id']}")

    m = _manifest(client.get(f"/api/v1/folders/{root['id']}/export").content)
    (mathe,) = m["items"]
    assert mathe["name"] == "Mathe"
    names = [(c["type"], c.get("name") or c.get("title")) for c in mathe["children"]]
    assert names == [("folder", "Brüche"), ("page", "A")]
    assert [c["title"] for c in mathe["children"][0]["children"]] == ["B"]


def test_export_selection_does_not_duplicate_nested(client, completed_setup):
    root = _folder(client, "Kurs")
    inner = _upload_html(client, "Innen", root["id"])
    outer = _upload_html(client, "Außen")
    r = client.post(
        "/api/v1/exports",
        json={"folder_ids": [root["id"]], "page_ids": [inner["id"], outer["id"]]},
    )
    assert r.status_code == 200, r.text
    m = _manifest(r.content)
    assert [i["type"] for i in m["items"]] == ["folder", "page"]
    assert "2%20Elemente.htmlshare.zip" in r.headers["content-disposition"]


def test_export_foreign_or_empty_rejected(client, completed_setup):
    assert client.get("/api/v1/pages/999/export").status_code == 404
    r = client.post("/api/v1/exports", json={})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "SELECTION_EMPTY"


# --- Rundlauf ---------------------------------------------------------------

def test_roundtrip_folder_into_target(client, completed_setup, db):
    from app.models import Folder, Page, PageShare, PageVersion

    root = _folder(client, "Mathe")
    sub = _folder(client, "Brüche", root["id"])
    bundle = _upload_bundle(client, folder_id=sub["id"])
    client.post(
        f"/api/v1/pages/{bundle['id']}/cover",
        files={"file": ("c.png", io.BytesIO(PNG), "image/png")},
    )
    blob = client.get(f"/api/v1/folders/{root['id']}/export").content
    target = _folder(client, "Import")

    r = _import(client, blob, target["id"])
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["mode"] == "package"
    assert (d["folders_created"], d["pages_created"]) == (2, 1)
    assert len(d["root_folder_ids"]) == 1

    new_root = db.get(Folder, d["root_folder_ids"][0])
    assert new_root.name == "Mathe" and new_root.parent_id == target["id"]
    new_sub = db.query(Folder).filter(Folder.parent_id == new_root.id).one()
    copy = db.query(Page).filter(Page.folder_id == new_sub.id).one()
    assert copy.id != bundle["id"] and copy.title == "Bruchrechnen"
    assert copy.cover_filename == "_cover.png"

    version = db.query(PageVersion).filter(PageVersion.page_id == copy.id).one()
    assert version.source == "import" and version.version == 1
    assert version.note.startswith("Import aus Paket")

    # Genau eine neue, öffentliche Standard-Freigabe mit frischem Slug —
    # wie beim Hochladen; Slugs/Freigaben des Originals wandern nicht mit.
    shares = db.query(PageShare).filter(PageShare.page_id == copy.id).all()
    assert [(s.name, s.is_public) for s in shares] == [("Standard", True)]
    original_slugs = {
        s.slug for s in db.query(PageShare).filter(PageShare.page_id == bundle["id"]).all()
    }
    assert shares[0].slug not in original_slugs

    # Die Kopie ist inkl. Asset auslieferbar.
    hop = client.get(f"/preview/p/{copy.id}", follow_redirects=False)
    base = hop.headers["location"]
    assert client.get(base).status_code == 200
    assert client.get(base + "css/s.css").content == STYLE


def test_roundtrip_into_other_account(client, make_teacher, db):
    """Paket von Anna, eingespielt von Anne — gehört danach Anne allein."""
    from app.models import Page

    page = _upload_bundle(client)
    blob = client.get(f"/api/v1/pages/{page['id']}/export").content

    anne, anne_id = make_teacher()
    r = _import(anne, blob)
    assert r.status_code == 200, r.text
    copy = db.get(Page, r.json()["data"]["root_page_ids"][0])
    assert copy.user_id == anne_id and copy.folder_id is None


def test_plain_zip_still_uses_structure_import(client, completed_setup):
    r = _import(client, _zip({"k/a.html": b"<title>A</title>"}))
    assert r.status_code == 200
    assert r.json()["data"]["mode"] == "structure"


# --- Abweisung manipulierter Pakete ----------------------------------------

def _base_package(client) -> bytes:
    page = _upload_bundle(client)
    return client.get(f"/api/v1/pages/{page['id']}/export").content


def _assert_rejected(client, db, blob, code="PACKAGE_INVALID"):
    from app.models import Page

    before = db.query(Page).count()
    r = _import(client, blob)
    assert r.status_code in (400, 413, 422), r.text
    assert r.json()["error"]["code"] == code
    db.expire_all()
    assert db.query(Page).count() == before


def test_rejects_checksum_mismatch(client, completed_setup, db):
    blob = _base_package(client)
    tampered = _rewrite(blob, replace={"Bruchrechnen/css/s.css": b"h1{color:blu}"})
    _assert_rejected(client, db, tampered)


def test_rejects_undeclared_file(client, completed_setup, db):
    blob = _rewrite(_base_package(client), add={"Bruchrechnen/evil.js": b"x"})
    _assert_rejected(client, db, blob)


def test_rejects_missing_file(client, completed_setup, db):
    blob = _rewrite(_base_package(client), drop={"Bruchrechnen/css/s.css"})
    _assert_rejected(client, db, blob)


def test_rejects_path_traversal(client, completed_setup, db):
    blob = _base_package(client)
    m = _manifest(blob)
    m["items"][0]["files"][1]["path"] = "../../etc/x"
    _assert_rejected(client, db, _rewrite(blob, manifest=m))


def test_rejects_newer_format_version(client, completed_setup, db):
    blob = _base_package(client)
    m = _manifest(blob)
    m["format_version"] = 99
    _assert_rejected(client, db, _rewrite(blob, manifest=m), code="PACKAGE_VERSION_UNSUPPORTED")


def test_rejects_broken_manifest(client, completed_setup, db):
    blob = _base_package(client)
    _assert_rejected(client, db, _rewrite(blob, replace={"manifest.json": b"{kein json"}))
    m = _manifest(blob)
    del m["items"]
    _assert_rejected(client, db, _rewrite(blob, manifest=m))


def test_package_import_fills_privacy_report(client, completed_setup, db):
    """Paket-Import (und Postkorb) registrieren v1 über register_first_version."""
    from app.models import Page, PageVersion

    page = _upload_bundle(client, title="Mit Bericht")
    blob = client.post("/api/v1/exports", json={"page_ids": [page["id"]]}).content
    r = _import(client, blob)
    assert r.status_code in (200, 201), r.text
    db.expire_all()
    rows = (
        db.query(Page, PageVersion)
        .join(PageVersion, PageVersion.page_id == Page.id)
        .filter(Page.id != page["id"])
        .all()
    )
    assert len(rows) == 1
    report = rows[0][1].privacy_report
    assert report is not None
    # css/s.css liegt im Paket — nichts fehlt, nichts Fremdes
    assert report["level"] == "ok"
