"""„Mein Wissen“: ``/api/v1/knowledge`` (ADR 0015).

Lesen mit Scope ``knowledge:read``, schreiben mit ``knowledge:write``.
Bestätigen, Verwerfen und Löschen gehen nur im Browser (``cookie_only``):
Eine KI schlägt vor, die Lehrkraft entscheidet. Offene Vorschläge sieht nur
die Browser-Anmeldung. Fremde IDs antworten mit 404.

Wirksam nur bei Schalter der Instanz bzw. Gruppe, Recht ``feature.knowledge``
und Schalter des Kontos (``knowledge.ensure_on``).
"""
from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, cookie_only, ensure_feature, get_current_user, require_scope
from ..exceptions import AppError, NotFound, ValidationError
from ..models import KnowledgeEntry, KnowledgeVersion
from ..schemas import Envelope, ListEnvelope, envelope, page_meta
from ..schemas.knowledge import (
    KnowledgeCreate,
    KnowledgeEntryOut,
    KnowledgeFromPage,
    KnowledgeImportIn,
    KnowledgeImportOut,
    KnowledgeImportRow,
    KnowledgeListOut,
    KnowledgeRollback,
    KnowledgeUpdate,
    KnowledgeVersionOut,
    KnowledgeWriteOut,
)
from ..services import audit
from ..services import knowledge as knowledge_service


def _guard(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
) -> None:
    ensure_feature(db, user, knowledge_service.FEATURE)
    knowledge_service.ensure_on(db, user.user)


router = APIRouter(
    prefix="/api/v1/knowledge", tags=["knowledge"], dependencies=[Depends(_guard)]
)

Reader = Annotated[CurrentUser, Depends(require_scope("knowledge:read"))]
Writer = Annotated[CurrentUser, Depends(require_scope("knowledge:write"))]
Browser = Annotated[CurrentUser, Depends(cookie_only)]
Db = Annotated[Session, Depends(get_db)]


# --- Ausgabe ------------------------------------------------------------------

def version_out(row: KnowledgeVersion, *, with_body: bool = False) -> KnowledgeVersionOut:
    return KnowledgeVersionOut(
        version=row.version,
        title=row.title,
        use_when=row.use_when,
        size_bytes=row.size_bytes,
        source=row.source,
        origin_label=row.origin_label,
        flag=row.flag,
        flag_text=knowledge_service.FLAG_TEXT.get(row.flag) if row.flag else None,
        decision=row.decision,
        decided_at=row.decided_at,
        created_at=row.created_at,
        was_valid=knowledge_service.was_valid(row),
        body=row.body if with_body else None,
        page_version=row.page_version,
    )


def entry_out(
    db: Session, entry: KnowledgeEntry, *, browser: bool, with_body: bool = False
) -> KnowledgeEntryOut:
    item = knowledge_service.item(db, entry)
    return KnowledgeEntryOut(
        id=entry.id,
        uuid=str(entry.uuid),
        kind=entry.kind,  # type: ignore[arg-type]
        key=entry.key,
        page_id=entry.page_id,
        active_version=entry.active_version,
        pending_version=entry.pending_version if browser else None,
        # Nur die Nummer: ``expected_version`` braucht sie auch per Token.
        latest_version=knowledge_service.latest_version(db, entry),
        created_at=entry.created_at,
        updated_at=entry.updated_at,
        active=version_out(item.active, with_body=with_body) if item.active else None,
        pending=version_out(item.pending, with_body=with_body)
        if (browser and item.pending) else None,
    )


def _browser(user: CurrentUser) -> bool:
    return user.auth_method == "session"


def _origin(db: Session, user: CurrentUser) -> knowledge_service.Origin:
    return knowledge_service.origin_for(db, user.auth_method, user.token_id, source="api")


def _audit(db: Session, request: Request, user: CurrentUser, action: str,
           entry: KnowledgeEntry, version: int | None = None) -> None:
    """Ohne Text: Art, Schlüssel und Version genügen (§9.10)."""
    audit.write(
        db, action=action, actor_user_id=user.id, target_type="knowledge_entry",
        target_id=entry.id, payload={"kind": entry.kind, "key": entry.key, "version": version},
        request=request,
    )


def _written(db: Session, w: knowledge_service.Written, *, browser: bool) -> KnowledgeWriteOut:
    db.commit()
    return KnowledgeWriteOut(
        entry=entry_out(db, w.entry, browser=browser, with_body=True),
        version=w.version.version,
        status=w.status,  # type: ignore[arg-type]
        reason=knowledge_service.FLAG_TEXT.get(w.version.flag) if w.version.flag else None,
    )


