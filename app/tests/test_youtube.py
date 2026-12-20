"""YouTube-Seiten, Etappe 1 (Art „verweisen“, Plan 2026-12-20).

Adressen und Zeiten, Abruf bei YouTube (nur gespielt), Anlegen und
Ausschnitt, Abspielseite mit eigener CSP und ohne fremde Quelle vor dem
Klick, stabile ``/p/``-Adresse, Schalter, Paket-Rundlauf.
"""
from __future__ import annotations

import io
import json
import zipfile

import httpx
import pytest
from PIL import Image

from app.exceptions import AppError
from app.models import Page, PageVersion
from app.services import safe_fetch, storage, youtube

VID = "dQw4w9WgXcQ"


def _jpeg(size=(1280, 720)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(out, "JPEG")
    return out.getvalue()


class _Resp:
    def __init__(self, status: int, *, body: bytes = b"", data=None):
        self.status_code = status
        self.content = body
        self._data = data

    def json(self):
        if self._data is None:
            raise ValueError("kein JSON")
        return self._data


@pytest.fixture
def yt_net(monkeypatch):
    """Spielt oEmbed und i.ytimg.com; merkt sich die abgerufenen Adressen."""
    state = {"calls": [], "oembed": 200, "title": "Ein Lied", "author": "Kanal"}

    def fake_get(url, **kw):
        state["calls"].append(url)
        if url.startswith("https://www.youtube.com/oembed"):
            if state["oembed"] == "down":
                raise httpx.ConnectError("weg")
            if state["oembed"] != 200:
                return _Resp(state["oembed"])
            return _Resp(200, data={"title": state["title"], "author_name": state["author"]})
        if "maxresdefault" in url:
            return _Resp(404)
        if "sddefault" in url:
            return _Resp(200, body=_jpeg())
        return _Resp(404)

    monkeypatch.setattr(safe_fetch, "get", fake_get)
    return state


def _enable(client, on=True):
    r = client.put("/api/v1/admin/settings", json={"youtube_enabled": on})
    assert r.status_code == 204, r.text


def _create(client, url=f"https://www.youtube.com/watch?v={VID}", **body):
    return client.post("/api/v1/youtube", json={"url": url, "is_public": True, **body})


def _share(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]


# --- Adressen und Zeiten ----------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (f"https://www.youtube.com/watch?v={VID}", (VID, None)),
        (f"youtube.com/watch?v={VID}&t=90", (VID, 90)),
        (f"https://youtu.be/{VID}?t=1m30s", (VID, 90)),
        (f"https://m.youtube.com/watch?feature=share&v={VID}", (VID, None)),
        (f"https://music.youtube.com/watch?v={VID}", (VID, None)),
        (f"https://www.youtube.com/shorts/{VID}", (VID, None)),
        (f"https://www.youtube.com/embed/{VID}?start=42", (VID, 42)),
        (f"https://www.youtube-nocookie.com/embed/{VID}", (VID, None)),
        (f"https://www.youtube.com/live/{VID}", (VID, None)),
        (f"  https://youtu.be/{VID}  ", (VID, None)),
    ],
)
def test_parse_url_accepts_common_forms(raw, expected):
    assert youtube.parse_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "https://example.org/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.example/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com/watch?v=kurz",
        "https://www.youtube.com/watch?v=dQw4w9WgXc<",
        "javascript:alert(1)",
        "https://www.youtube.com/@kanal",
    ],
)
def test_parse_url_rejects_others(raw):
    with pytest.raises(AppError) as exc:
        youtube.parse_url(raw)
    assert exc.value.detail["code"] == "YOUTUBE_URL_INVALID"


@pytest.mark.parametrize(
    ("raw", "seconds"),
    [(None, None), ("", None), (0, 0), (90, 90), ("90", 90), ("1:30", 90),
     ("1:02:03", 3723), ("1m30s", 90), ("2h", 7200), (" 0:05 ", 5)],
)
def test_parse_time(raw, seconds):
    assert youtube.parse_time(raw) == seconds


@pytest.mark.parametrize("raw", ["-5", "1:75", "abc", "1:2:3:4", 24 * 3600 + 1, True])
def test_parse_time_rejects(raw):
    with pytest.raises(AppError) as exc:
        youtube.parse_time(raw)
    assert exc.value.detail["code"] == "YOUTUBE_TIME_INVALID"


