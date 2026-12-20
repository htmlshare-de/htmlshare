"""Abrufdienst: holt ein YouTube-Video für die Offline-Kopie (Art B).

Siehe docs/adr/0014-youtube-offline.md.

Der Dienst kennt weder Datenbank noch App-Geheimnisse. Er hat einen Weg
nach außen (zu YouTube) und sieht nur ein Verzeichnis:

- ``IN_DIR`` (schreibend): ``.ytfetch/<uuid>/`` während des Abrufs,
  ``<uuid>.orig`` wenn fertig; danach prüft und wandelt der Transcoder die
  Datei wie einen Upload (ADR 0013)

Eingabe ist **nur die Video-ID** (11 Zeichen); die Adresse baut dieser
Dienst selbst. yt-dlp läuft ohne Konfigurationsdateien, ohne Plugins, ohne
Cookies und ohne Anmeldung. Sperrt YouTube den Abruf („kein Bot“), meldet
der Dienst das und versucht nichts, um die Sperre zu umgehen.

Aufträge leben nur im Speicher. Startet der Dienst neu, kennt er sie nicht
mehr und antwortet mit 404; die App startet den Abruf dann neu.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import shlex
import shutil
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from importlib import metadata
from pathlib import Path

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

log = logging.getLogger("ytfetch")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))

API = 1
IN_DIR = Path(os.environ.get("IN_DIR", "/in"))
WORK_DIR = IN_DIR / ".ytfetch"
YTFETCH_TOKEN = os.environ.get("YTFETCH_TOKEN", "")
MAX_PARALLEL = max(1, int(os.environ.get("YTFETCH_MAX_PARALLEL", "1") or 1))
YTDLP_CMD = shlex.split(os.environ.get("YTDLP_CMD", "yt-dlp"))
FFMPEG_DIR = os.environ.get("FFMPEG_DIR", "/usr/local/bin")
DENO_VERSION = os.environ.get("DENO_VERSION", "")

INFO_TIMEOUT_S = 60
# Zeitgrenze je Abruf; die App begrenzt Länge und Größe vorher.
WALL_MAX_S = 2 * 60 * 60
KEEP_FINISHED_S = 60 * 60
HEIGHTS = (360, 480, 720, 1080)
MAX_BYTES = 10 * 1024 * 1024 * 1024
MAX_SECONDS = 6 * 60 * 60

_JOB_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

# Feste Optionen für jeden Aufruf: keine Konfiguration von außen, keine
# Plugins, kein Cache, keine Wiedergabelisten, Deno als JavaScript-Laufzeit.
BASE_OPTIONS = [
    "--ignore-config", "--no-plugin-dirs", "--no-cache-dir", "--no-playlist",
    "--no-mtime", "--no-write-info-json", "--no-write-thumbnail", "--no-write-subs",
    "--no-write-comments", "--js-runtimes", "deno",
    "--socket-timeout", "30", "--retries", "3",
]

# yt-dlp-Meldung → fester Code. Reihenfolge zählt: die Bot-Sperre zuerst,
# weil auch sie „Sign in“ enthält.
_ERRORS = (
    (re.compile(r"not a bot", re.I), "BOT_CHECK",
     "YouTube hat diesen Server vorübergehend gesperrt. Das Video bleibt verlinkt."),
    (re.compile(r"private video", re.I), "VIDEO_PRIVATE", "Das Video ist privat."),
    (re.compile(r"confirm your age|age.restricted|inappropriate for some users", re.I),
     "AGE_RESTRICTED", "Das Video hat eine Altersgrenze und lässt sich nicht offline vorhalten."),
    (re.compile(r"members.only|join this channel|sign in|login required|requires authentication", re.I),
     "LOGIN_REQUIRED", "Das Video gibt es nur mit Anmeldung bei YouTube."),
    (re.compile(r"is live|live event|premieres in|is_live", re.I),
     "VIDEO_LIVE", "Live-Übertragungen lassen sich nicht offline vorhalten."),
    (re.compile(r"requested format is not available|no video formats", re.I),
     "NO_H264", "YouTube bietet dieses Video nicht in einem passenden Format (H.264) an."),
    (re.compile(r"max-filesize|larger than max", re.I),
     "VIDEO_TOO_LARGE", "Das Video ist größer als erlaubt."),
    (re.compile(r"unavailable|has been removed|not available|copyright|terminated", re.I),
     "VIDEO_UNAVAILABLE", "Das Video ist bei YouTube nicht (mehr) verfügbar."),
)
_FALLBACK = ("FETCH_FAILED", "Das Video ließ sich nicht von YouTube holen.")


class FetchError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class InfoIn(BaseModel):
    video_id: str = Field(..., max_length=11)


class JobIn(BaseModel):
    job: str = Field(..., max_length=36)
    video_id: str = Field(..., max_length=11)
    max_height: int
    max_bytes: int = Field(..., ge=1024 * 1024, le=MAX_BYTES)
    max_seconds: int = Field(..., ge=1, le=MAX_SECONDS)


@dataclass
class Job:
    job: str
    video_id: str
    state: str = "running"  # running | done | failed
    bytes: int = 0
    total_bytes: int | None = None
    error: dict | None = None
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None
    size: int | None = None
    proc: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = None
    cancelled: bool = False
    # yt-dlp hat das Video übersprungen (``--match-filters``): zu lang oder live.
    skipped: bool = False
    # Bild und Ton kommen getrennt; was fertige Teile schon hatten.
    done_parts: int = 0
    part_bytes: int = 0
    part_total: int | None = None


class _State:
    jobs: dict[str, Job] = {}


state = _State()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not YTFETCH_TOKEN:
        log.error("YTFETCH_TOKEN ist nicht gesetzt: alle Aufrufe außer /healthz antworten mit 503.")
    # Teilstücke eines früheren Laufs gehören keinem Auftrag mehr.
    with suppress(OSError):
        if WORK_DIR.is_dir():
            for child in WORK_DIR.iterdir():
                shutil.rmtree(child, ignore_errors=True)
        WORK_DIR.mkdir(parents=True, exist_ok=True)
    log.info("Abrufdienst bereit (yt-dlp %s, höchstens %d gleichzeitig).", ytdlp_version(), MAX_PARALLEL)
    try:
        yield
    finally:
        for job in list(state.jobs.values()):
            await _kill(job)


app = FastAPI(
    title="HTMLShare-YouTube-Abruf", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
)


@app.exception_handler(FetchError)
async def _error_handler(_request, exc: FetchError) -> JSONResponse:
    return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)


# --- Hilfen ------------------------------------------------------------------

def ytdlp_version() -> str:
    try:
        return metadata.version("yt-dlp")
    except metadata.PackageNotFoundError:
        return "unbekannt"


def _check_token(token: str | None) -> None:
    if not YTFETCH_TOKEN:
        raise FetchError(503, "NOT_CONFIGURED", "YTFETCH_TOKEN ist nicht gesetzt.")
    if not token or not hmac.compare_digest(token.encode(), YTFETCH_TOKEN.encode()):
        raise FetchError(401, "UNAUTHORIZED", "Token fehlt oder ist falsch.")


def _job_id(value: str) -> str:
    if not _JOB_RE.match(value or ""):
        raise FetchError(422, "JOB_INVALID", "Ungültige Auftragsnummer.")
    return value


def video_id(value: str) -> str:
    if not _ID_RE.match(value or ""):
        raise FetchError(422, "VIDEO_ID_INVALID", "Ungültige Video-ID.")
    return value


def watch_url(vid: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id(vid)}"


def job_dir(job: str) -> Path:
    return WORK_DIR / job


def result_path(job: str) -> Path:
    return IN_DIR / f"{job}.orig"


def classify(text: str) -> tuple[str, str]:
    """Fehlertext von yt-dlp → (Code, Meldung für die Lehrkraft)."""
    for pattern, code, message in _ERRORS:
        if pattern.search(text or ""):
            return code, message
    return _FALLBACK


def format_selector(max_height: int) -> str:
    """Nur H.264 mit AAC: das liest der Transcoder ohne weitere Decoder."""
    h = int(max_height)
    return (f"bv*[vcodec^=avc1][height<={h}]+ba[acodec^=mp4a]"
            f"/b[vcodec^=avc1][acodec^=mp4a][height<={h}]")


def info_command(vid: str) -> list[str]:
    return [*YTDLP_CMD, *BASE_OPTIONS, "--dump-single-json", "--skip-download", "--", watch_url(vid)]


def download_command(job: str, params: JobIn) -> list[str]:
    work = job_dir(job)
    return [
        *YTDLP_CMD, *BASE_OPTIONS,
        "--newline", "--progress-template",
        "download:HSP %(progress.downloaded_bytes)s %(progress.total_bytes)s "
        "%(progress.total_bytes_estimate)s",
        "--ffmpeg-location", FFMPEG_DIR,
        "-f", format_selector(params.max_height),
        "--merge-output-format", "mp4",
        "--max-filesize", str(params.max_bytes),
        "--match-filters", f"!is_live & duration <= {int(params.max_seconds)}",
        "-P", f"home:{work}", "-P", f"temp:{work}",
        "-o", f"{job}.%(ext)s",
        "--", watch_url(params.video_id),
    ]


def parse_info(data: dict) -> dict:
    """``--dump-single-json`` → das, was die App braucht."""
    heights = sorted({
        int(f.get("height") or 0) for f in data.get("formats") or []
        if str(f.get("vcodec") or "").startswith("avc1") and f.get("height")
    })
    usable = [h for h in HEIGHTS if any(x >= h * 0.9 for x in heights)] or (
        [HEIGHTS[0]] if heights else [])
    lic = str(data.get("license") or "")
    try:
        duration = int(round(float(data.get("duration") or 0)))
    except (TypeError, ValueError):
        duration = 0
    return {
        "duration_s": duration or None,
        "is_live": bool(data.get("is_live")) or data.get("live_status") in ("is_live", "is_upcoming"),
        "license": "cc-by" if "creative commons" in lic.lower() else "youtube",
        "heights": usable,
        "age_limit": int(data.get("age_limit") or 0),
    }


async def _run(args: list[str], timeout: float) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        with suppress(ProcessLookupError):
            proc.kill()
        await proc.wait()
        raise
    return proc.returncode or 0, out, err


async def fetch_info(vid: str) -> dict:
    try:
        code, out, err = await _run(info_command(vid), INFO_TIMEOUT_S)
    except asyncio.TimeoutError as exc:
        raise FetchError(504, "INFO_TIMEOUT", "YouTube hat nicht schnell genug geantwortet.") from exc
    if code != 0:
        text = err.decode(errors="replace")
        log.info("Angaben zu %s abgelehnt: %s", vid, text[-300:])
        raise FetchError(422, *classify(text))
    try:
        data = json.loads(out or b"{}")
    except ValueError as exc:
        raise FetchError(422, *_FALLBACK) from exc
    if data.get("_type") == "playlist":
        raise FetchError(422, "VIDEO_UNAVAILABLE", "Das ist kein einzelnes Video.")
    return parse_info(data)


def _progress(job: Job, line: str) -> None:
    if "does not pass filter" in line:
        job.skipped = True
        return
    parts = line.split()
    if len(parts) != 4 or parts[0] != "HSP":
        return

    def num(value: str) -> int | None:
        try:
            return int(float(value))
        except ValueError:  # „NA“
            return None

    done, total, estimate = num(parts[1]), num(parts[2]), num(parts[3])
    if done is None:
        return
    if done < job.part_bytes:  # nächster Teil (erst Bild, dann Ton)
        job.done_parts += job.part_total or job.part_bytes
    job.part_bytes = done
    job.part_total = total or estimate or job.part_total
    job.bytes = job.done_parts + done
    if job.part_total:
        job.total_bytes = max(job.total_bytes or 0, job.done_parts + job.part_total)


async def _read_progress(job: Job, stream: asyncio.StreamReader) -> None:
    while True:
        line = await stream.readline()
        if not line:
            return
        _progress(job, line.decode(errors="replace").strip())


def _fail(job: Job, code: str, message: str) -> None:
    job.state = "failed"
    job.error = {"code": code, "message": message}
    job.finished = time.monotonic()
    shutil.rmtree(job_dir(job.job), ignore_errors=True)


async def _work(job: Job, cmd: list[str], max_bytes: int) -> None:
    try:
        job.proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        progress = asyncio.create_task(_read_progress(job, job.proc.stdout))
        errors = asyncio.create_task(job.proc.stderr.read())
        try:
            await asyncio.wait_for(job.proc.wait(), WALL_MAX_S)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):
                job.proc.kill()
            await job.proc.wait()
            _fail(job, "TOO_SLOW", "Der Abruf hat zu lange gedauert.")
            return
        finally:
            await progress
            err = await errors
        if job.cancelled:
            return
        text = err.decode(errors="replace")
        if job.proc.returncode != 0:
            log.warning("yt-dlp gescheitert (%s, Code %s): %s",
                        job.job, job.proc.returncode, text[-500:])
            _fail(job, *classify(text))
            return
        result = job_dir(job.job) / f"{job.job}.mp4"
        if not result.is_file() or result.stat().st_size == 0:
            # Ohne Datei, aber ohne Fehler: der Filter hat das Video übersprungen
            # (zu lang, live) oder die Größengrenze hat gegriffen.
            code, message = classify(text)
            if (code, message) == _FALLBACK and (job.skipped or "does not pass filter" in text):
                code, message = "VIDEO_TOO_LONG", "Das Video ist länger als erlaubt."
            _fail(job, code, message)
            return
        if result.stat().st_size > max_bytes:
            _fail(job, "VIDEO_TOO_LARGE", "Das Video ist größer als erlaubt.")
            return
        os.replace(result, result_path(job.job))
        shutil.rmtree(job_dir(job.job), ignore_errors=True)
        job.size = result_path(job.job).stat().st_size
        job.bytes = job.size
        job.total_bytes = job.size
        job.state = "done"
        job.finished = time.monotonic()
        log.info("Abgerufen: %s (%d Bytes, %.0f s)", job.job, job.size, job.finished - job.started)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # unerwartet — der Auftrag scheitert, der Dienst läuft weiter
        log.exception("Abruf %s: %r", job.job, exc)
        _fail(job, *_FALLBACK)


async def _kill(job: Job) -> None:
    job.cancelled = True
    if job.proc is not None and job.proc.returncode is None:
        with suppress(ProcessLookupError):
            job.proc.kill()
    if job.task is not None:
        with suppress(asyncio.CancelledError, Exception):
            await asyncio.wait_for(job.task, 10)


def _forget_old() -> None:
    now = time.monotonic()
    for key, job in list(state.jobs.items()):
        if job.finished is not None and now - job.finished > KEEP_FINISHED_S:
            del state.jobs[key]


def _running() -> int:
    return sum(1 for j in state.jobs.values() if j.state == "running")


def _view(job: Job) -> dict:
    view = {
        "job": job.job,
        "state": job.state,
        "bytes": job.bytes,
        "total_bytes": job.total_bytes,
        "error": job.error,
    }
    if job.size is not None:
        view["size"] = job.size
    return view


# --- Endpunkte ---------------------------------------------------------------

@app.get("/healthz")
async def healthz() -> dict:
    return {
        "status": "ok", "api": API, "yt_dlp": ytdlp_version(), "deno": DENO_VERSION or None,
        "running": _running(), "max_parallel": MAX_PARALLEL,
    }


@app.post("/info")
async def info_endpoint(payload: InfoIn, x_ytfetch_token: str | None = Header(default=None)) -> dict:
    _check_token(x_ytfetch_token)
    return await fetch_info(video_id(payload.video_id))


@app.post("/jobs", status_code=202)
async def start_job(payload: JobIn, x_ytfetch_token: str | None = Header(default=None)) -> dict:
    _check_token(x_ytfetch_token)
    job_id = _job_id(payload.job)
    vid = video_id(payload.video_id)
    if payload.max_height not in HEIGHTS:
        raise FetchError(422, "HEIGHT_INVALID", f"Höhe muss eine von {HEIGHTS} sein.")
    _forget_old()
    existing = state.jobs.get(job_id)
    if existing is not None and existing.state == "running":
        raise FetchError(409, "JOB_RUNNING", "Dieser Auftrag läuft schon.")
    if _running() >= MAX_PARALLEL:
        raise FetchError(429, "BUSY", "Es laufen schon so viele Abrufe wie erlaubt.")
    # Erst die Angaben: Live, zu lang und ohne H.264 scheitern so mit klarem
    # Code, bevor ein Byte geladen ist.
    info = await fetch_info(vid)
    if info["is_live"]:
        raise FetchError(422, "VIDEO_LIVE", "Live-Übertragungen lassen sich nicht offline vorhalten.")
    if info["duration_s"] and info["duration_s"] > payload.max_seconds:
        raise FetchError(422, "VIDEO_TOO_LONG", "Das Video ist länger als erlaubt.")
    if not info["heights"]:
        raise FetchError(422, "NO_H264",
                         "YouTube bietet dieses Video nicht in einem passenden Format (H.264) an.")
    shutil.rmtree(job_dir(job_id), ignore_errors=True)
    job_dir(job_id).mkdir(parents=True)
    result_path(job_id).unlink(missing_ok=True)
    job = Job(job=job_id, video_id=vid)
    state.jobs[job_id] = job
    job.task = asyncio.create_task(_work(job, download_command(job_id, payload), payload.max_bytes))
    return _view(job)


@app.get("/jobs/{job_id}")
async def get_job(job_id: str, x_ytfetch_token: str | None = Header(default=None)) -> dict:
    _check_token(x_ytfetch_token)
    job = state.jobs.get(_job_id(job_id))
    if job is None:
        raise FetchError(404, "JOB_UNKNOWN", "Diesen Auftrag kennt der Dienst nicht.")
    return _view(job)


@app.delete("/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str, x_ytfetch_token: str | None = Header(default=None)) -> Response:
    """Abbrechen oder vergessen. Löscht Teilstücke; das fertige Original gehört der App."""
    _check_token(x_ytfetch_token)
    job_id = _job_id(job_id)
    job = state.jobs.pop(job_id, None)
    if job is not None:
        await _kill(job)
    shutil.rmtree(job_dir(job_id), ignore_errors=True)
    return Response(status_code=204)
