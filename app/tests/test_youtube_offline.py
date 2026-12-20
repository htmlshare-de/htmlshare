"""YouTube-Seiten, Etappe 2: Offline-Kopie (ADR 0014, Plan §11).

ytfetch und der Umwandlungsdienst sind hier Attrappen; die echten Dienste
prüfen ``ytfetch/tests`` und ``transcoder/tests``. Geprüft wird alles, was
die App tut: Schalter und Rechte, Bestätigung, Auftrag, Abruf mit Neustart,
Ausschnitt an den Transcoder, fertige Version, Löschen der Kopie, Abbrechen,
Fehler — und dass die Adresse ``/p/`` dabei gleich bleibt.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.models import AuditLog, Page, PageVersion, User, VideoJob
from app.services import storage, video_jobs, youtube, ytfetch
from app.tests.test_video_jobs import PROBE, FakeTranscoder, _mp4
from app.tests.test_youtube import VID, _create, _share, yt_net  # noqa: F401  (Fixture)

INFO = {"duration_s": 300, "is_live": False, "license": "youtube", "heights": [360, 480, 720, 1080],
        "age_limit": 0}


class FakeYtfetch:
    """``ytfetch.call``: merkt sich Aufrufe; ``states[uuid]`` antwortet auf ``GET /jobs/<uuid>``."""

    def __init__(self):
        self.info = dict(INFO)
        self.calls: list[tuple[str, str, dict | None]] = []
        self.states: dict[str, dict | None] = {}
        self.reject: tuple[int, str, str] | None = None
        self.unreachable = False

    def __call__(self, method, path, payload=None, *, timeout=None):
        self.calls.append((method, path, payload))
        if self.unreachable:
            raise ytfetch.Unavailable("weg")
        if (method, path) == ("POST", "/info"):
            if self.reject:
                raise ytfetch.Rejected(*self.reject)
            return dict(self.info)
        if (method, path) == ("POST", "/jobs"):
            self.states.setdefault(payload["job"], {"state": "running", "bytes": 0, "total_bytes": 0})
            return {"job": payload["job"], "state": "running"}
        if method == "GET" and path.startswith("/jobs/"):
            return self.states.get(path.rsplit("/", 1)[-1])
        if method == "DELETE":
            return {}
        raise AssertionError((method, path))

    def started(self) -> list[dict]:
        return [p for m, p_, p in self.calls if (m, p_) == ("POST", "/jobs")]


@pytest.fixture
def svc(monkeypatch, tmp_path):
    """Beide Dienste als Attrappe, Arbeits-Volume im Temp-Verzeichnis."""
    tc = FakeTranscoder(dict(PROBE, duration_s=300.0))
    yf = FakeYtfetch()
    monkeypatch.setattr(video_jobs, "_call", tc)
    monkeypatch.setattr(video_jobs, "configured", lambda: True)
    monkeypatch.setattr(video_jobs, "service_status", lambda: {"status": "ok", "features": ["start_s"]})
    monkeypatch.setattr(video_jobs, "IN_DIR", tmp_path / "in")
    monkeypatch.setattr(video_jobs, "OUT_DIR", tmp_path / "out")
    monkeypatch.setattr(video_jobs, "original_mb", lambda job: None)
    monkeypatch.setattr(ytfetch, "call", yf)
    monkeypatch.setattr(ytfetch, "configured", lambda: True)
    monkeypatch.setattr(ytfetch, "health", lambda: {"status": "ok", "api": 1, "yt_dlp": "2026.12.12",
                                                   "deno": "2.9.9"})
    (tmp_path / "in").mkdir()
    (tmp_path / "out").mkdir()
    return tc, yf


def _switches(client, *, offline=True):
    r = client.put("/api/v1/admin/settings", json={
        "youtube_enabled": True, "youtube_offline_enabled": offline,
        "video_enabled": True, "video_convert_enabled": True,
    })
    assert r.status_code == 204, r.text


@pytest.fixture
def on(client, completed_setup, svc, yt_net):  # noqa: F811
    _switches(client)
    return svc


def _admin(db) -> User:
    db.expire_all()
    return db.execute(select(User).where(User.email == "admin@example.com")).scalar_one()


def _offline(client, page_id, **body):
    payload = {"preset": "mittel", "rights_basis": "own", "confirm": True, **body}
    return client.post(f"/api/v1/youtube/{page_id}/offline", json=payload)


def _job(db) -> VideoJob:
    db.expire_all()
    return db.execute(select(VideoJob).order_by(VideoJob.id.desc()).limit(1)).scalar_one()


def _fetch_done(yf, job, data: bytes | None = None) -> None:
    data = data if data is not None else _mp4(6000)
    video_jobs.in_path(job).write_bytes(data)
    yf.states[str(job.uuid)] = {"state": "done", "size": len(data)}


def _run_to_done(db, svc) -> VideoJob:
    """Abruf → Prüfen → Schlange → Umwandeln → fertig, mit den Attrappen."""
    tc, yf = svc
    video_jobs.tick()  # Abruf an ytfetch
    job = _job(db)
    assert job.status == "fetching" and yf.started()
    _fetch_done(yf, job)
    video_jobs.tick()  # fertig geholt → geprüft → Schlange → läuft
    job = _job(db)
    for _ in range(3):
        if job.status == "running":
            break
        video_jobs.tick()
        job = _job(db)
    assert job.status == "running", (job.status, job.error_code, job.error)
    video_jobs.out_path(job).write_bytes(_mp4(5000))
    tc.states[str(job.uuid)] = {"state": "done", "size": 5000}
    video_jobs.tick()
    return _job(db)


# --- Schalter, Vorschau, Bestätigung --------------------------------------------

def test_preview_hides_offline_when_switched_off(client, completed_setup, svc, yt_net):  # noqa: F811
    _switches(client, offline=False)
    r = client.post("/api/v1/youtube/preview", json={"url": f"https://youtu.be/{VID}"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["offline"] is None
    # ytfetch wurde nicht gefragt.
    assert not svc[1].calls


def test_preview_reports_offline_details(client, on):
    r = client.post("/api/v1/youtube/preview", json={"url": f"https://youtu.be/{VID}"})
    off = r.json()["data"]["offline"]
    assert off["allowed"] is True and off["duration_s"] == 300 and off["clip_ok"] is True
    assert off["confirm_text"] == youtube.CONFIRM_TEXT


def test_preview_explains_unreachable_service(client, on, monkeypatch):
    monkeypatch.setattr(ytfetch, "health", lambda: None)
    off = client.post("/api/v1/youtube/preview",
                      json={"url": f"https://youtu.be/{VID}"}).json()["data"]["offline"]
    assert off["allowed"] is False and "nicht erreichbar" in off["reason"]


def test_preview_refuses_too_long_video(client, on):
    on[1].info["duration_s"] = 61 * 60
    off = client.post("/api/v1/youtube/preview",
                      json={"url": f"https://youtu.be/{VID}"}).json()["data"]["offline"]
    assert off["allowed"] is False and "60 Minuten" in off["reason"]


def test_preview_names_the_clip_limit_of_the_conversion(client, on, monkeypatch):
    """Länger als die Umwandlung annimmt (Vorgabe 20 Minuten): erlaubt, aber nur
    als Ausschnitt; die Vorschau nennt die Grenze, damit der Dialog vor dem
    Anlegen warnt (Fund 2026-12-20: Meldung kam erst nach dem Anlegen)."""
    on[1].info["duration_s"] = 30 * 60
    off = client.post("/api/v1/youtube/preview",
                      json={"url": f"https://youtu.be/{VID}"}).json()["data"]["offline"]
    assert off["allowed"] is True
    assert off["max_clip_s"] == 20 * 60
    # Ohne Schnitt im Transcoder geht ein so langes Video gar nicht.
    monkeypatch.setattr(video_jobs, "service_status", lambda: {"status": "ok", "features": []})
    off = client.post("/api/v1/youtube/preview",
                      json={"url": f"https://youtu.be/{VID}"}).json()["data"]["offline"]
    assert off["allowed"] is False and "20 Minuten" in off["reason"]


def test_confirmation_and_basis_are_required(client, on):
    page = _create(client).json()["data"]
    r = _offline(client, page["id"], confirm=False)
    assert r.status_code == 422 and r.json()["error"]["code"] == "YOUTUBE_CONFIRM_REQUIRED"
    r = _offline(client, page["id"], rights_basis="weil")
    assert r.status_code == 422
    assert not on[1].calls or all(c[1] != "/jobs" for c in on[1].calls)


def test_switch_off_refuses_offline(client, completed_setup, svc, yt_net):  # noqa: F811
    _switches(client, offline=False)
    page = _create(client).json()["data"]
    r = _offline(client, page["id"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "YOUTUBE_OFFLINE_DISABLED"


def test_rejected_video_is_reported(client, on):
    page = _create(client).json()["data"]
    on[1].reject = (422, "BOT_CHECK", "YouTube verlangt eine Bestätigung.")
    r = _offline(client, page["id"])
    assert r.status_code == 422 and r.json()["error"]["code"] == "BOT_CHECK"
    assert client.get("/api/v1/video-jobs").json()["data"] == []


def test_confirmation_lands_in_audit_and_job(client, db, on):
    page = _create(client).json()["data"]
    r = _offline(client, page["id"], rights_basis="permission")
    assert r.status_code == 202, r.text
    data = r.json()["data"]
    assert data["status"] == "fetching" and data["origin"] == "youtube"
    job = _job(db)
    assert job.rights_basis == "permission" and job.youtube_id == VID
    entry = db.execute(select(AuditLog).where(AuditLog.action == "youtube.offline_confirmed")).scalar_one()
    assert entry.payload["rights_basis"] == "permission"
    assert entry.payload["confirm_text"] == youtube.CONFIRM_TEXT
    # Nicht in youtube.json (Entscheidung L).
    assert "rights" not in str(youtube.meta_of(db, db.get(Page, page["id"])))


def test_one_open_job_per_account(client, on):
    a = _create(client).json()["data"]
    b = _create(client, url="https://youtu.be/aaaaaaaaaaa").json()["data"]
    assert _offline(client, a["id"]).status_code == 202
    r = _offline(client, b["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "VIDEO_JOB_OPEN"


# --- Ablauf ---------------------------------------------------------------------

def test_full_run_keeps_address(client, pages_client, db, on):
    """Verweisen → offline → verweisen: Die Adresse /p/ bleibt dieselbe."""
    page = _create(client).json()["data"]
    share = _share(client, page["id"])
    assert _offline(client, page["id"], notify_mail=False).status_code == 202

    job = _run_to_done(db, on)
    assert job.status == "done" and job.result_page_id == page["id"]
    sent = on[1].started()[0]
    assert sent["video_id"] == VID and sent["max_height"] == 720
    assert sent["max_bytes"] == 1500 * 1024 * 1024 and sent["max_seconds"] == 60 * 60
    assert not video_jobs.in_path(job).exists()

    p = db.get(Page, page["id"])
    db.refresh(p)
    meta = youtube.meta_of(db, p)
    assert meta["mode"] == "offline" and meta["duration_s"] == 300
    assert (storage.active_version_dir(p) / youtube.OFFLINE_NAME).read_bytes() == _mp4(5000)
    assert db.query(PageVersion).filter_by(page_id=p.id).count() == 1  # nur die aktuelle (B)

    after = _share(client, page["id"])
    assert (after["slug"], after["custom_slug"]) == (share["slug"], share["custom_slug"])
    html = pages_client.get(f"/p/{share['slug']}/").text
    assert 'src="video.mp4"' in html and "<iframe" not in html and "hs-yt-play" not in html
    video = pages_client.get(f"/p/{share['slug']}/video.mp4")
    assert video.status_code == 200 and video.content == _mp4(5000)

    r = client.delete(f"/api/v1/youtube/{page['id']}/offline")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["youtube"]["mode"] == "link"
    again = _share(client, page["id"])
    assert (again["slug"], again["custom_slug"]) == (share["slug"], share["custom_slug"])
    html = pages_client.get(f"/p/{share['slug']}/").text
    assert "hs-yt-play" in html and "video.mp4" not in html
    db.refresh(p)
    assert not (storage.active_version_dir(p) / youtube.OFFLINE_NAME).exists()


def test_clip_is_sent_to_transcoder(client, db, on):
    page = _create(client, start="1:00", end="2:30").json()["data"]
    assert _offline(client, page["id"]).status_code == 202
    job = _run_to_done(db, on)
    assert job.status == "done"
    sent = on[0].started()[0]
    assert sent["start_s"] == 60 and sent["max_seconds"] == 90
    assert job.probe["duration_s"] == 90 and job.probe["source_duration_s"] == 300
    meta = youtube.meta_of(db, db.get(Page, page["id"]))
    assert (meta["start_s"], meta["end_s"], meta["mode"]) == (60, 150, "offline")


def test_clip_needs_capable_transcoder(client, on, monkeypatch):
    monkeypatch.setattr(video_jobs, "service_status", lambda: {"status": "ok"})
    page = _create(client, start="0:10").json()["data"]
    r = _offline(client, page["id"])
    assert r.status_code == 503 and r.json()["error"]["code"] == "YOUTUBE_OFFLINE_NO_CLIP"
    whole = _create(client, url="https://youtu.be/bbbbbbbbbbb").json()["data"]
    assert _offline(client, whole["id"]).status_code == 202


def test_progress_while_fetching(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    video_jobs.tick()
    job = _job(db)
    on[1].states[str(job.uuid)] = {"state": "running", "bytes": 300, "total_bytes": 1000}
    video_jobs.tick()
    assert _job(db).progress == 30


def test_fetch_error_leaves_page_linked(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    video_jobs.tick()
    job = _job(db)
    on[1].states[str(job.uuid)] = {"state": "failed",
                                   "error": {"code": "BOT_CHECK", "message": "YouTube verlangt …"}}
    video_jobs.tick()
    job = _job(db)
    assert job.status == "failed" and job.error_code == "BOT_CHECK"
    assert youtube.meta_of(db, db.get(Page, page["id"]))["mode"] == "link"
    assert ("DELETE", f"/jobs/{job.uuid}", None) in on[1].calls


def test_ytfetch_restart_retries_then_gives_up(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    for _ in range(video_jobs.MAX_ATTEMPTS):
        video_jobs.tick()  # starten
        job = _job(db)
        on[1].states.pop(str(job.uuid), None)  # Dienst neu gestartet: kennt den Auftrag nicht
        video_jobs.tick()  # merkt es, setzt zurück
    video_jobs.tick()
    job = _job(db)
    assert job.status == "failed" and job.error_code == "YOUTUBE_FETCH_STUCK"
    assert len(on[1].started()) == video_jobs.MAX_ATTEMPTS


def test_cancel_while_fetching(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    video_jobs.tick()
    job = _job(db)
    r = client.post(f"/api/v1/video-jobs/{job.uuid}/cancel")
    assert r.status_code == 200, r.text
    assert _job(db).status == "cancelled"
    assert ("DELETE", f"/jobs/{job.uuid}", None) in on[1].calls


def test_fetching_reserves_work_space(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    assert video_jobs.originals_bytes(db) == youtube.max_download_bytes(db)


def test_switch_off_fails_waiting_fetch(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    r = client.put("/api/v1/admin/settings", json={"youtube_offline_enabled": False})
    assert r.status_code == 204
    video_jobs.tick()
    job = _job(db)
    assert job.status == "failed" and job.error_code == "YOUTUBE_OFFLINE_DISABLED"
    assert not on[1].started()


def test_clip_change_refused_while_offline_or_running(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    r = client.put(f"/api/v1/youtube/{page['id']}", json={"start": "0:10"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "YOUTUBE_OFFLINE_RUNNING"
    _run_to_done(db, on)
    r = client.put(f"/api/v1/youtube/{page['id']}", json={"start": "0:10"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "YOUTUBE_OFFLINE_CLIP"
    r = _offline(client, page["id"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "YOUTUBE_ALREADY_OFFLINE"


def test_remove_needs_offline_copy(client, on):
    page = _create(client).json()["data"]
    r = client.delete(f"/api/v1/youtube/{page['id']}/offline")
    assert r.status_code == 409 and r.json()["error"]["code"] == "YOUTUBE_NOT_OFFLINE"


def test_foreign_page_is_not_found(client, on, make_teacher):
    page = _create(client).json()["data"]
    teacher, _uid = make_teacher()
    assert _offline(teacher, page["id"]).status_code == 404
    assert teacher.delete(f"/api/v1/youtube/{page['id']}/offline").status_code == 404


def test_mail_names_offline_copy(client, db, on):
    page = _create(client).json()["data"]
    _offline(client, page["id"])
    job = _run_to_done(db, on)
    subject, html, text = video_jobs.render_mail(db, _admin(db), job)
    assert "Offline-Kopie" in subject and "ohne YouTube" in text and "ohne YouTube" in html


# --- Admin ------------------------------------------------------------------------

def test_admin_limits_and_status(client, completed_setup, svc):
    r = client.put("/api/v1/admin/settings", json={"youtube_max_source_minutes": 0})
    assert r.status_code == 422
    r = client.put("/api/v1/admin/settings", json={"youtube_max_download_mb": 6000})
    assert r.status_code == 422
    r = client.put("/api/v1/admin/settings",
                   json={"youtube_max_source_minutes": 30, "youtube_max_download_mb": 800})
    assert r.status_code == 204, r.text
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert (data["youtube_max_source_minutes"], data["youtube_max_download_mb"]) == (30, 800)
    status = client.get("/api/v1/admin/video-jobs/status").json()["data"]
    assert status["ytfetch"]["compatible"] is True and status["ytfetch"]["yt_dlp"] == "2026.12.12"


def test_admin_limits_match_service():
    from app.routers import admin as admin_router

    assert {k: v[:2] for k, v in admin_router.YOUTUBE_LIMITS.items()} == youtube.LIMITS


def test_admin_mask_matches_limits():
    import re
    from pathlib import Path

    html = Path("app/templates/admin/settings.html").read_text(encoding="utf-8")
    for key, (low, high) in youtube.LIMITS.items():
        assert re.search(rf"key: '{key}'.*low: {low}, high: {high}", html), key


def test_dashboard_flag(client, completed_setup, svc, yt_net):  # noqa: F811
    _switches(client, offline=False)
    assert "window.YOUTUBE_OFFLINE = false" in client.get("/dashboard").text
    _switches(client, offline=True)
    html = client.get("/dashboard").text
    assert "window.YOUTUBE_OFFLINE = true" in html
    # Hinweis auf die Höchstlänge steht im Dialog, bevor die Seite angelegt wird.
    assert 'data-hs="youtube-offline-clip-limit"' in html and "ytOfflineClipTooLong()" in html
    # Für Nutzer:innen als Beta gekennzeichnet (Schalter, Hinweis, Menü).
    assert 'data-hs="youtube-offline-beta"' in html and 'data-hs="youtube-offline-beta-note"' in html
