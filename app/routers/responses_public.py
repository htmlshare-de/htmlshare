"""Schnittstelle für das eingefügte Skript: ``/p/{slug}/_hs/…`` auf ``pages.X``.

Anonym und cookie-frei — berechtigt ist, wer den Code im Kopf
``X-HS-Code`` mitschickt. Passwort und Ablauf der Freigabe gelten wie bei
der Seite selbst. Muss in ``main.py`` **vor** ``public_pages`` eingebunden
sein, sonst fängt dessen Asset-Route ``/p/{slug}/{subpath}`` die Aufrufe ab.

- ``POST /p/{slug}/_hs/join``    — Code anlegen (bei der ersten Eingabe)
- ``GET  /p/{slug}/_hs/state``   — Stand lesen
- ``PUT  /p/{slug}/_hs/state``   — Stand schreiben
- ``POST /p/{slug}/_hs/submit``  — „abgegeben“ melden, optional mit Ergebnis
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal, get_db
from ..exceptions import AppError, NotFound, ValidationError
from ..models import Page, PageShare, PageVersion, ShareResponse
from ..schemas import envelope
from ..services import (
    group_lock,
    group_settings,
    responses as responses_service,
    scorm as scorm_service,
    scorm_results,
    settings as settings_repo,
    shares as shares_service,
    throttle,
    visibility,
)
from . import public_pages

router = APIRouter(include_in_schema=False)

CODE_HEADER = "x-hs-code"
_PREFIX = "/p/{slug}/" + responses_service.RESERVED_DIR


class SubmitIn(BaseModel):
    score: float | None = Field(default=None, ge=-1e9, le=1e9)
    max: float | None = Field(default=None, ge=-1e9, le=1e9)


def _ok(data: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(
        envelope(data).model_dump(mode="json"),
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


def _resolve(slug: str, request: Request, db: Session) -> tuple[PageShare, Page]:
    """Freigabe und Seite auflösen; dieselben Regeln wie die Auslieferung."""
    pages_host = (settings_repo.get_scalar(db, "pages_host") or "").lower()
    if not pages_host or public_pages._hostname(request) != pages_host:
        raise NotFound("page", "Diese Seite existiert nicht.")
    share = shares_service.find_page_share_by_slug(db, slug)
    if share is None or not share.is_public:
        raise NotFound("page", "Diese Seite existiert nicht.")
    page = db.get(Page, share.page_id)
    if page is None or page.deleted_at is not None:
        raise NotFound("page", "Diese Seite existiert nicht.")
    if visibility.is_expired(share):
        raise AppError(410, "SHARE_EXPIRED", "Diese Freigabe ist abgelaufen.")
    if share.blocked_at is not None:
        raise AppError(403, "SHARE_BLOCKED", "Diese Seite wurde gesperrt.")
    if group_lock.is_offline(db, share.user_id):
        raise AppError(
            503, "GROUP_LOCKED", "Diese Seite ist vorübergehend nicht erreichbar."
        )
    # Schalter und Grenzen kommen von der Gruppe des Kontos, dem die
    # Freigabe gehört (ADR 0010).
    group_settings.apply_user_id(db, share.user_id)
    if responses_service.active_mode(db, share) == "off":
        raise AppError(404, "RESPONSES_OFF", "Für diese Seite wird nichts gespeichert.")
    if public_pages._page_password_required(share, request):
        raise AppError(401, "PASSWORD_REQUIRED", "Diese Seite ist passwortgeschützt.")
    return share, page


def _row(db: Session, share: PageShare, request: Request) -> ShareResponse:
    """Stand zum Code aus dem Kopf — 404 ``CODE_UNKNOWN``, Fehlversuche gezählt."""
    ip = throttle.client_ip(request)
    throttle.check_fails(db, "limit_responses_fail", ip, str(share.id))
    code = responses_service.normalize_code(request.headers.get(CODE_HEADER))
    row = responses_service.find(db, share.id, code) if code else None
    if row is None:
        throttle.note_fail(db, "limit_responses_fail", ip, str(share.id))
        raise AppError(404, "CODE_UNKNOWN", "Diesen Code gibt es nicht.")
    return row


def _read(db: Session, share: PageShare, request: Request) -> ShareResponse:
    """Wie ``_row``, zählt dazu den Lesezugriff — je Code, nicht je Adresse."""
    row = _row(db, share, request)
    throttle.hit_key(db, "limit_responses_read", str(share.id), row.code)
    return row


def _count_write(share: PageShare, row: ShareResponse) -> None:
    throttle.hit_const(
        responses_service.WRITES_PER_MINUTE, 60, "responses-write", str(share.id), row.code,
        subject=("share", str(share.id)),
    )


@router.post(_PREFIX + "/join")
def join(slug: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    share, _page = _resolve(slug, request, db)
    throttle.hit_scoped(
        db, "limit_responses_join", throttle.client_ip(request), str(share.id)
    )
    row = responses_service.join(db, share)
    db.commit()
    return _ok({"code": row.code}, status_code=201)


@router.get(_PREFIX + "/state")
def get_state(slug: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    share, _page = _resolve(slug, request, db)
    row = _read(db, share, request)
    return _ok(
        {
            "state": row.state,
            "page_version": row.page_version,
            "updated_at": row.updated_at,
            "submitted_at": row.submitted_at,
        }
    )


async def _read_body(request: Request) -> object:
    """Body gedeckelt einlesen und als JSON lesen — der Endpunkt ist anonym erreichbar."""
    too_large = AppError(
        413, "STATE_TOO_LARGE", "Der Stand ist zu groß und kann nicht gespeichert werden."
    )
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > responses_service.BODY_HARD_CAP:
        raise too_large
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > responses_service.BODY_HARD_CAP:
            raise too_large
        chunks.append(chunk)
    try:
        return json.loads(b"".join(chunks) or b"{}")
    except ValueError as exc:
        raise ValidationError("Ungültiges JSON.") from exc


async def _read_json(request: Request) -> dict:
    data = await _read_body(request)
    if not isinstance(data, dict) or not isinstance(data.get("state"), dict):
        raise ValidationError("Erwartet wird {\"state\": {…}}.", field="state")
    return data


def _put_state(slug: str, request: Request, state: dict) -> dict:
    with SessionLocal() as db:
        share, page = _resolve(slug, request, db)
        row = _row(db, share, request)
        _count_write(share, row)
        responses_service.save_state(db, row, state, page.active_version)
        db.commit()
        return {"updated_at": row.updated_at}


@router.put(_PREFIX + "/state")
async def put_state(slug: str, request: Request):
    body = await _read_json(request)
    return _ok(await run_in_threadpool(_put_state, slug, request, body["state"]))


@router.post(_PREFIX + "/submit")
def submit(
    slug: str,
    payload: SubmitIn,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    share, _page = _resolve(slug, request, db)
    row = _row(db, share, request)
    _count_write(share, row)
    now = datetime.now(timezone.utc)
    row.submitted_at = now
    row.updated_at = now
    row.score = payload.score
    row.score_max = payload.max
    db.commit()
    return _ok({"submitted_at": row.submitted_at})


# ---------------------------------------------------------------------------
# SCORM: Stand je Lerneinheit
# ---------------------------------------------------------------------------
#
# - ``GET /p/{slug}/_hs/scorm``            — Übersicht für das Inhaltsverzeichnis
# - ``GET /p/{slug}/_hs/scorm/{sco_key}``  — Datensatz einer Einheit
# - ``PUT /p/{slug}/_hs/scorm/{sco_key}``  — Datensatz einer Einheit speichern


def _scorm_manifest(db: Session, page: Page) -> dict:
    manifest = None
    if page.kind == "scorm":
        manifest = db.execute(
            select(PageVersion.scorm).where(
                PageVersion.page_id == page.id, PageVersion.version == page.active_version
            )
        ).scalar_one_or_none()
    if not manifest:
        raise NotFound("page", "Diese Seite ist kein SCORM-Paket.")
    return manifest


def _check_unit(manifest: dict, sco_key: str) -> None:
    if sco_key not in {u["key"] for u in scorm_service.launchable(manifest)}:
        raise AppError(404, "SCO_UNKNOWN", "Diese Lerneinheit gibt es nicht.")


@router.get(_PREFIX + "/scorm")
def scorm_overview(slug: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    share, page = _resolve(slug, request, db)
    _scorm_manifest(db, page)  # 404, wenn die Seite kein SCORM-Paket ist
    row = _read(db, share, request)
    return _ok(
        {
            "page_version": page.active_version,
            "units": scorm_results.overview(db, row, page.active_version),
        }
    )


@router.get(_PREFIX + "/scorm/{sco_key}")
def scorm_get(
    slug: str, sco_key: str, request: Request, db: Annotated[Session, Depends(get_db)]
):
    share, page = _resolve(slug, request, db)
    manifest = _scorm_manifest(db, page)
    _check_unit(manifest, sco_key)
    row = _read(db, share, request)
    attempt = scorm_results.find(db, row.id, sco_key)
    if attempt is None:
        return _ok({"cmi": {}, "reset": False, "page_version": page.active_version})
    if attempt.page_version != page.active_version:
        # Stand gehört zu einer älteren Version des Pakets: neu beginnen.
        return _ok({"cmi": {}, "reset": True, "page_version": page.active_version})
    return _ok({"cmi": attempt.cmi, "reset": False, "page_version": page.active_version})


def _put_scorm(slug: str, sco_key: str, request: Request, cmi: object) -> dict:
    with SessionLocal() as db:
        share, page = _resolve(slug, request, db)
        manifest = _scorm_manifest(db, page)
        _check_unit(manifest, sco_key)
        row = _row(db, share, request)
        _count_write(share, row)
        attempt = scorm_results.save(
            db,
            row,
            sco_key=sco_key,
            cmi=scorm_results.clean_cmi(cmi),
            page_version=page.active_version,
            manifest=manifest,
        )
        db.commit()
        return {
            "updated_at": attempt.updated_at,
            "completion": attempt.completion,
            "success": attempt.success,
            "score_scaled": attempt.score_scaled,
        }


@router.put(_PREFIX + "/scorm/{sco_key}")
async def scorm_put(slug: str, sco_key: str, request: Request):
    body = await _read_body(request)
    if not isinstance(body, dict):
        raise ValidationError("Erwartet wird {\"cmi\": {…}}.", field="cmi")
    return _ok(await run_in_threadpool(_put_scorm, slug, sco_key, request, body.get("cmi")))
