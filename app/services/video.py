"""Videos als eigene Seiten.

Ein Video ist eine Seite der Art ``video``: Die Startdatei heißt immer
``video.mp4`` und wird unter der Freigabe-Adresse ``/p/<slug>`` wie jede
andere Datei ausgeliefert (``FileResponse``, Teilabrufe inklusive). In eine
HTML-Seite kommt es über ``<video src="https://<pages_host>/p/<slug>">``.

Regeln:
- nur ``.mp4``, eigene Größengrenze ``video_max_upload_mb`` (1–100 MB);
- der Dateikopf muss ein MP4 sein — was im Video steckt, wird nicht geprüft;
- von einem Video bleibt nur die aktuelle Version liegen (``storage``);
- kein Datenschutz-Check, kein Vorschaubild.

Einbetten geht nur aus einer öffentlichen Freigabe ohne Passwort: Der
Browser schickt beim Laden eines ``<video>`` kein Entsperr-Cookie mit.
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import Page, PageShare
from . import settings as settings_repo
from . import visibility

KIND = "video"
VIDEO_EXT = {".mp4"}
# So heißt die Datei im Versionsordner — unabhängig vom Namen beim Upload.
ENTRY_NAME = "video.mp4"
# Obergrenze der Einstellung ``video_max_upload_mb`` (bis v0.39: 50;
# seit der Video-Umwandlung, ADR 0013).
MAX_UPLOAD_MB_LIMIT = 100


def is_enabled(db: Session) -> bool:
    """Schalter ``video_enabled`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "video_enabled", False))


def max_upload_bytes(db: Session) -> int:
    mb = int(settings_repo.get_scalar(db, "video_max_upload_mb", 20) or 20)
    return max(1, min(mb, MAX_UPLOAD_MB_LIMIT)) * 1024 * 1024


def is_video_name(filename: str | None) -> bool:
    return Path((filename or "").strip()).suffix.lower() in VIDEO_EXT


def looks_like_mp4(content: bytes) -> bool:
    """ISO-Medienformat: Die erste Box ist ``ftyp`` (Bytes 4–8)."""
    return len(content) >= 12 and content[4:8] == b"ftyp"


def invalid(reason: str) -> AppError:
    return AppError(422, "VIDEO_INVALID", f"Das ist kein gültiges Video: {reason}", field="file")


def too_large(limit_bytes: int) -> AppError:
    return AppError(
        413,
        "VIDEO_TOO_LARGE",
        f"Das Video ist größer als {limit_bytes // (1024 * 1024)} MB. "
        "Bitte vorher verkleinern.",
        field="file",
    )


def embed_info(
    db: Session, pages: list[Page], kinds: tuple[str, ...] = (KIND,)
) -> dict[int, tuple[str | None, str]]:
    """Je Video-Seite ``(embed_url, embed_state)``.

    ``kinds``: welche Seitenarten zählen. Vorgabe nur Videos (``<video src>``);
    das Dashboard nimmt YouTube-Seiten dazu, deren Adresse in ein ``<iframe>``
    gehört (services/youtube.py).

    ``ok``: es gibt eine öffentliche, nicht abgelaufene, nicht gesperrte
    Freigabe ohne Passwort — die älteste liefert die Adresse. ``password``:
    öffentlich, aber nur mit Passwort. ``private``: sonst.
    """
    ids = [p.id for p in pages if p.kind in kinds]
    if not ids:
        return {}
    pages_host = settings_repo.get_scalar(db, "pages_host", "") or ""
    rows = db.execute(
        select(PageShare)
        .where(
            PageShare.page_id.in_(ids),
            PageShare.deleted_at.is_(None),
            PageShare.is_public.is_(True),
            PageShare.blocked_at.is_(None),
        )
        .order_by(PageShare.page_id.asc(), PageShare.created_at.asc(), PageShare.id.asc())
    ).scalars().all()
    out: dict[int, tuple[str | None, str]] = {pid: (None, "private") for pid in ids}
    for share in rows:
        if visibility.is_expired(share):
            continue
        url, state = out[share.page_id]
        if state == "ok":
            continue
        if share.password_hash:
            out[share.page_id] = (None, "password")
            continue
        slug = share.custom_slug or share.slug
        out[share.page_id] = (f"https://{pages_host}/p/{slug}" if pages_host else None, "ok")
    return out
