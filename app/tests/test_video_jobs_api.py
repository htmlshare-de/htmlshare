"""Video-Umwandlung: Adressen ``/api/v1/video-jobs`` und Dashboard (ADR 0013).

Der Dienst ist die Attrappe aus ``test_video_jobs``.
"""
from __future__ import annotations

import io
import json
import re
from pathlib import Path

from sqlalchemy import select

from app.models import Page, VideoJob
from app.services import video_jobs
from app.tests.test_video_jobs import _finish_output, _mov, _mp4, enabled, svc  # noqa: F401 (Fixtures)

BASE = "/api/v1/video-jobs"


def _put(client, data=None, **params):
    query = {"name": "Klassenfahrt.MOV", **params}
    return client.put(f"{BASE}/upload", params=query, content=data if data is not None else _mov(),
                      headers={"Content-Type": "application/octet-stream"})


def test_upload_answers_with_suggestions(client, enabled, svc):
    r = _put(client)
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["status"] == "probed" and data["title"] == "Klassenfahrt"
    assert data["source"] == "web"
    assert {i["preset"] for i in data["suggestions"]["items"]} >= {"klein", "mittel"}
    assert data["probe"]["duration_s"] == 60.0


def test_dialog_flow(client, db, enabled, svc):
    folder = client.post("/api/v1/folders", json={"name": "Physik"}).json()["data"]["id"]
    job_id = _put(client).json()["data"]["id"]
    r = client.post(f"{BASE}/{job_id}/start", json={
        "preset": "klein", "title": "Fahrt", "folder_id": folder, "notify_mail": True})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["status"] == "queued" and data["position"] == 1
    assert data["target_mb"] == 7 and data["notify_mail"] is True
    assert data["target_folder_id"] == folder and data["title"] == "Fahrt"

    video_jobs.tick()
    job = db.execute(select(VideoJob)).scalar_one()
    _finish_output(svc, job)
    video_jobs.tick()
    listed = client.get(BASE).json()["data"]
    assert listed[0]["status"] == "done" and listed[0]["seen"] is False
    page = db.get(Page, listed[0]["result_page_id"])
    assert page.folder_id == folder and page.title == "Fahrt"
    assert client.post(f"{BASE}/{job_id}/seen").status_code == 204
    assert client.get(f"{BASE}/{job_id}").json()["data"]["seen"] is True


def test_custom_size_and_bounds(client, enabled, svc):
    job_id = _put(client).json()["data"]["id"]
    r = client.post(f"{BASE}/{job_id}/start", json={"target_mb": 25})
    assert r.status_code == 413  # über der Video-Grenze von 20 MB
    r = client.post(f"{BASE}/{job_id}/start", json={"target_mb": 10})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["preset"] == "eigen" and data["target_mb"] == 10


def test_start_param_queues_without_dialog(client, enabled, svc):
    data = _put(client, start="true").json()["data"]
    assert data["status"] == "queued" and data["preset"] == "mittel"
    assert "suggestions" not in data
    assert _put(client).status_code == 409


def test_cancel_and_upload_again(client, enabled, svc):
    job_id = _put(client).json()["data"]["id"]
    r = client.post(f"{BASE}/{job_id}/cancel")
    assert r.status_code == 200 and r.json()["data"]["status"] == "cancelled"
    assert client.post(f"{BASE}/{job_id}/cancel").status_code == 409
    assert _put(client).status_code == 201


def test_errors_of_the_upload(client, enabled, svc):
    r = _put(client, name="film.avi")
    assert r.status_code == 422 and r.json()["error"]["code"] == "VIDEO_TYPE"
    r = _put(client, data=b"x" * 100)
    assert r.status_code == 422 and r.json()["error"]["code"] == "VIDEO_NOT_MOV"
    assert client.get(BASE).json()["data"] == []


