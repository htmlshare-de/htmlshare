"""Sicherung je Konto: Export im Hintergrund.

Etappe 1 — nur der Export. Eine Lehrkraft fordert eine Sicherung an
(``POST /api/v1/me/backups``), der Job ``backups_tick`` baut sie im
Hintergrund, danach liegt sie bis zu ``backup_retention_days`` Tage unter
``uploads/_backups/<uuid>.zip`` zum Herunterladen bereit.

**Format:** Eine Sicherung ist ein gültiges ``htmlshare-package`` aus
denselben Bausteinen wie der Paket-Export (``services.packages``) — alle
Ordner und Seiten des Kontos, je Seite nur die aktive Version, Titelbilder.
Dazu kommen

- im Manifest der Block ``backup`` (Format-Version, App-Version, Commit,
  Alembic-Revision, Instanz, Zeitpunkt, Name, Prüfsummen der Zusatzdateien),
- ``.htmlshare/backup/account.json`` mit Tags (samt Zuordnung), Freigaben
  von Seiten und Ordnern (Name, Slug, Custom-Slug, öffentlich,
  Passwort-Hash, Ablauf, Eingaben-Modus) und Profil-Einstellungen.

Verweise laufen nur über Paketpfade, nie über Datenbank-IDs. Nicht dabei:
Statistik, Tokens, OAuth-Verbindungen, GitHub-Verknüpfungen, Name, E-Mail,
Passwort. Ausgelassen wird auch alles im Papierkorb.

**Extras (Etappe 5):** Auf Wunsch kommen ältere Versionen
(``versions.json`` und ``.htmlshare/backup/versions/<Seitenpfad>/v<n>/``)
und Eingaben der Schüler:innen (``responses.json``) dazu. Mit mindestens
einem Extra steht ``backup_format_version`` auf 2 und ``backup.extras``
nennt sie, sonst bleibt es bei 1. Eingaben nur mit dem Admin-Schalter
``backup_responses_allowed`` und dem Recht ``feature.responses``, nie in
automatischen Sicherungen. Beide zählen zur Größengrenze.

**Grenzen:** eine offene Sicherung je Person (409
``BACKUP_PENDING``, zusätzlich per Partial-Unique-Index), höchstens
``backup_max_per_day`` Anforderungen in 24 Stunden (429), je Person bleibt
nur die neueste fertige Sicherung. Größe: ``backup_max_mb`` oder, bei 0,
das Kontingent der Person zuzüglich 10 % und 50 MB — bewusst nicht
``max_import_mb``. Vor dem Bauen muss doppelt so viel Platz frei sein wie
geschätzt.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import shutil
import time
import uuid as uuid_pkg
import zipfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import and_, delete as sa_delete, func, or_, select, text, true
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..db import SessionLocal, engine
from ..exceptions import AppError, Conflict, NotFound
from ..models import Folder, FolderShare, Page, PageShare, PageTag, Tag, User, UserBackup
from ..schemas.package import META_DIR, PACKAGE_SUFFIX
from ..version import APP_VERSION, alembic_revision, git_commit
from . import knowledge as knowledge_service
from . import links as links_service
from . import localtime
from . import audit, group_lock, group_settings, mail, packages, settings as settings_repo, storage

if TYPE_CHECKING:
    from fastapi import Request

    from ..deps import CurrentUser

log = logging.getLogger(__name__)

BACKUP_DIR_NAME = "_backups"
# Steigt nur, wenn ein älterer Import die Sicherung falsch verstünde.
# Höchste Version, die dieser Stand schreibt und liest. Geschrieben wird 2 nur
# mit mindestens einem Extra (ältere Versionen, Eingaben), sonst weiter 1 —
# so spielen ältere Instanzen solche Sicherungen weiter ein.
BACKUP_FORMAT_VERSION = 2
BACKUP_FORMAT_VERSION_PLAIN = 1
ACCOUNT_JSON = f"{META_DIR}/backup/account.json"
VERSIONS_JSON = f"{META_DIR}/backup/versions.json"
RESPONSES_JSON = f"{META_DIR}/backup/responses.json"
VERSIONS_DIR = f"{META_DIR}/backup/versions"
EXTRA_VERSIONS, EXTRA_RESPONSES = "versions", "responses"
# versions.json beschreibt jede Datei der älteren Versionen (Pfad, Größe,
# SHA-256, rund 150 Byte je Datei) und wird beim Import ganz in den Speicher
# gelesen — wie manifest.json (packages.MAX_MANIFEST_BYTES = 1 MB), das die
# aktiven Versionen beschreibt. Ältere Versionen gibt es je Seite bis zu
# ``max_versions - 1``-mal, daher etwas mehr: 4 MB reichen für rund
# 25 000 Dateien. Größer → die Sicherung scheitert beim Erstellen mit Meldung,
# statt eine Datei zu liefern, die kein Import annimmt.
MAX_VERSIONS_JSON_BYTES = 4 * 1024 * 1024
MSG_VERSIONS_TOO_MANY = (
    "Die älteren Versionen bestehen aus zu vielen Dateien für eine Sicherung. "
    "Bitte ohne ältere Versionen erneut anfordern oder vorher im Profil aufräumen."
)

# Grenzen der Admin-Einstellungen (routers/admin.py prüft sie beim Speichern).
RETENTION_MIN, RETENTION_MAX = 1, 30
MAX_PER_DAY_MIN, MAX_PER_DAY_MAX = 1, 20
MAX_MB_MIN, MAX_MB_MAX = 0, 10240

# Bei backup_max_mb = 0: Kontingent + 10 % + 50 MB für Titelbilder und
# Manifest.
_MB = 1024 * 1024
_QUOTA_SLACK_BYTES = 50 * _MB
# Keine Seitenzahl-Grenze wie beim Import (500) — ein Konto darf mehr
# Seiten haben. Die Zahl schützt nur vor Ausreißern.
MAX_PAGES = 10_000

OPEN_STATUSES = ("pending", "running")
# Zeilen in diesen Zuständen räumt der Aufräumlauf nach HISTORY_DAYS weg.
FINAL_STATUSES = ("failed", "expired", "deleted", "applied")
HISTORY_DAYS = 30
# Länger als das läuft keine Sicherung — danach gilt sie als abgebrochen.
STUCK_AFTER = timedelta(hours=6)
# Fertige Datei ohne Zeile erst nach dieser Frist löschen: Zwischen dem
# Umbenennen und dem Commit des Jobs liegt ein kurzer Moment.
ORPHAN_GRACE = timedelta(hours=1)
# Höchstens so lange arbeitet ein Tick die Warteschlange ab.
_TICK_MAX_SECONDS = 60

# Schlüssel für ``pg_try_advisory_lock`` ("HSBK" als Zahl), siehe reminders.py.
ADVISORY_LOCK_KEY = 0x4853424B
# Eigener Schlüssel für den täglichen Job ``autobackup`` ("HSAB").
AUTOBACKUP_LOCK_KEY = 0x48534142

# Automatische Sicherung: Häufigkeit in Tagen, global.
AUTO_INTERVAL_MIN, AUTO_INTERVAL_MAX = 1, 365
# Download-Link aus der Mail: 24 Stunden ab Versand, ein Download.
TOKEN_TTL = timedelta(hours=24)
_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")

PROFILE_FIELDS = (
    "theme_pref",
    "dashboard_sort",
    "show_previews",
    "sidebar_collapsed",
    "notify_transfers",
    "notify_expiry",
    "knowledge_enabled",
    "backup_interval",
    "backup_mode",
)

MSG_NO_SPACE = "Auf dem Server ist gerade zu wenig Platz. Bitte später erneut versuchen."
MSG_FAILED = "Die Sicherung ist fehlgeschlagen. Bitte erneut versuchen."
MSG_EMPTY = "Das Konto enthält noch keine Seiten — es gibt nichts zu sichern."
MSG_STUCK = "Die Sicherung wurde abgebrochen, weil sie zu lange gedauert hat."
MSG_USER_GONE = "Das Konto ist nicht mehr aktiv."
MSG_RESPONSES_FORBIDDEN = (
    "Eingaben der Schüler:innen dürfen in deiner Sicherung nicht (mehr) enthalten sein. "
    "Bitte ohne Eingaben erneut anfordern."
)


def _msg_too_large(max_bytes: int, with_extras: bool) -> str:
    """Klare Meldung, wenn die Sicherung die Größengrenze überschreitet."""
    if with_extras:
        return (
            f"Mit älteren Versionen bzw. Eingaben ist die Sicherung zu groß "
            f"(höchstens {max_bytes // _MB} MB). Bitte ohne diese Extras erneut anfordern."
        )
    return f"Das Konto ist zu groß für eine Sicherung (höchstens {max_bytes // _MB} MB)."


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Einstellungen ----------------------------------------------------------

def _setting_int(db: Session, key: str, low: int, high: int) -> int:
    raw = settings_repo.get_scalar(db, key, settings_repo.DEFAULTS[key])
    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = int(settings_repo.DEFAULTS[key])
    return max(low, min(high, value))


def is_enabled(db: Session) -> bool:
    """Admin-Schalter ``backups_enabled`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "backups_enabled", False))


def require_enabled(db: Session) -> None:
    """404, solange Sicherungen ausgeschaltet sind — als gäbe es die Route nicht."""
    if not is_enabled(db):
        raise AppError(
            404, "BACKUPS_DISABLED", "Sicherungen sind auf diesem System ausgeschaltet."
        )


def retention_days(db: Session) -> int:
    return _setting_int(db, "backup_retention_days", RETENTION_MIN, RETENTION_MAX)


def max_per_day(db: Session) -> int:
    return _setting_int(db, "backup_max_per_day", MAX_PER_DAY_MIN, MAX_PER_DAY_MAX)


def max_mb(db: Session) -> int:
    """Eingestellte Größengrenze in MB; 0 = Kontingent der Person."""
    return _setting_int(db, "backup_max_mb", MAX_MB_MIN, MAX_MB_MAX)


def autobackup_enabled(db: Session) -> bool:
    """Admin-Schalter ``autobackup_enabled`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "autobackup_enabled", False))


