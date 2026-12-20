"""Umwandeln: Ergebnis, Fortschritt, Abbrechen, Grenzen, Anmeldung."""
from __future__ import annotations

import time

import pytest

from conftest import OUT_DIR, TOKEN, ffprobe, job_body, wait_for


def _start(client, job, **over):
    return client.post("/jobs", json=job_body(job, **over), headers=TOKEN)


def _atoms(path) -> list[bytes]:
    """Oberste MP4-Boxen der Reihe nach."""
    data = path.read_bytes()
    pos, names = 0, []
    while pos + 8 <= len(data):
        size = int.from_bytes(data[pos:pos + 4], "big")
        names.append(data[pos + 4:pos + 8])
        if size == 1:
            size = int.from_bytes(data[pos + 8:pos + 16], "big")
        if size < 8:
            break
        pos += size
    return names


def _video(info: dict) -> dict:
    return next(s for s in info["streams"] if s["codec_type"] == "video")


def test_h264_result(client, put_input):
    job = put_input("h264")
    r = _start(client, job)
    assert r.status_code == 202, r.text
    done = wait_for(client, job)
    assert done["state"] == "done", done
    out = OUT_DIR / f"{job}.mp4"
    assert out.is_file() and done["size"] == out.stat().st_size
    assert not (OUT_DIR / f"{job}.part.mp4").exists()

    info = ffprobe(out)
    v = _video(info)
    assert v["codec_name"] == "h264"
    assert v["profile"] == "High"
    assert v["pix_fmt"] == "yuv420p"
    assert v["height"] == 360  # nie größer als das Original
    a = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert a["codec_name"] == "aac" and a["channels"] == 2
    # +faststart: der Index steht vor den Daten
    names = _atoms(out)
    assert names.index(b"moov") < names.index(b"mdat")


def test_metadata_is_removed(client, put_input):
    """Aufnahmeort und Gerät aus dem Original stehen nicht im Ergebnis."""
    job = put_input("h264")
    _start(client, job)
    assert wait_for(client, job)["state"] == "done"
    out = OUT_DIR / f"{job}.mp4"
    tags = {k.lower(): v for k, v in (ffprobe(out)["format"].get("tags") or {}).items()}
    assert not any("location" in k or "model" in k for k in tags), tags
    raw = out.read_bytes()
    assert b"+48.1371" not in raw
    assert b"iPhone" not in raw


def test_hevc_becomes_h264(client, put_input):
    job = put_input("hevc")
    _start(client, job, height=480)
    assert wait_for(client, job)["state"] == "done"
    assert _video(ffprobe(OUT_DIR / f"{job}.mp4"))["codec_name"] == "h264"


def test_portrait_keeps_orientation(client, put_input):
    job = put_input("portrait")
    _start(client, job, height=360)
    assert wait_for(client, job)["state"] == "done"
    v = _video(ffprobe(OUT_DIR / f"{job}.mp4"))
    assert (v["width"], v["height"]) == (360, 640)


def test_rotated_is_turned_upright(client, put_input):
    job = put_input("rotated")
    _start(client, job, height=360, audio_kbps=0)
    assert wait_for(client, job)["state"] == "done"
    v = _video(ffprobe(OUT_DIR / f"{job}.mp4"))
    # ffmpeg dreht beim Umwandeln; das Ergebnis steht hochkant ohne Drehangabe.
    assert (v["width"], v["height"]) == (360, 640)


def test_fps_is_capped(client, put_input):
    job = put_input("fps60")
    _start(client, job, height=360, audio_kbps=0)
    assert wait_for(client, job)["state"] == "done"
    v = _video(ffprobe(OUT_DIR / f"{job}.mp4"))
    num, den = v["avg_frame_rate"].split("/")
    assert abs(float(num) / float(den) - 30) < 0.6


def test_hdr_is_tonemapped(client, put_input):
    job = put_input("hdr")
    _start(client, job, height=360, audio_kbps=0)
    done = wait_for(client, job)
    assert done["state"] == "done", done
    v = _video(ffprobe(OUT_DIR / f"{job}.mp4"))
    assert v["pix_fmt"] == "yuv420p"
    assert v.get("color_transfer") in (None, "bt709", "unknown")


