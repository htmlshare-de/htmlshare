"""Selbstregistrierung per Einladungscode (ADR 0006).

- ``public_router``: ``/auth/join`` (Code eintippen) und
  ``/auth/join/{code}`` (Formular + Einlösen). Nur wenn
  ``signup_codes_enabled`` an ist — sonst 404, damit eine Instanz ohne
  Einladungscodes nichts davon zeigt.
- ``admin_router``: Einladungen anlegen, auflisten, widerrufen, QR-Codes.
"""

import io
from typing import Annotated

import qrcode
from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, get_optional_user, require_permission
from ..exceptions import AppError, NotFound, ValidationError
from ..models import SignupCode, SignupInvite
from ..schemas import Envelope, envelope
from ..schemas.signup import (
    LandingCandidateOut,
    SignupAccountOut,
    SignupCodeOut,
    SignupInviteDetail,
    SignupInviteIn,
    SignupInviteOut,
)
from ..services import audit, group_settings, groups as groups_service, landing, signup
from ..services import sessions as session_service
from ..services import settings as settings_repo
from ..services import throttle

public_router = APIRouter(include_in_schema=False)
admin_router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

# Einladungscodes auch per
# Token mit Scope signups:admin (bei admin_api_enabled).
SIGNUP_ADMIN = require_permission("admin.signup_codes", scope="signups:admin")
INSTANCE_SETTINGS = require_permission("admin.settings", scope="settings:admin")
templates = Jinja2Templates(directory="app/templates")

# Eine Fortbildung sitzt hinter einer gemeinsamen Adresse (Schul-WLAN, NAT):
# Die ganze Gruppe löst ihren Code binnen weniger Minuten ein. Die Zahl der
# Konten begrenzt ohnehin die Einladung (``max_uses``); die Grenze hier bremst
# nur massenhaftes Ausprobieren. 10 je 10 Minuten sperrte ab der elften Person.


def _require_enabled(db: Session) -> None:
    # Ohne Code ist die Gruppe noch unbekannt: Es genügt, dass Einladungscodes
    # für die Instanz oder für irgendeine Gruppe an sind.
    if not signup.enabled_anywhere(db):
        raise NotFound("page", "Nicht gefunden.")


def _require_enabled_for(db: Session, invite) -> None:
    if not signup.enabled_for(db, invite):
        raise NotFound("page", "Nicht gefunden.")


def public_base(db: Session, request: Request) -> str:
    share_host = settings_repo.get_scalar(db, "share_host")
    if share_host:
        return f"https://{share_host}"
    return str(request.base_url).rstrip("/")


def join_url(db: Session, request: Request, plain: str) -> str:
    return f"{public_base(db, request)}/auth/join/{plain}"


def _ctx(request: Request, db: Session, **extra) -> dict:
    # Späte Einbindung: web.py importiert diesen Router nicht, wohl aber
    # umgekehrt — so bleibt das Branding (Name, Farbe, Fuß) an einer Stelle.
    from .web import _ctx as web_ctx

    return {**web_ctx(request, db), **extra}


# --- Öffentlich ------------------------------------------------------------

@public_router.get("/auth/join", response_class=HTMLResponse)
def join_enter(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    code: str | None = None,
):
    """Feld zum Eintippen eines Codes; mit ``?code=`` weiter zum Formular."""
    _require_enabled(db)
    if code:
        plain = signup.normalize(code)
        if plain:
            return RedirectResponse(url=f"/auth/join/{plain}", status_code=303)
    return templates.TemplateResponse("auth/join_enter.html", _ctx(request, db))


def _rejected(request: Request, db: Session, reason: str) -> HTMLResponse:
    return templates.TemplateResponse(
        "auth/join_invalid.html",
        _ctx(request, db, reason=reason, reason_text=signup.REASON_TEXT.get(reason, "")),
        status_code=410,
    )


