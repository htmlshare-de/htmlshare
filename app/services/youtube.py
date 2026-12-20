"""YouTube-Videos als eigene Seiten (Plan 2026-12-20-youtube-teilen).

Eine Seite der Art ``youtube`` hat in ihrem Versionsordner:

- ``youtube.json`` – Startdatei, Angaben dieser Version (``parse_meta``),
- ``poster.webp`` – Startbild, vom Server bei YouTube geholt,
- ``video.mp4`` – nur bei „Offline vorhalten“ (Etappe 2).

Die Abspielseite unter ``/p/<slug>`` rendert die App selbst
(``routers/public_pages._youtube_player``). Bis zum Klick auf „Abspielen“
lädt sie nichts von YouTube: Startbild, Titel und Kanal hat der Server beim
Anlegen geholt. Erst nach dem Klick (oder mit der im Browser gemerkten
Erlaubnis) lädt der Player von ``youtube-nocookie.com``.

Regeln:

- Gespeichert und weitergegeben wird nur die **Video-ID**, nie eine Adresse.
- In ``youtube.json`` stehen keine Konto-Angaben; die Datei reist in Paketen
  mit und wird beim Import streng geprüft.
- Von einer YouTube-Seite bleibt nur die aktuelle Version (wie bei Videos).
- Kein Datenschutz-Check, kein Renderer-Vorschaubild: Das Startbild ist das
  Cover der Kachel.
"""
from __future__ import annotations

import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.parse import parse_qs, quote, urlsplit

import httpx
from PIL import Image, UnidentifiedImageError
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import Page, User
from . import group_settings, permissions, safe_fetch
from . import settings as settings_repo

log = logging.getLogger(__name__)

KIND = "youtube"
ENTRY_NAME = "youtube.json"
POSTER_NAME = "poster.webp"
OFFLINE_NAME = "video.mp4"
META_VERSION = 1
MODES = ("link", "offline")
# Lizenz laut YouTube: Standard-YouTube-Lizenz oder Creative Commons (BY).
LICENSES = ("youtube", "cc-by")

ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
HOSTS = frozenset({
    "youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be",
})
# Pfade, deren nächstes Segment die ID ist (``/shorts/<id>`` usw.).
_ID_PATHS = ("shorts", "embed", "live", "v", "e")

TITLE_MAX = 200
CHANNEL_MAX = 200
# Längstes erlaubtes Ende eines Ausschnitts: 24 Stunden.
MAX_SECONDS = 24 * 60 * 60
POSTER_MAX_SIZE = (1280, 720)
POSTER_QUALITY = 80
FETCH_TIMEOUT = 10.0
# Startbilder in absteigender Güte; ``maxresdefault`` fehlt bei älteren Videos.
_POSTER_VARIANTS = ("maxresdefault", "sddefault", "hqdefault")
# Größte erlaubte youtube.json (in Paketen) und größtes Startbild.
META_MAX_BYTES = 8 * 1024
POSTER_MAX_BYTES = 1024 * 1024

NOCOOKIE_ORIGIN = "https://www.youtube-nocookie.com"


# --- Schalter und Rechte ------------------------------------------------------

def is_enabled(db: Session) -> bool:
    """Schalter ``youtube_enabled`` (Standard aus, je Gruppe abweichend)."""
    return bool(settings_repo.get_scalar(db, "youtube_enabled", False))


def allowed(db: Session, user: User) -> bool:
    """Darf dieses Konto YouTube-Seiten anlegen? Liest mit der Gruppe des Kontos."""
    with group_settings.scope_user(db, user):
        return is_enabled(db) and permissions.feature_on(db, user, "feature.youtube")


def require_allowed(db: Session, user: User) -> None:
    with group_settings.scope_user(db, user):
        if not is_enabled(db):
            raise AppError(
                403, "YOUTUBE_DISABLED", "YouTube-Videos sind hier nicht eingeschaltet."
            )
    if not allowed(db, user):
        raise AppError(
            403, "PERMISSION_DENIED", "YouTube-Videos sind für dein Konto nicht freigegeben."
        )


# --- Offline-Kopie (Art B, ADR 0014) ------------------------------------------------