def test_clip_end_after_start():
    youtube.check_clip(10, 20)
    youtube.check_clip(None, 20)
    with pytest.raises(AppError) as exc:
        youtube.check_clip(30, 20)
    assert exc.value.detail["code"] == "YOUTUBE_CLIP_INVALID"


def test_embed_src_uses_nocookie_and_clip():
    src = youtube.embed_src({"video_id": VID, "start_s": 5, "end_s": 60})
    assert src.startswith(f"{youtube.NOCOOKIE_ORIGIN}/embed/{VID}?")
    assert "start=5" in src and "end=60" in src and "rel=0" in src


def test_parse_meta_is_strict():
    good = {"v": 1, "video_id": VID, "title": "T", "channel": "K", "mode": "link",
            "license": "youtube", "start_s": None, "end_s": None, "fetched_at": "2026-12-20T10:00:00Z"}
    assert youtube.parse_meta(good)["video_id"] == VID
    for bad in ({**good, "video_id": "x"}, {**good, "mode": "anders"}, {**good, "v": 99},
                {**good, "start_s": 50, "end_s": 10}, "kein json"):
        with pytest.raises(AppError):
            youtube.parse_meta(bad)


# --- Abruf bei YouTube --------------------------------------------------------

def test_fetch_info_with_poster_fallback(yt_net):
    info = youtube.fetch_info(VID)
    assert (info.title, info.channel) == ("Ein Lied", "Kanal")
    with Image.open(io.BytesIO(info.poster)) as img:
        assert img.format == "WEBP" and img.width <= 1280
    hosts = {u.split("/")[2] for u in yt_net["calls"]}
    assert hosts == {"www.youtube.com", "i.ytimg.com"}


@pytest.mark.parametrize(("status", "code"), [(404, "YOUTUBE_NOT_FOUND"), (401, "YOUTUBE_NOT_FOUND"),
                                              (500, "YOUTUBE_UNREACHABLE"), ("down", "YOUTUBE_UNREACHABLE")])
def test_fetch_info_errors(yt_net, status, code):
    yt_net["oembed"] = status
    with pytest.raises(AppError) as exc:
        youtube.fetch_info(VID)
    assert exc.value.detail["code"] == code


# --- Schalter und Rechte ------------------------------------------------------

def test_disabled_by_default(client, completed_setup, yt_net):
    r = _create(client)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "YOUTUBE_DISABLED"
    assert client.post("/api/v1/youtube/preview", json={"url": VID}).status_code == 403
    assert yt_net["calls"] == []
    assert 'data-hs="youtube-new"' not in client.get("/dashboard").text


def test_switch_shows_button(client, completed_setup):
    _enable(client)
    assert 'data-hs="youtube-new"' in client.get("/dashboard").text
    assert client.get("/api/v1/admin/settings").json()["data"]["youtube_enabled"] is True


# --- Anlegen, Vorschau, Ausschnitt -------------------------------------------

def test_preview_returns_title_and_start(client, completed_setup, yt_net):
    _enable(client)
    r = client.post("/api/v1/youtube/preview", json={"url": f"https://youtu.be/{VID}?t=42"})
    assert r.status_code == 200, r.text
    # ``offline`` fehlt, solange „Offline vorhalten“ aus ist (test_youtube_offline.py).
    assert r.json()["data"] == {"video_id": VID, "start_s": 42, "title": "Ein Lied", "channel": "Kanal",
                                "offline": None}
    assert not any("ytimg" in u for u in yt_net["calls"])  # Vorschau ohne Bild


def test_create_page(client, db, completed_setup, yt_net):
    _enable(client)
    r = _create(client, start="0:10", end="1:00")
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["kind"] == "youtube" and data["title"] == "Ein Lied"
    assert data["youtube"]["video_id"] == VID
    assert (data["youtube"]["start_s"], data["youtube"]["end_s"]) == (10, 60)
    page = db.get(Page, data["id"])
    vdir = storage.active_version_dir(page)
    assert sorted(p.name for p in vdir.iterdir()) == [youtube.POSTER_NAME, youtube.ENTRY_NAME]
    assert page.entry_file == youtube.ENTRY_NAME
    assert page.cover_filename and page.cover_filename.endswith(youtube.POSTER_NAME)


