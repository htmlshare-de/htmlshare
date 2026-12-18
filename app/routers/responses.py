"""Gespeicherte Eingaben einer Freigabe — Sicht der Lehrkraft.

Nur mit Browser-Sitzung und nur für die Besitzerin der Freigabe: Admins
bekommen 404, API-Tokens 403. Was Schüler:innen eingeben, soll weder über
ein Token abfließen noch von Dritten eingesehen werden.

Lesen, Export und Ansicht gibt es nur in der Stufe ``collect``
(„Einsammeln“). In der Stufe ``resume`` wurde den Schüler:innen zugesagt,
dass niemand mitliest — dort geht nur Löschen.

- ``GET    /api/v1/page-shares/{share_id}/responses``             — Liste (ohne Inhalt)
- ``GET    /api/v1/page-shares/{share_id}/responses/export``      — CSV oder JSON
- ``GET    /api/v1/page-shares/{share_id}/responses/{rid}``       — ein Stand
- ``POST   /api/v1/page-shares/{share_id}/responses/{rid}/view``  — signierter Link zur Ansicht
- ``DELETE /api/v1/page-shares/{share_id}/responses/{rid}``       — einen Stand löschen
- ``DELETE /api/v1/page-shares/{share_id}/responses``             — alle Stände löschen

Hinweis: ``from __future__ import annotations`` ist hier bewusst NICHT
aktiv — ``_session_only`` baut die Dependency als Closure, deren
Annotation (``Depends(inner)``) FastAPI sonst nicht auflösen kann.
"""

import csv
import io
import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_feature, require_scope
from ..exceptions import AppError, NotFound
from ..models import Page, PageShare, PageVersion, ShareResponse
from ..schemas import Envelope, envelope
from ..schemas.response import (
    ResponseDetail,
    ResponseOut,
    ResponseViewLink,
    ScormSummaryOut,
    ScormUnitOut,
)
from ..services import (
    audit,
    preview_tokens,
    responses as responses_service,
    scorm_results,
    settings as settings_repo,
    shares as shares_service,
)

router = APIRouter(prefix="/api/v1/page-shares", tags=["responses"], dependencies=[Depends(require_feature("feature.responses"))])


def _session_only(scope: str):
    inner = require_scope(scope)

    def _dep(user: Annotated[CurrentUser, Depends(inner)]) -> CurrentUser:
        if user.auth_method != "session":
            raise AppError(
                403, "SESSION_REQUIRED",
                "Gespeicherte Eingaben sind nur in der Browser-Anmeldung verfügbar.",
            )
        return user

    return _dep


def _own_share(db: Session, share_id: int, user: CurrentUser) -> PageShare:
    # is_admin=False: auch Admins kommen nur an die eigenen Freigaben.
    return shares_service.load_page_share(db, share_id, user.id, False)


def _collecting_share(db: Session, share_id: int, user: CurrentUser) -> PageShare:
    share = _own_share(db, share_id, user)
    if share.responses_mode != "collect" or not responses_service.is_enabled(db):
        raise AppError(
            403,
            "RESPONSES_NOT_COLLECTED",
            "Bei dieser Freigabe werden Eingaben nicht eingesammelt.",
        )
    return share


def _rows(db: Session, share_id: int) -> list[ShareResponse]:
    return list(
        db.execute(
            select(ShareResponse)
            .where(ShareResponse.share_id == share_id)
            .order_by(ShareResponse.updated_at.desc(), ShareResponse.id.desc())
        ).scalars()
    )


def _row(db: Session, share: PageShare, response_id: int) -> ShareResponse:
    row = db.get(ShareResponse, response_id)
    if row is None or row.share_id != share.id:
        raise NotFound("response", "Diesen Stand gibt es nicht.")
    return row


# ---------------------------------------------------------------------------
# Lesen
# ---------------------------------------------------------------------------

