"""Zwei-Faktor-Anmeldung (TOTP) für den Admin-Bereich — Step-up-Modell.

Entscheidungen:

- Geschützt wird alles hinter ``deps.require_admin``. Die Anmeldung selbst
  (Passwort, IServ, Einladung) bleibt unverändert; erst beim Betreten des
  Admin-Bereichs fragt ``enforce`` nach dem Code.
- Richtlinie ``admin_2fa_policy``: ``off`` (Standard, wie bisher),
  ``optional`` (wer 2FA eingerichtet hat, muss bestätigen), ``required``
  (jeder Admin muss einrichten). ``users.mfa_required`` wirkt bei
  ``optional`` wie ``required`` für das eine Konto.
- Die Bestätigung gilt je Sitzung ``admin_2fa_window_minutes`` (Standard
  30, 5–480) und verlängert sich mit jeder Admin-Anfrage gleitend,
  geschrieben höchstens einmal pro Minute.
- 5 Fehlversuche je Konto sperren für 15 Minuten (423 ``MFA_LOCKED``).
- Wiederherstellungscodes: 10 Stück, nur als SHA-256, je einmal gültig.

In Audit-Einträgen stehen nie Codes, Secrets oder Hashes.
"""
from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from cryptography.exceptions import InvalidTag
from fastapi import Request
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import User, UserRecoveryCode, UserSession, UserTotp
from . import audit, crypto
from . import settings as settings_repo

POLICIES = ("off", "optional", "required")
POLICY_DEFAULT = "off"
WINDOW_MIN = 5
WINDOW_MAX = 480
WINDOW_DEFAULT = 30
MAX_FAILURES = 5
LOCK_MINUTES = 15
RECOVERY_CODE_COUNT = 10
# Gleitende Verlängerung: höchstens ein Schreibzugriff pro Minute.
EXTEND_STEP = timedelta(minutes=1)

MSG_WRONG_CODE = "Der Code stimmt nicht oder ist abgelaufen."
MSG_LOCKED = "Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen."


def now() -> datetime:
    """Aktuelle Zeit (UTC) — eine Stelle, damit Tests die Uhr anhalten können."""
    return datetime.now(timezone.utc)


# --- Einstellungen ------------------------------------------------------------


STAFF_ROLES = ("admin", "superadmin")
POLICY_KEYS = {"admin": "admin_2fa_policy", "superadmin": "superadmin_2fa_policy"}


def policy(db: Session, role: str = "admin") -> str:
    """Richtlinie ``off``/``optional``/``required`` einer Rolle.

    Seit 2026-11-07 getrennt für Admins
    (``admin_2fa_policy``) und Superadmins (``superadmin_2fa_policy``).
    Unbekanntes zählt als ``off``.
    """
    key = POLICY_KEYS.get(role, "admin_2fa_policy")
    value = settings_repo.get_scalar(db, key, POLICY_DEFAULT)
    return value if value in POLICIES else POLICY_DEFAULT


def any_policy_on(db: Session) -> bool:
    return any(policy(db, r) != "off" for r in STAFF_ROLES)


def window_minutes(db: Session) -> int:
    """Gültigkeit der Bestätigung in Minuten, begrenzt auf 5–480."""
    try:
        value = int(settings_repo.get_scalar(db, "admin_2fa_window_minutes", WINDOW_DEFAULT))
    except (TypeError, ValueError):
        return WINDOW_DEFAULT
    return min(max(value, WINDOW_MIN), WINDOW_MAX)


# --- Zustand eines Kontos -----------------------------------------------------


def load_totp(db: Session, user_id: int) -> UserTotp | None:
    return db.get(UserTotp, user_id)


def confirmed_totp(db: Session, user_id: int) -> UserTotp | None:
    """Eingerichtete (bestätigte) Zwei-Faktor-Anmeldung oder ``None``."""
    row = load_totp(db, user_id)
    return row if row is not None and row.confirmed_at is not None else None


def enabled_user_ids(db: Session, user_ids: list[int]) -> set[int]:
    """Welche der Konten 2FA eingerichtet haben (für die Admin-Liste)."""
    if not user_ids:
        return set()
    rows = db.execute(
        select(UserTotp.user_id).where(
            UserTotp.user_id.in_(user_ids), UserTotp.confirmed_at.is_not(None)
        )
    ).scalars()
    return set(rows)


