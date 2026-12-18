"""Fixtures für die Renderer-Tests (laufen im Renderer-Container mit Chromium)."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

# Umgebung setzen, bevor ``main`` importiert wird.
_ROOT = Path(tempfile.mkdtemp(prefix="renderer-uploads-"))
os.environ["UPLOAD_ROOT"] = str(_ROOT)
os.environ["RENDERER_TOKEN"] = "test-token"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

TOKEN = {"X-Renderer-Token": "test-token"}


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    import main

    with TestClient(main.app) as c:
        yield c


@pytest.fixture
def make_page():
    """Legt ``<uuid>/v1/`` mit den angegebenen Dateien an; liefert ``dir``."""

    def _make(files: dict[str, str | bytes]) -> str:
        rel = f"{uuid.uuid4()}/v1"
        for name, content in files.items():
            target = _ROOT / rel / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, str):
                target.write_text(content, encoding="utf-8")
            else:
                target.write_bytes(content)
        return rel

    return _make


class _Recorder(BaseHTTPRequestHandler):
    hits: list[str] = []

    def do_GET(self):  # noqa: N802
        type(self).hits.append(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "text/css")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(b"body { background: rgb(0, 0, 255) !important; }")

    def log_message(self, *args):
        pass


@pytest.fixture
def recorder():
    """HTTP-Server auf 127.0.0.1, der jeden Treffer notiert. Liefert ``(port, hits)``."""
    _Recorder.hits = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Recorder)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1], _Recorder.hits
    server.shutdown()
