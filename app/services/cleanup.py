"""Endgültiges Löschen alter Soft-Delete-Einträge (DSGVO).

Soft-Delete behält Daten zunächst (Audit-Spur), aber sie sollen nicht
ewig liegen. Default-TTL: 30 Tage nach ``deleted_at``. Konfigurierbar in
``app_settings.cleanup_soft_delete_days`` (Systemeinstellungen,
„Papierkorb-Frist“). Konten löscht ``services.user_purge`` — jedes in eigener
Transaktion, samt Dateien.

Wird täglich per APScheduler-Job ausgeführt (siehe ``app.main``).
"""
from __future__ import annotations

import logging
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import (
    AccessLog,
    ApiToken,
    Folder,
    GithubLink,
    Link,
    LinkFolder,
    Page,
    PageTag,
    PageVersion,
    Tag,
    UserSession,
    UserToken,
)
from ..services import (
    account_expiry,
    audit as audit_service,
    backups as backups_service,
    links as links_service,
    oauth as oauth_service,
    responses as responses_service,
    settings as settings_repo,
    transfers as transfers_service,
    video_jobs,
    video_upload_links,
    user_purge,
)
from ..services.storage import UPLOAD_ROOT

log = logging.getLogger(__name__)

DEFAULT_SOFT_DELETE_DAYS = 30


def _ttl_days(db: Session) -> int:
    return user_purge.trash_days(db)


def _delete_page_files(page: Page) -> None:
    """Löscht das Upload-Verzeichnis einer Page (alle Versionen)."""
    pdir = UPLOAD_ROOT / str(page.uuid)
    if pdir.exists():
        shutil.rmtree(pdir, ignore_errors=True)