@router.get("/{share_id}/responses", response_model=Envelope[list[ResponseOut]])
def list_responses(
    share_id: int,
    user: Annotated[CurrentUser, Depends(_session_only("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Alle Stände der Freigabe, zuletzt geänderte zuerst — ohne Inhalt."""
    share = _collecting_share(db, share_id, user)
    rows = _rows(db, share.id)
    out = [ResponseOut.model_validate(r) for r in rows]
    manifest = _scorm_manifest(db, share)
    if manifest is not None:
        found = scorm_results.attempts_by_response(db, [r.id for r in rows])
        for item, row in zip(out, rows):
            item.scorm = ScormSummaryOut(
                **scorm_results.row_summary(found.get(row.id, []), manifest, row.page_version)
            )
    return envelope(out)


def _scorm_manifest(db: Session, share: PageShare) -> dict | None:
    """Manifest der aktiven Version, wenn die Seite ein SCORM-Paket ist."""
    page = db.get(Page, share.page_id)
    if page is None or page.kind != "scorm":
        return None
    return db.execute(
        select(PageVersion.scorm).where(
            PageVersion.page_id == page.id, PageVersion.version == page.active_version
        )
    ).scalar_one_or_none()


def _scorm_csv(
    rows: list[ShareResponse], manifest: dict, found: dict, part: str
) -> str:
    """SCORM-Export: eine Zeile je Code × Einheit, oder je Einzelantwort."""
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    if part == "interactions":
        writer.writerow(
            ["code", "einheit", "titel", "nr", "frage", "typ", "beschreibung",
             "antwort", "richtig", "ergebnis", "zeit"]
        )
    else:
        writer.writerow(
            ["code", "einheit", "titel", "status", "erfolg", "punkte_prozent",
             "punkte_roh", "punkte_max", "zeit_sekunden", "geaendert"]
        )
    for row in rows:
        units = scorm_results.unit_details(found.get(row.id, []), manifest, row.page_version)
        code = responses_service.pretty_code(row.code)
        for u in units:
            if part == "interactions":
                for n, it in enumerate(u["interactions"], start=1):
                    writer.writerow(
                        [code, _cell(u["key"]), _cell(u["title"]), n, _cell(it["id"]),
                         _cell(it["type"]), _cell(it["description"]), _cell(it["response"]),
                         _cell(it["correct"]), _cell(it["result"]), _cell(it["time"])]
                    )
                continue
            writer.writerow(
                [
                    code,
                    _cell(u["key"]),
                    _cell(u["title"]),
                    u["completion"] or "",
                    u["success"] or "",
                    "" if u["score_scaled"] is None else f"{u['score_scaled'] * 100:.0f}",
                    "" if u["score_raw"] is None else f"{u['score_raw']:g}",
                    "" if u["score_max"] is None else f"{u['score_max']:g}",
                    "" if u["total_time_s"] is None else u["total_time_s"],
                    u["updated_at"].isoformat(timespec="seconds") if u["updated_at"] else "",
                ]
            )
    return buf.getvalue()


def _cell(value) -> str:
    """Wert eines Formularfelds für die CSV-Zelle."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "ja" if value else "nein"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    text = str(value)
    # Tabellenkalkulationen werten Zellen aus, die so beginnen (CSV-Injection).
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _field_columns(rows: list[ShareResponse]) -> list[tuple[str, str]]:
    """Alle (Datei, Feld)-Paare, die in irgendeinem Stand vorkommen.

    Sortiert (Einstiegsdatei zuerst): JSONB bewahrt die Reihenfolge der
    Schlüssel nicht, die Spalten sollen aber bei jedem Export gleich stehen.
    """
    seen: dict[tuple[str, str], None] = {}
    for row in rows:
        fields = row.state.get("fields") if isinstance(row.state, dict) else None
        if not isinstance(fields, dict):
            continue
        for file_name, values in fields.items():
            if isinstance(values, dict):
                for key in values:
                    seen.setdefault((str(file_name), str(key)), None)
    return sorted(seen)


CLICKS_MAX_CHARS = 2000


def _click_text(state: dict) -> str:
    """Texte der gedrückten Knöpfe in Reihenfolge (Klickfolge aus htmlshare-data.js).

    Je HTML-Datei eine Folge „A › B › C“; mehrere Dateien mit „ | “ getrennt
    und dem Dateinamen davor. Gekürzt auf ``CLICKS_MAX_CHARS``.
    """
    clicks = state.get("clicks")
    if not isinstance(clicks, dict):
        return ""
    parts: list[str] = []
    for file_name in sorted(clicks, key=str):
        log = clicks[file_name]
        if not isinstance(log, dict):
            continue
        locs, seq = log.get("locs"), log.get("seq")
        if not isinstance(locs, list) or not isinstance(seq, list):
            continue
        texts = [
            str(locs[i].get("x") or "?")
            for i in seq
            if isinstance(i, int) and 0 <= i < len(locs) and isinstance(locs[i], dict)
        ]
        if texts:
            parts.append((f"{file_name}: " if file_name else "") + " › ".join(texts))
    text = " | ".join(parts)
    return text[:CLICKS_MAX_CHARS] + "…" if len(text) > CLICKS_MAX_CHARS else text


def _csv(rows: list[ShareResponse]) -> str:
    columns = _field_columns(rows)
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    writer.writerow(
        ["code", "geaendert", "abgegeben", "punkte", "max", "version"]
        + [f"{file_name}:{key}" if file_name else key for file_name, key in columns]
        + ["klicks", "app"]
    )
    for row in rows:
        state = row.state if isinstance(row.state, dict) else {}
        fields = state.get("fields") if isinstance(state.get("fields"), dict) else {}
        app_part = state.get("app")
        writer.writerow(
            [
                responses_service.pretty_code(row.code),
                row.updated_at.isoformat(timespec="seconds"),
                row.submitted_at.isoformat(timespec="seconds") if row.submitted_at else "",
                "" if row.score is None else f"{row.score:g}",
                "" if row.score_max is None else f"{row.score_max:g}",
                "" if row.page_version is None else row.page_version,
            ]
            + [
                _cell((fields.get(file_name) or {}).get(key))
                if isinstance(fields.get(file_name), dict) else ""
                for file_name, key in columns
            ]
            + [
                _cell(_click_text(state)),
                "" if app_part is None else _cell(json.dumps(app_part, ensure_ascii=False)),
            ]
        )
    return buf.getvalue()


@router.get("/{share_id}/responses/export")
def export_responses(
    share_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(_session_only("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
    format: Literal["csv", "json"] = Query("csv"),
    # SCORM: "units" = je Code und Einheit, "interactions" = je Einzelantwort.
    part: Literal["units", "interactions"] = Query("units"),
):
    """Alle Stände als Datei. CSV: Semikolon + BOM, damit Excel sie richtig öffnet."""
    share = _collecting_share(db, share_id, user)
    rows = _rows(db, share.id)
    manifest = _scorm_manifest(db, share)
    audit.write(
        db,
        action="responses.export",
        actor_user_id=user.id,
        target_type="page_share",
        target_id=share.id,
        payload={"count": len(rows), "format": format},
        request=request,
    )
    db.commit()
    suffix = "-antworten" if manifest is not None and part == "interactions" else ""
    name = f"ergebnisse-{share.custom_slug or share.slug}{suffix}.{format}"
    headers = {
        "Content-Disposition": f'attachment; filename="{name}"',
        "Cache-Control": "no-store",
    }
    found = (
        scorm_results.attempts_by_response(db, [r.id for r in rows])
        if manifest is not None
        else {}
    )
    if format == "json":
        items = []
        for r in rows:
            item = ResponseDetail.model_validate(r)
            if manifest is not None:
                item.scorm_units = [
                    ScormUnitOut(**u)
                    for u in scorm_results.unit_details(found.get(r.id, []), manifest, r.page_version)
                ]
            items.append(item.model_dump(mode="json"))
        body = json.dumps(items, ensure_ascii=False, indent=1)
        return Response(body, media_type="application/json; charset=utf-8", headers=headers)
    text = _scorm_csv(rows, manifest, found, part) if manifest is not None else _csv(rows)
    return Response(
        "﻿" + text, media_type="text/csv; charset=utf-8", headers=headers
    )


@router.get("/{share_id}/responses/{response_id}", response_model=Envelope[ResponseDetail])
def get_response(
    share_id: int,
    response_id: int,
    user: Annotated[CurrentUser, Depends(_session_only("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = _collecting_share(db, share_id, user)
    row = _row(db, share, response_id)
    detail = ResponseDetail.model_validate(row)
    manifest = _scorm_manifest(db, share)
    if manifest is not None:
        found = scorm_results.attempts(db, row.id)
        detail.scorm = ScormSummaryOut(**scorm_results.row_summary(found, manifest, row.page_version))
        detail.scorm_units = [
            ScormUnitOut(**u) for u in scorm_results.unit_details(found, manifest, row.page_version)
        ]
    return envelope(detail)


@router.post(
    "/{share_id}/responses/{response_id}/view",
    response_model=Envelope[ResponseViewLink],
)
def view_link(
    share_id: int,
    response_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(_session_only("pages:read"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Kurzlebiger Link, der die Seite mit diesem Stand zeigt (nur lesend)."""
    share = _collecting_share(db, share_id, user)
    row = _row(db, share, response_id)
    share_host = (settings_repo.get_scalar(db, "share_host") or "").lower()
    pages_host = (settings_repo.get_scalar(db, "pages_host") or "").lower()
    if not pages_host or pages_host == share_host:
        raise AppError(
            409,
            "PAGES_HOST_MISSING",
            "Die Ansicht braucht eine eigene Adresse für Seiten (pages_host).",
        )
    token = preview_tokens.issue_response(share.id, row.id, user.id)
    audit.write(
        db,
        action="responses.view",
        actor_user_id=user.id,
        target_type="page_share",
        target_id=share.id,
        payload={"code": row.code},
        request=request,
    )
    db.commit()
    return envelope(ResponseViewLink(url=f"https://{pages_host}/rv/{token}/"))


# ---------------------------------------------------------------------------
# Löschen (in jeder Stufe)
# ---------------------------------------------------------------------------

@router.delete("/{share_id}/responses/{response_id}", status_code=204)
def delete_one(
    share_id: int,
    response_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(_session_only("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    share = _own_share(db, share_id, user)
    row = _row(db, share, response_id)
    audit.write(
        db,
        action="responses.delete",
        actor_user_id=user.id,
        target_type="page_share",
        target_id=share.id,
        payload={"code": row.code},
        request=request,
    )
    db.delete(row)
    db.commit()
    return Response(status_code=204)


@router.delete("/{share_id}/responses", status_code=204)
def delete_all(
    share_id: int,
    request: Request,
    user: Annotated[CurrentUser, Depends(_session_only("pages:write"))],
    db: Annotated[Session, Depends(get_db)],
):
    """Alle Stände dieser Freigabe endgültig löschen."""
    share = _own_share(db, share_id, user)
    removed = responses_service.delete_all(db, share.id)
    audit.write(
        db,
        action="responses.delete_all",
        actor_user_id=user.id,
        target_type="page_share",
        target_id=share.id,
        payload={"count": removed},
        request=request,
    )
    db.commit()
    return Response(status_code=204)
