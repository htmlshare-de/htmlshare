"""Abrufdienst: Prüfung der Eingaben, Befehl, Fehlercodes, Abruf, Abbruch, ffmpeg."""
from __future__ import annotations

import re
import subprocess
import time
import uuid

import pytest

from conftest import TOKEN, sample_ffmpeg

import main


def _job() -> str:
    return str(uuid.uuid4())


def _wait(client, job: str, timeout: float = 20.0) -> dict:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        view = client.get(f"/jobs/{job}", headers=TOKEN).json()
        if view["state"] != "running":
            return view
        time.sleep(0.1)
    raise AssertionError("Abruf wurde nicht fertig")


def _start(client, vid: str, **extra):
    payload = {"job": _job(), "video_id": vid, "max_height": 720,
               "max_bytes": 50 * 1024 * 1024, "max_seconds": 600, **extra}
    return payload["job"], client.post("/jobs", json=payload, headers=TOKEN)


# --- Schnittstelle -------------------------------------------------------------

def test_healthz_reports_api_and_versions(client):
    body = client.get("/healthz").json()
    assert body["api"] == 1
    assert body["yt_dlp"] and body["yt_dlp"] != "unbekannt"
    assert body["max_parallel"] == 1


@pytest.mark.parametrize("headers", [{}, {"X-Ytfetch-Token": "falsch"}])
def test_token_required(client, headers):
    r = client.post("/info", json={"video_id": "okVideo0001"}, headers=headers)
    assert r.status_code == 401


@pytest.mark.parametrize("vid", ["", "short", "okVideo0001x", "../../etc/p", "a b c d e f", "okVideo00/1"])
def test_video_id_checked(client, vid):
    r = client.post("/info", json={"video_id": vid}, headers=TOKEN)
    assert r.status_code == 422


def test_job_id_checked(client):
    r = client.post("/jobs", json={"job": "../x", "video_id": "okVideo0001", "max_height": 720,
                                   "max_bytes": 2 * 1024 * 1024, "max_seconds": 60}, headers=TOKEN)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "JOB_INVALID"


def test_height_checked(client):
    _, r = _start(client, "okVideo0001", max_height=999)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "HEIGHT_INVALID"


# --- Befehl --------------------------------------------------------------------

def test_command_has_no_cookies_plugins_or_config():
    params = main.JobIn(job=_job(), video_id="okVideo0001", max_height=480,
                        max_bytes=10 * 1024 * 1024, max_seconds=300)
    cmd = main.download_command(params.job, params)
    joined = " ".join(cmd)
    assert "--ignore-config" in cmd and "--no-plugin-dirs" in cmd and "--no-cache-dir" in cmd
    for forbidden in ("--cookies", "--cookies-from-browser", "--username", "--password",
                      "--netrc", "--extractor-args", "--proxy", "--exec"):
        assert forbidden not in cmd
    assert cmd[-2:] == ["--", "https://www.youtube.com/watch?v=okVideo0001"]
    assert "--max-filesize" in cmd and str(10 * 1024 * 1024) in cmd
    assert "duration <= 300" in joined
    assert ["--js-runtimes", "deno"] == cmd[cmd.index("--js-runtimes"):cmd.index("--js-runtimes") + 2]


def test_format_only_h264_and_aac():
    sel = main.format_selector(720)
    assert "[vcodec^=avc1][height<=720]" in sel and "[acodec^=mp4a]" in sel
    assert "vp9" not in sel and "av01" not in sel


def test_watch_url_only_from_id():
    with pytest.raises(main.FetchError):
        main.watch_url("https://evil.example/x")


def test_real_ytdlp_accepts_all_options():
    """Die echte yt-dlp-Version im Image kennt jede Option, die der Dienst setzt.

    ``--version`` am Ende: optparse liest alle Optionen davor und bricht bei
    einer unbekannten mit Code 2 ab; ins Netz geht dabei nichts.
    """
    params = main.JobIn(job=_job(), video_id="okVideo0001", max_height=720,
                        max_bytes=10 * 1024 * 1024, max_seconds=300)
    for cmd in (main.download_command(params.job, params), main.info_command("okVideo0001")):
        options = cmd[len(main.YTDLP_CMD):cmd.index("--")]
        r = subprocess.run(["yt-dlp", *options, "--version"], capture_output=True, timeout=60)
        assert r.returncode == 0, r.stderr.decode(errors="replace")[-500:]


# --- Fehlertexte ------------------------------------------------------------------

@pytest.mark.parametrize("text,code", [
    ("ERROR: [youtube] x: Sign in to confirm you’re not a bot.", "BOT_CHECK"),
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "VIDEO_PRIVATE"),
    ("ERROR: [youtube] x: Sign in to confirm your age.", "AGE_RESTRICTED"),
    ("ERROR: [youtube] x: Join this channel to get access to members-only content", "LOGIN_REQUIRED"),
    ("ERROR: [youtube] x: Video unavailable. This video has been removed by the uploader", "VIDEO_UNAVAILABLE"),
    ("ERROR: [youtube] x: Requested format is not available.", "NO_H264"),
    ("ERROR: x: This live event will begin in 3 hours.", "VIDEO_LIVE"),
    ("something new", "FETCH_FAILED"),
])
def test_classify(text, code):
    assert main.classify(text)[0] == code


