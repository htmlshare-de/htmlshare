"""Authentifizierungs-Endpunkte: Login, Logout, Password-Change, Invite, Reset.

Hinweis: ``from __future__ import annotations`` ist hier NICHT aktiv, weil
slowapi's @limiter.limit-Wrapper sonst die Forward-Ref-Auflösung von
Pydantic-Schemas in der Login-Funktion bricht (PydanticUndefinedAnnotation).
"""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import CurrentUser, require_browser_session
from ..exceptions import AppError, NotFound, Unauthorized, ValidationError
from ..models import User, UserSession
from ..schemas import Envelope, envelope
from ..schemas.auth import LoginIn, PasswordChangeIn, PasswordSetIn
from ..schemas.user import UserOut
from ..services import audit, sessions as session_service, throttle, tokens as user_tokens
from ..services.crypto import (
    hash_password,
    needs_rehash,
    verify_password,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
public_router = APIRouter(tags=["auth"])  # /auth/invite/... ohne Prefix

templates = Jinja2Templates(directory="app/templates")
# Sitzungs-Mechanik liegt in ``services/sessions`` — die IServ-Anmeldung
# nutzt dieselbe.
SESSION_TTL_HOURS = session_service.SESSION_TTL_HOURS
_set_session_cookie = session_service.set_cookie
_create_session = session_service.create


# --- API: Login / Logout / Password ----------------------------------------

# Eine ganze Schule kommt von einer Adresse (Schul-NAT). Die Gesamtzahl je
# Adresse ist deshalb großzügig; knapp gezählt werden nur **falsche**
# Passwörter, je Adresse und Konto und je Konto über alle Adressen
# (services/throttle.py).
@router.post("/login", response_model=Envelope[UserOut])
def login(
    request: Request,
    payload: LoginIn,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Email + Passwort gegen Argon2 prüfen, Session-Cookie setzen.

    Login-Identifier ist die Email — siehe docs/adr/0002-email-as-username.md.
    """
    email_lc = payload.email.lower()
    ip = throttle.client_ip(request)
    account = email_lc[:254]
    throttle.hit_total(db, "limit_login_ip", ip)
    throttle.check_fails(db, "limit_login_fail", ip, account, wide=account)
    user = db.execute(
        select(User).where(
            func.lower(User.email) == email_lc, User.deleted_at.is_(None)
        )
    ).scalar_one_or_none()

    # Wegen Ablauf gesperrte Konten dürfen sich noch anmelden: Die Sitzung
    # öffnet nur die Abschiedsseite mit der Sicherung (deps.get_expired_user).
    if (
        user is None
        or user.password_hash is None
        or not (user.is_active or user.is_expired)
    ):
        audit.write(
            db,
            action="login.failed",
            payload={"email": email_lc, "reason": "not_found_or_inactive"},
            request=request,
        )
        db.commit()
        throttle.note_fail(db, "limit_login_fail", ip, account, wide=account)
        raise Unauthorized("E-Mail oder Passwort sind falsch.")

    if not verify_password(payload.password, user.password_hash):
        audit.write(
            db,
            action="login.failed",
            payload={"email": email_lc, "reason": "wrong_password"},
            request=request,
        )
        db.commit()
        throttle.note_fail(db, "limit_login_fail", ip, account, wide=account)
        raise Unauthorized("E-Mail oder Passwort sind falsch.")

    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(payload.password)

    token = _create_session(db, user, request)
    audit.write(
        db,
        action="login.success",
        actor_user_id=user.id,
        request=request,
    )
    db.commit()

    _set_session_cookie(response, token)
    return envelope(UserOut.model_validate(user))


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Session-Cookie löschen und DB-Eintrag invalidieren."""
    token = request.cookies.get("session")
    if token:
        db.execute(
            UserSession.__table__.delete().where(UserSession.token == token)
        )
        db.commit()
    response.delete_cookie("session", path="/")
    return Response(status_code=204)


@router.post("/password-change", response_model=Envelope[UserOut])
def password_change(
    payload: PasswordChangeIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(require_browser_session)],
    db: Annotated[Session, Depends(get_db)],
):
    """Self-Service-Passwortwechsel."""
    if user.user.password_hash is None or not verify_password(
        payload.current_password, user.user.password_hash
    ):
        raise ValidationError("Aktuelles Passwort ist falsch.", field="current_password")
    if payload.new_password == payload.current_password:
        raise ValidationError(
            "Neues Passwort muss sich vom alten unterscheiden.", field="new_password"
        )

    user.user.password_hash = hash_password(payload.new_password)
    user.user.must_change_pw = False
    audit.write(
        db,
        action="user.password.changed",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"self_service": True},
        request=request,
    )
    db.commit()
    return envelope(UserOut.model_validate(user.user))


