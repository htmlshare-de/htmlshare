"""Automatische Vorschaubilder (services/previews.py, Migration 0017).

- Jede neue aktive Version reiht die Seite ein (``preview_state='pending'``)
- ``process_next`` erzeugt 640×360 WebP: HTML über den Renderer (hier eine
  Attrappe), Bilder und PDFs ohne ihn
- Fehlversuche zählen bis ``failed``; ein nicht erreichbarer Renderer zählt nicht
- Bild nur für die Besitzerin; Schalter ``users.show_previews`` pro Konto
"""
from __future__ import annotations

import io
import zipfile

import pytest
from PIL import Image

from app.models import AuditLog, Page, User
from app.services import previews


def _png(color=(0, 128, 0), size=(1280, 720)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _pdf() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (595, 842), (0, 0, 200)).save(buf, format="PDF")
    return buf.getvalue()


def _upload(client, *, filename="index.html", content=b"<h1>Hi</h1>", title="Demo"):
    r = client.post(
        "/api/v1/pages",
        files={"file": (filename, io.BytesIO(content), "application/octet-stream")},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _new_version(client, pid, content=b"<h1>v2</h1>"):
    r = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(content), "text/html")},
    )
    assert r.status_code == 200, r.text


def _state(db, pid) -> Page:
    db.expire_all()
    return db.get(Page, pid)


@pytest.fixture
def renderer(monkeypatch):
    """Renderer-Attrappe: liefert ein grünes PNG und notiert die Aufrufe."""
    calls: list[tuple[str, str]] = []

    def fake(page):
        calls.append((f"{page.uuid}/v{page.active_version}", page.entry_file))
        return _png()

    monkeypatch.setattr(previews, "_render_html", fake)
    return calls


def _drain(db) -> int:
    n = 0
    while previews.process_next(db):
        n += 1
        assert n < 50
    return n


# --- Einreihen --------------------------------------------------------------

def test_upload_queues_preview(client, completed_setup, db):
    page = _upload(client)
    assert page["preview_state"] == "pending"
    assert page["preview_updated_at"] is None
    row = _state(db, page["id"])
    assert (row.preview_state, row.preview_attempts, row.preview_version) == ("pending", 0, None)


def test_new_version_and_rollback_requeue(client, completed_setup, db, renderer):
    pid = _upload(client)["id"]
    _drain(db)
    assert _state(db, pid).preview_state == "ready"

    _new_version(client, pid)
    row = _state(db, pid)
    assert (row.preview_state, row.preview_version, row.active_version) == ("pending", 1, 2)
    # Das alte Bild bleibt bis zum neuen stehen.
    assert previews.preview_path(row).is_file()
    _drain(db)
    assert _state(db, pid).preview_version == 2

    assert client.post(f"/api/v1/pages/{pid}/rollback", json={"version": 1}).status_code == 204
    assert _state(db, pid).preview_state == "pending"


def test_package_import_and_transfer_queue_preview(client, make_teacher, db, renderer):
    pid = _upload(client, title="Quiz")["id"]
    _drain(db)
    anne, anne_id = make_teacher()
    r = client.post(
        "/api/v1/transfers",
        json={"page_ids": [pid], "folder_ids": [], "recipient_ids": [anne_id], "note": None},
    )
    assert r.status_code == 201, r.text
    tid = anne.get("/api/v1/transfers/inbox").json()["data"][0]["id"]
    assert anne.post(f"/api/v1/transfers/{tid}/accept", json={}).status_code == 200
    copy = anne.get("/api/v1/pages").json()["data"][0]
    assert copy["preview_state"] == "pending"
    _drain(db)
    assert anne.get(f"/api/v1/pages/{copy['id']}/preview").status_code == 200


# --- Erzeugen ---------------------------------------------------------------

def test_html_preview_is_640x360_webp(client, completed_setup, db, renderer):
    page = _upload(client)
    before = _state(db, page["id"]).updated_at
    assert previews.process_next(db) is True
    assert previews.process_next(db) is False

    row = _state(db, page["id"])
    assert (row.preview_state, row.preview_version, row.preview_attempts) == ("ready", 1, 0)
    assert row.preview_updated_at is not None
    assert row.updated_at == before  # Sortierung „zuletzt geändert“ bleibt stehen
    assert renderer == [(f"{row.uuid}/v1", "index.html")]

    r = client.get(f"/api/v1/pages/{page['id']}/preview")
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/webp"
    assert "private" in r.headers["cache-control"]
    image = Image.open(io.BytesIO(r.content))
    assert (image.format, image.size) == ("WEBP", (640, 360))

    listed = client.get("/api/v1/pages").json()["data"][0]
    assert listed["preview_state"] == "ready" and listed["preview_updated_at"]


