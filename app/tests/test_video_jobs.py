"""Aufträge der Video-Umwandlung (ADR 0013).

Der Umwandlungsdienst ist hier eine Attrappe (``video_jobs._call``); den
echten Dienst prüfen ``transcoder/tests``. Geprüft wird alles, was die App
tut: Annehmen, Größenrechnung, Schlange, Fortschritt, fertige Seite,
Neustart des Dienstes, Abbrechen, Nochmal, Abschalten, Mail, Aufräumen und
die Admin-Einstellungen.
"""
from __future__ import annotations

import asyncio
import re
import uuid as uuid_pkg
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from app.exceptions import AppError
from app.models import Page, User, VideoJob
from app.services import storage, video, video_jobs

# Vor jeder Attrappe gemerkt: die echte Größe des Originals in MB.
REAL_ORIGINAL_MB = video_jobs.original_mb

PROBE = {
    "duration_s": 60.0, "width": 1920, "height": 1080, "rotation": 0, "fps": 30.0,
    "video_codec": "h264", "audio_codec": "aac", "hdr": False,
}


def _mp4(size: int = 4096) -> bytes:
    head = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
    return head + b"a" * (size - len(head))


def _mov(size: int = 8192) -> bytes:
    head = b"\x00\x00\x00\x14ftypqt  \x00\x00\x00\x00qt  "
    return head + b"m" * (size - len(head))