def test_without_audio(client, put_input):
    job = put_input("silent")
    _start(client, job, height=360)
    assert wait_for(client, job)["state"] == "done"
    assert all(s["codec_type"] != "audio" for s in ffprobe(OUT_DIR / f"{job}.mp4")["streams"])


def test_size_follows_bitrate(client, put_input):
    """Grob: 10 s mit 500 kbit/s Video + 64 Ton ≈ 700 KB."""
    job = put_input("long")
    _start(client, job, height=720, video_kbps=500, audio_kbps=64, max_seconds=10)
    done = wait_for(client, job)
    assert done["state"] == "done"
    size = (OUT_DIR / f"{job}.mp4").stat().st_size
    expected = (500 + 64) * 1000 / 8 * 10
    assert 0.5 * expected < size < 1.3 * expected, size
    # ``max_seconds`` kürzt das Ergebnis
    assert float(ffprobe(OUT_DIR / f"{job}.mp4")["format"]["duration"]) <= 10.5


def test_progress_and_cancel(client, put_input):
    job = put_input("long")
    assert _start(client, job, height=720, video_kbps=2000, threads=1).status_code == 202
    seen = 0.0
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and seen == 0.0:
        seen = client.get(f"/jobs/{job}", headers=TOKEN).json()["out_time_s"]
        time.sleep(0.2)
    assert seen > 0, "kein Fortschritt gemeldet"
    assert _start(client, job).status_code == 409  # läuft schon
    assert client.delete(f"/jobs/{job}", headers=TOKEN).status_code == 204
    assert client.get(f"/jobs/{job}", headers=TOKEN).status_code == 404
    assert not (OUT_DIR / f"{job}.part.mp4").exists()
    assert not (OUT_DIR / f"{job}.mp4").exists()


def test_busy_when_limit_reached(client, put_input, monkeypatch):
    import main

    monkeypatch.setattr(main, "MAX_PARALLEL", 1)
    first, second = put_input("long"), put_input("h264")
    assert _start(client, first, video_kbps=2000).status_code == 202
    r = _start(client, second)
    assert r.status_code == 429 and r.json()["error"]["code"] == "BUSY"
    client.delete(f"/jobs/{first}", headers=TOKEN)


def test_too_slow(client, put_input, monkeypatch):
    import main

    monkeypatch.setattr(main, "WALL_MIN_S", 1)
    monkeypatch.setattr(main, "WALL_FACTOR", 0.01)
    job = put_input("long")
    _start(client, job, height=1080, video_kbps=8000)
    done = wait_for(client, job, timeout=30)
    assert done["state"] == "failed"
    assert done["error"]["code"] == "TOO_SLOW"
    assert not (OUT_DIR / f"{job}.part.mp4").exists()


def test_start_rejects_bad_input(client, put_input):
    job = put_input("mjpeg")
    r = _start(client, job)
    assert r.status_code == 422 and r.json()["error"]["code"] == "VIDEO_CODEC"
    assert client.get(f"/jobs/{job}", headers=TOKEN).status_code == 404


@pytest.mark.parametrize("over,code", [({"height": 1000}, "HEIGHT_INVALID"),
                                       ({"audio_kbps": 80}, "AUDIO_RATE_INVALID")])
def test_start_rejects_bad_params(client, put_input, over, code):
    r = _start(client, put_input("h264"), **over)
    assert r.status_code == 422 and r.json()["error"]["code"] == code


def test_unknown_job(client):
    r = client.get("/jobs/00000000-0000-4000-8000-000000000000", headers=TOKEN)
    assert r.status_code == 404 and r.json()["error"]["code"] == "JOB_UNKNOWN"


# --- Anmeldung und Pfade -----------------------------------------------------