def test_image_and_pdf_do_not_need_the_renderer(client, completed_setup, db, renderer):
    img = _upload(client, filename="foto.png", content=_png((200, 0, 0), (300, 900)), title="Foto")
    pdf = _upload(client, filename="blatt.pdf", content=_pdf(), title="Blatt")
    _drain(db)
    assert renderer == []
    for page, color in ((img, (200, 0, 0)), (pdf, (0, 0, 200))):
        r = client.get(f"/api/v1/pages/{page['id']}/preview")
        assert r.status_code == 200, page["title"]
        image = Image.open(io.BytesIO(r.content)).convert("RGB")
        assert image.size == (640, 360)
        got = image.getpixel((320, 180))
        assert all(abs(a - b) < 12 for a, b in zip(got, color)), (page["title"], got)


def test_bundle_passes_version_dir(client, completed_setup, db, renderer):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("index.html", "<link rel='stylesheet' href='css/s.css'>")
        zf.writestr("css/s.css", "body{}")
    page = _upload(client, filename="b.zip", content=buf.getvalue())
    _drain(db)
    row = _state(db, page["id"])
    assert renderer == [(f"{row.uuid}/v1", "index.html")]


# --- Fehler -----------------------------------------------------------------

def test_broken_files_fail_after_three_attempts(client, completed_setup, db):
    pid = _upload(client, filename="kaputt.pdf", content=b"%PDF-1.4 kein pdf")["id"]
    for attempt in (1, 2):
        assert previews.process_next(db) is True
        row = _state(db, pid)
        assert (row.preview_state, row.preview_attempts) == ("pending", attempt)
    assert previews.process_next(db) is True
    assert _state(db, pid).preview_state == "failed"
    assert previews.process_next(db) is False
    r = client.get(f"/api/v1/pages/{pid}/preview")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "PREVIEW_NOT_READY"

    # Eine neue Version gibt der Seite wieder drei Versuche.
    _new_version(client, pid)
    row = _state(db, pid)
    assert (row.preview_state, row.preview_attempts) == ("pending", 0)


def test_renderer_failure_counts_unavailable_does_not(client, completed_setup, db, monkeypatch):
    pid = _upload(client)["id"]

    def down(page):
        raise previews.RendererUnavailable("connection refused")

    monkeypatch.setattr(previews, "_render_html", down)
    with pytest.raises(previews.RendererUnavailable):
        previews.process_next(db)
    row = _state(db, pid)
    assert (row.preview_state, row.preview_attempts) == ("pending", 0)

    def timeout(page):
        raise previews.PreviewFailed("HTTP 504")

    monkeypatch.setattr(previews, "_render_html", timeout)
    assert previews.process_next(db) is True
    assert _state(db, pid).preview_attempts == 1


def test_tick_survives_missing_renderer(client, completed_setup, db, monkeypatch):
    pid = _upload(client)["id"]
    monkeypatch.setattr(previews, "enabled", lambda: True)
    monkeypatch.setattr(
        previews, "_render_html",
        lambda page: (_ for _ in ()).throw(previews.RendererUnavailable("weg")),
    )
    previews.tick()  # darf nicht werfen
    assert _state(db, pid).preview_state == "pending"

    monkeypatch.setattr(previews, "_render_html", lambda page: _png())
    previews.tick()
    assert _state(db, pid).preview_state == "ready"


def test_version_change_during_render_stays_pending(client, completed_setup, db, monkeypatch):
    pid = _upload(client)["id"]

    def slow(page):
        _new_version(client, pid)  # Upload, während der Renderer arbeitet
        return _png()

    monkeypatch.setattr(previews, "_render_html", slow)
    assert previews.process_next(db) is True
    row = _state(db, pid)
    assert (row.preview_state, row.preview_version, row.active_version) == ("pending", None, 2)

    monkeypatch.setattr(previews, "_render_html", lambda page: _png())
    assert previews.process_next(db) is True
    assert _state(db, pid).preview_version == 2


def test_deleted_pages_are_skipped_until_restored(client, completed_setup, db, renderer):
    pid = _upload(client)["id"]
    assert client.delete(f"/api/v1/pages/{pid}").status_code == 204
    assert previews.process_next(db) is False
    assert client.post(f"/api/v1/pages/{pid}/restore").status_code == 200
    assert previews.process_next(db) is True
    assert _state(db, pid).preview_state == "ready"


