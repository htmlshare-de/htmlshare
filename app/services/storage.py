"""Filesystem-Layer für Pages.

Layout::

    uploads/<page_uuid>/v1/index.html
    uploads/<page_uuid>/v2/index.html
    uploads/<page_uuid>/v3/...     (ZIP-Inhalt entpackt)

``pages.uuid`` ist stabil — beim Umbenennen des Slugs müssen keine
Dateien verschoben werden.

Sicherheitsgarantien:
- **Erlaubte Dateitypen** auf Whitelist (.html, .htm, .pdf, Bilder, .zip);
  Videos (.mp4) nur als Seite der Art ``video`` (services/video.py).
- **ZIP-Slip-Schutz**: jeder Entry wird ``Path.resolve()``-validiert.
- **Symlink-Reject**: ZIP-Einträge mit ``S_IFLNK``-Mode werden abgelehnt.
- **Entpack-Cap**: Gesamtgröße darf das 4-fache von ``MAX_UPLOAD_MB``
  nicht überschreiten (Zip-Bomb-Schutz).
- **Pfad-Traversal** bei Asset-Auflösung: aufgelöster Pfad muss unter
  dem Versions-Ordner bleiben.
"""
from __future__ import annotations

import io
import os
import shutil
import stat
import uuid as uuid_pkg
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..exceptions import AppError, ValidationError
from ..models import Group, Page, PageVersion, User
from . import privacy_check, settings as settings_repo
from .responses import RESERVED_DIR