def test_create_takes_start_from_url_and_own_title(client, completed_setup, yt_net):
    _enable(client)
    r = _create(client, url=f"https://youtu.be/{VID}?t=75", title="  Mein   Titel ")
    data = r.json()["data"]
    assert data["title"] == "Mein Titel"
    assert data["youtube"]["start_s"] == 75


@pytest.mark.parametrize(
    ("body", "code"),
    [({"url": "https://example.org/x"}, "YOUTUBE_URL_INVALID"),
     ({"start": "2:00", "end": "1:00"}, "YOUTUBE_CLIP_INVALID"),
     ({"start": "zwei"}, "YOUTUBE_TIME_INVALID")],
)
def test_create_rejects(client, completed_setup, yt_net, body, code):
    _enable(client)
    r = _create(client, **body)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == code


def test_unknown_video_is_refused(client, completed_setup, yt_net):
    _enable(client)
    yt_net["oembed"] = 404
    r = _create(client)
    assert r.status_code == 422 and r.json()["error"]["code"] == "YOUTUBE_NOT_FOUND"


def test_new_clip_keeps_address_and_single_version(client, pages_client, db, completed_setup, yt_net):
    """Freigabe-Adressen bleiben stabil, auch wenn sich der Ausschnitt ändert."""
    _enable(client)
    page = _create(client).json()["data"]
    share = _share(client, page["id"])
    r = client.put(f"/api/v1/youtube/{page['id']}", json={"start": "0:30", "end": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["youtube"]["start_s"] == 30
    after = _share(client, page["id"])
    assert (after["slug"], after["custom_slug"]) == (share["slug"], share["custom_slug"])
    assert db.query(PageVersion).filter_by(page_id=page["id"]).count() == 1
    body = pages_client.get(f"/p/{share['slug']}/").text
    assert "start=30" in body
    # oEmbed wird für den neuen Ausschnitt nicht noch einmal gefragt.
    assert sum("oembed" in u for u in yt_net["calls"]) == 1


def test_upload_of_other_kind_refused(client, completed_setup, yt_net):
    _enable(client)
    page = _create(client).json()["data"]
    r = client.post(
        f"/api/v1/pages/{page['id']}/upload",
        files={"file": ("x.html", io.BytesIO(b"<p>x</p>"), "text/html")},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "KIND_MISMATCH"


def test_cannot_change_foreign_page(client, completed_setup, yt_net, make_teacher):
    _enable(client)
    page = _create(client).json()["data"]
    teacher, _uid = make_teacher()
    r = teacher.put(f"/api/v1/youtube/{page['id']}", json={"start": 5})
    assert r.status_code == 404


# --- Abspielseite -------------------------------------------------------------

def test_player_loads_nothing_external_before_click(client, pages_client, completed_setup, yt_net):
    _enable(client)
    page = _create(client, start=10).json()["data"]
    slug = _share(client, page["id"])["slug"]
    r = pages_client.get(f"/p/{slug}/")
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    assert "frame-src https://www.youtube-nocookie.com" in csp
    assert "script-src 'self'" in csp and "default-src 'none'" in csp
    assert r.headers["referrer-policy"] == "no-referrer"
    html = r.text
    assert "<iframe" not in html
    for tag in ("<script src=\"http", "<img src=\"http", "<link href=\"http"):
        assert tag not in html
    assert 'src="poster.webp"' in html
    assert f'data-embed="https://www.youtube-nocookie.com/embed/{VID}?' in html
    assert "/static/js/youtube-player.js" in html
    poster = pages_client.get(f"/p/{slug}/poster.webp")
    assert poster.status_code == 200 and poster.headers["content-type"] == "image/webp"


def test_player_respects_password_and_privacy(client, pages_client, completed_setup, yt_net):
    _enable(client)
    page = _create(client, is_public=False).json()["data"]
    slug = _share(client, page["id"])["slug"]
    r = pages_client.get(f"/p/{slug}/", follow_redirects=False)
    assert r.status_code in (403, 404)
    assert VID not in r.text


# --- Paket, Postkorb, Sicherung ----------------------------------------------

def test_package_roundtrip(client, pages_client, db, completed_setup, yt_net):
    _enable(client)
    page = _create(client, start=5).json()["data"]
    package = client.get(f"/api/v1/pages/{page['id']}/export").content
    with zipfile.ZipFile(io.BytesIO(package)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["items"][0]["kind"] == "youtube"
    assert manifest["items"][0]["entry_file"] == youtube.ENTRY_NAME

    _enable(client, False)  # Annahme auch mit ausgeschaltetem Schalter
    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(package), "application/zip")},
    )
    assert r.status_code == 200, r.text
    copy = db.get(Page, r.json()["data"]["root_page_ids"][0])
    assert copy.kind == "youtube"
    pv = db.query(PageVersion).filter_by(page_id=copy.id).one()
    assert pv.youtube["video_id"] == VID and pv.youtube["start_s"] == 5
    slug = _share(client, copy.id)["slug"]
    assert f"embed/{VID}" in pages_client.get(f"/p/{slug}/").text


def _repack(package: bytes, change) -> bytes:
    src = zipfile.ZipFile(io.BytesIO(package))
    manifest = json.loads(src.read("manifest.json"))
    files = {n: src.read(n) for n in src.namelist() if n != "manifest.json"}
    change(manifest, files)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        for name, data in files.items():
            zf.writestr(name, data)
    return out.getvalue()


def test_package_cannot_smuggle_html(client, completed_setup, yt_net):
    _enable(client)
    page = _create(client).json()["data"]
    package = client.get(f"/api/v1/pages/{page['id']}/export").content

    def add_html(manifest, files):
        item = manifest["items"][0]
        name = f"{item['path']}/index.html"
        files[name] = b"<script>alert(1)</script>"
        item["files"].append({"path": "index.html", "size": len(files[name]),
                              "sha256": __import__("hashlib").sha256(files[name]).hexdigest()})

    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("p.htmlshare.zip", io.BytesIO(_repack(package, add_html)), "application/zip")},
    )
    assert r.status_code == 422


