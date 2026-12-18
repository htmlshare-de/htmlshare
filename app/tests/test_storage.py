"""Storage-Service: ZIP-Slip-Schutz, Quota, Versionierung (R3, R8, R9)."""
from __future__ import annotations

import io
import zipfile


def _make_zip(entries: dict[str, bytes]) -> bytes:
    """Hilfs-Funktion: ZIP-Bytes aus name->content."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _upload_zip(client, blob: bytes, title="Z"):
    return client.post(
        "/api/v1/pages",
        files={"file": ("bundle.zip", io.BytesIO(blob), "application/zip")},
        data={"title": title, "is_public": "true"},
    )


def test_zip_with_index_works(client, completed_setup):
    blob = _make_zip(
        {
            "index.html": b"<h1>From zip</h1>",
            "assets/style.css": b"body { color: red; }",
        }
    )
    r = _upload_zip(client, blob)
    assert r.status_code == 201, r.text


def test_zip_without_index_rejected(client, completed_setup):
    blob = _make_zip({"some.html": b"<h1>no index</h1>"})
    r = _upload_zip(client, blob)
    assert r.status_code == 422
    assert "index.html" in r.json()["error"]["message"].lower()


def test_zip_slip_rejected(client, completed_setup):
    """ZIP mit `../` im Pfad darf das Versions-Verzeichnis nicht verlassen."""
    blob = _make_zip(
        {
            "index.html": b"<h1>Hi</h1>",
            "../escape.html": b"<h1>nope</h1>",
        }
    )
    r = _upload_zip(client, blob)
    assert r.status_code == 422
    assert "unsicher" in r.json()["error"]["message"].lower()


def test_invalid_extension_rejected(client, completed_setup):
    """Nicht-erlaubte Datei-Endung wird mit 415 zurückgewiesen."""
    r = client.post(
        "/api/v1/pages",
        files={"file": ("evil.exe", io.BytesIO(b"MZ\x90"), "application/octet-stream")},
        data={"title": "X", "is_public": "true"},
    )
    assert r.status_code == 415
    assert r.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"


def test_quota_enforced(client, completed_setup, db):
    """Mit storage_mb=0 darf nichts mehr hochgeladen werden (R9)."""
    from app.models import User

    admin = db.query(User).filter(User.email == "admin@example.com").first()
    admin.storage_mb = 0
    db.commit()

    r = client.post(
        "/api/v1/pages",
        files={"file": ("x.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
        data={"title": "T", "is_public": "true"},
    )
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "QUOTA_EXCEEDED"