RIGHTS_BASES = ("own", "permission", "license")
RIGHTS_LABELS = {
    "own": "mein eigenes Video",
    "permission": "Erlaubnis der Rechteinhaber",
    "license": "freie Lizenz",
}
# Fester Text im Dialog und im Audit-Protokoll (Plan §10.5).
CONFIRM_TEXT = (
    "Ich darf dieses Video so nutzen: Es ist mein eigenes, ich habe die Erlaubnis der "
    "Rechteinhaber, oder es steht unter einer freien Lizenz, die das erlaubt."
)
# Größenwahl → höchste Auflösung, die ytfetch holt (Entscheidung J).
FETCH_HEIGHTS = {"klein": 480, "mittel": 720, "gross": 1080}
LIMITS = {
    "youtube_max_source_minutes": (1, 360),
    "youtube_max_download_mb": (50, 5000),
}
_MB = 1024 * 1024


def _limit(db: Session, key: str) -> int:
    low, high = LIMITS[key]
    try:
        value = int(settings_repo.get_scalar(db, key, settings_repo.DEFAULTS[key]))
    except (TypeError, ValueError):
        value = int(settings_repo.DEFAULTS[key])
    return max(low, min(high, value))


def max_source_seconds(db: Session) -> int:
    return _limit(db, "youtube_max_source_minutes") * 60


def max_download_bytes(db: Session) -> int:
    return _limit(db, "youtube_max_download_mb") * _MB


def offline_enabled(db: Session) -> bool:
    """YouTube **und** Offline-Kopie an (für die gerade gelesene Gruppe)."""
    return is_enabled(db) and bool(settings_repo.get_scalar(db, "youtube_offline_enabled", False))


def transcoder_can_clip() -> bool:
    """Kann der Umwandlungsdienst Ausschnitte (``start_s``, Entscheidung I)?"""
    from . import video_jobs

    health = video_jobs.service_status() if video_jobs.configured() else None
    return "start_s" in ((health or {}).get("features") or [])


def offline_check(db: Session, user: User, *, clip: bool = False) -> tuple[str, str] | None:
    """``None``, wenn das Konto jetzt offline vorhalten darf, sonst ``(code, Meldung)``.

    Die Codes ``YOUTUBE_OFFLINE_DISABLED`` und ``PERMISSION_DENIED`` blendet
    die Oberfläche ganz aus; die übrigen (Dienst fehlt) zeigt sie als Grund.
    """
    from . import video_jobs, ytfetch

    with group_settings.scope_user(db, user):
        if not offline_enabled(db):
            return "YOUTUBE_OFFLINE_DISABLED", "Offline vorhalten ist hier nicht eingeschaltet."
        if not (permissions.feature_on(db, user, "feature.youtube")
                and permissions.feature_on(db, user, "feature.youtube_offline")):
            return "PERMISSION_DENIED", "Offline vorhalten ist für dein Konto nicht freigegeben."
    if not video_jobs.configured():
        return "YOUTUBE_OFFLINE_UNAVAILABLE", "Der Umwandlungsdienst ist nicht eingerichtet."
    state = ytfetch.status()
    if not state["configured"] or not state["reachable"]:
        return "YOUTUBE_OFFLINE_UNAVAILABLE", "Der Abrufdienst für YouTube ist zurzeit nicht erreichbar."
    if not state["compatible"]:
        return "YOUTUBE_OFFLINE_UNAVAILABLE", "Der Abrufdienst passt nicht zu dieser Version."
    if clip and not transcoder_can_clip():
        return ("YOUTUBE_OFFLINE_NO_CLIP",
                "Für einen Ausschnitt braucht der Umwandlungsdienst ein Update. "
                "Ohne Ausschnitt geht es.")
    return None


def offline_allowed(db: Session, user: User) -> bool:
    return offline_check(db, user) is None


def offline_permitted(db: Session, user: User) -> bool:
    """Schalter und Rechte erlauben die Offline-Kopie (ohne die Dienste zu fragen).

    Für das Dashboard: zeigt die Menüpunkte. Ob ytfetch läuft, sagt erst der
    Dialog (``offline_preview``).
    """
    with group_settings.scope_user(db, user):
        return (offline_enabled(db)
                and permissions.feature_on(db, user, "feature.youtube")
                and permissions.feature_on(db, user, "feature.youtube_offline"))


def _offline_error(code: str, message: str) -> AppError:
    status = 403 if code in ("YOUTUBE_OFFLINE_DISABLED", "PERMISSION_DENIED") else 503
    return AppError(status, code, message)


# --- Adressen und Zeiten ----------------------------------------------------------

def _invalid_url() -> AppError:
    return AppError(
        422,
        "YOUTUBE_URL_INVALID",
        "Das ist keine Adresse eines YouTube-Videos. Kopier die Adresse aus der "
        "Adresszeile oder über „Teilen“ bei YouTube.",
        field="url",
    )


