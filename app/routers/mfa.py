"""Zwei-Faktor-Anmeldung (TOTP) für den Admin-Bereich — Self-Service und Step-up.

Abläufe:

- ``GET /api/v1/me/2fa`` — Status (ohne Secret, ohne Codes)
- ``POST /api/v1/me/2fa/setup`` — neues Secret (angefangen), QR und Schlüssel
- ``POST /api/v1/me/2fa/confirm`` — mit Code bestätigen, einmal 10 Codes
- ``POST /api/v1/me/2fa/recovery-codes`` — neue Codes (alte ungültig)
- ``DELETE /api/v1/me/2fa`` — abschalten (nicht bei Pflicht)
- ``POST /api/v1/auth/2fa/verify`` — Step-up für den Admin-Bereich

Alles nur mit Browser-Sitzung (``cookie_only``) und CSRF. Lehrkräfte können
2FA vorerst nicht einrichten (E6).

Hinweis: ``from __future__ import annotations`` ist hier NICHT aktiv — wie in
``routers/auth.py`` bricht slowapis ``@limiter.limit`` sonst die Auflösung
der Pydantic-Schemas.
"""
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, cookie_only
from ..exceptions import AppError, Forbidden, ValidationError
from ..schemas import Envelope, envelope
from ..schemas.mfa import (
    MfaRecoveryCodesOut,
    MfaSetupIn,
    MfaSetupOut,
    MfaStatusOut,
    MfaVerifyIn,
    MfaVerifyOut,
)
from ..services import audit, mfa, throttle
from ..services import settings as settings_repo
from ..services.crypto import verify_password

router = APIRouter(tags=["2fa"])


def _per_account(what: str, amount: int, user: CurrentUser) -> None:
    """Grenze je Konto in 5 Minuten — nicht je Adresse: Hinter einer
    Schul-Adresse sitzen mehrere Admins, und Raten von vielen Adressen aus
    trifft so trotzdem dasselbe Konto."""
    throttle.hit_const(
        amount, 300, f"mfa-{what}", str(user.id), subject=("user", str(user.id))
    )


def _ensure_available(db: Session, user: CurrentUser) -> None:
    """Einrichten nur für Admins und nur, wenn die Richtlinie nicht ``off`` ist.

    Ausnahme: Superadmins dürfen immer (``mfa.available_for``).
    """
    if not user.is_admin:
        raise Forbidden("Die Zwei-Faktor-Anmeldung gibt es vorerst nur für Admins.")
    if not mfa.available_for(db, user.user):
        raise AppError(
            409,
            "MFA_POLICY_OFF",
            "Die Zwei-Faktor-Anmeldung ist auf dieser Instanz ausgeschaltet.",
        )


def _confirmed_or_409(db: Session, user: CurrentUser):
    row = mfa.confirmed_totp(db, user.id)
    if row is None:
        raise AppError(
            409, "MFA_NOT_ENABLED", "Die Zwei-Faktor-Anmeldung ist nicht eingerichtet."
        )
    return row


def _check_code_or_recovery(db: Session, user: CurrentUser, row, payload: MfaVerifyIn, request: Request) -> str:
    """TOTP- oder Wiederherstellungscode prüfen; liefert die Methode."""
    if payload.code and payload.code.strip():
        mfa.check_totp(db, user.user, row, payload.code, request)
        return "totp"
    if payload.recovery_code and payload.recovery_code.strip():
        mfa.check_recovery_code(db, user.user, row, payload.recovery_code, request)
        return "recovery"
    raise ValidationError("Bitte einen Code eingeben.", field="code")


