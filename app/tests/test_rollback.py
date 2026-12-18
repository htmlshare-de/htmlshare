"""Rollback: die zurückgeholte Version muss danach ausgeliefert werden.

Bug: ``rollback_to_version`` legte nur eine ``page_versions``-Zeile an und
setzte ``active_version`` auf die neue Nummer, ohne Dateien zu kopieren —
das Verzeichnis ``v<neu>/`` fehlte, die Seite lieferte 404 FILE_NOT_FOUND.
"""
from __future__ import annotations

import io
import zipfile

from app.models import Page, PageVersion
from app.services import storage


def _make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _bundle(marker: bytes, css: bytes) -> bytes:
    return _make_zip(
        {
            "index.html": b'<link rel="stylesheet" href="assets/style.css"><h1>'
            + marker
            + b"</h1>",
            "assets/style.css": css,
        }
    )


def _create(client, content, *, filename="index.html", mime="text/html"):
    r = client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(content), mime)},
        data={"title": "Rollback", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    pid = r.json()["data"]["id"]
    slug = client.get(f"/api/v1/pages/{pid}/shares").json()["data"][0]["slug"]
    return pid, slug


def _new_version(client, pid, content, *, filename="index.html", mime="text/html"):
    r = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": (filename, io.BytesIO(content), mime)},
    )
    assert r.status_code == 200, r.text
    return r.json()["data"]["version"]


def _rollback(client, pid, version):
    return client.post(f"/api/v1/pages/{pid}/rollback", json={"version": version})


def _version_dirs(db, pid) -> set[str]:
    page = db.query(Page).filter(Page.id == pid).one()
    return {p.name for p in (storage.UPLOAD_ROOT / str(page.uuid)).glob("v*")}


def test_rollback_serves_old_content(client, pages_client, completed_setup, db):
    pid, slug = _create(client, b"<h1>Erste Fassung</h1>")
    _new_version(client, pid, b"<h1>Zweite Fassung, deutlich laenger</h1>")
    assert b"Zweite Fassung" in pages_client.get(f"/p/{slug}").content

    assert _rollback(client, pid, 1).status_code == 204

    r = pages_client.get(f"/p/{slug}")
    assert r.status_code == 200, r.text
    assert b"Erste Fassung" in r.content
    assert b"Zweite Fassung" not in r.content

    meta = client.get(f"/api/v1/pages/{pid}").json()["data"]
    assert meta["active_version"] == 3
    assert meta["storage_bytes"] == len(b"<h1>Erste Fassung</h1>")
    # Jede Version hat ihr eigenes Verzeichnis; die Quelle bleibt erhalten.
    assert _version_dirs(db, pid) == {"v1", "v2", "v3"}
    versions = client.get(f"/api/v1/pages/{pid}/versions").json()["data"]
    assert versions[0]["version"] == 3
    assert versions[0]["source"] == "rollback"
    assert versions[0]["size_bytes"] == len(b"<h1>Erste Fassung</h1>")


def test_rollback_serves_bundle_with_assets(client, pages_client, completed_setup):
    pid, slug = _create(
        client,
        _bundle(b"Buendel eins", b"body { color: red; }"),
        filename="bundle.zip",
        mime="application/zip",
    )
    _new_version(
        client,
        pid,
        _bundle(b"Buendel zwei", b"body { color: blue; }"),
        filename="bundle.zip",
        mime="application/zip",
    )
    assert pages_client.get(f"/p/{slug}/assets/style.css").content == b"body { color: blue; }"

    assert _rollback(client, pid, 1).status_code == 204

    doc = pages_client.get(f"/p/{slug}", follow_redirects=True)
    assert doc.status_code == 200, doc.text
    assert b"Buendel eins" in doc.content
    asset = pages_client.get(f"/p/{slug}/assets/style.css")
    assert asset.status_code == 200
    assert asset.content == b"body { color: red; }"


def test_rollback_from_bundle_to_single_file(client, pages_client, completed_setup):
    """Einzeldatei → Bündel → zurück: kein Asset der neueren Version bleibt übrig."""
    pid, slug = _create(client, b"<h1>Nur eine Datei</h1>")
    _new_version(
        client,
        pid,
        _bundle(b"Buendel", b"body { color: red; }"),
        filename="bundle.zip",
        mime="application/zip",
    )

    assert _rollback(client, pid, 1).status_code == 204

    doc = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert doc.status_code == 200
    assert b"Nur eine Datei" in doc.content
    assert pages_client.get(f"/p/{slug}/assets/style.css").status_code == 404


