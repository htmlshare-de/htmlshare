"""Selbstregistrierung per Einladungscode (ADR 0006).

Zwei Arten Einladung:
- ``batch`` (Stapel): N Codes à eine Nutzung — Druckbogen für Werbung oder
  eine Fortbildung mit Namensliste
- ``pool`` (Kontingent-Code): ein Code für bis zu N Registrierungen mit
  Pflicht-Ablauf — fürs Beamerbild

Codes liegen als SHA-256-Hex in der DB; ``token_enc`` hält den Klartext
AES-GCM-verschlüsselt, damit der Admin den Druckbogen erneut öffnen kann.
Das Einlösen zählt atomar per ``UPDATE … WHERE used_count < max_uses``
hoch — zwei gleichzeitige Klicks erzeugen nie mehr Konten als erlaubt.
"""
from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..exceptions import ValidationError
from ..models import SignupCode, SignupInvite, User
from . import crypto, group_settings, groups, legal, localtime, permissions
from . import settings as settings_repo

TOKEN_PREFIX = "inv_"
MAX_BATCH = 100
MAX_POOL = 200
MAX_POOL_DAYS = 30
DEFAULT_BATCH_DAYS = 90


class SignupRejected(Exception):
    """Code taugt nicht. ``reason``: unknown | revoked | expired | used_up."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


REASON_TEXT = {
    "unknown": "Diesen Einladungscode gibt es nicht. Bitte prüfe, ob er vollständig ist.",
    "revoked": "Dieser Einladungscode wurde zurückgezogen.",
    "expired": "Dieser Einladungscode ist abgelaufen.",
    "used_up": "Dieser Einladungscode ist bereits aufgebraucht.",
    "group_full": (
        "Diese Gruppe hat ihre Höchstzahl an Konten erreicht. Bitte wende dich an "
        "die Person, von der du den Code hast."
    ),
}


def enabled(db: Session) -> bool:
    return bool(settings_repo.get_scalar(db, "signup_codes_enabled", False))


def enabled_anywhere(db: Session) -> bool:
    """Für die Seite ohne Code: an für die Instanz oder für irgendeine Gruppe."""
    return group_settings.any_scope(db, enabled)


def target_group_id(db: Session, invite: SignupInvite) -> int | None:
    """Gruppe, in der ein Konto aus dieser Einladung landet (``None`` ohne Gruppen)."""
    if not groups.enabled(db):
        return None
    return invite.group_id if invite.group_id is not None else groups.default_id(db)


def enabled_for(db: Session, invite: SignupInvite) -> bool:
    """Schalter der Gruppe der Einladung; danach liest die Sitzung mit ihr."""
    group_settings.apply(db, target_group_id(db, invite))
    return enabled(db)


def _new_plain() -> str:
    # 16 Byte = 128 Bit Zufall; kurz genug für einen gut scanbaren QR-Code.
    return TOKEN_PREFIX + secrets.token_urlsafe(16)


def normalize(plain: str) -> str:
    """Eingetippte Codes: Leerzeichen weg, Präfix ergänzen, URL abschneiden."""
    value = (plain or "").strip()
    if "/auth/join/" in value:
        value = value.rsplit("/auth/join/", 1)[1]
    value = value.strip().strip("/")
    if value and not value.startswith(TOKEN_PREFIX):
        value = TOKEN_PREFIX + value
    return value


def plain_of(code: SignupCode) -> str:
    return crypto.decrypt(code.token_enc)


# --- Anlegen ---------------------------------------------------------------

def create_invite(
    db: Session,
    *,
    kind: str,
    label: str,
    count: int,
    storage_mb: int,
    expires_at: datetime | None,
    created_by: int | None,
    account_valid_until: date | None = None,
    group_id: int | None = None,
) -> tuple[SignupInvite, list[tuple[SignupCode, str]]]:
    """Einladung mit Codes anlegen. Kein Commit.

    ``count`` ist beim Stapel die Zahl der Codes, beim Kontingent-Code die
    Zahl der erlaubten Registrierungen.
    """
    now = datetime.now(timezone.utc)
    label = (label or "").strip()
    if not label:
        raise ValidationError("Bitte eine Bezeichnung angeben.", field="label")
    if not (1 <= storage_mb <= 10000):
        raise ValidationError("Das Kontingent muss zwischen 1 und 10000 MB liegen.", field="storage_mb")
    if expires_at is not None and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at is not None and expires_at <= now:
        raise ValidationError("Das Ablaufdatum liegt in der Vergangenheit.", field="expires_at")
    if account_valid_until is not None:
        # Konten gelten bis zum Ende dieses Tages (Ortszeit). Liegt der Tag
        # vor dem Ablauf der Codes, entstünden schon abgelaufene Konten.
        if account_valid_until < localtime.today():
            raise ValidationError(
                "Das Datum liegt in der Vergangenheit.", field="account_valid_until"
            )
        if expires_at is not None and account_valid_until < localtime.to_local(expires_at).date():
            raise ValidationError(
                "Die Konten müssen mindestens so lange gelten wie der Code.",
                field="account_valid_until",
            )

    if kind == "batch":
        if not (1 <= count <= MAX_BATCH):
            raise ValidationError(f"Ein Stapel hat 1 bis {MAX_BATCH} Codes.", field="count")
        per_code, n_codes = 1, count
    elif kind == "pool":
        if not (1 <= count <= MAX_POOL):
            raise ValidationError(
                f"Ein Kontingent-Code erlaubt 1 bis {MAX_POOL} Registrierungen.", field="count"
            )
        if expires_at is None:
            raise ValidationError("Ein Kontingent-Code braucht ein Ablaufdatum.", field="expires_at")
        if expires_at > now + timedelta(days=MAX_POOL_DAYS):
            raise ValidationError(
                f"Ein Kontingent-Code gilt höchstens {MAX_POOL_DAYS} Tage.", field="expires_at"
            )
        per_code, n_codes = count, 1
    else:
        raise ValidationError("Unbekannte Art der Einladung.", field="kind")

    invite = SignupInvite(
        kind=kind,
        label=label,
        storage_mb=storage_mb,
        expires_at=expires_at,
        account_valid_until=account_valid_until,
        created_by=created_by,
        group_id=group_id,
    )
    db.add(invite)
    issued: list[tuple[SignupCode, str]] = []
    for _ in range(n_codes):
        plain = _new_plain()
        code = SignupCode(
            token_hash=crypto.sha256_hex(plain),
            token_enc=crypto.encrypt(plain),
            prefix=plain[len(TOKEN_PREFIX):len(TOKEN_PREFIX) + 6],
            max_uses=per_code,
            used_count=0,
        )
        invite.codes.append(code)
        issued.append((code, plain))
    db.flush()
    return invite, issued


def revoke_invite(db: Session, invite: SignupInvite) -> None:
    if invite.revoked_at is None:
        invite.revoked_at = datetime.now(timezone.utc)


def revoke_code(db: Session, code: SignupCode) -> None:
    if code.revoked_at is None:
        code.revoked_at = datetime.now(timezone.utc)


# --- Status ----------------------------------------------------------------

def invite_status(invite: SignupInvite, now: datetime | None = None) -> str:
    """active | revoked | expired | used_up"""
    now = now or datetime.now(timezone.utc)
    if invite.revoked_at is not None:
        return "revoked"
    if invite.expires_at is not None and invite.expires_at <= now:
        return "expired"
    if all(c.revoked_at is not None or c.used_count >= c.max_uses for c in invite.codes):
        return "used_up"
    return "active"


def code_status(code: SignupCode, invite: SignupInvite, now: datetime | None = None) -> str:
    now = now or datetime.now(timezone.utc)
    if code.revoked_at is not None or invite.revoked_at is not None:
        return "revoked"
    if invite.expires_at is not None and invite.expires_at <= now:
        return "expired"
    if code.used_count >= code.max_uses:
        return "used_up"
    return "active"


def lookup(db: Session, plain: str) -> tuple[SignupCode, SignupInvite]:
    """Code prüfen, ohne ihn einzulösen. Wirft ``SignupRejected``."""
    code = db.execute(
        select(SignupCode).where(SignupCode.token_hash == crypto.sha256_hex(plain))
    ).scalar_one_or_none()
    if code is None:
        raise SignupRejected("unknown")
    invite = code.invite
    status = code_status(code, invite)
    if status != "active":
        raise SignupRejected(status)
    return code, invite


# --- Einlösen --------------------------------------------------------------

@dataclass
class Registration:
    first_name: str
    last_name: str
    email: str | None
    password: str | None


def validate_registration(
    db: Session,
    *,
    first_name: str,
    last_name: str,
    email: str | None,
    password: str | None,
    password_repeat: str | None,
) -> Registration:
    """Formularwerte prüfen. E-Mail und Passwort nur gemeinsam."""
    first_name = (first_name or "").strip()
    last_name = (last_name or "").strip()
    email = (email or "").strip() or None
    password = password or None
    if not first_name or len(first_name) > 80:
        raise ValidationError("Bitte einen Vornamen angeben (höchstens 80 Zeichen).", field="first_name")
    if not last_name or len(last_name) > 80:
        raise ValidationError("Bitte einen Nachnamen angeben (höchstens 80 Zeichen).", field="last_name")
    if (email is None) != (password is None):
        raise ValidationError(
            "Für eine spätere Anmeldung braucht es E-Mail und Passwort — "
            "bitte beides angeben oder beides leer lassen.",
            field="email" if email is None else "password",
        )
    if email is not None:
        if len(email) > 254 or "@" not in email or email.startswith("@") or email.endswith("@"):
            raise ValidationError("Bitte eine gültige E-Mail-Adresse angeben.", field="email")
        assert_email_free(db, email)
    if password is not None:
        if not (10 <= len(password) <= 200):
            raise ValidationError("Das Passwort braucht mindestens 10 Zeichen.", field="password")
        if password != (password_repeat or ""):
            raise ValidationError("Die beiden Passwörter stimmen nicht überein.", field="password_repeat")
    return Registration(first_name, last_name, email, password)


def assert_email_free(db: Session, email: str) -> None:
    taken = db.execute(
        select(User.id).where(
            func.lower(User.email) == email.lower(), User.deleted_at.is_(None)
        )
    ).first()
    if taken is not None:
        raise ValidationError(
            "Diese E-Mail ist schon vergeben. Wenn es deine ist, melde dich "
            "einfach an.",
            field="email",
        )


def redeem(db: Session, plain: str, reg: Registration) -> User:
    """Code atomar einlösen und das Konto anlegen. Kein Commit.

    Wirft ``SignupRejected``, wenn der Code nicht (mehr) taugt — auch dann,
    wenn ihn ein paralleler Klick gerade verbraucht hat.
    """
    token_hash = crypto.sha256_hex(plain)
    now = datetime.now(timezone.utc)
    active_invite = select(SignupInvite.id).where(
        SignupInvite.revoked_at.is_(None),
        (SignupInvite.expires_at.is_(None)) | (SignupInvite.expires_at > now),
    )
    row = db.execute(
        update(SignupCode)
        .where(
            SignupCode.token_hash == token_hash,
            SignupCode.revoked_at.is_(None),
            SignupCode.used_count < SignupCode.max_uses,
            SignupCode.invite_id.in_(active_invite),
        )
        .values(used_count=SignupCode.used_count + 1)
        .returning(SignupCode.id, SignupCode.invite_id)
        .execution_options(synchronize_session=False)
    ).first()
    if row is None:
        # Grund für die Fehlerseite nachlesen (wirft passend).
        lookup(db, plain)
        raise SignupRejected("used_up")

    code_id, invite_id = row
    invite = db.get(SignupInvite, invite_id)
    # Gruppen (ADR 0010): Höchstzahl der Konten je Gruppe. Der Aufrufer
    # rollt zurück, damit der Code nicht als verbraucht zählt.
    target_group = target_group_id(db, invite)
    # Modus neuer Konten und Schalter kommen von dieser Gruppe.
    group_settings.apply(db, target_group)
    if groups.is_full(db, target_group):
        raise SignupRejected("group_full")
    terms = legal.get_current_terms(db)
    user = User(
        email=reg.email,
        first_name=reg.first_name,
        last_name=reg.last_name,
        password_hash=crypto.hash_password(reg.password) if reg.password else None,
        role="teacher",
        is_active=True,
        storage_mb=invite.storage_mb,
        valid_until=invite.account_valid_until,
        invited_by=invite.created_by,
        signup_code_id=code_id,
        # Gruppen (ADR 0010): Konten landen in der Gruppe der Einladung;
        # Einladungen aus der Zeit davor in der Standardgruppe.
        group_id=target_group,
        terms_accepted_at=now,
        terms_accepted_version=terms.version,
        ui_mode=permissions.new_account_ui_mode(db),
    )
    db.add(user)
    db.flush()
    return user


def set_credentials(db: Session, user: User, email: str, password: str, password_repeat: str) -> None:
    """Zugangsdaten für ein Konto ohne Zugangsdaten nachtragen. Kein Commit."""
    reg = validate_registration(
        db,
        first_name=user.first_name or "-",
        last_name=user.last_name or "-",
        email=email,
        password=password,
        password_repeat=password_repeat,
    )
    if reg.email is None:
        raise ValidationError("Bitte E-Mail und Passwort angeben.", field="email")
    user.email = reg.email
    user.password_hash = crypto.hash_password(reg.password)
    user.must_change_pw = False


def accounts_of(db: Session, invite_id: int) -> list[User]:
    return list(
        db.execute(
            select(User)
            .join(SignupCode, SignupCode.id == User.signup_code_id)
            .where(SignupCode.invite_id == invite_id, User.deleted_at.is_(None))
            .order_by(User.created_at)
        ).scalars()
    )
