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


def preview(url: str) -> dict:
    """Für den Dialog: ID, Startzeit aus der Adresse, Titel und Kanal (ohne Bild)."""
    video_id, start = parse_url(url)
    info = fetch_info(video_id, with_poster=False)
    return {
        "video_id": video_id,
        "start_s": start,
        "title": info.title,
        "channel": info.channel,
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
        # Etappe 2: Ein neuer Ausschnitt braucht eine neue Offline-Kopie.
        raise AppError(
            409, "YOUTUBE_OFFLINE_CLIP",
            "Lösch erst die Offline-Kopie; danach lässt sich der Ausschnitt ändern.",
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