@pytest.mark.parametrize("headers", [{}, {"X-Transcoder-Token": "falsch"}])
def test_token_required(client, headers):
    for method, url, body in [("post", "/probe", {"job": "00000000-0000-4000-8000-000000000000"}),
                              ("post", "/jobs", job_body("00000000-0000-4000-8000-000000000000")),
                              ("get", "/jobs/00000000-0000-4000-8000-000000000000", None),
                              ("delete", "/jobs/00000000-0000-4000-8000-000000000000", None)]:
        kwargs = {"headers": headers}
        if body is not None:
            kwargs["json"] = body
        r = getattr(client, method)(url, **kwargs)
        assert r.status_code == 401, (method, url, r.text)


def test_not_configured(client, monkeypatch):
    import main

    monkeypatch.setattr(main, "TRANSCODER_TOKEN", "")
    r = client.post("/probe", json={"job": "00000000-0000-4000-8000-000000000000"}, headers=TOKEN)
    assert r.status_code == 503 and r.json()["error"]["code"] == "NOT_CONFIGURED"


@pytest.mark.parametrize("bad", ["../../etc/passwd", "abc", "00000000-0000-4000-8000-00000000000G",
                                 "00000000-0000-4000-8000-000000000000/../x"])
def test_job_id_must_be_uuid(client, bad):
    r = client.post("/probe", json={"job": bad}, headers=TOKEN)
    assert r.status_code == 422


def test_healthz_without_token(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"


# --- Aufruf ohne ffmpeg ------------------------------------------------------

def _info(**over):
    info = {"duration_s": 10.0, "width": 640, "height": 360, "rotation": 0, "fps": 30.0,
            "video_codec": "hevc", "audio_codec": "aac", "hdr": False}
    info.update(over)
    return info


def test_command_never_upscales_and_forces_decoders():
    import main

    cmd = main.build_command("00000000-0000-4000-8000-000000000000",
                             main.JobIn(**job_body("00000000-0000-4000-8000-000000000000", height=1080)),
                             _info())
    joined = " ".join(cmd)
    assert "-protocol_whitelist file -f mov -c:v hevc -c:a aac -i" in joined
    assert "if(gt(iw,ih),-2,360)" in joined
    assert "-map_metadata -1" in joined
    assert "zscale" not in joined


def test_command_tonemap_and_no_audio():
    import main

    cmd = main.build_command("00000000-0000-4000-8000-000000000000",
                             main.JobIn(**job_body("00000000-0000-4000-8000-000000000000", height=480)),
                             _info(hdr=True, audio_codec=None, width=1920, height=1080))
    joined = " ".join(cmd)
    assert "tonemap=tonemap=hable" in joined
    assert "-an" in cmd and "-c:a" not in cmd
    assert "if(gt(iw,ih),-2,480)" in joined


# --- Ausschnitt (ADR 0014) -------------------------------------------------------

def test_healthz_lists_features(client):
    assert "start_s" in client.get("/healthz").json()["features"]


def test_command_seeks_before_input():
    import main

    job = "00000000-0000-4000-8000-000000000000"
    cmd = main.build_command(job, main.JobIn(**job_body(job, start_s=7, max_seconds=3)), _info())
    assert cmd[cmd.index("-ss") + 1] == "7"
    assert cmd.index("-ss") < cmd.index("-i")
    assert cmd[cmd.index("-t") + 1] == "3"
    plain = main.build_command(job, main.JobIn(**job_body(job)), _info())
    assert "-ss" not in plain


def test_clip_is_cut(client, put_input):
    """Beispiel 2 s, Beginn bei 1 s: das Ergebnis ist 1 s lang (auf ein Bild genau)."""
    job = put_input("h264")
    r = _start(client, job, start_s=1, max_seconds=60)
    assert r.status_code == 202, r.text
    assert abs(r.json()["duration_s"] - 1.0) < 0.05
    done = wait_for(client, job)
    assert done["state"] == "done", done
    duration = float(ffprobe(OUT_DIR / f"{job}.mp4")["format"]["duration"])
    assert abs(duration - 1.0) < 0.15


def test_start_after_end_rejected(client, put_input):
    job = put_input("h264")
    r = _start(client, job, start_s=3600)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "START_AFTER_END"
