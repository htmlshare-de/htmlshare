"""Einmal-Adressen zum Ablegen eines Videos.

Ein Video ist eine Binärdatei; über ein MCP-Werkzeug kann ein Modell es
nicht übergeben. Das Werkzeug ``video_upload_link`` liefert deshalb eine
kurzlebige Adresse ``/vu/<token>``. Wer sie hat, kann genau ein Video ins
Konto legen — sonst nichts lesen oder ändern.

Ist für das Konto die Video-Umwandlung an (ADR 0013), nimmt die Adresse auch
``.mov`` und ``.m4v`` an und legt statt der Seite einen Auftrag an, der sich
gleich einreiht (Größe aus der Adresse, sonst „Mittel“). Danach zeigt
``/vu/<token>/status`` bis zu einem Tag lang den Stand dieses einen Auftrags.

- Token: 32 zufällige Bytes; gespeichert wird nur der SHA-256.
- 15 Minuten gültig, nach einem erfolgreichen Upload verbraucht. Ein
  gescheiterter Versuch (zu groß, kein MP4) verbraucht ihn nicht.
- Höchstens zehn offene Links je Konto.
- Beim Einlösen gelten Schalter, Recht, Notschalter, Kontingent und Budget
  des Kontos — so, als lüde die Person selbst hoch.

Commit und HTTP macht der Aufrufer (``mcp_tools`` bzw. ``routers/video_upload``).
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from fastapi import Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import Folder, Page, User, VideoUploadLink
from . import audit, group_lock, permissions, storage, throttle
from . import group_settings
from . import pages as pages_service
from . import settings as settings_repo
from . import video

TTL = timedelta(minutes=15)
MAX_OPEN = 10
# Verbrauchte und abgelaufene Zeilen bleiben einen Tag fürs Nachvollziehen.
KEEP = timedelta(days=1)
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{40,64}$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def upload_url(db: Session, token: str) -> str | None:
    host = settings_repo.get_scalar(db, "share_host", "") or ""
    return f"https://{host}/vu/{token}" if host else None


def open_count(db: Session, user_id: int, now: datetime | None = None) -> int:
    now = now or _now()
    return int(
        db.execute(
            select(func.count(VideoUploadLink.id)).where(
                VideoUploadLink.user_id == user_id,
                VideoUploadLink.used_at.is_(None),
                VideoUploadLink.expires_at > now,
            )
        ).scalar_one()
    )


def create(
    db: Session,
    user: User,
    *,
    title: str,
    folder_id: int | None,
    is_public: bool,
    api_token_id: int | None = None,
    preset: str | None = None,
    target_mb: int | None = None,
    notify_mail: bool = False,
    now: datetime | None = None,
) -> tuple[VideoUploadLink, str]:
    """Neue Einmal-Adresse. Liefert Zeile und Token (nur hier im Klartext).

    ``preset``/``target_mb``/``notify_mail`` gelten nur, wenn das Video
    umgewandelt wird.
    """
    now = now or _now()
    pages_service.verify_folder(db, folder_id, user.id)
    if open_count(db, user.id, now) >= MAX_OPEN:
        raise AppError(
            429,
            "UPLOAD_LINKS_LIMIT",
            f"Es sind schon {MAX_OPEN} Hochlade-Adressen offen. Sie laufen nach "
            "15 Minuten ab; bitte eine davon benutzen oder warten.",
        )
    token = secrets.token_urlsafe(32)
    row = VideoUploadLink(
        user_id=user.id,
        token_hash=_hash(token),
        title=title.strip(),
        folder_id=folder_id,
        is_public=bool(is_public),
        expires_at=now + TTL,
        api_token_id=api_token_id,
        preset=preset,
        target_mb=target_mb,
        notify_mail=bool(notify_mail),
    )
    db.add(row)
    db.flush()
    return row, token


def find(
    db: Session, token: str, *, lock: bool = False, now: datetime | None = None
) -> tuple[VideoUploadLink, User] | None:
    """Gültige Adresse samt Konto oder ``None``.

    Unbekannt, abgelaufen, verbraucht, Konto gesperrt oder Videos aus: immer
    ``None`` — wer rät, erfährt nichts.
    """
    now = now or _now()
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        return None
    digest = _hash(token)
    stmt = select(VideoUploadLink).where(VideoUploadLink.token_hash == digest)
    if lock:
        stmt = stmt.with_for_update()
    row = db.execute(stmt).scalar_one_or_none()
    if row is None or not hmac.compare_digest(row.token_hash, digest):
        return None
    if row.used_at is not None or row.expires_at <= now:
        return None
    user = db.get(User, row.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        return None
    with group_settings.scope_user(db, user):
        if not video.is_enabled(db) or not permissions.has(db, user, "feature.video"):
            return None
    return row, user


def converts(db: Session, user: User) -> bool:
    """Wandelt diese Adresse um? Gleiche Regel wie im Dashboard."""
    from . import video_jobs

    return video_jobs.allowed(db, user)


def find_status(
    db: Session, token: str, now: datetime | None = None
) -> tuple[VideoUploadLink, "VideoJob"] | None:
    """Benutzte Adresse samt ihrem Auftrag (höchstens ``KEEP`` nach dem Upload)."""
    from ..models import VideoJob

    now = now or _now()
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        return None
    digest = _hash(token)
    row = db.execute(
        select(VideoUploadLink).where(VideoUploadLink.token_hash == digest)
    ).scalar_one_or_none()
    if row is None or not hmac.compare_digest(row.token_hash, digest):
        return None
    if row.job_id is None or row.used_at is None or row.used_at <= now - KEEP:
        return None
    job = db.get(VideoJob, row.job_id)
    if job is None or job.user_id != row.user_id:
        return None
    return row, job


def alive_folder(db: Session, row: VideoUploadLink, user: User) -> int | None:
    """Ordner der Adresse, oder ``None``, wenn er inzwischen gelöscht ist."""
    if row.folder_id is None:
        return None
    alive = db.execute(
        select(Folder.id).where(
            Folder.id == row.folder_id,
            Folder.user_id == user.id,
            Folder.deleted_at.is_(None),
        )
    ).first()
    return row.folder_id if alive else None


async def consume_as_job(
    db: Session,
    row: VideoUploadLink,
    user: User,
    chunks,
    *,
    filename: str,
    content_length: int | None,
    request: Request | None = None,
    now: datetime | None = None,
):
    """Original annehmen, Auftrag einreihen, Adresse verbrauchen.

    Scheitert das Annehmen (zu groß, kein Video, schon ein Auftrag offen),
    bleibt die Adresse gültig. Committet selbst, wie ``receive_upload``.
    """
    from . import video_jobs

    with group_settings.scope_user(db, user):
        group_lock.ensure_writable(db, user)
        preset = row.preset if row.preset in video_jobs.PRESETS else None
        if preset is None and row.target_mb is None:
            preset = "mittel"
        job = await video_jobs.receive_upload(
            db, user, chunks, filename=filename, content_length=content_length,
            source="mcp", title=row.title, folder_id=alive_folder(db, row, user),
            is_public=row.is_public, notify_mail=row.notify_mail,
            preset=preset, target_mb=row.target_mb if preset is None else None,
            api_token_id=row.api_token_id, request=request,
        )
    fresh = db.get(VideoUploadLink, row.id)
    fresh.used_at = now or _now()
    fresh.job_id = job.id
    db.commit()
    return job


@dataclass
class Uploaded:
    page: Page
    size_bytes: int
    is_public: bool


def consume(
    db: Session,
    row: VideoUploadLink,
    user: User,
    *,
    content: bytes,
    filename: str,
    request: Request | None = None,
    now: datetime | None = None,
) -> Uploaded:
    """Video-Seite anlegen und die Adresse verbrauchen.

    Wirft bei einem Fachfehler (``VIDEO_INVALID``, ``VIDEO_TOO_LARGE``,
    ``QUOTA_EXCEEDED`` …); die Adresse bleibt dann gültig, weil der Aufrufer
    zurückrollt.
    """
    now = now or _now()
    with group_settings.scope_user(db, user):
        group_lock.ensure_writable(db, user)
        throttle.hit_budget(db, "budget_writes", user)
        folder_id = alive_folder(db, row, user)  # gelöscht → oberste Ebene
        name = filename if video.is_video_name(filename) else ""
        if not name:
            raise video.invalid("Bitte eine .mp4-Datei hochladen.")
        created = pages_service.create_page(
            db,
            user_id=user.id,
            quota_mb=storage.effective_quota_mb(db, user),
            title=row.title,
            content=content,
            upload_filename=name,
            folder_id=folder_id,
            is_public=row.is_public,
            source="mcp",
            note="initial",
            kind=video.KIND,
        )
    page = created.page
    row.used_at = now
    row.page_id = page.id
    audit.write(
        db,
        action="page.created",
        actor_user_id=user.id,
        target_type="page",
        target_id=page.id,
        payload={
            "via": "upload_link",
            "link_id": row.id,
            "token_id": row.api_token_id,
            "kind": page.kind,
            "size_bytes": created.written.size_bytes,
            "is_public": bool(created.share.is_public),
        },
        request=request,
    )
    return Uploaded(
        page=page, size_bytes=created.written.size_bytes, is_public=bool(created.share.is_public)
    )


def cleanup(db: Session, now: datetime | None = None) -> int:
    """Alte Zeilen löschen (verbraucht oder abgelaufen, älter als ein Tag)."""
    now = now or _now()
    result = db.execute(
        delete(VideoUploadLink).where(VideoUploadLink.expires_at < now - KEEP)
    )
    return int(result.rowcount or 0)
