"""Videos als eigene Seiten, Etappe A.

Upload, Grenzen, Auslieferung mit Teilabruf, Einbett-Adresse, „gleiche Art
bleibt gleiche Art“, nur eine Version, Paket-Rundlauf.
"""
from __future__ import annotations

import io
import json
import os
import zipfile

from app.models import Page, PageVersion
from app.services import storage, video

HTML = b"<!doctype html><title>t</title><h1>Hallo</h1>"


def _mp4(size: int = 4096, seed: bytes = b"a") -> bytes:
    """Kleinste Datei, die wie ein MP4 beginnt (``ftyp``-Box), dazu Füllung."""
    head = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
    return head + seed * (size - len(head))


def _enable(client, **extra):
    r = client.put("/api/v1/admin/settings", json={"video_enabled": True, **extra})
    assert r.status_code == 204, r.text


def _upload(client, blob, *, filename="film.mp4", title="Film", is_public=True, **data):
    return client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(blob), "application/octet-stream")},
        data={"title": title, "is_public": "true" if is_public else "false", **data},
    )


def _new_version(client, page_id, blob, filename="neu.mp4"):
    return client.post(
        f"/api/v1/pages/{page_id}/upload",
        files={"file": (filename, io.BytesIO(blob), "application/octet-stream")},
    )


def _share(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]


def _page(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}").json()["data"]


# --- Schalter, Typ, Größe ---------------------------------------------------

def test_disabled_refuses_video(client, completed_setup):
    r = _upload(client, _mp4())
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "VIDEO_DISABLED"


def test_upload_creates_video_page(client, db, completed_setup):
    _enable(client)
    r = _upload(client, _mp4(), filename="Mein Film (final).MP4")
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["kind"] == "video"
    assert data["privacy_level"] is None
    assert data["preview_state"] == "failed"  # kein Vorschaubild, nicht eingereiht
    page = db.get(Page, data["id"])
    assert page.entry_file == video.ENTRY_NAME
    assert storage.resolve_entry_file(page).read_bytes() == _mp4()


def test_wrong_header_is_rejected(client, completed_setup):
    _enable(client)
    r = _upload(client, b"das ist kein video" * 10)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "VIDEO_INVALID"


def test_other_video_formats_stay_forbidden(client, completed_setup):
    _enable(client)
    for name in ("film.mov", "film.webm"):
        r = _upload(client, _mp4(), filename=name)
        assert r.status_code == 415, name
        assert r.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"


def test_size_limit(client, completed_setup):
    _enable(client, video_max_upload_mb=1)
    r = _upload(client, _mp4(1_200_000))
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "VIDEO_TOO_LARGE"


def test_limit_above_normal_limit(client, completed_setup, monkeypatch):
    """Ein Video darf größer sein als die normale Upload-Grenze."""
    monkeypatch.setattr(storage, "_max_upload_bytes", lambda: 500_000)
    _enable(client, video_max_upload_mb=2)
    r = _upload(client, _mp4(800_000))
    assert r.status_code == 201, r.text
    # Die normale Grenze gilt für alles andere weiter.
    r = client.post(
        "/api/v1/pages",
        files={"file": ("gross.html", io.BytesIO(b"x" * 600_000), "text/html")},
        data={"title": "Groß"},
    )
    assert r.status_code == 413


def test_setting_bounds(client, completed_setup):
    # Obergrenze 100 MB seit der Video-Umwandlung (ADR 0013)
    for value in (0, 101):
        r = client.put("/api/v1/admin/settings", json={"video_max_upload_mb": value})
        assert r.status_code == 422, value
    assert client.put("/api/v1/admin/settings", json={"video_max_upload_mb": 100}).status_code == 204
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["video_max_upload_mb"] == 100 and data["video_enabled"] is False


def test_permission_can_be_withdrawn(client, make_teacher, completed_setup):
    _enable(client)
    teacher, _uid = make_teacher()
    assert _upload(teacher, _mp4()).status_code == 201
    r = client.put(
        "/api/v1/permissions/matrix",
        json={"role": "teacher", "key": "feature.video", "granted": False},
    )
    assert r.status_code in (200, 204), r.text
    r = _upload(teacher, _mp4())
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PERMISSION_DENIED"


def test_quota_applies(client, db, completed_setup):
    from app.models import User

    _enable(client)
    admin = db.query(User).filter_by(email=completed_setup["email"]).one()
    admin.storage_mb = 1
    db.commit()
    r = _upload(client, _mp4(1_100_000))
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "QUOTA_EXCEEDED"


# --- Auslieferung -----------------------------------------------------------

def test_served_with_range_and_without_access_count(client, pages_client, completed_setup):
    _enable(client)
    blob = _mp4(seed=b"z")
    page = _upload(client, blob).json()["data"]
    slug = _share(client, page["id"])["slug"]

    full = pages_client.get(f"/p/{slug}", follow_redirects=False)
    assert full.status_code == 200
    assert full.headers["content-type"] == "video/mp4"
    assert full.headers["cache-control"] == "no-cache"
    assert full.content == blob

    part = pages_client.get(f"/p/{slug}", headers={"Range": "bytes=4-7"})
    assert part.status_code == 206
    assert part.content == b"ftyp"
    assert part.headers["content-range"] == f"bytes 4-7/{len(blob)}"

    # Teilabrufe zählen nicht als Aufruf und stehen in keinem Protokoll.
    stats = client.get(f"/api/v1/pages/{page['id']}/stats").json()["data"]
    assert stats["total"] == 0


