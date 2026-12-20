"""Fixtures für die Tests des Abrufdienstes (laufen im Container, ohne Netz).

yt-dlp spielt die Attrappe ``fake_ytdlp.py``; welche Antwort sie gibt, hängt
an der Video-ID (siehe dort).
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

# Umgebung setzen, bevor ``main`` importiert wird.
_BASE = Path(tempfile.mkdtemp(prefix="ytfetch-"))
IN_DIR = _BASE / "in"
IN_DIR.mkdir()
HERE = Path(__file__).resolve().parent
os.environ["IN_DIR"] = str(IN_DIR)
os.environ["YTFETCH_TOKEN"] = "test-token"
os.environ["YTFETCH_MAX_PARALLEL"] = "1"
os.environ["YTDLP_CMD"] = f"{sys.executable} {HERE / 'fake_ytdlp.py'}"
sys.path.insert(0, str(HERE.parent))

TOKEN = {"X-Ytfetch-Token": "test-token"}
SAMPLE_FFMPEG = os.environ.get("SAMPLE_FFMPEG", "ffmpeg")


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    import main

    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def in_dir() -> Path:
    return IN_DIR


def sample_ffmpeg(*args: str) -> None:
    subprocess.run([SAMPLE_FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-y", *args],
                   check=True, timeout=120)
