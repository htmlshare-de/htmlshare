"""Videos über MCP, Etappe C.

``list_pages`` mit Art und Einbett-Adresse, das Werkzeug
``video_upload_link`` und die Einmal-Adresse ``/vu/<token>``.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import AuditLog, Page, PageShare, User, VideoUploadLink
from app.services import video_upload_links

from .test_mcp import (  # noqa: F401 — Fixtures und Helfer
    _call,
    _err,
    _ok,
    _rest_page,
    _rpc,
    _settings,
    _token,
    anon,
    mcp_on,
)

SCOPES = ("pages:read", "pages:write", "pages:upload", "folders:read", "folders:write")


def _mp4(size: int = 4096, seed: bytes = b"a") -> bytes:
    head = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
    return head + seed * (size - len(head))


def _video_on(client, **extra) -> None:
    _settings(client, video_enabled=True, **extra)


def _tool_names(client, token) -> list[str]:
    r = _rpc(client, token, "tools/list")
    return [t["name"] for t in r.json()["result"]["tools"]]


def _link(client, token, **arguments) -> dict:
    return _ok(_call(client, token, "video_upload_link", **{"title": "Film", **arguments}))


def _send(c, url: str, blob: bytes, *, filename="film.mp4", headers=None):
    path = "/vu/" + url.rsplit("/vu/", 1)[1]
    return c.post(
        path,
        files={"file": (filename, io.BytesIO(blob), "video/mp4")},
        headers=headers or {},
    )


# --- list_pages -----------------------------------------------------------------

def test_list_pages_reports_kind_and_embed(mcp_on):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    _rest_page(client, b"<h1>Seite</h1>")
    r = client.post(
        "/api/v1/pages",
        files={"file": ("film.mp4", io.BytesIO(_mp4()), "video/mp4")},
        data={"title": "Film", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    client.post(
        "/api/v1/pages",
        files={"file": ("privat.mp4", io.BytesIO(_mp4(seed=b"b")), "video/mp4")},
        data={"title": "Privat", "is_public": "false"},
    )

    pages = _ok(_call(client, token, "list_pages"))["pages"]
    by_title = {p["title"]: p for p in pages}
    assert len(pages) == 3
    film = by_title["Film"]
    assert film["kind"] == "video" and film["embed_state"] == "ok"
    assert film["embed_url"].startswith("https://pages.example.org/p/")
    assert by_title["Privat"]["embed_state"] == "private"
    assert by_title["Privat"]["embed_url"] is None
    html = next(p for p in pages if p["kind"] == "html")
    assert html["embed_url"] is None and html["embed_state"] is None

    only = _ok(_call(client, token, "list_pages", kind="video"))
    assert only["total"] == 2
    assert {p["title"] for p in only["pages"]} == {"Film", "Privat"}
    assert _err(_call(client, token, "list_pages", kind="pdf")) == "INVALID_ARGUMENT"


# --- Werkzeug video_upload_link ---------------------------------------------------

def test_tool_hidden_without_video_switch(mcp_on):
    client = mcp_on
    token = _token(client, SCOPES)
    assert "video_upload_link" not in _tool_names(client, token)
    r = _rpc(client, token, "tools/call",
             {"name": "video_upload_link", "arguments": {"title": "Film"}})
    assert "error" in r.json()  # unbekanntes Werkzeug

    _video_on(client)
    assert "video_upload_link" in _tool_names(client, token)


def test_tool_needs_write_scope(mcp_on):
    client = mcp_on
    _video_on(client)
    token = _token(client, ("pages:read",))
    assert _err(_call(client, token, "video_upload_link", title="Film")) == "SCOPE_DENIED"


def test_link_upload_creates_private_video(mcp_on, anon, db):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)

    out = _link(client, token)
    assert out["upload_url"].startswith("https://share.example.org/vu/")
    assert out["max_mb"] == 20 and out["is_public"] is False
    assert out["upload_url"] in out["curl"]

    # In der Datenbank steht nur der Prüfwert, im Audit kein Token.
    secret = out["upload_url"].rsplit("/", 1)[1]
    row = db.execute(select(VideoUploadLink)).scalar_one()
    assert secret not in row.token_hash and len(row.token_hash) == 64
    audits = db.execute(
        select(AuditLog).where(AuditLog.action == "video.upload_link.created")
    ).scalars().all()
    assert len(audits) == 1 and secret not in str(audits[0].payload)

    r = _send(anon, out["upload_url"], _mp4())
    assert r.status_code == 201, r.text
    assert r.headers["cache-control"] == "no-store"
    data = r.json()["data"]
    assert data["embed_state"] == "private" and data["embed_url"] is None
    assert data["is_public"] is False and data["size_bytes"] == len(_mp4())

    db.expire_all()
    page = db.get(Page, data["page_id"])
    assert page.kind == "video" and page.title == "Film"
    row = db.get(VideoUploadLink, row.id)
    assert row.used_at is not None and row.page_id == page.id
    created = db.execute(
        select(AuditLog).where(AuditLog.action == "page.created")
    ).scalars().all()
    assert [a.payload.get("via") for a in created] == ["upload_link"]

    # Einmal verwendbar.
    again = _send(anon, out["upload_url"], _mp4(seed=b"c"))
    assert again.status_code == 410
    assert again.json()["error"]["code"] == "UPLOAD_LINK_GONE"
    assert db.query(Page).count() == 1


def test_public_link_gives_embed_url_and_folder(mcp_on, anon, db):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    folder = client.post("/api/v1/folders", json={"name": "Videos"}).json()["data"]

    out = _link(client, token, is_public=True, folder_id=folder["id"])
    data = _send(anon, out["upload_url"], _mp4()).json()["data"]
    assert data["embed_state"] == "ok"
    assert data["embed_url"].startswith("https://pages.example.org/p/")
    assert data["share_url"] == data["embed_url"]
    assert db.get(Page, data["page_id"]).folder_id == folder["id"]

    listed = _ok(_call(client, token, "list_pages", kind="video"))["pages"]
    assert [p["embed_url"] for p in listed] == [data["embed_url"]]


def test_failed_upload_keeps_link_usable(mcp_on, anon, db):
    client = mcp_on
    _video_on(client, video_max_upload_mb=1)
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]

    r = _send(anon, url, b"kein video" * 50)
    assert r.status_code == 422 and r.json()["error"]["code"] == "VIDEO_INVALID"
    r = _send(anon, url, _mp4(), filename="film.mov")
    assert r.status_code == 422 and r.json()["error"]["code"] == "VIDEO_INVALID"
    r = _send(anon, url, _mp4(size=1024 * 1024 + 4096))
    assert r.status_code == 413
    assert db.query(Page).count() == 0

    ok = _send(anon, url, _mp4())
    assert ok.status_code == 201, ok.text


def test_unknown_expired_and_wrong_host(mcp_on, anon, pages_client, db):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]

    unknown = anon.get("/vu/" + "x" * 43)
    assert unknown.status_code == 410
    assert "abgelaufen oder bereits benutzt" in unknown.text
    assert _send(anon, "https://x/vu/" + "x" * 43, _mp4()).status_code == 410

    # Auf dem Pages-Host gibt es die Adresse nicht.
    assert _send(pages_client, url, _mp4()).status_code == 404

    row = db.execute(select(VideoUploadLink)).scalar_one()
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db.commit()
    assert anon.get("/vu/" + url.rsplit("/", 1)[1]).status_code == 410
    assert _send(anon, url, _mp4()).status_code == 410
    assert db.query(Page).count() == 0


def test_form_page_and_browser_upload(mcp_on, anon):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    url = _link(client, token, title="Bruchrechnen")["upload_url"]
    path = "/vu/" + url.rsplit("/", 1)[1]

    page = anon.get(path)
    assert page.status_code == 200
    assert "Bruchrechnen" in page.text and 'name="file"' in page.text
    assert page.headers["referrer-policy"] == "no-referrer"

    html = {"Accept": "text/html,application/xhtml+xml"}
    bad = _send(anon, url, b"nix" * 100, headers=html)
    assert bad.status_code == 422 and "keine MP4-Datei" in bad.text
    done = _send(anon, url, _mp4(), headers=html)
    assert done.status_code == 201 and "Video abgelegt" in done.text
    assert "nicht öffentlich" in done.text


def test_link_dies_with_switch_and_account(mcp_on, anon, db):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]

    _settings(client, video_enabled=False)
    assert _send(anon, url, _mp4()).status_code == 410
    _video_on(client)

    row = db.execute(select(VideoUploadLink)).scalar_one()
    user = db.get(User, row.user_id)
    user.is_active = False
    db.commit()
    assert _send(anon, url, _mp4()).status_code == 410
    assert db.query(Page).count() == 0


def test_upload_respects_quota(mcp_on, anon, db):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]
    row = db.execute(select(VideoUploadLink)).scalar_one()
    db.get(User, row.user_id).storage_mb = 0
    db.commit()

    r = _send(anon, url, _mp4())
    assert r.status_code == 413 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"


def test_at_most_ten_open_links_and_cleanup(mcp_on, db):
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    for i in range(video_upload_links.MAX_OPEN):
        _link(client, token, title=f"Film {i}")
    assert _err(_call(client, token, "video_upload_link", title="zu viel")) == "UPLOAD_LINKS_LIMIT"

    # Abgelaufene zählen nicht mehr und werden nach einem Tag gelöscht.
    old = datetime.now(timezone.utc) - timedelta(days=2)
    for row in db.execute(select(VideoUploadLink)).scalars().all():
        row.expires_at = old
    db.commit()
    _link(client, token, title="wieder frei")
    assert video_upload_links.cleanup(db) == video_upload_links.MAX_OPEN
    db.commit()
    assert db.query(VideoUploadLink).count() == 1


def test_existing_share_addresses_unchanged(mcp_on, anon, db):
    """Die Einmal-Adresse legt nur an — bestehende Adressen bleiben."""
    client = mcp_on
    _video_on(client)
    token = _token(client, SCOPES)
    _rest_page(client, b"<h1>Seite</h1>")
    before = sorted(s.slug for s in db.query(PageShare).all())

    url = _link(client, token, is_public=True)["upload_url"]
    assert _send(anon, url, _mp4()).status_code == 201

    db.expire_all()
    after = sorted(s.slug for s in db.query(PageShare).all())
    assert set(before) <= set(after) and len(after) == len(before) + 1


def test_skill_video_einbetten_only_with_switch(mcp_on):
    client = mcp_on
    _settings(client, mcp_skills_enabled=True)
    token = _token(client, SCOPES)
    names = [s["name"] for s in _ok(_call(client, token, "get_regeln"))["skills"]]
    assert "video-einbetten" not in names

    _video_on(client)
    names = [s["name"] for s in _ok(_call(client, token, "get_regeln"))["skills"]]
    assert "video-einbetten" in names
    result = _call(client, token, "get_regeln", skill="video-einbetten")
    text = result["content"][0]["text"]
    assert 'preload="metadata"' in text and "video_upload_link" in text
    assert "20 MB" in text