class FakeTranscoder:
    """Merkt sich Aufrufe; ``states[uuid]`` ist die Antwort auf ``GET /jobs/<uuid>``."""

    def __init__(self, probe: dict | None = None):
        self.probe = dict(probe or PROBE)
        self.calls: list[tuple[str, str, dict | None]] = []
        self.states: dict[str, dict | None] = {}
        self.unreachable = False

    def __call__(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if self.unreachable:
            raise video_jobs.TranscoderUnavailable("weg")
        if (method, path) == ("POST", "/probe"):
            return dict(self.probe)
        if (method, path) == ("POST", "/jobs"):
            self.states.setdefault(payload["job"], {"state": "running", "out_time_s": 0,
                                                     "duration_s": self.probe["duration_s"]})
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
    fake = FakeTranscoder()
    monkeypatch.setattr(video_jobs, "_call", fake)
    monkeypatch.setattr(video_jobs, "configured", lambda: True)
    monkeypatch.setattr(video_jobs, "IN_DIR", tmp_path / "in")
    monkeypatch.setattr(video_jobs, "OUT_DIR", tmp_path / "out")
    # Die Testdateien sind ein paar KB groß und keine echten Videos; ihre
    # Größe soll die Stufen nicht begrenzen. Die Grenze „nie größer als das
    # Original“ prüfen die Tests mit ``REAL_ORIGINAL_MB``.
    monkeypatch.setattr(video_jobs, "original_mb", lambda job: None)
    (tmp_path / "in").mkdir()
    (tmp_path / "out").mkdir()
    return fake


@pytest.fixture
def enabled(client, completed_setup):
    r = client.put("/api/v1/admin/settings",
                   json={"video_enabled": True, "video_convert_enabled": True})
    assert r.status_code == 204, r.text


def _admin(db) -> User:
    db.expire_all()
    return db.execute(select(User).where(User.email == "admin@example.com")).scalar_one()


async def _chunks(data: bytes):
    for i in range(0, len(data), 3000):
        yield data[i:i + 3000]


def _upload(db, data: bytes | None = None, *, name="iPad Film.MOV", **kwargs) -> VideoJob:
    data = data if data is not None else _mov()
    return asyncio.run(video_jobs.receive_upload(
        db, _admin(db), _chunks(data), filename=name, content_length=len(data), **kwargs))


def _job(db, job: VideoJob) -> VideoJob:
    db.expire_all()
    return db.get(VideoJob, job.id)


def _finish_output(svc, job: VideoJob, data: bytes | None = None) -> None:
    video_jobs.out_path(job).write_bytes(data if data is not None else _mp4())
    svc.states[str(job.uuid)] = {"state": "done", "size": len(data or b"x" * 4096)}


# --- Größe und Qualität ----------------------------------------------------------

def test_plan_params_follow_the_ladder():
    p = video_jobs.plan_params(PROBE, 20)
    assert p["total_kbps"] == int(20 * 8192 / 60 * 0.97)
    assert p["audio_kbps"] == 96 and p["video_kbps"] == p["total_kbps"] - 96
    assert p["height"] == 1080
    assert video_jobs.plan_params(PROBE, 13)["height"] == 720
    assert video_jobs.plan_params(PROBE, 7)["height"] == 480
    low = video_jobs.plan_params(PROBE, 3)
    assert low["height"] == 360 and low["audio_kbps"] == 64


def test_plan_params_never_scale_up():
    small = dict(PROBE, width=640, height=480)
    assert video_jobs.plan_params(small, 20)["height"] == 480
    portrait = dict(PROBE, width=1080, height=1920)
    assert video_jobs.plan_params(portrait, 20)["height"] == 1080


def test_plan_params_without_audio_and_too_small():
    silent = dict(PROBE, audio_codec=None)
    assert video_jobs.plan_params(silent, 13)["audio_kbps"] == 0
    with pytest.raises(AppError) as exc:
        video_jobs.plan_params(dict(PROBE, duration_s=20 * 60), 1)
    assert exc.value.detail["code"] == "VIDEO_TARGET_TOO_SMALL"


def test_suggestions_offer_three_sizes(db, enabled, svc):
    job = _upload(db)
    data = video_jobs.view(db, _job(db, job), with_suggestions=True)
    items = {i["preset"]: i for i in data["suggestions"]["items"]}
    assert items["klein"]["mb"] == 7 and items["klein"]["height"] == 480
    assert items["mittel"]["mb"] == 13 and items["mittel"]["height"] == 720
    assert items["gross"]["mb"] <= 20  # Grenze der Instanz: 20 MB
    assert data["suggestions"]["default"] == "mittel"
    assert data["suggestions"]["min_mb"] == 2


def _suggest_for(db, monkeypatch, original_mb: int) -> dict:
    job = _job(db, _upload(db))
    job.original_bytes = original_mb * 1024 * 1024
    db.commit()
    monkeypatch.setattr(video_jobs, "original_mb", REAL_ORIGINAL_MB)
    return video_jobs.suggestions(db, _admin(db), job)


def test_suggestions_never_exceed_small_original(db, enabled, svc, monkeypatch):
    s = _suggest_for(db, monkeypatch, 8)
    items = {i["preset"]: i for i in s["items"]}
    # klein (7 MB) bleibt, mittel (13) fällt aufs Original (8), groß fällt weg.
    assert items["klein"]["mb"] == 7 and items["klein"]["at_original"] is False
    assert items["mittel"]["mb"] == 8 and items["mittel"]["at_original"] is True
    assert "gross" not in items
    assert s["max_mb"] == 8 and s["capped_by_original"] is True
    assert s["default"] == "mittel"


def test_suggestions_with_large_original_are_unchanged(db, enabled, svc, monkeypatch):
    s = _suggest_for(db, monkeypatch, 400)
    items = {i["preset"]: i for i in s["items"]}
    assert items["klein"]["mb"] == 7 and items["mittel"]["mb"] == 13
    assert s["max_mb"] == 20 and s["capped_by_original"] is False
    assert not any(i["at_original"] for i in s["items"])


def test_suggestions_mark_same_height_as_sharper(db, enabled, svc, monkeypatch):
    job = _job(db, _upload(db))
    job.probe = {**job.probe, "width": 1280, "height": 720}
    db.commit()
    s = video_jobs.suggestions(db, _admin(db), job)
    items = {i["preset"]: i for i in s["items"]}
    assert items["mittel"]["height"] == 720 and items["mittel"]["sharper"] is False
    assert items["gross"]["height"] == 720 and items["gross"]["sharper"] is True


def test_original_size_rounds_down():
    """7,4 MB Original → Grenze 7 MB, sonst wird das Ergebnis größer als das Original."""
    job = VideoJob(original_bytes=7_809_058)
    assert video_jobs.original_mb(job) == 7
    assert video_jobs.original_mb(VideoJob(original_bytes=300_000)) == 1
    assert video_jobs.original_mb(VideoJob(original_bytes=0)) is None


def test_own_size_is_capped_at_original(db, enabled, svc, monkeypatch):
    job = _job(db, _upload(db))
    job.original_bytes = 5 * 1024 * 1024
    db.commit()
    monkeypatch.setattr(video_jobs, "original_mb", REAL_ORIGINAL_MB)
    assert video_jobs.resolve_target(db, _admin(db), job, preset=None, target_mb=15) == ("eigen", 5)
    with pytest.raises(AppError):
        video_jobs.resolve_target(db, _admin(db), job, preset=None, target_mb=25)  # über 20 MB


def _small_original(db, monkeypatch, *, size: int, duration_s: float, max_mb: int = 20) -> VideoJob:
    from app.services import settings as settings_repo

    settings_repo.set_value(db, "video_max_upload_mb", max_mb)
    job = _job(db, _upload(db))
    job.original_bytes = size
    job.probe = {**job.probe, "duration_s": duration_s}
    db.commit()
    monkeypatch.setattr(video_jobs, "original_mb", REAL_ORIGINAL_MB)
    return job


def test_original_under_one_mb_is_marked_above_original(db, enabled, svc, monkeypatch):
    """Issue #4: 8 s, 165 KB (HEVC vom iPhone) → Ziel 1 MB, also größer."""
    job = _small_original(db, monkeypatch, size=165 * 1024, duration_s=8.0)
    s = video_jobs.suggestions(db, _admin(db), job)
    assert [i["mb"] for i in s["items"]] == [1]
    item = s["items"][0]
    assert item["above_original"] is True and item["at_original"] is False
    assert s["above_original"] is True and s["capped_by_original"] is False
    assert video_jobs.resolve_target(db, _admin(db), job, preset="mittel", target_mb=None)[1] == 1


def test_original_below_floor_for_its_length_is_marked(db, enabled, svc, monkeypatch):
    """Issue #4: 20 min mit 20 MB liegt unter der Untergrenze (33 MB)."""
    job = _small_original(db, monkeypatch, size=20 * 1024 * 1024, duration_s=1200.0, max_mb=100)
    s = video_jobs.suggestions(db, _admin(db), job)
    assert s["min_mb"] == 33 and s["max_mb"] == 33
    assert [i["mb"] for i in s["items"]] == [33]
    assert s["items"][0]["above_original"] is True and s["items"][0]["at_original"] is False
    assert s["above_original"] is True and s["capped_by_original"] is False


def test_normal_original_is_not_marked(db, enabled, svc, monkeypatch):
    # Ein offener Auftrag je Konto: dieselbe Zeile mit zwei Größen prüfen.
    job = _job(db, _upload(db))
    monkeypatch.setattr(video_jobs, "original_mb", REAL_ORIGINAL_MB)
    for size_mb in (8, 400):
        job.original_bytes = size_mb * 1024 * 1024
        db.commit()
        s = video_jobs.suggestions(db, _admin(db), job)
        assert s["above_original"] is False, size_mb
        assert not any(i["above_original"] for i in s["items"]), size_mb


def test_view_reports_above_original(db, enabled, svc, monkeypatch):
    job = _small_original(db, monkeypatch, size=165 * 1024, duration_s=8.0)
    assert video_jobs.view(db, job)["above_original"] is False  # noch kein Ziel
    job.target_mb = 1
    db.commit()
    assert video_jobs.view(db, job)["above_original"] is True
    # Fertig: zählt die echte Größe des Ergebnisses.
    job.result_bytes = 902 * 1024
    db.commit()
    assert video_jobs.view(db, job)["above_original"] is True
    job.result_bytes = 150 * 1024
    db.commit()
    assert video_jobs.view(db, job)["above_original"] is False


def test_dialog_has_note_for_small_originals(client, completed_setup):
    from pathlib import Path

    root = Path(__file__).resolve().parent.parent
    html = (root / "templates" / "dashboard.html").read_text(encoding="utf-8")
    js = (root / "static" / "js" / "video_jobs.js").read_text(encoding="utf-8")
    assert 'data-hs="video-above-original"' in html and "item.above_original" in html
    assert "vjAboveOriginal()" in js and "schon sehr klein" in js


# --- Annehmen -------------------------------------------------------------------------

def test_tick_leaves_upload_in_progress_alone(db, enabled, svc):
    """Fehler aus der Sichtprüfung: Der Takt prüfte eine halbe Datei und löschte sie."""
    data = _mov(9000)
    probed_meanwhile = []

    async def chunks():
        yield data[:3000]
        probed_meanwhile.append(video_jobs.tick()["probed"])
        yield data[3000:]

    job = asyncio.run(video_jobs.receive_upload(
        db, _admin(db), chunks(), filename="Fahrt.mov", content_length=len(data)))
    assert probed_meanwhile == [0]
    job = _job(db, job)
    assert job.status == "probed" and job.original_bytes == len(data)
    assert len([c for c in svc.calls if c[1] == "/probe"]) == 1


def test_probe_runs_once(db, enabled, svc):
    job = _job(db, _upload(db))
    assert job.status == "probed"
    video_jobs.probe_job(db, job)  # zweiter Aufruf, etwa vom Takt: lässt aus
    video_jobs.tick()
    assert len([c for c in svc.calls if c[1] == "/probe"]) == 1


def test_upload_is_probed_and_waits_for_choice(db, enabled, svc):
    job = _job(db, _upload(db))
    assert job.status == "probed"
    assert job.probe["video_codec"] == "h264"
    assert job.title == "iPad Film"
    assert job.original_bytes == len(_mov())
    assert video_jobs.in_path(job).read_bytes() == _mov()


def test_wrong_extension_and_header(db, enabled, svc):
    with pytest.raises(AppError) as exc:
        _upload(db, name="film.avi")
    assert exc.value.detail["code"] == "VIDEO_TYPE"
    with pytest.raises(AppError) as exc:
        _upload(db, b"kein video" * 100)
    assert exc.value.detail["code"] == "VIDEO_NOT_MOV"
    assert db.execute(select(VideoJob)).first() is None
    assert list(video_jobs.IN_DIR.iterdir()) == []


def test_one_open_job_per_person(db, enabled, svc):
    _upload(db)
    with pytest.raises(AppError) as exc:
        _upload(db)
    assert exc.value.status_code == 409 and exc.value.detail["code"] == "VIDEO_JOB_OPEN"


def test_input_limit_and_switch(db, client, enabled, svc):
    r = client.put("/api/v1/admin/settings", json={"video_convert_max_input_mb": 10})
    assert r.status_code == 204
    with pytest.raises(AppError) as exc:
        asyncio.run(video_jobs.receive_upload(
            db, _admin(db), _chunks(_mov()), filename="a.mov", content_length=11 * 1024 * 1024))
    assert exc.value.detail["code"] == "VIDEO_INPUT_TOO_LARGE"
    client.put("/api/v1/admin/settings", json={"video_convert_enabled": False})
    with pytest.raises(AppError) as exc:
        _upload(db)
    assert exc.value.detail["code"] == "VIDEO_CONVERT_DISABLED"


def test_too_long_video_fails(db, enabled, svc):
    svc.probe["duration_s"] = 21 * 60
    job = _job(db, _upload(db))
    assert job.status == "failed" and job.error_code == "VIDEO_TOO_LONG"
    assert not video_jobs.in_path(job).exists()


def test_probe_waits_while_service_is_down(db, enabled, svc):
    svc.unreachable = True
    job = _job(db, _upload(db))
    assert job.status == "uploaded"
    svc.unreachable = False
    video_jobs.tick()
    assert _job(db, job).status == "probed"


# --- Ablauf ---------------------------------------------------------------------------

def test_full_run_creates_video_page(db, enabled, svc):
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="mittel")
    job = _job(db, job)
    assert job.status == "queued" and job.target_mb == 13 and job.params["height"] == 720

    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "running" and job.attempts == 1
    sent = svc.started()[0]
    assert sent["height"] == 720 and sent["threads"] == 1 and sent["max_seconds"] == 20 * 60

    svc.states[str(job.uuid)] = {"state": "running", "out_time_s": 30, "duration_s": 60, "speed": 1.5}
    video_jobs.tick()
    job = _job(db, job)
    assert job.progress == 50 and job.eta_s == 20

    _finish_output(svc, job)
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "done" and job.progress == 100
    page = db.get(Page, job.result_page_id)
    assert page.kind == video.KIND and page.title == "iPad Film"
    assert storage.resolve_entry_file(page).read_bytes() == _mp4()
    assert not video_jobs.in_path(job).exists()
    assert not video_jobs.out_path(job).exists()
    assert job.original_deleted_at is not None
    assert ("DELETE", f"/jobs/{job.uuid}", None) in svc.calls