def test_package_with_broken_meta_refused(client, completed_setup, yt_net):
    _enable(client)
    page = _create(client).json()["data"]
    package = client.get(f"/api/v1/pages/{page['id']}/export").content

    def break_meta(manifest, files):
        item = manifest["items"][0]
        name = f"{item['path']}/{youtube.ENTRY_NAME}"
        files[name] = json.dumps({"v": 1, "video_id": "<script>"}).encode()
        for f in item["files"]:
            if f["path"] == youtube.ENTRY_NAME:
                f["size"] = len(files[name])
                f["sha256"] = __import__("hashlib").sha256(files[name]).hexdigest()

    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("p.htmlshare.zip", io.BytesIO(_repack(package, break_meta)), "application/zip")},
    )
    assert r.status_code == 422


def test_embed_snippet_allows_fullscreen(client, completed_setup, yt_net):
    """Im fremden System (Moodle, IServ) braucht der Player Vollbild im äußeren Rahmen."""
    _enable(client)
    page = _create(client).json()["data"]
    share = _share(client, page["id"])
    snippet = client.get(f"/api/v1/page-shares/{share['id']}/embed").json()["data"]["snippet"]
    assert 'allow="fullscreen;' in snippet and "allowfullscreen" in snippet
    html = client.post(
        "/api/v1/pages",
        files={"file": ("s.html", io.BytesIO(b"<p>x</p>"), "text/html")},
        data={"title": "S", "is_public": "true"},
    ).json()["data"]
    other = client.get(f"/api/v1/page-shares/{_share(client, html['id'])['id']}/embed").json()["data"]
    assert "allow=" not in other["snippet"]


def test_player_css_hides_hidden_elements():
    """„Erlaubnis zurückgenommen“ darf nicht schon beim Öffnen stehen (display-Regeln)."""
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / "static" / "css" / "youtube-player.css").read_text("utf-8")
    assert "[hidden] { display: none !important; }" in css


def test_dashboard_menu_offers_youtube(client, completed_setup):
    _enable(client)
    assert 'data-hs="menu-youtube-new"' in client.get("/dashboard").text