def test_switch_off_refuses_upload(client, completed_setup, svc):
    client.put("/api/v1/admin/settings", json={"video_enabled": True})
    r = _put(client)
    assert r.status_code == 403 and r.json()["error"]["code"] == "VIDEO_CONVERT_DISABLED"


def test_foreign_job_is_404(client, enabled, svc, make_teacher):
    job_id = _put(client).json()["data"]["id"]
    teacher, _uid = make_teacher()
    for method, path in (("GET", ""), ("POST", "/start"), ("POST", "/cancel"),
                         ("POST", "/retry"), ("POST", "/seen")):
        r = teacher.request(method, f"{BASE}/{job_id}{path}")
        assert r.status_code == 404, (method, path, r.text)
    assert teacher.get(BASE).json()["data"] == []
    assert client.get(f"{BASE}/{job_id}").status_code == 200


def test_new_version_of_a_video(client, db, enabled, svc):
    r = client.post("/api/v1/pages", files={"file": ("alt.mp4", io.BytesIO(_mp4()), "video/mp4")},
                    data={"title": "Alt", "is_public": "true"})
    page_id = r.json()["data"]["id"]
    data = _put(client, page_id=page_id).json()["data"]
    assert data["target_page_id"] == page_id
    r = client.post(f"{BASE}/{data['id']}/start", json={"preset": "klein"})
    assert r.status_code == 200 and r.json()["data"]["target_page_id"] == page_id
    html_page = client.post("/api/v1/pages", files={"file": ("a.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
                            data={"title": "HTML"}).json()["data"]["id"]
    client.post(f"{BASE}/{data['id']}/cancel")
    r = _put(client, page_id=html_page)
    assert r.status_code == 409 and r.json()["error"]["code"] == "KIND_MISMATCH"


# --- Dashboard -----------------------------------------------------------------------

def _window(html: str, name: str):
    m = re.search(rf"window\.{name} = (.*?);\n", html)
    assert m, name
    return json.loads(m.group(1))


def test_dashboard_shows_strip_and_config(client, enabled, svc):
    _put(client)
    html = client.get("/dashboard").text
    assert 'data-hs="video-jobs"' in html and 'data-hs="video-convert-dialog"' in html
    assert "/static/js/video_jobs.js" in html
    config = _window(html, "VIDEO_CONVERT")
    assert config == {"enabled": True, "max_input_mb": 500, "max_minutes": 20, "max_mb": 20}
    jobs = _window(html, "VIDEO_JOBS")
    assert len(jobs) == 1 and jobs[0]["status"] == "probed"
    assert ".mov, .mp4, .m4v" in html
    assert ",.mov,.m4v" in html  # „Neue Version“ nimmt die Endungen an


def test_dashboard_without_conversion(client, completed_setup, svc):
    client.put("/api/v1/admin/settings", json={"video_enabled": True})
    html = client.get("/dashboard").text
    assert _window(html, "VIDEO_CONVERT")["enabled"] is False
    assert ".mov, .mp4, .m4v" not in html
    assert "oder ein Video (.mp4" in html


def test_dashboard_without_service_token(client, enabled, monkeypatch):
    monkeypatch.setattr(video_jobs, "configured", lambda: False)
    html = client.get("/dashboard").text
    assert _window(html, "VIDEO_CONVERT")["enabled"] is False


def test_js_ladder_matches_service():
    js = (Path(__file__).resolve().parents[1] / "static/js/video_jobs.js").read_text("utf-8")
    m = re.search(r"const VJ_LADDER = (\[.*?\]);", js)
    assert m
    assert [tuple(x) for x in json.loads(m.group(1))] == list(video_jobs.HEIGHT_LADDER)
    for value in (video_jobs.AUDIO_KBPS, video_jobs.AUDIO_KBPS_LOW, video_jobs.AUDIO_LOW_BELOW_TOTAL,
                  video_jobs.MIN_VIDEO_KBPS, video_jobs.CONTAINER_FACTOR):
        assert str(value) in js, value