def test_result_as_new_version(db, client, enabled, svc):
    import io

    r = client.post("/api/v1/pages", files={"file": ("alt.mp4", io.BytesIO(_mp4(2048)), "video/mp4")},
                    data={"title": "Alt", "is_public": "true"})
    assert r.status_code == 201, r.text
    page_id = r.json()["data"]["id"]
    job = _upload(db, page_id=page_id)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein", page_id=page_id)
    video_jobs.tick()
    _finish_output(svc, _job(db, job), _mp4(5000))
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "done" and job.result_page_id == page_id
    page = db.get(Page, page_id)
    assert page.active_version == 2
    assert storage.resolve_entry_file(page).stat().st_size == 5000


def test_service_restart_requeues_then_gives_up(db, enabled, svc):
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein")
    video_jobs.tick()
    key = str(job.uuid)
    for expected in (2, 3):
        svc.states[key] = None  # Dienst kennt den Auftrag nicht mehr
        video_jobs.tick()
        svc.states.pop(key, None)
        assert _job(db, job).attempts == expected
    svc.states[key] = None
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "failed" and job.error_code == "VIDEO_STUCK"
    assert video_jobs.in_path(job).exists()  # bleibt für „Nochmal“


def test_unreachable_service_changes_nothing(db, enabled, svc):
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein")
    video_jobs.tick()
    svc.unreachable = True
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "running" and job.attempts == 1