def parse_time(raw: str | int | None, *, field: str = "start") -> int | None:
    """Zeitangabe in Sekunden: ``90``, ``1:30``, ``1:02:03``, ``1m30s``, ``2h``.

    Leer → ``None``. Unsinn → 422.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise _invalid_time(field)
    if isinstance(raw, int):
        value = raw
    else:
        text = str(raw).strip().lower()
        if not text:
            return None
        if re.fullmatch(r"\d+", text):
            value = int(text)
        elif re.fullmatch(r"\d+(:\d{1,2}){1,2}", text):
            parts = [int(p) for p in text.split(":")]
            if any(p >= 60 for p in parts[1:]):
                raise _invalid_time(field)
            value = 0
            for p in parts:
                value = value * 60 + p
        else:
            m = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?", text)
            if not m or not any(m.groups()):
                raise _invalid_time(field)
            h, mi, s = (int(g) if g else 0 for g in m.groups())
            value = h * 3600 + mi * 60 + s
    if value < 0 or value > MAX_SECONDS:
        raise _invalid_time(field)
    return value


def _invalid_time(field: str) -> AppError:
    return AppError(
        422, "YOUTUBE_TIME_INVALID", "Die Zeit bitte als Minuten:Sekunden angeben, z. B. 2:30.",
        field=field,
    )


def format_time(seconds: int | None) -> str:
    """``130`` → ``2:10``, ``3725`` → ``1:02:05``."""
    if seconds is None:
        return ""
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def parse_url(raw: str) -> tuple[str, int | None]:
    """Adresse eines YouTube-Videos → ``(video_id, start_s)``.

    Erkennt ``watch?v=``, ``youtu.be/<id>``, ``/shorts/``, ``/embed/``,
    ``/live/``, ``m.``, ``music.`` und ``youtube-nocookie.com``. Eine
    Startzeit steht in ``t=`` oder ``start=``. Wiedergabelisten ohne
    einzelnes Video lehnt die Funktion ab.
    """
    text = (raw or "").strip()
    if not text or len(text) > 2000:
        raise _invalid_url()
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise _invalid_url() from exc
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme not in ("http", "https") or host not in HOSTS:
        raise _invalid_url()
    query = parse_qs(parts.query)
    segments = [s for s in parts.path.split("/") if s]
    video_id: str | None = None
    if host == "youtu.be":
        video_id = segments[0] if segments else None
    elif segments[:1] == ["watch"] or not segments:
        video_id = (query.get("v") or [None])[0]
    elif len(segments) >= 2 and segments[0] in _ID_PATHS:
        video_id = segments[1]
    if not video_id or not ID_RE.fullmatch(video_id):
        raise _invalid_url()
    start_raw = (query.get("t") or query.get("start") or [None])[0]
    try:
        start = parse_time(start_raw) if start_raw else None
    except AppError:
        start = None
    return video_id, (start or None)


def check_clip(start: int | None, end: int | None, duration: int | None = None) -> None:
    if start is not None and end is not None and end <= start:
        raise AppError(
            422, "YOUTUBE_CLIP_INVALID", "Das Ende muss nach dem Start liegen.", field="end"
        )
    if duration:
        if start is not None and start >= duration:
            raise AppError(
                422, "YOUTUBE_CLIP_INVALID",
                f"Das Video ist nur {format_time(duration)} lang.", field="start",
            )
        if end is not None and end > duration:
            raise AppError(
                422, "YOUTUBE_CLIP_INVALID",
                f"Das Video ist nur {format_time(duration)} lang.", field="end",
            )


def watch_url(video_id: str, start: int | None = None) -> str:
    """Adresse zum Öffnen bei YouTube (Link „Auf YouTube öffnen“)."""
    url = f"https://www.youtube.com/watch?v={video_id}"
    return f"{url}&t={start}s" if start else url


def embed_src(meta: dict) -> str:
    """Adresse des Players von youtube-nocookie.com (erst nach dem Klick geladen)."""
    params = ["rel=0", "playsinline=1", "autoplay=1"]
    if meta.get("start_s"):
        params.append(f"start={int(meta['start_s'])}")
    if meta.get("end_s"):
        params.append(f"end={int(meta['end_s'])}")
    return f"{NOCOOKIE_ORIGIN}/embed/{meta['video_id']}?" + "&".join(params)


# --- youtube.json -------------------------------------------------------------------

def _meta_invalid(reason: str) -> AppError:
    return AppError(422, "YOUTUBE_META_INVALID", f"Die YouTube-Angaben sind ungültig: {reason}")


def _clean(value, limit: int) -> str:
    if not isinstance(value, str):
        return ""
    text = " ".join(value.split())
    return text[:limit]


def parse_meta(raw: bytes | str | dict) -> dict:
    """``youtube.json`` streng prüfen und in die gespeicherte Form bringen.

    Unbekannte Felder fallen weg. Wirft 422 ``YOUTUBE_META_INVALID``.
    """
    if isinstance(raw, dict):
        data = raw
    else:
        if isinstance(raw, bytes):
            if len(raw) > META_MAX_BYTES:
                raise _meta_invalid("zu groß")
            try:
                raw = raw.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise _meta_invalid("keine UTF-8-Datei") from exc
        try:
            data = json.loads(raw)
        except ValueError as exc:
            raise _meta_invalid("kein JSON") from exc
    if not isinstance(data, dict):
        raise _meta_invalid("kein Objekt")
    if data.get("v") != META_VERSION:
        raise _meta_invalid("unbekannte Fassung")
    video_id = data.get("video_id")
    if not isinstance(video_id, str) or not ID_RE.fullmatch(video_id):
        raise _meta_invalid("Video-ID")

    def _seconds(key: str) -> int | None:
        value = data.get(key)
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= MAX_SECONDS:
            raise _meta_invalid(key)
        return value

    start, end, duration = _seconds("start_s"), _seconds("end_s"), _seconds("duration_s")
    if start is not None and end is not None and end <= start:
        raise _meta_invalid("Ausschnitt")
    mode = data.get("mode", "link")
    if mode not in MODES:
        raise _meta_invalid("Art")
    license_ = data.get("license", "youtube")
    if license_ not in LICENSES:
        raise _meta_invalid("Lizenz")
    fetched_at = data.get("fetched_at")
    if fetched_at is not None:
        if not isinstance(fetched_at, str):
            raise _meta_invalid("Zeitpunkt")
        try:
            datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        except ValueError as exc:
            raise _meta_invalid("Zeitpunkt") from exc
    return {
        "v": META_VERSION,
        "video_id": video_id,
        "start_s": start or None,
        "end_s": end,
        "title": _clean(data.get("title"), TITLE_MAX),
        "channel": _clean(data.get("channel"), CHANNEL_MAX),
        "duration_s": duration,
        "license": license_,
        "mode": mode,
        "fetched_at": fetched_at,
    }


def dump_meta(meta: dict) -> bytes:
    return json.dumps(parse_meta(meta), ensure_ascii=False, indent=2).encode("utf-8")


def meta_from_zip(buffer: bytes) -> dict:
    """``youtube.json`` aus dem ZIP einer neuen Version (``storage.write_new_version``)."""
    try:
        with zipfile.ZipFile(io.BytesIO(buffer)) as zf:
            names = set(zf.namelist())
            if ENTRY_NAME not in names:
                raise _meta_invalid("youtube.json fehlt")
            extra = names - {ENTRY_NAME, POSTER_NAME, OFFLINE_NAME}
            if extra:
                raise _meta_invalid("unerwartete Dateien")
            info = zf.getinfo(ENTRY_NAME)
            if info.file_size > META_MAX_BYTES:
                raise _meta_invalid("zu groß")
            return parse_meta(zf.read(ENTRY_NAME))
    except zipfile.BadZipFile as exc:
        raise _meta_invalid("kaputtes Paket") from exc


def build_version_zip(meta: dict, poster: bytes | None) -> bytes:
    """ZIP mit ``youtube.json`` und ``poster.webp`` für ``storage.write_new_version``."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr(ENTRY_NAME, dump_meta(meta))
        if poster:
            zf.writestr(POSTER_NAME, poster)
    return buf.getvalue()


