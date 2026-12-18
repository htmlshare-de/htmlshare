"""Feedback-Knopf — ``POST /api/v1/feedback``.

Nur mit Browser-Anmeldung: Feedback ist eine menschliche Nachricht, kein
API-Vorgang; API-Tokens bekommen 403. Die Logik liegt in
``services.feedback``. Die Mail geht **in der Anfrage** raus (Entscheidung
D), damit das Modal Erfolg oder Fehler sicher anzeigt und bei einem Fehler
den Inhalt behält.

Hinweis: ``from __future__ import annotations`` ist hier bewusst NICHT
aktiv — FastAPI muss ``UploadFile``/``Form`` zur Laufzeit auflösen.
"""

from typing import Annotated, Optional

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, get_current_user, require_feature
from ..exceptions import AppError
from ..schemas import envelope
from ..services import audit, mail
from ..services import feedback as svc

router = APIRouter(
    prefix="/api/v1",
    tags=["feedback"],
    dependencies=[Depends(require_feature("feature.feedback"))],
)


def _session_user(user: Annotated[CurrentUser, Depends(get_current_user)]) -> CurrentUser:
    if user.auth_method != "session":
        raise AppError(
            403, "SESSION_REQUIRED", "Feedback geht nur in der Browser-Anmeldung."
        )
    return user


async def _read(upload: UploadFile, limit: int, fld: str) -> svc.Upload:
    """Datei lesen, aber nie mehr als ``limit`` + 1 Byte in den Speicher holen."""
    data = await upload.read(limit + 1)
    if len(data) > limit:
        raise AppError(413, "FEEDBACK_TOO_LARGE", "Eine Datei ist zu groß.", fld)
    return svc.Upload(data=data, name=upload.filename or "")


@router.post("/feedback")
async def send_feedback(
    request: Request,
    user: Annotated[CurrentUser, Depends(_session_user)],
    db: Annotated[Session, Depends(get_db)],
    text: str = Form(""),
    kind: Optional[str] = Form(None),
    page_path: str = Form(""),
    viewport: str = Form(""),
    audio_seconds: Optional[int] = Form(None),
    images: list[UploadFile] = File(default=[]),
    audio: Optional[UploadFile] = File(None),
):
    svc.ensure_enabled(db)
    svc.rate_limit(user.id)
    if len(images) > svc.MAX_IMAGES:
        raise AppError(413, "FEEDBACK_TOO_LARGE",
                       f"Höchstens {svc.MAX_IMAGES} Bilder je Feedback.", "images")
    sub = svc.Submission(
        kind=kind or None,
        text=text,
        page_path=page_path,
        viewport=viewport,
        user_agent=request.headers.get("user-agent", ""),
        images=[await _read(f, svc.MAX_IMAGE_BYTES, "images") for f in images if f.filename or f.size],
        audio=await _read(audio, svc.MAX_AUDIO_BYTES, "audio") if audio is not None else None,
        audio_seconds=audio_seconds,
    )
    if sub.audio is not None and not sub.audio.data:
        sub.audio = None
    svc.validate(sub)
    try:
        ctx = await svc.send(db, user.user, sub)
    except mail.MailNotConfigured as exc:
        raise AppError(
            503, "MAIL_NOT_CONFIGURED",
            "Der Mailversand ist auf dieser Instanz nicht eingerichtet. Feedback kann gerade nicht verschickt werden.",
        ) from exc
    except mail.MailHeld as exc:
        raise AppError(
            503, "MAIL_HELD",
            "Heute können keine weiteren Mails verschickt werden. Bitte versuche es morgen noch einmal.",
        ) from exc
    except mail.MailSendFailed as exc:
        raise AppError(
            503, "MAIL_FAILED",
            "Das Feedback konnte gerade nicht verschickt werden. Bitte versuche es in ein paar Minuten noch einmal.",
        ) from exc
    audit.write(
        db,
        action="feedback.sent",
        actor_user_id=user.id,
        payload={
            "kind": sub.kind,
            "images": ctx["images"],
            "audio": ctx["audio"],
            "bytes": sum(len(i.data) for i in sub.images) + (len(sub.audio.data) if sub.audio else 0),
            "text_chars": len(sub.text),
        },
        request=request,
    )
    db.commit()
    return envelope({"sent": True})