def autobackup_active(db: Session) -> bool:
    """Automatische Sicherung wirksam: Sicherungen und Automatik sind an."""
    return is_enabled(db) and autobackup_enabled(db)


def autobackup_interval_days(db: Session) -> int:
    """Häufigkeit der automatischen Sicherung in Tagen (1–365, Standard 30)."""
    return _setting_int(db, "autobackup_interval_days", AUTO_INTERVAL_MIN, AUTO_INTERVAL_MAX)


def ready_mail_enabled(db: Session) -> bool:
    """Mail „Sicherung bereit“ nach einer automatischen Sicherung.

    Der Schlüssel heißt aus Etappe 1 noch ``backup_reminders_enabled``; eine
    reine Erinnerung ohne Sicherung gibt es nicht mehr.
    """
    return bool(settings_repo.get_scalar(db, "backup_reminders_enabled", False))


def mail_download_link_enabled(db: Session) -> bool:
    """Admin-Option ``backup_mail_download_link``: Mail mit Token-Link (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "backup_mail_download_link", False))


def responses_allowed_setting(db: Session) -> bool:
    """Admin-Schalter ``backup_responses_allowed`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "backup_responses_allowed", False))


def responses_allowed(db: Session, user: User) -> bool:
    """Darf diese Person Eingaben mitsichern? Schalter an **und** Recht ``feature.responses``."""
    from . import permissions  # spät: permissions → settings

    return responses_allowed_setting(db) and permissions.has(db, user, "feature.responses")


def counts_toward_quota(db: Session) -> bool:
    """Admin-Schalter ``backups_count_toward_quota`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "backups_count_toward_quota", False))


def counted_bytes(db: Session, user_id: int | None, *, exclude_id: int | None = None) -> int:
    """Größe der Sicherungen, die gegen das Kontingent zählen — sonst 0.

    Gezählt werden nur, wenn Sicherungen eingeschaltet sind und der Admin
    ``backups_count_toward_quota`` gesetzt hat: fertige Sicherungen
    (``export``/``ready``) und hochgeladene, noch nicht eingespielte
    Sicherungen (``import``/``pending``). ``user_id=None`` summiert über
    alle Konten (Admin-Statistik). ``exclude_id`` lässt eine Zeile aus —
    die Sicherung, die gerade eingespielt wird.
    """
    if not counts_toward_quota(db) or not is_enabled(db):
        return 0
    q = select(func.coalesce(func.sum(UserBackup.size_bytes), 0)).where(
        or_(
            and_(UserBackup.kind == "export", UserBackup.status == "ready"),
            and_(UserBackup.kind == "import", UserBackup.status == "pending"),
        )
    )
    if user_id is not None:
        q = q.where(UserBackup.user_id == user_id)
    if exclude_id is not None:
        q = q.where(UserBackup.id != exclude_id)
    return int(db.execute(q).scalar_one())



def counted_bytes_of_group(db: Session, gid: int, *, exclude_id: int | None = None) -> int:
    """``counted_bytes`` über alle Konten einer Gruppe (Speichergrenze je Gruppe)."""
    if not counts_toward_quota(db) or not is_enabled(db):
        return 0
    q = select(func.coalesce(func.sum(UserBackup.size_bytes), 0)).where(
        UserBackup.user_id.in_(
            select(User.id).where(User.group_id == gid, User.deleted_at.is_(None))
        ),
        or_(
            and_(UserBackup.kind == "export", UserBackup.status == "ready"),
            and_(UserBackup.kind == "import", UserBackup.status == "pending"),
        ),
    )
    if exclude_id is not None:
        q = q.where(UserBackup.id != exclude_id)
    return int(db.execute(q).scalar_one())


def counted_bytes_by_user(db: Session, user_ids: list[int]) -> dict[int, int]:
    """``counted_bytes`` für mehrere Konten in einer Abfrage; fehlende = 0."""
    if not user_ids or not counts_toward_quota(db) or not is_enabled(db):
        return {}
    rows = db.execute(
        select(UserBackup.user_id, func.coalesce(func.sum(UserBackup.size_bytes), 0))
        .where(
            UserBackup.user_id.in_(user_ids),
            or_(
                and_(UserBackup.kind == "export", UserBackup.status == "ready"),
                and_(UserBackup.kind == "import", UserBackup.status == "pending"),
            ),
        )
        .group_by(UserBackup.user_id)
    ).all()
    return {uid: int(total) for uid, total in rows}

def size_limit_bytes(db: Session, user: User) -> int:
    """Obergrenze der entpackten Seitendateien einer Sicherung."""
    configured = max_mb(db)
    if configured > 0:
        return configured * _MB
    quota = storage.effective_quota_mb(db, user) * _MB
    return quota + quota // 10 + _QUOTA_SLACK_BYTES


# --- Dateien ----------------------------------------------------------------

def backup_dir() -> Path:
    return storage.UPLOAD_ROOT / BACKUP_DIR_NAME


def file_path(row: UserBackup) -> Path:
    return backup_dir() / f"{row.uuid}.zip"


def links_path(row: UserBackup) -> Path:
    """Liste „alter Link → neuer Link“ eines eingespielten Imports (JSON)."""
    return backup_dir() / f"{row.uuid}.links.json"


def _tmp_path(row: UserBackup) -> Path:
    # Im selben Verzeichnis (selbes Volume), damit os.replace atomar ist.
    return backup_dir() / f".{row.uuid}.zip.tmp"


def download_name(db: Session, row: UserBackup) -> str:
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    day = localtime.to_local(row.ready_at or row.created_at or _now()).strftime("%Y-%m-%d")
    return packages.safe_segment(f"{app_name}-Sicherung-{day}", "Sicherung") + PACKAGE_SUFFIX


def _remove_file(row: UserBackup) -> bool:
    removed = False
    for path in (file_path(row), _tmp_path(row), links_path(row)):
        if path.exists():
            path.unlink(missing_ok=True)
            removed = True
    return removed


def disk_free_bytes() -> int:
    """Freier Platz auf dem Volume von ``_backups`` (in Tests ersetzbar)."""
    target = backup_dir()
    target.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(target).free