@router.get("/api/v1/me/2fa", response_model=Envelope[MfaStatusOut])
def status(
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Status der eigenen Zwei-Faktor-Anmeldung — nie Secret oder Codes."""
    pol = mfa.policy(db, user.user.role)
    row = mfa.load_totp(db, user.id)
    enabled = row is not None and row.confirmed_at is not None
    sess = mfa.load_session(db, user.session_token)
    verified_until = sess.mfa_valid_until if mfa.session_verified(sess) else None
    locked = row.locked_until if row is not None and row.locked_until and row.locked_until > mfa.now() else None
    return envelope(
        MfaStatusOut(
            enabled=enabled,
            pending=row is not None and row.confirmed_at is None,
            confirmed_at=row.confirmed_at if enabled else None,
            recovery_left=mfa.recovery_left(db, user.id) if enabled else 0,
            policy=pol,
            required_for_me=mfa.required_for(db, user.user, pol),
            available=mfa.available_for(db, user.user),
            update_right=user.is_superadmin,
            has_password=user.user.password_hash is not None,
            verified_until=verified_until,
            locked_until=locked,
        )
    )


@router.post("/api/v1/me/2fa/setup", response_model=Envelope[MfaSetupOut])
def setup(
    request: Request,
    payload: MfaSetupIn,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Neues Secret anlegen (angefangen). Klartext genau hier, genau einmal."""
    _per_account("setup", 5, user)
    _ensure_available(db, user)
    if mfa.confirmed_totp(db, user.id) is not None:
        raise AppError(
            409,
            "MFA_ALREADY_ENABLED",
            "Die Zwei-Faktor-Anmeldung ist schon eingerichtet. Zum Neueinrichten "
            "erst abschalten.",
        )
    if user.user.password_hash is not None:
        if not payload.password or not verify_password(payload.password, user.user.password_hash):
            raise ValidationError("Das Passwort ist falsch.", field="password")
    issuer = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    data = mfa.start_setup(db, user.user, issuer)
    db.commit()
    return envelope(MfaSetupOut(otpauth_uri=data.otpauth_uri, secret=data.secret_grouped, qr=data.qr_png))


@router.post("/api/v1/me/2fa/confirm", response_model=Envelope[MfaRecoveryCodesOut])
def confirm(
    request: Request,
    payload: MfaVerifyIn,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Einrichtung mit dem ersten Code bestätigen; liefert einmal 10 Codes."""
    _per_account("confirm", 10, user)
    _ensure_available(db, user)
    row = mfa.load_totp(db, user.id)
    if row is None or row.confirmed_at is not None:
        raise AppError(
            409, "MFA_SETUP_MISSING", "Bitte die Einrichtung zuerst neu beginnen."
        )
    if not payload.code or not payload.code.strip():
        raise ValidationError("Bitte den Code aus der App eingeben.", field="code")
    mfa.check_totp(db, user.user, row, payload.code, request)
    row.confirmed_at = mfa.now()
    codes = mfa.new_recovery_codes(db, user.id)
    mfa.mark_verified(db, mfa.load_session(db, user.session_token))
    audit.write(
        db,
        action="user.2fa.enabled",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        request=request,
    )
    db.commit()
    return envelope(MfaRecoveryCodesOut(recovery_codes=codes, confirmed_at=row.confirmed_at))


@router.post("/api/v1/me/2fa/recovery-codes", response_model=Envelope[MfaRecoveryCodesOut])
def regenerate_recovery_codes(
    request: Request,
    payload: MfaVerifyIn,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Neue Wiederherstellungscodes — nur mit gültigem Code aus der App."""
    _per_account("recovery", 10, user)
    row = _confirmed_or_409(db, user)
    if not payload.code or not payload.code.strip():
        raise ValidationError("Bitte den Code aus der App eingeben.", field="code")
    mfa.check_totp(db, user.user, row, payload.code, request)
    codes = mfa.new_recovery_codes(db, user.id)
    audit.write(
        db,
        action="user.2fa.recovery_regenerated",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        request=request,
    )
    db.commit()
    return envelope(MfaRecoveryCodesOut(recovery_codes=codes, confirmed_at=row.confirmed_at))


@router.delete("/api/v1/me/2fa", status_code=204)
def disable(
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
    payload: Optional[MfaVerifyIn] = None,
):
    """Eigene Zwei-Faktor-Anmeldung abschalten (Code oder Wiederherstellungscode)."""
    _per_account("disable", 10, user)
    row = mfa.load_totp(db, user.id)
    if row is not None and row.confirmed_at is None:
        # Nur angefangen: ohne Code verwerfen.
        mfa.remove(db, user.id)
        db.commit()
        return Response(status_code=204)
    row = _confirmed_or_409(db, user)
    if mfa.required_for(db, user.user):
        raise AppError(
            409,
            "MFA_REQUIRED_BY_POLICY",
            "Die Zwei-Faktor-Anmeldung ist für dein Konto Pflicht und lässt sich "
            "nicht abschalten.",
        )
    method = _check_code_or_recovery(db, user, row, payload or MfaVerifyIn(), request)
    mfa.remove(db, user.id)
    audit.write(
        db,
        action="user.2fa.disabled",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"method": method},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/api/v1/auth/2fa/verify", response_model=Envelope[MfaVerifyOut])
def verify(
    request: Request,
    payload: MfaVerifyIn,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Step-up: Sitzung für den Admin-Bereich bestätigen."""
    _per_account("verify", 5, user)
    row = _confirmed_or_409(db, user)
    method = _check_code_or_recovery(db, user, row, payload, request)
    valid_until = mfa.mark_verified(db, mfa.load_session(db, user.session_token))
    audit.write(
        db,
        action="user.2fa.verified",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"method": method},
        request=request,
    )
    left = mfa.recovery_left(db, user.id)
    db.commit()
    return envelope(MfaVerifyOut(valid_until=valid_until, recovery_left=left))
