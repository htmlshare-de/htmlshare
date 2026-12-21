"""Sicherung je Konto, Etappe 3: Sicherung einspielen.

Zweistufig:

1. **Hochladen** (``receive_upload``): Die Datei wird in 1-MB-Blöcken nach
   ``uploads/_backups/<uuid>.zip`` geschrieben, nie ganz in den Speicher
   gelesen. Grenze wie beim Export: ``backup_max_mb`` oder, bei 0, das
   Kontingent der Person zuzüglich 10 % und 50 MB — bewusst nicht
   ``max_import_mb``. Zeile ``kind=import``, ``status=pending``. Eine neue
   Datei ersetzt eine noch nicht eingespielte.
2. **Probelauf** (``preview``): alle Prüfungen ohne Schreibzugriff —
   ``packages._plan_import`` mit den Zusatzdateien und Grenzen der
   Sicherung, Format-Version, ``account.json`` streng nach Schema, dann
   gegen das Zielkonto gelegt: Kontingent vorher/nachher, Freigaben mit
   gleichem bzw. neuem Slug, entfallende Custom-Slugs, Eingaben-Modus.
3. **Einspielen** (``apply``): in einer Datenbank-Transaktion; scheitert
   etwas, werden die Seitenordner entfernt (``packages.write_plan``) und
   die Zeile ``failed``. Nie überschreiben: Modus ``folder`` legt einen
   neuen Ordner an, ``root`` geht nur in ein Konto ohne Seiten. Tags
   gleichen Namens werden zusammengeführt. Danach gibt es die Liste
   „alter Link → neuer Link“ (``<uuid>.links.json``, als CSV abrufbar).

Format 2 (Etappe 5): ``versions.json`` legt die älteren Versionen
mit ihren Nummern an und setzt die aktive Nummer wie in der Sicherung;
mehr als ``max_versions`` → die ältesten entfallen. ``responses.json``
hängt die Eingaben samt SCORM-Datensätzen an die neue Freigabe (über den
alten Slug), außer das Ziel speichert keine Eingaben oder die Stände sind
älter als ``responses_retention_days``. Beide Dateien werden streng geprüft
(``extra="forbid"``); jede Datei einer älteren Version steht mit Größe und
SHA-256 in ``versions.json`` und wird wie Seitendateien geprüft.

Sicherheit: nur ins eigene Konto, keine IDs aus der Datei (Verweise nur
über Paketpfade), Slugs neu geprüft, höchstens ``MAX_SHARES_PER_ITEM``
Freigaben je Element, nur ``$argon2id$``-Hashes, ZIP-Einträge
≤ 2 × Dateien + 10, Packungsverhältnis > 200 abgelehnt.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import uuid as uuid_pkg
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Annotated, List, Literal, Optional, Type

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..exceptions import AppError, Conflict, NotFound
from ..models import Folder, FolderShare, Page, PageShare, PageTag, Tag, UserBackup
from ..schemas.folder import MAX_FOLDER_DEPTH
from ..schemas.import_zip import LinkReport
from ..schemas.package import PackageFolder
from ..schemas.share import CUSTOM_SLUG_RE, MAX_SHARES_PER_ITEM
from ..version import APP_VERSION, alembic_revision, git_commit
from . import localtime
from . import audit, backups, packages, relink, responses as responses_service
from . import knowledge as knowledge_service
from . import links as links_service
from . import settings as settings_repo, shares as shares_service, storage, video
from .import_zip import _folder_depth

if TYPE_CHECKING:
    from fastapi import Request

    from ..deps import CurrentUser

log = logging.getLogger(__name__)

_MB = 1024 * 1024
CHUNK = _MB
# Multipart-Rahmen um die Datei; mehr darf ``Content-Length`` nicht über
# der Grenze liegen, sonst wird gar nicht erst gelesen.
_FORM_OVERHEAD = _MB
MAX_ACCOUNT_JSON_BYTES = 5 * _MB
# Gepackt/entpackt: mehr ist bei HTML praktisch nie, bei ZIP-Bomben immer.
MAX_RATIO = 200
# Kleine Einträge lassen sich beliebig gut packen, ohne zu schaden.
_RATIO_MIN_BYTES = _MB
MAX_TAGS = 5000
MAX_SHARES = 50_000
MAX_LINK_FOLDERS = 5000

# Fehler vor dem ersten Schreiben, die die Person beheben kann: Die
# hochgeladene Datei bleibt dann zum erneuten Versuch liegen.
_KEEP_PENDING = {"QUOTA_EXCEEDED", "BACKUP_ROOT_NOT_EMPTY", "FOLDER_DEPTH_EXCEEDED"}

MSG_NOT_BACKUP = (
    "Diese Datei ist keine Sicherung. Eine Sicherung entsteht im Profil unter "
    "„Sicherung erstellen“; einzelne Pakete importierst du im Dashboard."
)
MSG_ACCOUNT_INVALID = "Die Sicherung ist beschädigt oder unvollständig (account.json)."
MSG_IMPORT_FAILED = "Die Sicherung konnte nicht eingespielt werden. Bitte erneut versuchen."
_SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _invalid(message: str) -> AppError:
    return AppError(422, "BACKUP_INVALID", message, field="file")


# --- Schema von manifest.backup und account.json ----------------------------

class _Model(BaseModel):
    # Typen streng, unbekannte Felder ignoriert (vorwärtskompatibel wie das
    # Paket-Manifest; inkompatible Änderungen erhöhen die Format-Version).
    model_config = ConfigDict(extra="ignore", strict=True)


Text = Annotated[str, StringConstraints(max_length=500)]


class BackupFile(_Model):
    path: str = Field(min_length=1, max_length=500)
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class BackupInstance(_Model):
    share_host: Text = ""
    pages_host: Text = ""


class BackupBlock(_Model):
    backup_format_version: int = Field(ge=1)
    app_version: Optional[Text] = None
    git_commit: Optional[Text] = None
    alembic_revision: Optional[Text] = None
    instance: BackupInstance = BackupInstance()
    created_at: datetime
    user_display_name: Optional[Text] = None
    files: List[BackupFile] = Field(min_length=1, max_length=10)
    # Seit Format 2: welche Extras die Sicherung enthält.
    extras: List[Literal["versions", "responses"]] = Field(default=[], max_length=2)


class AccountTag(_Model):
    name: str = Field(min_length=1, max_length=50)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    pages: List[str] = Field(default=[], max_length=backups.MAX_PAGES)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("leerer Tag-Name")
        return v


class AccountShare(_Model):
    type: Literal["page", "folder"]
    path: str = Field(min_length=1, max_length=1000)
    name: str = Field(min_length=1, max_length=200)
    slug: str = Field(pattern=_SLUG_RE.pattern)
    custom_slug: Optional[str] = None
    is_public: bool
    password_hash: Optional[str] = Field(default=None, max_length=1024)
    expires_at: Optional[datetime] = None
    responses_mode: Optional[Literal["off", "resume", "collect"]] = None

    @field_validator("custom_slug")
    @classmethod
    def _custom(cls, v: str | None) -> str | None:
        if v is not None and not CUSTOM_SLUG_RE.match(v):
            raise ValueError("ungültiger Custom-Slug")
        return v

    @field_validator("expires_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        # Ohne Zeitzone gilt UTC, wie überall in der Datenbank.
        if v is not None and v.tzinfo is None:
            return v.replace(tzinfo=timezone.utc)
        return v

    @field_validator("password_hash")
    @classmethod
    def _argon(cls, v: str | None) -> str | None:
        # Nur Argon2id: kein Klartext, kein schwacher Hash aus fremder Quelle.
        if v is not None and not v.startswith("$argon2id$"):
            raise ValueError("nur Argon2id-Hashes")
        return v


class AccountProfile(_Model):
    theme_pref: Optional[Literal["light", "dark"]] = None
    dashboard_sort: Optional[
        Literal["title_asc", "title_desc", "updated_desc", "updated_asc"]
    ] = None
    show_previews: Optional[bool] = None
    sidebar_collapsed: Optional[bool] = None
    notify_transfers: Optional[bool] = None
    notify_expiry: Optional[bool] = None
    knowledge_enabled: Optional[bool] = None
    backup_interval: Optional[Literal["off", "weekly", "monthly", "quarterly"]] = None
    # ``remind`` stammt aus Sicherungen vor Migration 0027 und heißt jetzt ``off``.
    backup_mode: Optional[Literal["off", "remind", "create"]] = None

    @field_validator("backup_mode")
    @classmethod
    def _legacy_mode(cls, v: str | None) -> str | None:
        return "off" if v == "remind" else v


class AccountLinkFolder(_Model):
    id: int
    parent: Optional[int] = None
    name: str = Field(min_length=1, max_length=200)


class AccountLink(_Model):
    url: str = Field(min_length=1, max_length=links_service.URL_MAX)
    title: Optional[str] = Field(default=None, max_length=500)
    note: Optional[str] = Field(default=None, max_length=5000)
    folder: Optional[int] = None
    position: int = 0
    image_mode: Literal["auto", "screenshot", "site", "icon", "custom"] = "auto"
    # Eigenes Bild der Kachel, WebP als base64.
    image: Optional[str] = Field(default=None, max_length=links_service.EXPORT_IMAGE_MAX_CHARS)


class AccountLinks(_Model):
    """Linksammlung; fehlt in älteren Sicherungen."""

    folders: List[AccountLinkFolder] = Field(default=[], max_length=MAX_LINK_FOLDERS)
    items: List[AccountLink] = Field(default=[], max_length=links_service.MAX_PER_ACCOUNT_MAX)


class AccountKnowledgeVersion(_Model):
    title: str = Field(min_length=1, max_length=knowledge_service.TITLE_MAX)
    use_when: str = Field(default="", max_length=knowledge_service.USE_WHEN_MAX)
    body: str = Field(min_length=1, max_length=knowledge_service.LIMITS["knowledge_max_kb"][1] * 1024)
    flag: Optional[str] = Field(default=None, max_length=20)


class AccountKnowledgeEntry(_Model):
    kind: Literal["rule", "topic"]
    key: str = Field(min_length=1, max_length=knowledge_service.KEY_MAX)
    active: Optional[AccountKnowledgeVersion] = None
    pending: Optional[AccountKnowledgeVersion] = None


class AccountKnowledge(_Model):
    """Mein Wissen; fehlt in älteren Sicherungen."""

    entries: List[AccountKnowledgeEntry] = Field(
        default=[], max_length=knowledge_service.LIMITS["knowledge_max_entries"][1]
    )


class AccountData(_Model):
    tags: List[AccountTag] = Field(default=[], max_length=MAX_TAGS)
    shares: List[AccountShare] = Field(default=[], max_length=MAX_SHARES)
    profile: Optional[AccountProfile] = None
    links: Optional[AccountLinks] = None
    knowledge: Optional[AccountKnowledge] = None


# --- Extras (Format 2): streng, unbekannte Felder verboten -------

class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


def _utc(v: datetime | None) -> datetime | None:
    # Ohne Zeitzone gilt UTC, wie überall in der Datenbank.
    if v is not None and v.tzinfo is None:
        return v.replace(tzinfo=timezone.utc)
    return v


Finite = Annotated[float, Field(allow_inf_nan=False)]
VERSION_MIN, VERSION_MAX = 1, 10_000
MAX_RESPONSES_PER_SHARE = 5000
MAX_CMI_BYTES = 64 * 1024
MAX_SCOS_PER_RESPONSE = 1000
# versions.json wird ganz gelesen; Grenze in backups.MAX_VERSIONS_JSON_BYTES begründet.
MAX_VERSIONS_JSON_BYTES = backups.MAX_VERSIONS_JSON_BYTES
MAX_RESPONSES_JSON_BYTES = 256 * _MB
_VERSION_SOURCES = ("upload", "rollback", "github", "import", "transfer", "mcp", "partner", "relink")


class VersionFile(_Strict):
    path: str = Field(min_length=1, max_length=1000)
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class VersionEntry(_Strict):
    version: int = Field(ge=VERSION_MIN, le=VERSION_MAX)
    entry_file: str = Field(min_length=1, max_length=1000)
    note: Optional[str] = Field(default=None, max_length=500)
    source: Optional[Literal[_VERSION_SOURCES]] = None  # type: ignore[valid-type]
    created_at: Optional[datetime] = None
    dir: str = Field(min_length=1, max_length=2000)
    missing: bool = False
    files: List[VersionFile] = Field(default=[], max_length=100_000)

    @field_validator("created_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        return _utc(v)


class VersionsPage(_Strict):
    path: str = Field(min_length=1, max_length=1000)
    active_version: int = Field(ge=VERSION_MIN, le=VERSION_MAX)
    versions: List[VersionEntry] = Field(default=[], max_length=VERSION_MAX)


class VersionsData(_Strict):
    pages: List[VersionsPage] = Field(default=[], max_length=backups.MAX_PAGES)


class ScormEntry(_Strict):
    sco_key: str = Field(min_length=1, max_length=100)
    page_version: int = Field(ge=0, le=VERSION_MAX)
    cmi: dict = {}
    completion: Optional[str] = Field(default=None, max_length=20)
    success: Optional[str] = Field(default=None, max_length=10)
    score_scaled: Optional[Finite] = None
    score_raw: Optional[Finite] = None
    score_max: Optional[Finite] = None
    total_time_s: Optional[int] = Field(default=None, ge=0, le=2**31 - 1)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    @field_validator("created_at", "updated_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        return _utc(v)


class ResponseEntry(_Strict):
    code: str = Field(pattern=responses_service._CODE_RE.pattern)
    state: dict = {}
    page_version: Optional[int] = Field(default=None, ge=0, le=VERSION_MAX)
    submitted_at: Optional[datetime] = None
    score: Optional[Finite] = None
    score_max: Optional[Finite] = None
    created_at: datetime
    updated_at: datetime
    scorm: List[ScormEntry] = Field(default=[], max_length=MAX_SCOS_PER_RESPONSE)

    @field_validator("submitted_at", "created_at", "updated_at")
    @classmethod
    def _aware(cls, v: datetime | None) -> datetime | None:
        return _utc(v)


class ResponsesShare(_Strict):
    path: str = Field(min_length=1, max_length=1000)
    slug: str = Field(pattern=_SLUG_RE.pattern)
    responses: List[ResponseEntry] = Field(default=[], max_length=MAX_RESPONSES_PER_SHARE)


class ResponsesData(_Strict):
    shares: List[ResponsesShare] = Field(default=[], max_length=MAX_SHARES)


# --- Prüfen -----------------------------------------------------------------

@dataclass
class _Analysis:
    plan: object
    block: BackupBlock
    account: AccountData
    page_paths: set[str] = field(default_factory=set)
    folder_paths: set[str] = field(default_factory=set)
    versions: VersionsData | None = None
    responses: ResponsesData | None = None
    versions_bytes: int = 0


def _check_ratio(zf: zipfile.ZipFile) -> None:
    """ZIP-Bomben: Packungsverhältnis je großem Eintrag und insgesamt."""
    total_size = total_packed = 0
    for info in zf.infolist():
        total_size += info.file_size
        total_packed += info.compress_size
        if info.file_size >= _RATIO_MIN_BYTES and (
            info.compress_size == 0 or info.file_size / info.compress_size > MAX_RATIO
        ):
            raise _invalid("Die Sicherung ist ungewöhnlich stark gepackt und wird abgelehnt.")
    if total_size >= _RATIO_MIN_BYTES and (
        total_packed == 0 or total_size / total_packed > MAX_RATIO
    ):
        raise _invalid("Die Sicherung ist ungewöhnlich stark gepackt und wird abgelehnt.")


def _version_unsupported(db: Session, block: dict) -> AppError:
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    source = block.get("app_version")
    source = source if isinstance(source, str) and source else "unbekannt"
    return AppError(
        409,
        "BACKUP_VERSION_UNSUPPORTED",
        f"Diese Sicherung stammt aus einer neueren Version von {app_name} ({source[:40]}). "
        f"Diese Instanz läuft mit {APP_VERSION}. Bitte nach dem nächsten Update erneut versuchen.",
        field="file",
    )


def _walk_paths(nodes, pages: set[str], folders: set[str]) -> None:
    for node in nodes:
        if isinstance(node, PackageFolder):
            folders.add(node.path)
            _walk_paths(node.children, pages, folders)
        else:
            pages.add(node.path)


def _read_extra(zf: zipfile.ZipFile, entry: BackupFile, model, cap: int, label: str):
    """Zusatzdatei lesen, Größe und Prüfsumme prüfen, streng nach Schema."""
    if entry.size > cap:
        raise _invalid(f"{label} ist zu groß.")
    try:
        info = zf.getinfo(entry.path)
    except KeyError as exc:
        raise _invalid(f"{label} fehlt in der Sicherung.") from exc
    if info.file_size != entry.size:
        raise _invalid(f"Prüfsumme von {label} stimmt nicht.")
    data = zf.read(info)
    if len(data) != entry.size or hashlib.sha256(data).hexdigest() != entry.sha256:
        raise _invalid(f"Prüfsumme von {label} stimmt nicht.")
    try:
        return model.model_validate_json(data)
    except PydanticValidationError as exc:
        raise _invalid(f"Die Sicherung ist beschädigt oder unvollständig ({label}).") from exc


def _version_files_allowed(versions: VersionsData) -> dict[str, int]:
    """ZIP-Name → Größe aller Dateien älterer Versionen, für ``extra_allowed``.

    Prüft dabei den Aufbau: ``dir`` ist genau ``.htmlshare/backup/versions/<path>/v<n>``,
    Nummern eindeutig und ungleich der aktiven, die Einstiegsdatei liegt im
    Verzeichnis, Dateipfade ohne ``..``, absolute Pfade oder ``\\``.
    """
    allowed: dict[str, int] = {}
    seen_pages: set[str] = set()
    for vp in versions.pages:
        packages._clean_relpath(vp.path)
        if vp.path in seen_pages:
            raise _invalid("versions.json nennt eine Seite doppelt.")
        seen_pages.add(vp.path)
        numbers: set[int] = set()
        for v in vp.versions:
            if v.version == vp.active_version or v.version in numbers:
                raise _invalid("versions.json enthält eine ungültige Versionsnummer.")
            numbers.add(v.version)
            if v.dir != f"{backups.VERSIONS_DIR}/{vp.path}/v{v.version}":
                raise _invalid("versions.json enthält ein ungültiges Verzeichnis.")
            if v.missing:
                if v.files:
                    raise _invalid("versions.json: fehlende Version mit Dateien.")
                continue
            names: set[str] = set()
            for f in v.files:
                packages._clean_relpath(f.path)
                if f.path in names:
                    raise _invalid("versions.json nennt eine Datei doppelt.")
                names.add(f.path)
                allowed[f"{v.dir}/{f.path}"] = f.size
            packages._clean_relpath(v.entry_file)
            if v.entry_file not in names:
                raise _invalid("versions.json: Einstiegsdatei fehlt im Verzeichnis.")
            if PurePosixPath(v.entry_file).suffix.lower() not in (
                storage.ALLOWED_EXT | video.VIDEO_EXT
            ):
                raise _invalid("versions.json: Einstiegsdatei hat einen unerlaubten Typ.")
    return allowed


def _check_versions(db: Session, versions: VersionsData, page_paths: set[str]) -> None:
    for vp in versions.pages:
        if vp.path not in page_paths:
            raise _invalid("versions.json verweist auf eine Seite, die nicht in der Sicherung ist.")


def _state_size(value: dict) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _check_responses(db: Session, data: ResponsesData, account: AccountData) -> None:
    """Slug als Seitenfreigabe in ``account.json``, Codes eindeutig, Größen begrenzt."""
    page_shares = {s.slug: s.path for s in account.shares if s.type == "page"}
    limit = responses_service.max_state_bytes(db)
    seen: set[str] = set()
    for share in data.shares:
        if share.slug in seen:
            raise _invalid("responses.json nennt eine Freigabe doppelt.")
        seen.add(share.slug)
        if page_shares.get(share.slug) != share.path:
            raise _invalid("responses.json verweist auf eine Freigabe, die nicht in der Sicherung ist.")
        codes: set[str] = set()
        for r in share.responses:
            if r.code in codes:
                raise _invalid("responses.json enthält einen Code doppelt.")
            codes.add(r.code)
            if _state_size(r.state) > limit:
                raise _invalid("responses.json enthält einen zu großen Stand.")
            keys: set[str] = set()
            for a in r.scorm:
                if a.sco_key in keys:
                    raise _invalid("responses.json enthält eine Lerneinheit doppelt.")
                keys.add(a.sco_key)
                if _state_size(a.cmi) > MAX_CMI_BYTES:
                    raise _invalid("responses.json enthält einen zu großen SCORM-Datensatz.")


def analyze(db: Session, user: CurrentUser, zf: zipfile.ZipFile) -> _Analysis:
    """Prüft eine hochgeladene Sicherung vollständig, ohne zu schreiben."""
    _check_ratio(zf)
    raw = packages.read_raw_manifest(zf)
    block_raw = raw.get("backup") if isinstance(raw, dict) else None
    if not isinstance(block_raw, dict):
        raise _invalid(MSG_NOT_BACKUP)
    version = block_raw.get("backup_format_version")
    if isinstance(version, int) and not isinstance(version, bool) and version > backups.BACKUP_FORMAT_VERSION:
        raise _version_unsupported(db, block_raw)
    try:
        block = BackupBlock.model_validate_json(json.dumps(block_raw))
    except PydanticValidationError as exc:
        raise _invalid("Der Abschnitt „backup“ im Manifest ist ungültig.") from exc

    extra = {f.path: f for f in block.files}
    if len(extra) != len(block.files) or len(set(block.extras)) != len(block.extras):
        raise _invalid("Die Sicherung enthält doppelte Zusatzdateien.")
    if block.extras and block.backup_format_version < 2:
        raise _invalid("Der Abschnitt „backup“ im Manifest ist ungültig.")
    wanted = {backups.ACCOUNT_JSON}
    if "versions" in block.extras:
        wanted.add(backups.VERSIONS_JSON)
    if "responses" in block.extras:
        wanted.add(backups.RESPONSES_JSON)
    if set(extra) != wanted:
        raise _invalid("Die Sicherung enthält unbekannte Zusatzdateien.")
    account_entry = extra[backups.ACCOUNT_JSON]
    if account_entry.size > MAX_ACCOUNT_JSON_BYTES:
        raise _invalid("account.json ist zu groß.")

    allowed = {name: entry.size for name, entry in extra.items()}
    versions = None
    if backups.VERSIONS_JSON in extra:
        versions = _read_extra(
            zf, extra[backups.VERSIONS_JSON], VersionsData, MAX_VERSIONS_JSON_BYTES, "versions.json"
        )
        allowed.update(_version_files_allowed(versions))
    responses = None
    if backups.RESPONSES_JSON in extra:
        responses = _read_extra(
            zf, extra[backups.RESPONSES_JSON], ResponsesData, MAX_RESPONSES_JSON_BYTES,
            "responses.json",
        )

    caps = (backups.size_limit_bytes(db, user.user), backups.MAX_PAGES)
    plan = packages._plan_import(zf, extra_allowed=allowed, caps=caps)
    if len(zf.infolist()) > 2 * len(plan.expected) + 10:
        raise _invalid("Die Sicherung enthält zu viele Einträge.")
    versions_bytes = sum(
        f.size for p in (versions.pages if versions else []) for v in p.versions for f in v.files
    )
    if plan.total_bytes + versions_bytes > caps[0]:
        raise AppError(413, "IMPORT_TOO_LARGE", "Entpackte Import-Größe überschreitet das Limit.")

    data = zf.read(backups.ACCOUNT_JSON)
    if len(data) != account_entry.size or hashlib.sha256(data).hexdigest() != account_entry.sha256:
        raise _invalid("Prüfsumme von account.json stimmt nicht.")
    try:
        account = AccountData.model_validate_json(data)
    except PydanticValidationError as exc:
        raise _invalid(MSG_ACCOUNT_INVALID) from exc

    result = _Analysis(
        plan=plan, block=block, account=account,
        versions=versions, responses=responses, versions_bytes=versions_bytes,
    )
    _walk_paths(plan.manifest.items, result.page_paths, result.folder_paths)
    if versions is not None:
        _check_versions(db, versions, result.page_paths)
    if responses is not None:
        _check_responses(db, responses, account)

    for tag in account.tags:
        if any(p not in result.page_paths for p in tag.pages):
            raise _invalid("Ein Tag verweist auf eine Seite, die nicht in der Sicherung ist.")
    per_item: dict[tuple[str, str], int] = {}
    for share in account.shares:
        known = result.page_paths if share.type == "page" else result.folder_paths
        if share.path not in known:
            raise _invalid("Eine Freigabe verweist auf ein Element, das nicht in der Sicherung ist.")
        key = (share.type, share.path)
        per_item[key] = per_item.get(key, 0) + 1
        if per_item[key] > MAX_SHARES_PER_ITEM:
            raise _invalid(f"Mehr als {MAX_SHARES_PER_ITEM} Freigaben für ein Element.")
    return result


# --- Gegen das Zielkonto legen ----------------------------------------------

def _model_for(kind: str) -> Type[PageShare] | Type[FolderShare]:
    return PageShare if kind == "page" else FolderShare


def _free(db: Session, model, value: str, taken: set[str]) -> bool:
    """Wie ``shares.ensure_slug_unique`` plus die in diesem Lauf vergebenen."""
    if value in taken:
        return False
    try:
        shares_service.ensure_slug_unique(db, model, value)
    except Conflict:
        return False
    return True


@dataclass
class _ShareDecision:
    share: AccountShare
    slug: str | None  # None = neuer Zufallsslug
    custom_slug: str | None
    responses_mode: str


def _decide_shares(db: Session, account: AccountData) -> list[_ShareDecision]:
    responses_on = responses_service.is_enabled(db)
    taken: dict[str, set[str]] = {"page": set(), "folder": set()}
    out: list[_ShareDecision] = []
    for share in account.shares:
        model, used = _model_for(share.type), taken[share.type]
        custom = share.custom_slug if share.custom_slug and _free(db, model, share.custom_slug, used) else None
        if custom:
            used.add(custom)
        slug = share.slug if _free(db, model, share.slug, used) else None
        if slug:
            used.add(slug)
        mode = (share.responses_mode or "off") if share.type == "page" else "off"
        if mode != "off" and not responses_on:
            mode = "off"
        out.append(_ShareDecision(share=share, slug=slug, custom_slug=custom, responses_mode=mode))
    return out


@dataclass
class _VersionsPlan:
    """Welche älteren Versionen am Ziel entstehen."""

    keep: dict[str, list[VersionEntry]] = field(default_factory=dict)
    active: dict[str, int] = field(default_factory=dict)
    dropped: list[dict] = field(default_factory=list)
    missing: int = 0

    def summary(self) -> dict:
        return {
            "pages": sum(1 for kept in self.keep.values() if kept),
            "count": sum(len(kept) for kept in self.keep.values()),
            "dropped_limit": len(self.dropped),
            "dropped": self.dropped,
            "missing": self.missing,
        }


def _plan_versions(analysis: _Analysis) -> _VersionsPlan | None:
    """Mehr Versionen als ``max_versions`` am Ziel → die ältesten (nach
    Nummer) entfallen, nie die aktive. Fehlende (``missing``) entstehen nicht."""
    if analysis.versions is None:
        return None
    max_keep = storage._max_versions()
    out = _VersionsPlan()
    for vp in analysis.versions.pages:
        present = sorted((v for v in vp.versions if not v.missing), key=lambda v: v.version)
        out.missing += sum(1 for v in vp.versions if v.missing)
        excess = max(0, len(present) + 1 - max_keep)
        for v in present[:excess]:
            out.dropped.append({"path": vp.path, "version": v.version})
        out.keep[vp.path] = present[excess:]
        out.active[vp.path] = vp.active_version
    return out


@dataclass
class _ResponsesPlan:
    """Welche Eingaben am Ziel entstehen."""

    keep: dict[str, list[ResponseEntry]] = field(default_factory=dict)  # alter Slug → Stände
    dropped_disabled: int = 0
    dropped_expired: int = 0

    def summary(self) -> dict:
        return {
            "count": sum(len(rows) for rows in self.keep.values()),
            "dropped_disabled": self.dropped_disabled,
            "dropped_expired": self.dropped_expired,
        }


def _plan_responses(
    db: Session, analysis: _Analysis, decisions: list[_ShareDecision]
) -> _ResponsesPlan | None:
    """Ziel ohne Eingaben-Funktion oder Freigabe mit ``off`` → nicht übernommen;
    Stände älter als ``responses_retention_days`` → nicht übernommen."""
    if analysis.responses is None:
        return None
    out = _ResponsesPlan()
    on = responses_service.is_enabled(db)
    days = int(
        settings_repo.get_scalar(
            db, "responses_retention_days", settings_repo.DEFAULTS["responses_retention_days"]
        )
        or settings_repo.DEFAULTS["responses_retention_days"]
    )
    cutoff = _now() - timedelta(days=days)
    modes = {d.share.slug: d.responses_mode for d in decisions if d.share.type == "page"}
    for share in analysis.responses.shares:
        if not on or modes.get(share.slug, "off") == "off":
            out.dropped_disabled += len(share.responses)
            continue
        kept = [r for r in share.responses if r.updated_at >= cutoff]
        out.dropped_expired += len(share.responses) - len(kept)
        if kept:
            out.keep[share.slug] = kept
    return out


def _versions_hints(plan: _VersionsPlan | None, responses: _ResponsesPlan | None) -> list[dict]:
    hints: list[dict] = []
    if plan is not None and plan.dropped:
        hints.append({
            "level": "warning",
            "text": f"{len(plan.dropped)} ältere Version(en) entfallen, weil hier höchstens "
            f"{storage._max_versions()} Versionen je Seite erlaubt sind (die ältesten zuerst, "
            "nie die aktive).",
        })
    if plan is not None and plan.missing:
        hints.append({
            "level": "info",
            "text": f"{plan.missing} ältere Version(en) fehlten schon beim Erstellen der Sicherung "
            "und entstehen nicht.",
        })
    if responses is not None and responses.dropped_disabled:
        hints.append({
            "level": "warning",
            "text": f"{responses.dropped_disabled} gespeicherte Eingabe(n) werden nicht übernommen, "
            "weil das Speichern von Eingaben hier oder bei der Freigabe aus ist.",
        })
    if responses is not None and responses.dropped_expired:
        hints.append({
            "level": "info",
            "text": f"{responses.dropped_expired} gespeicherte Eingabe(n) werden nicht übernommen, "
            "weil sie älter sind als die Aufbewahrungsfrist dieser Instanz.",
        })
    return hints


def _url(host: str, kind: str, slug: str) -> str:
    path = f"/{'p' if kind == 'page' else 'f'}/{slug}"
    return f"https://{host}{path}" if host else path


def _source_host(block: BackupBlock) -> str:
    return block.instance.share_host or block.instance.pages_host or "unbekannte Instanz"


def _hints(db: Session, block: BackupBlock) -> list[dict]:
    hints: list[dict] = []
    own_share = settings_repo.get_scalar(db, "share_host", "") or ""
    own_pages = settings_repo.get_scalar(db, "pages_host", "") or ""
    src = block.instance
    if (src.share_host or src.pages_host) and (
        src.share_host != own_share or src.pages_host != own_pages
    ):
        hints.append({
            "level": "warning",
            "text": f"Die Sicherung stammt von einer anderen Instanz ({_source_host(block)}). "
            "Alle Links ändern ihre Adresse. Lösche die Seiten dort erst, wenn alle neuen "
            "Links verteilt sind — gedruckte QR-Codes zeigen weiter auf die alte Instanz.",
        })
    own_rev = alembic_revision(db)
    if block.alembic_revision and own_rev and block.alembic_revision != own_rev:
        hints.append({
            "level": "warning",
            "text": f"Die Sicherung stammt von einem anderen Datenbankstand "
            f"({block.alembic_revision}, hier {own_rev}). Das Einspielen geht trotzdem, "
            "weil das Sicherungsformat passt.",
        })
    if block.app_version and block.app_version != APP_VERSION:
        hints.append({
            "level": "info",
            "text": f"Erstellt mit Version {block.app_version}, diese Instanz läuft mit {APP_VERSION}.",
        })
    return hints


def _live_page_count(db: Session, user_id: int) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Page).where(
                Page.user_id == user_id, Page.deleted_at.is_(None)
            )
        ).scalar_one()
    )


def _existing_tag_names(db: Session, user_id: int) -> dict[str, Tag]:
    return {
        t.name.lower(): t
        for t in db.execute(
            select(Tag).where(Tag.user_id == user_id, Tag.deleted_at.is_(None))
        ).scalars()
    }


def _quota(db: Session, user: CurrentUser, row: UserBackup, incoming: int) -> dict:
    quota = storage.effective_quota_mb(db, user.user) * _MB
    used = storage.storage_used_bytes(db, user.id, exclude_backup_id=row.id)
    return {
        "quota_bytes": quota,
        "used_bytes": used,
        "after_bytes": used + incoming,
        "fits": used + incoming <= quota,
    }


# --- Zeilen und Dateien -----------------------------------------------------

def _get_own_import(
    db: Session, user_id: int, backup_uuid: str, *, lock: bool = False
) -> UserBackup:
    try:
        parsed = uuid_pkg.UUID(str(backup_uuid))
    except ValueError as exc:
        raise NotFound("backup", "Sicherung nicht gefunden.") from exc
    q = select(UserBackup).where(
        UserBackup.uuid == parsed,
        UserBackup.user_id == user_id,
        UserBackup.kind == "import",
        UserBackup.status != "deleted",
    )
    if lock:
        q = q.with_for_update()
    row = db.execute(q).scalar_one_or_none()
    if row is None:
        raise NotFound("backup", "Sicherung nicht gefunden.")
    return row


def _require_pending(row: UserBackup) -> Path:
    if row.status == "applied":
        raise Conflict("BACKUP_IMPORT_DONE", "Diese Sicherung wurde bereits eingespielt.")
    if row.status != "pending":
        raise Conflict(
            "BACKUP_NOT_READY",
            "Diese Sicherung ist nicht (mehr) verfügbar. Bitte die Datei erneut hochladen.",
        )
    path = backups.file_path(row)
    if not path.is_file():
        raise NotFound("backup", "Die Datei dieser Sicherung fehlt. Bitte erneut hochladen.")
    return path


def _open_zip(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise _invalid("Ungültige ZIP-Datei.") from exc


# --- 1. Hochladen -----------------------------------------------------------

def upload_limit_bytes(db: Session, user: CurrentUser) -> int:
    """Größte erlaubte Sicherungsdatei (gepackt) — dieselbe Grenze wie beim Export."""
    return backups.size_limit_bytes(db, user.user)


def check_content_length(request: Request, limit: int) -> None:
    """413, bevor der Körper gelesen wird, wenn ``Content-Length`` schon zu groß ist."""
    raw = request.headers.get("content-length")
    if raw and raw.isdigit() and int(raw) > limit + _FORM_OVERHEAD:
        raise _too_large(limit)


def _too_large(limit: int) -> AppError:
    return AppError(
        413,
        "BACKUP_TOO_LARGE",
        f"Die Sicherung ist zu groß (höchstens {limit // _MB} MB).",
        field="file",
    )


async def store_upload(db: Session, user: CurrentUser, upload, limit: int) -> tuple[str, int]:
    """Schreibt ``upload`` blockweise nach ``_backups``. Liefert (UUID, Größe).

    Die Datei liegt erst unter ``.<uuid>.zip.tmp`` und wird nach den
    Prüfungen atomar umbenannt; bei jedem Fehler bleibt nichts zurück.
    """
    new_uuid = str(uuid_pkg.uuid4())
    target = backups.backup_dir()
    target.mkdir(parents=True, exist_ok=True)
    tmp = target / f".{new_uuid}.zip.tmp"
    final = target / f"{new_uuid}.zip"
    size = 0
    try:
        with tmp.open("wb") as out:
            while True:
                chunk = await upload.read(CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise _too_large(limit)
                out.write(chunk)
        if size == 0:
            raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
        try:
            with zipfile.ZipFile(tmp) as zf:
                if not packages.is_backup(zf):
                    raise _invalid(MSG_NOT_BACKUP)
        except zipfile.BadZipFile as exc:
            raise _invalid("Ungültige ZIP-Datei.") from exc
        os.replace(tmp, final)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        log.warning("Sicherung hochladen: Dateifehler: %s", exc)
        if getattr(exc, "errno", None) == 28:
            raise AppError(507, "BACKUP_NO_SPACE", backups.MSG_NO_SPACE) from exc
        raise AppError(500, "BACKUP_UPLOAD_FAILED", "Die Datei konnte nicht gespeichert werden.") from exc
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return new_uuid, size


def register_upload(
    db: Session,
    user: CurrentUser,
    new_uuid: str,
    size: int,
    *,
    request: Request | None = None,
) -> UserBackup:
    """Zeile zur hochgeladenen Datei; ersetzt eine noch nicht eingespielte. Caller commitet."""
    for old in db.execute(
        select(UserBackup).where(
            UserBackup.user_id == user.id,
            UserBackup.kind == "import",
            UserBackup.status.in_(backups.OPEN_STATUSES),
        ).with_for_update()
    ).scalars().all():
        backups._remove_file(old)
        old.status = "deleted"
    db.flush()
    now = _now()
    row = UserBackup(
        uuid=uuid_pkg.UUID(new_uuid),
        user_id=user.id,
        kind="import",
        status="pending",
        trigger="manual",
        size_bytes=size,
        ready_at=now,
        expires_at=now + timedelta(days=backups.retention_days(db)),
    )
    try:
        with db.begin_nested():
            db.add(row)
            db.flush()
    except IntegrityError as exc:  # zweiter Upload im selben Augenblick
        (backups.backup_dir() / f"{new_uuid}.zip").unlink(missing_ok=True)
        raise Conflict(
            "BACKUP_IMPORT_PENDING", "Es wird gerade schon eine Sicherung hochgeladen."
        ) from exc
    audit.write(
        db,
        action="backup.import_uploaded",
        actor_user_id=user.id,
        target_type="backup",
        target_id=row.id,
        payload={"bytes": size},
        request=request,
    )
    return row


# --- 2. Probelauf -----------------------------------------------------------

def preview(
    db: Session, user: CurrentUser, backup_uuid: str, *, request: Request | None = None
) -> dict:
    """Probelauf ohne Schreibzugriff auf Seiten, Ordner, Freigaben oder Tags. Caller commitet."""
    row = _get_own_import(db, user.id, backup_uuid)
    path = _require_pending(row)
    with _open_zip(path) as zf:
        analysis = analyze(db, user, zf)
    plan, block, account = analysis.plan, analysis.block, analysis.account

    decisions = _decide_shares(db, account)
    target_pages = settings_repo.get_scalar(db, "pages_host", "") or ""
    shares_out = []
    for d in decisions:
        s = d.share
        shares_out.append({
            "type": s.type,
            "path": s.path,
            "name": s.name,
            "is_public": s.is_public,
            "has_password": bool(s.password_hash),
            "expires_at": s.expires_at,
            "expired": bool(s.expires_at and s.expires_at < _now()),
            "old_url": _url(block.instance.pages_host, s.type, s.custom_slug or s.slug),
            "slug_kept": d.slug is not None,
            "custom_slug": s.custom_slug,
            "custom_slug_dropped": bool(s.custom_slug) and d.custom_slug is None,
            "new_url_known": _url(target_pages, s.type, d.custom_slug or d.slug)
            if (d.custom_slug or d.slug) else None,
            "responses_forced_off": s.type == "page"
            and (s.responses_mode or "off") != "off" and d.responses_mode == "off",
        })

    existing = _existing_tag_names(db, user.id)
    names = {t.name.strip().lower() for t in account.tags}
    has_pages = _live_page_count(db, user.id) > 0
    result = {
        "uuid": str(row.uuid),
        "size_bytes": row.size_bytes,
        "page_count": plan.page_count,
        "folder_count": len(analysis.folder_paths),
        "unpacked_bytes": plan.total_bytes,
        "quota": _quota(db, user, row, plan.total_bytes),
        "account_has_pages": has_pages,
        "root_allowed": not has_pages,
        "source": {
            "backup_format_version": block.backup_format_version,
            "app_version": block.app_version,
            "git_commit": block.git_commit,
            "alembic_revision": block.alembic_revision,
            "share_host": block.instance.share_host,
            "pages_host": block.instance.pages_host,
            "created_at": block.created_at,
            "user_display_name": block.user_display_name,
        },
        "target": {
            "app_version": APP_VERSION,
            "git_commit": git_commit(),
            "alembic_revision": alembic_revision(db),
            "share_host": settings_repo.get_scalar(db, "share_host", "") or "",
            "pages_host": target_pages,
        },
        "hints": _hints(db, block),
        "tags": {
            "total": len(names),
            "merged": len(names & set(existing)),
            "new": len(names - set(existing)),
        },
        "shares": shares_out,
        "share_count": len(shares_out),
        "slug_changes": sum(1 for s in shares_out if not s["slug_kept"]),
        "custom_slugs_dropped": sum(1 for s in shares_out if s["custom_slug_dropped"]),
        "responses_forced_off": sum(1 for s in shares_out if s["responses_forced_off"]),
        "profile": account.profile.model_dump(exclude_none=True) if account.profile else {},
        "bookmark_count": len(account.links.items) if account.links else 0,
        "knowledge_count": len(account.knowledge.entries) if account.knowledge else 0,
        "extras": list(block.extras),
    }
    versions_plan = _plan_versions(analysis)
    responses_plan = _plan_responses(db, analysis, decisions)
    if versions_plan is not None:
        result["versions"] = versions_plan.summary()
    if responses_plan is not None:
        result["responses"] = responses_plan.summary()
    result["hints"] = result["hints"] + _versions_hints(versions_plan, responses_plan)
    with _open_zip(path) as zf:
        result["relink"] = _estimate_links(zf, plan, block, decisions, target_pages)
    audit.write(
        db,
        action="backup.import_previewed",
        actor_user_id=user.id,
        target_type="backup",
        target_id=row.id,
        payload={
            "pages": plan.page_count,
            "bytes": plan.total_bytes,
            "format_version": block.backup_format_version,
            "source_host": _source_host(block),
        },
        request=request,
    )
    return result


# --- 3. Einspielen ----------------------------------------------------------

def _apply_tags(
    db: Session, user_id: int, account: AccountData, pages: dict[str, Page]
) -> tuple[int, int]:
    existing = _existing_tag_names(db, user_id)
    created = merged = 0
    seen: dict[str, Tag] = {}
    for item in account.tags:
        key = item.name.strip().lower()
        tag = seen.get(key) or existing.get(key)
        if tag is None:
            tag = Tag(user_id=user_id, name=item.name.strip(), color=item.color)
            db.add(tag)
            db.flush()
            created += 1
        elif key not in seen:
            merged += 1
        seen[key] = tag
        for path in item.pages:
            page = pages[path]
            if not db.execute(
                select(PageTag).where(PageTag.page_id == page.id, PageTag.tag_id == tag.id)
            ).first():
                db.add(PageTag(page_id=page.id, tag_id=tag.id))
        db.flush()
    return created, merged


def _apply_shares(
    db: Session,
    user_id: int,
    decisions: list[_ShareDecision],
    pages: dict[str, Page],
    folders: dict[str, Folder],
    *,
    source_pages_host: str,
    target_pages_host: str,
    page_shares: dict[str, PageShare] | None = None,
) -> list[dict]:
    """Freigaben anlegen; ``page_shares`` sammelt alter Slug → neue Seitenfreigabe."""
    links: list[dict] = []
    for d in decisions:
        s = d.share
        model = _model_for(s.type)
        if s.type == "page":
            item = pages[s.path]
            shares_service.assert_under_limit(db, PageShare, PageShare.page_id, item.id)
        else:
            item = folders[s.path]
            shares_service.assert_under_limit(db, FolderShare, FolderShare.folder_id, item.id)
        # Erneut prüfen: Zwischen Probelauf und jetzt kann jemand einen
        # Slug belegt haben. ensure_slug_unique sieht auch die schon
        # angelegten Freigaben dieses Laufs (flush nach jeder).
        custom = d.custom_slug
        if custom is not None and not _free(db, model, custom, set()):
            custom = None
        slug = d.slug if d.slug is not None and _free(db, model, d.slug, set()) else None
        if slug is None:
            slug = shares_service.fresh_slug(db, model)
        fields = dict(
            user_id=user_id,
            name=s.name.strip()[:200] or "Freigabe",
            slug=slug,
            custom_slug=custom,
            is_public=s.is_public,
            password_hash=s.password_hash,
            expires_at=s.expires_at,
        )
        if s.type == "page":
            created = PageShare(page_id=item.id, responses_mode=d.responses_mode, **fields)
            db.add(created)
            if page_shares is not None:
                page_shares[s.slug] = created
        else:
            db.add(FolderShare(folder_id=item.id, **fields))
        db.flush()
        old = s.custom_slug or s.slug
        new = custom or slug
        links.append({
            "type": s.type,
            "path": s.path,
            "name": s.name,
            "old_url": _url(source_pages_host, s.type, old),
            "new_url": _url(target_pages_host, s.type, new),
            "slug_changed": slug != s.slug,
            "custom_slug_dropped": bool(s.custom_slug) and custom is None,
        })
    return links


def _apply_versions(
    db: Session, zf: zipfile.ZipFile, plan: _VersionsPlan, pages: dict[str, Page]
) -> None:
    """Ältere Versionen mit ihren Nummern anlegen; aktive Nummer wie in der Sicherung.

    ``write_plan`` hat die aktive Version als ``v1`` geschrieben. Sie wird
    zuerst auf ihre Nummer umbenannt, dann entstehen die älteren Versionen
    (Quelle, Notiz und Datum übernommen, ``scorm`` neu ausgewertet). Die
    Seitenordner räumt der Aufrufer bei Fehlern weg.
    """
    from ..models import PageVersion

    for path, kept in plan.keep.items():
        page = pages[path]
        active = plan.active[path]
        if active != page.active_version:
            row = db.execute(
                select(PageVersion).where(
                    PageVersion.page_id == page.id, PageVersion.version == page.active_version
                )
            ).scalar_one()
            src = storage._version_dir(page.uuid, page.active_version)
            dst = storage._version_dir(page.uuid, active)
            os.replace(src, dst)
            row.version = active
            page.active_version = active
            db.flush()
        for v in kept:
            vdir = storage._version_dir(page.uuid, v.version)
            vdir.mkdir(parents=True, exist_ok=True)
            for f in v.files:
                packages._extract_verified(zf, f"{v.dir}/{f.path}", vdir / f.path, f.sha256)
            manifest = packages._scorm_from_dir(db, vdir) if page.kind == "scorm" else None
            youtube_meta = (
                packages._youtube_from_dir(vdir, page.title, keep_offline=True)
                if page.kind == "youtube"
                else None
            )
            pv = PageVersion(
                page_id=page.id,
                version=v.version,
                entry_file=v.entry_file,
                size_bytes=storage._directory_size(vdir),
                note=(v.note or None),
                source=v.source or "import",
                scorm=manifest,
                youtube=youtube_meta,
            )
            if v.created_at is not None:
                pv.created_at = v.created_at
            db.add(pv)
        db.flush()


def _apply_responses(
    db: Session, plan: _ResponsesPlan, page_shares: dict[str, PageShare]
) -> int:
    """Eingaben samt SCORM-Datensätzen an die neuen Freigaben hängen. Zeitstempel bleiben."""
    from ..models import ScormAttempt, ShareResponse

    created = 0
    for slug, rows in plan.keep.items():
        share = page_shares.get(slug)
        if share is None:
            continue
        for r in rows:
            sizes = [_state_size(a.cmi) for a in r.scorm]
            row = ShareResponse(
                share_id=share.id,
                code=r.code,
                state=r.state,
                size_bytes=sum(sizes) if r.scorm else _state_size(r.state),
                page_version=r.page_version,
                submitted_at=r.submitted_at,
                score=r.score,
                score_max=r.score_max,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
            db.add(row)
            db.flush()
            for a, size in zip(r.scorm, sizes):
                attempt = ScormAttempt(
                    response_id=row.id,
                    sco_key=a.sco_key,
                    page_version=a.page_version,
                    cmi=a.cmi,
                    completion=a.completion,
                    success=a.success,
                    score_scaled=a.score_scaled,
                    score_raw=a.score_raw,
                    score_max=a.score_max,
                    total_time_s=a.total_time_s,
                    size_bytes=size,
                )
                if a.created_at is not None:
                    attempt.created_at = a.created_at
                if a.updated_at is not None:
                    attempt.updated_at = a.updated_at
                db.add(attempt)
            created += 1
        db.flush()
    return created


# --- Links reparieren nach dem Einspielen ----------------------


def _origin_hosts(plan, block: BackupBlock) -> dict:
    """``manifest.source``; ältere Sicherungen ohne ``source``: ``backup.instance``."""
    if relink.clean_hosts(plan.manifest.source):
        return plan.manifest.source
    return {"pages_host": block.instance.pages_host, "share_host": block.instance.share_host}


def _account_slugs(account: AccountData) -> dict[str, list[str]]:
    """Paketpfad → alte Slugs der Seitenfreigaben (Rückfall ohne ``origin``)."""
    out: dict[str, list[str]] = {}
    for share in account.shares:
        if share.type != "page":
            continue
        bucket = out.setdefault(share.path, [])
        for s in (share.custom_slug, share.slug):
            if s and s not in bucket and len(bucket) < relink.MAX_SLUGS_PER_PAGE:
                bucket.append(s)
    return out


def _fill_origin(plan, block: BackupBlock, account: AccountData) -> None:
    """Herkunft für ``write_plan(record_origin=True)`` ergänzen, wo sie fehlt.

    Sicherungen vor 0.11.0 haben weder ``source`` noch ``origin``: Die Hosts
    kommen dann aus ``backup.instance``, die alten Slugs aus ``account.json``.
    """
    plan.manifest.source = _origin_hosts(plan, block)
    slugs = _account_slugs(account)

    def walk(nodes) -> None:
        for node in nodes:
            if isinstance(node, PackageFolder):
                walk(node.children)
            elif relink.clean_slugs(node.origin) is None:
                node.origin = {"slugs": slugs.get(node.path, [])}

    walk(plan.manifest.items)


def _count_links(db: Session, user_id: int, summary) -> LinkReport:
    """Links zählen wie ``packages.import_package`` — nichts wird umgeschrieben."""
    if not summary._origin_recorded:
        return LinkReport()
    before = dict(
        db.execute(
            select(Page.id, Page.relink_pending).where(
                Page.user_id == user_id, Page.relink_pending > 0
            )
        ).all()
    )
    db.flush()
    scans = relink.scan_user(db, user_id)
    new_ids = set(summary._created_page_ids)
    grown = [
        pid for pid, scan in scans.items()
        if pid not in new_ids and scan.repairable > before.get(pid, 0)
    ]
    return relink.report(scans, [*summary._created_page_ids, *grown])


def _estimate_links(
    zf: zipfile.ZipFile,
    plan,
    block: BackupBlock,
    decisions: list[_ShareDecision],
    target_pages_host: str,
) -> dict:
    """Probelauf: Links zwischen Seiten der Sicherung, die nach dem Einspielen
    nicht mehr stimmen. Nur eine Schätzung; genau zählt ``apply``."""
    hosts = set(relink.clean_hosts(_origin_hosts(plan, block)))
    kept: set[str] = set()
    backup_slugs: set[str] = set()
    for d in decisions:
        if d.share.type != "page":
            continue
        for old in (d.share.custom_slug, d.share.slug):
            if old:
                backup_slugs.add(old)
                if old in (d.custom_slug, d.slug):
                    kept.add(old)
    target = (target_pages_host or "").lower()
    out = {"repairable": 0, "pages_affected": 0}

    def walk(nodes) -> None:
        for node in nodes:
            if isinstance(node, PackageFolder):
                walk(node.children)
                continue
            if node.kind == "scorm":
                continue
            found = 0
            for f in node.files:
                if not f.path.lower().endswith(relink.HTML_SUFFIXES):
                    continue
                if f.size > relink.MAX_SCAN_BYTES:
                    continue
                text = zf.read(f"{node.path}/{f.path}").decode("utf-8", "surrogateescape")
                for m in relink.LINK_RE.finditer(text):
                    host = (m.group("host") or "").lower()
                    slug = m.group("slug")
                    if slug not in backup_slugs:
                        continue
                    if host:
                        if host not in hosts or (slug in kept and host == target):
                            continue
                    else:
                        before = text[m.start() - 1] if m.start() > 0 else ""
                        if before not in relink._RELATIVE_PREFIX or slug in kept:
                            continue
                    found += 1
            out["repairable"] += found
            out["pages_affected"] += 1 if found else 0

    walk(plan.manifest.items)
    return out


def _apply_links(db: Session, user: CurrentUser, account: AccountData, mode: str) -> tuple[int, int]:
    """Linksammlung aus der Sicherung anlegen → ``(Ordner, Links)``.

    Wie bei den Seiten: „In einen neuen Ordner“ legt alles in einen eigenen
    Link-Ordner, damit nichts mit dem Bestand vermischt wird.
    """
    data = account.links
    if data is None or not (data.folders or data.items):
        return 0, 0
    wrapper = None
    if mode == "folder":
        wrapper = f"Wiederhergestellt am {localtime.now().strftime('%d.%m.%Y')}"
    return links_service.import_data(
        db, user.user,
        [f.model_dump() for f in data.folders],
        [i.model_dump() for i in data.items],
        wrapper=wrapper,
    )


def _apply_knowledge(db: Session, user: CurrentUser, account: AccountData) -> tuple[int, int]:
    """Mein Wissen aus der Sicherung → ``(angelegt, übersprungen)``.

    Gleiche Art und gleicher Schlüssel im Konto: der vorhandene Eintrag bleibt.
    """
    data = account.knowledge
    if data is None or not data.entries:
        return 0, 0
    return knowledge_service.import_data(
        db, user.user, [e.model_dump() for e in data.entries]
    )


def _apply_profile(user: CurrentUser, account: AccountData) -> list[str]:
    if account.profile is None:
        return []
    changed = []
    for name, value in account.profile.model_dump(exclude_none=True).items():
        if name in backups.PROFILE_FIELDS:
            setattr(user.user, name, value)
            changed.append(name)
    return changed


def apply(
    db: Session,
    user: CurrentUser,
    backup_uuid: str,
    *,
    mode: str = "folder",
    apply_profile: bool = False,
    request: Request | None = None,
) -> dict:
    """Spielt die Sicherung ein. Commitet selbst (auch den Fehlschlag)."""
    row = _get_own_import(db, user.id, backup_uuid, lock=True)
    path = _require_pending(row)
    row_id = row.id
    created_uuids: list = []
    try:
        with _open_zip(path) as zf:
            analysis = analyze(db, user, zf)
            plan, block, account = analysis.plan, analysis.block, analysis.account
            if mode == "root" and _live_page_count(db, user.id) > 0:
                raise Conflict(
                    "BACKUP_ROOT_NOT_EMPTY",
                    "Ins Konto direkt einspielen geht nur, solange es noch keine Seiten hat. "
                    "Wähle „In einen neuen Ordner“.",
                )
            depth = plan.max_depth + (1 if mode == "folder" else 0)
            if depth > MAX_FOLDER_DEPTH - 1:
                raise AppError(
                    400, "FOLDER_DEPTH_EXCEEDED",
                    f"Die Sicherung überschreitet die maximale Ordner-Tiefe von {MAX_FOLDER_DEPTH}.",
                )
            storage.check_quota(
                db, user.id, storage.effective_quota_mb(db, user.user), plan.total_bytes,
                exclude_backup_id=row_id,
            )

            decisions = _decide_shares(db, account)
            target_folder_id = None
            if mode == "folder":
                folder = Folder(
                    user_id=user.id,
                    parent_id=None,
                    name=f"Wiederhergestellt am {localtime.now().strftime('%d.%m.%Y')}",
                )
                db.add(folder)
                db.flush()
                target_folder_id = folder.id
            source_host = _source_host(block)
            note = f"Aus Sicherung vom {localtime.fmt_date(block.created_at)}, {source_host}"
            pages: dict[str, Page] = {}
            folders: dict[str, Folder] = {}
            _fill_origin(plan, block, account)
            summary = packages.write_plan(
                db, user, zf, plan,
                target_folder_id=target_folder_id,
                version_source="import",
                note=note,
                default_share=False,
                page_paths=pages,
                folder_paths=folders,
                created_uuids=created_uuids,
                record_origin=True,
                templates=True,
            )
            tags_created, tags_merged = _apply_tags(db, user.id, account, pages)
            target_pages_host = settings_repo.get_scalar(db, "pages_host", "") or ""
            page_shares: dict[str, PageShare] = {}
            links = _apply_shares(
                db, user.id, decisions, pages, folders,
                source_pages_host=block.instance.pages_host,
                target_pages_host=target_pages_host,
                page_shares=page_shares,
            )
            versions_plan = _plan_versions(analysis)
            if versions_plan is not None:
                _apply_versions(db, zf, versions_plan, pages)
            responses_plan = _plan_responses(db, analysis, decisions)
            if responses_plan is not None:
                _apply_responses(db, responses_plan, page_shares)
            relink_report = _count_links(db, user.id, summary)
            profile_fields = _apply_profile(user, account) if apply_profile else []
            bookmark_folders, bookmarks = _apply_links(db, user, account, mode)
            knowledge_created, knowledge_skipped = _apply_knowledge(db, user, account)

            slug_changes = sum(1 for link in links if link["slug_changed"])
            result = {
                "uuid": str(row.uuid),
                "mode": mode,
                "target_folder_id": target_folder_id,
                "pages_created": summary.pages_created,
                "folders_created": summary.folders_created + (1 if target_folder_id else 0),
                "tags_created": tags_created,
                "tags_merged": tags_merged,
                "shares_created": len(links),
                "slug_changes": slug_changes,
                "custom_slugs_dropped": sum(1 for link in links if link["custom_slug_dropped"]),
                "responses_forced_off": sum(
                    1 for d in decisions
                    if d.share.type == "page"
                    and (d.share.responses_mode or "off") != "off" and d.responses_mode == "off"
                ),
                "profile_applied": profile_fields,
                # Linksammlung; ``links`` weiter unten sind die Freigabe-Adressen.
                "bookmarks_created": bookmarks,
                "bookmark_folders_created": bookmark_folders,
                "knowledge_created": knowledge_created,
                "knowledge_skipped": knowledge_skipped,
                "skipped": [s.model_dump() for s in summary.skipped],
                "links": links,
                "extras": list(block.extras),
                # Wie ``ImportSummary.links`` beim Paket-Import; ``links`` ist hier
                # schon die Liste „alter Link → neuer Link“.
                "relink": relink_report.model_dump(),
            }
            if versions_plan is not None:
                result["versions"] = versions_plan.summary()
            if responses_plan is not None:
                result["responses"] = responses_plan.summary()
            backups.links_path(row).write_text(
                json.dumps({"links": links}, ensure_ascii=False), encoding="utf-8"
            )
            row.status = "applied"
            row.page_count = summary.pages_created
            row.folder_count = result["folders_created"]
            row.error = None
            audit.write(
                db,
                action="backup.imported",
                actor_user_id=user.id,
                target_type="backup",
                target_id=row.id,
                payload={
                    "source_host": source_host,
                    "format_version": block.backup_format_version,
                    "pages": summary.pages_created,
                    "bytes": plan.total_bytes,
                    "mode": mode,
                    "slug_changes": slug_changes,
                    "profile": bool(profile_fields),
                    "extras": list(block.extras),
                },
                request=request,
            )
            db.commit()
    except AppError as exc:
        _failed(db, row_id, user, exc.detail.get("code"), exc.detail.get("message"),
                keep=exc.detail.get("code") in _KEEP_PENDING, created_uuids=created_uuids,
                request=request)
        raise
    except Exception as exc:  # noqa: BLE001 — Zeile als gescheitert vermerken
        log.exception("Sicherung %s: Einspielen gescheitert", backup_uuid)
        status, code = 500, "BACKUP_IMPORT_FAILED"
        if isinstance(exc, IntegrityError):
            # Etwa ein Slug, den jemand im selben Augenblick vergeben hat.
            status, code = 409, "BACKUP_IMPORT_CONFLICT"
        _failed(db, row_id, user, code, MSG_IMPORT_FAILED, keep=False,
                created_uuids=created_uuids, request=request)
        raise AppError(status, code, MSG_IMPORT_FAILED) from exc

    # Erst nach dem Commit: die hochgeladene Datei wird nicht mehr gebraucht.
    backups.file_path(row).unlink(missing_ok=True)
    return result


def _failed(
    db: Session,
    row_id: int,
    user: CurrentUser,
    code: str | None,
    message: str | None,
    *,
    keep: bool,
    created_uuids: list,
    request: Request | None,
) -> None:
    db.rollback()
    packages.remove_page_dirs(created_uuids)
    row = db.get(UserBackup, row_id)
    if row is None:
        return
    if not keep and row.status == "pending":
        row.status = "failed"
        row.error = (message or MSG_IMPORT_FAILED)[:500]
        backups._remove_file(row)
    audit.write(
        db,
        action="backup.import_failed",
        actor_user_id=user.id,
        target_type="backup",
        target_id=row_id,
        payload={"code": code, "kept": keep},
        request=request,
    )
    db.commit()


# --- Linkliste --------------------------------------------------------------

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value) -> str:
    text = "" if value is None else str(value)
    # Keine Formeln in Excel & Co. (CSV-Injection über Freigabe-Namen).
    return "'" + text if text.startswith(_FORMULA_START) else text


def links_csv(db: Session, user: CurrentUser, backup_uuid: str) -> tuple[str, str]:
    """CSV „alter Link → neuer Link“ eines eingespielten Imports. Liefert (Name, Text)."""
    row = _get_own_import(db, user.id, backup_uuid)
    path = backups.links_path(row)
    if row.status != "applied" or not path.is_file():
        raise NotFound("backup", "Für diese Sicherung gibt es keine Linkliste.")
    links = json.loads(path.read_text(encoding="utf-8")).get("links", [])
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    writer.writerow(["typ", "pfad", "name", "alter_link", "neuer_link", "slug_geaendert"])
    for link in links:
        writer.writerow([
            "Seite" if link.get("type") == "page" else "Ordner",
            _cell(link.get("path")),
            _cell(link.get("name")),
            _cell(link.get("old_url")),
            _cell(link.get("new_url")),
            "ja" if link.get("slug_changed") else "nein",
        ])
    day = localtime.to_local(row.ready_at or row.created_at or _now()).strftime("%Y-%m-%d")
    return f"Links-Sicherung-{day}.csv", buf.getvalue()