def required_for(db: Session, user: User, pol: str | None = None) -> bool:
    """Muss dieses Konto 2FA haben? Nur Admins/Superadmins, nie bei ``off``."""
    if user.role not in STAFF_ROLES:
        return False
    pol = pol or policy(db, user.role)
    if pol == "off":
        return False
    return pol == "required" or bool(user.mfa_required)


def available_for(db: Session, user: User) -> bool:
    """Darf dieses Konto 2FA einrichten?

    Admins bei Richtlinie ≠ ``off`` — Superadmins immer, denn für Updates und
    das Ernennen von Superadmins ist 2FA unabhängig von der Richtlinie Pflicht.
   Den Admin-Bereich selbst ändert das bei
    ``off`` nicht (``applies_to``).
    """
    if user.role == "superadmin":
        return True
    if user.role != "admin":
        return False
    return policy(db, "admin") != "off"


def applies_to(db: Session, user: User) -> str | None:
    """Was ``require_admin`` von diesem Konto verlangt.

    ``None`` = nichts (wie bisher), ``"verify"`` = Sitzung muss bestätigt
    sein, ``"enrol"`` = erst einrichten.
    """
    if user.role not in STAFF_ROLES:
        return None
    pol = policy(db, user.role)
    if pol == "off":
        return None
    if confirmed_totp(db, user.id) is not None:
        return "verify"
    if required_for(db, user, pol):
        return "enrol"
    return None


def session_verified(sess: UserSession | None, at: datetime | None = None) -> bool:
    if sess is None or sess.mfa_valid_until is None:
        return False
    return sess.mfa_valid_until > (at or now())


def load_session(db: Session, token: str | None) -> UserSession | None:
    if not token:
        return None
    return db.execute(
        select(UserSession).where(UserSession.token == token)
    ).scalar_one_or_none()


def mark_verified(db: Session, sess: UserSession | None) -> datetime | None:
    """Sitzung als bestätigt markieren (kein Commit)."""
    if sess is None:
        return None
    sess.mfa_valid_until = now() + timedelta(minutes=window_minutes(db))
    return sess.mfa_valid_until


def maybe_extend(db: Session, sess: UserSession) -> bool:
    """Gleitend verlängern — nur, wenn sich das Ende um mindestens 1 min verschiebt."""
    target = now() + timedelta(minutes=window_minutes(db))
    if sess.mfa_valid_until is not None and target - sess.mfa_valid_until < EXTEND_STEP:
        return False
    sess.mfa_valid_until = target
    return True


def is_self_verified(db: Session, user: User, session_token: str | None) -> bool:
    """Hat das Konto 2FA eingerichtet und diese Sitzung bestätigt?"""
    if confirmed_totp(db, user.id) is None:
        return False
    return session_verified(load_session(db, session_token))


POLICY_OFF_HINT = (
    "Die Zwei-Faktor-Anmeldung ist für den Admin-Bereich noch ausgeschaltet. "
    "Stelle unter Admin → Einstellungen, Karte „Zwei-Faktor-Anmeldung "
    "(Admin-Bereich)“, die Richtlinie zuerst auf „optional“. Danach erscheint "
    "im Profil die Karte zum Einrichten."
)


def ensure_policy_on(db: Session, role: str = "admin") -> None:
    """409 ``MFA_POLICY_OFF``: Pflicht je Konto ergibt bei ``off`` keinen Sinn.

    Bei ``off`` wirkt ``users.mfa_required`` nicht, und das Profil zeigt keine
    Karte zum Einrichten — wer die Pflicht dann setzt, landet im Kreis.
    """
    if policy(db, role) == "off":
        raise AppError(409, "MFA_POLICY_OFF", POLICY_OFF_HINT)


def ensure_self_ready(db: Session, user: User, session_token: str | None) -> None:
    """409 ``MFA_SETUP_FIRST``, wenn der handelnde Admin sich aussperren könnte.

    Bei Richtlinie ``off`` kann man im Profil gar nicht einrichten; die
    Meldung zeigt dann auf die Einstellungen statt ins Profil.
    """
    if not is_self_verified(db, user, session_token):
        raise AppError(
            409,
            "MFA_SETUP_FIRST",
            POLICY_OFF_HINT
            if policy(db, user.role) == "off" and user.role != "superadmin"
            else "Richte zuerst selbst die Zwei-Faktor-Anmeldung im Profil ein "
            "und bestätige sie in dieser Sitzung.",
        )