def _visible(entry: KnowledgeEntry, user: CurrentUser) -> None:
    """Lesen: Ein Eintrag, der nur als Vorschlag existiert, ist für Tokens unsichtbar.

    Schreiben darf ein Token ihn trotzdem (die KI verbessert ihren Vorschlag),
    die Antwort zeigt ihm den Vorschlag aber nicht.
    """
    if entry.active_version is None and not _browser(user):
        raise NotFound("knowledge", "Diesen Eintrag gibt es nicht.")


# --- Lesen ----------------------------------------------------------------------

@router.get("", response_model=ListEnvelope[KnowledgeListOut])
def list_entries(
    user: Reader,
    db: Db,
    kind: Literal["rule", "topic", "template"] | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=knowledge_service.MAX_LIST),
):
    """Inhaltsverzeichnis ohne Texte. Im Browser auch Einträge, die bisher nur
    ein Vorschlag sind; dazu immer die Zahl offener Vorschläge."""
    browser = _browser(user)
    items, total = knowledge_service.list_items(
        db, user.id, kind=kind, only_active=not browser, offset=offset, limit=limit
    )
    data = KnowledgeListOut(
        items=[entry_out(db, i.entry, browser=browser) for i in items],
        pending_count=knowledge_service.pending_count(db, user.id),
    )
    return ListEnvelope(data=data, meta=page_meta(total, limit, offset))


@router.get("/{entry_id}", response_model=Envelope[KnowledgeEntryOut])
def get_entry(entry_id: int, user: Reader, db: Db):
    entry = knowledge_service.get_entry(db, user.id, entry_id)
    _visible(entry, user)
    return envelope(entry_out(db, entry, browser=_browser(user), with_body=True))


@router.get("/{entry_id}/versions", response_model=Envelope[list[KnowledgeVersionOut]])
def list_versions(entry_id: int, user: Reader, db: Db):
    """Fassungen mit Herkunft, ohne Text. Tokens sehen nur, was gegolten hat."""
    entry = knowledge_service.get_entry(db, user.id, entry_id)
    _visible(entry, user)
    rows = knowledge_service.versions(db, entry)
    if not _browser(user):
        rows = [r for r in rows if knowledge_service.was_valid(r)]
    return envelope([version_out(r) for r in rows])


@router.get("/{entry_id}/versions/{version}", response_model=Envelope[KnowledgeVersionOut])
def get_version(entry_id: int, version: int, user: Reader, db: Db):
    entry = knowledge_service.get_entry(db, user.id, entry_id)
    _visible(entry, user)
    row = knowledge_service.version_row(db, entry, version)
    if row is None or (not _browser(user) and not knowledge_service.was_valid(row)):
        raise AppError(404, "VERSION_NOT_FOUND", "Diese Version gibt es nicht (mehr).")
    out = version_out(row, with_body=True)
    if entry.kind == "template":
        page = knowledge_service.template_page(db, entry)
        out.html = knowledge_service.page_version_html(page, row.page_version)
    return envelope(out)


# --- Schreiben (auch per Token) ------------------------------------------------------

@router.post("", response_model=Envelope[KnowledgeWriteOut], status_code=201)
def create_entry(payload: KnowledgeCreate, user: Writer, db: Db):
    if payload.kind == "template":
        w = knowledge_service.create_template(
            db, user.user, key=payload.key, title=payload.title, use_when=payload.use_when,
            html=payload.html, origin=_origin(db, user),
        )
    else:
        if payload.html is not None:
            raise ValidationError("HTML gibt es nur bei Vorlagen.", field="html")
        w = knowledge_service.create(
            db, user.user, kind=payload.kind, key=payload.key, title=payload.title,
            use_when=payload.use_when, body=payload.body, origin=_origin(db, user),
        )
    return envelope(_written(db, w, browser=_browser(user)))


@router.put("/{entry_id}", response_model=Envelope[KnowledgeWriteOut])
def update_entry(entry_id: int, payload: KnowledgeUpdate, user: Writer, db: Db):
    entry = knowledge_service.get_entry(db, user.id, entry_id, lock=True)
    if entry.kind == "template":
        if payload.body is not None:
            raise ValidationError("Eine Vorlage bekommt HTML, keinen Text.", field="body")
        w = knowledge_service.update_template(
            db, user.user, entry, expected_version=payload.expected_version,
            title=payload.title, use_when=payload.use_when, html=payload.html,
            origin=_origin(db, user),
        )
    else:
        if payload.html is not None:
            raise ValidationError("HTML gibt es nur bei Vorlagen.", field="html")
        w = knowledge_service.update(
            db, user.user, entry, expected_version=payload.expected_version,
            title=payload.title, use_when=payload.use_when, body=payload.body,
            origin=_origin(db, user),
        )
    return envelope(_written(db, w, browser=_browser(user)))


