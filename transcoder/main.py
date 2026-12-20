"""Umwandlungsdienst: macht aus einem hochgeladenen Video eine H.264-MP4.

Siehe docs/adr/0013-video-umwandlung.md.

Der Dienst kennt weder Datenbank noch App-Geheimnisse und hat keinen Weg
nach außen. Er sieht nur zwei Verzeichnisse:

- ``IN_DIR`` (nur lesend): ``<uuid>.orig`` — das Original, abgelegt von der App
- ``OUT_DIR`` (schreibend): ``<uuid>.part.mp4`` während der Arbeit,
  ``<uuid>.mp4`` wenn fertig; die App holt die Datei ab und löscht sie

Pfade baut nur dieser Dienst, aus einer geprüften UUID. Was ffmpeg lesen
darf, ist eng gefasst: nur das Format MOV/MP4 (``-f mov``), nur das
Protokoll ``file``, nur die Decoder aus ``VIDEO_DECODERS`` und
``AUDIO_DECODERS``. Welche Codecs erlaubt sind, steht in ADR 0013.

Aufträge leben nur im Speicher. Startet der Dienst neu, kennt er sie nicht
mehr und antwortet mit 404; die App startet den Auftrag dann neu.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager, suppress
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field

log = logging.getLogger("transcoder")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))

IN_DIR = Path(os.environ.get("IN_DIR", "/in"))
OUT_DIR = Path(os.environ.get("OUT_DIR", "/out"))
TRANSCODER_TOKEN = os.environ.get("TRANSCODER_TOKEN", "")
# Harte Obergrenze des Dienstes. Wie viele wirklich laufen, regelt die App
# über ``video_convert_parallel``; das hier schützt nur vor einem Fehler dort.
MAX_PARALLEL = max(1, int(os.environ.get("TRANSCODER_MAX_PARALLEL", "4") or 4))
FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
FFPROBE = os.environ.get("FFPROBE", "ffprobe")

PROBE_TIMEOUT_S = 30
# Zeitgrenze je Umwandlung: Länge × 6, mindestens 60 s, höchstens 2 h.
WALL_FACTOR = 6
WALL_MIN_S = 60
WALL_MAX_S = 2 * 60 * 60
# Fertige und gescheiterte Aufträge bleiben so lange abrufbar.
KEEP_FINISHED_S = 60 * 60

_JOB_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

# Codec-Name aus ffprobe → Decoder, den ffmpeg benutzen darf.
VIDEO_DECODERS = {"h264": "h264", "hevc": "hevc", "mpeg4": "mpeg4"}
AUDIO_DECODERS = {
    "aac": "aac",
    "alac": "alac",
    "mp3": "mp3float",
    "pcm_s16le": "pcm_s16le",
    "pcm_s24le": "pcm_s24le",
}
HDR_TRANSFERS = {"smpte2084", "arib-std-b67"}
HEIGHTS = (360, 480, 720, 1080)
AUDIO_RATES = (0, 64, 96, 128)

# Was dieser Dienst über die erste Fassung hinaus kann; die App fragt es in
# ``/healthz`` ab, bevor sie es benutzt.
FEATURES = ("start_s",)

# Nur diese Eingaben liest ffmpeg; ``enable_drefs`` bleibt aus (Vorgabe),
# damit eine MOV-Datei nicht auf weitere Dateien verweisen kann.
_INPUT_GUARD = ["-protocol_whitelist", "file", "-f", "mov"]


class TranscodeError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class ProbeIn(BaseModel):
    job: str = Field(..., max_length=36)


class JobIn(BaseModel):
    job: str = Field(..., max_length=36)
    height: int
    video_kbps: int = Field(..., ge=100, le=20_000)
    audio_kbps: int = 96
    fps_max: int = Field(30, ge=24, le=60)
    threads: int = Field(1, ge=1, le=16)
    # None: der Dienst entscheidet aus dem Original (HDR → umrechnen).
    tonemap: bool | None = None
    # Obergrenze für die Länge des Ergebnisses (``-t``), in Sekunden.
    max_seconds: int = Field(..., ge=1, le=6 * 60 * 60)
    # Beginn im Original (``-ss`` vor ``-i``), für Ausschnitte (ADR 0014).
    start_s: int = Field(0, ge=0, le=6 * 60 * 60)


@dataclass
class Job:
    job: str
    duration_s: float
    state: str = "running"  # running | done | failed
    out_time_s: float = 0.0
    speed: float | None = None
    error: dict | None = None
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None
    size: int | None = None
    proc: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = None
    cancelled: bool = False


class _State:
    jobs: dict[str, Job] = {}


state = _State()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not TRANSCODER_TOKEN:
        log.error("TRANSCODER_TOKEN ist nicht gesetzt: alle Aufrufe außer /healthz antworten mit 503.")
    # Halbe Ausgaben eines früheren Laufs gehören keinem Auftrag mehr.
    with suppress(OSError):
        for part in OUT_DIR.glob("*.part.mp4"):
            part.unlink(missing_ok=True)
    log.info("Umwandlungsdienst bereit (höchstens %d gleichzeitig).", MAX_PARALLEL)
    try:
        yield
    finally:
        for job in list(state.jobs.values()):
            await _kill(job)


app = FastAPI(
    title="HTMLShare-Umwandlung", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
)


@app.exception_handler(TranscodeError)
async def _error_handler(_request, exc: TranscodeError) -> JSONResponse:
    return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)


# --- Hilfen ------------------------------------------------------------------

def _check_token(token: str | None) -> None:
    if not TRANSCODER_TOKEN:
        raise TranscodeError(503, "NOT_CONFIGURED", "TRANSCODER_TOKEN ist nicht gesetzt.")
    if not token or not hmac.compare_digest(token.encode(), TRANSCODER_TOKEN.encode()):
        raise TranscodeError(401, "UNAUTHORIZED", "Token fehlt oder ist falsch.")


def _job_id(value: str) -> str:
    if not _JOB_RE.match(value or ""):
        raise TranscodeError(422, "JOB_INVALID", "Ungültige Auftragsnummer.")
    return value


def in_path(job: str) -> Path:
    return IN_DIR / f"{job}.orig"


def part_path(job: str) -> Path:
    return OUT_DIR / f"{job}.part.mp4"


def out_path(job: str) -> Path:
    return OUT_DIR / f"{job}.mp4"


def _fps(value: str | None) -> float | None:
    """``30000/1001`` → 29.97; ``0/0`` und Unsinn → None."""
    if not value:
        return None
    try:
        num, _, den = value.partition("/")
        fps = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return None
    return round(fps, 3) if 0 < fps < 1000 else None


def _rotation(stream: dict) -> int:
    """Drehung aus der Display-Matrix oder dem alten ``rotate``-Tag, auf 0/90/180/270."""
    raw = None
    for side in stream.get("side_data_list") or []:
        if "rotation" in side:
            raw = side["rotation"]
            break
    if raw is None:
        raw = (stream.get("tags") or {}).get("rotate")
    try:
        deg = int(round(float(raw or 0)))
    except (TypeError, ValueError):
        return 0
    return (deg % 360 + 360) % 360 // 90 * 90


def parse_probe(data: dict) -> dict:
    """ffprobe-JSON → das, was die App braucht. Wirft ``TranscodeError``."""
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    if video is None:
        raise TranscodeError(422, "NO_VIDEO", "Die Datei enthält kein Video.")
    vcodec = video.get("codec_name")
    if vcodec not in VIDEO_DECODERS:
        raise TranscodeError(
            422, "VIDEO_CODEC", f"Dieses Videoformat wird nicht unterstützt ({vcodec or 'unbekannt'})."
        )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    acodec = audio.get("codec_name") if audio else None
    if audio is not None and acodec not in AUDIO_DECODERS:
        raise TranscodeError(
            422, "AUDIO_CODEC", f"Dieses Tonformat wird nicht unterstützt ({acodec or 'unbekannt'})."
        )
    try:
        duration = float((data.get("format") or {}).get("duration") or video.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0
    if duration <= 0:
        raise TranscodeError(422, "NO_DURATION", "Die Länge des Videos ließ sich nicht lesen.")
    width, height = int(video.get("width") or 0), int(video.get("height") or 0)
    if width <= 0 or height <= 0:
        raise TranscodeError(422, "NO_SIZE", "Die Bildgröße des Videos ließ sich nicht lesen.")
    rotation = _rotation(video)
    if rotation in (90, 270):
        width, height = height, width
    return {
        "duration_s": round(duration, 3),
        # Größe so, wie das Video angezeigt wird (nach der Drehung).
        "width": width,
        "height": height,
        "rotation": rotation,
        "fps": _fps(video.get("avg_frame_rate")) or _fps(video.get("r_frame_rate")),
        "video_codec": vcodec,
        "audio_codec": acodec,
        "hdr": (video.get("color_transfer") or "") in HDR_TRANSFERS,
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


async def probe(job: str) -> dict:
    src = in_path(job)
    if not src.is_file():
        raise TranscodeError(404, "INPUT_MISSING", "Das Original liegt nicht vor.")
    try:
        code, out, err = await _run(
            [FFPROBE, "-v", "error", *_INPUT_GUARD, "-show_format", "-show_streams",
             "-of", "json", str(src)],
            PROBE_TIMEOUT_S,
        )
    except asyncio.TimeoutError as exc:
        raise TranscodeError(422, "PROBE_TIMEOUT", "Die Datei ließ sich nicht schnell genug prüfen.") from exc
    if code != 0:
        log.info("ffprobe abgelehnt (%s): %s", job, err.decode(errors="replace")[-300:])
        raise TranscodeError(422, "NOT_A_VIDEO", "Die Datei ist kein lesbares Video (MOV/MP4).")
    try:
        data = json.loads(out or b"{}")
    except ValueError as exc:
        raise TranscodeError(422, "NOT_A_VIDEO", "Die Datei ist kein lesbares Video (MOV/MP4).") from exc
    return parse_probe(data)


def build_command(job: str, params: JobIn, info: dict) -> list[str]:
    """ffmpeg-Aufruf. Höhe gilt für die kurze Seite."""
    short_side = min(info["width"], info["height"])
    height = min(params.height, short_side)
    height -= height % 2  # H.264 mit yuv420p braucht gerade Maße
    tonemap = info["hdr"] if params.tonemap is None else params.tonemap
    filters: list[str] = []
    if tonemap:
        filters.append(
            "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
        )
    filters.append(f"scale='if(gt(iw,ih),-2,{height})':'if(gt(iw,ih),{height},-2)':flags=bicubic")
    if info.get("fps") and info["fps"] > params.fps_max + 0.5:
        filters.append(f"fps={params.fps_max}")
    filters.append("format=yuv420p")

    cmd = [FFMPEG, "-nostdin", "-hide_banner", "-loglevel", "error", "-nostats",
           *_INPUT_GUARD, "-c:v", VIDEO_DECODERS[info["video_codec"]]]
    with_audio = info["audio_codec"] is not None and params.audio_kbps > 0
    if with_audio:
        cmd += ["-c:a", AUDIO_DECODERS[info["audio_codec"]]]
    if params.start_s > 0:
        # Vor ``-i``: springt schnell zur Stelle; weil neu kodiert wird, ist
        # der Schnitt trotzdem bildgenau.
        cmd += ["-ss", str(params.start_s)]
    cmd += ["-i", str(in_path(job)),
            "-map", "0:v:0"]
    if with_audio:
        cmd += ["-map", "0:a:0"]
    v = params.video_kbps
    cmd += [
        "-map_metadata", "-1", "-map_chapters", "-1", "-sn", "-dn",
        "-vf", ",".join(filters),
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level:v", "4.1",
        "-b:v", f"{v}k", "-maxrate", f"{v * 3 // 2}k", "-bufsize", f"{v * 2}k",
        "-threads", str(params.threads),
    ]
    if with_audio:
        cmd += ["-c:a", "aac", "-b:a", f"{params.audio_kbps}k", "-ac", "2"]
    else:
        cmd += ["-an"]
    cmd += ["-movflags", "+faststart", "-t", str(params.max_seconds),
            "-progress", "pipe:1", "-f", "mp4", "-y", str(part_path(job))]
    return cmd


async def _read_progress(job: Job, stream: asyncio.StreamReader) -> None:
    while True:
        line = await stream.readline()
        if not line:
            return
        key, _, value = line.decode(errors="replace").strip().partition("=")
        if key == "out_time_us":
            with suppress(ValueError):
                job.out_time_s = max(job.out_time_s, int(value) / 1_000_000)
        elif key == "speed":
            with suppress(ValueError):
                job.speed = float(value.rstrip("x"))


def _fail(job: Job, code: str, message: str) -> None:
    job.state = "failed"
    job.error = {"code": code, "message": message}
    job.finished = time.monotonic()
    part_path(job.job).unlink(missing_ok=True)


async def _work(job: Job, cmd: list[str]) -> None:
    wall = min(WALL_MAX_S, max(WALL_MIN_S, job.duration_s * WALL_FACTOR))
    try:
        job.proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        progress = asyncio.create_task(_read_progress(job, job.proc.stdout))
        errors = asyncio.create_task(job.proc.stderr.read())
        try:
            await asyncio.wait_for(job.proc.wait(), wall)
        except asyncio.TimeoutError:
            with suppress(ProcessLookupError):
                job.proc.kill()
            await job.proc.wait()
            _fail(job, "TOO_SLOW", "Die Umwandlung hat zu lange gedauert.")
            return
        finally:
            await progress
            err = await errors
        if job.cancelled:
            return
        if job.proc.returncode != 0:
            log.warning("ffmpeg gescheitert (%s, Code %s): %s",
                        job.job, job.proc.returncode, err.decode(errors="replace")[-500:])
            _fail(job, "ENCODE_FAILED", "Das Video ließ sich nicht umwandeln.")
            return
        part = part_path(job.job)
        if not part.is_file() or part.stat().st_size == 0:
            _fail(job, "ENCODE_EMPTY", "Die Umwandlung hat keine Datei ergeben.")
            return
        os.replace(part, out_path(job.job))
        job.size = out_path(job.job).stat().st_size
        job.out_time_s = max(job.out_time_s, job.duration_s)
        job.state = "done"
        job.finished = time.monotonic()
        log.info("Umgewandelt: %s (%d Bytes, %.0f s)", job.job, job.size, job.finished - job.started)
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # unerwartet — der Auftrag scheitert, der Dienst läuft weiter
        log.exception("Umwandlung %s: %r", job.job, exc)
        _fail(job, "ENCODE_FAILED", "Das Video ließ sich nicht umwandeln.")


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
        "duration_s": job.duration_s,
        "out_time_s": round(min(job.out_time_s, job.duration_s), 2),
        "speed": job.speed,
        "error": job.error,
    }
    if job.size is not None:
        view["size"] = job.size
    return view


# --- Endpunkte ---------------------------------------------------------------

@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok", "running": _running(), "max_parallel": MAX_PARALLEL,
            "features": list(FEATURES)}


@app.post("/probe")
async def probe_endpoint(payload: ProbeIn, x_transcoder_token: str | None = Header(default=None)) -> dict:
    _check_token(x_transcoder_token)
    return await probe(_job_id(payload.job))


@app.post("/jobs", status_code=202)
async def start_job(payload: JobIn, x_transcoder_token: str | None = Header(default=None)) -> dict:
    _check_token(x_transcoder_token)
    job_id = _job_id(payload.job)
    if payload.height not in HEIGHTS:
        raise TranscodeError(422, "HEIGHT_INVALID", f"Höhe muss eine von {HEIGHTS} sein.")
    if payload.audio_kbps not in AUDIO_RATES:
        raise TranscodeError(422, "AUDIO_RATE_INVALID", f"Tonrate muss eine von {AUDIO_RATES} sein.")
    _forget_old()
    existing = state.jobs.get(job_id)
    if existing is not None and existing.state == "running":
        raise TranscodeError(409, "JOB_RUNNING", "Dieser Auftrag läuft schon.")
    if _running() >= MAX_PARALLEL:
        raise TranscodeError(429, "BUSY", "Es laufen schon so viele Umwandlungen wie erlaubt.")
    # Noch einmal prüfen: Die Decoder für den Aufruf kommen aus diesem Ergebnis,
    # nicht aus Angaben der App.
    info = await probe(job_id)
    out_path(job_id).unlink(missing_ok=True)
    part_path(job_id).unlink(missing_ok=True)
    if payload.start_s >= info["duration_s"]:
        raise TranscodeError(422, "START_AFTER_END", "Der Beginn liegt hinter dem Ende des Videos.")
    rest = info["duration_s"] - payload.start_s
    job = Job(job=job_id, duration_s=min(rest, float(payload.max_seconds)))
    state.jobs[job_id] = job
    job.task = asyncio.create_task(_work(job, build_command(job_id, payload, info)))
    return _view(job)


@app.get("/jobs/{job_id}")
async def get_job(job_id: str, x_transcoder_token: str | None = Header(default=None)) -> dict:
    _check_token(x_transcoder_token)
    job = state.jobs.get(_job_id(job_id))
    if job is None:
        raise TranscodeError(404, "JOB_UNKNOWN", "Diesen Auftrag kennt der Dienst nicht.")
    return _view(job)


@app.delete("/jobs/{job_id}", status_code=204)
async def delete_job(job_id: str, x_transcoder_token: str | None = Header(default=None)) -> Response:
    """Abbrechen oder vergessen. Löscht halbe und fertige Ausgabe; das Original nie."""
    _check_token(x_transcoder_token)
    job_id = _job_id(job_id)
    job = state.jobs.pop(job_id, None)
    if job is not None:
        await _kill(job)
    part_path(job_id).unlink(missing_ok=True)
    out_path(job_id).unlink(missing_ok=True)
    return Response(status_code=204)