def meta_of(db: Session, page: Page) -> dict | None:
    """Angaben der aktiven Version (aus ``page_versions.youtube``)."""
    from ..models import PageVersion
    from sqlalchemy import select

    if page.kind != KIND:
        return None
    return db.execute(
        select(PageVersion.youtube).where(
            PageVersion.page_id == page.id, PageVersion.version == page.active_version
        )
    ).scalar_one_or_none()


# --- Abruf bei YouTube (nur der Server) ---------------------------------------------

@dataclass
class VideoInfo:
    title: str
    channel: str
    poster: bytes | None


def _not_found() -> AppError:
    return AppError(
        422,
        "YOUTUBE_NOT_FOUND",
        "Dieses Video gibt es nicht, es ist privat oder darf nicht eingebettet werden.",
        field="url",
    )


def _unreachable() -> AppError:
    return AppError(
        502, "YOUTUBE_UNREACHABLE",
        "YouTube ist gerade nicht erreichbar. Bitte versuch es gleich noch einmal.",
    )


def to_poster(data: bytes) -> bytes:
    """Startbild in WebP, höchstens 1280 × 720. Wirft ``ValueError``."""
    if not data or len(data) > POSTER_MAX_BYTES:
        raise ValueError("Bild fehlt oder ist zu groß")
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 4096 * 4096:
                raise ValueError("Bild zu groß")
            rgb = image.convert("RGB")
            rgb.thumbnail(POSTER_MAX_SIZE, Image.Resampling.LANCZOS)
            out = io.BytesIO()
            rgb.save(out, "WEBP", quality=POSTER_QUALITY, method=4)
            return out.getvalue()
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("kein Bild") from exc