# --- Public: Invite + Reset (HTML + Form-POST) ------------------------------

@public_router.get("/auth/invite/{token}", response_class=HTMLResponse)
def invite_form(token: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    """Render Passwort-Setzen-Form für eine gültige Einladung."""
    return _render_token_form(token, "invite", request, db)


@public_router.post("/auth/invite/{token}")
def invite_redeem(
    token: str,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    password: Annotated[str, Form(min_length=10, max_length=200)],
):
    """Löse eine Einladung ein und logge den User direkt ein."""
    return _redeem(
        token,
        "invite",
        request,
        response,
        db,
        password,
        auto_login=True,
        audit_action="token.invite.redeemed",
    )


@public_router.get("/auth/reset/{token}", response_class=HTMLResponse)
def reset_form(token: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    """Render Passwort-Setzen-Form für einen gültigen Reset-Token."""
    return _render_token_form(token, "password_reset", request, db)


@public_router.post("/auth/reset/{token}")
def reset_redeem(
    token: str,
    request: Request,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
    password: Annotated[str, Form(min_length=10, max_length=200)],
    email: Annotated[str, Form()] = "",
):
    """Setze neues Passwort. Kein Auto-Login (User muss bewusst einloggen).

    Ausnahme Rettungs-Link (ADR 0006): Für ein Konto ohne E-Mail fragt das
    Formular die Adresse mit ab und meldet danach direkt an — die Person
    hätte sonst nach dem Speichern keinen Weg zurück in die Sitzung.
    """
    return _redeem(
        token,
        "password_reset",
        request,
        response,
        db,
        password,
        auto_login=False,
        audit_action="token.reset.redeemed",
        email=email,
    )


# --- Helper -----------------------------------------------------------------

def _render_token_form(
    token: str, kind: str, request: Request, db: Session
) -> HTMLResponse:
    """Prüfe Token-Gültigkeit ohne ihn zu invalidieren, render dann Form."""
    from ..services.crypto import sha256_hex
    from ..models import UserToken

    row = db.execute(
        select(UserToken).where(UserToken.token_hash == sha256_hex(token))
    ).scalar_one_or_none()
    settings = get_settings()
    if (
        row is None
        or row.kind != kind
        or row.used_at is not None
        or row.expires_at <= datetime.now(timezone.utc)
    ):
        return templates.TemplateResponse(
            "auth/invalid_token.html",
            {"request": request, "settings": settings, "kind": kind},
            status_code=410,
        )
    user = db.get(User, row.user_id)
    template = "auth/invite.html" if kind == "invite" else "auth/reset.html"
    return templates.TemplateResponse(
        template,
        {"request": request, "settings": settings, "user": user, "token": token},
    )


def _redeem(
    token: str,
    kind: str,
    request: Request,
    response: Response,
    db: Session,
    password: str,
    *,
    auto_login: bool,
    audit_action: str,
    email: str = "",
):
    row = user_tokens.redeem(db, plain=token, kind=kind)
    if row is None:
        raise NotFound("token", "Dieser Link ist abgelaufen oder ungültig.")
    user = db.get(User, row.user_id)
    if user is None or user.deleted_at is not None or not (user.is_active or user.is_expired):
        raise AppError(
            410,
            "USER_NOT_AVAILABLE",
            "Das zugehörige Konto ist nicht mehr verfügbar.",
        )

    if not user.email:
        from ..services import signup as signup_service

        email = (email or "").strip()
        if not email or "@" not in email:
            db.rollback()
            raise ValidationError(
                "Bitte eine E-Mail-Adresse angeben — sie ist künftig dein Anmeldename.",
                field="email",
            )
        try:
            signup_service.assert_email_free(db, email)
        except ValidationError:
            db.rollback()
            raise
        user.email = email
        auto_login = True
    user.password_hash = hash_password(password)
    user.must_change_pw = False
    audit.write(
        db,
        action=audit_action,
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        request=request,
    )

    if auto_login:
        token_cookie = _create_session(db, user, request)
        audit.write(db, action="login.success", actor_user_id=user.id, request=request)
        db.commit()
        # Cookie auf die *zurückgegebene* Antwort setzen: Gibt ein Endpoint
        # selbst ein Response-Objekt zurück, verwirft FastAPI die Header des
        # injizierten ``response`` — der Auto-Login ginge sonst verloren.
        redirect = RedirectResponse(url="/dashboard", status_code=303)
        _set_session_cookie(redirect, token_cookie)
        return redirect

    db.commit()
    return RedirectResponse(url="/anmelden?reset=ok", status_code=303)
