"""Page-Vorschau-Bilder. Pages adressieren wir nach Migration 0011 über ``id``."""
from __future__ import annotations

import io


_PNG_1x1 = bytes.fromhex(
    "89504E470D0A1A0A0000000D49484452000000010000000108060000001F15C489"
    "0000000A49444154789C6300010000000500010D0A2DB40000000049454E44AE426082"
)


def _upload(client, filename, body, title="Page"):
    return client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(body), "application/octet-stream")},
        data={"title": title, "is_public": "true"},
    )


def test_image_upload_sets_auto_cover(client, completed_setup):
    r = _upload(client, "foto.png", _PNG_1x1, title="Mit Bild")
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    assert page["has_cover"] is True


def test_html_upload_no_cover_by_default(client, completed_setup):
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
        data={"title": "Nur Text", "is_public": "true"},
    )
    assert r.json()["data"]["has_cover"] is False


def test_cover_upload_and_serve(client, completed_setup):
    p = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
        data={"title": "Cover-Test", "is_public": "true"},
    ).json()["data"]
    pid = p["id"]

    up = client.post(
        f"/api/v1/pages/{pid}/cover",
        files={"file": ("cover.png", io.BytesIO(_PNG_1x1), "image/png")},
    )
    assert up.status_code == 200, up.text
    assert up.json()["data"]["has_cover"] is True

    served = client.get(f"/api/v1/pages/{pid}/cover")
    assert served.status_code == 200
    assert served.headers["content-type"].startswith("image/")


def test_cover_delete(client, completed_setup):
    p = client.post(
        "/api/v1/pages",
        files={"file": ("foto.png", io.BytesIO(_PNG_1x1), "image/png")},
        data={"title": "Auto-Cover", "is_public": "true"},
    ).json()["data"]
    pid = p["id"]
    assert p["has_cover"] is True
    r = client.delete(f"/api/v1/pages/{pid}/cover")
    assert r.status_code == 204
    fresh = client.get(f"/api/v1/pages/{pid}").json()["data"]
    assert fresh["has_cover"] is False