def _fetch_poster(video_id: str) -> bytes | None:
    for variant in _POSTER_VARIANTS:
        try:
            resp = safe_fetch.get(
                f"https://i.ytimg.com/vi/{video_id}/{variant}.jpg", timeout=FETCH_TIMEOUT
            )
        except (safe_fetch.UnsafeTarget, httpx.HTTPError):
            continue
        if resp.status_code != 200:
            continue
        try:
            return to_poster(resp.content)
        except ValueError:
            continue
    return None


def fetch_info(video_id: str, *, with_poster: bool = True) -> VideoInfo:
    """Titel und Kanal über oEmbed, dazu das Startbild.

    Nur der Server ruft ab; YouTube sieht die Adresse des Servers, keine
    Daten von Schüler:innen. oEmbed antwortet nur für öffentliche,
    einbettbare Videos — sonst 401/403/404 → ``YOUTUBE_NOT_FOUND``.
    """
    if not ID_RE.fullmatch(video_id or ""):
        raise _invalid_url()
    target = quote(watch_url(video_id), safe="")
    try:
        resp = safe_fetch.get(
            f"https://www.youtube.com/oembed?url={target}&format=json", timeout=FETCH_TIMEOUT
        )
    except (safe_fetch.UnsafeTarget, httpx.HTTPError) as exc:
        log.info("oEmbed für %s nicht erreichbar: %s", video_id, exc)
        raise _unreachable() from exc
    if resp.status_code in (400, 401, 403, 404):
        raise _not_found()
    if resp.status_code != 200:
        raise _unreachable()
    try:
        data = resp.json()
    except ValueError as exc:
        raise _unreachable() from exc
    if not isinstance(data, dict):
        raise _unreachable()
    return VideoInfo(
        title=_clean(data.get("title"), TITLE_MAX),
        channel=_clean(data.get("author_name"), CHANNEL_MAX),
        poster=_fetch_poster(video_id) if with_poster else None,
    )


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


# --- Anlegen und ändern ---------------------------------------------------------------

def _clip(start, end) -> tuple[int | None, int | None]:
    start_s = parse_time(start, field="start")
    end_s = parse_time(end, field="end")
    check_clip(start_s, end_s)
    return (start_s or None), end_s


def preview(url: str, *, db: Session | None = None, user: User | None = None) -> dict:
    """Für den Dialog: ID, Startzeit aus der Adresse, Titel und Kanal (ohne Bild).

    Mit ``db`` und ``user`` dazu ``offline``: ob das Konto offline vorhalten
    darf, und wenn ja Länge, Lizenz und Auflösungen (eine Frage an ytfetch).
    """
    video_id, start = parse_url(url)
    info = fetch_info(video_id, with_poster=False)
    result = {
        "video_id": video_id,
        "start_s": start,
        "title": info.title,
        "channel": info.channel,
    }
    if db is not None and user is not None:
        result["offline"] = offline_preview(db, user, video_id)
    return result