def _form(
    request: Request,
    db: Session,
    code: str,
    invite: SignupInvite,
    *,
    error: str | None = None,
    field: str | None = None,
    values: dict | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    from ..services import legal

    terms = legal.get_current_terms(db)
    db.commit()  # Lazy-Seed der Nutzungsbedingungen
    return templates.TemplateResponse(
        "auth/join.html",
        _ctx(
            request,
            db,
            code=code,
            invite=invite,
            # Gruppen (ADR 0010, G5): das Formular nennt die Gruppe.
            group_name=(
                groups_service.name_of(db, invite.group_id)
                if groups_service.enabled(db) else None
            ),
            terms_text=terms.text,
            error=error,
            error_field=field,
            values=values or {},
        ),
        status_code=status_code,
    )


@public_router.get("/auth/join/{code}", response_class=HTMLResponse)
def join_form(
    code: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    _require_enabled(db)
    if user is not None:
        return templates.TemplateResponse(
            "auth/join_invalid.html",
            _ctx(request, db, reason="logged_in", reason_text=(
                "Du bist schon angemeldet. Um ein weiteres Konto anzulegen, "
                "melde dich zuerst ab."
            )),
            status_code=409,
        )
    try:
        _code, invite = signup.lookup(db, code)
    except signup.SignupRejected as exc:
        return _rejected(request, db, exc.reason)
    _require_enabled_for(db, invite)
    return _form(request, db, code, invite)


@public_router.post("/auth/join/{code}")
def join_submit(
    code: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    first_name: Annotated[str, Form()] = "",
    last_name: Annotated[str, Form()] = "",
    email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password_repeat: Annotated[str, Form()] = "",
    accept_terms: Annotated[str, Form()] = "",
):
    _require_enabled(db)
    throttle.hit_total(db, "limit_join_ip", throttle.client_ip(request))
    try:
        _code, invite = signup.lookup(db, code)
    except signup.SignupRejected as exc:
        return _rejected(request, db, exc.reason)
    _require_enabled_for(db, invite)

    values = {"first_name": first_name, "last_name": last_name, "email": email}
    try:
        if accept_terms != "1":
            raise ValidationError(
                "Bitte bestätige die Nutzungsbedingungen.", field="accept_terms"
            )
        reg = signup.validate_registration(
            db,
            first_name=first_name,
            last_name=last_name,
            email=email,
            password=password,
            password_repeat=password_repeat,
        )
        user = signup.redeem(db, code, reg)
    except ValidationError as exc:
        db.rollback()
        return _form(
            request, db, code, invite,
            error=exc.detail["message"], field=exc.detail["field"],
            values=values, status_code=422,
        )
    except signup.SignupRejected as exc:
        db.rollback()
        return _rejected(request, db, exc.reason)

    audit.write(
        db,
        action="signup.redeemed",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"invite_id": invite.id, "with_credentials": user.has_credentials},
        request=request,
    )
    token = session_service.create(db, user, request)
    audit.write(db, action="login.success", actor_user_id=user.id, request=request)
    db.commit()
    redirect = RedirectResponse(url="/dashboard", status_code=303)
    session_service.set_cookie(redirect, token, user)
    return redirect


# --- Admin -----------------------------------------------------------------

def _invite_out(invite: SignupInvite, group_name: str | None = None) -> dict:
    used = sum(c.used_count for c in invite.codes)
    capacity = sum(c.max_uses for c in invite.codes)
    return dict(
        id=invite.id,
        kind=invite.kind,
        label=invite.label,
        storage_mb=invite.storage_mb,
        expires_at=invite.expires_at,
        account_valid_until=invite.account_valid_until,
        created_at=invite.created_at,
        revoked_at=invite.revoked_at,
        status=signup.invite_status(invite),
        used=used,
        capacity=capacity,
        group_id=invite.group_id,
        group_name=group_name,
    )


def invite_visible(db: Session, actor: CurrentUser, invite: SignupInvite) -> bool:
    """Gruppen (ADR 0010): Einladungen fremder Gruppen sind unsichtbar."""
    if groups_service.can_see_all(db, actor.user):
        return True
    return actor.user.group_id is not None and invite.group_id == actor.user.group_id


def _load_invite(db: Session, invite_id: int, actor: CurrentUser) -> SignupInvite:
    invite = db.get(SignupInvite, invite_id)
    if invite is None or not invite_visible(db, actor, invite):
        raise NotFound("signup_invite", "Einladung nicht gefunden.")
    return invite


def _load_code(db: Session, code_id: int, actor: CurrentUser) -> SignupCode:
    code = db.get(SignupCode, code_id)
    if code is None or not invite_visible(db, actor, code.invite):
        raise NotFound("signup_code", "Code nicht gefunden.")
    return code


def invite_detail(db: Session, request: Request, invite: SignupInvite) -> SignupInviteDetail:
    return SignupInviteDetail(
        **_invite_out(invite, groups_service.name_of(db, invite.group_id)),
        codes=[
            SignupCodeOut(
                id=c.id,
                prefix=c.prefix,
                max_uses=c.max_uses,
                used_count=c.used_count,
                status=signup.code_status(c, invite),
                url=join_url(db, request, signup.plain_of(c)),
            )
            for c in invite.codes
        ],
        accounts=[
            SignupAccountOut(
                id=u.id,
                display_name=u.display_name,
                has_credentials=u.has_credentials,
                is_active=u.is_active,
                valid_until=u.valid_until,
                expired_at=u.expired_at,
                created_at=u.created_at,
            )
            for u in signup.accounts_of(db, invite.id)
        ],
    )


def _invite_group(
    db: Session, request: Request, actor: CurrentUser, payload: SignupInviteIn
) -> int | None:
    """Gruppe einer neuen Einladung (ADR 0010).

    Gebundene Konten laden immer in die eigene Gruppe ein. Wer alle Gruppen
    sieht, wählt eine oder legt mit ``new_group_name`` in derselben
    Transaktion eine neue an.
    """
    if payload.new_group_name is not None:
        if payload.group_id is not None:
            raise ValidationError(
                "Entweder eine vorhandene oder eine neue Gruppe, nicht beides.",
                field="new_group_name",
            )
        if not groups_service.enabled(db):
            raise AppError(
                404, "FEATURE_DISABLED", "Gruppen sind auf dieser Instanz ausgeschaltet."
            )
        if not groups_service.can_see_all(db, actor.user):
            raise AppError(403, "GROUP_FORBIDDEN", "Neue Gruppen legt nur ein Superadmin an.")
        group = groups_service.create(db, name=payload.new_group_name, actor_id=actor.id)
        audit.write(
            db,
            action="group.created",
            actor_user_id=actor.id,
            target_type="group",
            target_id=group.id,
            payload={"name": group.name, "slug": group.slug, "via": "signup_invite"},
            request=request,
        )
        return group.id
    return groups_service.for_new_account(db, actor, payload.group_id)


@admin_router.post("/signup-invites", response_model=Envelope[SignupInviteDetail], status_code=201)
def create_invite(
    payload: SignupInviteIn,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(SIGNUP_ADMIN)],
    db: Annotated[Session, Depends(get_db)],
):
    group_id = _invite_group(db, request, admin_user, payload)
    # Vorgabe der Gruppe, in die eingeladen wird.
    with group_settings.scope(db, group_id if groups_service.enabled(db) else None):
        storage_mb = payload.storage_mb or int(
            settings_repo.get_scalar(db, "signup_default_quota_mb", 25) or 25
        )
    invite, _issued = signup.create_invite(
        db,
        kind=payload.kind,
        label=payload.label,
        count=payload.count,
        storage_mb=storage_mb,
        expires_at=payload.expires_at,
        account_valid_until=payload.account_valid_until,
        created_by=admin_user.id,
        group_id=group_id,
    )
    audit.write(
        db,
        action="signup.invite.created",
        actor_user_id=admin_user.id,
        target_type="signup_invite",
        target_id=invite.id,
        payload={"kind": invite.kind, "count": payload.count, "label": invite.label},
        request=request,
        group_id=group_id,
    )
    db.commit()
    db.refresh(invite)
    return envelope(invite_detail(db, request, invite))