def test_newest_first_and_retries_last(client, completed_setup, db, monkeypatch):
    old = _upload(client, title="alt")["id"]
    broken = _upload(client, filename="x.pdf", content=b"kaputt", title="kaputt")["id"]
    new = _upload(client, title="neu")["id"]
    order: list[int] = []
    real_build = previews.build

    def spy(page):
        order.append(page.id)
        return real_build(page)

    monkeypatch.setattr(previews, "build", spy)
    monkeypatch.setattr(previews, "_render_html", lambda page: _png())
    _drain(db)
    # Neueste zuerst; die kaputte Seite wird erst nach den frischen wiederholt.
    assert order == [new, broken, old, broken, broken]


# --- Zugriff ----------------------------------------------------------------

def test_preview_only_for_owner(client, make_teacher, db, renderer):
    anne, _ = make_teacher()
    pid = _upload(anne, title="Annes Seite")["id"]
    _drain(db)
    assert anne.get(f"/api/v1/pages/{pid}/preview").status_code == 200

    bert, _ = make_teacher("Bert", "Beispiel", "bert@example.com")
    assert bert.get(f"/api/v1/pages/{pid}/preview").status_code == 404
    assert bert.get(f"/api/v1/pages/preview-status?ids={pid}").json()["data"] == []

    anne.cookies.delete("session")
    assert anne.get(f"/api/v1/pages/{pid}/preview").status_code == 401


def test_preview_available_in_trash(client, completed_setup, db, renderer):
    pid = _upload(client)["id"]
    _drain(db)
    client.delete(f"/api/v1/pages/{pid}")
    assert client.get(f"/api/v1/pages/{pid}/preview").status_code == 200


def test_preview_status_endpoint(client, completed_setup, db, renderer):
    a = _upload(client, title="a")["id"]
    b = _upload(client, title="b")["id"]
    assert previews.process_next(db) is True  # b (neuer) zuerst
    data = client.get(f"/api/v1/pages/preview-status?ids={a},{b},99999").json()["data"]
    assert [(d["id"], d["preview_state"]) for d in data] == [(a, "pending"), (b, "ready")]
    assert data[1]["preview_updated_at"]

    assert client.get("/api/v1/pages/preview-status?ids=x").status_code == 422
    assert client.get("/api/v1/pages/preview-status?ids=").status_code == 422
    too_many = ",".join(str(i) for i in range(1, 102))
    assert client.get(f"/api/v1/pages/preview-status?ids={too_many}").status_code == 422


# --- Schalter pro Konto -----------------------------------------------------

def test_show_previews_default_and_toggle(client, completed_setup, db):
    user = db.query(User).filter(User.email == completed_setup["email"]).one()
    assert user.show_previews is True
    assert "window.SHOW_PREVIEWS = true;" in client.get("/dashboard").text

    assert client.post("/api/v1/me/previews", data={"show": "false"}).status_code == 204
    db.expire_all()
    assert db.get(User, user.id).show_previews is False
    assert "window.SHOW_PREVIEWS = false;" in client.get("/dashboard").text

    assert client.post("/api/v1/me/previews", data={"show": "true"}).status_code == 204
    db.expire_all()
    assert db.get(User, user.id).show_previews is True


def test_show_previews_is_cookie_only(client, completed_setup):
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "t", "scopes": ["pages:read", "pages:write"], "expires_in_days": None},
    )
    assert r.status_code == 201, r.text
    token = r.json()["data"]["token"]
    client.cookies.delete("session")
    r = client.post(
        "/api/v1/me/previews", data={"show": "false"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 403


# --- Verwaltung -------------------------------------------------------------

def test_admin_status_and_rebuild(client, make_teacher, db, renderer, monkeypatch):
    monkeypatch.setattr(previews, "renderer_ok", lambda: True)
    monkeypatch.setattr(previews, "enabled", lambda: True)
    _upload(client, title="a")
    _upload(client, filename="x.pdf", content=b"kaputt", title="b")
    gone = _upload(client, title="c")["id"]
    client.delete(f"/api/v1/pages/{gone}")
    _drain(db)

    status = client.get("/api/v1/admin/maintenance/previews").json()["data"]
    assert status == {"enabled": True, "renderer_ok": True, "pending": 0, "ready": 1, "failed": 1}

    r = client.post("/api/v1/admin/maintenance/previews/rebuild")
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {"queued": 2}
    status = client.get("/api/v1/admin/maintenance/previews").json()["data"]
    assert (status["pending"], status["ready"], status["failed"]) == (2, 0, 0)
    assert db.query(AuditLog).filter(AuditLog.action == "previews.rebuild").count() == 1

    anne, _ = make_teacher()
    assert anne.get("/api/v1/admin/maintenance/previews").status_code == 403
    assert anne.post("/api/v1/admin/maintenance/previews/rebuild").status_code == 403