# --- Angaben ----------------------------------------------------------------------

def test_info_ok(client):
    body = client.post("/info", json={"video_id": "okVideo0001"}, headers=TOKEN).json()
    assert body == {"duration_s": 30, "is_live": False, "license": "youtube",
                    "heights": [360, 480, 720], "age_limit": 0}


def test_info_creative_commons(client):
    body = client.post("/info", json={"video_id": "ccVideo0001"}, headers=TOKEN).json()
    assert body["license"] == "cc-by"


@pytest.mark.parametrize("vid,code", [
    ("privateVid1", "VIDEO_PRIVATE"), ("botcheck001", "BOT_CHECK"),
    ("ageLimit001", "AGE_RESTRICTED"), ("strangeErr1", "FETCH_FAILED"),
])
def test_info_errors(client, vid, code):
    r = client.post("/info", json={"video_id": vid}, headers=TOKEN)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == code


# --- Abruf --------------------------------------------------------------------------

def test_fetch_writes_original_atomically(client, in_dir):
    job, r = _start(client, "okVideo0001")
    assert r.status_code == 202, r.text
    view = _wait(client, job)
    assert view["state"] == "done", view
    assert view["size"] == 1200 and view["bytes"] == 1200
    assert (in_dir / f"{job}.orig").stat().st_size == 1200
    assert not (in_dir / ".ytfetch" / job).exists()


@pytest.mark.parametrize("vid,code", [
    ("longVideo01", "VIDEO_TOO_LONG"), ("liveVideo01", "VIDEO_LIVE"),
    ("noH264Vid01", "NO_H264"), ("botcheck001", "BOT_CHECK"),
])
def test_fetch_refused_before_download(client, in_dir, vid, code):
    job, r = _start(client, vid)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == code
    assert not (in_dir / f"{job}.orig").exists()


def test_fetch_filtered_counts_as_too_long(client, in_dir):
    job, r = _start(client, "filtered001")
    assert r.status_code == 202
    view = _wait(client, job)
    assert view["state"] == "failed"
    assert view["error"]["code"] == "VIDEO_TOO_LONG"
    assert not (in_dir / f"{job}.orig").exists()


def test_fetch_too_large_after_download(client, in_dir):
    """Hält sich yt-dlp nicht an ``--max-filesize``, greift die Prüfung danach."""
    job, r = _start(client, "bigVideo001", max_bytes=1024 * 1024)
    assert r.status_code == 202
    view = _wait(client, job)
    assert view["state"] == "failed"
    assert view["error"]["code"] == "VIDEO_TOO_LARGE"
    assert not (in_dir / f"{job}.orig").exists()


def test_cancel_removes_parts(client, in_dir):
    job, r = _start(client, "slowVideo01")
    assert r.status_code == 202
    assert (in_dir / ".ytfetch" / job).is_dir()
    # Nur einer gleichzeitig.
    _, busy = _start(client, "okVideo0001")
    assert busy.status_code == 429
    assert client.delete(f"/jobs/{job}", headers=TOKEN).status_code == 204
    assert not (in_dir / ".ytfetch" / job).exists()
    assert client.get(f"/jobs/{job}", headers=TOKEN).status_code == 404


def test_progress_adds_parts():
    job = main.Job(job=_job(), video_id="okVideo0001")
    for line in ("HSP 0 1000 NA", "HSP 600 1000 NA", "HSP 1000 1000 NA", "HSP 0 200 NA", "HSP 150 NA 200"):
        main._progress(job, line)
    assert job.bytes == 1150
    assert job.total_bytes == 1200


# --- ffmpeg ---------------------------------------------------------------------------

def _codec_lines(kind: str) -> list[str]:
    out = subprocess.run([f"{main.FFMPEG_DIR}/ffmpeg", "-hide_banner", f"-{kind}"],
                         capture_output=True, text=True, timeout=30).stdout
    body = out.split(" ------", 1)[-1].splitlines()[1:]
    return [line for line in body if re.match(r"^ [VAS]", line)]


def test_service_ffmpeg_has_no_codecs():
    assert _codec_lines("decoders") == []
    assert _codec_lines("encoders") == []


def test_service_ffmpeg_merges_like_ytdlp(tmp_path):
    """So fügt yt-dlp Bild und Ton zusammen (``-c copy``); das muss ohne Decoder gehen."""
    video, audio, out = tmp_path / "v.mp4", tmp_path / "a.m4a", tmp_path / "out.mp4"
    sample_ffmpeg("-f", "lavfi", "-i", "testsrc2=size=320x240:rate=25", "-t", "2",
                  "-c:v", "libx264", "-pix_fmt", "yuv420p", str(video))
    sample_ffmpeg("-f", "lavfi", "-i", "sine=frequency=440", "-t", "2", "-c:a", "aac", str(audio))
    r = subprocess.run([
        f"{main.FFMPEG_DIR}/ffmpeg", "-y", "-loglevel", "error",
        "-i", f"file:{video}", "-i", f"file:{audio}", "-c", "copy",
        "-map", "0:v:0", "-map", "1:a:0", "-movflags", "+faststart", f"file:{out}",
    ], capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode(errors="replace")
    assert out.stat().st_size > 0