def enforce(db: Session, user: User, session_token: str | None) -> None:
    """Durchsetzung in ``require_admin`` (nur Cookie-Sitzungen von Admins)."""
    state = applies_to(db, user)
    if state is None:
        return
    if state == "enrol":
        raise AppError(
            403,
            "MFA_ENROLMENT_REQUIRED",
            "Für den Admin-Bereich ist die Zwei-Faktor-Anmeldung Pflicht. "
            "Bitte richte sie im Profil ein.",
        )
    sess = load_session(db, session_token)
    if not session_verified(sess):
        raise AppError(
            403,
            "MFA_REQUIRED",
            "Bitte bestätige den Admin-Bereich mit dem Code aus deiner Authenticator-App.",
        )
    if maybe_extend(db, sess):
        db.commit()


DEFAULT_NEXT = "/admin/users"
CONFIRM_PATH = "/admin/bestaetigen"


def safe_next(raw: str | None) -> str:
    """Rücksprungziel nach der Bestätigung — nur lokale Pfade unter ``/admin``.

    Alles andere (fremder Host, ``//evil``, Schema, Backslash, Steuerzeichen,
    die Bestätigungsseite selbst) wird zu ``/admin/users`` — kein Open
    Redirect.
    """
    from urllib.parse import urlsplit

    value = (raw or "").strip()
    if not value or len(value) > 2000:
        return DEFAULT_NEXT
    if "\\" in value or any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return DEFAULT_NEXT
    parts = urlsplit(value)
    if parts.scheme or parts.netloc or value.startswith("//"):
        return DEFAULT_NEXT
    if not (parts.path == "/admin" or parts.path.startswith("/admin/")):
        return DEFAULT_NEXT
    if parts.path.rstrip("/") == CONFIRM_PATH:
        return DEFAULT_NEXT
    return value


# --- Codes prüfen -------------------------------------------------------------


def _secret(row: UserTotp) -> str:
    """Secret entschlüsseln; nach einem Wechsel von ENCRYPTION_KEY klarer Fehler."""
    try:
        return crypto.decrypt(row.secret_enc)
    except (InvalidTag, ValueError):
        raise AppError(
            409,
            "MFA_SECRET_UNREADABLE",
            "Die Zwei-Faktor-Anmeldung dieses Kontos lässt sich nicht lesen "
            "(Schlüssel geändert). Ein anderer Admin oder der Notzugang "
            "„reset-2fa“ muss sie zurücksetzen.",
        )


def _ensure_not_locked(db: Session, user: User, row: UserTotp, request: Request | None) -> None:
    if row.locked_until is not None and row.locked_until > now():
        audit.write(
            db,
            action="user.2fa.failed",
            actor_user_id=user.id,
            target_type="user",
            target_id=user.id,
            payload={"reason": "locked"},
            request=request,
        )
        db.commit()
        raise AppError(423, "MFA_LOCKED", MSG_LOCKED)


def _register_failure(
    db: Session, user: User, row: UserTotp, reason: str, request: Request | None
) -> None:
    """Fehlversuch zählen, ggf. sperren, committen und 401/423 werfen."""
    row.failed_count = (row.failed_count or 0) + 1
    audit.write(
        db,
        action="user.2fa.failed",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"reason": reason},
        request=request,
    )
    if row.failed_count >= MAX_FAILURES:
        row.failed_count = 0
        row.locked_until = now() + timedelta(minutes=LOCK_MINUTES)
        audit.write(
            db,
            action="user.2fa.locked",
            actor_user_id=user.id,
            target_type="user",
            target_id=user.id,
            payload={"minutes": LOCK_MINUTES},
            request=request,
        )
        db.commit()
        raise AppError(423, "MFA_LOCKED", MSG_LOCKED)
    db.commit()
    raise AppError(401, "MFA_CODE_INVALID", MSG_WRONG_CODE, field="code")


def _reset_failures(row: UserTotp) -> None:
    row.failed_count = 0
    row.locked_until = None


