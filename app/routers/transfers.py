"""Versand an Kolleg:innen (Postkorb) — ``/api/v1/transfers`` + Empfängerliste.

Nur mit Browser-Sitzung: Senden und Annehmen sind menschliche
Entscheidungen, API-Tokens bekommen hier 403. Unbeteiligte sehen fremde
Sendungen als 404. Die Logik liegt in ``services.transfers``.

Hinweis: ``from __future__ import annotations`` ist hier bewusst NICHT
aktiv — ``_session_only`` baut die Dependency als Closure, deren
Annotation (``Depends(inner)``) FastAPI sonst nicht auflösen kann.
"""

from typing import Annotated, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, require_feature, require_scope
from ..exceptions import AppError
from ..models import Transfer, TransferPackage, User
from ..models.content import TRANSFER_STATUSES
from ..schemas import Envelope, envelope
from ..schemas.import_zip import ImportSummary
from ..schemas.transfer import (
    InboxCount,
    PersonOut,
    TransferAccept,
    TransferCreate,
    TransferOut,
    TransferTreeNode,
)
from ..services import transfers as svc

router = APIRouter(prefix="/api/v1", tags=["transfers"], dependencies=[Depends(require_feature("feature.transfers"))])


def _session_only(scope: str):
    inner = require_scope(scope)

    def _dep(user: Annotated[CurrentUser, Depends(inner)]) -> CurrentUser:
        if user.auth_method != "session":
            raise AppError(
                403, "SESSION_REQUIRED",
                "Der Postkorb ist nur in der Browser-Anmeldung verfügbar.",
            )
        return user

    return _dep


Reader = Annotated[CurrentUser, Depends(_session_only("transfers:read"))]
Writer = Annotated[CurrentUser, Depends(_session_only("transfers:write"))]
DB = Annotated[Session, Depends(get_db)]


def _person(u: User | None) -> PersonOut:
    if u is None:
        return PersonOut(id=0, display_name="Gelöschtes Konto")
    return PersonOut(id=u.id, display_name=u.display_name)


def _out(db: Session, rows: list[Transfer], viewer_id: int) -> list[TransferOut]:
    if not rows:
        return []
    user_ids = {r.sender_id for r in rows} | {r.recipient_id for r in rows}
    users = {u.id: u for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars()}
    pkg_ids = {r.package_id for r in rows}
    pkgs = {
        p.id: p
        for p in db.execute(select(TransferPackage).where(TransferPackage.id.in_(pkg_ids))).scalars()
    }
    out = []
    for r in rows:
        p = pkgs[r.package_id]
        result = r.result if (r.result and viewer_id == r.recipient_id) else {}
        out.append(
            TransferOut(
                id=r.id, status=r.status, title=p.title,
                page_count=p.page_count, folder_count=p.folder_count, size_bytes=p.size_bytes,
                note=r.note,
                sender=_person(users.get(r.sender_id)),
                recipient=_person(users.get(r.recipient_id)),
                created_at=r.created_at, expires_at=r.expires_at, decided_at=r.decided_at,
                root_folder_ids=result.get("root_folder_ids", []),
                root_page_ids=result.get("root_page_ids", []),
            )
        )
    return out


@router.get("/users/directory", response_model=Envelope[list[PersonOut]])
def user_directory(
    user: Writer, db: DB, q: Annotated[str, Query(max_length=100)] = "",
):
    """Empfängerliste: aktive Kolleg:innen, nur Namen (ohne E-Mail), max. 20 Treffer."""
    svc.require_enabled(db)
    return envelope([_person(u) for u in svc.directory(db, user.user, q)])


@router.post("/transfers", response_model=Envelope[list[TransferOut]], status_code=201)
def send_transfer(
    body: TransferCreate,
    request: Request,
    background: BackgroundTasks,
    user: Writer,
    db: DB,
    _pages: Annotated[CurrentUser, Depends(require_scope("pages:read"))],
    _folders: Annotated[CurrentUser, Depends(require_scope("folders:read"))],
):
    """Auswahl als Schnappschuss an eine oder mehrere Personen senden."""
    rows = svc.send(
        db, user,
        page_ids=body.page_ids, folder_ids=body.folder_ids,
        recipient_ids=body.recipient_ids, note=body.note, request=request,
    )
    db.commit()
    background.add_task(svc.notify_recipients, [r.id for r in rows])
    return envelope(_out(db, rows, user.id))


@router.get("/transfers/inbox", response_model=Envelope[list[TransferOut]])
def list_inbox(user: Reader, db: DB, status: str = "pending"):
    """Eingang, standardmäßig nur offene Sendungen; ``?status=`` (leer) für alle."""
    if status and status not in TRANSFER_STATUSES:
        raise AppError(422, "FIELD_INVALID", "Unbekannter Status.", field="status")
    svc.expire_overdue(db)
    db.commit()
    return envelope(_out(db, svc.inbox(db, user.id, status or None), user.id))


@router.get("/transfers/inbox/count", response_model=Envelope[InboxCount])
def inbox_count(user: Reader, db: DB):
    """Offene Sendungen an mich (Zähler in der Navigation) und von mir (zurückziehbar)."""
    if not svc.is_enabled(db):
        return envelope(InboxCount(pending=0, sent_pending=0))
    return envelope(InboxCount(
        pending=svc.pending_count(db, user.id),
        sent_pending=svc.sent_pending_count(db, user.id),
    ))


@router.get("/transfers/sent", response_model=Envelope[list[TransferOut]])
def list_sent(user: Reader, db: DB):
    svc.expire_overdue(db)
    db.commit()
    return envelope(_out(db, svc.sent(db, user.id), user.id))


@router.get("/transfers/{transfer_id}/manifest", response_model=Envelope[list[TransferTreeNode]])
def transfer_manifest(transfer_id: int, user: Reader, db: DB):
    """Struktur der Sendung (Ordner und Seitentitel) zur Ansicht vor dem Annehmen."""
    return envelope(svc.manifest_tree(db, user.id, transfer_id))


@router.post("/transfers/{transfer_id}/accept", response_model=Envelope[ImportSummary])
def accept_transfer(
    transfer_id: int,
    body: TransferAccept,
    request: Request,
    user: Writer,
    db: DB,
    _pages: Annotated[CurrentUser, Depends(require_scope("pages:write"))],
):
    """Annehmen: eigene Kopie im gewählten Ordner (oder oberste Ebene) anlegen."""
    summary = svc.accept(db, user, transfer_id, target_folder_id=body.target_folder_id, request=request)
    db.commit()
    return envelope(summary)


@router.post("/transfers/{transfer_id}/decline", response_model=Envelope[TransferOut])
def decline_transfer(transfer_id: int, request: Request, user: Writer, db: DB):
    t = svc.decline(db, user, transfer_id, request=request)
    db.commit()
    return envelope(_out(db, [t], user.id)[0])


@router.post("/transfers/{transfer_id}/withdraw", response_model=Envelope[TransferOut])
def withdraw_transfer(transfer_id: int, request: Request, user: Writer, db: DB):
    """Zurückziehen — nur Absender:in, nur solange die Sendung offen ist."""
    t = svc.withdraw(db, user, transfer_id, request=request)
    db.commit()
    return envelope(_out(db, [t], user.id)[0])