def test_parallel_limit(db, client, enabled, svc, make_teacher):
    _c, teacher_id = make_teacher()
    teacher = db.get(User, teacher_id)
    jobs = []
    for user in (_admin(db), teacher):
        data = _mov()
        j = asyncio.run(video_jobs.receive_upload(db, user, _chunks(data), filename="x.mov",
                                                  content_length=len(data)))
        video_jobs.start(db, db.get(User, user.id), _job(db, j), preset="klein")
        jobs.append(j)
    video_jobs.tick()
    states = sorted(_job(db, j).status for j in jobs)
    assert states == ["queued", "running"]
    assert video_jobs.queue_position(db, next(_job(db, j) for j in jobs
                                              if _job(db, j).status == "queued")) == 1


def test_cancel_running(db, enabled, svc):
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein")
    video_jobs.tick()
    video_jobs.cancel(db, _admin(db), _job(db, job))
    job = _job(db, job)
    assert job.status == "cancelled"
    assert not video_jobs.in_path(job).exists()
    assert ("DELETE", f"/jobs/{job.uuid}", None) in svc.calls
    # Danach darf die Person wieder hochladen.
    _upload(db)


def test_failed_encode_can_be_retried(db, enabled, svc):
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="gross")
    video_jobs.tick()
    svc.states[str(job.uuid)] = {"state": "failed", "error": {"code": "ENCODE_FAILED", "message": "x"}}
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "failed" and "beschädigt" in job.error
    assert video_jobs.view(db, job)["can_retry"] is True
    svc.states.pop(str(job.uuid))
    video_jobs.retry(db, _admin(db), job, preset="klein")
    job = _job(db, job)
    assert job.status == "queued" and job.preset == "klein" and job.attempts == 0