def check_totp(
    db: Session, user: User, row: UserTotp, code: str, request: Request | None
) -> None:
    """TOTP-Code prüfen (mit Sperre und Replay-Schutz); wirft bei Fehler.

    Bei Erfolg werden ``last_counter`` gesetzt und die Fehlversuche
    zurückgesetzt — ohne Commit.
    """
    _ensure_not_locked(db, user, row, request)
    secret = _secret(row)
    ts = now().timestamp()
    counter = crypto.verify_totp(secret, code, row.last_counter, ts)
    if counter is None:
        replay = crypto.verify_totp(secret, code, -1, ts) is not None
        _register_failure(db, user, row, "replay" if replay else "wrong_code", request)
    row.last_counter = counter
    _reset_failures(row)


def check_recovery_code(
    db: Session, user: User, row: UserTotp, code: str, request: Request | None
) -> None:
    """Wiederherstellungscode einlösen (einmalig); wirft bei Fehler."""
    _ensure_not_locked(db, user, row, request)
    code_hash = crypto.hash_recovery_code(code)
    hit = db.execute(
        select(UserRecoveryCode).where(
            UserRecoveryCode.user_id == user.id,
            UserRecoveryCode.code_hash == code_hash,
            UserRecoveryCode.used_at.is_(None),
        )
    ).scalar_one_or_none()
    if hit is None:
        _register_failure(db, user, row, "wrong_code", request)
    hit.used_at = now()
    _reset_failures(row)
    audit.write(
        db,
        action="user.2fa.recovery_used",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"left": recovery_left(db, user.id)},
        request=request,
    )


def recovery_left(db: Session, user_id: int) -> int:
    db.flush()
    return int(
        db.execute(
            select(func.count(UserRecoveryCode.id)).where(
                UserRecoveryCode.user_id == user_id, UserRecoveryCode.used_at.is_(None)
            )
        ).scalar_one()
    )


def new_recovery_codes(db: Session, user_id: int) -> list[str]:
    """Alte Codes löschen, 10 neue anlegen; Klartext nur in der Rückgabe."""
    db.execute(delete(UserRecoveryCode).where(UserRecoveryCode.user_id == user_id))
    codes = [crypto.generate_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    for code in codes:
        db.add(UserRecoveryCode(user_id=user_id, code_hash=crypto.hash_recovery_code(code)))
    return codes


# --- Einrichten, Abschalten, Zurücksetzen ------------------------------------


@dataclass
class SetupData:
    secret: str
    secret_grouped: str
    otpauth_uri: str
    qr_png: str


def start_setup(db: Session, user: User, issuer: str) -> SetupData:
    """Neues, noch unbestätigtes Secret anlegen (ersetzt eine angefangene Einrichtung)."""
    secret = crypto.generate_totp_secret()
    row = load_totp(db, user.id)
    if row is None:
        row = UserTotp(user_id=user.id, secret_enc=crypto.encrypt(secret))
        db.add(row)
    else:
        row.secret_enc = crypto.encrypt(secret)
        row.confirmed_at = None
        row.last_counter = 0
    account = user.email or f"Konto {user.id}"
    uri = crypto.totp_uri(secret, account, issuer or "HTMLShare")
    import qrcode

    buf = io.BytesIO()
    qrcode.make(uri, border=2).save(buf, format="PNG")
    return SetupData(
        secret=secret,
        secret_grouped=" ".join(secret[i : i + 4] for i in range(0, len(secret), 4)),
        otpauth_uri=uri,
        qr_png="data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
    )


def remove(db: Session, user_id: int) -> bool:
    """Secret und Codes löschen, Bestätigungen aller Sitzungen zurücksetzen.

    Liefert, ob etwas eingerichtet (oder angefangen) war. Kein Commit.
    """
    existed = load_totp(db, user_id) is not None
    db.execute(delete(UserRecoveryCode).where(UserRecoveryCode.user_id == user_id))
    db.execute(delete(UserTotp).where(UserTotp.user_id == user_id))
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user_id)
        .values(mfa_valid_until=None)
    )
    return existed


def reset_by_email(db: Session, email: str) -> tuple[User | None, bool]:
    """Notzugang (``python -m app.cli reset-2fa``): Konto per E-Mail zurücksetzen."""
    user = db.execute(
        select(User).where(
            func.lower(User.email) == email.strip().lower(), User.deleted_at.is_(None)
        )
    ).scalar_one_or_none()
    if user is None:
        return None, False
    existed = remove(db, user.id)
    if existed:
        audit.write(
            db,
            action="user.2fa.reset",
            actor_user_id=None,
            target_type="user",
            target_id=user.id,
            payload={"via": "cli"},
        )
    return user, existed
