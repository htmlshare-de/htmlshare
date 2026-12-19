"""Prüfen (ffprobe): was angenommen wird, was nicht, und was die App erfährt."""
from __future__ import annotations

import pytest

from conftest import TOKEN, sample


def _probe(client, job):
    return client.post("/probe", json={"job": job}, headers=TOKEN)


def test_h264_mov(client, put_input):
    r = _probe(client, put_input("h264"))
    assert r.status_code == 200, r.text
    info = r.json()
    assert info["video_codec"] == "h264"
    assert info["audio_codec"] == "aac"
    assert (info["width"], info["height"]) == (640, 360)
    assert 1.8 <= info["duration_s"] <= 2.2
    assert info["fps"] == 30
    assert info["hdr"] is False
    assert info["rotation"] == 0


def test_hevc_mov(client, put_input):
    r = _probe(client, put_input("hevc"))
    assert r.status_code == 200, r.text
    assert r.json()["video_codec"] == "hevc"


def test_rotation_swaps_display_size(client, put_input):
    info = _probe(client, put_input("rotated")).json()
    assert info["rotation"] in (90, 270)
    assert (info["width"], info["height"]) == (360, 640)


def test_hdr_is_detected(client, put_input):
    info = _probe(client, put_input("hdr")).json()
    assert info["hdr"] is True


def test_without_audio(client, put_input):
    info = _probe(client, put_input("silent")).json()
    assert info["audio_codec"] is None


@pytest.mark.parametrize("name,code", [("mjpeg", "VIDEO_CODEC"), ("pcm32", "AUDIO_CODEC")])
def test_codec_not_allowed(client, put_input, name, code):
    r = _probe(client, put_input(name))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == code


def test_other_container_is_not_read(client, put_input, tmp_path):
    """Matroska mit H.264: ffmpeg könnte es lesen, ``-f mov`` lässt es nicht zu."""
    from conftest import ffmpeg

    mkv = tmp_path / "x.mkv"
    ffmpeg("-i", str(sample("h264")), "-c", "copy", "-f", "matroska", str(mkv))
    r = _probe(client, put_input(data=mkv.read_bytes()))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "NOT_A_VIDEO"


def test_truncated_file(client, put_input):
    """Ohne ``moov`` (am Dateiende, abgeschnitten) ist es kein lesbares Video."""
    data = sample("h264").read_bytes()
    r = _probe(client, put_input(data=data[: len(data) // 3]))
    assert r.status_code == 422


def test_garbage_with_ftyp(client, put_input):
    data = b"\x00\x00\x00\x18ftypqt  \x00\x00\x02\x00qt  " + bytes(range(256)) * 40
    r = _probe(client, put_input(data=data))
    assert r.status_code == 422
    assert r.json()["error"]["code"] in ("NOT_A_VIDEO", "NO_VIDEO")


def test_missing_input(client):
    r = _probe(client, "00000000-0000-4000-8000-000000000000")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "INPUT_MISSING"


# --- Bausteine ohne ffmpeg ----------------------------------------------------

def test_parse_probe_rotation_from_tag():
    import main

    info = main.parse_probe({
        "format": {"duration": "3.0"},
        "streams": [{"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080,
                     "avg_frame_rate": "30000/1001", "tags": {"rotate": "-90"}}],
    })
    assert info["rotation"] == 270
    assert (info["width"], info["height"]) == (1080, 1920)
    assert info["fps"] == 29.97


def test_parse_probe_skips_cover_image():
    import main

    info = main.parse_probe({
        "format": {"duration": "3.0"},
        "streams": [
            {"codec_type": "video", "codec_name": "mjpeg", "width": 300, "height": 300,
             "disposition": {"attached_pic": 1}},
            {"codec_type": "video", "codec_name": "h264", "width": 640, "height": 360},
        ],
    })
    assert info["video_codec"] == "h264"


@pytest.mark.parametrize("raw,expected", [("0/0", None), ("25/1", 25), ("", None), ("x", None)])
def test_fps_parse(raw, expected):
    import main

    assert main._fps(raw) == expected


def _ffmpeg_list(flag: str) -> list[list[str]]:
    """Zeilen aus ``ffmpeg -demuxers``/``-decoders`` nach der Kopfzeile ``--``."""
    import subprocess

    import main

    out = subprocess.run([main.FFMPEG, "-hide_banner", flag],
                         capture_output=True, text=True, check=True).stdout.splitlines()
    start = next(i for i, line in enumerate(out) if line.strip().startswith("--")) + 1
    return [line.split() for line in out[start:] if line.strip()]


def test_service_ffmpeg_is_minimal():
    """Das ffmpeg des Dienstes liest nur MOV/MP4 und kennt nur die erlaubten Decoder."""
    import main

    demuxers = {n for row in _ffmpeg_list("-demuxers") if "D" in row[0] for n in row[1].split(",")}
    assert demuxers <= {"mov", "mp4", "m4a", "3gp", "3g2", "mj2"}, demuxers
    decoders = {row[1] for row in _ffmpeg_list("-decoders")}
    # Der MPEG-4-Decoder baut in ffmpeg auf dem H.263-Decoder auf; benutzt wird
    # H.263 nie (``parse_probe`` lehnt den Codec ab, ``-c:v`` legt den Decoder fest).
    pulled_in = {"h263"}
    allowed = set(main.VIDEO_DECODERS.values()) | set(main.AUDIO_DECODERS.values())
    assert decoders == allowed | pulled_in, decoders
