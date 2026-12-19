"""Video-Umwandlung über die Einmal-Adresse und MCP (ADR 0013, Etappe E).

``video_upload_link`` mit Größe und Mail, ``PUT``/``POST /vu/<token>`` mit
``.mov``, ``GET /vu/<token>/status``, das Werkzeug ``video_job_status`` und
die Antwort ``VIDEO_USE_JOBS`` an ``/api/v1/pages``. Der Dienst ist die
Attrappe aus ``test_video_jobs``.
"""
from __future__ import annotations

import io

from sqlalchemy import select

from app.models import Page, VideoJob, VideoUploadLink
from app.services import video_jobs
from app.tests.test_video_jobs import _finish_output, _mov, enabled, svc  # noqa: F401 (Fixtures)

from .test_mcp import _call, _err, _ok, _rpc, _settings, _token, anon, mcp_on  # noqa: F401
from .test_video_mcp import SCOPES, _mp4, _tool_names


def _link(client, token, **arguments) -> dict:
    return _ok(_call(client, token, "video_upload_link", **{"title": "Klassenfahrt", **arguments}))


def _path(url: str) -> str:
    return "/vu/" + url.rsplit("/vu/", 1)[1]


def _put(c, url: str, data: bytes | None = None, name: str | None = "Fahrt.MOV"):
    params = {"name": name} if name else {}
    return c.put(_path(url), params=params, content=data if data is not None else _mov(),
                 headers={"Content-Type": "application/octet-stream"})


def _finish(db, svc) -> VideoJob:
    video_jobs.tick()
    job = db.execute(select(VideoJob)).scalar_one()
    _finish_output(svc, job)
    video_jobs.tick()
    db.expire_all()
    return db.get(VideoJob, job.id)


# --- Werkzeug video_upload_link -----------------------------------------------------

def test_link_reports_conversion(mcp_on, enabled, svc):
    client = mcp_on
    token = _token(client, SCOPES)
    out = _link(client, token, preset="klein", notify_mail=True)
    assert out["converts"] is True and out["size"] == "klein"
    assert out["max_mb"] == 500 and out["max_minutes"] == 20
    assert out["notify_mail"] is True
    assert out["curl"].startswith("curl -T video.mov ")
    assert ".mov" in out["hinweis"] and "video_job_status" in out["hinweis"]

    assert _err(_call(client, token, "video_upload_link", title="X", preset="riesig")) == "INVALID_ARGUMENT"
    assert _err(_call(client, token, "video_upload_link", title="X", preset="klein",
                      target_mb=5)) == "INVALID_ARGUMENT"
    assert _err(_call(client, token, "video_upload_link", title="X", target_mb=101)) == "INVALID_ARGUMENT"


def test_link_without_conversion_stays_mp4(mcp_on, svc):
    client = mcp_on
    _settings(client, video_enabled=True)
    token = _token(client, SCOPES)
    out = _link(client, token)
    assert "converts" not in out and out["max_mb"] == 20
    assert "file=@video.mp4" in out["curl"]
    assert "video_job_status" not in _tool_names(client, token)


# --- Einmal-Adresse mit Umwandlung -------------------------------------------------

def test_put_mov_creates_job_and_status_follows(mcp_on, enabled, svc, anon, db):
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]

    r = _put(anon, url)
    assert r.status_code == 202, r.text
    data = r.json()["data"]
    assert data["status"] == "queued" and data["title"] == "Klassenfahrt"
    assert data["status_url"] == _path(url) + "/status"
    job = db.execute(select(VideoJob)).scalar_one()
    assert data["job"] == str(job.uuid)
    assert job.source == "mcp" and job.preset == "mittel" and job.api_token_id is not None
    link = db.execute(select(VideoUploadLink)).scalar_one()
    assert link.used_at is not None and link.job_id == job.id

    # Verbraucht: kein zweiter Upload, aber der Stand bleibt lesbar.
    assert _put(anon, url).status_code == 410
    status = anon.get(data["status_url"])
    assert status.status_code == 200 and status.json()["data"]["status"] == "queued"

    job = _finish(db, svc)
    assert job.status == "done"
    done = anon.get(data["status_url"]).json()["data"]
    assert done["status"] == "done" and done["page_id"] == job.result_page_id
    assert done["embed_state"] == "private" and done["embed_url"] is None
    # Keine Kontodaten in der Statusantwort.
    assert set(done) == {"job", "status", "title", "progress", "eta_s", "position",
                         "disturbed", "error", "page_id", "embed_url", "embed_state"}