def offline_preview(db: Session, user: User, video_id: str) -> dict | None:
    """Angaben für den Teil „Offline vorhalten“ im Dialog; ``None`` blendet ihn aus."""
    from . import ytfetch

    problem = offline_check(db, user)
    if problem is not None:
        code, message = problem
        if code in ("YOUTUBE_OFFLINE_DISABLED", "PERMISSION_DENIED"):
            return None
        return {"allowed": False, "reason": message}
    try:
        data = ytfetch.info(video_id)
    except ytfetch.Unavailable:
        return {"allowed": False, "reason": "Der Abrufdienst für YouTube ist zurzeit nicht erreichbar."}
    except ytfetch.Rejected as exc:
        return {"allowed": False, "reason": exc.message, "code": exc.code}
    from . import video_jobs

    duration = data.get("duration_s")
    too_long = bool(duration and duration > max_source_seconds(db))
    # Gespeichert wird höchstens so viel, wie die Umwandlung annimmt; länger
    # geht nur als Ausschnitt, und den muss der Transcoder schneiden können.
    max_clip = video_jobs.max_seconds(db)
    clip_ok = transcoder_can_clip()
    no_clip = bool(duration and duration > max_clip and not clip_ok)
    return {
        "allowed": (not too_long and not no_clip and not data.get("is_live")
                    and bool(data.get("heights"))),
        "reason": (f"Das Video ist länger als {max_source_seconds(db) // 60} Minuten." if too_long
                   else f"Das Video ist länger als {max_clip // 60} Minuten." if no_clip
                   else "Live-Übertragungen lassen sich nicht offline vorhalten." if data.get("is_live")
                   else None if data.get("heights")
                   else "YouTube bietet dieses Video nicht in einem passenden Format an."),
        "duration_s": duration,
        "max_clip_s": max_clip,
        "license": data.get("license") or "youtube",
        "heights": data.get("heights") or [],
        "clip_ok": clip_ok,
        "confirm_text": CONFIRM_TEXT,
    }


def create(
    db: Session,
    user: User,
    *,
    url: str,
    title: str | None = None,
    start=None,
    end=None,
    folder_id: int | None = None,
    is_public: bool = False,
    source: str = "upload",
):
    """Neue YouTube-Seite (Art „verweisen“). Der Caller schreibt Audit und commitet.

    ``start`` fehlt → Startzeit aus der Adresse (``t=``). Liefert
    ``pages.CreatedPage``.
    """
    from . import pages as pages_service
    from . import storage

    require_allowed(db, user)
    video_id, url_start = parse_url(url)
    start_s, end_s = _clip(start if start not in (None, "") else url_start, end)
    info = fetch_info(video_id)
    meta = parse_meta({
        "v": META_VERSION, "video_id": video_id, "start_s": start_s, "end_s": end_s,
        "title": info.title, "channel": info.channel, "license": "youtube",
        "mode": "link", "fetched_at": now_iso(),
    })
    page_title = " ".join((title or "").split())[:TITLE_MAX] or info.title or "YouTube-Video"
    created = pages_service.create_page(
        db,
        user_id=user.id,
        quota_mb=storage.effective_quota_mb(db, user),
        title=page_title,
        content=build_version_zip(meta, info.poster),
        upload_filename="youtube.zip",
        folder_id=folder_id,
        is_public=is_public,
        source=source,
        kind=KIND,
    )
    set_cover(created.page, info.poster is not None)
    return created


def update_clip(db: Session, user: User, page: Page, *, start=None, end=None, source: str = "upload"):
    """Neue Version mit anderem Ausschnitt; Startbild und Art bleiben.

    Liefert ``storage.WrittenVersion``. Der Caller schreibt Audit und commitet.
    """
    from . import storage

    if page.kind != KIND:
        raise AppError(409, "KIND_MISMATCH", "Diese Seite ist kein YouTube-Video.")
    require_allowed(db, user)
    current = meta_of(db, page)
    if current is None:
        raise AppError(409, "YOUTUBE_META_INVALID", "Die YouTube-Angaben dieser Seite fehlen.")
    start_s, end_s = _clip(start, end)
    check_clip(start_s, end_s, current.get("duration_s"))
    if current.get("mode") == "offline":
        # Ein neuer Ausschnitt braucht eine neue Offline-Kopie.
        raise AppError(
            409, "YOUTUBE_OFFLINE_CLIP",
            "Lösch erst die Offline-Kopie; danach lässt sich der Ausschnitt ändern.",
        )
    if open_job_for(db, page) is not None:
        raise AppError(
            409, "YOUTUBE_OFFLINE_RUNNING",
            "Für dieses Video läuft gerade eine Offline-Kopie. Warte, bis sie fertig ist.",
        )
    vdir = storage.active_version_dir(page)
    poster_path = vdir / POSTER_NAME
    poster = poster_path.read_bytes() if poster_path.is_file() else None
    meta = parse_meta({**current, "start_s": start_s, "end_s": end_s})
    storage.check_quota(db, user.id, storage.effective_quota_mb(db, user), 0)
    written = storage.write_new_version(
        db, page, content=build_version_zip(meta, poster), upload_filename="youtube.zip",
        source=source, note="Ausschnitt", kind=KIND,
    )
    set_cover(page, poster is not None)
    return written


