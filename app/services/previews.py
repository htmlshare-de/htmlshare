"""Automatische Vorschaubilder für die Dashboard-Kacheln.

Jede neue aktive Version setzt die Seite auf ``preview_state='pending'``
(siehe ``storage.mark_preview_pending``). Ein APScheduler-Job (``tick``)
arbeitet die offenen Seiten nacheinander ab und legt je Seite
``uploads/<uuid>/_preview.webp`` (640×360) ab:

- HTML/SVG   → Container ``renderer`` (Chromium) liefert ein Bildschirmfoto
- Bilder     → direkt mit Pillow
- PDF        → erste Seite mit pypdfium2

Die Vorschau ist nie Voraussetzung für etwas anderes: Ist der Renderer
nicht erreichbar, bleiben die Seiten ``pending`` und die App läuft weiter.
Erzeugt wird immer — ob jemand die Bilder sehen will, entscheidet
``users.show_previews`` erst bei der Anzeige.

"""
from __future__ import annotations

import io
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from PIL import Image, ImageOps
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import SessionLocal
from ..exceptions import AppError
from ..models import Page
from . import storage

log = logging.getLogger(__name__)

PREVIEW_NAME = "_preview.webp"
PREVIEW_SIZE = (640, 360)
MAX_ATTEMPTS = 3
# Obergrenze für Bild-Seiten: darüber wird nicht dekodiert (Speicher).
MAX_IMAGE_PIXELS = 50_000_000
RENDER_TIMEOUT = 30.0  # der Renderer bricht selbst nach 20 s ab

_RENDER_EXT = {".html", ".htm", ".svg"}
_IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}

_TICK_MAX_PAGES = 5
_TICK_MAX_SECONDS = 8.0
_WARN_INTERVAL = 600.0
_last_warning = 0.0


class RendererUnavailable(Exception):
    """Renderer nicht erreichbar oder falsch eingerichtet — kein Fehlversuch der Seite."""


class PreviewFailed(Exception):
    """Diese Seite ließ sich nicht abbilden (zählt als Fehlversuch)."""


def enabled() -> bool:
    """Automatische Vorschauen an? Braucht Schalter **und** Renderer-Kennwort."""
    s = get_settings()
    return bool(s.previews_enabled and s.renderer_token)


# --- Bild-Erzeugung ---------------------------------------------------------

def _to_webp(image: Image.Image, *, top: bool) -> bytes:
    """Auf 640×360 zuschneiden. ``top``: oberen Rand halten (Seiten), sonst mittig."""
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.getchannel("A"))
        image = background
    else:
        image = image.convert("RGB")
    fitted = ImageOps.fit(
        image, PREVIEW_SIZE, method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.0 if top else 0.5),
    )
    out = io.BytesIO()
    fitted.save(out, format="WEBP", quality=80, method=4)
    return out.getvalue()


def _render_html(page: Page) -> bytes:
    """PNG-Bildschirmfoto vom Renderer holen."""
    s = get_settings()
    try:
        response = httpx.post(
            f"{s.renderer_url.rstrip('/')}/render",
            json={"dir": f"{page.uuid}/v{page.active_version}", "entry": page.entry_file},
            headers={"X-Renderer-Token": s.renderer_token},
            timeout=RENDER_TIMEOUT,
        )
    except httpx.ReadTimeout as exc:
        raise PreviewFailed("Renderer antwortet nicht rechtzeitig.") from exc
    except httpx.HTTPError as exc:
        raise RendererUnavailable(str(exc) or type(exc).__name__) from exc
    if response.status_code == 200:
        return response.content
    if response.status_code in (401, 503):
        raise RendererUnavailable(f"Renderer lehnt ab (HTTP {response.status_code}).")
    raise PreviewFailed(f"Renderer meldet HTTP {response.status_code}.")


def _from_html(page: Page, _path: Path) -> bytes:
    from . import usage

    usage.add("renders", 1, user_id=page.user_id)
    png = _render_html(page)
    try:
        with Image.open(io.BytesIO(png)) as image:
            return _to_webp(image, top=True)
    except Exception as exc:
        raise PreviewFailed("Bildschirmfoto unlesbar.") from exc


def _from_image(_page: Page, path: Path) -> bytes:
    try:
        with Image.open(path) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise PreviewFailed("Bild zu groß für eine Vorschau.")
            image.seek(0)  # animiertes GIF/WebP: erstes Bild
            return _to_webp(ImageOps.exif_transpose(image), top=False)
    except PreviewFailed:
        raise
    except Exception as exc:
        raise PreviewFailed("Bild unlesbar.") from exc


def _from_pdf(_page: Page, path: Path) -> bytes:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(str(path))
        try:
            first = pdf[0]
            width, height = first.get_size()
            if width <= 0 or height <= 0:
                raise PreviewFailed("PDF-Seite ohne Fläche.")
            # Auf Zielbreite rendern; sehr lange Seiten nicht unnötig groß.
            scale = min(PREVIEW_SIZE[0] / width, 4000 / height)
            image = first.render(scale=scale).to_pil()
        finally:
            pdf.close()
        return _to_webp(image, top=True)
    except PreviewFailed:
        raise
    except Exception as exc:
        raise PreviewFailed("PDF unlesbar.") from exc


