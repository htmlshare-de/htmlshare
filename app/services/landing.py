"""Öffentliche Infoseite auf ``/`` und Impressum/Datenschutz.

Die Infoseite ist eine gewöhnliche HTMLShare-Seite: Der Admin wählt eine
öffentliche Freigabe, ``/`` bettet sie für nicht Angemeldete per iframe vom
Pages-Host ein. So bleibt die Cookie-Trennung erhalten. Taugt die Freigabe
nicht (mehr) — privat, Passwort, abgelaufen, gelöscht —, fällt ``/`` still
auf die Anmeldeseite zurück.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Page, PageShare
from . import settings as settings_repo
from .visibility import is_publicly_visible


def _usable(share: PageShare | None, page: Page | None) -> bool:
    return (
        share is not None
        and page is not None
        and page.deleted_at is None
        and share.password_hash is None
        and share.blocked_at is None
        and is_publicly_visible(share)
    )


def load_share(db: Session, share_id: int) -> PageShare | None:
    """Freigabe, wenn sie sich als Infoseite eignet, sonst ``None``."""
    share = db.get(PageShare, share_id)
    page = db.get(Page, share.page_id) if share is not None else None
    return share if _usable(share, page) else None


def landing_url(db: Session) -> str | None:
    """URL der eingebetteten Infoseite oder ``None`` (→ Anmeldeseite)."""
    if not settings_repo.get_scalar(db, "landing_enabled", False):
        return None
    share_id = settings_repo.get_scalar(db, "landing_share_id")
    pages_host = settings_repo.get_scalar(db, "pages_host", "")
    if not share_id or not pages_host:
        return None
    share = load_share(db, int(share_id))
    if share is None:
        return None
    return f"https://{pages_host}/p/{share.custom_slug or share.slug}"


@dataclass
class Candidate:
    share_id: int
    label: str


def candidates(db: Session, user_id: int) -> list[Candidate]:
    """Eigene Freigaben des Admins, die als Infoseite taugen."""
    rows = db.execute(
        select(PageShare, Page)
        .join(Page, Page.id == PageShare.page_id)
        .where(PageShare.user_id == user_id, PageShare.deleted_at.is_(None))
        .order_by(Page.title, PageShare.id)
    ).all()
    return [
        Candidate(share_id=s.id, label=f"{p.title} — {s.name}")
        for s, p in rows
        if _usable(s, p)
    ]


def legal_text(db: Session, key: str) -> str:
    """``imprint_text`` bzw. ``privacy_text``; leer = keine Seite."""
    return str(settings_repo.get_scalar(db, key, "") or "").strip()
