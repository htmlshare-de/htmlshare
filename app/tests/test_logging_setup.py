"""JSON-Protokolle (LOG_FORMAT) und Rotation der Container-Protokolle."""
from __future__ import annotations

import io
import json
import logging
import re
from pathlib import Path

import pytest

from app import logging_setup

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def restore_logging():
    root = logging.getLogger()
    saved = (list(root.handlers), root.level)
    uv = {n: (list(logging.getLogger(n).handlers), logging.getLogger(n).propagate)
          for n in logging_setup.UVICORN_LOGGERS}
    yield
    root.handlers[:] = saved[0]
    root.setLevel(saved[1])
    for n, (handlers, prop) in uv.items():
        logging.getLogger(n).handlers[:] = handlers
        logging.getLogger(n).propagate = prop


def _capture(fmt: str) -> io.StringIO:
    logging_setup.configure("INFO", fmt)
    buf = io.StringIO()
    logging.getLogger().handlers[0].setStream(buf)
    return buf


def test_json_line_has_the_five_fields(restore_logging):
    buf = _capture("json")
    logging.getLogger("app.test").info("Hallo %s", "Welt")
    entry = json.loads(buf.getvalue().strip())
    assert set(entry) == {"ts", "level", "logger", "msg"}
    assert entry["msg"] == "Hallo Welt" and entry["level"] == "INFO"
    assert entry["logger"] == "app.test" and entry["ts"].endswith("+00:00")


def test_exception_goes_to_exc(restore_logging):
    buf = _capture("json")
    try:
        raise ValueError("kaputt")
    except ValueError:
        logging.getLogger("app.test").exception("Fehler")
    entry = json.loads(buf.getvalue().strip())
    assert entry["msg"] == "Fehler" and "ValueError: kaputt" in entry["exc"]


def test_every_line_is_json_even_with_line_breaks(restore_logging):
    buf = _capture("json")
    logging.getLogger("app.test").warning("Zeile 1\nZeile 2 „Umlaute“ äöü")
    lines = buf.getvalue().strip().splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["msg"] == "Zeile 1\nZeile 2 „Umlaute“ äöü"


def test_uvicorn_access_runs_through_the_formatter(restore_logging):
    access = logging.getLogger("uvicorn.access")
    access.addHandler(logging.StreamHandler(io.StringIO()))  # wie Uvicorn es vorher setzt
    access.propagate = False
    buf = _capture("json")
    assert access.handlers == [] and access.propagate
    access.info('%s - "%s %s HTTP/%s" %d', "192.0.2.1:0", "GET", "/healthz", "1.1", 200)
    entry = json.loads(buf.getvalue().strip())
    assert entry["logger"] == "uvicorn.access" and "/healthz" in entry["msg"]


def test_uvicorn_access_survives_a_disabling_file_config(restore_logging):
    """Alembic ruft ``fileConfig`` auf und schaltet bestehende Logger ab."""
    access = logging.getLogger("uvicorn.access")
    saved = access.disabled
    access.disabled = True  # wie nach fileConfig(disable_existing_loggers=True)
    try:
        buf = _capture("json")
        assert not access.disabled
        access.info("GET %s", "/healthz")
        assert "/healthz" in buf.getvalue()
    finally:
        access.disabled = saved


def test_text_keeps_the_old_format(restore_logging):
    buf = _capture("text")
    logging.getLogger("app.test").info("Hallo")
    assert buf.getvalue().strip() == "INFO:app.test:Hallo"


def test_default_is_text_outside_compose():
    from app.config import Settings

    assert Settings.model_fields["log_format"].default == "text"


def _compose_services(name: str) -> dict[str, str]:
    """Dienste einer Compose-Datei mit ihrem Block (ohne YAML-Bibliothek)."""
    text = (ROOT / name).read_text(encoding="utf-8")
    body = text.split("\nservices:\n", 1)[1].split("\nnetworks:\n", 1)[0].split("\nvolumes:\n", 1)[0]
    parts = re.split(r"\n  ([a-z][a-z0-9-]*):\n", "\n" + body)
    return dict(zip(parts[1::2], parts[2::2]))


@pytest.mark.skipif(not (ROOT / "docker-compose.yml").exists(), reason="ohne Repo-Wurzel")
def test_all_services_rotate_their_logs():
    text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert re.search(r'x-logging: &default-logging\n  driver: json-file\n  options:\n'
                     r'    max-size: "10m"\n    max-file: "5"', text)
    services = _compose_services("docker-compose.yml")
    assert set(services) == {"app", "renderer", "transcoder", "ytfetch", "db", "db-backup"}
    for name, block in services.items():
        assert "logging: *default-logging" in block, name
    assert "LOG_FORMAT: ${LOG_FORMAT:-json}" in services["app"]
    caddy = _compose_services("docker-compose.caddy.yml")["caddy"]
    assert 'max-size: "10m"' in caddy and 'max-file: "5"' in caddy