def build(page: Page) -> bytes:
    """WebP-Bytes der Vorschau für die aktive Version von ``page``."""
    try:
        path = storage.resolve_entry_file(page)
    except AppError as exc:
        raise PreviewFailed("Einstiegsdatei fehlt.") from exc
    ext = path.suffix.lower()
    if ext in _RENDER_EXT:
        return _from_html(page, path)
    if ext in _IMAGE_EXT:
        return _from_image(page, path)
    if ext == ".pdf":
        return _from_pdf(page, path)
    raise PreviewFailed(f"Kein Vorschau-Weg für '{ext}'.")


# --- Ablage -----------------------------------------------------------------

def preview_path(page: Page) -> Path:
    return storage.UPLOAD_ROOT / str(page.uuid) / PREVIEW_NAME


def resolve_preview(page: Page) -> Path:
    """Pfad zum fertigen Bild oder 404."""
    path = preview_path(page)
    if page.preview_state != "ready" or not path.is_file():
        raise AppError(404, "PREVIEW_NOT_READY", "Für diese Seite gibt es noch kein Vorschaubild.")
    return path


def _store(page: Page, data: bytes) -> None:
    target = preview_path(page)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(PREVIEW_NAME + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, target)  # nie ein halbes Bild ausliefern


# --- Warteschlange ----------------------------------------------------------

def process_next(db: Session) -> bool:
    """Eine offene Seite abarbeiten. ``False``, wenn nichts mehr offen ist.

    Wirft ``RendererUnavailable`` (Seite bleibt unverändert offen). Während
    des Renderns wird die Zeile bewusst **nicht** gesperrt — ein Upload auf
    dieselbe Seite soll nicht warten. Dafür wird danach geprüft, ob noch
    dieselbe Version aktiv ist.
    """
    page = db.execute(
        select(Page)
        .where(Page.preview_state == "pending", Page.deleted_at.is_(None))
        .order_by(Page.preview_attempts.asc(), Page.updated_at.desc(), Page.id.asc())
        .limit(1)
    ).scalar_one_or_none()
    if page is None:
        return False
    page_id, version = page.id, page.active_version
    reason = ""

    try:
        data = build(page)
    except RendererUnavailable:
        db.rollback()
        raise
    except PreviewFailed as exc:
        data = None
        reason = str(exc)
    except Exception as exc:  # nie den Job abbrechen lassen
        log.exception("Vorschau für Seite %s unerwartet gescheitert", page_id)
        data = None
        reason = type(exc).__name__

    db.rollback()  # Lese-Transaktion beenden, dann frisch und gesperrt nachladen
    page = db.execute(
        select(Page).where(Page.id == page_id).with_for_update()
    ).scalar_one_or_none()
    if page is None:
        return True
    if page.active_version != version or page.preview_state != "pending":
        # Inzwischen neue Version (oder schon erledigt): nächster Durchlauf.
        db.commit()
        return True

    if data is None:
        page.preview_attempts = (page.preview_attempts or 0) + 1
        if page.preview_attempts >= MAX_ATTEMPTS:
            page.preview_state = "failed"
            log.info("Vorschau für Seite %s aufgegeben: %s", page.id, reason)
    else:
        _store(page, data)
        page.preview_state = "ready"
        page.preview_version = version
        page.preview_attempts = 0
        page.preview_updated_at = datetime.now(timezone.utc)
    # pages.updated_at bleibt unberührt — sonst spränge „zuletzt geändert“.
    db.commit()
    return True


def tick() -> None:
    """Job-Einstieg (APScheduler): ein paar offene Seiten abarbeiten."""
    global _last_warning
    if not enabled():
        return
    deadline = time.monotonic() + _TICK_MAX_SECONDS
    with SessionLocal() as db:
        try:
            for _ in range(_TICK_MAX_PAGES):
                if not process_next(db):
                    # Keine Seite mehr offen: jetzt die Linksammlung
                    # — Seiten gehen vor.
                    from . import link_previews

                    link_previews.run(db, deadline, time.monotonic)
                    return
                if time.monotonic() > deadline:
                    return
        except RendererUnavailable as exc:
            now = time.monotonic()
            if now - _last_warning > _WARN_INTERVAL or _last_warning == 0.0:
                _last_warning = now
                log.warning("Vorschau-Renderer nicht erreichbar: %s", exc)


# --- Verwaltung -------------------------------------------------------------

def rebuild_all(db: Session) -> int:
    """Alle nicht gelöschten Seiten neu einreihen. Der Caller commitet."""
    result = db.execute(
        update(Page)
        # Videos und YouTube-Seiten haben kein Vorschaubild (storage.mark_preview_none).
        .where(Page.deleted_at.is_(None), Page.kind.not_in(("video", "youtube")))
        .values(preview_state="pending", preview_attempts=0)
    )
    return int(result.rowcount or 0)


def counts(db: Session) -> dict[str, int]:
    rows = db.execute(
        select(Page.preview_state, func.count())
        .where(Page.deleted_at.is_(None))
        .group_by(Page.preview_state)
    ).all()
    out = {"pending": 0, "ready": 0, "failed": 0}
    out.update({state: int(n) for state, n in rows})
    return out


def renderer_ok() -> bool:
    if not enabled():
        return False
    try:
        r = httpx.get(f"{get_settings().renderer_url.rstrip('/')}/healthz", timeout=2.0)
        return r.status_code == 200
    except httpx.HTTPError:
        return False