def test_html_page_can_embed_the_video(client, pages_client, completed_setup):
    """Die Sicherheitsregeln der Seiten erlauben das Video vom eigenen Server."""
    _enable(client)
    page = _upload(client, _mp4()).json()["data"]
    url = _page(client, page["id"])["embed_url"]
    html = f'<video src="{url}" controls></video>'.encode()
    r = client.post(
        "/api/v1/pages",
        files={"file": ("seite.html", io.BytesIO(html), "text/html")},
        data={"title": "Seite", "is_public": "true"},
    )
    assert r.status_code == 201
    host = url.split("/")[2]
    assert host not in (r.json()["data"]["privacy_hosts"] or [])  # keine fremde Quelle
    doc = pages_client.get(f"/p/{_share(client, r.json()['data']['id'])['slug']}")
    assert "'self'" in doc.headers["content-security-policy"]


# --- Einbett-Adresse --------------------------------------------------------

def test_embed_state_follows_the_share(client, completed_setup):
    _enable(client)
    page = _upload(client, _mp4(), is_public=False).json()["data"]
    assert (page["embed_state"], page["embed_url"]) == ("private", None)

    share = _share(client, page["id"])
    client.put(f"/api/v1/page-shares/{share['id']}", json={"is_public": True})
    data = _page(client, page["id"])
    assert data["embed_state"] == "ok"
    assert data["embed_url"] == f"https://pages.example.org/p/{share['slug']}"

    client.put(f"/api/v1/page-shares/{share['id']}", json={"password": "geheim-1234"})
    data = _page(client, page["id"])
    assert (data["embed_state"], data["embed_url"]) == ("password", None)

    client.put(f"/api/v1/page-shares/{share['id']}", json={"password": None})
    assert _page(client, page["id"])["embed_state"] == "ok"


def test_embed_fields_only_for_videos_and_list_filter(client, completed_setup):
    _enable(client)
    video_page = _upload(client, _mp4()).json()["data"]
    html_page = client.post(
        "/api/v1/pages",
        files={"file": ("a.html", io.BytesIO(HTML), "text/html")},
        data={"title": "A", "is_public": "true"},
    ).json()["data"]
    assert html_page["embed_url"] is None and html_page["embed_state"] is None

    listed = client.get("/api/v1/pages", params={"kind": "video"}).json()["data"]
    assert [p["id"] for p in listed] == [video_page["id"]]
    assert listed[0]["embed_state"] == "ok" and listed[0]["embed_url"]
    listed = client.get("/api/v1/pages", params={"kind": "html"}).json()["data"]
    assert [p["id"] for p in listed] == [html_page["id"]]
    assert client.get("/api/v1/pages", params={"kind": "audio"}).status_code == 422


# --- Versionen --------------------------------------------------------------

def test_new_version_keeps_address_and_drops_old_file(client, pages_client, db, completed_setup):
    _enable(client)
    page = _upload(client, _mp4(seed=b"1")).json()["data"]
    slug = _share(client, page["id"])["slug"]
    row = db.get(Page, page["id"])
    old_dir = storage.active_version_dir(row)
    assert old_dir.is_dir()

    r = _new_version(client, page["id"], _mp4(seed=b"2"))
    assert r.status_code == 200, r.text
    assert r.json()["data"]["version"] == 2

    assert _share(client, page["id"])["slug"] == slug  # Adresse bleibt
    assert pages_client.get(f"/p/{slug}").content == _mp4(seed=b"2")
    db.expire_all()
    versions = db.query(PageVersion).filter_by(page_id=page["id"]).all()
    assert [v.version for v in versions] == [2]
    assert not old_dir.exists()

    r = client.post(f"/api/v1/pages/{page['id']}/rollback", json={"version": 1})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "VIDEO_NO_ROLLBACK"


