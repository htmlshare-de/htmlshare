"""Anbindung an den Abrufdienst ``ytfetch`` (ADR 0014).

Der Dienst holt ein YouTube-Video für die Offline-Kopie und legt es als
``<uuid>.orig`` in das Volume ``video-in``; danach läuft der Weg der
Video-Umwandlung (``services/video_jobs.py``). Dieses Modul spricht nur die
HTTP-Schnittstelle an (``api: 1``); Aufträge, Rechte und Grenzen regeln
``services/youtube.py`` und ``services/video_jobs.py``.
"""
from __future__ import annotations

import logging

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)

API = 1
HTTP_TIMEOUT = 30.0
# ``/info`` fragt YouTube; das darf etwas dauern.
INFO_TIMEOUT = 75.0
HEALTH_TIMEOUT = 2.0


class Unavailable(Exception):
    """Dienst nicht erreichbar, nicht eingerichtet oder passt nicht — später noch einmal."""


class Rejected(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def configured() -> bool:
    return bool(get_settings().ytfetch_token)


def _url(path: str) -> str:
    return f"{get_settings().ytfetch_url.rstrip('/')}{path}"


def call(method: str, path: str, payload: dict | None = None, *, timeout: float = HTTP_TIMEOUT) -> dict | None:
    """Ein Aufruf beim Dienst. 404 ``JOB_UNKNOWN`` → ``None``; 4xx → ``Rejected``."""
    token = get_settings().ytfetch_token
    if not token:
        raise Unavailable("YTFETCH_TOKEN fehlt")
    try:
        response = httpx.request(method, _url(path), json=payload, timeout=timeout,
                                 headers={"X-Ytfetch-Token": token})
    except httpx.HTTPError as exc:
        raise Unavailable(str(exc)) from exc
    if response.status_code == 401 or response.status_code >= 500:
        raise Unavailable(f"HTTP {response.status_code}")
    if response.status_code == 204:
        return {}
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code == 404 and (body.get("error") or {}).get("code") == "JOB_UNKNOWN":
        return None
    if response.status_code >= 400:
        err = body.get("error") or {}
        raise Rejected(
            response.status_code, str(err.get("code") or "REJECTED")[:40],
            str(err.get("message") or "Der Abrufdienst hat abgelehnt.")[:500],
        )
    return body


def health() -> dict | None:
    """``/healthz``; ``None`` = nicht eingerichtet oder nicht erreichbar."""
    if not configured():
        return None
    try:
        r = httpx.get(_url("/healthz"), timeout=HEALTH_TIMEOUT)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


def status() -> dict:
    """Für Admin-Karte und Prüfung: eingerichtet, erreichbar, passende Fassung, Versionen."""
    data = health()
    ok = data is not None and data.get("status") == "ok"
    return {
        "configured": configured(),
        "reachable": ok,
        "compatible": ok and data.get("api") == API,
        "yt_dlp": (data or {}).get("yt_dlp"),
        "deno": (data or {}).get("deno"),
    }


def ready() -> bool:
    s = status()
    return s["configured"] and s["compatible"]


def info(video_id: str) -> dict:
    """Länge, Lizenz und Höhen eines Videos. Wirft ``Unavailable``/``Rejected``."""
    return call("POST", "/info", {"video_id": video_id}, timeout=INFO_TIMEOUT) or {}