@admin_router.get("/signup-invites", response_model=Envelope[list[SignupInviteOut]])
def list_invites(
    _admin: Annotated[CurrentUser, Depends(SIGNUP_ADMIN)],
    db: Annotated[Session, Depends(get_db)],
    group: Annotated[str | None, Query(max_length=20)] = None,
):
    # Gruppen (ADR 0010): Einladungen der eigenen Gruppe, mit ``group=all`` alle.
    gid = groups_service.scope(db, _admin, group)
    stmt = select(SignupInvite).order_by(SignupInvite.created_at.desc(), SignupInvite.id.desc())
    if gid is not None:
        stmt = stmt.where(SignupInvite.group_id == gid)
    invites = db.execute(stmt).scalars().all()
    names = groups_service.names(db, [i.group_id for i in invites])
    return envelope(
        [SignupInviteOut(**_invite_out(i, names.get(i.group_id))) for i in invites]
    )


@admin_router.get("/signup-invites/{invite_id}", response_model=Envelope[SignupInviteDetail])
def get_invite(
    invite_id: int,
    request: Request,
    _admin: Annotated[CurrentUser, Depends(SIGNUP_ADMIN)],
    db: Annotated[Session, Depends(get_db)],
):
    return envelope(invite_detail(db, request, _load_invite(db, invite_id, _admin)))


