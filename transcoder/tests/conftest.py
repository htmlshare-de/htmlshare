"""Fixtures für die Tests des Umwandlungsdienstes (laufen im Container mit ffmpeg).

Beispielvideos entstehen bei jedem Lauf frisch aus ffmpeg-Testbildern; echte
Aufnahmen liegen nie im Repo.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

import pytest

# Umgebung setzen, bevor ``main`` importiert wird.
_BASE = Path(tempfile.mkdtemp(prefix="transcoder-"))
IN_DIR = _BASE / "in"
OUT_DIR = _BASE / "out"
IN_DIR.mkdir()
OUT_DIR.mkdir()
os.environ["IN_DIR"] = str(IN_DIR)
os.environ["OUT_DIR"] = str(OUT_DIR)
os.environ["TRANSCODER_TOKEN"] = "test-token"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TOKEN = {"X-Transcoder-Token": "test-token"}


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    import main

    with TestClient(main.app) as c:
        yield c


# Volles ffmpeg nur für Beispiele und zum Nachprüfen (tests/Dockerfile); der
# Dienst selbst nutzt sein schmales ffmpeg aus ``FFMPEG``/``FFPROBE``.
SAMPLE_FFMPEG = os.environ.get("SAMPLE_FFMPEG", "ffmpeg")
SAMPLE_FFPROBE = os.environ.get("SAMPLE_FFPROBE", "ffprobe")


def ffmpeg(*args: str) -> None:
    subprocess.run([SAMPLE_FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
                   check=True, timeout=120)


def ffprobe(path: Path) -> dict:
    out = subprocess.run(
        [SAMPLE_FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        check=True, capture_output=True, timeout=60,
    ).stdout
    return json.loads(out)


def _source(size: str, rate: int, seconds: float) -> list[str]:
    return ["-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}:duration={seconds}"]


def _tone(seconds: float) -> list[str]:
    return ["-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}"]


# Name → ffmpeg-Argumente ohne Ausgabepfad. Ausgabe immer als MOV-Container.
SAMPLES: dict[str, list[str]] = {
    "h264": [*_source("640x360", 30, 2), *_tone(2),
             "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest",
             "-metadata", "location=+48.1371+011.5754/",
             "-metadata", "com.apple.quicktime.location.ISO6709=+48.1371+011.5754+520.000/",
             "-metadata", "com.apple.quicktime.model=iPhone 15",
             "-movflags", "use_metadata_tags"],
    "hevc": [*_source("640x360", 30, 2), *_tone(2),
             "-c:v", "libx265", "-preset", "ultrafast", "-x265-params", "log-level=error",
             "-tag:v", "hvc1", "-c:a", "aac", "-shortest"],
    "portrait": [*_source("360x640", 30, 2), *_tone(2),
                 "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest"],
    "fps60": [*_source("640x360", 60, 2),
              "-c:v", "libx264", "-preset", "ultrafast", "-an"],
    "hdr": [*_source("640x360", 30, 2),
            "-pix_fmt", "yuv420p10le", "-color_primaries", "bt2020", "-color_trc", "smpte2084",
            "-colorspace", "bt2020nc",
            "-c:v", "libx265", "-preset", "ultrafast",
            "-x265-params", "log-level=error:colorprim=bt2020:transfer=smpte2084:colormatrix=bt2020nc",
            "-tag:v", "hvc1", "-an"],
    "silent": [*_source("640x360", 30, 2), "-c:v", "libx264", "-preset", "ultrafast", "-an"],
    "mjpeg": [*_source("640x360", 30, 1), "-c:v", "mjpeg", "-an"],
    "pcm32": [*_source("640x360", 30, 1), *_tone(1),
              "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "pcm_s32le", "-shortest"],
    # Lang genug zum Abbrechen und für die Zeitgrenze.
    "long": [*_source("1280x720", 30, 40), *_tone(40),
             "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest"],
}

_CACHE = _BASE / "samples"
_CACHE.mkdir()


def sample(name: str) -> Path:
    """Beispiel einmal je Lauf erzeugen."""
    target = _CACHE / f"{name}.mov"
    if not target.exists():
        if name == "rotated":
            # Querformat mit Drehangabe 90° wie vom iPhone hochkant gefilmt;
            # die Angabe landet nur beim Kopieren in der Datei.
            ffmpeg("-display_rotation", "90", "-i", str(sample("silent")),
                   "-c", "copy", "-f", "mov", str(target))
        else:
            ffmpeg(*SAMPLES[name], "-f", "mov", str(target))
    return target


@pytest.fixture
def put_input():
    """Legt ein Original als ``<uuid>.orig`` ins Eingangsverzeichnis; liefert die UUID."""

    def _put(name: str | None = None, *, data: bytes | None = None) -> str:
        job = str(uuid.uuid4())
        target = IN_DIR / f"{job}.orig"
        target.write_bytes(data if data is not None else sample(name).read_bytes())
        return job

    return _put


def wait_for(client, job: str, *, timeout: float = 90.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        r = client.get(f"/jobs/{job}", headers=TOKEN)
        assert r.status_code == 200, r.text
        body = r.json()
        if body["state"] != "running":
            return body
        time.sleep(0.2)
    raise AssertionError(f"Auftrag {job} nicht fertig nach {timeout} s")


def job_body(job: str, **over) -> dict:
    body = {"job": job, "height": 720, "video_kbps": 800, "audio_kbps": 96,
            "fps_max": 30, "threads": 1, "max_seconds": 1200}
    body.update(over)
    return body