def test_result_too_large_keeps_original(db, client, enabled, svc):
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein")
    video_jobs.tick()
    client.put("/api/v1/admin/settings", json={"video_max_upload_mb": 1})
    _finish_output(svc, _job(db, job), _mp4(2 * 1024 * 1024))
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "failed" and job.error_code == "VIDEO_TOO_LARGE"
    assert video_jobs.in_path(job).exists()
    assert db.execute(select(Page).where(Page.kind == "video")).first() is None


def test_switch_off_fails_queued_jobs(db, client, enabled, svc):
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein")
    client.put("/api/v1/admin/settings", json={"video_convert_enabled": False})
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "failed" and job.error_code == "VIDEO_CONVERT_DISABLED"
    assert svc.started() == []


def test_foreign_job_is_not_found(db, enabled, svc, make_teacher):
    job = _upload(db)
    _c, teacher_id = make_teacher()
    teacher = db.get(User, teacher_id)
    with pytest.raises(AppError) as exc:
        video_jobs.get_own(db, teacher, str(job.uuid))
    assert exc.value.status_code == 404
    with pytest.raises(AppError):
        video_jobs.cancel(db, teacher, _job(db, job))


# --- Mail -----------------------------------------------------------------------------

def test_mail_when_done(db, enabled, svc, monkeypatch):
    sent = []

    async def fake_send(db_, **kwargs):
        sent.append(kwargs)

    monkeypatch.setattr(video_jobs.mail, "send", fake_send)
    monkeypatch.setattr(video_jobs.mail, "is_configured", lambda values: True)
    job = _upload(db, notify_mail=True)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein")
    video_jobs.tick()
    _finish_output(svc, _job(db, job))
    video_jobs.tick()
    assert len(sent) == 1
    assert sent[0]["kind"] == "video" and "iPad Film" in sent[0]["subject"]
    assert "/dashboard" in sent[0]["body_text"]
    assert _job(db, job).mail_sent_at is not None
    video_jobs.tick()
    assert len(sent) == 1


