"""„Seite melden“: öffentliches Formular.

- ``GET /melden`` — Formular; ``?seite=<kürzel>&art=p|f`` füllt die Adresse vor.
- ``POST /melden`` — nimmt die Meldung an.

Nur auf der App-Adresse erreichbar (``HostDispatchMiddleware`` lässt auf der
Seiten-Adresse nur Freigaben durch). Ohne Anmeldung, ohne Sitzung, ohne
Skript: ein schlichtes HTML-Formular, deshalb auf der Liste der Ausnahmen
vom CSRF-Schutz (``middleware.CSRF_EXEMPT_PATTERNS``). Es ändert nichts an
einem Konto.

Die Antwort ist **immer dieselbe Dankesseite** — gleich, ob es die Adresse
gibt, ob sie schon gesperrt ist, ob die Grenze erreicht war oder das
Honigtopf-Feld gefüllt wurde. So lässt sich über das Formular nichts
ausforschen. Eine Meldung sperrt nie von selbst, und es geht keine Mail an
die meldende Person.
"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from ..db import get_db
from ..exceptions import AppError
from ..services import audit, crypto, reports, throttle
from ..services import settings as settings_repo
from .web import _ctx, templates

log = logging.getLogger(__name__)

router = APIRouter(include_in_schema=False)

ADDRESS_MAX = 500
EMAIL_MAX = 254


def _prefill(db: Session, seite: str | None, art: str | None) -> str:
    """Kürzel aus dem Link zur ganzen Adresse ergänzen (nur Anzeige)."""
    slug = (seite or "").strip()
    if not slug or len(slug) > 120 or "/" in slug:
        return ""
    host = settings_repo.get_scalar(db, "pages_host", "") or ""
    prefix = "f" if (art or "").strip().lower() == "f" else "p"
    return f"https://{host}/{prefix}/{slug}" if host else slug


def _form(request: Request, db: Session, **extra):
    return templates.TemplateResponse(
        "melden.html",
        {**_ctx(request, db), "reasons": reports.REASONS, "sent": False, **extra},
    )


@router.get("/melden", response_class=HTMLResponse)
def report_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    seite: str | None = None,
    art: str | None = None,
):
    return _form(request, db, address=_prefill(db, seite, art))


@router.post("/melden", response_class=HTMLResponse)
def report_submit(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    address: Annotated[str, Form(max_length=ADDRESS_MAX)] = "",
    reason: Annotated[str, Form(max_length=20)] = "other",
    text: Annotated[str, Form(max_length=reports.TEXT_MAX)] = "",
    contact: Annotated[str, Form(max_length=EMAIL_MAX)] = "",
    # Honigtopf: für Menschen unsichtbar, Formular-Roboter füllen es aus.
    website: Annotated[str, Form(max_length=200)] = "",
):
    thanks = templates.TemplateResponse(
        "melden.html", {**_ctx(request, db), "reasons": reports.REASONS, "sent": True}
    )
    if website.strip():
        return thanks
    ip = throttle.client_ip(request)
    try:
        throttle.hit_total(db, "limit_report_ip", ip)
    except AppError:
        return thanks
    found = reports.resolve(db, address)
    if found is None:
        return thanks
    kind, share = found
    contact = contact.strip()
    if contact and ("@" not in contact or " " in contact):
        contact = ""
    row = reports.create(
        db,
        kind=kind,
        share=share,
        reason=reason,
        text=text,
        contact_email=contact or None,
        ip_hash=crypto.hash_ip(ip),
    )
    if row is not None:
        audit.write(
            db,
            action="report.created",
            actor_user_id=None,
            target_type=f"{kind}_share",
            target_id=share.id,
            payload={"reason": row.reason, "owner_id": share.user_id},
            request=request,
            group_id=row.group_id,
        )
        db.commit()
    return thanks
