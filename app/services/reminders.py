"""Erinnerungsmail vor dem Ablauf von Freigaben und API-Tokens.

Ein eigener APScheduler-Job (``app.main``, täglich 06:30) schickt jeder
Lehrkraft **eine** Sammelmail, wenn öffentliche Freigaben oder API-Tokens
in den nächsten ``expiry_reminder_days`` Tagen ablaufen.

Idempotenz: ``reminder_sent_for`` hält das ``expires_at``, zu dem erinnert
wurde. Gleiches Datum → keine zweite Mail; ein verlängerter oder verkürzter
Ablauf erinnert erneut, sobald das neue Datum im Vorlauf liegt. Markiert
wird erst nach erfolgreichem Versand und je Person committet — scheitert
der Versand, kommt die Person beim nächsten Lauf wieder dran.

Bewusst nicht erinnert wird an Freigaben mit absichtlich kurzer Laufzeit
(``expires_at − created_at`` höchstens Vorlauf), an private Freigaben und
an Tokens, solange API-Tokens instanzweit abgeschaltet sind.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..db import SessionLocal, engine
from ..models import ApiToken, Folder, FolderShare, Page, PageShare, PartnerApp, User
from . import account_expiry
from . import group_lock
from . import group_settings
from . import localtime
from . import api_tokens as api_tokens_service
from . import partner_apps as partner_apps_service
from . import permissions
from . import mail
from . import settings as settings_repo

log = logging.getLogger(__name__)

LEAD_DAYS_DEFAULT = 7
LEAD_DAYS_MIN = 1
LEAD_DAYS_MAX = 60

# Schlüssel für ``pg_try_advisory_lock``: Laufen später mehrere Worker,
# startet jeder den Job — nur einer darf versenden. ("HSRE" als Zahl.)
ADVISORY_LOCK_KEY = 0x48535245


def is_enabled(db: Session) -> bool:
    """Admin-Schalter ``expiry_reminders_enabled`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "expiry_reminders_enabled", False))


def lead_days(db: Session) -> int:
    """Vorlauf in Tagen, auf 1–60 begrenzt."""
    raw = settings_repo.get_scalar(db, "expiry_reminder_days", LEAD_DAYS_DEFAULT)
    try:
        days = int(raw)
    except (TypeError, ValueError):
        days = LEAD_DAYS_DEFAULT
    return max(LEAD_DAYS_MIN, min(LEAD_DAYS_MAX, days))


@dataclass
class _Due:
    """Ein fälliger Eintrag; ``row`` ist das ORM-Objekt, das markiert wird."""

    kind: Literal["page", "folder", "token", "partner"]
    row: Any
    title: str
    name: str
    # Empfänger, wenn nicht ``row.user_id`` (Partner-Apps gehören niemandem).
    recipients: tuple[int, ...] = ()


def _due_items(
    db: Session, now: datetime, lead: timedelta, owners=None, *, partners: bool = True
) -> list[_Due]:
    """Alle fälligen Einträge, nach Ablauf sortiert.

    ``owners`` grenzt auf die Konten einer Partition ein (Einstellungen je
    Gruppe); Partner-Apps gehören keiner Gruppe
    und laufen nur im Durchgang der Instanz mit (``partners``).
    """
    cutoff = now + lead
    items: list[_Due] = []
    mine = select(User.id).where(owners) if owners is not None else None

    def window(model):
        own = (model.user_id.in_(mine),) if mine is not None and hasattr(model, "user_id") else ()
        return (
            *own,
            model.expires_at.is_not(None),
            model.expires_at > now,
            model.expires_at <= cutoff,
            # Absichtlich kurze Laufzeit: sonst käme die Mail am nächsten Morgen.
            model.expires_at - model.created_at > lead,
            model.reminder_sent_for.is_distinct_from(model.expires_at),
        )

    page_rows = db.execute(
        select(PageShare, Page.title)
        .join(Page, Page.id == PageShare.page_id)
        .where(
            PageShare.deleted_at.is_(None),
            PageShare.is_public.is_(True),
            # Gesperrte Freigaben lassen sich nicht verlängern.
            PageShare.blocked_at.is_(None),
            Page.deleted_at.is_(None),
            *window(PageShare),
        )
    ).all()
    items += [_Due("page", s, title, s.name) for s, title in page_rows]

    folder_rows = db.execute(
        select(FolderShare, Folder.name)
        .join(Folder, Folder.id == FolderShare.folder_id)
        .where(
            FolderShare.deleted_at.is_(None),
            FolderShare.is_public.is_(True),
            FolderShare.blocked_at.is_(None),
            Folder.deleted_at.is_(None),
            *window(FolderShare),
        )
    ).all()
    items += [_Due("folder", s, name, s.name) for s, name in folder_rows]

    # Tokens nur, solange API-Tokens instanzweit erlaubt sind — sonst
    # funktionieren sie ohnehin nicht, und ein neues lässt sich nicht anlegen.
    if api_tokens_service.is_enabled(db):
        tokens = db.execute(
            select(ApiToken).where(
                ApiToken.revoked_at.is_(None),
                # OAuth-Verbindungen (ADR 0007): kurzlebige Zugriffstokens,
                # die der Client selbst erneuert — keine Erinnerungsmail.
                ApiToken.oauth_client_id.is_(None),
                *window(ApiToken),
            )
        ).scalars().all()
        items += [_Due("token", t, t.name, t.name) for t in tokens]

    # Partner-Apps (ADR 0008): an die anlegende Person, sonst an alle
    # Superadmins — nur sie können verlängern oder den Schlüssel erneuern.
    if partners and partner_apps_service.is_enabled(db):
        partners = db.execute(
            select(PartnerApp).where(PartnerApp.revoked_at.is_(None), *window(PartnerApp))
        ).scalars().all()
        if partners:
            superadmins = tuple(
                db.execute(
                    select(User.id).where(
                        User.role == "superadmin",
                        User.is_active.is_(True),
                        User.deleted_at.is_(None),
                    )
                ).scalars()
            )
            for app in partners:
                creator = db.get(User, app.created_by) if app.created_by else None
                if (
                    creator is not None
                    and creator.is_active
                    and creator.deleted_at is None
                    and permissions.has(db, creator, "system.partner_apps")
                ):
                    recipients: tuple[int, ...] = (creator.id,)
                else:
                    recipients = superadmins
                if recipients:
                    items.append(_Due("partner", app, app.name, app.name, recipients))

    items.sort(key=lambda d: d.row.expires_at)
    return items


def _subject(n_shares: int, n_tokens: int, app_name: str, n_partners: int = 0) -> str:
    parts = []
    if n_shares:
        parts.append(f"{n_shares} Freigabe{'n' if n_shares != 1 else ''}")
    if n_tokens:
        parts.append(f"{n_tokens} API-Token{'s' if n_tokens != 1 else ''}")
    if n_partners:
        parts.append(f"{n_partners} Partner-App{'s' if n_partners != 1 else ''}")
    return f"Bald abgelaufen: {' und '.join(parts)} in {app_name}"


def _render(
    user: User, items: list[_Due], *, now: datetime, app_name: str, share_host: str
) -> tuple[str, str, str]:
    """Betreff, HTML und Text der Sammelmail."""
    base = f"https://{share_host}"
    today = localtime.to_local(now).date()

    def entry(d: _Due) -> dict:
        local = localtime.to_local(d.row.expires_at)
        return {
            "title": d.title,
            "name": d.name,
            "expires_local": local.strftime("%d.%m.%Y"),
            "days_left": (local.date() - today).days,
            "url": f"{base}/freigaben?markiert={d.kind}-{d.row.id}",
        }

    shares = [entry(d) for d in items if d.kind in ("page", "folder")]
    tokens = [entry(d) for d in items if d.kind == "token"]
    partners = [entry(d) for d in items if d.kind == "partner"]
    ctx = {
        "subject": _subject(len(shares), len(tokens), app_name, len(partners)),
        "first_name": user.first_name,
        "app_name": app_name,
        "shares": shares,
        "tokens": tokens,
        "partners": partners,
        "partner_url": f"{base}/admin/partner",
        "settings_url": f"{base}/einstellungen",
        "profile_url": f"{base}/profil",
    }
    env = mail._mail_templates.env
    html = env.get_template("mail/expiry_reminder.html").render(**ctx)
    body_text = env.get_template("mail/expiry_reminder.txt").render(**ctx)
    return ctx["subject"], html, body_text


async def _run(db: Session, now: datetime, result: dict) -> None:
    if not group_settings.any_scope(db, is_enabled):
        log.info("Ablauf-Erinnerungen: ausgeschaltet")
        return
    if not mail.is_configured(mail.load_settings(db)):
        # Nichts markieren: Sobald SMTP läuft, holt der nächste Lauf alles nach.
        log.info("Ablauf-Erinnerungen: SMTP nicht eingerichtet, nichts versendet")
        return

    # Schalter und Vorlauf je Gruppe: je Partition ein Durchgang.
    by_user: dict[int, list[_Due]] = defaultdict(list)
    first = True
    for owners in group_settings.each_partition(db):
        instance_pass, first = first, False
        if not is_enabled(db):
            continue
        lead = timedelta(days=lead_days(db))
        for item in _due_items(db, now, lead, owners, partners=instance_pass):
            for recipient in item.recipients or (item.row.user_id,):
                by_user[recipient].append(item)
    if not by_user:
        return

    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    share_host = settings_repo.get_scalar(db, "share_host", "") or ""
    users = {
        u.id: u
        for u in db.execute(select(User).where(User.id.in_(list(by_user)))).scalars()
    }
    for user_id, items in by_user.items():
        user = users.get(user_id)
        if (
            user is None
            or user.deleted_at is not None
            or not user.is_active
            or not user.notify_expiry
            # Notschalter: keine Benachrichtigungen an gesperrte Gruppen. Nichts
            # wird markiert — nach dem Entsperren holt der nächste Lauf es nach.
            or group_lock.mode(db, user.group_id) is not None
        ):
            continue
        if not user.email:
            result["skipped_no_email"] += 1
            continue
        subject, html, body_text = _render(
            user, items, now=now, app_name=app_name, share_host=share_host
        )
        try:
            await mail.send(
                db,
                subject=subject,
                recipients=[user.email],
                body_html=html,
                body_text=body_text,
                kind="reminder",
                group_id=user.group_id,
            )
        except mail.MailHeld:
            # Tagesgrenze: nichts markieren, der nächste Lauf holt es nach.
            db.rollback()
            result["held"] = result.get("held", 0) + 1
            continue
        except Exception as exc:  # noqa: BLE001 — eine Person stoppt den Lauf nicht
            log.warning("Ablauf-Erinnerung an User %s fehlgeschlagen: %s", user_id, exc)
            db.rollback()
            result["failed"] += 1
            continue
        for item in items:
            item.row.reminder_sent_for = item.row.expires_at
        db.commit()
        result["users_mailed"] += 1
        result["items"] += len(items)


async def run_expiry_reminders(now: datetime | None = None) -> dict:
    """Täglicher Job: Sammelmails vor dem Ablauf verschicken.

    Returns ``{users_mailed, items, failed, skipped_no_email}`` — fürs Log.
    """
    now = now or datetime.now(timezone.utc)
    result = {"users_mailed": 0, "items": 0, "failed": 0, "skipped_no_email": 0}
    # Eigene Verbindung für die Sperre: Die Session gibt ihre Verbindung bei
    # jedem Commit an den Pool zurück, eine Session-Sperre hinge sonst am
    # falschen Objekt.
    with engine.connect() as lock_conn:
        locked = lock_conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY}
        ).scalar()
        lock_conn.commit()
        if not locked:
            log.info("Ablauf-Erinnerungen: läuft bereits in einem anderen Prozess")
            return result
        try:
            with SessionLocal() as db:
                # Befristete Konten: eigene Mails,
                # unabhängig vom Schalter „Ablauf-Erinnerungen“. Ein Fehler
                # dort hält die Freigabe-Erinnerungen nicht auf.
                try:
                    account = await account_expiry.run_mails(db, now)
                    if any(account.values()):
                        log.info("Konto-Ablauf-Mails: %s", account)
                except Exception:  # noqa: BLE001
                    db.rollback()
                    log.exception("Konto-Ablauf-Mails fehlgeschlagen")
                await _run(db, now, result)
        finally:
            lock_conn.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY}
            )
            lock_conn.commit()
    if result["users_mailed"] or result["failed"] or result["skipped_no_email"]:
        log.info("Ablauf-Erinnerungen: %s", result)
    return result