def test_post_multipart_uses_size_and_mail_of_link(mcp_on, enabled, svc, anon, db):
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token, preset="klein", notify_mail=True, is_public=True)["upload_url"]
    r = anon.post(_path(url), files={"file": ("IMG_0001.MOV", io.BytesIO(_mov()), "video/quicktime")})
    assert r.status_code == 202, r.text
    job = db.execute(select(VideoJob)).scalar_one()
    assert job.preset == "klein" and job.notify_mail is True and job.is_public is True

    job = _finish(db, svc)
    page = db.get(Page, job.result_page_id)
    assert page.title == "Klassenfahrt"
    done = anon.get(_path(url) + "/status").json()["data"]
    assert done["embed_state"] == "ok" and done["embed_url"].startswith("https://pages.example.org/p/")


def test_target_mb_of_link(mcp_on, enabled, svc, anon, db):
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token, target_mb=10)["upload_url"]
    assert _put(anon, url).status_code == 202
    job = db.execute(select(VideoJob)).scalar_one()
    assert job.target_mb == 10 and job.preset == "eigen"


def test_failed_upload_keeps_link(mcp_on, enabled, svc, anon, db):
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]
    # Schon ein Auftrag offen (aus dem Dashboard).
    r = client.put("/api/v1/video-jobs/upload", params={"name": "a.mov"}, content=_mov(),
                   headers={"Content-Type": "application/octet-stream"})
    assert r.status_code == 201, r.text
    r = _put(anon, url)
    assert r.status_code == 409 and r.json()["error"]["code"] == "VIDEO_JOB_OPEN"
    assert _put(anon, url, data=b"kein video", name="x.txt").status_code in (415, 422)
    link = db.execute(select(VideoUploadLink)).scalar_one()
    assert link.used_at is None and link.job_id is None
    assert anon.get(_path(url)).status_code == 200


def test_mp4_also_goes_through_job(mcp_on, enabled, svc, anon, db):
    """Mit Umwandlung wandelt die Adresse auch .mp4 um (wie das Dashboard)."""
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]
    r = _put(anon, url, data=_mp4(), name="film.mp4")
    assert r.status_code == 202, r.text
    assert db.execute(select(VideoJob)).scalar_one().original_name == "film.mp4"


def test_form_names_mov_and_loads_script(mcp_on, enabled, svc, anon):
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token, notify_mail=True)["upload_url"]
    html = anon.get(_path(url)).text
    assert ".mov" in html and "video/quicktime" in html
    assert "/static/js/video_upload.js" in html and 'data-convert="1"' in html
    assert "Original wird nach der Umwandlung gelöscht" in html
    assert "bekommst du eine Mail" in html
    assert "500&nbsp;MB" in html


def test_browser_post_shows_converting_page(mcp_on, enabled, svc, anon):
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]
    r = anon.post(_path(url), files={"file": ("a.mov", io.BytesIO(_mov()), "video/quicktime")},
                  headers={"Accept": "text/html"})
    assert r.status_code == 202
    assert "wird jetzt umgewandelt" in r.text and 'data-status-url="' in r.text