def test_rollback_survives_prune(client, pages_client, completed_setup, db, monkeypatch):
    """Die Quelle darf weggeprunt werden — die zurückgeholte Kopie bleibt lesbar."""
    # Der Prune zählt die gerade angelegte Zeile nicht mit (Session ohne
    # Autoflush) — nach jedem Schreibvorgang liegen also bis zu 3 + 1 Versionen.
    monkeypatch.setattr(storage, "_max_versions", lambda: 3)

    def assert_served_original():
        r = pages_client.get(f"/p/{slug}")
        assert r.status_code == 200, r.text
        assert b"Original" in r.content

    pid, slug = _create(client, b"<h1>Original</h1>")
    for n in (2, 3, 4):
        _new_version(client, pid, f"<h1>Fassung {n}</h1>".encode())
    assert _version_dirs(db, pid) == {"v1", "v2", "v3", "v4"}

    # v5 = Kopie von v1; derselbe Rollback prunt die Quelle v1 (älteste).
    assert _rollback(client, pid, 1).status_code == 204
    assert _version_dirs(db, pid) == {"v2", "v3", "v4", "v5"}
    assert_served_original()

    # Weitere Uploads schieben v2/v3 raus, v5 bleibt als Nicht-Aktive liegen.
    _new_version(client, pid, b"<h1>Fassung 6</h1>")
    _new_version(client, pid, b"<h1>Fassung 7</h1>")
    assert _version_dirs(db, pid) == {"v4", "v5", "v6", "v7"}

    # Zurück auf die Rollback-Version, zweimal: beim zweiten Mal fällt auch
    # deren Verzeichnis (v5) dem Prune zum Opfer.
    assert _rollback(client, pid, 5).status_code == 204
    assert_served_original()
    assert _rollback(client, pid, 5).status_code == 204
    assert_served_original()

    rows = db.query(PageVersion).filter(PageVersion.page_id == pid).all()
    assert sorted(v.version for v in rows) == [6, 7, 8, 9]
    assert _version_dirs(db, pid) == {"v6", "v7", "v8", "v9"}
    page = db.query(Page).filter(Page.id == pid).one()
    assert page.active_version == 9


def test_rollback_to_unknown_version_404(client, completed_setup):
    pid, _slug = _create(client, b"<h1>x</h1>")
    r = _rollback(client, pid, 99)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "VERSION_NOT_FOUND"


def test_rollback_without_source_files_keeps_page_intact(
    client, pages_client, completed_setup, db
):
    """Fehlt das Quellverzeichnis, bleibt die aktive Version unangetastet."""
    pid, slug = _create(client, b"<h1>Alt</h1>")
    _new_version(client, pid, b"<h1>Aktuell</h1>")
    page = db.query(Page).filter(Page.id == pid).one()
    storage.shutil.rmtree(storage.UPLOAD_ROOT / str(page.uuid) / "v1")

    r = _rollback(client, pid, 1)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "VERSION_FILES_MISSING"

    meta = client.get(f"/api/v1/pages/{pid}").json()["data"]
    assert meta["active_version"] == 2
    assert b"Aktuell" in pages_client.get(f"/p/{slug}").content
    assert _version_dirs(db, pid) == {"v2"}


def test_rollback_copies_privacy_report(client, completed_setup, db, monkeypatch):
    """Gleiche Dateien, gleicher Bericht: Rollback kopiert statt neu zu rechnen."""
    from app.services import privacy_check

    fonts = b'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=A"><h1>1</h1>'
    pid, _slug = _create(client, fonts)
    _new_version(client, pid, b"<h1>Zweite Fassung</h1>")

    def no_recompute(*_a, **_kw):
        raise AssertionError("Rollback darf den Bericht nicht neu berechnen")

    monkeypatch.setattr(privacy_check, "build_report", no_recompute)
    assert _rollback(client, pid, 1).status_code == 204

    db.expire_all()
    rows = {
        pv.version: pv.privacy_report
        for pv in db.query(PageVersion).filter(PageVersion.page_id == pid)
    }
    assert rows[3] == rows[1]
    assert rows[3]["level"] == "warn"
    meta = client.get(f"/api/v1/pages/{pid}").json()["data"]
    assert meta["privacy_hosts"] == ["fonts.googleapis.com"]