def run_cleanup() -> dict:
    """Löscht Soft-Delete-Einträge, deren ``deleted_at`` älter als TTL ist.

    Returns ein Dict mit den Anzahlen pro Tabelle — für Logs und Audit.
    """
    now = datetime.now(timezone.utc)
    # Konten zuerst und einzeln: Ein Fehler bei einem Konto darf weder die
    # anderen noch den Rest des Laufs zurückrollen.
    user_counts = user_purge.purge_due(now)
    # Befristete Konten: erst sperren, dann nach der
    # Löschfrist löschen — vor ``backups_service.cleanup``, das die
    # Sicherungen abgelaufener Konten stehen lässt.
    user_counts.update(account_expiry.lock_due(now))
    user_counts.update(account_expiry.purge_due(now))
    with SessionLocal() as db:
        ttl_days = _ttl_days(db)
        cutoff = now - timedelta(days=ttl_days)
        log.info(
            "Cleanup startet: alles mit deleted_at < %s (TTL %s Tage)",
            cutoff.isoformat(),
            ttl_days,
        )

        # --- Pages: erst Files vom Filesystem, dann DB-Cascade ---
        old_pages = db.execute(
            select(Page).where(
                Page.deleted_at.is_not(None), Page.deleted_at < cutoff
            )
        ).scalars().all()
        for page in old_pages:
            _delete_page_files(page)

        # FK-Reihenfolge: Kind-Tabellen zuerst, dann Eltern
        deleted_counts = dict(user_counts)

        # page_tags + page_versions + access_log + github_links hinge an pages — Cascade per FK
        # Wir löschen pages, der Rest folgt durch ondelete=CASCADE
        deleted_counts["pages"] = len(old_pages)
        for page in old_pages:
            db.delete(page)

        # Folders
        old_folders = db.execute(
            select(Folder).where(
                Folder.deleted_at.is_not(None), Folder.deleted_at < cutoff
            )
        ).scalars().all()
        for folder in old_folders:
            db.delete(folder)
        deleted_counts["folders"] = len(old_folders)

        # Linksammlung: erst einzelne Links, dann Ordner (nehmen ihre Links
        # über die Fremdschlüssel mit). Bilder nach dem Commit.
        link_uuids: list = []
        old_links = db.execute(
            select(Link).where(Link.deleted_at.is_not(None), Link.deleted_at < cutoff)
        ).scalars().all()
        for link in old_links:
            link_uuids.append(link.uuid)
            db.delete(link)
        db.flush()
        old_link_folders = db.execute(
            select(LinkFolder).where(
                LinkFolder.deleted_at.is_not(None), LinkFolder.deleted_at < cutoff
            )
        ).scalars().all()
        old_folder_ids = [folder.id for folder in old_link_folders]
        if old_folder_ids:
            # Ein Ordner geht immer mit seinem ganzen Teilbaum in den
            # Papierkorb — alle Unterordner stehen also selbst in der Liste.
            link_uuids.extend(
                db.execute(
                    select(Link.uuid).where(Link.folder_id.in_(old_folder_ids))
                ).scalars().all()
            )
            for folder in old_link_folders:
                db.expunge(folder)
            db.execute(delete(LinkFolder).where(LinkFolder.id.in_(old_folder_ids)))
        deleted_counts["links"] = len(link_uuids)
        deleted_counts["link_folders"] = len(old_folder_ids)

        # Tags
        old_tags = db.execute(
            select(Tag).where(
                Tag.deleted_at.is_not(None), Tag.deleted_at < cutoff
            )
        ).scalars().all()
        for tag in old_tags:
            db.delete(tag)
        deleted_counts["tags"] = len(old_tags)

        # Abgelaufene Sessions räumen (sind kein Soft-Delete, aber hier sinnvoll)
        expired_sessions = db.execute(
            select(UserSession).where(UserSession.expires_at < now)
        ).scalars().all()
        for sess in expired_sessions:
            db.delete(sess)
        deleted_counts["expired_sessions"] = len(expired_sessions)

        # Eingelöste / abgelaufene user_tokens räumen
        old_tokens = db.execute(
            select(UserToken).where(
                (UserToken.used_at.is_not(None)) | (UserToken.expires_at < now)
            )
        ).scalars().all()
        for tok in old_tokens:
            db.delete(tok)
        deleted_counts["used_or_expired_user_tokens"] = len(old_tokens)

        # Postkorb: Ablauf, Sendungen gelöschter Konten, Paket-Dateien
        deleted_counts.update(transfers_service.cleanup(db))

        # Sicherungen je Konto: Ablauf, hängende Läufe, gelöschte Konten, Dateien
        deleted_counts.update(backups_service.cleanup(db, now))

        # Einmal-Adressen fürs Ablegen von Videos
        deleted_counts["video_upload_links"] = video_upload_links.cleanup(db, now)
        # Aufträge der Video-Umwandlung im Endstatus nach 30 Tagen (ADR 0013)
        deleted_counts["video_jobs"] = video_jobs.cleanup(db, now)

        # Gespeicherte Eingaben der Schüler:innen: Aufbewahrungsfrist
        deleted_counts.update(responses_service.cleanup(db))

        # OAuth (ADR 0007, Phase 2): Codes, beendete Verbindungen, ungenutzte Clients
        deleted_counts.update(oauth_service.cleanup(db, now))

        # Audit-Log: Löschfrist (audit_retention_days, 0 = nie)
        deleted_counts.update(audit_service.cleanup(db, now))

        # Statistik: Aufrufe 90 Tage, Stundenzeilen 8 Tage, Tageszeilen 400 Tage
        from . import usage as usage_service

        deleted_counts.update(usage_service.cleanup(db, now))

        db.commit()
        links_service.remove_files(link_uuids)

        # Seitenverzeichnisse ohne Seite (Reste früherer Konto-Löschungen,
        # fehlgeschlagene Datei-Löschungen). Nach dem Commit: die Seiten, die
        # dieser Lauf gelöscht hat, sind dann auch aus der DB weg.
        deleted_counts["orphan_page_dirs_deleted"] = user_purge.sweep_orphan_page_dirs(db, now)
        log.info("Cleanup fertig: %s", deleted_counts)
        return deleted_counts