def set_cover(page: Page, has_poster: bool) -> None:
    """Das Startbild der aktiven Version ist das Cover der Kachel.

    Ein eigenes Cover der Lehrkraft (``_cover.*``) bleibt stehen.
    """
    own = page.cover_filename and not page.cover_filename.endswith(f"/{POSTER_NAME}")
    if own:
        return
    page.cover_filename = f"v{page.active_version}/{POSTER_NAME}" if has_poster else None


# --- Offline-Kopie: Auftrag, Ergebnis, Löschen ---------------------------------------

def open_job_for(db: Session, page: Page):
    """Offener Auftrag, der für diese Seite eine Offline-Kopie macht."""
    from sqlalchemy import select

    from ..models import VideoJob
    from . import video_jobs

    return db.execute(
        select(VideoJob).where(
            VideoJob.origin == "youtube", VideoJob.target_page_id == page.id,
            VideoJob.status.in_(video_jobs.OPEN_STATUSES),
        ).limit(1)
    ).scalar_one_or_none()


def start_offline(
    db: Session,
    user: User,
    page: Page,
    *,
    preset: str,
    rights_basis: str,
    confirm: bool,
    notify_mail: bool = False,
    source: str = "web",
    request=None,
):
    """Offline-Kopie beauftragen: ``VideoJob(origin='youtube', status='fetching')``.

    Prüft Bestätigung, Grundlage, Schalter, Dienste, Länge, Platz und den
    einen offenen Auftrag je Konto (Entscheidung E). Schreibt das Audit
    ``youtube.offline_confirmed`` und commitet.
    """
    import uuid as uuid_pkg

    from sqlalchemy.exc import IntegrityError

    from ..models import VideoJob
    from . import audit, throttle, video_jobs, ytfetch

    if page.kind != KIND:
        raise AppError(409, "KIND_MISMATCH", "Diese Seite ist kein YouTube-Video.")
    require_allowed(db, user)
    current = meta_of(db, page)
    if current is None:
        raise AppError(409, "YOUTUBE_META_INVALID", "Die YouTube-Angaben dieser Seite fehlen.")
    if current.get("mode") == "offline":
        raise AppError(409, "YOUTUBE_ALREADY_OFFLINE", "Dieses Video ist schon offline vorgehalten.")
    if not confirm:
        raise AppError(422, "YOUTUBE_CONFIRM_REQUIRED",
                       "Bitte bestätige, dass du das Video so nutzen darfst.", field="confirm")
    if rights_basis not in RIGHTS_BASES:
        raise AppError(422, "YOUTUBE_RIGHTS_INVALID", "Bitte wähle, worauf du dich stützt.",
                       field="rights_basis")
    if preset not in FETCH_HEIGHTS:
        raise AppError(422, "VIDEO_PRESET_INVALID", "Unbekannte Größe.", field="preset")
    start_s, end_s = current.get("start_s"), current.get("end_s")
    problem = offline_check(db, user, clip=bool(start_s or end_s))
    if problem is not None:
        raise _offline_error(*problem)
    if video_jobs._open_job(db, user.id) is not None:
        raise AppError(409, "VIDEO_JOB_OPEN",
                       "Es läuft schon ein Video-Auftrag von dir. Warte, bis er fertig ist.")
    try:
        info = ytfetch.info(current["video_id"])
    except ytfetch.Unavailable as exc:
        raise AppError(503, "YOUTUBE_OFFLINE_UNAVAILABLE",
                       "Der Abrufdienst für YouTube ist zurzeit nicht erreichbar.") from exc
    except ytfetch.Rejected as exc:
        raise AppError(422, exc.code, exc.message) from exc
    if info.get("is_live"):
        raise AppError(422, "VIDEO_LIVE", "Live-Übertragungen lassen sich nicht offline vorhalten.")
    if not info.get("heights"):
        raise AppError(422, "NO_H264", "YouTube bietet dieses Video nicht in einem passenden Format an.")
    duration = info.get("duration_s")
    if duration and duration > max_source_seconds(db):
        raise AppError(422, "YOUTUBE_TOO_LONG",
                       f"Das Video ist länger als {max_source_seconds(db) // 60} Minuten.")
    check_clip(start_s, end_s, duration)
    if duration:
        clip_len = (min(end_s, duration) if end_s else duration) - (start_s or 0)
        if clip_len > video_jobs.max_seconds(db):
            raise AppError(
                422, "VIDEO_TOO_LONG",
                f"Der Ausschnitt ist länger als {video_jobs.max_seconds(db) // 60} Minuten. "
                "Wähle einen kürzeren Ausschnitt.",
            )
    expected = max_download_bytes(db)
    video_jobs.IN_DIR.mkdir(parents=True, exist_ok=True)
    if video_jobs.disk_free_bytes() < expected + video_jobs.DISK_RESERVE_BYTES:
        raise AppError(503, "VIDEO_NO_DISK", "Auf dem Server ist zurzeit zu wenig Platz. Bitte später.")
    if video_jobs.originals_bytes(db) + expected > video_jobs.work_max_bytes(db):
        raise AppError(503, "VIDEO_WORK_FULL",
                       "Zurzeit werden zu viele Videos umgewandelt. Bitte versuche es später.")
    throttle.hit_budget(db, "budget_uploads", user)

    job = VideoJob(
        uuid=uuid_pkg.uuid4(), user_id=user.id, group_id=user.group_id, source=source,
        origin="youtube", status="fetching", youtube_id=current["video_id"],
        clip_start_s=start_s, clip_end_s=end_s, rights_basis=rights_basis, preset=preset,
        target_page_id=page.id, wants_version=True, title=(page.title or "YouTube-Video")[:200],
        is_public=True, original_name=f"youtube-{current['video_id']}.mp4",
        notify_mail=notify_mail,
        # Merkt sich, was ytfetch über das Video wusste; ``start`` behält es.
        params={"license": info.get("license") or "youtube", "source_duration_s": duration},
    )
    db.add(job)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise AppError(409, "VIDEO_JOB_OPEN",
                       "Es läuft schon ein Video-Auftrag von dir. Warte, bis er fertig ist.") from exc
    audit.write(
        db, action="youtube.offline_confirmed", actor_user_id=user.id, target_type="page",
        target_id=page.id, request=request, group_id=user.group_id,
        payload={"video_id": current["video_id"], "rights_basis": rights_basis,
                 "license": info.get("license") or "youtube", "job": str(job.uuid),
                 "confirm_text": CONFIRM_TEXT},
    )
    db.commit()
    return job