def stats(db: Session) -> dict:
    """Für die Admin-Karte: belegter Platz unter ``_backups`` und offene Jobs."""
    used = 0
    target = backup_dir()
    if target.is_dir():
        with os.scandir(target) as entries:
            for entry in entries:
                if entry.is_file(follow_symlinks=False):
                    used += entry.stat(follow_symlinks=False).st_size
    open_jobs = db.execute(
        select(func.count()).select_from(UserBackup).where(UserBackup.status.in_(OPEN_STATUSES))
    ).scalar_one()
    return {"used_bytes": used, "open_jobs": int(open_jobs)}


# --- Anfordern, Liste, Download, Löschen -------------------------------------

def _live_page_count(db: Session, user_id: int) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Page).where(
                Page.user_id == user_id, Page.deleted_at.is_(None)
            )
        ).scalar_one()
    )


def request_backup(
    db: Session,
    user: CurrentUser,
    *,
    request: Request | None = None,
    trigger: str = "manual",
    include_versions: bool = False,
    include_responses: bool = False,
) -> UserBackup:
    """Legt eine Sicherung als ``pending`` an. Caller commitet.

    ``include_versions`` nimmt die älteren Versionen mit (darf jede Person,
    die sichern darf), ``include_responses`` die Eingaben der Schüler:innen —
    nur mit ``backup_responses_allowed`` und dem Recht ``feature.responses``
    (403 ``BACKUP_RESPONSES_FORBIDDEN``). Automatische Sicherungen nehmen
    nie Eingaben mit.
    """
    if include_responses and (trigger != "manual" or not responses_allowed(db, user.user)):
        raise AppError(
            403,
            "BACKUP_RESPONSES_FORBIDDEN",
            "Eingaben der Schüler:innen dürfen in deiner Sicherung nicht enthalten sein.",
            field="include_responses",
        )
    open_row = db.execute(
        select(UserBackup.id).where(
            UserBackup.user_id == user.id,
            UserBackup.kind == "export",
            UserBackup.status.in_(OPEN_STATUSES),
        )
    ).first()
    if open_row is not None:
        raise Conflict("BACKUP_PENDING", "Es wird bereits eine Sicherung erstellt.")

    limit = max_per_day(db)
    since = _now() - timedelta(hours=24)
    recent = db.execute(
        select(func.count()).select_from(UserBackup).where(
            UserBackup.user_id == user.id,
            UserBackup.kind == "export",
            UserBackup.trigger == "manual",
            UserBackup.created_at >= since,
        )
    ).scalar_one()
    if trigger == "manual" and recent >= limit:
        raise AppError(
            429,
            "BACKUP_LIMIT",
            f"Höchstens {limit} Sicherung{'en' if limit != 1 else ''} in 24 Stunden. "
            "Bitte später erneut versuchen.",
        )

    if _live_page_count(db, user.id) == 0:
        raise AppError(422, "BACKUP_EMPTY", MSG_EMPTY)

    row = UserBackup(
        user_id=user.id,
        kind="export",
        status="pending",
        trigger=trigger,
        include_versions=bool(include_versions),
        include_responses=bool(include_responses),
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as exc:  # zweite Anfrage im selben Augenblick
        raise Conflict("BACKUP_PENDING", "Es wird bereits eine Sicherung erstellt.") from exc
    extras = row_extras(row)
    audit.write(
        db,
        action="backup.scheduled" if trigger == "scheduled" else "backup.requested",
        actor_user_id=user.id,
        target_type="backup",
        target_id=row.id,
        payload={"trigger": trigger, "extras": extras},
        request=request,
    )
    if row.include_responses:
        # Eigener Eintrag, damit es im Log auffällt.
        audit.write(
            db,
            action="backup.responses_included",
            actor_user_id=user.id,
            target_type="backup",
            target_id=row.id,
            payload={"trigger": trigger},
            request=request,
        )
    return row


def row_extras(row: UserBackup) -> list[str]:
    """Extras einer Sicherung als Liste wie in ``manifest.backup.extras``."""
    out = []
    if row.include_versions:
        out.append(EXTRA_VERSIONS)
    if row.include_responses:
        out.append(EXTRA_RESPONSES)
    return out


def _live_old_versions_bytes(db: Session, user_id: int) -> int:
    return int(storage.versions_summary(db, user_id)["bytes"])


def _responses_bytes(db: Session, user_id: int) -> int:
    """Gespeicherte Eingaben der Seitenfreigaben mit ``responses_mode != off``."""
    from ..models import ShareResponse

    return int(
        db.execute(
            select(func.coalesce(func.sum(ShareResponse.size_bytes), 0))
            .join(PageShare, PageShare.id == ShareResponse.share_id)
            .join(Page, Page.id == PageShare.page_id)
            .where(
                Page.user_id == user_id,
                Page.deleted_at.is_(None),
                PageShare.deleted_at.is_(None),
                PageShare.responses_mode != "off",
            )
        ).scalar_one()
    )


def estimate(db: Session, user: User) -> dict:
    """Schätzung fürs Formular (``GET /api/v1/me/backups/estimate``).

    ``base_bytes`` = aktive Versionen, ``versions_bytes`` = ältere Versionen,
    ``responses_bytes`` = gespeicherte Eingaben (nur wenn erlaubt, sonst 0),
    ``limit_bytes`` = Größengrenze der Sicherung. Entpackte Größen.
    """
    return {
        "base_bytes": storage.pages_used_bytes(db, user.id),
        "versions_bytes": _live_old_versions_bytes(db, user.id),
        "responses_bytes": _responses_bytes(db, user.id) if responses_allowed(db, user) else 0,
        "limit_bytes": size_limit_bytes(db, user),
    }


def list_backups(db: Session, user_id: int, limit: int = 20) -> list[UserBackup]:
    return list(
        db.execute(
            select(UserBackup)
            .where(
                UserBackup.user_id == user_id,
                UserBackup.kind == "export",
                UserBackup.status != "deleted",
            )
            .order_by(UserBackup.created_at.desc(), UserBackup.id.desc())
            .limit(limit)
        ).scalars()
    )


def get_own(db: Session, user_id: int, backup_uuid: str) -> UserBackup:
    """Eigene Sicherung oder 404 — fremde UUIDs sind nicht von fehlenden zu unterscheiden."""
    try:
        parsed = uuid_pkg.UUID(str(backup_uuid))
    except ValueError as exc:
        raise NotFound("backup", "Sicherung nicht gefunden.") from exc
    row = db.execute(
        select(UserBackup).where(
            UserBackup.uuid == parsed,
            UserBackup.user_id == user_id,
            UserBackup.kind == "export",
            UserBackup.status != "deleted",
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFound("backup", "Sicherung nicht gefunden.")
    return row


def open_download(
    db: Session,
    user: CurrentUser,
    backup_uuid: str,
    *,
    request: Request | None = None,
    via: str = "profile",
) -> tuple[UserBackup, Path]:
    """Prüft Eigentum und Zustand, vermerkt den Download. Caller commitet."""
    row = get_own(db, user.id, backup_uuid)
    if row.status != "ready":
        raise Conflict("BACKUP_NOT_READY", "Diese Sicherung ist nicht (mehr) verfügbar.")
    path = file_path(row)
    if not path.is_file():
        raise NotFound("backup", "Die Datei dieser Sicherung fehlt.")
    row.downloaded_at = _now()
    # Abgeholt: Ein noch offener Link aus der Mail wird damit überflüssig.
    row.download_token_hash = None
    row.download_token_expires_at = None
    audit.write(
        db,
        action="backup.downloaded",
        actor_user_id=user.id,
        target_type="backup",
        target_id=row.id,
        payload={"bytes": row.size_bytes, "via": via},
        request=request,
    )
    return row, path


def delete_backup(
    db: Session, user: CurrentUser, backup_uuid: str, *, request: Request | None = None
) -> None:
    """Datei löschen, Zeile als ``deleted`` behalten (zählt fürs Tageslimit). Caller commitet."""
    row = get_own(db, user.id, backup_uuid)
    if row.status == "running":
        raise Conflict(
            "BACKUP_RUNNING", "Die Sicherung wird gerade erstellt. Bitte kurz warten."
        )
    _remove_file(row)
    previous = row.status
    row.status = "deleted"
    audit.write(
        db,
        action="backup.deleted",
        actor_user_id=user.id,
        target_type="backup",
        target_id=row.id,
        payload={"status": previous},
        request=request,
    )


# --- Bauen ------------------------------------------------------------------

@dataclass
class _Built:
    page_count: int
    folder_count: int
    unpacked_bytes: int


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _account_data(db: Session, user: User, state) -> dict:
    """Inhalt von ``account.json`` — Verweise nur über Paketpfade."""
    page_paths: dict[int, str] = state.page_paths
    folder_paths: dict[int, str] = state.folder_paths

    tags_out: list[dict] = []
    tags = db.execute(
        select(Tag)
        .where(Tag.user_id == user.id, Tag.deleted_at.is_(None))
        .order_by(func.lower(Tag.name), Tag.id)
    ).scalars().all()
    assigned: dict[int, list[str]] = {}
    if tags and page_paths:
        for page_id, tag_id in db.execute(
            select(PageTag.page_id, PageTag.tag_id).where(
                PageTag.tag_id.in_([t.id for t in tags]),
                PageTag.page_id.in_(list(page_paths)),
            )
        ).all():
            assigned.setdefault(tag_id, []).append(page_paths[page_id])
    for tag in tags:
        tags_out.append(
            {"name": tag.name, "color": tag.color, "pages": sorted(assigned.get(tag.id, []))}
        )

    shares_out: list[dict] = []
    if page_paths:
        for share in db.execute(
            select(PageShare)
            .where(PageShare.page_id.in_(list(page_paths)), PageShare.deleted_at.is_(None))
            .order_by(PageShare.created_at, PageShare.id)
        ).scalars():
            shares_out.append(
                {
                    "type": "page",
                    "path": page_paths[share.page_id],
                    "name": share.name,
                    "slug": share.slug,
                    "custom_slug": share.custom_slug,
                    "is_public": bool(share.is_public),
                    "password_hash": share.password_hash,
                    "expires_at": _iso(share.expires_at),
                    "responses_mode": share.responses_mode or "off",
                }
            )
    if folder_paths:
        for share in db.execute(
            select(FolderShare)
            .where(FolderShare.folder_id.in_(list(folder_paths)), FolderShare.deleted_at.is_(None))
            .order_by(FolderShare.created_at, FolderShare.id)
        ).scalars():
            shares_out.append(
                {
                    "type": "folder",
                    "path": folder_paths[share.folder_id],
                    "name": share.name,
                    "slug": share.slug,
                    "custom_slug": share.custom_slug,
                    "is_public": bool(share.is_public),
                    "password_hash": share.password_hash,
                    "expires_at": _iso(share.expires_at),
                }
            )
    shares_out.sort(key=lambda s: (s["type"], s["path"]))

    return {
        "tags": tags_out,
        "shares": shares_out,
        "profile": {name: getattr(user, name) for name in PROFILE_FIELDS},
        # Linksammlung. Ältere Versionen
        # überlesen den Abschnitt (``AccountData``: unbekannte Felder egal).
        "links": links_service.export_data(db, user.id),
        # Mein Wissen (ADR 0015): Hausregeln und Themen, gültig und Vorschlag.
        "knowledge": knowledge_service.export_data(db, user.id),
    }


def _roots(db: Session, user_id: int) -> tuple[list[Folder], list[Page]]:
    """Oberste Ebene des Kontos, ohne Papierkorb.

    Ein lebender Ordner unter einem gelöschten wandert nach oben, ebenso
    eine wiederhergestellte Seite, deren Ordner noch im Papierkorb liegt.
    """
    folders = db.execute(
        select(Folder).where(Folder.user_id == user_id, Folder.deleted_at.is_(None))
    ).scalars().all()
    live = {f.id for f in folders}
    root_folders = sorted(
        (f for f in folders if f.parent_id is None or f.parent_id not in live),
        key=lambda f: (f.name.lower(), f.id),
    )
    pages = db.execute(
        select(Page).where(Page.user_id == user_id, Page.deleted_at.is_(None))
    ).scalars().all()
    root_pages = sorted(
        (p for p in pages if p.folder_id is None or p.folder_id not in live),
        key=lambda p: (p.title.lower(), p.id),
    )
    return root_folders, root_pages


def _too_large(state) -> AppError:
    return AppError(
        413, "EXPORT_TOO_LARGE",
        "Auswahl ist zu groß für ein Paket — bitte in kleineren Teilen exportieren.",
    )


def _count_bytes(state, size: int) -> None:
    """Extras zählen zur Größengrenze der Sicherung."""
    state.unpacked += size
    if state.unpacked > state.max_bytes:
        raise _too_large(state)


def _version_files(state, vdir: Path, prefix: str) -> list[dict]:
    """Dateien eines Versionsverzeichnisses nach ``prefix/`` ins ZIP — wie ``packages``."""
    files: list[dict] = []
    for root, dirs, names in os.walk(vdir):
        dirs.sort()
        for name in sorted(names):
            abs_path = Path(root) / name
            if abs_path.is_symlink():
                continue
            rel = abs_path.relative_to(vdir).as_posix()
            size = abs_path.stat().st_size
            _count_bytes(state, size)
            state.zf.write(abs_path, f"{prefix}/{rel}")
            files.append({"path": rel, "size": size, "sha256": packages._sha256_file(abs_path)})
    return files


def _versions_data(db: Session, state) -> dict:
    """Inhalt von ``versions.json``; schreibt die Dateien der älteren Versionen.

    Die aktive Version steht im Seitenpfad und nicht noch einmal unter
    ``versions/``. Fehlt ein Verzeichnis, steht die Version mit
    ``missing: true`` drin, ohne Abbruch. ``scorm`` und ``privacy_report``
    gehen nicht mit — sie werden am Ziel neu berechnet.
    """
    from ..models import PageVersion

    pages_out: list[dict] = []
    if not state.page_paths:
        return {"pages": pages_out}
    pages = {
        p.id: p
        for p in db.execute(select(Page).where(Page.id.in_(list(state.page_paths)))).scalars()
    }
    rows = db.execute(
        select(PageVersion)
        .where(PageVersion.page_id.in_(list(state.page_paths)))
        .order_by(PageVersion.page_id, PageVersion.version)
    ).scalars().all()
    by_page: dict[int, list] = {}
    for row in rows:
        page = pages[row.page_id]
        if row.version != page.active_version:
            by_page.setdefault(row.page_id, []).append(row)
    for page_id in sorted(by_page, key=lambda pid: state.page_paths[pid]):
        page, path = pages[page_id], state.page_paths[page_id]
        versions: list[dict] = []
        for row in by_page[page_id]:
            prefix = f"{VERSIONS_DIR}/{path}/v{row.version}"
            entry = {
                "version": row.version,
                "entry_file": row.entry_file,
                "note": row.note,
                "source": row.source,
                "created_at": _iso(row.created_at),
                "dir": prefix,
            }
            vdir = storage._version_dir(page.uuid, row.version)
            entry_path = vdir / row.entry_file
            if (
                vdir.is_dir()
                and not vdir.is_symlink()
                and entry_path.is_file()
                and not entry_path.is_symlink()
            ):
                entry["files"] = _version_files(state, vdir, prefix)
            else:
                entry["missing"] = True
                entry["files"] = []
            versions.append(entry)
        pages_out.append(
            {"path": path, "active_version": page.active_version, "versions": versions}
        )
    return {"pages": pages_out}


def _responses_data(db: Session, state) -> dict:
    """Inhalt von ``responses.json``: Eingaben je Seitenfreigabe mit Modus ≠ ``off``.

    Zugeordnet wird über den alten Slug der Freigabe (steht in ``account.json``).
    """
    from ..models import ScormAttempt, ShareResponse

    shares_out: list[dict] = []
    if not state.page_paths:
        return {"shares": shares_out}
    shares = db.execute(
        select(PageShare)
        .where(
            PageShare.page_id.in_(list(state.page_paths)),
            PageShare.deleted_at.is_(None),
            PageShare.responses_mode != "off",
        )
        .order_by(PageShare.created_at, PageShare.id)
    ).scalars().all()
    for share in shares:
        rows = db.execute(
            select(ShareResponse)
            .where(ShareResponse.share_id == share.id)
            .order_by(ShareResponse.created_at, ShareResponse.id)
        ).scalars().all()
        if not rows:
            continue
        attempts: dict[int, list] = {}
        for a in db.execute(
            select(ScormAttempt)
            .where(ScormAttempt.response_id.in_([r.id for r in rows]))
            .order_by(ScormAttempt.response_id, ScormAttempt.sco_key)
        ).scalars():
            attempts.setdefault(a.response_id, []).append(a)
        out = []
        for r in rows:
            out.append({
                "code": r.code,
                "state": r.state or {},
                "page_version": r.page_version,
                "submitted_at": _iso(r.submitted_at),
                "score": r.score,
                "score_max": r.score_max,
                "created_at": _iso(r.created_at),
                "updated_at": _iso(r.updated_at),
                "scorm": [
                    {
                        "sco_key": a.sco_key,
                        "page_version": a.page_version,
                        "cmi": a.cmi or {},
                        "completion": a.completion,
                        "success": a.success,
                        "score_scaled": a.score_scaled,
                        "score_raw": a.score_raw,
                        "score_max": a.score_max,
                        "total_time_s": a.total_time_s,
                        "created_at": _iso(a.created_at),
                        "updated_at": _iso(a.updated_at),
                    }
                    for a in attempts.get(r.id, [])
                ],
            })
        shares_out.append(
            {"path": state.page_paths[share.page_id], "slug": share.slug, "responses": out}
        )
    return {"shares": shares_out}


def _extra_file(
    zf: zipfile.ZipFile,
    state,
    name: str,
    data: dict,
    *,
    max_size: int | None = None,
    too_large: str = "",
) -> dict:
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    if max_size is not None and len(raw) > max_size:
        raise AppError(413, "BACKUP_VERSIONS_TOO_MANY", too_large)
    _count_bytes(state, len(raw))
    zf.writestr(name, raw)
    return {"path": name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def build_backup(
    db: Session,
    user: User,
    dest: Path,
    *,
    max_bytes: int,
    include_versions: bool = False,
    include_responses: bool = False,
) -> _Built:
    """Schreibt die Sicherung von ``user`` nach ``dest`` (wird überschrieben).

    Mit Extras kommen ``versions.json`` samt Dateien unter
    ``.htmlshare/backup/versions/`` und ``responses.json`` dazu; dann steht
    ``backup_format_version`` auf 2, sonst auf 1.
    """
    revision = alembic_revision(db)
    root_folders, root_pages = _roots(db, user.id)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
        state = packages.new_export_state(zf, max_bytes=max_bytes, max_pages=MAX_PAGES)
        items = packages.export_items(db, state, root_folders, root_pages)
        if state.pages == 0:
            raise AppError(422, "BACKUP_EMPTY", MSG_EMPTY)
        raw = json.dumps(
            _account_data(db, user, state), ensure_ascii=False, indent=2
        ).encode("utf-8")
        zf.writestr(ACCOUNT_JSON, raw)
        files = [
            {"path": ACCOUNT_JSON, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        ]
        extras: list[str] = []
        if include_versions:
            extras.append(EXTRA_VERSIONS)
            files.append(
                _extra_file(
                    zf, state, VERSIONS_JSON, _versions_data(db, state),
                    max_size=MAX_VERSIONS_JSON_BYTES, too_large=MSG_VERSIONS_TOO_MANY,
                )
            )
        if include_responses:
            extras.append(EXTRA_RESPONSES)
            files.append(_extra_file(zf, state, RESPONSES_JSON, _responses_data(db, state)))
        manifest = packages.base_manifest(items, exported_by=user.display_name)
        manifest["backup"] = {
            "backup_format_version": BACKUP_FORMAT_VERSION if extras else BACKUP_FORMAT_VERSION_PLAIN,
            "app_version": APP_VERSION,
            "git_commit": git_commit(),
            "alembic_revision": revision,
            "instance": {
                "share_host": settings_repo.get_scalar(db, "share_host", "") or "",
                "pages_host": settings_repo.get_scalar(db, "pages_host", "") or "",
            },
            "created_at": _now().isoformat(),
            "user_display_name": user.display_name,
            "files": files,
        }
        if extras:
            manifest["backup"]["extras"] = extras
        # Herkunft für „Links reparieren“ nach dem Einspielen:
        # ``source`` (Hosts) und je Seite ``origin.slugs`` wie beim Paket-Export.
        packages._attach_origin(db, state, items, manifest)
        packages.write_manifest(zf, manifest)
    return _Built(page_count=state.pages, folder_count=state.folders, unpacked_bytes=state.unpacked)


def extra_files(manifest: dict) -> dict[str, int]:
    """``backup.files`` als Pfad → Größe, für ``packages._plan_import(extra_allowed=…)``."""
    block = manifest.get("backup") if isinstance(manifest, dict) else None
    files = block.get("files") if isinstance(block, dict) else None
    out: dict[str, int] = {}
    for entry in files or []:
        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
            size = entry.get("size")
            out[entry["path"]] = size if isinstance(size, int) else -1
    return out


def _fail(db: Session, row: UserBackup, message: str) -> None:
    row.status = "failed"
    row.error = message[:500]
    audit.write(
        db,
        action="backup.failed",
        actor_user_id=row.user_id,
        target_type="backup",
        target_id=row.id,
        payload={"trigger": row.trigger, "error": row.error},
    )


def _expired_owner():
    """Konten, die wegen Ablauf gesperrt sind."""
    return select(User.id).where(User.expired_at.is_not(None), User.deleted_at.is_(None))


def _claim_next(db: Session, *, only_expired: bool = False) -> int | None:
    """Älteste offene Sicherung auf ``running`` setzen und committen.

    ``only_expired``: nur Sicherungen abgelaufener Konten — sie werden auch
    gebaut, wenn Sicherungen auf der Instanz ausgeschaltet sind.
    """
    conds = [UserBackup.kind == "export", UserBackup.status == "pending"]
    if only_expired:
        conds.append(UserBackup.user_id.in_(_expired_owner()))
    row = db.execute(
        select(UserBackup)
        .where(*conds)
        .order_by(UserBackup.created_at, UserBackup.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()
    if row is None:
        db.rollback()
        return None
    row.status = "running"
    row.started_at = _now()
    db.commit()
    return row.id


def process_next(db: Session, *, only_expired: bool = False) -> bool:
    """Eine offene Sicherung bauen. ``False``, wenn keine mehr offen ist."""
    backup_id = _claim_next(db, only_expired=only_expired)
    if backup_id is None:
        return False
    row = db.get(UserBackup, backup_id)
    user = db.get(User, row.user_id)
    # Wegen Ablauf gesperrte Konten dürfen noch sichern.
    if user is None or user.deleted_at is not None or not (user.is_active or user.is_expired):
        _fail(db, row, MSG_USER_GONE)
        db.commit()
        return True

    # Grenzen, Aufbewahrung und Mail folgen der Gruppe dieses Kontos.
    group_settings.apply_user(db, user)
    max_bytes = size_limit_bytes(db, user)
    include_versions, include_responses = bool(row.include_versions), bool(row.include_responses)
    if include_responses and not responses_allowed(db, user):
        # Inzwischen ausgeschaltet oder das Recht entzogen: nicht still ohne bauen.
        _fail(db, row, MSG_RESPONSES_FORBIDDEN)
        db.commit()
        return True
    too_large = _msg_too_large(max_bytes, include_versions or include_responses)
    estimate = storage.pages_used_bytes(db, user.id)
    if include_versions:
        estimate += _live_old_versions_bytes(db, user.id)
    if include_responses:
        estimate += _responses_bytes(db, user.id)
    if estimate > max_bytes:
        _fail(db, row, too_large)
        db.commit()
        return True
    try:
        free = disk_free_bytes()
    except OSError:
        free = 0
    if free < 2 * estimate:
        log.warning(
            "Sicherung %s: zu wenig Platz (frei %s, geschätzt %s)", row.uuid, free, estimate
        )
        _fail(db, row, MSG_NO_SPACE)
        db.commit()
        return True

    tmp, final = _tmp_path(row), file_path(row)
    try:
        built = build_backup(
            db, user, tmp, max_bytes=max_bytes,
            include_versions=include_versions, include_responses=include_responses,
        )
        os.replace(tmp, final)
    except AppError as exc:
        tmp.unlink(missing_ok=True)
        db.rollback()
        message = exc.detail.get("message") if isinstance(exc.detail, dict) else str(exc.detail)
        if isinstance(exc.detail, dict) and exc.detail.get("code") == "EXPORT_TOO_LARGE":
            message = too_large
        row = db.get(UserBackup, backup_id)
        _fail(db, row, message or MSG_FAILED)
        db.commit()
        return True
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        db.rollback()
        log.warning("Sicherung %s: Dateifehler: %s", backup_id, exc)
        row = db.get(UserBackup, backup_id)
        _fail(db, row, MSG_NO_SPACE if getattr(exc, "errno", None) == 28 else MSG_FAILED)
        db.commit()
        return True
    except Exception:  # noqa: BLE001 — eine kaputte Sicherung stoppt den Job nicht
        tmp.unlink(missing_ok=True)
        db.rollback()
        log.exception("Sicherung %s unerwartet gescheitert", backup_id)
        row = db.get(UserBackup, backup_id)
        _fail(db, row, MSG_FAILED)
        db.commit()
        return True

    db.rollback()  # Lese-Transaktion beenden, dann gesperrt nachladen
    row = db.execute(
        select(UserBackup).where(UserBackup.id == backup_id).with_for_update()
    ).scalar_one_or_none()
    if row is None or row.status != "running":
        # Inzwischen gelöscht oder vom Aufräumlauf abgebrochen.
        final.unlink(missing_ok=True)
        db.commit()
        return True

    now = _now()
    row.status = "ready"
    row.size_bytes = final.stat().st_size
    row.page_count = built.page_count
    row.folder_count = built.folder_count
    row.ready_at = now
    row.expires_at = now + timedelta(days=retention_days(db))
    row.error = None
    # Nur die neueste fertige Sicherung je Person bleibt.
    older = db.execute(
        select(UserBackup).where(
            UserBackup.user_id == row.user_id,
            UserBackup.kind == "export",
            UserBackup.status == "ready",
            UserBackup.id != row.id,
        )
    ).scalars().all()
    for old in older:
        _remove_file(old)
        old.status = "expired"
    audit.write(
        db,
        action="backup.created",
        actor_user_id=row.user_id,
        target_type="backup",
        target_id=row.id,
        payload={
            "bytes": row.size_bytes,
            "pages": built.page_count,
            "folders": built.folder_count,
            "trigger": row.trigger,
            "extras": row_extras(row),
        },
    )
    db.commit()
    if row.trigger == "scheduled":
        notify_ready(db, backup_id)
    return True


def tick() -> dict:
    """Job-Einstieg (APScheduler, alle 15 s): offene Sicherungen bauen.

    Solange ``backups_enabled`` aus ist, baut er nur die Sicherungen wegen
    Ablauf gesperrter Konten. Die Advisory-Sperre
    hält es bei einem Bau zur Zeit, auch mit mehreren Prozessen.
    """
    result = {"processed": 0}
    with SessionLocal() as db:
        # Mit Gruppen genügt es, dass Sicherungen in einer Gruppe an sind.
        only_expired = not group_settings.any_scope(db, is_enabled)
        if only_expired:
            waiting = db.execute(
                select(UserBackup.id)
                .where(
                    UserBackup.kind == "export",
                    UserBackup.status == "pending",
                    UserBackup.user_id.in_(_expired_owner()),
                )
                .limit(1)
            ).first()
            if waiting is None:
                return result
    with engine.connect() as lock_conn:
        locked = lock_conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY}
        ).scalar()
        lock_conn.commit()
        if not locked:
            return result
        try:
            deadline = time.monotonic() + _TICK_MAX_SECONDS
            with SessionLocal() as db:
                while time.monotonic() < deadline and process_next(
                    db, only_expired=only_expired
                ):
                    result["processed"] += 1
        finally:
            lock_conn.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY}
            )
            lock_conn.commit()
    if result["processed"]:
        log.info("Sicherungen: %s", result)
    return result


# --- Automatische Sicherung (Etappe 4) ----------------------------
#
# Der Job ``autobackup`` (täglich 06:35) legt für jede Person mit
# ``backup_mode='create'`` eine Sicherung ``trigger='scheduled'`` an, sobald
# die letzte fertige Sicherung älter als ``autobackup_interval_days`` ist.
# Gebaut wird sie wie jede andere vom ``backups_tick``; danach schickt der
# Tick die Mail „Sicherung bereit“ (``notify_ready``). Scheitert der Versand,
# holt der nächste Morgenlauf ihn nach (``notify_pending``).


def last_ready_at(db: Session, user_id: int) -> datetime | None:
    """Zeitpunkt der letzten fertig gewordenen Sicherung — egal ob manuell
    oder automatisch, heruntergeladen, abgelaufen oder inzwischen gelöscht."""
    return db.execute(
        select(func.max(UserBackup.ready_at)).where(
            UserBackup.user_id == user_id,
            UserBackup.kind == "export",
            UserBackup.ready_at.is_not(None),
        )
    ).scalar_one()


def next_due_at(db: Session, user_id: int) -> datetime | None:
    """Ab wann der Morgenlauf die nächste automatische Sicherung anlegt.

    ``None`` heißt: beim nächsten Lauf (es gibt noch keine Sicherung).
    """
    last = last_ready_at(db, user_id)
    if last is None:
        return None
    return last + timedelta(days=autobackup_interval_days(db))


def unfetched_backup(db: Session, user: User | None) -> UserBackup | None:
    """Fertige, noch nicht heruntergeladene Sicherung für die rote Markierung.

    Nur bei eingeschalteter Automatik (Admin und Person) — sonst ``None``,
    ohne nach Sicherungen zu fragen. Eine Abfrage über ``ix_user_backups_unfetched``.
    """
    if user is None or getattr(user, "backup_mode", "off") != "create":
        return None
    if not autobackup_active(db):
        return None
    return db.execute(
        select(UserBackup)
        .where(
            UserBackup.user_id == user.id,
            UserBackup.kind == "export",
            UserBackup.status == "ready",
            UserBackup.downloaded_at.is_(None),
        )
        .order_by(UserBackup.ready_at.desc(), UserBackup.id.desc())
        .limit(1)
    ).scalar_one_or_none()


def _due_users(db: Session, now: datetime, owners=None) -> list[User]:
    """Personen, für die heute eine automatische Sicherung fällig ist.

    ``owners`` grenzt auf eine Partition aus ``group_settings.each_partition``
    ein; die Häufigkeit ist die der Werte, mit denen die Sitzung gerade liest.
    """
    cutoff = now - timedelta(days=autobackup_interval_days(db))
    last_ready = (
        select(func.max(UserBackup.ready_at))
        .where(
            UserBackup.user_id == User.id,
            UserBackup.kind == "export",
            UserBackup.ready_at.is_not(None),
        )
        .correlate(User)
        .scalar_subquery()
    )
    open_backup = (
        select(UserBackup.id)
        .where(
            UserBackup.user_id == User.id,
            UserBackup.kind == "export",
            UserBackup.status.in_(OPEN_STATUSES),
        )
        .correlate(User)
        .exists()
    )
    return list(
        db.execute(
            select(User)
            .where(
                User.backup_mode == "create",
                User.is_active.is_(True),
                User.deleted_at.is_(None),
                User.email.is_not(None),
                User.email != "",
                ~open_backup,
                or_(last_ready.is_(None), last_ready <= cutoff),
                *([owners] if owners is not None else []),
            )
            .order_by(User.id)
        ).scalars()
    )


def schedule_due(db: Session, now: datetime | None = None) -> dict:
    """Fällige automatische Sicherungen anlegen, je Person committet.

    Sie zählen nicht gegen das Tageslimit für manuelle Anforderungen. Ein
    leeres Konto wird still übersprungen.
    """
    now = now or _now()
    result = {"scheduled": 0, "skipped_empty": 0, "skipped_conflict": 0}
    from ..deps import CurrentUser  # zur Laufzeit, wie in den Routern

    # Je Gruppe mit eigenen Werten ein Durchgang.
    due: list[tuple[User, int | None]] = []
    for owners in group_settings.each_partition(db):
        if autobackup_active(db):
            due.extend((u, u.group_id) for u in _due_users(db, now, owners))

    for user, gid in due:
        if group_lock.mode(db, gid) is not None:
            continue  # Notschalter: automatische Sicherungen pausieren
        group_settings.apply(db, gid)
        actor = CurrentUser(user=user, auth_method="session")
        try:
            # Nie Eingaben; ältere Versionen nur mit dem Profil-Häkchen.
            request_backup(
                db, actor, trigger="scheduled",
                include_versions=bool(user.backup_auto_versions),
            )
        except Conflict:
            db.rollback()
            result["skipped_conflict"] += 1
            continue
        except AppError as exc:
            db.rollback()
            if isinstance(exc.detail, dict) and exc.detail.get("code") == "BACKUP_EMPTY":
                result["skipped_empty"] += 1
                continue
            raise
        db.commit()
        result["scheduled"] += 1
    group_settings.apply(db, None)
    return result


def _fmt_local(value: datetime) -> str:
    return localtime.fmt_datetime(value)


def _fmt_bytes(n: int | None) -> str:
    if not n:
        return "0 KB"
    if n < _MB:
        return f"{max(1, round(n / 1024))} KB"
    return f"{n / _MB:.1f} MB".replace(".", ",")


def render_ready_mail(
    db: Session,
    user: User,
    row: UserBackup,
    *,
    token: str | None,
    token_expires_at: datetime | None,
) -> tuple[str, str, str]:
    """Betreff, HTML und Text der Mail „Sicherung bereit“."""
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    share_host = settings_repo.get_scalar(db, "share_host", "") or ""
    base = f"https://{share_host}"
    ctx = {
        "subject": f"Deine Sicherung in {app_name} ist bereit",
        "first_name": user.first_name,
        "app_name": app_name,
        "created_local": _fmt_local(row.ready_at or _now()),
        "expires_local": _fmt_local(row.expires_at) if row.expires_at else "",
        "page_count": row.page_count or 0,
        "size": _fmt_bytes(row.size_bytes),
        "interval_days": autobackup_interval_days(db),
        "profile_url": f"{base}/profil#sicherung",
        "token_url": f"{base}/b/{token}" if token else "",
        "token_until": _fmt_local(token_expires_at) if token_expires_at else "",
    }
    env = mail._mail_templates.env
    html = env.get_template("mail/backup_ready.html").render(**ctx)
    body_text = env.get_template("mail/backup_ready.txt").render(**ctx)
    return ctx["subject"], html, body_text


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def _send_mail(db: Session, **kwargs) -> None:
    """``mail.send`` aus dem synchronen Job (eigene Event-Loop im Thread)."""
    asyncio.run(mail.send(db, **kwargs))


def notify_ready(db: Session, backup_id: int, now: datetime | None = None) -> str:
    """Mail „Sicherung bereit“ für eine automatische Sicherung.

    Rückgabe ``sent``, ``skipped`` oder ``failed``. Gesendet wird nur, wenn
    Automatik und Mail im Admin an sind, SMTP eingerichtet ist, die Person
    die Automatik noch an hat und eine Adresse besitzt, die Sicherung fertig
    und nicht abgeholt ist und für sie noch keine Mail ging. Token-Hash und
    ``backup_last_notified_at`` werden erst nach erfolgreichem Versand
    gespeichert und committet — scheitert er, bleibt alles, wie es war.
    """
    now = now or _now()
    if not autobackup_active(db) or not ready_mail_enabled(db):
        return "skipped"
    if not mail.is_configured(mail.load_settings(db)):
        return "skipped"
    row = db.get(UserBackup, backup_id)
    if (
        row is None
        or row.kind != "export"
        or row.trigger != "scheduled"
        or row.status != "ready"
        or row.downloaded_at is not None
    ):
        return "skipped"
    user = db.get(User, row.user_id)
    if (
        user is None
        or user.deleted_at is not None
        or not user.is_active
        or user.backup_mode != "create"
        or not user.email
        # Notschalter: Die Mail geht nach dem Entsperren raus.
        or group_lock.mode(db, user.group_id) is not None
    ):
        return "skipped"
    if (
        user.backup_last_notified_at is not None
        and row.ready_at is not None
        and user.backup_last_notified_at >= row.ready_at
    ):
        return "skipped"

    token = token_expires = None
    # Sicherungen mit Eingaben bekommen nie einen Token-Link.
    if mail_download_link_enabled(db) and not row.include_responses:
        token = secrets.token_urlsafe(32)
        token_expires = now + TOKEN_TTL
    subject, html, body_text = render_ready_mail(
        db, user, row, token=token, token_expires_at=token_expires
    )
    try:
        _send_mail(
            db, subject=subject, recipients=[user.email], body_html=html, body_text=body_text,
            kind="backup", group_id=user.group_id,
        )
    except mail.MailHeld:
        # Tagesgrenze: nichts markieren, der nächste Lauf holt es nach.
        db.rollback()
        return "skipped"
    except Exception as exc:  # noqa: BLE001 — eine Person stoppt den Lauf nicht
        log.warning("Mail „Sicherung bereit“ an User %s fehlgeschlagen: %s", user.id, exc)
        db.rollback()
        return "failed"
    if token is not None:
        row.download_token_hash = _hash_token(token)
        row.download_token_expires_at = token_expires
    user.backup_last_notified_at = now
    audit.write(
        db,
        action="backup.ready_mail_sent",
        actor_user_id=user.id,
        target_type="backup",
        target_id=row.id,
        payload={"trigger": row.trigger, "download_link": token is not None},
    )
    db.commit()
    return "sent"


def notify_pending(db: Session, now: datetime | None = None) -> dict:
    """Mails nachholen, deren Versand nach dem Bau gescheitert ist."""
    now = now or _now()
    result = {"mailed": 0, "mail_failed": 0}
    rows = db.execute(
        select(UserBackup.id, User.group_id)
        .join(User, User.id == UserBackup.user_id)
        .where(
            UserBackup.kind == "export",
            UserBackup.trigger == "scheduled",
            UserBackup.status == "ready",
            UserBackup.downloaded_at.is_(None),
            User.backup_mode == "create",
            or_(
                User.backup_last_notified_at.is_(None),
                User.backup_last_notified_at < UserBackup.ready_at,
            ),
        )
        .order_by(UserBackup.id)
    ).all()
    for backup_id, gid in rows:
        # ``notify_ready`` prüft Automatik und Mail mit den Werten der Gruppe.
        group_settings.apply(db, gid)
        outcome = notify_ready(db, backup_id, now)
        if outcome == "sent":
            result["mailed"] += 1
        elif outcome == "failed":
            result["mail_failed"] += 1
    group_settings.apply(db, None)
    return result


def run_autobackup(now: datetime | None = None) -> dict:
    """Täglicher Job (06:35): automatische Sicherungen anlegen, Mails nachholen.

    Tut nichts, solange ``backups_enabled`` oder ``autobackup_enabled`` aus
    ist. Eigene Advisory-Sperre, damit bei mehreren Prozessen nur einer läuft.
    """
    now = now or _now()
    result = {
        "scheduled": 0, "skipped_empty": 0, "skipped_conflict": 0,
        "mailed": 0, "mail_failed": 0,
    }
    with SessionLocal() as db:
        if not group_settings.any_scope(db, autobackup_active):
            return result
    with engine.connect() as lock_conn:
        locked = lock_conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": AUTOBACKUP_LOCK_KEY}
        ).scalar()
        lock_conn.commit()
        if not locked:
            log.info("Automatische Sicherung: läuft bereits in einem anderen Prozess")
            return result
        try:
            with SessionLocal() as db:
                result.update(notify_pending(db, now))
                result.update(schedule_due(db, now))
        finally:
            lock_conn.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": AUTOBACKUP_LOCK_KEY}
            )
            lock_conn.commit()
    if any(result.values()):
        log.info("Automatische Sicherung: %s", result)
    return result


# --- Download per Link aus der Mail -----------------------------------------


def open_token_download(
    db: Session, token: str, *, request: Request | None = None, now: datetime | None = None
) -> tuple[UserBackup, Path] | None:
    """Sicherung zum Token-Link oder ``None`` (unbekannt, abgelaufen, benutzt).

    Gesucht wird nach dem SHA-256 des Tokens, nie nach dem Token selbst. Ein
    Treffer macht den Token sofort ungültig und vermerkt ``downloaded_at``.
    Caller commitet. Ist die Admin-Option inzwischen aus, gilt kein Link mehr.
    """
    now = now or _now()
    if not isinstance(token, str) or not _TOKEN_RE.match(token):
        return None
    digest = _hash_token(token)
    row = db.execute(
        select(UserBackup).where(UserBackup.download_token_hash == digest).with_for_update()
    ).scalar_one_or_none()
    if row is None or not hmac.compare_digest(row.download_token_hash or "", digest):
        return None
    expires = row.download_token_expires_at
    user = db.get(User, row.user_id)
    # Ohne Anmeldung: Es zählen die Schalter der Gruppe des Kontos.
    with group_settings.scope_user(db, user):
        if not is_enabled(db) or not mail_download_link_enabled(db):
            return None
    usable = (
        expires is not None
        and expires > now
        and row.kind == "export"
        and row.status == "ready"
        and user is not None
        and user.deleted_at is None
        and user.is_active
    )
    path = file_path(row)
    # Ab hier ist der Token in jedem Fall verbraucht.
    row.download_token_hash = None
    row.download_token_expires_at = None
    if not usable or not path.is_file():
        return None
    row.downloaded_at = now
    audit.write(
        db,
        action="backup.downloaded",
        actor_user_id=row.user_id,
        target_type="backup",
        target_id=row.id,
        payload={"bytes": row.size_bytes, "via": "token"},
        request=request,
    )
    return row, path


# --- Aufräumen (täglich über services.cleanup) ------------------------------

def cleanup(db: Session, now: datetime | None = None) -> dict:
    """Ablauf, hängende Läufe, gelöschte Konten, verwaiste Dateien. Caller commitet."""
    now = now or _now()
    counts = {
        "backups_expired": 0,
        "backups_stuck_failed": 0,
        "backups_user_gone": 0,
        "backups_history_deleted": 0,
        "backup_files_deleted": 0,
        "backup_imports_expired": 0,
    }

    # Sicherungen wegen Ablauf gesperrter Konten bleiben bis zur Löschung des
    # Kontos liegen: weder Aufbewahrungsfrist noch „Konto weg“.
    # Das Konto nimmt sie beim Löschen mit (user_purge).
    kept = _expired_owner()

    for row in db.execute(
        select(UserBackup).where(
            UserBackup.status == "ready",
            UserBackup.expires_at < now,
            or_(UserBackup.kind != "export", UserBackup.user_id.not_in(kept)),
        )
    ).scalars():
        if _remove_file(row):
            counts["backup_files_deleted"] += 1
        row.status = "expired"
        counts["backups_expired"] += 1

    # Hochgeladene Sicherungen, die nie eingespielt wurden, und die
    # Linklisten eingespielter: dieselbe Aufbewahrung wie beim Export.
    for row in db.execute(
        select(UserBackup).where(
            UserBackup.kind == "import",
            UserBackup.status == "pending",
            UserBackup.expires_at < now,
        )
    ).scalars():
        if _remove_file(row):
            counts["backup_files_deleted"] += 1
        row.status = "expired"
        counts["backup_imports_expired"] += 1
    for row in db.execute(
        select(UserBackup).where(
            UserBackup.kind == "import",
            UserBackup.status == "applied",
            UserBackup.expires_at < now,
        )
    ).scalars():
        if _remove_file(row):
            counts["backup_files_deleted"] += 1

    for row in db.execute(
        select(UserBackup).where(
            UserBackup.status == "running",
            func.coalesce(UserBackup.started_at, UserBackup.created_at) < now - STUCK_AFTER,
        )
    ).scalars():
        if _remove_file(row):
            counts["backup_files_deleted"] += 1
        row.status = "failed"
        row.error = MSG_STUCK
        counts["backups_stuck_failed"] += 1

    # Abgelaufene Download-Links aus der Mail: Hash entfernen.
    for row in db.execute(
        select(UserBackup).where(
            UserBackup.download_token_hash.is_not(None),
            UserBackup.download_token_expires_at < now,
        )
    ).scalars():
        row.download_token_hash = None
        row.download_token_expires_at = None

    # Zeilen per Bulk-DELETE: Der Aufräumlauf hat womöglich schon Konten
    # zum Löschen vorgemerkt, deren CASCADE dieselben Zeilen träfe.
    gone = select(User.id).where(
        or_(
            User.deleted_at.is_not(None),
            and_(User.is_active.is_(False), User.expired_at.is_(None)),
        )
    )
    doomed: list[int] = []
    for row in db.execute(
        select(UserBackup).where(UserBackup.user_id.in_(gone))
    ).scalars().all():
        if _remove_file(row):
            counts["backup_files_deleted"] += 1
        doomed.append(row.id)
    counts["backups_user_gone"] = len(doomed)

    history: list[int] = []
    for row in db.execute(
        select(UserBackup).where(
            UserBackup.status.in_(FINAL_STATUSES),
            UserBackup.created_at < now - timedelta(days=HISTORY_DAYS),
            # Der Vermerk „heruntergeladen“ beendet die Erinnerungen.
            UserBackup.user_id.not_in(kept),
            UserBackup.id.not_in(doomed) if doomed else true(),
        )
    ).scalars().all():
        _remove_file(row)
        history.append(row.id)
    counts["backups_history_deleted"] = len(history)

    if doomed or history:
        db.execute(
            sa_delete(UserBackup)
            .where(UserBackup.id.in_(doomed + history))
            .execution_options(synchronize_session="fetch")
        )
    counts["backup_files_deleted"] += _remove_orphans(db, now)
    return counts


def _remove_orphans(db: Session, now: datetime) -> int:
    """Dateien unter ``_backups`` ohne passende Zeile löschen.

    ``<uuid>.zip`` bleibt für fertige Sicherungen und offene Importe,
    ``.<uuid>.zip.tmp`` für laufende (auch ein Upload, der noch schreibt —
    seine Änderungszeit ist frisch), ``<uuid>.links.json`` für eingespielte.
    """
    target = backup_dir()
    if not target.is_dir():
        return 0
    # Fertige Sicherungen und hochgeladene, noch nicht eingespielte.
    ready = {
        str(u)
        for u in db.execute(
            select(UserBackup.uuid).where(
                or_(
                    UserBackup.status == "ready",
                    and_(UserBackup.kind == "import", UserBackup.status == "pending"),
                )
            )
        ).scalars()
    }
    applied = {
        str(u)
        for u in db.execute(
            select(UserBackup.uuid).where(
                UserBackup.kind == "import", UserBackup.status == "applied"
            )
        ).scalars()
    }
    running = {
        str(u)
        for u in db.execute(
            select(UserBackup.uuid).where(UserBackup.status == "running")
        ).scalars()
    }
    removed = 0
    for entry in target.iterdir():
        if entry.is_symlink() or not entry.is_file():
            continue
        name = entry.name
        if name.startswith(".") and name.endswith(".zip.tmp"):
            key, grace = name[1:-len(".zip.tmp")], STUCK_AFTER
            if key in running:
                continue
        elif name.endswith(".zip"):
            key, grace = name[: -len(".zip")], ORPHAN_GRACE
            if key in ready:
                continue
        elif name.endswith(".links.json"):
            key, grace = name[: -len(".links.json")], ORPHAN_GRACE
            if key in applied:
                continue
        else:
            continue
        mtime = datetime.fromtimestamp(entry.stat().st_mtime, tz=timezone.utc)
        if mtime > now - grace:
            continue
        entry.unlink(missing_ok=True)
        removed += 1
    return removed