UPLOAD_ROOT = Path(os.environ.get("UPLOAD_ROOT", "/app/uploads"))
ALLOWED_EXT = {".html", ".htm", ".pdf", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"}
ALLOWED_COVER_EXT = {".png", ".jpg", ".jpeg", ".webp"}


# --- Quota & Limits ---------------------------------------------------------

# Sperre für die Kontingent-Prüfung: Zwei gleichzeitige Uploads desselben
# Kontos (oder derselben Gruppe mit Grenze) lesen sonst denselben Stand, und
# beide kommen durch. Eine Advisory-Sperre je Konto bzw. Gruppe gilt bis zum
# Commit oder Rollback; anders als eine Zeilensperre auf ``users`` hält sie
# keine Anmeldung und keine Änderung am Konto auf.
_LOCK_NS_USER = 7101
_LOCK_NS_GROUP = 7102
QUOTA_LOCK_TIMEOUT_MS = 60_000


def _quota_lock(db: Session, namespace: int, key: int) -> None:
    """Advisory-Sperre bis Transaktionsende; 409 ``UPLOAD_BUSY`` nach 60 s."""
    if db.get_bind().dialect.name != "postgresql":
        return
    db.execute(text(f"SET LOCAL lock_timeout = {int(QUOTA_LOCK_TIMEOUT_MS)}"))
    try:
        db.execute(
            text("SELECT pg_advisory_xact_lock(:ns, :key)"), {"ns": namespace, "key": int(key)}
        )
    except OperationalError as exc:
        raise AppError(
            409,
            "UPLOAD_BUSY",
            "Gerade wird noch ein anderer Upload gespeichert. Bitte versuch es gleich noch einmal.",
        ) from exc
    db.execute(text("SET LOCAL lock_timeout TO DEFAULT"))

def _max_upload_bytes() -> int:
    return get_settings().max_upload_mb * 1024 * 1024


def _max_versions() -> int:
    return max(1, get_settings().max_versions)


def pages_used_bytes(db: Session, user_id: int) -> int:
    """Speicher der Seiten eines Users (Summe ``pages.storage_bytes``, aktive Versionen)."""
    row = db.execute(
        select(func.coalesce(func.sum(Page.storage_bytes), 0)).where(
            Page.user_id == user_id, Page.deleted_at.is_(None)
        )
    ).scalar_one()
    return int(row)


def storage_used_bytes(
    db: Session, user_id: int, *, exclude_backup_id: int | None = None
) -> int:
    """Belegter Speicher eines Users, wie ihn das Kontingent zählt.

    Seiten, dazu gespeicherte Sicherungen, wenn der Admin das mit
    ``backups_count_toward_quota`` eingeschaltet hat (``backups.counted_bytes``).
    """
    from . import backups

    return pages_used_bytes(db, user_id) + backups.counted_bytes(
        db, user_id, exclude_id=exclude_backup_id
    )


def usage_bar(used_bytes: int, quota_bytes: int) -> dict:
    """Werte für den Balken „Speicherkontingent“ (Profil und Übersicht).

    ``percent`` ist die echte Belegung (kann über 100 liegen), ``width``
    die Balkenbreite (höchstens 100), ``level`` die Stufe: ``ok`` unter
    80 %, ``warn`` ab 80 %, ``full`` ab 95 %. Ohne Kontingent gilt jede
    Belegung als voll.
    """
    if quota_bytes <= 0:
        percent = 100 if used_bytes > 0 else 0
    else:
        percent = int(used_bytes * 100 // quota_bytes)
    level = "full" if percent >= 95 else "warn" if percent >= 80 else "ok"
    return {
        "used_bytes": int(used_bytes),
        "quota_bytes": int(quota_bytes),
        "percent": percent,
        "width": min(percent, 100),
        "level": level,
    }


async def read_upload(file, limit_bytes: int) -> bytes:
    """``UploadFile`` stückweise lesen; 413, sobald ``limit_bytes`` überschritten ist.

    Liest nie mehr als ``limit_bytes + 1 MB`` in den Speicher. Die genaue
    Grenze je Art (Datei, ZIP, SCORM) prüft danach ``write_new_version``.
    """
    chunks: list[bytes] = []
    size = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        size += len(chunk)
        if size > limit_bytes:
            raise AppError(413, "FILE_TOO_LARGE", "Datei überschreitet die Maximalgröße.")
        chunks.append(chunk)
    return b"".join(chunks)


def upload_limit_bytes(db: Session) -> int:
    """Obergrenze fürs Einlesen eines Uploads (größere von Datei- und SCORM-Grenze)."""
    from . import scorm

    from . import video

    limit = _max_upload_bytes()
    if scorm.is_enabled(db):
        limit = max(limit, scorm.max_upload_bytes(db))
    if video.is_enabled(db):
        limit = max(limit, video.max_upload_bytes(db))
    return limit


def storage_used_by_users(db: Session, user_ids: list[int]) -> dict[int, int]:
    """Belegter Speicher mehrerer Konten wie ``storage_used_bytes`` (Admin-Liste)."""
    if not user_ids:
        return {}
    rows = db.execute(
        select(Page.user_id, func.coalesce(func.sum(Page.storage_bytes), 0))
        .where(Page.user_id.in_(user_ids), Page.deleted_at.is_(None))
        .group_by(Page.user_id)
    ).all()
    from . import backups

    used = {uid: 0 for uid in user_ids}
    used.update({uid: int(total) for uid, total in rows})
    for uid, total in backups.counted_bytes_by_user(db, user_ids).items():
        used[uid] += total
    return used


def default_quota_mb(db: Session) -> int:
    """App-weite Vorgabe für Konten ohne eigenen Wert (Admin → Einstellungen)."""
    value = settings_repo.get_scalar(db, "default_storage_mb")
    try:
        return int(value)
    except (TypeError, ValueError):
        return int(settings_repo.DEFAULTS["default_storage_mb"])


def group_default_mb(db: Session, user: User) -> int | None:
    """Speicher-Vorgabe der Gruppe des Kontos; ``None`` = keine eigene."""
    if user.group_id is None or not settings_repo.get_scalar(db, "groups_enabled", False):
        return None
    group = db.get(Group, user.group_id)
    return group.default_storage_mb if group is not None else None


def account_default_mb(db: Session, user: User, default_mb: int | None = None) -> int:
    """Vorgabe, der das Konto ohne eigenen Wert folgt (Gruppe vor Instanz)."""
    group_mb = group_default_mb(db, user)
    if group_mb is not None:
        return group_mb
    return default_mb if default_mb is not None else default_quota_mb(db)


def effective_quota_mb(db: Session, user: User, default_mb: int | None = None) -> int:
    """Wirksames Kontingent: eigener Wert des Kontos oder die Vorgabe.

    Vorgabe ist die der Gruppe (ADR 0010), wenn der Superadmin
    eine gesetzt hat, sonst die der Instanz. ``default_mb`` (Instanz)
    erspart Listen den wiederholten Lesezugriff.
    """
    if user.storage_mb is not None:
        return user.storage_mb
    group_mb = group_default_mb(db, user)
    if group_mb is not None:
        return group_mb
    return default_mb if default_mb is not None else default_quota_mb(db)


def check_quota(
    db: Session,
    user_id: int,
    quota_mb: int,
    incoming_bytes: int,
    *,
    exclude_backup_id: int | None = None,
    budget: bool = True,
) -> None:
    """Wirft 413, falls Upload das User-Quota übersteigen würde.

    Dazu die Speichergrenze der Gruppe des Kontos (``groups.max_storage_mb``):
    413 ``GROUP_QUOTA_EXCEEDED``.
    ``budget=False``: ohne Budget „Uploads je Konto“ — für das Ergebnis einer
    Video-Umwandlung, deren Upload schon beim Annehmen des Originals zählte.

    Sperrt vor dem Lesen Konto und, falls eine Gruppengrenze greift, Gruppe
    (``_quota_lock``) bis zum Commit des Aufrufers.
    """
    _quota_lock(db, _LOCK_NS_USER, user_id)
    used = storage_used_bytes(db, user_id, exclude_backup_id=exclude_backup_id)
    if used + incoming_bytes > quota_mb * 1024 * 1024:
        raise AppError(
            413,
            "QUOTA_EXCEEDED",
            "Speicherkontingent überschritten. Bitte alte Seiten löschen oder Admin um mehr Platz bitten.",
        )
    check_group_quota(db, user_id, incoming_bytes, exclude_backup_id=exclude_backup_id)
    if not budget:
        return
    # Budget „Uploads je Konto“: Hier
    # kommt jeder Upload vorbei — neue Seite, neue Version, Import, Paket,
    # Sicherung einspielen, MCP und Partner-API.
    from . import throttle

    throttle.hit_budget(db, "budget_uploads", db.get(User, user_id))


def group_used_bytes(db: Session, gid: int, *, exclude_backup_id: int | None = None) -> int:
    """Belegter Speicher aller Konten einer Gruppe, gezählt wie je Konto.

    Seiten nicht gelöschter Konten, dazu Sicherungen, wenn sie zum Speicher
    zählen. Seiten im Papierkorb zählen nicht — wie beim Kontingent je Konto.
    """
    from . import backups

    pages = db.execute(
        select(func.coalesce(func.sum(Page.storage_bytes), 0)).where(
            Page.deleted_at.is_(None),
            Page.user_id.in_(
                select(User.id).where(User.group_id == gid, User.deleted_at.is_(None))
            ),
        )
    ).scalar_one()
    # Der Schalter „Sicherungen zählen“ kann je Gruppe abweichen.
    from . import group_settings

    with group_settings.scope(db, gid):
        extra = backups.counted_bytes_of_group(db, gid, exclude_id=exclude_backup_id)
    return int(pages) + extra


def group_limit(db: Session, user_id: int) -> tuple[int, int] | None:
    """``(gid, max_storage_mb)`` der Gruppe des Kontos; ``None`` ohne Grenze."""
    if not settings_repo.get_scalar(db, "groups_enabled", False):
        return None
    row = db.execute(
        select(Group.id, Group.max_storage_mb)
        .join(User, User.group_id == Group.id)
        .where(User.id == user_id)
    ).first()
    if row is None or row[1] is None:
        return None
    return int(row[0]), int(row[1])


def check_group_quota(
    db: Session, user_id: int, incoming_bytes: int, *, exclude_backup_id: int | None = None
) -> None:
    """413, falls der Upload die Speichergrenze der Gruppe übersteigen würde.

    Gelöscht wird nie etwas: Liegt die Gruppe schon über der Grenze (weil sie
    nachträglich gesenkt wurde), scheitert nur Neues. Gleichzeitige Uploads
    der Gruppe warten an der Sperre der Gruppe (nach der des Kontos).
    """
    limit = group_limit(db, user_id)
    if limit is None:
        return
    gid, max_mb = limit
    _quota_lock(db, _LOCK_NS_GROUP, gid)
    used = group_used_bytes(db, gid, exclude_backup_id=exclude_backup_id)
    if used + incoming_bytes > max_mb * 1024 * 1024:
        raise AppError(
            413,
            "GROUP_QUOTA_EXCEEDED",
            "Der Speicher deiner Schule ist voll. Bitte wende dich an die Administration.",
        )


# --- Pfad-Utilities ---------------------------------------------------------

def _page_dir(page_uuid: uuid_pkg.UUID) -> Path:
    return UPLOAD_ROOT / str(page_uuid)


def _version_dir(page_uuid: uuid_pkg.UUID, version: int) -> Path:
    return _page_dir(page_uuid) / f"v{version}"


def _validate_filename(filename: str) -> tuple[str, bool]:
    """Returns (sanitized_name, is_zip). Rejects unknown extensions."""
    name = os.path.basename((filename or "").strip())
    if not name:
        raise ValidationError("Dateiname fehlt.", field="file")
    ext = Path(name).suffix.lower()
    if ext == ".zip":
        return name, True
    if ext not in ALLOWED_EXT:
        raise AppError(
            415,
            "FILE_TYPE_NOT_ALLOWED",
            f"Dateityp '{ext}' nicht erlaubt. Erlaubt: HTML, PDF, Bilder, ZIP.",
        )
    return name, False


def _directory_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return total


# --- ZIP-Extraktion ---------------------------------------------------------

def _safe_extract_zip(
    buffer: bytes,
    target_dir: Path,
    *,
    require_index: bool = True,
    cap: int | None = None,
) -> str:
    """Entpackt ZIP nach ``target_dir``. Returns relativen Pfad zur ``index.html``.

    Sicherheits-Checks:
    - Jeder Entry darf nach Resolve nicht aus ``target_dir`` herausführen.
    - Symlinks (ZIP-Entry-Mode mit ``S_IFLNK``) werden abgelehnt.
    - Pfad darf keine ``..``-Segmente enthalten.
    - Gesamtgröße durch Cap begrenzt.
    """
    target_dir.mkdir(parents=True, exist_ok=True)
    target_real = target_dir.resolve()
    if cap is None:
        cap = _max_upload_bytes() * 4

    try:
        zf = zipfile.ZipFile(io.BytesIO(buffer))
    except zipfile.BadZipFile as exc:
        raise ValidationError("Ungültige ZIP-Datei.", field="file") from exc

    with zf:
        names = zf.namelist()
        # index.html muss im Root liegen, nicht in einem Unterordner
        if require_index and not any(n.lower() == "index.html" for n in names):
            raise ValidationError(
                "ZIP muss eine 'index.html' im Wurzelverzeichnis enthalten.",
                field="file",
            )

        total = 0
        for info in zf.infolist():
            # Symlink-Check (POSIX mode in info.external_attr's high 16 bits)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValidationError(
                    "ZIP enthält Symlinks (nicht erlaubt).", field="file"
                )
            if info.is_dir():
                continue
            # ".."-Schutz auf Namen-Ebene zusätzlich zum Resolve-Check
            if ".." in Path(info.filename).parts:
                raise ValidationError("Unsicherer ZIP-Eintrag.", field="file")
            # /p/{slug}/_hs/ gehört der Schnittstelle für gespeicherte
            # Eingaben (services/responses.py) — eine Datei dort wäre nie
            # erreichbar.
            if Path(info.filename).parts[:1] == (RESERVED_DIR,):
                raise ValidationError(
                    f"Der Ordnername '{RESERVED_DIR}' ist reserviert. "
                    "Bitte den Ordner im ZIP umbenennen.",
                    field="file",
                )

            dest = (target_dir / info.filename).resolve()
            try:
                dest.relative_to(target_real)
            except ValueError as exc:
                raise ValidationError(
                    "Unsicherer ZIP-Eintrag erkannt.", field="file"
                ) from exc

            total += info.file_size
            if total > cap:
                raise AppError(
                    413,
                    "ZIP_TOO_LARGE",
                    "Entpackte ZIP-Größe überschreitet das Limit.",
                )

            dest.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(dest, "wb") as out:
                shutil.copyfileobj(src, out)

    return "index.html"


# --- Schreib- / Lesen-API ---------------------------------------------------

def mark_preview_pending(page: Page) -> None:
    """Vorschaubild neu einreihen — nach jeder neuen aktiven Version.

    Abgearbeitet wird in ``services/previews.py``; ein vorhandenes Bild
    bleibt bis dahin stehen.
    """
    page.preview_state = "pending"
    page.preview_attempts = 0


def mark_preview_none(page: Page) -> None:
    """Kein Vorschaubild (Videos): gar nicht erst einreihen.

    ``failed`` ist der vorhandene Zustand für „es gibt kein Bild“ — die
    Kachel zeigt dann das Symbol der Art.
    """
    page.preview_state = "failed"
    page.preview_attempts = 0


def _attach_privacy_report(
    db: Session, page: Page, page_version: PageVersion, vdir: Path
) -> None:
    """Datenschutz-Check direkt nach dem Schreiben der Dateien.

    Synchron und gedeckelt (``privacy_check``); Schalter aus → ``None``.
    Der Check wirft nie, ein Fehler landet als ``level: error`` im Bericht.
    """
    if not privacy_check.is_enabled(db):
        page_version.privacy_report = None
        return
    page_version.privacy_report = privacy_check.build_report(db, vdir, page_version.entry_file)


def privacy_report_for(db: Session, page: Page, page_version: PageVersion) -> dict | None:
    """Bericht einer Version lesen; fehlt er oder ist er veraltet, neu berechnen.

    Der Bestand von vor Migration 0021 füllt sich so beim ersten Lesen.
    Schalter aus → ``None``. Der Caller commitet. Videos haben keinen
    Bericht: Der Check liest nur HTML.
    """
    if not privacy_check.is_enabled(db) or page.kind == "video":
        return None
    key = privacy_check.hosts_key(privacy_check.own_hosts(db))
    if privacy_check.is_current(page_version.privacy_report, key):
        return page_version.privacy_report
    vdir = _version_dir(page.uuid, page_version.version)
    if not vdir.is_dir():
        return page_version.privacy_report
    page_version.privacy_report = privacy_check.build_report(db, vdir, page_version.entry_file)
    return page_version.privacy_report


@dataclass
class WrittenVersion:
    version: int
    entry_file: str
    size_bytes: int
    relative_dir: str  # `v<N>` — für Path-Bau
    privacy_report: dict | None = None


def _next_version_number(db: Session, page: Page) -> int:
    """Nächste freie Versionsnummer einer Page (höchste vorhandene + 1)."""
    return int(
        db.execute(
            select(func.coalesce(func.max(PageVersion.version), 0)).where(
                PageVersion.page_id == page.id
            )
        ).scalar_one()
    ) + 1


def _copy_version_dir(src_dir: Path, vdir: Path, *, error_code: str, message: str) -> None:
    """Kopiert ein Versionsverzeichnis vollständig nach ``vdir``.

    Reste eines früheren, abgebrochenen Versuchs (ohne DB-Zeile) werden
    vorher weggeräumt; scheitert das Kopieren, bleibt nichts liegen.
    """
    if vdir.exists():
        shutil.rmtree(vdir, ignore_errors=True)
    try:
        shutil.copytree(src_dir, vdir)
    except OSError as exc:
        shutil.rmtree(vdir, ignore_errors=True)
        raise AppError(500, error_code, message) from exc


def write_new_version(
    db: Session,
    page: Page,
    *,
    content: bytes,
    upload_filename: str,
    source: str = "upload",
    note: str | None = None,
    kind: str = "html",
    source_path: Path | None = None,
    limit_bytes: int | None = None,
    activate: bool = True,
) -> WrittenVersion:
    """Schreibt eine neue Version, aktualisiert Page-Felder, prunt alte Versionen.

    ``activate=False`` (nur HTML, Vorschlag für eine Vorlage aus „Mein
    Wissen“, ADR 0015): Verzeichnis und Zeile entstehen, die Seite bleibt
    unverändert (aktive Version, Startdatei, Größe, Vorschaubild), nichts wird
    gekürzt. ``activate_version`` stellt später um, ``drop_version`` verwirft.

    ``content`` ist entweder eine einzelne Datei oder ein ZIP-Buffer.
    ``kind="scorm"``: ZIP mit ``imsmanifest.xml``; eigene Größengrenze,
    keine ``index.html`` nötig, Startdatei = erste Lerneinheit, das
    ausgewertete Manifest landet in ``page_versions.scorm``.
    ``kind="video"``: eine ``.mp4`` mit eigener Größengrenze, abgelegt als
    ``video.mp4``; ältere Versionen werden sofort gelöscht, kein
    Datenschutz-Check, kein Vorschaubild.
    ``kind="youtube"``: ZIP aus ``youtube.build_version_zip`` (``youtube.json``,
    ``poster.webp``, später ``video.mp4``); die geprüfte ``youtube.json`` landet
    in ``page_versions.youtube``. Wie bei Videos bleibt nur die aktuelle Version.
    Nur für Videos: ``source_path`` statt ``content`` verschiebt eine fertige
    Datei (Ergebnis der Umwandlung, ADR 0013), ohne sie in den Speicher zu
    lesen; ``limit_bytes`` ersetzt dann die Größengrenze (Toleranz für das Ergebnis).
    Bei ``kind="youtube"`` ist ``source_path`` die fertige Offline-Kopie
    (ADR 0014): ``content`` bleibt das ZIP mit ``youtube.json`` und
    ``poster.webp``, die Datei kommt als ``video.mp4`` dazu.
    Der Caller commitet die Transaktion.
    """
    if source_path is not None and kind not in ("video", "youtube"):
        raise ValueError("source_path gibt es nur für Videos und YouTube-Offline-Kopien.")
    if not activate and (kind != "html" or (page.kind or "html") != "html"):
        raise ValueError("Eine Version ohne Umstellen gibt es nur für HTML-Seiten.")
    from . import scorm  # spät: scorm → settings, keine Zyklen beim Import
    from . import video
    from . import youtube

    scorm_manifest: dict | None = None
    youtube_meta: dict | None = None
    if kind == "scorm":
        limit = scorm.max_upload_bytes(db)
        if len(content) > limit:
            raise AppError(
                413,
                "SCORM_TOO_LARGE",
                f"Das SCORM-Paket ist größer als {limit // (1024 * 1024)} MB.",
            )
        sanitized, is_zip = _validate_filename(upload_filename)
        if not is_zip:
            if page.kind == "scorm":
                raise AppError(
                    409,
                    "KIND_MISMATCH",
                    "Diese Seite ist ein SCORM-Paket — neue Versionen müssen ebenfalls "
                    "SCORM-Pakete (ZIP) sein.",
                    field="file",
                )
            raise scorm.invalid("Bitte die ZIP-Datei des Pakets hochladen.")
        scorm_manifest = scorm.manifest_from_zip(content, max_items=scorm.max_scos(db))
    elif kind == video.KIND:
        if not video.is_video_name(upload_filename):
            if page.kind == video.KIND:
                raise AppError(
                    409,
                    "KIND_MISMATCH",
                    "Diese Seite ist ein Video — neue Versionen müssen ebenfalls "
                    "Videos (.mp4) sein.",
                    field="file",
                )
            raise video.invalid("Bitte eine .mp4-Datei hochladen.")
        limit = limit_bytes if limit_bytes is not None else video.max_upload_bytes(db)
        if source_path is not None:
            incoming = source_path.stat().st_size
            with source_path.open("rb") as fh:
                head = fh.read(12)
        else:
            incoming, head = len(content), content
        if incoming > limit:
            raise video.too_large(video.max_upload_bytes(db))
        if not video.looks_like_mp4(head):
            raise video.invalid("Die Datei ist keine MP4-Datei.")
        sanitized, is_zip = video.ENTRY_NAME, False
    elif kind == youtube.KIND:
        youtube_meta = youtube.meta_from_zip(content)
        sanitized, is_zip = youtube.ENTRY_NAME, True
        if source_path is not None:
            limit = limit_bytes if limit_bytes is not None else video.max_upload_bytes(db)
            if source_path.stat().st_size > limit:
                raise video.too_large(video.max_upload_bytes(db))
            with source_path.open("rb") as fh:
                if not video.looks_like_mp4(fh.read(12)):
                    raise video.invalid("Die Offline-Kopie ist keine MP4-Datei.")
            if youtube_meta.get("mode") != "offline":
                raise ValueError("Eine Offline-Kopie braucht mode=offline.")
    else:
        if len(content) > _max_upload_bytes():
            raise AppError(413, "FILE_TOO_LARGE", "Datei überschreitet die Maximalgröße.")
        sanitized, is_zip = _validate_filename(upload_filename)

    next_version = _next_version_number(db, page)
    # Alle Versionen einer Seite haben dieselbe Art: eine SCORM-Seite nimmt
    # nur SCORM-Pakete an, eine bestehende HTML-Seite keine.
    current_kind = page.kind or "html"
    if scorm_manifest is not None:
        new_kind = "scorm"
    elif kind == video.KIND:
        new_kind = video.KIND
    elif youtube_meta is not None:
        new_kind = youtube.KIND
    else:
        new_kind = "html"
    if next_version > 1 and current_kind != new_kind:
        if current_kind == "scorm":
            message = (
                "Diese Seite ist ein SCORM-Paket — neue Versionen müssen ebenfalls "
                "SCORM-Pakete sein."
            )
        elif current_kind == video.KIND:
            message = (
                "Diese Seite ist ein Video — neue Versionen müssen ebenfalls "
                "Videos (.mp4) sein."
            )
        elif current_kind == youtube.KIND:
            message = (
                "Diese Seite ist ein YouTube-Video — sie bekommt keine hochgeladene "
                "Datei als neue Version."
            )
        elif new_kind == youtube.KIND:
            message = "Ein YouTube-Video kann keine neue Version einer anderen Seite werden."
        elif new_kind == video.KIND:
            message = (
                "Ein Video kann keine neue Version einer normalen Seite werden. "
                "Bitte als neue Seite hochladen."
            )
        else:
            message = (
                "Ein SCORM-Paket kann keine neue Version einer normalen Seite werden. "
                "Bitte als neue Seite hochladen."
            )
        raise AppError(409, "KIND_MISMATCH", message, field="file")

    vdir = _version_dir(page.uuid, next_version)
    vdir.mkdir(parents=True, exist_ok=True)

    if scorm_manifest is not None:
        _safe_extract_zip(
            content, vdir, require_index=False, cap=scorm.max_upload_bytes(db) * 4
        )
        entry = scorm.first_launch_path(scorm_manifest)
    elif youtube_meta is not None:
        _safe_extract_zip(content, vdir, require_index=False)
        entry = youtube.ENTRY_NAME
        if source_path is not None:
            shutil.move(str(source_path), str(vdir / youtube.OFFLINE_NAME))
    elif is_zip:
        entry = _safe_extract_zip(content, vdir)
    else:
        # HTML/HTM → einheitlich als index.html abgelegt
        entry = (
            "index.html"
            if sanitized.lower().endswith((".html", ".htm"))
            else sanitized
        )
        if source_path is not None:
            # Über Volume-Grenzen hinweg kopiert ``move`` und löscht danach.
            shutil.move(str(source_path), str(vdir / entry))
        else:
            (vdir / entry).write_bytes(content)

    size = _directory_size(vdir)

    pv = PageVersion(
        page_id=page.id,
        version=next_version,
        entry_file=entry,
        size_bytes=size,
        note=note,
        source=source,
        scorm=scorm_manifest,
        youtube=youtube_meta,
    )
    db.add(pv)

    if not activate:
        db.flush()
        return WrittenVersion(
            version=next_version,
            entry_file=entry,
            size_bytes=size,
            relative_dir=f"v{next_version}",
            privacy_report=None,
        )

    page.active_version = next_version
    page.entry_file = entry
    page.kind = new_kind
    page.storage_bytes = size
    if new_kind in (video.KIND, youtube.KIND):
        mark_preview_none(page)
        db.flush()
        _drop_inactive_versions(db, page)
    else:
        mark_preview_pending(page)
        _attach_privacy_report(db, page, pv, vdir)
        _prune_versions(db, page)
    _refresh_relink(db, page)

    return WrittenVersion(
        version=next_version,
        entry_file=entry,
        size_bytes=size,
        relative_dir=f"v{next_version}",
        privacy_report=pv.privacy_report,
    )


def activate_version(db: Session, page: Page, version: int) -> PageVersion:
    """Eine vorhandene, nicht aktive HTML-Version aktiv schalten (Vorschlag
    einer Vorlage bestätigt): Seite, Datenschutz-Prüfung, Vorschaubild, Kürzen.
    """
    pv = db.execute(
        select(PageVersion).where(PageVersion.page_id == page.id, PageVersion.version == version)
    ).scalar_one()
    page.active_version = pv.version
    page.entry_file = pv.entry_file
    page.storage_bytes = int(pv.size_bytes or 0)
    mark_preview_pending(page)
    _attach_privacy_report(db, page, pv, _version_dir(page.uuid, pv.version))
    db.flush()
    _prune_versions(db, page)
    _refresh_relink(db, page)
    return pv


def drop_version(db: Session, page: Page, version: int) -> None:
    """Eine nicht aktive Version samt Dateien löschen (Vorschlag verworfen)."""
    if version == page.active_version:
        raise ValueError("Die aktive Version wird nicht gelöscht.")
    pv = db.execute(
        select(PageVersion).where(PageVersion.page_id == page.id, PageVersion.version == version)
    ).scalar_one_or_none()
    if pv is None:
        return
    vdir = _version_dir(page.uuid, version)
    if vdir.exists():
        shutil.rmtree(vdir, ignore_errors=True)
    db.delete(pv)


def _pending_template_versions(db: Session, page_id: int) -> set[int]:
    """Versionen, die ein offener Vorschlag in „Mein Wissen“ belegt."""
    from ..models import KnowledgeEntry, KnowledgeVersion

    rows = db.execute(
        select(KnowledgeVersion.page_version)
        .join(KnowledgeEntry, KnowledgeEntry.id == KnowledgeVersion.entry_id)
        .where(
            KnowledgeEntry.page_id == page_id,
            KnowledgeVersion.version == KnowledgeEntry.pending_version,
            KnowledgeVersion.page_version.is_not(None),
        )
    ).scalars().all()
    return {int(v) for v in rows}


def active_version_dir(page: Page) -> Path:
    """Verzeichnis der aktiven Version (Quelle für den Paket-Export)."""
    return _version_dir(page.uuid, page.active_version)


def first_version_dir(page: Page) -> Path:
    """Leeres ``v1``-Verzeichnis einer frisch angelegten Page (Paket-Import)."""
    vdir = _version_dir(page.uuid, 1)
    vdir.mkdir(parents=True, exist_ok=True)
    return vdir


def register_first_version(
    db: Session,
    page: Page,
    *,
    entry_file: str,
    source: str,
    note: str | None,
    scorm_manifest: dict | None = None,
    kind: str | None = None,
    youtube_meta: dict | None = None,
) -> int:
    """Registriert die per ``first_version_dir`` befüllte v1. Returns Größe in Bytes.

    ``scorm_manifest``: ausgewertetes Manifest — die Seite wird ein SCORM-Paket.
    ``kind="video"``: die Seite wird ein Video (Startdatei vom Aufrufer geprüft).
    ``youtube_meta``: geprüfte ``youtube.json`` — die Seite wird ein YouTube-Video.
    """
    vdir = _version_dir(page.uuid, 1)
    size = _directory_size(vdir)
    pv = PageVersion(
        page_id=page.id,
        version=1,
        entry_file=entry_file,
        size_bytes=size,
        note=note,
        source=source,
        scorm=scorm_manifest,
        youtube=youtube_meta,
    )
    db.add(pv)
    page.active_version = 1
    page.entry_file = entry_file
    if scorm_manifest is not None:
        page.kind = "scorm"
    elif kind == "video":
        page.kind = "video"
    elif youtube_meta is not None:
        page.kind = "youtube"
    else:
        page.kind = "html"
    page.storage_bytes = size
    if page.kind in ("video", "youtube"):
        mark_preview_none(page)
    else:
        mark_preview_pending(page)
        _attach_privacy_report(db, page, pv, vdir)
    return size


def save_cover_bytes(page: Page, content: bytes, ext: str) -> str:
    """Cover aus einem Paket übernehmen (Endung bereits geprüft)."""
    pdir = _page_dir(page.uuid)
    pdir.mkdir(parents=True, exist_ok=True)
    target = pdir / f"_cover{ext}"
    target.write_bytes(content)
    return target.name


def _drop_inactive_versions(db: Session, page: Page) -> None:
    """Alle nicht aktiven Versionen löschen (Videos).

    Ältere Versionen zählen nicht ins Kontingent; bei Videos wüchse der
    Platz auf dem Server sonst unbemerkt. Läuft erst, nachdem die neue
    Datei vollständig geschrieben ist.
    """
    rows = db.execute(
        select(PageVersion).where(
            PageVersion.page_id == page.id, PageVersion.version != page.active_version
        )
    ).scalars().all()
    for row in rows:
        vdir = _version_dir(page.uuid, row.version)
        if vdir.exists():
            shutil.rmtree(vdir, ignore_errors=True)
        db.delete(row)


def _prune_versions(db: Session, page: Page) -> None:
    """Alte Versionen (nicht aktiv) löschen, sobald MAX_VERSIONS überschritten."""
    max_keep = _max_versions()
    rows = db.execute(
        select(PageVersion).where(PageVersion.page_id == page.id).order_by(PageVersion.version.asc())
    ).scalars().all()
    excess = len(rows) - max_keep
    if excess <= 0:
        return
    # Nie die aktive und nie eine Version, die ein offener Vorschlag belegt.
    protected = {page.active_version}
    if page.is_template:
        protected |= _pending_template_versions(db, page.id)

    for row in rows:
        if excess <= 0:
            break
        if row.version in protected:
            continue
        vdir = _version_dir(page.uuid, row.version)
        if vdir.exists():
            shutil.rmtree(vdir, ignore_errors=True)
        db.delete(row)
        excess -= 1


# --- Ältere Versionen aufräumen ------
#
# Ältere Versionen zählen nicht zum Kontingent (nur ``pages.storage_bytes``
# der aktiven Version). Aufräumen schafft Platz auf dem Server, nicht im
# Kontingent der Person (Entscheidung H).


@dataclass
class PurgeResult:
    """Ergebnis von ``purge_old_versions``; ``dirs`` erst nach dem Commit löschen."""

    pages: int = 0
    versions: int = 0
    bytes: int = 0
    dirs: list[Path] | None = None

    def as_dict(self) -> dict:
        return {"pages": self.pages, "versions": self.versions, "bytes": self.bytes}


def old_versions(
    db: Session,
    user_id: int,
    keep_previous: bool,
    *,
    lock: bool = False,
    older_than: datetime | None = None,
    exclude_page_ids: frozenset[int] | set[int] = frozenset(),
) -> list[PageVersion]:
    """Nicht aktive Versionen der lebenden Seiten eines Kontos.

    Seiten im Papierkorb bleiben unberührt. Mit ``keep_previous`` bleibt je
    Seite zusätzlich die höchste Nummer unterhalb der aktiven. ``lock``
    sperrt die Seiten (``FOR UPDATE``), damit die aktive Version in derselben
    Transaktion gilt, in der gelöscht wird.

    Ausnahmen: ``older_than`` lässt
    nur Versionen zu, die vor diesem Zeitpunkt hochgeladen wurden;
    ``exclude_page_ids`` nimmt ganze Seiten aus. Die behaltene Vorversion
    wird vorher bestimmt, unabhängig vom Datum.
    """
    # Vorlagen aus „Mein Wissen“ (ADR 0015) nicht: Ihre Versionen sind
    # Fassungen eines Eintrags, ein offener Vorschlag liegt oberhalb der aktiven.
    pages_q = select(Page.id, Page.active_version).where(
        Page.user_id == user_id, Page.deleted_at.is_(None), Page.is_template.is_(False)
    )
    if lock:
        pages_q = pages_q.order_by(Page.id).with_for_update()
    active = {pid: av for pid, av in db.execute(pages_q).all()}
    if not active:
        return []
    rows = db.execute(
        select(PageVersion)
        .where(PageVersion.page_id.in_(list(active)))
        .order_by(PageVersion.page_id, PageVersion.version)
    ).scalars().all()
    keep: dict[int, int] = {}
    if keep_previous:
        for row in rows:
            av = active[row.page_id]
            if row.version < av and row.version > keep.get(row.page_id, 0):
                keep[row.page_id] = row.version
    return [
        row for row in rows
        if row.version != active[row.page_id]
        and keep.get(row.page_id) != row.version
        and row.page_id not in exclude_page_ids
        and (older_than is None or row.created_at < older_than)
    ]


def _summarize(rows: list[PageVersion]) -> dict:
    return {
        "pages": len({r.page_id for r in rows}),
        "versions": len(rows),
        "bytes": sum(int(r.size_bytes or 0) for r in rows),
    }


def versions_summary(db: Session, user_id: int) -> dict:
    """Alle älteren Versionen des Kontos ``{pages, versions, bytes}`` (Anzeige im Profil)."""
    return _summarize(old_versions(db, user_id, keep_previous=False))


def cleanup_preview(
    db: Session,
    user_id: int,
    keep_previous: bool,
    *,
    older_than: datetime | None = None,
    exclude_page_ids: frozenset[int] | set[int] = frozenset(),
) -> dict:
    """Was ``purge_old_versions`` jetzt löschen würde — nur eine Schätzung."""
    return _summarize(
        old_versions(
            db, user_id, keep_previous,
            older_than=older_than, exclude_page_ids=exclude_page_ids,
        )
    )


def purge_old_versions(
    db: Session,
    user: User,
    keep_previous: bool,
    *,
    older_than: datetime | None = None,
    exclude_page_ids: frozenset[int] | set[int] = frozenset(),
) -> PurgeResult:
    """Löscht die Zeilen der älteren Versionen. Caller commitet.

    Die Auswahl gilt beim Ausführen neu (die Vorschau ist nur eine
    Schätzung); die Seiten sind dabei gesperrt. Die Verzeichnisse
    ``uploads/<uuid>/v<n>/`` stehen in ``result.dirs`` und werden erst nach
    dem Commit mit ``remove_version_dirs`` gelöscht.
    """
    rows = old_versions(
        db, user.id, keep_previous, lock=True,
        older_than=older_than, exclude_page_ids=exclude_page_ids,
    )
    summary = _summarize(rows)
    uuids = dict(
        db.execute(
            select(Page.id, Page.uuid).where(Page.id.in_({r.page_id for r in rows}))
        ).all()
    ) if rows else {}
    dirs = [_version_dir(uuids[r.page_id], r.version) for r in rows]
    for row in rows:
        db.delete(row)
    db.flush()
    return PurgeResult(dirs=dirs, **summary)


def remove_version_dirs(dirs: list[Path] | None) -> None:
    """Versionsverzeichnisse löschen; fehlende sind kein Fehler."""
    for vdir in dirs or []:
        if vdir.is_symlink():
            vdir.unlink(missing_ok=True)
        elif vdir.exists():
            shutil.rmtree(vdir, ignore_errors=True)


def rollback_to_version(db: Session, page: Page, version: int) -> WrittenVersion:
    """Holt eine alte Version als neue, aktive Version zurück.

    Die Dateien aus ``v<version>/`` werden nach ``v<next>/`` **kopiert**;
    die neue ``page_versions``-Zeile trägt ``source='rollback'`` für die
    Audit-Spur. Jede Version besitzt damit ihr eigenes
    Verzeichnis — alle Lesepfade bilden den Pfad aus ``active_version``,
    und ``_prune_versions`` darf die Quelle später gefahrlos löschen.
    Der Caller commitet die Transaktion.
    """
    if page.kind == "video":
        raise AppError(
            409,
            "VIDEO_NO_ROLLBACK",
            "Von einem Video bleibt nur die aktuelle Version erhalten. "
            "Bitte das frühere Video neu hochladen.",
        )
    if page.kind == "youtube":
        raise AppError(
            409,
            "VIDEO_NO_ROLLBACK",
            "Von einem YouTube-Video bleibt nur die aktuelle Version erhalten. "
            "Ausschnitt oder Art lassen sich an der Kachel neu wählen.",
        )
    target = db.execute(
        select(PageVersion).where(
            PageVersion.page_id == page.id, PageVersion.version == version
        )
    ).scalar_one_or_none()
    if target is None:
        raise AppError(404, "VERSION_NOT_FOUND", "Diese Version existiert nicht.")

    next_version = _next_version_number(db, page)

    src_dir = _version_dir(page.uuid, version)
    if not (src_dir / target.entry_file).is_file():
        raise AppError(
            409,
            "VERSION_FILES_MISSING",
            "Die Dateien dieser Version sind nicht mehr vorhanden.",
        )

    vdir = _version_dir(page.uuid, next_version)
    _copy_version_dir(
        src_dir,
        vdir,
        error_code="ROLLBACK_FAILED",
        message="Die Version konnte nicht wiederhergestellt werden.",
    )

    size = _directory_size(vdir)

    pv = PageVersion(
        page_id=page.id,
        version=next_version,
        entry_file=target.entry_file,
        size_bytes=size,
        note=f"Rollback auf v{version}",
        source="rollback",
        scorm=target.scorm,
    )
    db.add(pv)
    page.active_version = next_version
    page.entry_file = target.entry_file
    page.storage_bytes = size
    mark_preview_pending(page)
    # Gleiche Dateien, gleicher Bericht: den der Quellversion kopieren,
    # solange er aktuell ist; sonst neu berechnen.
    if privacy_check.is_enabled(db) and privacy_check.is_current(
        target.privacy_report, privacy_check.hosts_key(privacy_check.own_hosts(db))
    ):
        pv.privacy_report = dict(target.privacy_report)
    else:
        _attach_privacy_report(db, page, pv, vdir)

    _prune_versions(db, page)
    _refresh_relink(db, page)

    return WrittenVersion(
        version=next_version,
        entry_file=target.entry_file,
        size_bytes=size,
        relative_dir=f"v{next_version}",
        privacy_report=pv.privacy_report,
    )


def write_patched_entry(
    db: Session,
    page: Page,
    new_entry_bytes: bytes,
    *,
    source: str,
    note: str | None = None,
) -> WrittenVersion:
    """Neue Version, in der nur die ``entry_file`` ersetzt ist.

    Kopiert das Verzeichnis der aktiven Version wie ``rollback_to_version``
    und überschreibt danach nur die Einstiegsdatei. Assets eines ZIP-Bündels
    bleiben so erhalten — anders als bei ``write_new_version`` mit einer
    Einzeldatei. Der Caller commitet die Transaktion.
    """
    if len(new_entry_bytes) > _max_upload_bytes():
        raise AppError(413, "FILE_TOO_LARGE", "Datei überschreitet die Maximalgröße.")
    src_dir = _version_dir(page.uuid, page.active_version)
    if not (src_dir / page.entry_file).is_file():
        raise AppError(
            409,
            "VERSION_FILES_MISSING",
            "Die Dateien dieser Version sind nicht mehr vorhanden.",
        )

    next_version = _next_version_number(db, page)
    vdir = _version_dir(page.uuid, next_version)
    _copy_version_dir(
        src_dir,
        vdir,
        error_code="PATCH_FAILED",
        message="Die neue Version konnte nicht angelegt werden.",
    )
    entry = page.entry_file
    (vdir / entry).write_bytes(new_entry_bytes)
    size = _directory_size(vdir)

    pv = PageVersion(
        page_id=page.id,
        version=next_version,
        entry_file=entry,
        size_bytes=size,
        note=note,
        source=source,
    )
    db.add(pv)
    page.active_version = next_version
    page.storage_bytes = size
    mark_preview_pending(page)
    _attach_privacy_report(db, page, pv, vdir)

    _prune_versions(db, page)
    _refresh_relink(db, page)

    return WrittenVersion(
        version=next_version,
        entry_file=entry,
        size_bytes=size,
        relative_dir=f"v{next_version}",
        privacy_report=pv.privacy_report,
    )


def write_patched_files(
    db: Session,
    page: Page,
    files: dict[str, bytes],
    *,
    source: str,
    note: str | None = None,
) -> WrittenVersion:
    """Neue Version: aktive Version kopieren, darin ``files`` (relativer Pfad →
    Inhalt) überschreiben — nur Dateien, die es schon gibt. Einstiegsdatei,
    Assets und SCORM-Manifest bleiben. Der Caller commitet die Transaktion.
    """
    src_dir = _version_dir(page.uuid, page.active_version)
    if not (src_dir / page.entry_file).is_file():
        raise AppError(
            409,
            "VERSION_FILES_MISSING",
            "Die Dateien dieser Version sind nicht mehr vorhanden.",
        )
    current = db.execute(
        select(PageVersion).where(
            PageVersion.page_id == page.id, PageVersion.version == page.active_version
        )
    ).scalar_one_or_none()

    next_version = _next_version_number(db, page)
    vdir = _version_dir(page.uuid, next_version)
    _copy_version_dir(
        src_dir,
        vdir,
        error_code="PATCH_FAILED",
        message="Die neue Version konnte nicht angelegt werden.",
    )
    base = vdir.resolve()
    for rel, content in files.items():
        target = (vdir / rel).resolve()
        if not target.is_relative_to(base) or not target.is_file():
            shutil.rmtree(vdir, ignore_errors=True)
            raise AppError(500, "PATH_INVALID", "Ungültiger Datei-Pfad.")
        target.write_bytes(content)
    entry = page.entry_file
    size = _directory_size(vdir)

    pv = PageVersion(
        page_id=page.id,
        version=next_version,
        entry_file=entry,
        size_bytes=size,
        note=note,
        source=source,
        scorm=current.scorm if current is not None else None,
    )
    db.add(pv)
    page.active_version = next_version
    page.storage_bytes = size
    mark_preview_pending(page)
    _attach_privacy_report(db, page, pv, vdir)

    _prune_versions(db, page)
    _refresh_relink(db, page)

    return WrittenVersion(
        version=next_version,
        entry_file=entry,
        size_bytes=size,
        relative_dir=f"v{next_version}",
        privacy_report=pv.privacy_report,
    )


def _refresh_relink(db: Session, page: Page) -> None:
    """Nach jeder neuen Version einer Seite mit Herkunft ``relink_pending``
    neu zählen."""
    if page.origin_slugs is None:
        return
    from . import relink  # spät: relink → storage

    relink.refresh_page(db, page)


def delete_page_files(page: Page) -> None:
    """Löscht das komplette Page-Verzeichnis (alle Versionen)."""
    pdir = _page_dir(page.uuid)
    if pdir.exists():
        shutil.rmtree(pdir, ignore_errors=True)


def resolve_entry_file(page: Page) -> Path:
    """Liefert absoluten Pfad zur ``entry_file`` der aktiven Version."""
    base = _version_dir(page.uuid, page.active_version).resolve()
    candidate = (base / page.entry_file).resolve()
    if not str(candidate).startswith(str(base)):
        raise AppError(500, "PATH_INVALID", "Ungültiger Datei-Pfad.")
    if not candidate.is_file():
        raise AppError(404, "FILE_NOT_FOUND", "Datei nicht gefunden.")
    return candidate


def is_bundle(page: Page) -> bool:
    """True, wenn die aktive Version mehr als nur die ``entry_file`` enthält.

    ZIP-Bündel bringen Assets in Unterordnern mit und referenzieren sie in
    aller Regel relativ (``<link href="assets/style.css">``). Der Browser
    löst solche Pfade gegen die **Basis-URL** des Dokuments auf — unter
    ``/p/{slug}`` ist das ``/p/``, nicht der Slug. Deshalb wird für Bündel
    auf ``/p/{slug}/`` umgeleitet (siehe ``public_pages``).

    Einzeldatei-Uploads bestehen nur aus der ``entry_file``; sie brauchen
    keine Basis und werden absichtlich **nicht** umgeleitet. Ein ZIP ohne
    Assets zählt hier ebenfalls als Einzeldatei — es gibt nichts, was
    relativ auflösen könnte.
    """
    vdir = _version_dir(page.uuid, page.active_version)
    try:
        with os.scandir(vdir) as entries:
            for entry in entries:
                if entry.is_dir() or entry.name != page.entry_file:
                    return True
    except OSError:
        return False
    return False


def resolve_asset(page: Page, subpath: str) -> Path:
    """Liefert absoluten Pfad zu einer Asset-Datei innerhalb der aktiven Version.

    Pfad-Traversal-Schutz: aufgelöster Pfad muss unter dem v<N>-Ordner bleiben.
    """
    base = _version_dir(page.uuid, page.active_version).resolve()
    candidate = (base / subpath).resolve()
    try:
        candidate.relative_to(base)
    except ValueError as exc:
        raise AppError(404, "FILE_NOT_FOUND", "Datei nicht gefunden.") from exc
    if not candidate.is_file():
        raise AppError(404, "FILE_NOT_FOUND", "Datei nicht gefunden.")
    return candidate


def save_cover(page: Page, content: bytes, original_filename: str) -> str:
    """Speichere ein Cover-Bild. Returns ``cover_filename`` (relativ zum page-uuid-dir)."""
    name = (original_filename or "").strip()
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED_COVER_EXT:
        raise AppError(
            415,
            "COVER_TYPE_NOT_ALLOWED",
            f"Cover muss PNG, JPG oder WebP sein (nicht '{ext}').",
        )
    if len(content) > _max_upload_bytes():
        raise AppError(413, "COVER_TOO_LARGE", "Cover-Datei zu groß.")
    pdir = _page_dir(page.uuid)
    pdir.mkdir(parents=True, exist_ok=True)
    # Bisheriges Cover wegräumen, falls Ext anders
    for old in pdir.glob("_cover.*"):
        try:
            old.unlink()
        except OSError:
            pass
    target = pdir / f"_cover{ext}"
    target.write_bytes(content)
    return target.name


def resolve_cover(page: Page) -> Path:
    """Liefert den absoluten Pfad zum Cover-Bild oder wirft 404."""
    if not page.cover_filename:
        raise AppError(404, "COVER_NOT_SET", "Kein Cover-Bild gesetzt.")
    base = _page_dir(page.uuid).resolve()
    candidate = (base / page.cover_filename).resolve()
    if not str(candidate).startswith(str(base)) or not candidate.is_file():
        raise AppError(404, "COVER_NOT_FOUND", "Cover-Datei nicht gefunden.")
    return candidate


def delete_cover(page: Page) -> None:
    """Löscht das Cover-File (falls eines unter _cover.* existiert)."""
    if not page.cover_filename:
        return
    p = _page_dir(page.uuid) / page.cover_filename
    if p.exists() and "_cover" in p.name:
        p.unlink(missing_ok=True)


def is_image(filename: str) -> bool:
    """True wenn die Datei nach ihrer Endung ein anzeigbares Bild ist."""
    return Path((filename or "").strip()).suffix.lower() in IMAGE_EXT