def write_offline_version(db: Session, page: Page, job, result_path, *, limit_bytes: int,
                          source: str = "upload"):
    """Fertige Umwandlung als neue Version: ``video.mp4`` + ``youtube.json`` + Startbild.

    Ausschnitt und Lizenz kommen aus dem Auftrag, damit Datei und Angaben
    zusammenpassen. Der Caller schreibt Audit und commitet.
    """
    from . import storage

    current = meta_of(db, page)
    if current is None:
        raise AppError(409, "YOUTUBE_META_INVALID", "Die YouTube-Angaben dieser Seite fehlen.")
    params = job.params or {}
    vdir = storage.active_version_dir(page)
    poster_path = vdir / POSTER_NAME
    poster = poster_path.read_bytes() if poster_path.is_file() else None
    duration = params.get("source_duration_s") or current.get("duration_s")
    meta = parse_meta({
        **current, "mode": "offline", "start_s": job.clip_start_s, "end_s": job.clip_end_s,
        "license": params.get("license") if params.get("license") in LICENSES else "youtube",
        "duration_s": int(duration) if duration else None,
    })
    written = storage.write_new_version(
        db, page, content=build_version_zip(meta, poster), upload_filename="youtube.zip",
        source=source, note="Offline-Kopie", kind=KIND, source_path=result_path,
        limit_bytes=limit_bytes,
    )
    set_cover(page, poster is not None)
    return written


def remove_offline(db: Session, user: User, page: Page, *, source: str = "upload"):
    """Offline-Kopie löschen: neue Version „verweist“, ohne ``video.mp4``.

    Liefert ``storage.WrittenVersion``. Der Caller schreibt Audit und commitet.
    """
    from . import storage

    if page.kind != KIND:
        raise AppError(409, "KIND_MISMATCH", "Diese Seite ist kein YouTube-Video.")
    require_allowed(db, user)
    current = meta_of(db, page)
    if current is None:
        raise AppError(409, "YOUTUBE_META_INVALID", "Die YouTube-Angaben dieser Seite fehlen.")
    if current.get("mode") != "offline":
        raise AppError(409, "YOUTUBE_NOT_OFFLINE", "Dieses Video ist nicht offline vorgehalten.")
    vdir = storage.active_version_dir(page)
    poster_path = vdir / POSTER_NAME
    poster = poster_path.read_bytes() if poster_path.is_file() else None
    meta = parse_meta({**current, "mode": "link"})
    written = storage.write_new_version(
        db, page, content=build_version_zip(meta, poster), upload_filename="youtube.zip",
        source=source, note="Offline-Kopie gelöscht", kind=KIND,
    )
    set_cover(page, poster is not None)
    return written
