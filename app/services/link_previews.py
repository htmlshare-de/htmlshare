"""Vorschaubilder und Titel für die Linksammlung.


Läuft im selben Job wie die Seiten-Vorschauen (``previews.tick``), aber nur,
wenn dort nichts mehr offen ist — Seiten haben Vorrang. Je Link ein Auftrag
``POST /render-url`` an den Renderer; der liefert Bildschirmfoto, Titel,
das Bild der Seite (``og:image``) und das Favicon. Alle gelieferten Bilder
werden als WebP abgelegt; welches die Kachel zeigt, entscheidet
``links.shown_variant``.

Wie bei den Seiten ist die Vorschau nie Voraussetzung: Ohne Renderer
bleiben die Links ``pending`` und die Kachel zeigt Domain und Symbol.
"""
from __future__ import annotations

import base64
import binascii
import logging
from datetime import datetime, timezone

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Link
from . import links as links_service
from .previews import MAX_ATTEMPTS, RENDER_TIMEOUT, PreviewFailed, RendererUnavailable

log = logging.getLogger(__name__)

LINKS_PER_TICK = 3
# (Schlüssel der Renderer-Antwort, Variante, Größe, oben halten, einpassen)
_IMAGES = (
    ("screenshot", "shot", links_service.IMAGE_SIZE, True, False),
    ("site_image", "site", links_service.IMAGE_SIZE, False, False),
    ("icon", "icon", links_service.ICON_SIZE, False, True),
)


class _Final(PreviewFailed):
    """Scheitert sicher wieder (gesperrtes oder unauflösbares Ziel): nicht wiederholen."""


def fetch(url: str) -> dict:
    """Antwort des Renderers für ``url`` (siehe ``renderer/main.py``)."""
    s = get_settings()
    try:
        response = httpx.post(
            f"{s.renderer_url.rstrip('/')}/render-url",
            json={"url": url},
            headers={"X-Renderer-Token": s.renderer_token},
            timeout=RENDER_TIMEOUT,
        )
    except httpx.ReadTimeout as exc:
        raise PreviewFailed("Renderer antwortet nicht rechtzeitig.") from exc
    except httpx.HTTPError as exc:
        raise RendererUnavailable(str(exc) or type(exc).__name__) from exc
    if response.status_code == 200:
        try:
            data = response.json()
        except ValueError as exc:
            raise PreviewFailed("Antwort des Renderers unlesbar.") from exc
        if not isinstance(data, dict):
            raise PreviewFailed("Antwort des Renderers unlesbar.")
        return data
    if response.status_code in (401, 503):
        raise RendererUnavailable(f"Renderer lehnt ab (HTTP {response.status_code}).")
    if response.status_code == 404:
        # Renderer-Container noch auf altem Stand (kennt /render-url nicht).
        raise RendererUnavailable("Renderer kennt /render-url nicht (alter Stand).")
    if response.status_code == 422:
        raise _Final("Adresse nicht abrufbar.")
    raise PreviewFailed(f"Renderer meldet HTTP {response.status_code}.")


def _decode(value) -> bytes | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError):
        return None


def apply(link: Link, result: dict) -> int:
    """Antwort des Renderers am Link ablegen → Zahl der gespeicherten Bilder."""
    title = result.get("title")
    if isinstance(title, str):
        link.fetched_title = links_service.clean_text(title, links_service.TITLE_MAX)
    stored = 0
    for key, variant, size, top, pad in _IMAGES:
        raw = _decode(result.get(key))
        if raw is None:
            links_service.drop_variant(link, variant)
            continue
        try:
            webp = links_service.to_webp(raw, size=size, top=top, pad=pad)
        except ValueError:
            links_service.drop_variant(link, variant)
            continue
        links_service.store_variant(link, variant, webp)
        stored += 1
    return stored


def process_next(db: Session) -> bool:
    """Einen offenen Link abarbeiten. ``False``, wenn nichts mehr offen ist.

    Wirft ``RendererUnavailable`` (Link bleibt unverändert offen). Während
    des Abrufs ist die Zeile nicht gesperrt; danach wird geprüft, ob die
    Adresse noch dieselbe ist.
    """
    link = db.execute(
        select(Link)
        .where(
            Link.preview_state == "pending",
            Link.deleted_at.is_(None),
            Link.internal_page_id.is_(None),
        )
        .order_by(Link.preview_attempts.asc(), Link.updated_at.asc(), Link.id.asc())
        .limit(1)
    ).scalar_one_or_none()
    if link is None:
        return False
    link_id, url = link.id, link.url
    from . import usage

    usage.add("renders", 1, user_id=link.user_id)
    result: dict | None = None
    final = False
    reason = ""
    try:
        result = fetch(url)
    except RendererUnavailable:
        db.rollback()
        raise
    except PreviewFailed as exc:
        final = isinstance(exc, _Final)
        reason = str(exc)
    except Exception as exc:  # nie den Job abbrechen lassen
        log.exception("Vorschau für Link %s unerwartet gescheitert", link_id)
        reason = type(exc).__name__

    db.rollback()
    link = db.execute(
        select(Link).where(Link.id == link_id).with_for_update()
    ).scalar_one_or_none()
    if link is None:
        return True
    if link.url != url or link.preview_state != "pending" or link.deleted_at is not None:
        db.commit()  # inzwischen geändert: nächster Durchlauf
        return True

    stored = 0
    if result is not None:
        try:
            stored = apply(link, result)
        except Exception as exc:  # Platte voll, Rechte: als Fehlversuch werten
            log.exception("Bilder für Link %s nicht ablegbar", link_id)
            reason = type(exc).__name__
        else:
            if not stored:
                status = result.get("status")
                reason = f"kein Bild (HTTP {status})"
                # 4xx bleibt 4xx: nicht wiederholen. 5xx kann vorübergehend sein.
                final = isinstance(status, int) and 400 <= status < 500
    if stored:
        link.preview_state = "ready"
        link.preview_attempts = 0
    else:
        link.preview_attempts = (link.preview_attempts or 0) + 1
        if final or link.preview_attempts >= MAX_ATTEMPTS:
            link.preview_state = "failed"
            # Nur die Domain ins Log, nie die ganze Adresse.
            log.info("Vorschau für Link %s (%s) aufgegeben: %s", link.id, link.host, reason)
    # Auch ohne Bild: der Titel kann neu sein, die Kachel soll ihn nachladen.
    link.preview_updated_at = datetime.now(timezone.utc)
    # links.updated_at bleibt unberührt.
    db.commit()
    return True


def run(db: Session, deadline: float, clock) -> None:
    """Ein paar offene Links abarbeiten (aus ``previews.tick``)."""
    for _ in range(LINKS_PER_TICK):
        if clock() > deadline:
            return
        if not process_next(db):
            return


def counts(db: Session) -> dict[str, int]:
    from sqlalchemy import func

    rows = db.execute(
        select(Link.preview_state, func.count())
        .where(Link.deleted_at.is_(None))
        .group_by(Link.preview_state)
    ).all()
    out = {"pending": 0, "ready": 0, "failed": 0}
    out.update({state: int(n) for state, n in rows})
    return out
