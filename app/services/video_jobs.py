"""Aufträge der Video-Umwandlung (ADR 0013).

Ablauf eines Auftrags (``VideoJob.status``):

``fetching`` → nur Offline-Kopie von YouTube (``origin='youtube'``, ADR 0014):
               der Dienst ytfetch holt das Video nach ``IN_DIR/<uuid>.orig``
``uploaded`` → Original liegt in ``IN_DIR/<uuid>.orig``, noch nicht geprüft
``probed``   → Länge, Größe, Codecs bekannt; wartet auf die Wahl der Größe
``queued``   → wartet in der Schlange auf den Umwandlungsdienst
``running``  → der Dienst wandelt um
``done`` / ``failed`` / ``cancelled``

Der Takt ``tick`` (APScheduler, alle 5 s, Advisory-Sperre) holt den
Fortschritt ab, legt fertige Videos als Seite an, startet neue Aufträge und
räumt auf. Der Auftrag hängt nicht an einer Sitzung; er läuft weiter, wenn
die Lehrkraft sich abmeldet. Ein Neustart der App unterbricht keine
Umwandlung, denn ffmpeg läuft im Dienst. Startet der Dienst neu, beginnt der
Auftrag von vorn (höchstens ``MAX_ATTEMPTS`` Starts).

Die Adressen (``routers/video_jobs.py``) und das Dashboard nutzen
``receive_upload``, ``start``, ``cancel``, ``retry`` und ``view``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import time
import uuid as uuid_pkg
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from sqlalchemy import delete as sa_delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal, engine
from ..exceptions import AppError
from ..models import Page, User, VideoJob
from . import audit, group_lock, group_settings, mail, permissions, video
from . import pages as pages_service
from . import settings as settings_repo
from . import storage

log = logging.getLogger(__name__)

WORK_DIR = Path(os.environ.get("VIDEO_WORK_DIR", "/app/video"))
IN_DIR = WORK_DIR / "in"
OUT_DIR = WORK_DIR / "out"

EXTENSIONS = (".mov", ".mp4", ".m4v")
OPEN_STATUSES = ("fetching", "uploaded", "probed", "queued", "running")
FINAL_STATUSES = ("done", "failed", "cancelled")
SOURCES = ("web", "api", "mcp")
# „Pfeil“ der Herkunft auf die Quelle der Seitenversion (page_versions.source).
_VERSION_SOURCE = {"web": "upload", "api": "upload", "mcp": "mcp"}

# "HSVJ" als Zahl — eigene Sperre neben Sicherungen ("HSBK").
ADVISORY_LOCK_KEY = 0x4853564A
TICK_MAX_SECONDS = 20
MAX_ATTEMPTS = 3
# Wie lange ein Original nach einem Fehler für „Nochmal“ liegen bleibt und
# wie lange ein Auftrag auf die Wahl der Größe warten darf.
ORIGINAL_KEEP = timedelta(hours=24)
CHOICE_WAIT = timedelta(hours=24)
HISTORY_DAYS = 30
# Ohne Antwort des Dienstes so lange still warten, dann „gestört“ zeigen.
DISTURBED_AFTER = timedelta(seconds=60)
DISK_RESERVE_BYTES = 1024 * 1024 * 1024
# Das Ergebnis darf die Grenze um bis zu 10 % überschreiten: Die Größe ist
# nur „etwa“, ein Durchgang trifft sie nicht aufs Byte.
SIZE_TOLERANCE = 1.10
PROGRESS_WRITE_EVERY = timedelta(seconds=10)
HTTP_TIMEOUT = 30.0
_MB = 1024 * 1024
CHUNK = 1024 * 1024

# Grenzen der Einstellungen (Admin-Maske und routers/admin.VIDEO_CONVERT_LIMITS).
LIMITS = {
    "video_convert_max_input_mb": (10, 2000),
    "video_convert_max_minutes": (1, 60),
    "video_convert_parallel": (1, 4),
    "video_convert_threads": (1, 8),
    "video_convert_work_max_mb": (500, 20000),
}

# --- Größe und Qualität ------------------------------------------------------------
PRESETS = {
    # Name: (Höhe der kurzen Seite, Videorate kbit/s)
    "klein": (480, 700),
    "mittel": (720, 1500),
    "gross": (1080, 3000),
}
PRESET_LABELS = {"klein": "Klein", "mittel": "Mittel", "gross": "Groß"}
AUDIO_KBPS = 96
AUDIO_KBPS_LOW = 64
AUDIO_LOW_BELOW_TOTAL = 600
MIN_VIDEO_KBPS = 150
CONTAINER_FACTOR = 0.97
# (ab Videorate, Höhe); die erste passende Zeile gilt.
HEIGHT_LADDER = ((2500, 1080), (1200, 720), (600, 480), (0, 360))
FPS_MAX = 30

# --- Meldungen ---------------------------------------------------------------
MSG_STUCK = "Die Umwandlung ist mehrmals abgebrochen. Bitte versuche es später noch einmal."
MSG_SWITCHED_OFF = "Die Umwandlung wurde inzwischen abgeschaltet."
MSG_OFFLINE_OFF = "Offline vorhalten wurde inzwischen abgeschaltet. Das Video bleibt verlinkt."
MSG_FETCH_STUCK = "Der Abruf von YouTube ist mehrmals abgebrochen. Bitte versuche es später noch einmal."
MSG_FETCH_TIMEOUT = "Der Abrufdienst für YouTube hat den Auftrag nicht angenommen. Das Video bleibt verlinkt."
MSG_PAGE_GONE = "Das Video, das ersetzt werden sollte, gibt es nicht mehr."
MSG_TOO_LARGE = "Das umgewandelte Video ist größer als erlaubt. Bitte wähle eine kleinere Größe."
MSG_OUTPUT = "Die Umwandlung hat keine gültige Datei ergeben."
# Codes des Dienstes → Text für Lehrkräfte (der Dienst liefert schon deutsche
# Texte; diese hier ersetzen die technischeren).
_SERVICE_MESSAGES = {
    "NOT_A_VIDEO": "Die Datei ist kein lesbares Video. Erlaubt sind .mov, .mp4 und .m4v.",
    "NO_VIDEO": "Die Datei enthält kein Video.",
    "TOO_SLOW": "Die Umwandlung hat zu lange gedauert.",
    "ENCODE_FAILED": "Das Video ließ sich nicht umwandeln. Ist die Datei vielleicht beschädigt?",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _app_error(exc: AppError) -> tuple[str, str]:
    """``(code, message)`` eines ``AppError`` (steht in ``detail``)."""
    detail = exc.detail if isinstance(exc.detail, dict) else {}
    return str(detail.get("code") or "ERROR"), str(detail.get("message") or "Fehler")


# --- Schalter, Rechte, Einstellungen ------------------------------------------

def _setting_int(db: Session, key: str) -> int:
    low, high = LIMITS[key]
    try:
        value = int(settings_repo.get_scalar(db, key, settings_repo.DEFAULTS[key]))
    except (TypeError, ValueError):
        value = int(settings_repo.DEFAULTS[key])
    return max(low, min(high, value))


def is_enabled(db: Session) -> bool:
    """Videos **und** Umwandlung an (für die gerade gelesene Gruppe)."""
    return video.is_enabled(db) and bool(settings_repo.get_scalar(db, "video_convert_enabled", False))


def configured() -> bool:
    return bool(get_settings().transcoder_token)


def allowed(db: Session, user: User) -> bool:
    """Darf dieses Konto umwandeln lassen? Liest mit der Gruppe des Kontos."""
    with group_settings.scope_user(db, user):
        return (
            configured()
            and is_enabled(db)
            and permissions.feature_on(db, user, "feature.video")
            and permissions.feature_on(db, user, "feature.video_convert")
        )


def require_allowed(db: Session, user: User) -> None:
    if not configured():
        raise AppError(503, "VIDEO_CONVERT_UNAVAILABLE", "Die Umwandlung ist zurzeit nicht verfügbar.")
    if not allowed(db, user):
        raise AppError(403, "VIDEO_CONVERT_DISABLED", "Videos umwandeln ist für dein Konto nicht freigegeben.")


# Endungen, die nur über einen Auftrag gehen; ``.mp4`` geht weiter direkt.
CONVERT_ONLY = (".mov", ".m4v")


def refuse_direct_upload(db: Session, user: User, filename: str | None) -> None:
    """``/api/v1/pages``: ``.mov``/``.m4v`` mit Umwandlung → 422 mit Verweis.

    Ohne Umwandlung bleibt es beim bisherigen Fehler (Dateityp nicht erlaubt),
    damit bestehende Skripte dieselbe Antwort sehen wie vorher.
    """
    if Path(filename or "").suffix.lower() not in CONVERT_ONLY:
        return
    if allowed(db, user):
        raise AppError(
            422, "VIDEO_USE_JOBS",
            "Videos im Format .mov und .m4v wandelt der Server erst um. Lade sie über "
            "PUT /api/v1/video-jobs/upload hoch (z. B. curl -T video.mov "
            "\"…/api/v1/video-jobs/upload?name=video.mov&start=1\").",
            field="file",
        )


def max_input_bytes(db: Session) -> int:
    return _setting_int(db, "video_convert_max_input_mb") * _MB


def max_seconds(db: Session) -> int:
    return _setting_int(db, "video_convert_max_minutes") * 60


def parallel(db: Session) -> int:
    return _setting_int(db, "video_convert_parallel")


def threads(db: Session) -> int:
    return _setting_int(db, "video_convert_threads")


def work_max_bytes(db: Session) -> int:
    return _setting_int(db, "video_convert_work_max_mb") * _MB


def in_path(job: VideoJob) -> Path:
    return IN_DIR / f"{job.uuid}.orig"


def out_path(job: VideoJob) -> Path:
    return OUT_DIR / f"{job.uuid}.mp4"


def is_video_name(filename: str | None) -> bool:
    return Path((filename or "").strip()).suffix.lower() in EXTENSIONS


# --- Umwandlungsdienst ------------------------------------------------------------

class TranscoderUnavailable(Exception):
    """Dienst nicht erreichbar oder nicht eingerichtet — später noch einmal."""


class TranscoderRejected(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


def _call(method: str, path: str, payload: dict | None = None) -> dict | None:
    """Ein Aufruf beim Dienst. 404 → ``None``; 4xx → ``TranscoderRejected``."""
    settings = get_settings()
    if not settings.transcoder_token:
        raise TranscoderUnavailable("TRANSCODER_TOKEN fehlt")
    url = f"{settings.transcoder_url.rstrip('/')}{path}"
    try:
        response = httpx.request(
            method, url, json=payload, timeout=HTTP_TIMEOUT,
            headers={"X-Transcoder-Token": settings.transcoder_token},
        )
    except httpx.HTTPError as exc:
        raise TranscoderUnavailable(str(exc)) from exc
    if response.status_code in (401, 503) or response.status_code >= 500:
        raise TranscoderUnavailable(f"HTTP {response.status_code}")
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
        raise TranscoderRejected(
            response.status_code, str(err.get("code") or "REJECTED")[:40],
            str(err.get("message") or "Der Umwandlungsdienst hat abgelehnt.")[:500],
        )
    return body


def service_status() -> dict | None:
    """``/healthz`` des Dienstes für den Admin-Bereich; ``None`` = nicht erreichbar."""
    settings = get_settings()
    try:
        r = httpx.get(f"{settings.transcoder_url.rstrip('/')}/healthz", timeout=2.0)
        r.raise_for_status()
        return r.json()
    except (httpx.HTTPError, ValueError):
        return None


# --- Rechnung -----------------------------------------------------------------------

def _short_side(probe: dict) -> int:
    return min(int(probe.get("width") or 0), int(probe.get("height") or 0)) or 1080


def plan_params(probe: dict, target_mb: int) -> dict:
    """Zielgröße → Höhe und Raten. 422, wenn zu klein für die Länge.

    Gesamtrate = MB × 8192 / Sekunden × 0,97 (Platz für den Container), davon
    Ton 96 kbit/s (64 bei knapper Rate). Die Videorate wählt die Höhe aus
    ``HEIGHT_LADDER``; hochskaliert wird nie.
    """
    duration = float(probe.get("duration_s") or 0)
    if duration <= 0:
        raise AppError(422, "VIDEO_NO_DURATION", "Die Länge des Videos ist unbekannt.")
    total = int(target_mb * 8192 / duration * CONTAINER_FACTOR)
    has_audio = probe.get("audio_codec") is not None
    audio = 0 if not has_audio else (AUDIO_KBPS_LOW if total < AUDIO_LOW_BELOW_TOTAL else AUDIO_KBPS)
    video_kbps = total - audio
    if video_kbps < MIN_VIDEO_KBPS:
        raise AppError(
            422, "VIDEO_TARGET_TOO_SMALL",
            "Für diese Länge ist die Größe zu klein. Wähle mehr MB oder kürze das Video.",
            field="target_mb",
        )
    height = next(h for floor, h in HEIGHT_LADDER if video_kbps >= floor)
    height = min(height, max(h for h in (360, 480, 720, 1080) if h <= max(_short_side(probe), 360)))
    return {
        "height": height,
        "video_kbps": min(video_kbps, 20_000),
        "audio_kbps": audio,
        "total_kbps": total,
        "fps_max": FPS_MAX,
    }


def mb_for(probe: dict, height: int, video_kbps: int) -> int:
    """MB, die eine Stufe für dieses Video ergibt (aufgerundet)."""
    duration = float(probe.get("duration_s") or 0)
    audio = AUDIO_KBPS if probe.get("audio_codec") is not None else 0
    total = video_kbps + audio
    return max(1, int(-(-(total * duration) // (8192 * CONTAINER_FACTOR))))


def min_mb(probe: dict) -> int:
    duration = float(probe.get("duration_s") or 0)
    audio = AUDIO_KBPS_LOW if probe.get("audio_codec") is not None else 0
    return max(1, int(-(-((MIN_VIDEO_KBPS + audio) * duration) // (8192 * CONTAINER_FACTOR))))


def free_bytes_for(db: Session, user: User) -> int:
    """Freier Platz des Kontos, auch gemessen an der Grenze der Gruppe."""
    quota = storage.effective_quota_mb(db, user) * _MB
    free = quota - storage.storage_used_bytes(db, user.id)
    limit = storage.group_limit(db, user.id)
    if limit is not None:
        gid, max_mb = limit
        free = min(free, max_mb * _MB - storage.group_used_bytes(db, gid))
    return max(0, free)


def cap_mb(db: Session, user: User) -> int:
    """Obergrenze des Reglers: Video-Grenze, freies Kontingent, freie Gruppe."""
    with group_settings.scope_user(db, user):
        limit_mb = video.max_upload_bytes(db) // _MB
        return max(0, min(limit_mb, free_bytes_for(db, user) // _MB))


def original_mb(job: VideoJob) -> int | None:
    """Größe des Originals in ganzen MB, abgerundet; ``None``, wenn unbekannt.

    Abgerundet, damit eine Stufe an dieser Grenze wirklich nicht größer wird
    als das Original (aufgerundet wurden aus 7,4 MB Ziel 8 MB, Ergebnis 7,6).
    """
    if not job.original_bytes:
        return None
    return max(1, int(job.original_bytes) // (1024 * 1024))


def above_original(job: VideoJob, mb: int | None) -> bool:
    """Wird ein Ziel von ``mb`` MB größer als das Original?

    Kommt vor, wenn das Original unter 1 MB liegt oder unter der Untergrenze
    für seine Länge (``min_mb``), etwa ein kurzer HEVC-Schnipsel vom iPhone:
    H.264 braucht für ein gleich gutes Bild mehr Daten als HEVC.
    """
    return bool(job.original_bytes and mb and mb * _MB > int(job.original_bytes))


def top_mb(db: Session, user: User, job: VideoJob) -> int:
    """Obergrenze für Stufen und Regler.

    Höchstens die Video-Grenze bzw. der freie Platz (``cap_mb``) und
    höchstens das Original: Ist es schon klein, würde eine Umwandlung mit
    höherer Rate die Datei nur aufblähen, ohne das Bild zu verbessern. Ein
    Original unter der Untergrenze der Länge (oder unter 1 MB) hebt die
    Grenze auf diese an; dann wird das Ergebnis größer als das Original
    (``above_original``), und Dialog und KI-Assistent sagen das.
    """
    cap = cap_mb(db, user)
    orig = original_mb(job)
    if orig is None:
        return cap
    return min(cap, max(orig, min_mb(job.probe or {})))


def suggestions(db: Session, user: User, job: VideoJob) -> dict:
    """Vorschläge für den Dialog „Video umwandeln“: drei Stufen und Grenzen des Reglers.

    Stufen, die an der Obergrenze zusammenfallen, erscheinen nur einmal.
    ``sharper`` heißt: gleiche Auflösung wie die Stufe davor, aber mehr
    Datenrate. ``at_original``: so groß wie das Original, mehr geht nicht.
    ``above_original``: diese Stufe wird größer als das Original (siehe
    ``above_original()``); auf oberster Ebene: schon die kleinste Wahl.
    """
    probe = job.probe or {}
    cap = cap_mb(db, user)
    top = top_mb(db, user, job)
    orig = original_mb(job)
    low = min_mb(probe)
    items = []
    seen: set[int] = set()
    short = _short_side(probe)
    for name, (height, kbps) in PRESETS.items():
        mb = min(mb_for(probe, min(height, short), kbps), top)
        if mb < low or mb in seen:
            continue
        seen.add(mb)
        try:
            params = plan_params(probe, mb)
        except AppError:
            continue
        items.append({"preset": name, "label": PRESET_LABELS[name], "mb": mb,
                      "height": params["height"],
                      "sharper": bool(items) and items[-1]["height"] == params["height"],
                      "at_original": (orig is not None and mb >= orig
                                      and not above_original(job, mb)),
                      "above_original": above_original(job, mb)})
    default = next((i["preset"] for i in items if i["preset"] == "mittel"),
                   items[-1]["preset"] if items else None)
    return {"items": items, "default": default, "min_mb": low, "max_mb": top,
            "fits": cap >= low,
            # Nur wenn das Original die Grenze setzt und sie nicht überschreitet.
            "capped_by_original": top < cap and not above_original(job, top),
            "above_original": above_original(job, low)}


def resolve_target(db: Session, user: User, job: VideoJob, *, preset: str | None,
                   target_mb: int | None) -> tuple[str, int]:
    """Wahl der Lehrkraft → ``(preset, target_mb)``; prüft Ober- und Untergrenze."""
    if target_mb is None:
        preset = preset or "mittel"
        options = {i["preset"]: i["mb"] for i in suggestions(db, user, job)["items"]}
        if preset not in PRESETS:
            raise AppError(422, "VIDEO_PRESET_INVALID", "Unbekannte Größe.", field="preset")
        if preset not in options:
            # Stufe fällt bei kurzen Videos oder knappem Platz mit einer
            # anderen zusammen: die nächstkleinere nehmen.
            order = [p for p in PRESETS if p in options]
            if not order:
                raise AppError(413, "VIDEO_NO_SPACE",
                               "Für dieses Video ist nicht genug Platz frei.", field="target_mb")
            fallback = [p for p in order if list(PRESETS).index(p) <= list(PRESETS).index(preset)]
            preset = (fallback or order)[-1]
        return preset, options[preset]
    target_mb = int(target_mb)
    cap = cap_mb(db, user)
    if target_mb < 1 or target_mb > cap:
        raise AppError(413 if target_mb > cap else 422, "VIDEO_TARGET_INVALID",
                       f"Die Größe muss zwischen {min_mb(job.probe or {})} und {cap} MB liegen.",
                       field="target_mb")
    # Über dem Original wird gekappt (siehe ``top_mb``); kein Fehler, die
    # Absicht „so gut wie möglich“ bleibt erfüllt. Größer als das Original
    # wird es nur bei sehr kleinen Originalen (``above_original``).
    return "eigen", min(target_mb, top_mb(db, user, job))


# --- Annehmen -------------------------------------------------------------------------

def _open_job(db: Session, user_id: int) -> VideoJob | None:
    return db.execute(
        select(VideoJob).where(VideoJob.user_id == user_id, VideoJob.status.in_(OPEN_STATUSES))
    ).scalar_one_or_none()


def originals_bytes(db: Session) -> int:
    """Summe der Originale, die noch im Arbeits-Volume liegen.

    Ein laufender Abruf von YouTube zählt mit der Grenze für Downloads: Wie
    groß er wird, weiß erst ytfetch.
    """
    stored = int(db.execute(
        select(func.coalesce(func.sum(VideoJob.original_bytes), 0)).where(
            VideoJob.original_deleted_at.is_(None),
            VideoJob.status.notin_(("done", "cancelled", "fetching")),
        )
    ).scalar_one())
    fetching = int(db.execute(
        select(func.count()).select_from(VideoJob).where(VideoJob.status == "fetching")
    ).scalar_one())
    if not fetching:
        return stored
    from . import youtube

    return stored + fetching * youtube.max_download_bytes(db)


def disk_free_bytes() -> int:
    return shutil.disk_usage(IN_DIR).free


def _remove_original(job: VideoJob) -> None:
    in_path(job).unlink(missing_ok=True)
    if job.original_deleted_at is None:
        job.original_deleted_at = _now()


def _remove_output(job: VideoJob) -> None:
    out_path(job).unlink(missing_ok=True)


async def receive_upload(
    db: Session,
    user: User,
    chunks: AsyncIterator[bytes],
    *,
    filename: str,
    content_length: int | None,
    source: str = "web",
    title: str | None = None,
    folder_id: int | None = None,
    page_id: int | None = None,
    is_public: bool = True,
    notify_mail: bool = False,
    preset: str | None = None,
    target_mb: int | None = None,
    api_token_id: int | None = None,
    request=None,
) -> VideoJob:
    """Original annehmen; die Prüfungen laufen in dieser Reihenfolge.

    ``preset`` oder ``target_mb`` gesetzt → der Auftrag reiht sich nach dem
    Prüfen ohne Dialog ein (API, MCP). Der Caller commitet nicht; das
    geschieht hier, damit der offene Auftrag sofort zählt.
    """
    require_allowed(db, user)
    if source not in SOURCES:
        raise ValueError(source)
    if not is_video_name(filename):
        raise AppError(422, "VIDEO_TYPE", "Bitte eine .mov-, .mp4- oder .m4v-Datei hochladen.", field="file")
    if _open_job(db, user.id) is not None:
        raise AppError(409, "VIDEO_JOB_OPEN",
                       "Es wird schon ein Video von dir umgewandelt. Warte, bis es fertig ist.")
    if preset is not None and preset not in PRESETS:
        raise AppError(422, "VIDEO_PRESET_INVALID", "Unbekannte Größe.", field="preset")
    if folder_id is not None:
        pages_service.verify_folder(db, folder_id, user.id)
    if page_id is not None:
        _target_page(db, user, page_id, video.KIND)
    from . import throttle

    throttle.hit_budget(db, "budget_uploads", user)
    limit = max_input_bytes(db)
    if content_length is not None and content_length > limit:
        raise AppError(413, "VIDEO_INPUT_TOO_LARGE",
                       f"Das Original ist größer als {limit // _MB} MB.", field="file")
    expected = content_length if content_length is not None else limit
    IN_DIR.mkdir(parents=True, exist_ok=True)
    if disk_free_bytes() < expected + DISK_RESERVE_BYTES:
        raise AppError(503, "VIDEO_NO_DISK", "Auf dem Server ist zurzeit zu wenig Platz. Bitte später.")
    if originals_bytes(db) + expected > work_max_bytes(db):
        raise AppError(503, "VIDEO_WORK_FULL",
                       "Zurzeit werden zu viele Videos umgewandelt. Bitte versuche es später.")

    job = VideoJob(
        uuid=uuid_pkg.uuid4(), user_id=user.id, group_id=user.group_id, source=source,
        status="uploaded", target_folder_id=folder_id, target_page_id=page_id,
        wants_version=page_id is not None,
        title=(title or Path(filename).stem or "Video").strip()[:200],
        is_public=is_public, original_name=Path(filename).name[:255],
        notify_mail=notify_mail, preset=preset, target_mb=target_mb, api_token_id=api_token_id,
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "VIDEO_JOB_OPEN",
                       "Es wird schon ein Video von dir umgewandelt. Warte, bis es fertig ist.") from exc
    db.commit()

    target = in_path(job)
    size = 0
    try:
        with target.open("wb") as fh:
            head = b""
            async for chunk in chunks:
                if not chunk:
                    continue
                size += len(chunk)
                if size > limit:
                    raise AppError(413, "VIDEO_INPUT_TOO_LARGE",
                                   f"Das Original ist größer als {limit // _MB} MB.", field="file")
                if len(head) < 12:
                    head = (head + chunk)[:12]
                fh.write(chunk)
        if size == 0:
            raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
        if not video.looks_like_mp4(head):
            raise AppError(422, "VIDEO_NOT_MOV", "Die Datei ist kein MOV- oder MP4-Video.", field="file")
    except BaseException:
        target.unlink(missing_ok=True)
        db.delete(db.merge(job))
        db.commit()
        raise

    job.original_bytes = size
    from . import usage

    usage.add("bytes_in", size, user_id=user.id)
    audit.write(
        db, action="video_job.created", actor_user_id=user.id, target_type="video_job",
        target_id=job.id, request=request, group_id=user.group_id,
        payload={"source": source, "bytes": size, "auto_start": preset is not None or target_mb is not None},
    )
    db.commit()
    # Die Prüfung ist ein HTTP-Aufruf beim Dienst (bis zu einigen Sekunden):
    # im Thread, damit die Event-Loop frei bleibt.
    await asyncio.to_thread(probe_job, db, job)
    return job


def _target_kind(job: VideoJob) -> str:
    """Art der Seite, die das Ergebnis bekommt: Video oder YouTube (Offline-Kopie)."""
    return "youtube" if job.origin == "youtube" else video.KIND


def _target_page(db: Session, user: User, page_id: int, kind: str) -> Page:
    page = db.get(Page, page_id)
    if page is None or page.user_id != user.id or page.deleted_at is not None:
        raise AppError(404, "NOT_FOUND", "Seite nicht gefunden.", field="page_id")
    if page.kind != kind:
        raise AppError(409, "KIND_MISMATCH",
                       "Nur ein Video kann eine neue Version aus einer Umwandlung bekommen."
                       if kind == video.KIND else "Diese Seite ist kein YouTube-Video.",
                       field="page_id")
    return page


def _own_video_page(db: Session, user: User, page_id: int) -> Page:
    return _target_page(db, user, page_id, video.KIND)


def _require_may_run(db: Session, user: User, job: VideoJob) -> None:
    """Upload: Umwandlung erlaubt. Offline-Kopie: Offline vorhalten erlaubt (ADR 0014)."""
    if job.origin != "youtube":
        require_allowed(db, user)
        return
    from . import youtube

    problem = youtube.offline_check(db, user, clip=bool(job.clip_start_s or job.clip_end_s))
    if problem is not None:
        raise youtube._offline_error(*problem)


def _clip_probe(job: VideoJob, info: dict) -> dict:
    """Offline-Kopie mit Ausschnitt: Länge im Ergebnis = Länge des Ausschnitts.

    Damit rechnen Größenwahl, Grenze der Länge und Fortschritt mit dem
    Teil, der wirklich umgewandelt wird. Die ganze Länge bleibt in
    ``source_duration_s``.
    """
    if job.origin != "youtube":
        return info
    full = float(info.get("duration_s") or 0)
    start = float(job.clip_start_s or 0)
    end = min(float(job.clip_end_s), full) if job.clip_end_s else full
    return {**info, "duration_s": round(max(0.0, end - start), 3), "source_duration_s": full}


def _set_failed(db: Session, job: VideoJob, code: str, message: str, *, keep_original: bool) -> None:
    job.status = "failed"
    job.error_code = code[:40]
    job.error = message[:500]
    job.finished_at = _now()
    job.eta_s = None
    if not keep_original:
        _remove_original(job)
    _remove_output(job)
    audit.write(db, action="video_job.failed", actor_user_id=job.user_id, target_type="video_job",
                target_id=job.id, group_id=job.group_id, payload={"error_code": job.error_code})


def probe_job(db: Session, job: VideoJob) -> None:
    """``/probe`` beim Dienst. Nicht erreichbar → bleibt ``uploaded`` für den Takt.

    Der Upload ruft das gleich nach dem Schreiben auf, der Takt für Aufträge,
    deren Prüfung liegen geblieben ist. Damit nie beide zugleich prüfen,
    sperrt die Prüfung die Zeile; wer sie nicht bekommt oder danach einen
    anderen Stand sieht, lässt den Auftrag aus.
    """
    locked = db.execute(
        select(VideoJob).where(VideoJob.id == job.id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if locked is None or locked.status != "uploaded" or not locked.original_bytes:
        db.commit()
        return
    job = locked
    try:
        info = _call("POST", "/probe", {"job": str(job.uuid)})
    except TranscoderUnavailable:
        log.info("Umwandlungsdienst nicht erreichbar, Prüfung von %s später", job.uuid)
        db.commit()  # Sperre lösen, damit der Takt es später versuchen kann
        return
    except TranscoderRejected as exc:
        _set_failed(db, job, exc.code, _SERVICE_MESSAGES.get(exc.code, exc.message), keep_original=False)
        db.commit()
        return
    if info is None:  # Original fehlt im Dienst — gehört nicht vor
        _set_failed(db, job, "INPUT_MISSING", MSG_OUTPUT, keep_original=False)
        db.commit()
        return
    info = _clip_probe(job, info)
    job.probe = info
    job.probed_at = _now()
    if float(info.get("duration_s") or 0) <= 0:
        _set_failed(db, job, "START_AFTER_END",
                    "Der Ausschnitt beginnt hinter dem Ende des Videos.", keep_original=False)
        db.commit()
        return
    if float(info.get("duration_s") or 0) > max_seconds(db) + 0.5:
        minutes = max_seconds(db) // 60
        _set_failed(db, job, "VIDEO_TOO_LONG",
                    f"Das Video ist länger als {minutes} Minuten. Bitte kürze es vorher."
                    if job.origin != "youtube" else
                    f"Der Ausschnitt ist länger als {minutes} Minuten. Wähle einen kürzeren.",
                    keep_original=False)
        db.commit()
        return
    job.status = "probed"
    db.commit()
    if job.preset is not None or job.target_mb is not None:
        user = db.get(User, job.user_id)
        try:
            start(db, user, job, preset=job.preset, target_mb=job.target_mb, title=job.title,
                  folder_id=job.target_folder_id, page_id=job.target_page_id,
                  is_public=job.is_public, notify_mail=job.notify_mail)
        except AppError as exc:
            _set_failed(db, job, *_app_error(exc), keep_original=False)
            db.commit()


def start(
    db: Session,
    user: User,
    job: VideoJob,
    *,
    preset: str | None = None,
    target_mb: int | None = None,
    title: str | None = None,
    folder_id: int | None = None,
    page_id: int | None = None,
    is_public: bool | None = None,
    notify_mail: bool | None = None,
    request=None,
) -> VideoJob:
    """Wahl aus dem Dialog: ``probed → queued``."""
    _require_may_run(db, user, job)
    if job.user_id != user.id:
        raise AppError(404, "NOT_FOUND", "Auftrag nicht gefunden.")
    if job.status != "probed":
        raise AppError(409, "VIDEO_JOB_STATE", "Dieser Auftrag wartet nicht auf eine Auswahl.")
    if folder_id is not None:
        pages_service.verify_folder(db, folder_id, user.id)
    if page_id is not None:
        _target_page(db, user, page_id, _target_kind(job))
    chosen, mb = resolve_target(db, user, job, preset=preset, target_mb=target_mb)
    params = plan_params(job.probe or {}, mb)
    if job.origin == "youtube":
        # Lizenz und ganze Länge aus dem Abruf (``youtube.start_offline``).
        params.update({k: (job.params or {}).get(k) for k in ("license", "source_duration_s")})
    job.preset, job.target_mb, job.params = chosen, mb, params
    if title is not None and title.strip():
        job.title = title.strip()[:200]
    job.target_folder_id = folder_id if page_id is None else None
    job.target_page_id = page_id
    job.wants_version = page_id is not None
    if is_public is not None:
        job.is_public = is_public
    if notify_mail is not None:
        job.notify_mail = notify_mail
    job.status = "queued"
    job.queued_at = _now()
    job.progress = 0
    audit.write(db, action="video_job.queued", actor_user_id=user.id, target_type="video_job",
                target_id=job.id, request=request, group_id=user.group_id,
                payload={"preset": chosen, "target_mb": mb, "height": params["height"]})
    db.commit()
    return job


def cancel(db: Session, user: User, job: VideoJob, *, request=None) -> VideoJob:
    if job.user_id != user.id:
        raise AppError(404, "NOT_FOUND", "Auftrag nicht gefunden.")
    if job.status not in OPEN_STATUSES:
        raise AppError(409, "VIDEO_JOB_STATE", "Dieser Auftrag ist schon beendet.")
    if job.status == "running":
        try:
            _call("DELETE", f"/jobs/{job.uuid}")
        except (TranscoderUnavailable, TranscoderRejected):
            log.warning("Abbrechen beim Dienst gescheitert (%s); Takt räumt auf", job.uuid)
    if job.status == "fetching":
        _forget_fetch(job)
    job.status = "cancelled"
    job.finished_at = _now()
    job.eta_s = None
    _remove_original(job)
    _remove_output(job)
    audit.write(db, action="video_job.cancelled", actor_user_id=user.id, target_type="video_job",
                target_id=job.id, request=request, group_id=user.group_id)
    db.commit()
    return job


def retry(db: Session, user: User, job: VideoJob, *, preset: str | None = None,
          target_mb: int | None = None, request=None) -> VideoJob:
    """Aus ``failed`` mit neuer Größe zurück in die Schlange, solange das Original da ist."""
    _require_may_run(db, user, job)
    if job.user_id != user.id:
        raise AppError(404, "NOT_FOUND", "Auftrag nicht gefunden.")
    if job.status != "failed" or job.probe is None:
        raise AppError(409, "VIDEO_JOB_STATE", "Dieser Auftrag lässt sich nicht neu starten.")
    if job.original_deleted_at is not None or not in_path(job).is_file():
        raise AppError(410, "VIDEO_ORIGINAL_GONE",
                       "Das Original ist nicht mehr da. Bitte lade das Video neu hoch.")
    if _open_job(db, user.id) is not None:
        raise AppError(409, "VIDEO_JOB_OPEN",
                       "Es wird schon ein Video von dir umgewandelt. Warte, bis es fertig ist.")
    job.status, job.error_code, job.error, job.attempts = "probed", None, None, 0
    job.finished_at = None
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "VIDEO_JOB_OPEN", "Es wird schon ein Video von dir umgewandelt.") from exc
    try:
        return start(db, user, job, preset=preset, target_mb=target_mb,
                     page_id=job.target_page_id if job.wants_version else None,
                     folder_id=None if job.wants_version else job.target_folder_id,
                     request=request)
    except AppError:
        db.rollback()
        raise


def mark_seen(db: Session, user: User, job: VideoJob) -> None:
    if job.user_id != user.id:
        raise AppError(404, "NOT_FOUND", "Auftrag nicht gefunden.")
    if job.seen_at is None and job.status in FINAL_STATUSES:
        job.seen_at = _now()
        db.commit()


def get_own(db: Session, user: User, job_uuid: str) -> VideoJob:
    """Eigener Auftrag oder 404 — fremde UUIDs sehen aus wie unbekannte."""
    try:
        key = uuid_pkg.UUID(str(job_uuid))
    except ValueError as exc:
        raise AppError(404, "NOT_FOUND", "Auftrag nicht gefunden.") from exc
    job = db.execute(
        select(VideoJob).where(VideoJob.uuid == key, VideoJob.user_id == user.id)
    ).scalar_one_or_none()
    if job is None:
        raise AppError(404, "NOT_FOUND", "Auftrag nicht gefunden.")
    return job


def list_own(db: Session, user: User) -> list[VideoJob]:
    since = _now() - timedelta(days=7)
    return list(db.execute(
        select(VideoJob)
        .where(VideoJob.user_id == user.id,
               (VideoJob.status.in_(OPEN_STATUSES)) | (VideoJob.created_at >= since))
        .order_by(VideoJob.created_at.desc())
        .limit(20)
    ).scalars())


def queue_position(db: Session, job: VideoJob) -> int | None:
    if job.status != "queued" or job.queued_at is None:
        return None
    ahead = db.execute(
        select(func.count()).select_from(VideoJob).where(
            VideoJob.status == "queued", VideoJob.queued_at < job.queued_at
        )
    ).scalar_one()
    return int(ahead) + 1


def disturbed(job: VideoJob) -> bool:
    """Dienst antwortet seit einer Weile nicht (Streifen: „gestört“)."""
    ref = job.progress_at or job.started_at or job.created_at
    if job.status == "uploaded":
        ref = job.created_at
    elif job.status == "fetching":
        if job.progress_at is None:
            ref = job.created_at
    elif job.status != "running":
        return False
    return ref is not None and _now() - ref > DISTURBED_AFTER


def view(db: Session, job: VideoJob, *, with_suggestions: bool = False) -> dict:
    """Zustand für API, MCP und Oberfläche."""
    data = {
        "id": str(job.uuid),
        "status": job.status,
        "source": job.source,
        "origin": job.origin,
        "title": job.title,
        "original_name": job.original_name,
        "original_bytes": job.original_bytes,
        "progress": job.progress,
        "eta_s": job.eta_s,
        "position": queue_position(db, job),
        "disturbed": disturbed(job),
        "preset": job.preset,
        "target_mb": job.target_mb,
        # Größer als das Original: das fertige Video, sonst das gewählte Ziel.
        "above_original": (bool(job.original_bytes and job.result_bytes > job.original_bytes)
                           if job.result_bytes else above_original(job, job.target_mb)),
        "notify_mail": job.notify_mail,
        "is_public": job.is_public,
        "target_folder_id": job.target_folder_id,
        "target_page_id": job.target_page_id if job.wants_version else None,
        "error": {"code": job.error_code, "message": job.error} if job.status == "failed" else None,
        "can_retry": job.status == "failed" and job.original_deleted_at is None and job.probe is not None,
        "result_page_id": job.result_page_id,
        "result_bytes": job.result_bytes,
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "seen": job.seen_at is not None,
    }
    if job.probe:
        data["probe"] = {k: job.probe.get(k) for k in
                         ("duration_s", "width", "height", "video_codec", "audio_codec", "hdr")}
    if with_suggestions and job.status in ("probed", "failed") and job.probe:
        user = db.get(User, job.user_id)
        data["suggestions"] = suggestions(db, user, job)
    return data


# --- Takt ----------------------------------------------------------------------------

def _finish(db: Session, job: VideoJob, size: int | None) -> None:
    """Ergebnis als Seite oder neue Version übernehmen, dann aufräumen und melden."""
    user = db.get(User, job.user_id)
    result = out_path(job)
    if user is None or user.deleted_at is not None:
        _set_failed(db, job, "ACCOUNT_GONE", "Das Konto gibt es nicht mehr.", keep_original=False)
        return
    if not result.is_file() or result.stat().st_size == 0:
        _set_failed(db, job, "OUTPUT_MISSING", MSG_OUTPUT, keep_original=True)
        return
    group_settings.apply_user(db, user)
    limit = int(video.max_upload_bytes(db) * SIZE_TOLERANCE)
    source = _VERSION_SOURCE[job.source]
    try:
        if job.origin == "youtube":
            from . import youtube

            if job.target_page_id is None:
                raise AppError(404, "VIDEO_PAGE_GONE", MSG_PAGE_GONE)
            page = _target_page(db, user, job.target_page_id, "youtube")
            storage.check_quota(
                db, user.id, storage.effective_quota_mb(db, user),
                max(0, result.stat().st_size - (page.storage_bytes or 0)), budget=False,
            )
            youtube.write_offline_version(db, page, job, result, limit_bytes=limit, source=source)
            action = "page.version.uploaded"
        elif job.wants_version:
            if job.target_page_id is None:
                raise AppError(404, "VIDEO_PAGE_GONE", MSG_PAGE_GONE)
            page = _own_video_page(db, user, job.target_page_id)
            storage.check_quota(
                db, user.id, storage.effective_quota_mb(db, user),
                max(0, result.stat().st_size - (page.storage_bytes or 0)), budget=False,
            )
            storage.write_new_version(
                db, page, content=b"", upload_filename=video.ENTRY_NAME, source=source,
                note="Umwandlung", kind=video.KIND, source_path=result, limit_bytes=limit,
            )
            action = "page.version.uploaded"
        else:
            folder_id = job.target_folder_id
            if folder_id is not None:
                try:
                    pages_service.verify_folder(db, folder_id, user.id)
                except AppError:
                    folder_id = None  # Ordner inzwischen weg → oberste Ebene
            created = pages_service.create_page(
                db, user_id=user.id, quota_mb=storage.effective_quota_mb(db, user),
                title=job.title or "Video", content=b"", upload_filename=video.ENTRY_NAME,
                folder_id=folder_id, is_public=job.is_public, source=source, kind=video.KIND,
                source_path=result, limit_bytes=limit,
            )
            page = created.page
            action = "page.created"
    except AppError as exc:
        db.rollback()
        job = db.get(VideoJob, job.id)
        code, message = _app_error(exc)
        _set_failed(db, job, code, MSG_TOO_LARGE if code == "VIDEO_TOO_LARGE" else message,
                    keep_original=True)
        return
    db.flush()
    job.status = "done"
    job.progress = 100
    job.eta_s = None
    job.finished_at = _now()
    if job.started_at is not None:
        from . import usage

        usage.add("video_seconds", int((job.finished_at - job.started_at).total_seconds()),
                  user_id=job.user_id)
    job.result_page_id = page.id
    job.result_bytes = page.storage_bytes
    _remove_original(job)
    audit.write(db, action=action, actor_user_id=user.id, target_type="page", target_id=page.id,
                group_id=user.group_id,
                payload={"kind": page.kind, "via": "video_job", "job": str(job.uuid)})
    audit.write(db, action="video_job.done", actor_user_id=user.id, target_type="video_job",
                target_id=job.id, group_id=user.group_id,
                payload={"page_id": page.id, "bytes": page.storage_bytes,
                         "seconds": int((job.finished_at - (job.started_at or job.finished_at)).total_seconds())})


def _poll_running(db: Session, job: VideoJob) -> None:
    try:
        state = _call("GET", f"/jobs/{job.uuid}")
    except TranscoderUnavailable:
        return
    except TranscoderRejected as exc:
        log.warning("Dienst lehnt Statusabfrage ab (%s): %s", job.uuid, exc.code)
        return
    now = _now()
    if state is None:
        # Dienst neu gestartet: von vorn, höchstens MAX_ATTEMPTS Starts.
        if job.attempts >= MAX_ATTEMPTS:
            _set_failed(db, job, "VIDEO_STUCK", MSG_STUCK, keep_original=True)
        else:
            job.status, job.progress, job.eta_s = "queued", 0, None
        return
    if state.get("state") == "running":
        duration = float(state.get("duration_s") or (job.probe or {}).get("duration_s") or 0)
        done_s = float(state.get("out_time_s") or 0)
        progress = int(min(99, done_s / duration * 100)) if duration > 0 else 0
        speed = state.get("speed") or 0
        eta = int((duration - done_s) / speed) if speed and speed > 0 else None
        if (progress != job.progress or job.progress_at is None
                or now - job.progress_at >= PROGRESS_WRITE_EVERY):
            job.progress, job.eta_s, job.progress_at = progress, eta, now
        return
    if state.get("state") == "done":
        _finish(db, job, state.get("size"))
        _forget(job)
        return
    err = state.get("error") or {}
    code = str(err.get("code") or "ENCODE_FAILED")
    _set_failed(db, job, code, _SERVICE_MESSAGES.get(code, str(err.get("message") or MSG_OUTPUT)),
                keep_original=True)
    _forget(job)


# --- Abruf von YouTube (ADR 0014) ---------------------------------------------------

def _fetch_attempts(job: VideoJob) -> int:
    return int((job.params or {}).get("fetch_attempts") or 0)


def _forget_fetch(job: VideoJob) -> None:
    from . import ytfetch

    try:
        ytfetch.call("DELETE", f"/jobs/{job.uuid}")
    except (ytfetch.Unavailable, ytfetch.Rejected):
        pass


def _fetch_failed(db: Session, job: VideoJob, code: str, message: str) -> None:
    _set_failed(db, job, code, message, keep_original=False)
    _forget_fetch(job)


def _start_fetching(db: Session) -> int:
    """Wartende Abrufe an ytfetch geben (``progress_at`` leer = noch nicht gestartet)."""
    from . import youtube, ytfetch

    started = 0
    for job_id in db.execute(
        select(VideoJob.id).where(VideoJob.status == "fetching", VideoJob.progress_at.is_(None))
        .order_by(VideoJob.created_at.asc(), VideoJob.id.asc()).limit(5)
    ).scalars().all():
        job = db.execute(
            select(VideoJob).where(VideoJob.id == job_id).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if job is None or job.status != "fetching" or job.progress_at is not None:
            db.commit()
            continue
        if not _user_may_convert(db, job):
            _fetch_failed(db, job, "YOUTUBE_OFFLINE_DISABLED", MSG_OFFLINE_OFF)
            db.commit()
            continue
        if _fetch_attempts(job) >= MAX_ATTEMPTS:
            _fetch_failed(db, job, "YOUTUBE_FETCH_STUCK", MSG_FETCH_STUCK)
            db.commit()
            continue
        payload = {
            "job": str(job.uuid), "video_id": job.youtube_id,
            "max_height": youtube.FETCH_HEIGHTS.get(job.preset or "mittel", 720),
            "max_bytes": youtube.max_download_bytes(db),
            "max_seconds": youtube.max_source_seconds(db),
        }
        try:
            ytfetch.call("POST", "/jobs", payload, timeout=ytfetch.INFO_TIMEOUT)
        except ytfetch.Unavailable:
            db.rollback()
            break
        except ytfetch.Rejected as exc:
            if exc.code == "BUSY":
                db.rollback()
                break
            if exc.code != "JOB_RUNNING":  # läuft schon (nach Neustart der App) — weiter abfragen
                _fetch_failed(db, job, exc.code, exc.message)
                db.commit()
                continue
        job.params = {**(job.params or {}), "fetch_attempts": _fetch_attempts(job) + 1}
        job.progress, job.progress_at = 0, _now()
        if _fetch_attempts(job) == 1:
            audit.write(db, action="video_job.fetch_started", actor_user_id=job.user_id,
                        target_type="video_job", target_id=job.id, group_id=job.group_id,
                        payload={"video_id": job.youtube_id})
        db.commit()
        started += 1
    return started


def _poll_fetching(db: Session, job: VideoJob) -> None:
    """Fortschritt des Abrufs; fertig → ``uploaded`` (dann prüft der Takt wie bei Uploads)."""
    from . import ytfetch

    try:
        state = ytfetch.call("GET", f"/jobs/{job.uuid}")
    except ytfetch.Unavailable:
        return
    except ytfetch.Rejected as exc:
        log.warning("ytfetch lehnt Statusabfrage ab (%s): %s", job.uuid, exc.code)
        return
    now = _now()
    if state is None:
        # Dienst neu gestartet: von vorn (``_start_fetching`` zählt die Versuche).
        job.progress, job.progress_at = 0, None
        return
    if state.get("state") == "running":
        total = int(state.get("total_bytes") or 0)
        done = int(state.get("bytes") or 0)
        progress = int(min(99, done / total * 100)) if total > 0 else 0
        if progress != job.progress or now - (job.progress_at or now) >= PROGRESS_WRITE_EVERY:
            job.progress, job.progress_at = progress, now
        return
    if state.get("state") == "done":
        size = int(state.get("size") or 0)
        if not in_path(job).is_file() or size <= 0:
            _fetch_failed(db, job, "INPUT_MISSING", MSG_OUTPUT)
            return
        job.original_bytes = in_path(job).stat().st_size
        job.status, job.progress, job.progress_at, job.eta_s = "uploaded", 0, None, None
        from . import usage

        usage.add("bytes_in", job.original_bytes, user_id=job.user_id)
        audit.write(db, action="video_job.fetched", actor_user_id=job.user_id,
                    target_type="video_job", target_id=job.id, group_id=job.group_id,
                    payload={"bytes": job.original_bytes})
        _forget_fetch(job)
        return
    err = state.get("error") or {}
    _fetch_failed(db, job, str(err.get("code") or "FETCH_FAILED"),
                  str(err.get("message") or "Das Video ließ sich nicht von YouTube holen."))


def _forget(job: VideoJob) -> None:
    try:
        _call("DELETE", f"/jobs/{job.uuid}")
    except (TranscoderUnavailable, TranscoderRejected):
        pass


def _user_may_convert(db: Session, job: VideoJob) -> bool:
    user = db.get(User, job.user_id)
    if user is None or user.deleted_at is not None:
        return False
    if job.origin == "youtube":
        from . import youtube

        return youtube.offline_check(db, user, clip=bool(job.clip_start_s or job.clip_end_s)) is None
    return allowed(db, user)


def _start_queued(db: Session) -> int:
    started = 0
    running = db.execute(
        select(func.count()).select_from(VideoJob).where(VideoJob.status == "running")
    ).scalar_one()
    slots = parallel(db) - int(running)
    while slots > 0:
        job = db.execute(
            select(VideoJob).where(VideoJob.status == "queued")
            .order_by(VideoJob.queued_at.asc(), VideoJob.id.asc())
            .limit(1).with_for_update(skip_locked=True)
        ).scalar_one_or_none()
        if job is None:
            break
        if not _user_may_convert(db, job):
            _set_failed(db, job, "YOUTUBE_OFFLINE_DISABLED" if job.origin == "youtube"
                        else "VIDEO_CONVERT_DISABLED",
                        MSG_OFFLINE_OFF if job.origin == "youtube" else MSG_SWITCHED_OFF,
                        keep_original=False)
            db.commit()
            continue
        if job.wants_version and job.target_page_id is None:
            _set_failed(db, job, "VIDEO_PAGE_GONE", MSG_PAGE_GONE, keep_original=False)
            db.commit()
            continue
        params = dict(job.params or {})
        payload = {
            "job": str(job.uuid), "height": params.get("height", 720),
            "video_kbps": params.get("video_kbps", 1500), "audio_kbps": params.get("audio_kbps", 96),
            "fps_max": params.get("fps_max", FPS_MAX), "threads": threads(db),
            "max_seconds": max_seconds(db),
        }
        if job.origin == "youtube":
            # Ausschnitt: ab ``start_s`` so lang wie der Ausschnitt (ADR 0014).
            clip = float((job.probe or {}).get("duration_s") or 0)
            payload["max_seconds"] = max(1, min(max_seconds(db), int(-(-clip // 1))))
            if job.clip_start_s:
                payload["start_s"] = int(job.clip_start_s)
        try:
            _call("POST", "/jobs", payload)
        except TranscoderUnavailable:
            db.rollback()
            break
        except TranscoderRejected as exc:
            if exc.code == "BUSY":
                db.rollback()
                break
            if exc.code == "JOB_RUNNING":
                pass  # läuft schon (z. B. nach Neustart der App) — weiter abfragen
            else:
                _set_failed(db, job, exc.code, _SERVICE_MESSAGES.get(exc.code, exc.message),
                            keep_original=False)
                db.commit()
                continue
        job.status = "running"
        job.attempts += 1
        job.started_at = job.started_at or _now()
        job.progress_at = _now()
        if job.attempts == 1:
            audit.write(db, action="video_job.started", actor_user_id=job.user_id,
                        target_type="video_job", target_id=job.id, group_id=job.group_id)
        db.commit()
        started += 1
        slots -= 1
    return started


def _housekeeping(db: Session) -> None:
    now = _now()
    stale = db.execute(
        select(VideoJob).where(
            VideoJob.status.in_(("uploaded", "probed")),
            func.coalesce(VideoJob.probed_at, VideoJob.created_at) < now - CHOICE_WAIT,
        )
    ).scalars().all()
    for job in stale:
        job.status, job.finished_at = "cancelled", now
        job.error_code, job.error = "VIDEO_CHOICE_TIMEOUT", "Es wurde keine Größe gewählt."
        _remove_original(job)
    # Abrufe, die ytfetch nie angenommen hat (Dienst lange weg).
    for job in db.execute(
        select(VideoJob).where(
            VideoJob.status == "fetching", VideoJob.progress_at.is_(None),
            VideoJob.created_at < now - CHOICE_WAIT,
        )
    ).scalars().all():
        _set_failed(db, job, "YOUTUBE_FETCH_TIMEOUT", MSG_FETCH_TIMEOUT, keep_original=False)
    for job in db.execute(
        select(VideoJob).where(
            VideoJob.status == "failed", VideoJob.original_deleted_at.is_(None),
            VideoJob.finished_at < now - ORIGINAL_KEEP,
        )
    ).scalars():
        _remove_original(job)
    db.commit()
    # Waisen: Dateien ohne Auftrag, der sie noch braucht (älter als eine
    # Stunde, damit kein Upload im Gange getroffen wird).
    needed = {str(u) for u in db.execute(
        select(VideoJob.uuid).where(
            VideoJob.status.notin_(("done", "cancelled")), VideoJob.original_deleted_at.is_(None)
        )
    ).scalars()}
    running = {str(u) for u in db.execute(
        select(VideoJob.uuid).where(VideoJob.status == "running")
    ).scalars()}
    cutoff = time.time() - 3600
    work = IN_DIR / ".ytfetch"
    if work.is_dir():
        fetching = {str(u) for u in db.execute(
            select(VideoJob.uuid).where(VideoJob.status == "fetching")
        ).scalars()}
        for item in work.iterdir():
            try:
                if item.name not in fetching and item.stat().st_mtime < cutoff:
                    shutil.rmtree(item, ignore_errors=True)
            except OSError:
                continue
    for folder, suffix, keep in ((IN_DIR, ".orig", needed), (OUT_DIR, ".mp4", running)):
        if not folder.is_dir():
            continue
        for item in folder.iterdir():
            if not item.is_file():
                continue
            name = item.name.split(".", 1)[0]
            try:
                if name not in keep and item.stat().st_mtime < cutoff:
                    item.unlink(missing_ok=True)
            except OSError:
                continue


def _send_mails(db: Session) -> None:
    rows = db.execute(
        select(VideoJob).where(
            VideoJob.notify_mail.is_(True), VideoJob.mail_sent_at.is_(None),
            VideoJob.status.in_(("done", "failed")),
            VideoJob.finished_at >= _now() - timedelta(hours=6),
        ).limit(10)
    ).scalars().all()
    for job in rows:
        notify(db, job)


def tick() -> dict:
    """Job-Einstieg (APScheduler, alle 5 s).

    Reihenfolge: laufende Aufträge abfragen und fertige übernehmen, neue
    Uploads prüfen, wartende starten, Mails senden, aufräumen. Höchstens
    ``TICK_MAX_SECONDS`` je Lauf, eine Advisory-Sperre für alle Prozesse.
    """
    result = {"polled": 0, "probed": 0, "started": 0, "fetching": 0}
    if not configured():
        return result
    with SessionLocal() as db:
        busy = db.execute(
            select(VideoJob.id).where(VideoJob.status.in_(OPEN_STATUSES)).limit(1)
        ).first()
        due_mail = db.execute(
            select(VideoJob.id).where(VideoJob.notify_mail.is_(True), VideoJob.mail_sent_at.is_(None),
                                      VideoJob.status.in_(("done", "failed"))).limit(1)
        ).first()
        if busy is None and due_mail is None and not group_settings.any_scope(db, is_enabled):
            return result
    with engine.connect() as lock_conn:
        locked = lock_conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY}
        ).scalar()
        lock_conn.commit()
        if not locked:
            return result
        try:
            deadline = time.monotonic() + TICK_MAX_SECONDS
            with SessionLocal() as db:
                for job_id in db.execute(
                    select(VideoJob.id).where(VideoJob.status == "running").order_by(VideoJob.id)
                ).scalars().all():
                    if time.monotonic() > deadline:
                        break
                    job = db.get(VideoJob, job_id)
                    if job is None or job.status != "running":
                        continue
                    _poll_running(db, job)
                    db.commit()
                    group_settings.apply(db, None)
                    result["polled"] += 1
                # Abrufe von YouTube (ADR 0014): erst abfragen, dann neue
                # starten. Fertige werden ``uploaded`` und gleich unten geprüft.
                for job_id in db.execute(
                    select(VideoJob.id).where(VideoJob.status == "fetching",
                                              VideoJob.progress_at.is_not(None))
                    .order_by(VideoJob.id)
                ).scalars().all():
                    if time.monotonic() > deadline:
                        break
                    job = db.get(VideoJob, job_id)
                    if job is None or job.status != "fetching":
                        continue
                    _poll_fetching(db, job)
                    db.commit()
                    result["polled"] += 1
                result["fetching"] = _start_fetching(db)
                # Nur fertig hochgeladene Originale: ``original_bytes`` (sonst
                # 0) setzt der Upload erst nach dem letzten Byte. Sonst prüfte
                # der Takt eine halbe Datei, hielte sie für kaputt und löschte sie.
                for job_id in db.execute(
                    select(VideoJob.id).where(
                        VideoJob.status == "uploaded", VideoJob.original_bytes > 0
                    ).order_by(VideoJob.id).limit(5)
                ).scalars().all():
                    job = db.get(VideoJob, job_id)
                    if job is not None and job.status == "uploaded" and in_path(job).is_file():
                        probe_job(db, job)
                        result["probed"] += 1
                result["started"] = _start_queued(db)
                _send_mails(db)
                _housekeeping(db)
        finally:
            lock_conn.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY})
            lock_conn.commit()
    if result["started"] or result["probed"] or result["fetching"]:
        log.info("Video-Umwandlung: %s", result)
    return result


def cleanup(db: Session, now: datetime | None = None) -> int:
    """Täglich (run_cleanup): Auftragszeilen im Endstatus nach 30 Tagen löschen.

    Committet nicht — das macht ``run_cleanup`` für alle Tabellen zusammen.
    """
    cutoff = (now or _now()) - timedelta(days=HISTORY_DAYS)
    removed = db.execute(
        sa_delete(VideoJob).where(
            VideoJob.status.in_(FINAL_STATUSES),
            func.coalesce(VideoJob.finished_at, VideoJob.created_at) < cutoff,
        )
    ).rowcount or 0
    return int(removed)


def stats(db: Session) -> dict:
    """Zahlen für den Admin-Bereich."""
    counts = dict(db.execute(
        select(VideoJob.status, func.count()).where(VideoJob.status.in_(OPEN_STATUSES))
        .group_by(VideoJob.status)
    ).all())
    return {
        "running": int(counts.get("running", 0)),
        "waiting": int(counts.get("queued", 0)),
        "open": int(sum(counts.values())),
        "work_mb": originals_bytes(db) // _MB,
    }


# --- Mail --------------------------------------------------------------------------

def _fmt_mb(n: int | None) -> str:
    return f"{(n or 0) / _MB:.1f} MB".replace(".", ",")


def render_mail(db: Session, user: User, job: VideoJob) -> tuple[str, str, str]:
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    share_host = settings_repo.get_scalar(db, "share_host", "") or ""
    ok = job.status == "done"
    if job.origin == "youtube":
        subject = (f"Die Offline-Kopie von „{job.title}“ ist fertig" if ok
                   else f"„{job.title}“ ließ sich nicht offline vorhalten")
    else:
        subject = (f"Dein Video „{job.title}“ ist fertig" if ok
                   else f"Dein Video „{job.title}“ ließ sich nicht umwandeln")
    ctx = {
        "subject": subject,
        "first_name": user.first_name,
        "app_name": app_name,
        "title": job.title,
        "size": _fmt_mb(job.result_bytes),
        "error": job.error or "",
        "can_retry": job.original_deleted_at is None and job.probe is not None,
        "youtube": job.origin == "youtube",
        "keep_hours": int(ORIGINAL_KEEP.total_seconds() // 3600),
        "dashboard_url": f"https://{share_host}/dashboard" if share_host else "/dashboard",
    }
    env = mail._mail_templates.env
    name = "video_ready" if ok else "video_failed"
    html = env.get_template(f"mail/{name}.html").render(**ctx)
    body_text = env.get_template(f"mail/{name}.txt").render(**ctx)
    return subject, html, body_text


def notify(db: Session, job: VideoJob) -> str:
    """Mail „fertig“ bzw. „gescheitert“, wenn gewünscht. Ein Versuch je Auftrag."""
    if not job.notify_mail or job.mail_sent_at is not None or job.status not in ("done", "failed"):
        return "skipped"
    user = db.get(User, job.user_id)
    reason = None
    if user is None or user.deleted_at is not None or not user.is_active or not user.email:
        reason = "no_recipient"
    elif not mail.is_configured(mail.load_settings(db)):
        reason = "no_mail"
    elif group_lock.mode(db, user.group_id) is not None:
        reason = "locked"
    if reason is None:
        subject, html, body_text = render_mail(db, user, job)
        try:
            asyncio.run(mail.send(db, subject=subject, recipients=[user.email], body_html=html,
                                  body_text=body_text, kind="video", group_id=user.group_id))
        except (mail.MailHeld, mail.MailNotConfigured, mail.MailSendFailed) as exc:
            db.rollback()
            job = db.get(VideoJob, job.id)
            reason = type(exc).__name__
    # Kein zweiter Versuch: Die Lehrkraft sieht das Ergebnis ohnehin im Streifen.
    job.mail_sent_at = _now()
    if reason is None:
        audit.write(db, action="video_job.mail_sent", actor_user_id=job.user_id,
                    target_type="video_job", target_id=job.id, group_id=job.group_id)
    else:
        log.info("Mail zu Auftrag %s nicht gesendet: %s", job.uuid, reason)
    db.commit()
    return "sent" if reason is None else "skipped"