def test_status_unknown_or_without_job_is_gone(mcp_on, anon, svc):
    client = mcp_on
    _settings(client, video_enabled=True)
    token = _token(client, SCOPES)
    assert anon.get("/vu/" + "x" * 43 + "/status").status_code == 410
    url = _link(client, token)["upload_url"]
    assert anon.get(_path(url) + "/status").status_code == 410  # noch nicht benutzt
    r = anon.post(_path(url), files={"file": ("film.mp4", io.BytesIO(_mp4()), "video/mp4")})
    assert r.status_code == 201, r.text  # ohne Umwandlung wie bisher
    assert anon.get(_path(url) + "/status").status_code == 410


def test_put_without_conversion_takes_mp4(mcp_on, anon, svc):
    client = mcp_on
    _settings(client, video_enabled=True)
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]
    r = _put(anon, url, data=_mp4(), name=None)
    assert r.status_code == 201, r.text
    assert r.json()["data"]["page_id"]


# --- Werkzeug video_job_status ------------------------------------------------------

def test_job_status_tool(mcp_on, enabled, svc, anon, db):
    client = mcp_on
    token = _token(client, SCOPES)
    assert "video_job_status" in _tool_names(client, token)
    assert _ok(_call(client, token, "video_job_status"))["jobs"] == []

    url = _link(client, token)["upload_url"]
    job_id = _put(anon, url).json()["data"]["job"]
    listed = _ok(_call(client, token, "video_job_status"))["jobs"]
    assert [j["job"] for j in listed] == [job_id] and listed[0]["status"] == "queued"

    _finish(db, svc)
    one = _ok(_call(client, token, "video_job_status", job=job_id))["jobs"][0]
    assert one["status"] == "done" and one["page_id"] and one["embed_state"] == "private"
    assert {"above_original", "original_bytes", "target_mb", "result_bytes"} <= set(one)
    assert _err(_call(client, token, "video_job_status", job="kein-auftrag")) == "NOT_FOUND"


def test_job_status_tool_needs_read_scope_and_permission(mcp_on, enabled, svc):
    client = mcp_on
    token = _token(client, ("folders:read",))
    assert _err(_call(client, token, "video_job_status")) == "SCOPE_DENIED"
    _settings(client, video_convert_enabled=False)
    token = _token(client, SCOPES)
    assert "video_job_status" not in _tool_names(client, token)


def test_job_status_tool_hides_jobs_of_others(mcp_on, enabled, svc, anon, make_teacher):
    client = mcp_on
    token = _token(client, SCOPES)
    url = _link(client, token)["upload_url"]
    job_id = _put(anon, url).json()["data"]["job"]

    teacher, _tid = make_teacher()
    other = _token(teacher, SCOPES)
    assert _ok(_call(teacher, other, "video_job_status"))["jobs"] == []
    assert _err(_call(teacher, other, "video_job_status", job=job_id)) == "NOT_FOUND"


# --- /api/v1/pages mit .mov -----------------------------------------------------------

def test_pages_api_points_mov_to_jobs(client, enabled, svc):
    r = client.post("/api/v1/pages", files={"file": ("a.mov", io.BytesIO(_mov()), "video/quicktime")},
                    data={"title": "A"})
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "VIDEO_USE_JOBS" and "/api/v1/video-jobs/upload" in err["message"]
    r = client.post("/api/v1/pages", files={"file": ("a.mp4", io.BytesIO(_mp4()), "video/mp4")},
                    data={"title": "A"})
    assert r.status_code == 201, r.text
    page_id = r.json()["data"]["id"]
    r = client.post(f"/api/v1/pages/{page_id}/upload",
                    files={"file": ("b.m4v", io.BytesIO(_mov()), "video/mp4")})
    assert r.status_code == 422 and r.json()["error"]["code"] == "VIDEO_USE_JOBS"


def test_pages_api_mov_without_conversion_is_415(client, completed_setup, svc):
    _settings(client, video_enabled=True)
    r = client.post("/api/v1/pages", files={"file": ("a.mov", io.BytesIO(_mov()), "video/quicktime")},
                    data={"title": "A"})
    assert r.status_code == 415 and r.json()["error"]["code"] == "FILE_TYPE_NOT_ALLOWED"
