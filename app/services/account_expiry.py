"""Befristete Konten: Vorwarnung, Sperre, Sicherung, Erinnerung, Löschung.

Ein Konto mit ``valid_until`` durchläuft drei Zustände:

1. **befristet** — alles geht; im Vorlauf (``account_expiry_notice_days``)
   zeigt die App ein Banner und schickt eine Mail.
2. **abgelaufen** — der Nachtlauf sperrt am Tag nach ``valid_until``
   (``is_active = false``, ``expired_at`` gesetzt). Die Person kommt nur noch
   auf ``/konto-abgelaufen`` und an ihre Sicherung (``deps.get_expired_user``).
   Solange sie keine Sicherung geladen hat, erinnert alle 30 Tage eine Mail.
3. **gelöscht** — ``account_expiry_purge_days`` nach der Sperre endgültig,
   über ``user_purge.purge``.

Ein von Hand gesperrtes Konto (``is_active = false`` ohne ``expired_at``)
fasst dieser Dienst nicht an. Konten ohne ``valid_until`` auch nicht.

Die Funktionen committen nicht, außer ``lock_due`` und ``purge_due`` (je
Konto eine Transaktion, wie ``user_purge.purge_due``) und ``run_mails``
(Commit je Person nach erfolgreichem Versand).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..exceptions import AppError, Conflict, ValidationError
from ..models import Page, User, UserBackup
from . import audit, group_settings, localtime, mail
from . import settings as settings_repo
from . import user_purge

log = logging.getLogger(__name__)

NOTICE_DAYS_DEFAULT = 14
NOTICE_DAYS_MIN = 1
NOTICE_DAYS_MAX = 60
PURGE_DAYS_DEFAULT = 90
PURGE_DAYS_MIN = 14
PURGE_DAYS_MAX = 365
NOTE_MAX_CHARS = 1000
# Abstand der Erinnerungen nach der Sperre und Vorlauf der letzten Warnung.
REMIND_EVERY = timedelta(days=30)
FINAL_WARNING = timedelta(days=7)
# Pfad der einzigen Seite, die ein abgelaufenes Konto noch sieht.
EXPIRED_PATH = "/konto-abgelaufen"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _setting_int(db: Session, key: str, default: int, low: int, high: int) -> int:
    try:
        value = int(settings_repo.get_scalar(db, key, default))
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def notice_days(db: Session) -> int:
    """Vorlauf für Banner und Mail vor dem Stichtag (1–60 Tage)."""
    return _setting_int(
        db, "account_expiry_notice_days", NOTICE_DAYS_DEFAULT, NOTICE_DAYS_MIN, NOTICE_DAYS_MAX
    )


def purge_days(db: Session) -> int:
    """Löschfrist nach der Sperre (14–365 Tage)."""
    return _setting_int(
        db, "account_expiry_purge_days", PURGE_DAYS_DEFAULT, PURGE_DAYS_MIN, PURGE_DAYS_MAX
    )


def note(db: Session) -> str:
    """Zusatztext des Betreibers (reiner Text, kann leer sein)."""
    return str(settings_repo.get_scalar(db, "account_expiry_note", "") or "").strip()


# --- Zustand ----------------------------------------------------------------

def state(db: Session, user: User, today: date | None = None) -> str:
    """``none`` | ``limited`` | ``notice`` | ``expired``."""
    if user.expired_at is not None:
        return "expired"
    if user.valid_until is None:
        return "none"
    today = today or localtime.today()
    # Vorlauf der Gruppe dieses Kontos (ADR 0010).
    with group_settings.scope_user(db, user):
        days = notice_days(db)
    if (user.valid_until - today).days <= days:
        return "notice"
    return "limited"


def purge_at(db: Session, user: User) -> datetime | None:
    """Zeitpunkt, ab dem der Nachtlauf ein abgelaufenes Konto löscht."""
    if user.expired_at is None:
        return None
    with group_settings.scope_user(db, user):
        days = purge_days(db)
    return user.expired_at + timedelta(days=days)


def fmt(value: date) -> str:
    return value.strftime("%d.%m.%Y")


def can_backup_now(db: Session, user: User) -> bool:
    """Kann das (noch aktive) Konto im Profil eine Sicherung erstellen?

    Vor dem Stichtag gilt der normale Weg: Instanz-Schalter und Recht. Erst
    nach der Sperre geht die Sicherung immer (``routers/account_expired``).
    """
    from . import backups as backups_service
    from . import permissions

    with group_settings.scope_user(db, user):
        return backups_service.is_enabled(db) and permissions.has(db, user, "feature.backups")


def banner(db: Session, user: User | None, today: date | None = None) -> dict | None:
    """Daten für das rote Banner — nur im Vorlauf, sonst ``None``."""
    if user is None or user.valid_until is None or user.expired_at is not None:
        return None
    today = today or localtime.today()
    if state(db, user, today) != "notice":
        return None
    return {
        "valid_until": user.valid_until,
        "valid_until_text": fmt(user.valid_until),
        "days_left": max(0, (user.valid_until - today).days),
        "note": note(db),
        "can_backup": can_backup_now(db, user),
    }


def live_page_count(db: Session, user_id: int) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Page).where(
                Page.user_id == user_id, Page.deleted_at.is_(None)
            )
        ).scalar_one()
    )


def latest_backup(db: Session, user_id: int) -> UserBackup | None:
    """Neueste Sicherung (Export), die noch etwas bedeutet."""
    return db.execute(
        select(UserBackup)
        .where(
            UserBackup.user_id == user_id,
            UserBackup.kind == "export",
            UserBackup.status.in_(("pending", "running", "ready", "failed")),
        )
        .order_by(UserBackup.created_at.desc(), UserBackup.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def backup_fetched(db: Session, user: User) -> bool:
    """Wurde seit der Sperre eine Sicherung heruntergeladen?"""
    if user.expired_at is None:
        return False
    return (
        db.execute(
            select(UserBackup.id)
            .where(
                UserBackup.user_id == user.id,
                UserBackup.kind == "export",
                UserBackup.downloaded_at >= user.expired_at,
            )
            .limit(1)
        ).first()
        is not None
    )


# --- Datum setzen -----------------------------------------------------------

def check_date(value: date, *, field: str, today: date | None = None) -> None:
    if value < (today or localtime.today()):
        raise ValidationError("Das Datum liegt in der Vergangenheit.", field=field)


def set_valid_until(
    db: Session,
    user: User,
    new_date: date | None,
    *,
    actor_id: int | None,
    request=None,
) -> bool:
    """Ablaufdatum setzen, ändern oder entfernen. ``True``, wenn sich etwas änderte.

    Ein abgelaufenes Konto wird damit wieder aktiv — das ist der Weg zum
    Verlängern. Widerrufene Tokens bleiben widerrufen.
    """
    if new_date is not None:
        if user.role == "superadmin" or user.is_system:
            raise Conflict(
                "EXPIRY_NOT_ALLOWED",
                "Superadmin- und System-Konten bekommen kein Ablaufdatum.",
            )
        check_date(new_date, field="valid_until")
    old = user.valid_until
    was_expired = user.expired_at is not None
    if new_date == old and not was_expired:
        return False
    user.valid_until = new_date
    if was_expired:
        user.is_active = True
        user.expired_at = None
        user.expiry_reminded_at = None
    if new_date != old:
        user.expiry_warned_for = None
    audit.write(
        db,
        action="user.expiry.changed",
        actor_user_id=actor_id,
        target_type="user",
        target_id=user.id,
        payload={
            "old": old.isoformat() if old else None,
            "new": new_date.isoformat() if new_date else None,
            "reactivated": was_expired,
        },
        request=request,
    )
    return True


# --- Nachtlauf --------------------------------------------------------------

def due_lock_ids(db: Session, today: date | None = None) -> list[int]:
    today = today or localtime.today()
    return list(
        db.execute(
            select(User.id)
            .where(
                User.valid_until.is_not(None),
                User.valid_until < today,
                User.expired_at.is_(None),
                User.is_active.is_(True),
                User.deleted_at.is_(None),
                User.is_system.is_(False),
                User.role != "superadmin",
            )
            .order_by(User.id)
        ).scalars()
    )


def lock(db: Session, user: User, now: datetime | None = None) -> dict:
    """Ein Konto wegen Ablauf sperren. Kein Commit.

    Sitzungen bleiben bestehen: Über sie (oder eine neue Anmeldung) erreicht
    die Person noch die Abschiedsseite und ihre Sicherung.
    """
    from ..deps import CurrentUser
    from . import backups as backups_service

    now = now or _now()
    user.is_active = False
    user.expired_at = now
    user.expiry_reminded_at = None
    info = user_purge.deactivate_access(db, user.id, keep_sessions=True)
    backup_requested = False
    try:
        backups_service.request_backup(
            db, CurrentUser(user=user, auth_method="session"), trigger="expiry"
        )
        backup_requested = True
    except AppError as exc:
        # Keine Seiten oder schon eine Sicherung in Arbeit — beides in Ordnung.
        log.info("Konto %s: keine Sicherung zum Ablauf (%s)", user.id, exc.detail.get("code"))
    audit.write(
        db,
        action="user.expired",
        target_type="user",
        target_id=user.id,
        payload={
            "valid_until": user.valid_until.isoformat() if user.valid_until else None,
            "backup_requested": backup_requested,
            **info,
        },
    )
    return {"backup_requested": backup_requested, **info}


def lock_due(now: datetime | None = None) -> dict:
    """Fällige Konten sperren — jedes in eigener Transaktion."""
    from ..db import SessionLocal

    now = now or _now()
    today = localtime.to_local(now).date()
    with SessionLocal() as db:
        ids = due_lock_ids(db, today)
    locked = failed = 0
    for uid in ids:
        try:
            with SessionLocal() as db:
                user = db.get(User, uid)
                if user is None or user.expired_at is not None or not user.is_active:
                    continue
                lock(db, user, now)
                db.commit()
            locked += 1
        except Exception:
            failed += 1
            log.exception("Konto %s ließ sich nicht wegen Ablauf sperren", uid)
    return {"users_expired": locked, "users_expire_failed": failed}


def due_purge_ids(db: Session, now: datetime | None = None) -> list[int]:
    # Je Gruppe mit eigener Löschfrist ein Durchgang.
    ids: list[int] = []
    for owners in group_settings.each_partition(db, "account_expiry_purge_days"):
        cutoff = (now or _now()) - timedelta(days=purge_days(db))
        ids.extend(
            db.execute(
                select(User.id).where(
                    User.expired_at.is_not(None),
                    User.expired_at < cutoff,
                    User.deleted_at.is_(None),
                    User.is_system.is_(False),
                    *([owners] if owners is not None else []),
                )
            ).scalars()
        )
    return sorted(ids)


def purge_due(now: datetime | None = None) -> dict:
    """Abgelaufene Konten nach der Löschfrist endgültig löschen."""
    from ..db import SessionLocal

    now = now or _now()
    with SessionLocal() as db:
        ids = due_purge_ids(db, now)
    purged = failed = files = 0
    for uid in ids:
        try:
            with SessionLocal() as db:
                user = db.get(User, uid)
                if user is None or user.expired_at is None or user.deleted_at is not None:
                    continue
                # ``purge`` löscht nur aus dem Papierkorb — das Konto geht in
                # derselben Transaktion hinein und wieder heraus.
                user.deleted_at = now
                db.flush()
                result = user_purge.purge(db, user, actor_id=None, trigger="expired")
                db.commit()
            files += user_purge.remove_files(result)
            purged += 1
        except Exception:
            failed += 1
            log.exception("Abgelaufenes Konto %s ließ sich nicht löschen", uid)
    return {
        "expired_users_purged": purged,
        "expired_users_purge_failed": failed,
        "expired_user_files_deleted": files,
    }


# --- Mails ------------------------------------------------------------------

def _login_url(share_host: str) -> str:
    return f"https://{share_host}/anmelden"


def _notice_due(db: Session, today: date) -> list[User]:
    """Aktive Konten im Vorlauf, zu deren Datum noch nicht gewarnt wurde."""
    users: list[User] = []
    for owners in group_settings.each_partition(db, "account_expiry_notice_days"):
        limit = today + timedelta(days=notice_days(db))
        users.extend(
            db.execute(
                select(User).where(
                    User.valid_until.is_not(None),
                    User.valid_until >= today,
                    User.valid_until <= limit,
                    User.expired_at.is_(None),
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                    User.email.is_not(None),
                    User.expiry_warned_for.is_distinct_from(User.valid_until),
                    *([owners] if owners is not None else []),
                )
            ).scalars()
        )
    return sorted(users, key=lambda u: u.id)


def reminder_kind(user: User, purge: datetime, now: datetime) -> str | None:
    """Welche Mail nach der Sperre fällig ist: ``locked`` | ``reminder`` | ``final``."""
    if now >= purge:
        return None
    last = user.expiry_reminded_at
    final_from = purge - FINAL_WARNING
    if last is None:
        return "final" if now >= final_from else "locked"
    if now >= final_from and last < final_from:
        return "final"
    if now - last >= REMIND_EVERY:
        return "reminder"
    return None


def _render(template: str, ctx: dict) -> tuple[str, str]:
    env = mail._mail_templates.env
    return (
        env.get_template(f"mail/{template}.html").render(**ctx),
        env.get_template(f"mail/{template}.txt").render(**ctx),
    )


async def run_mails(db: Session, now: datetime | None = None) -> dict:
    """Mails vor dem Stichtag und nach der Sperre verschicken.

    Unabhängig vom Schalter „Ablauf-Erinnerungen“ und von ``notify_expiry``:
    Diese Mails kündigen eine Sperre bzw. Löschung an. Ohne SMTP passiert
    nichts, und nichts wird markiert — der nächste Lauf holt es nach.
    """
    now = now or _now()
    result = {"notice": 0, "locked": 0, "reminder": 0, "final": 0, "failed": 0}
    if not mail.is_configured(mail.load_settings(db)):
        return result
    today = localtime.to_local(now).date()
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    share_host = settings_repo.get_scalar(db, "share_host", "") or ""
    base = {
        "app_name": app_name,
        "login_url": _login_url(share_host),
        "profile_url": f"https://{share_host}/profil",
    }

    async def send(user: User, subject: str, template: str, ctx: dict) -> bool:
        # Zusatztext und Löschfrist der Gruppe dieses Kontos.
        with group_settings.scope_user(db, user):
            own = {"note": note(db), "purge_days": purge_days(db)}
        html, body_text = _render(template, {**base, **own, **ctx, "subject": subject})
        try:
            await mail.send(
                db, subject=subject, recipients=[user.email], body_html=html,
                body_text=body_text, kind="account", group_id=user.group_id,
            )
        except Exception as exc:  # noqa: BLE001 — eine Person stoppt den Lauf nicht
            log.warning("Konto-Ablauf: Mail an User %s fehlgeschlagen: %s", user.id, exc)
            db.rollback()
            result["failed"] += 1
            return False
        return True

    for user in _notice_due(db, today):
        days_left = (user.valid_until - today).days
        ok = await send(
            user,
            f"Dein Konto in {app_name} läuft am {fmt(user.valid_until)} ab",
            "account_expiry_notice",
            {
                "first_name": user.first_name,
                "valid_until": fmt(user.valid_until),
                "days_left": days_left,
                "can_backup": can_backup_now(db, user),
            },
        )
        if ok:
            user.expiry_warned_for = user.valid_until
            db.commit()
            result["notice"] += 1

    expired = db.execute(
        select(User)
        .where(
            User.expired_at.is_not(None),
            User.deleted_at.is_(None),
            User.email.is_not(None),
        )
        .order_by(User.id)
    ).scalars().all()
    for user in expired:
        purge = purge_at(db, user)
        kind = reminder_kind(user, purge, now)
        if kind is None or backup_fetched(db, user):
            continue
        if live_page_count(db, user.id) == 0:
            continue
        purge_text = localtime.fmt_date(purge)
        subject = {
            "locked": f"Dein Konto in {app_name} ist abgelaufen",
            "reminder": f"Erinnerung: Sicherung aus {app_name} herunterladen",
            "final": f"Letzte Erinnerung: Dein Konto in {app_name} wird am {purge_text} gelöscht",
        }[kind]
        ok = await send(
            user,
            subject,
            "account_expired",
            {
                "first_name": user.first_name,
                "kind": kind,
                "valid_until": fmt(user.valid_until) if user.valid_until else "",
                "purge_date": purge_text,
                "days_left": max(0, (localtime.to_local(purge).date() - today).days),
            },
        )
        if ok:
            user.expiry_reminded_at = now
            db.commit()
            result[kind] += 1
    return result
