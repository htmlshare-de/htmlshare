"""Partner-Apps und Kontenzuordnung (ADR 0008).

Eine Partner-App (z. B. Scormit) bekommt einen Schlüssel ``sk_partner_…``.
Mit ``X-Partner-User: <ref>`` handelt sie als die Person einer **bestätigten**
Zuordnung — und darf dann nur SCORM-Seiten anlegen bzw. eigene Partner-Seiten
aktualisieren. Wirksam beim Senden:

    Schalter ∧ Schlüssel gültig ∧ Zuordnung bestätigt ∧ Konto aktiv
    ∧ Aktion der Partner-App ∧ tokens.partner ∧ feature.scorm
    ∧ pages:write (neue Seite) bzw. pages:upload (neue Version)

Hier liegt die Fachlogik; die HTTP-Seite steht in ``routers/partner.py``
(Partner und Lehrkraft) und ``routers/admin_partner.py`` (Verwaltung).
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import PartnerApp, PartnerLink, User
from . import crypto
from . import settings as settings_repo

KEY_PREFIX = "sk_partner_"
REF_PREFIX = "pl_"

ACTION_CREATE = "scorm:create"
ACTION_UPDATE = "scorm:update"
ACTIONS = (ACTION_CREATE, ACTION_UPDATE)
# Welcher Scope des Kontos die Aktion deckt (Rolle ∩ Partner).
ACTION_SCOPE = {ACTION_CREATE: "pages:write", ACTION_UPDATE: "pages:upload"}
ACTION_LABELS = {
    ACTION_CREATE: "Neue SCORM-Seite anlegen",
    ACTION_UPDATE: "Neue Version einer eigenen Partner-Seite",
}

MAX_DAYS = 365
NAME_MAX = 100
EMAIL_MAX = 254

# Rate-Limit je Partner-App (G3).
REQUESTS_PER_MINUTE = 60
WRITES_PER_MINUTE = 10

LINK_STATUSES = ("pending", "confirmed", "rejected", "disconnected")

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Schalter -----------------------------------------------------------------


def setting_on(db: Session) -> bool:
    """Admin-Schalter ``partner_apps_enabled`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "partner_apps_enabled", False))


def is_enabled(db: Session) -> bool:
    """Wirksam nur zusammen mit ``api_tokens_enabled`` (wie MCP, F6)."""
    return setting_on(db) and bool(settings_repo.get_scalar(db, "api_tokens_enabled", True))


def ensure_enabled(db: Session) -> None:
    if not is_enabled(db):
        raise AppError(
            403,
            "PARTNER_APPS_DISABLED",
            "Partner-Apps sind auf dieser Instanz ausgeschaltet.",
        )


# --- Partner-Apps ---------------------------------------------------------------


def generate_key() -> tuple[str, str, str]:
    """``(Klartext, Anzeige-Präfix, SHA-256-Hex)`` — Klartext nur einmal zeigen."""
    body = secrets.token_urlsafe(32)
    plaintext = f"{KEY_PREFIX}{body}"
    return plaintext, f"{KEY_PREFIX}{body[:6]}", crypto.sha256_hex(plaintext)


def is_partner_key(value: str | None) -> bool:
    return bool(value) and value.startswith(KEY_PREFIX)


def app_status(app: PartnerApp, now: datetime | None = None) -> str:
    """``active`` / ``expired`` / ``revoked``."""
    if app.revoked_at is not None:
        return "revoked"
    if app.expires_at <= (now or _now()):
        return "expired"
    return "active"


def _clean_name(name: str | None) -> str:
    value = (name or "").strip()
    if not value or len(value) > NAME_MAX:
        raise AppError(
            400, "PARTNER_NAME_INVALID", f"Bitte einen Namen mit 1 bis {NAME_MAX} Zeichen angeben.",
            field="name",
        )
    return value


def _check_name_free(db: Session, name: str, *, exclude_id: int | None = None) -> None:
    query = select(PartnerApp.id).where(
        func.lower(PartnerApp.name) == name.lower(), PartnerApp.revoked_at.is_(None)
    )
    if exclude_id is not None:
        query = query.where(PartnerApp.id != exclude_id)
    if db.execute(query).first() is not None:
        raise AppError(
            409, "PARTNER_NAME_TAKEN", "Es gibt schon eine Partner-App mit diesem Namen.",
            field="name",
        )


def _clean_actions(actions: list[str] | None) -> list[str]:
    values = list(dict.fromkeys(actions or []))
    if not values or any(a not in ACTIONS for a in values):
        raise AppError(
            400, "PARTNER_ACTIONS_INVALID",
            "Bitte mindestens eine erlaubte Aktion auswählen.", field="actions",
        )
    return [a for a in ACTIONS if a in values]


def _expiry(days: int | None, now: datetime) -> datetime:
    if days is None or not (1 <= int(days) <= MAX_DAYS):
        raise AppError(
            400, "PARTNER_EXPIRY_INVALID",
            f"Die Gültigkeit muss zwischen 1 und {MAX_DAYS} Tagen liegen.",
            field="expires_in_days",
        )
    return now + timedelta(days=int(days))


def create_app(
    db: Session, *, name: str, actions: list[str], expires_in_days: int, created_by: int | None
) -> tuple[PartnerApp, str]:
    now = _now()
    clean = _clean_name(name)
    _check_name_free(db, clean)
    plaintext, prefix, key_hash = generate_key()
    row = PartnerApp(
        name=clean,
        key_hash=key_hash,
        key_prefix=prefix,
        actions=_clean_actions(actions),
        expires_at=_expiry(expires_in_days, now),
        created_by=created_by,
    )
    db.add(row)
    db.flush()
    return row, plaintext


def _ensure_not_revoked(app: PartnerApp) -> None:
    if app.revoked_at is not None:
        raise AppError(409, "PARTNER_REVOKED", "Diese Partner-App ist widerrufen.")


def update_app(
    db: Session,
    app: PartnerApp,
    *,
    name: str | None = None,
    actions: list[str] | None = None,
    expires_in_days: int | None = None,
) -> dict:
    """Änderungen anwenden; gibt ``{feld: [alt, neu]}`` fürs Audit zurück."""
    _ensure_not_revoked(app)
    changes: dict = {}
    if name is not None:
        clean = _clean_name(name)
        if clean != app.name:
            _check_name_free(db, clean, exclude_id=app.id)
            changes["name"] = [app.name, clean]
            app.name = clean
    if actions is not None:
        clean_actions = _clean_actions(actions)
        if clean_actions != list(app.actions or []):
            changes["actions"] = [list(app.actions or []), clean_actions]
            app.actions = clean_actions
    if expires_in_days is not None:
        new_expiry = _expiry(expires_in_days, _now())
        changes["expires_at"] = [app.expires_at.isoformat(), new_expiry.isoformat()]
        app.expires_at = new_expiry
    return changes


def rotate_key(db: Session, app: PartnerApp) -> str:
    """Neuer Schlüssel, alter sofort ungültig; Zuordnungen und Seiten bleiben."""
    _ensure_not_revoked(app)
    plaintext, prefix, key_hash = generate_key()
    app.key_hash = key_hash
    app.key_prefix = prefix
    app.key_rotated_at = _now()
    return plaintext


def revoke_app(db: Session, app: PartnerApp) -> list[int]:
    """Endgültig widerrufen und alle offenen/bestätigten Zuordnungen trennen (G5)."""
    if app.revoked_at is not None:
        return []
    now = _now()
    app.revoked_at = now
    links = db.execute(
        select(PartnerLink).where(
            PartnerLink.partner_app_id == app.id,
            PartnerLink.status.in_(("pending", "confirmed")),
        )
    ).scalars().all()
    for link in links:
        _disconnect(link, "admin", now)
    return [link.id for link in links]


def lookup_key(db: Session, plaintext: str) -> tuple[PartnerApp | None, str]:
    """``(app, reason)`` mit ``reason`` in ``ok / not_found / revoked / expired``."""
    row = db.execute(
        select(PartnerApp).where(PartnerApp.key_hash == crypto.sha256_hex(plaintext))
    ).scalar_one_or_none()
    if row is None:
        return None, "not_found"
    status = app_status(row)
    if status == "revoked":
        return row, "revoked"
    if status == "expired":
        return row, "expired"
    return row, "ok"


def touch(db: Session, app: PartnerApp) -> None:
    """Je Anfrage: ``use_count`` atomar erhöhen, ``last_used_at`` setzen."""
    db.execute(
        update(PartnerApp)
        .where(PartnerApp.id == app.id)
        .values(use_count=PartnerApp.use_count + 1, last_used_at=_now())
    )


def touch_link(link: PartnerLink) -> None:
    """Je Sendung: „zuletzt gesendet“ der Zuordnung."""
    link.last_used_at = _now()


# --- Zuordnungen ----------------------------------------------------------------


def normalize_email(email: str | None) -> str:
    value = (email or "").strip().lower()
    if not value or len(value) > EMAIL_MAX or not _EMAIL_RE.match(value):
        raise AppError(400, "EMAIL_INVALID", "Bitte eine gültige E-Mail-Adresse angeben.",
                       field="email")
    return value


def propose(db: Session, app: PartnerApp, email: str) -> tuple[PartnerLink, bool]:
    """Vorschlag des Partners. Antwort ist immer gleich (R3); offener Vorschlag → gleiche ``ref``."""
    clean = normalize_email(email)
    existing = db.execute(
        select(PartnerLink).where(
            PartnerLink.partner_app_id == app.id,
            PartnerLink.status == "pending",
            PartnerLink.proposed_email == clean,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing, False
    link = PartnerLink(
        partner_app_id=app.id,
        ref=REF_PREFIX + secrets.token_urlsafe(18),
        status="pending",
        proposed_email=clean,
    )
    db.add(link)
    db.flush()
    return link, True


def link_by_ref(db: Session, app: PartnerApp, ref: str | None) -> PartnerLink | None:
    """Zuordnung dieses Partners; fremde und unbekannte ``ref`` → ``None``."""
    if not ref:
        return None
    return db.execute(
        select(PartnerLink).where(PartnerLink.ref == ref, PartnerLink.partner_app_id == app.id)
    ).scalar_one_or_none()


def matching_user(db: Session, email: str | None) -> User | None:
    """Aktives Konto zur vorgeschlagenen Adresse (nur für die Verwaltung)."""
    if not email:
        return None
    return db.execute(
        select(User).where(
            func.lower(User.email) == email.lower(),
            User.deleted_at.is_(None),
            User.is_active.is_(True),
        )
    ).scalar_one_or_none()


def _ensure_pending(link: PartnerLink) -> None:
    if link.status != "pending":
        raise AppError(409, "PARTNER_LINK_NOT_PENDING", "Diese Anfrage ist schon entschieden.")


def confirm(db: Session, link: PartnerLink, *, actor_id: int) -> User:
    _ensure_pending(link)
    app = db.get(PartnerApp, link.partner_app_id)
    if app is None or app.revoked_at is not None:
        raise AppError(409, "PARTNER_REVOKED", "Diese Partner-App ist widerrufen.")
    user = matching_user(db, link.proposed_email)
    if user is None:
        raise AppError(
            409, "PARTNER_LINK_NO_ACCOUNT",
            "Zu dieser Adresse gibt es kein aktives Konto. Lege es an oder lehne die Anfrage ab.",
        )
    taken = db.execute(
        select(PartnerLink.id).where(
            PartnerLink.partner_app_id == link.partner_app_id,
            PartnerLink.user_id == user.id,
            PartnerLink.status == "confirmed",
        )
    ).first()
    if taken is not None:
        raise AppError(
            409, "PARTNER_LINK_EXISTS",
            "Dieses Konto ist mit dieser Partner-App schon verbunden.",
        )
    link.user_id = user.id
    link.status = "confirmed"
    link.proposed_email = None
    link.decided_at = _now()
    link.decided_by = actor_id
    return user


def reject(db: Session, link: PartnerLink, *, actor_id: int) -> None:
    _ensure_pending(link)
    link.status = "rejected"
    link.proposed_email = None
    link.decided_at = _now()
    link.decided_by = actor_id


def _disconnect(link: PartnerLink, by: str, now: datetime) -> None:
    link.status = "disconnected"
    link.disconnected_at = now
    link.disconnected_by = by
    link.proposed_email = None


def disconnect(db: Session, link: PartnerLink, *, by: str) -> bool:
    """Trennen (Person, Verwaltung oder Partner). ``False``, wenn schon getrennt/abgelehnt."""
    if link.status not in ("pending", "confirmed"):
        return False
    _disconnect(link, by, _now())
    return True


# --- Rechte beim Senden -------------------------------------------------------


@dataclass
class PartnerContext:
    """Aufgelöste Partner-Anfrage (``routers/partner.py``)."""

    app: PartnerApp
    link: PartnerLink | None = None
    user: User | None = None


def effective_actions(db: Session, app: PartnerApp, user: User) -> list[str]:
    """Aktionen der Partner-App, die das Konto auch decken darf."""
    from . import permissions

    if not (
        permissions.feature_on(db, user, "tokens.partner")
        and permissions.feature_on(db, user, "feature.scorm")
    ):
        return []
    granted = permissions.effective(db, user)
    return [a for a in (app.actions or []) if ACTION_SCOPE[a] in granted]


def ensure_action(db: Session, ctx: PartnerContext, action: str) -> None:
    """403 ``PARTNER_ACTION_DENIED`` / ``PERMISSION_DENIED`` / ``SCOPE_DENIED``."""
    from . import permissions

    assert ctx.user is not None
    if action not in (ctx.app.actions or []):
        raise AppError(
            403, "PARTNER_ACTION_DENIED", "Diese Partner-App darf das nicht."
        )
    for key in ("tokens.partner", "feature.scorm"):
        # Ist der Schalter der Funktion aus, meldet der Upload selbst
        # SCORM_DISABLED (wie beim normalen Hochladen).
        if permissions.available(db, key) and not permissions.has(db, ctx.user, key):
            raise AppError(
                403, "PERMISSION_DENIED",
                "Für dieses Konto ist das Senden aus Partner-Apps nicht freigegeben.",
            )
    scope = ACTION_SCOPE[action]
    if scope not in permissions.effective(db, ctx.user):
        raise AppError(403, "SCOPE_DENIED", f"Scope '{scope}' erforderlich für diese Aktion.")