def test_no_mail_without_tick_box(db, enabled, svc, monkeypatch):
    sent = []

    async def fake_send(db_, **kwargs):
        sent.append(kwargs)

    monkeypatch.setattr(video_jobs.mail, "send", fake_send)
    monkeypatch.setattr(video_jobs.mail, "is_configured", lambda values: True)
    job = _upload(db)
    video_jobs.start(db, _admin(db), _job(db, job), preset="klein")
    video_jobs.tick()
    _finish_output(svc, _job(db, job))
    video_jobs.tick()
    assert sent == []


# --- Aufräumen ------------------------------------------------------------------------

def test_unchosen_jobs_expire(db, enabled, svc):
    job = _job(db, _upload(db))
    job.probed_at = datetime.now(timezone.utc) - timedelta(hours=25)
    db.commit()
    video_jobs.tick()
    job = _job(db, job)
    assert job.status == "cancelled" and job.error_code == "VIDEO_CHOICE_TIMEOUT"
    assert not video_jobs.in_path(job).exists()


def test_orphans_and_history(db, enabled, svc):
    import os
    import time

    orphan = video_jobs.IN_DIR / f"{uuid_pkg.uuid4()}.orig"
    orphan.write_bytes(b"x")
    old = time.time() - 7200
    os.utime(orphan, (old, old))
    job = _job(db, _upload(db))
    os.utime(video_jobs.in_path(job), (old, old))
    video_jobs.tick()
    assert not orphan.exists()
    assert video_jobs.in_path(job).exists()  # gehört zu einem offenen Auftrag

    video_jobs.cancel(db, _admin(db), _job(db, job))
    job = _job(db, job)
    job.finished_at = datetime.now(timezone.utc) - timedelta(days=31)
    db.commit()
    assert video_jobs.cleanup(db) == 1
    db.commit()
    assert db.execute(select(VideoJob)).first() is None


# --- Admin ----------------------------------------------------------------------------

def test_admin_settings_ranges(client, completed_setup):
    r = client.put("/api/v1/admin/settings", json={"video_convert_parallel": 5})
    assert r.status_code == 422
    r = client.put("/api/v1/admin/settings", json={"video_convert_parallel": 2,
                                                   "video_max_upload_mb": 100})
    assert r.status_code == 204, r.text
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["video_convert_parallel"] == 2 and data["video_max_upload_mb"] == 100
    assert client.put("/api/v1/admin/settings", json={"video_max_upload_mb": 101}).status_code == 422


def test_admin_status(client, completed_setup, db):
    r = client.get("/api/v1/admin/video-jobs/status")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["configured"] is False and data["service_ok"] is False
    assert data["open"] == 0 and data["work_max_mb"] == 2000


def test_mask_matches_limits():
    html = (Path(__file__).resolve().parents[1] / "templates/admin/settings.html").read_text("utf-8")
    found = {k: (int(lo), int(hi)) for k, lo, hi in re.findall(
        r"key: '(video_convert_[a-z_]+)', label: '[^']+', low: (\d+), high: (\d+)", html)}
    assert found == video_jobs.LIMITS
    from app.routers import admin as admin_router

    assert {k: v[:2] for k, v in admin_router.VIDEO_CONVERT_LIMITS.items()} == video_jobs.LIMITS


def test_group_switch_inherits(db, client, enabled):
    from app.services import group_settings

    assert "video_convert_enabled" in group_settings.SPECS
    for key in video_jobs.LIMITS:
        assert key in group_settings.INSTANCE_ONLY