@router.post("/{entry_id}/rollback", response_model=Envelope[KnowledgeWriteOut])
def rollback_entry(
    entry_id: int, payload: KnowledgeRollback, request: Request, user: Writer, db: Db
):
    entry = knowledge_service.get_entry(db, user.id, entry_id, lock=True)
    w = knowledge_service.rollback(db, entry, payload.version, origin=_origin(db, user))
    _audit(db, request, user, "knowledge.rollback", entry, payload.version)
    return envelope(_written(db, w, browser=_browser(user)))


# --- Entscheiden (nur Browser) -----------------------------------------------------------

@router.post("/{entry_id}/accept", response_model=Envelope[KnowledgeEntryOut])
def accept_entry(entry_id: int, request: Request, user: Browser, db: Db):
    entry = knowledge_service.get_entry(db, user.id, entry_id, lock=True)
    row = knowledge_service.accept(db, entry)
    _audit(db, request, user, "knowledge.accept", entry, row.version)
    db.commit()
    return envelope(entry_out(db, entry, browser=True, with_body=True))


@router.post("/{entry_id}/reject", status_code=204)
def reject_entry(entry_id: int, request: Request, user: Browser, db: Db):
    entry = knowledge_service.get_entry(db, user.id, entry_id, lock=True)
    version = entry.pending_version
    _audit(db, request, user, "knowledge.reject", entry, version)
    knowledge_service.reject(db, entry)
    db.commit()
    return Response(status_code=204)


@router.delete("/{entry_id}", status_code=204)
def delete_entry(entry_id: int, request: Request, user: Browser, db: Db):
    """Endgültig, mit allen Fassungen (W3). Eine Vorlage kommt mit ihrer
    Seite in den Papierkorb und lässt sich dort zurückholen."""
    entry = knowledge_service.get_entry(db, user.id, entry_id, lock=True)
    _audit(db, request, user, "knowledge.delete", entry, entry.active_version)
    if entry.kind == "template":
        knowledge_service.trash_template(db, entry)
    else:
        knowledge_service.delete(db, entry)
    db.commit()
    return Response(status_code=204)


# --- Wissensblöcke einfügen (nur Browser) ------------------------------------------

@router.post("/import-block", response_model=Envelope[KnowledgeImportOut])
def import_block(payload: KnowledgeImportIn, request: Request, user: Browser, db: Db):
    """Wissensblöcke aus einem KI-Chat: Vorschau (``dry_run``) oder Speichern.
    Gespeichert wird mit Herkunft „Wissensblock“; die Prüfregel gilt."""
    blocks = knowledge_service.parse_blocks(payload.text)
    rows = knowledge_service.import_blocks(db, user.user, blocks, dry_run=payload.dry_run)
    saved = sum(1 for r in rows if r.get("status"))
    if not payload.dry_run:
        audit.write(
            db, action="knowledge.import", actor_user_id=user.id, target_type="user",
            target_id=user.id, payload={"blocks": len(rows), "saved": saved}, request=request,
        )
        db.commit()
    return envelope(KnowledgeImportOut(
        dry_run=payload.dry_run, blocks=[KnowledgeImportRow(**r) for r in rows], saved=saved,
    ))


# --- Markdown-Export (nur Browser, auch wenn Mein Wissen aus ist) ---------------------

export_router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])


@export_router.get("/export")
def export_markdown(user: Browser, db: Db):
    """ZIP mit Hausregeln, Themen und Vorlagen als Markdown/HTML (§9.9). Geht
    auch bei abgeschaltetem Speicher, damit niemand seine Daten verliert."""
    from datetime import date

    data = knowledge_service.export_markdown_zip(db, user.id)
    name = f"mein-wissen-{date.today().isoformat()}.zip"
    return Response(
        content=data, media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


# --- Seite als Vorlage (``/api/v1/pages/{id}/as-template``) ------------------------

pages_router = APIRouter(prefix="/api/v1/pages", tags=["knowledge"])


@pages_router.post(
    "/{page_id}/as-template", response_model=Envelope[KnowledgeWriteOut], status_code=201,
    dependencies=[Depends(_guard), Depends(require_scope("pages:read"))],
)
def page_as_template(
    page_id: int, payload: KnowledgeFromPage, request: Request, user: Writer, db: Db
):
    """Kopie der aktiven Version einer eigenen HTML-Seite als Vorlage. Das
    Original und seine Freigaben bleiben, wie sie sind."""
    from ..models import Page

    page = db.get(Page, page_id)
    if page is None or page.user_id != user.id or page.deleted_at is not None:
        raise NotFound("page", "Diese Seite gibt es nicht.")
    w = knowledge_service.create_template_from_page(
        db, user.user, page, key=payload.key, title=payload.title,
        use_when=payload.use_when, origin=_origin(db, user),
    )
    _audit(db, request, user, "knowledge.template_from_page", w.entry, w.version.version)
    return envelope(_written(db, w, browser=_browser(user)))