def test_kind_stays_the_same(client, completed_setup):
    _enable(client)
    video_page = _upload(client, _mp4()).json()["data"]
    r = client.post(
        f"/api/v1/pages/{video_page['id']}/upload",
        files={"file": ("neu.html", io.BytesIO(HTML), "text/html")},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "KIND_MISMATCH"

    html_page = client.post(
        "/api/v1/pages",
        files={"file": ("a.html", io.BytesIO(HTML), "text/html")},
        data={"title": "A"},
    ).json()["data"]
    r = _new_version(client, html_page["id"], _mp4())
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "KIND_MISMATCH"
    assert _page(client, html_page["id"])["active_version"] == 1


def test_switch_off_keeps_existing_videos_playing(client, pages_client, completed_setup):
    _enable(client)
    page = _upload(client, _mp4()).json()["data"]
    slug = _share(client, page["id"])["slug"]
    client.put("/api/v1/admin/settings", json={"video_enabled": False})
    assert pages_client.get(f"/p/{slug}").status_code == 200
    assert _page(client, page["id"])["embed_state"] == "ok"
    assert _new_version(client, page["id"], _mp4()).status_code == 403


def test_existing_share_addresses_untouched(client, pages_client, completed_setup):
    """Freigabe-Adressen bestehender Seiten ändern sich durch Videos nicht."""
    html_page = client.post(
        "/api/v1/pages",
        files={"file": ("a.html", io.BytesIO(HTML), "text/html")},
        data={"title": "A", "is_public": "true"},
    ).json()["data"]
    slug = _share(client, html_page["id"])["slug"]
    _enable(client)
    _upload(client, _mp4())
    assert _share(client, html_page["id"])["slug"] == slug
    assert pages_client.get(f"/p/{slug}").status_code == 200


# --- Paket und ZIP ----------------------------------------------------------

def test_package_roundtrip_keeps_video(client, pages_client, db, completed_setup):
    _enable(client)
    blob = _mp4(seed=b"p")
    page = _upload(client, blob).json()["data"]
    package = client.get(f"/api/v1/pages/{page['id']}/export").content
    with zipfile.ZipFile(io.BytesIO(package)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["items"][0]["kind"] == "video"
    assert manifest["items"][0]["entry_file"] == video.ENTRY_NAME

    # Auch bei ausgeschaltetem Schalter wird das Video angenommen.
    client.put("/api/v1/admin/settings", json={"video_enabled": False})
    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(package), "application/zip")},
    )
    assert r.status_code == 200, r.text
    copy = db.get(Page, r.json()["data"]["root_page_ids"][0])
    assert copy.kind == "video" and copy.preview_state == "failed"
    slug = _share(client, copy.id)["slug"]
    assert pages_client.get(f"/p/{slug}").content == blob


def test_package_cannot_smuggle_mp4_into_html_page(client, completed_setup):
    _enable(client)
    page = _upload(client, _mp4()).json()["data"]
    package = client.get(f"/api/v1/pages/{page['id']}/export").content
    src = zipfile.ZipFile(io.BytesIO(package))
    manifest = json.loads(src.read("manifest.json"))
    manifest["items"][0]["kind"] = "html"
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        for name in src.namelist():
            data = json.dumps(manifest).encode() if name == "manifest.json" else src.read(name)
            zf.writestr(name, data)
    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(out.getvalue()), "application/zip")},
    )
    assert r.status_code == 422


def test_mp4_inside_plain_zip_still_works(client, pages_client, completed_setup):
    """Ein Video im ZIP einer Seite bleibt möglich — ganz ohne den Schalter."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("index.html", b'<video src="clip.mp4" controls></video>')
        zf.writestr("clip.mp4", _mp4())
    r = client.post(
        "/api/v1/pages",
        files={"file": ("bundle.zip", io.BytesIO(buf.getvalue()), "application/zip")},
        data={"title": "Z", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["kind"] == "html"
    slug = _share(client, r.json()["data"]["id"])["slug"]
    assert pages_client.get(f"/p/{slug}/clip.mp4").headers["content-type"] == "video/mp4"


def test_looks_like_mp4():
    assert video.looks_like_mp4(_mp4())
    assert not video.looks_like_mp4(b"")
    assert not video.looks_like_mp4(os.urandom(4) + b"moov" + b"\x00" * 8)


def test_backup_roundtrip_keeps_video(client, pages_client, db, completed_setup):
    """Sicherung des Kontos und Einspielen: Das Video bleibt ein Video."""
    from sqlalchemy import select

    from app.tests.test_backups import _download, _enable as _enable_backups, _ready_backup

    _enable(client)
    _enable_backups(db)
    blob = _mp4(seed=b"s")
    original = _upload(client, blob).json()["data"]
    backup = _download(client, _ready_backup(client)["uuid"])

    r = client.post(
        "/api/v1/me/backups/import",
        files={"file": ("Sicherung.htmlshare.zip", io.BytesIO(backup), "application/zip")},
    )
    assert r.status_code == 201, r.text
    r = client.post(f"/api/v1/me/backups/import/{r.json()['data']['uuid']}/apply", json={})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["pages_created"] == 1

    db.expire_all()
    copy = db.execute(
        select(Page).where(Page.kind == "video", Page.id != original["id"])
    ).scalar_one()
    assert copy.entry_file == video.ENTRY_NAME
    assert storage.resolve_entry_file(copy).read_bytes() == blob
    versions = db.query(PageVersion).filter_by(page_id=copy.id).all()
    assert len(versions) == 1


def test_tile_menu_hides_versions_and_github_for_videos(client, completed_setup):
    """Videos behalten nur die aktuelle Version, GitHub passt dort nicht."""
    html = client.get("/").text
    for marker in ('data-hs="menu-versions"', 'data-hs="menu-github"'):
        line = next(ln for ln in html.splitlines() if marker in ln)
        assert """x-show="p.kind !== 'video' && p.kind !== 'youtube'\"""" in line, marker