@admin_router.post("/signup-invites/{invite_id}/revoke", response_model=Envelope[SignupInviteOut])
def revoke_invite(
    invite_id: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(SIGNUP_ADMIN)],
    db: Annotated[Session, Depends(get_db)],
):
    invite = _load_invite(db, invite_id, admin_user)
    signup.revoke_invite(db, invite)
    audit.write(
        db,
        action="signup.invite.revoked",
        actor_user_id=admin_user.id,
        target_type="signup_invite",
        target_id=invite.id,
        request=request,
        group_id=invite.group_id,
    )
    db.commit()
    return envelope(
        SignupInviteOut(**_invite_out(invite, groups_service.name_of(db, invite.group_id)))
    )


@admin_router.post("/signup-codes/{code_id}/revoke", response_model=Envelope[SignupCodeOut])
def revoke_code(
    code_id: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(SIGNUP_ADMIN)],
    db: Annotated[Session, Depends(get_db)],
):
    code = _load_code(db, code_id, admin_user)
    signup.revoke_code(db, code)
    audit.write(
        db,
        action="signup.code.revoked",
        actor_user_id=admin_user.id,
        target_type="signup_code",
        target_id=code.id,
        request=request,
        group_id=code.invite.group_id,
    )
    db.commit()
    return envelope(
        SignupCodeOut(
            id=code.id,
            prefix=code.prefix,
            max_uses=code.max_uses,
            used_count=code.used_count,
            status=signup.code_status(code, code.invite),
        )
    )


@admin_router.get("/signup-codes/{code_id}/qr.png")
def code_qr(
    code_id: int,
    request: Request,
    _admin: Annotated[CurrentUser, Depends(SIGNUP_ADMIN)],
    db: Annotated[Session, Depends(get_db)],
):
    code = _load_code(db, code_id, _admin)
    img = qrcode.make(join_url(db, request, signup.plain_of(code)), border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="image/png", headers={"Cache-Control": "private, no-store"}
    )


@admin_router.get("/landing-candidates", response_model=Envelope[list[LandingCandidateOut]])
def landing_candidates(
    admin_user: Annotated[CurrentUser, Depends(INSTANCE_SETTINGS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Eigene öffentliche Freigaben, die als Infoseite taugen."""
    return envelope(
        [
            LandingCandidateOut(share_id=c.share_id, label=c.label)
            for c in landing.candidates(db, admin_user.id)
        ]
    )
