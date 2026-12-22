"""Inhalts-Pakete: Export und Import von Seiten/Ordnern als ``*.htmlshare.zip``.

Gemeinsamer Kern für zwei Wege:

- **Export/Import** — Paket herunterladen, in einem (auch fremden) Konto
  über ``POST /api/v1/imports/zip`` wieder einspielen.
- **Versand an Kolleg:innen** — ``services.transfers`` baut dasselbe Paket
  beim Senden als Schnappschuss und spielt es beim Annehmen ein.

Was mitwandert: Titel, Einstiegsdatei, alle Dateien der **aktiven**
Version, Titelbild, Ordnerstruktur, dazu die Herkunft für „Links
reparieren“ (``source``-Hosts, je Seite ``origin.slugs``; services/relink.py).
Was nicht: ältere Versionen, Freigaben/Passwörter, GitHub-Verknüpfung, Tags,
Statistik.
Importierte Seiten bekommen eine neue, öffentliche ``Standard``-Freigabe
(frischer Slug) — wie beim Hochladen einer einzelnen Datei. Das gilt auch
für angenommene Sendungen aus dem Postkorb.

Import-Sicherheit — **alle** Prüfungen laufen vor dem ersten Schreibzugriff:
Manifest-Schema und -Version, jede Datei im Manifest existiert mit
passender Größe, keine zusätzlichen/unsicheren Einträge (``..``, absolute
Pfade, Symlinks), Import-Limits, Ordner-Tiefe, Kontingent. Die SHA-256
wird beim Entpacken gestreamt geprüft; bei Abweichung wird alles bereits
Geschriebene wieder entfernt (DB-Rollback übernimmt ``get_db``).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import tempfile
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, BinaryIO, Iterable

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session

from ..config import get_settings
from ..exceptions import AppError, NotFound
from ..models import Folder, Page, PageShare
from ..schemas.folder import MAX_FOLDER_DEPTH
from ..schemas.import_zip import ImportSkipped, ImportSummary
from ..schemas.package import (
    MANIFEST_NAME,
    META_DIR,
    PACKAGE_FORMAT,
    PACKAGE_FORMAT_VERSION,
    PACKAGE_SUFFIX,
    PackageFolder,
    PackageManifest,
    PackagePage,
)
from . import localtime
from . import audit, relink, scorm as scorm_service, shares as shares_service, storage
from . import video as video_service
from . import youtube as youtube_service
from .import_zip import _folder_depth, _verify_target

if TYPE_CHECKING:
    from ..deps import CurrentUser

MAX_MANIFEST_BYTES = 1024 * 1024
_CHUNK = 64 * 1024
_UNSAFE_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')


def import_caps() -> tuple[int, int]:
    s = get_settings()
    return s.max_import_mb * 1024 * 1024, s.max_pages_per_import


def _package_invalid(message: str) -> AppError:
    return AppError(422, "PACKAGE_INVALID", message, field="file")


# --- Export -----------------------------------------------------------------

@dataclass
class BuiltPackage:
    """Fertiges Paket als Temp-Datei — der Caller verschiebt oder löscht sie."""

    path: Path
    title: str
    download_name: str
    page_count: int
    folder_count: int
    size_bytes: int
    unpacked_bytes: int


@dataclass
class _ExportState:
    zf: zipfile.ZipFile
    max_bytes: int
    max_pages: int
    pages: int = 0
    folders: int = 0
    unpacked: int = 0
    covers: int = 0
    # Datenbank-ID → Paketpfad; die Sicherung je Konto verweist darüber auf
    # Seiten und Ordner (services/backups.py), nie über IDs.
    page_paths: dict[int, str] = field(default_factory=dict)
    folder_paths: dict[int, str] = field(default_factory=dict)


def new_export_state(zf: zipfile.ZipFile, *, max_bytes: int, max_pages: int) -> _ExportState:
    """Zustand für einen Export in ``zf`` mit eigenen Grenzen."""
    return _ExportState(zf=zf, max_bytes=max_bytes, max_pages=max_pages)


def safe_segment(name: str, fallback: str) -> str:
    """Datei-/Ordnername für das Paket: ohne Pfadzeichen, ohne führende Punkte."""
    cleaned = _UNSAFE_CHARS.sub("_", name or "").strip().strip(".").strip()
    return cleaned[:80].strip() or fallback


def _unique(name: str, taken: set[str]) -> str:
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate = f"{name} ({n})"
        n += 1
    taken.add(candidate.lower())
    return candidate


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            h.update(chunk)
    return h.hexdigest()


def _export_page(state: _ExportState, page: Page, path: str) -> dict:
    state.pages += 1
    state.page_paths[page.id] = path
    if state.pages > state.max_pages:
        raise AppError(
            413, "EXPORT_TOO_MANY_PAGES",
            f"Auswahl enthält mehr als {state.max_pages} Seiten.",
        )
    vdir = storage.active_version_dir(page)
    if not vdir.is_dir():
        raise AppError(
            409, "PAGE_FILES_MISSING",
            f"Dateien der Seite „{page.title}“ fehlen — Export nicht möglich.",
        )
    files: list[dict] = []
    for root, dirs, names in os.walk(vdir):
        dirs.sort()
        for name in sorted(names):
            abs_path = Path(root) / name
            if abs_path.is_symlink():
                continue
            rel = abs_path.relative_to(vdir).as_posix()
            size = abs_path.stat().st_size
            state.unpacked += size
            if state.unpacked > state.max_bytes:
                raise AppError(
                    413, "EXPORT_TOO_LARGE",
                    "Auswahl ist zu groß für ein Paket — bitte in kleineren Teilen exportieren.",
                )
            state.zf.write(abs_path, f"{path}/{rel}")
            files.append({"path": rel, "size": size, "sha256": _sha256_file(abs_path)})
    if not any(f["path"] == page.entry_file for f in files):
        raise AppError(
            409, "PAGE_FILES_MISSING",
            f"Dateien der Seite „{page.title}“ fehlen — Export nicht möglich.",
        )

    cover: str | None = None
    if page.cover_filename:
        try:
            cover_path = storage.resolve_cover(page)
        except AppError:
            cover_path = None
        ext = cover_path.suffix.lower() if cover_path else ""
        if cover_path and ext in storage.ALLOWED_COVER_EXT:
            state.covers += 1
            cover = f"{META_DIR}/covers/p{state.covers}{ext}"
            state.zf.write(cover_path, cover)

    out = {
        "type": "page",
        "title": page.title,
        "path": path,
        "entry_file": page.entry_file,
        "cover": cover,
        "files": files,
        "kind": page.kind or "html",
        "pdf": bool(page.pdf_enabled),
    }
    if page.is_template:
        from . import knowledge as knowledge_service

        template = knowledge_service.template_manifest(object_session(page), page)
        if template is not None:
            out["template"] = template
    return out


def _youtube_from_dir(vdir: Path, title: str, *, keep_offline: bool = False) -> dict:
    """``youtube.json`` einer importierten Seite prüfen (nicht vertrauen).

    Im Postkorb reist eine Offline-Kopie nicht mit (Plan YouTube,
    Entscheidung C): Die Empfängerin bestätigt selbst, ob sie das Video
    offline vorhalten darf; die Seite kommt als „verweist“ an. Export und
    eigene Sicherung (``keep_offline``) behalten eine gültige Kopie.
    """
    try:
        meta = youtube_service.parse_meta((vdir / youtube_service.ENTRY_NAME).read_bytes())
    except (AppError, OSError) as exc:
        raise _package_invalid(f"Ungültiges YouTube-Video: {title[:80]}") from exc
    offline = vdir / youtube_service.OFFLINE_NAME
    if offline.exists() and keep_offline and meta["mode"] == "offline":
        with open(offline, "rb") as fh:
            if not video_service.looks_like_mp4(fh.read(12)):
                raise _package_invalid(f"Kein gültiges Video: {title[:80]}")
        return meta
    if offline.exists():
        offline.unlink()
    poster = vdir / youtube_service.POSTER_NAME
    if poster.exists():
        try:
            youtube_service.to_poster(poster.read_bytes())
        except ValueError:
            poster.unlink()
    meta = youtube_service.parse_meta({**meta, "mode": "link"})
    (vdir / youtube_service.ENTRY_NAME).write_bytes(youtube_service.dump_meta(meta))
    return meta


def _scorm_from_dir(db: Session, vdir: Path) -> dict | None:
    """Manifest eines importierten SCORM-Pakets neu auswerten (nicht vertrauen).

    ``None``, wenn SCORM auf dieser Instanz aus ist oder das Manifest nicht
    taugt — die Seite wird dann ein normales Bündel.
    """
    if not scorm_service.is_enabled(db):
        return None
    manifest_path = vdir / scorm_service.MANIFEST_NAME
    if not manifest_path.is_file():
        return None
    names = [
        p.relative_to(vdir).as_posix() for p in vdir.rglob("*") if p.is_file() and not p.is_symlink()
    ]
    try:
        return scorm_service.parse_manifest(
            manifest_path.read_bytes()[: scorm_service.MAX_MANIFEST_BYTES + 1],
            names,
            max_items=scorm_service.max_scos(db),
        )
    except AppError:
        return None


def _export_folder(db: Session, state: _ExportState, folder: Folder, path: str) -> dict:
    state.folders += 1
    state.folder_paths[folder.id] = path
    taken: set[str] = set()
    children: list[dict] = []
    subfolders = db.execute(
        select(Folder)
        .where(Folder.parent_id == folder.id, Folder.deleted_at.is_(None))
        .order_by(func.lower(Folder.name), Folder.id)
    ).scalars().all()
    for sub in subfolders:
        seg = _unique(safe_segment(sub.name, "Ordner"), taken)
        children.append(_export_folder(db, state, sub, f"{path}/{seg}"))
    pages = db.execute(
        select(Page)
        .where(Page.folder_id == folder.id, Page.deleted_at.is_(None))
        .order_by(func.lower(Page.title), Page.id)
    ).scalars().all()
    for page in pages:
        seg = _unique(safe_segment(page.title, "Seite"), taken)
        children.append(_export_page(state, page, f"{path}/{seg}"))
    return {"type": "folder", "name": folder.name, "path": path, "children": children}


def _ancestor_ids(db: Session, folder_id: int | None) -> set[int]:
    ids: set[int] = set()
    cur = folder_id
    while cur is not None and cur not in ids and len(ids) <= MAX_FOLDER_DEPTH + 5:
        ids.add(cur)
        cur = db.execute(select(Folder.parent_id).where(Folder.id == cur)).scalar_one_or_none()
    return ids


def export_items(
    db: Session, state: _ExportState, folders: Iterable[Folder], pages: Iterable[Page]
) -> list[dict]:
    """Schreibt Ordner (rekursiv) und Seiten auf oberster Ebene ins Paket.

    Liefert die ``items`` fürs Manifest. Die Namen auf oberster Ebene sind
    eindeutig und kollidieren nie mit ``manifest.json`` oder ``.htmlshare``.
    """
    taken: set[str] = {META_DIR, MANIFEST_NAME}
    items: list[dict] = []
    for f in folders:
        items.append(_export_folder(db, state, f, _unique(safe_segment(f.name, "Ordner"), taken)))
    for p in pages:
        items.append(_export_page(state, p, _unique(safe_segment(p.title, "Seite"), taken)))
    return items


def base_manifest(items: list[dict], *, exported_by: str | None) -> dict:
    """Manifest eines normalen Pakets; Aufrufer dürfen Felder ergänzen."""
    return {
        "format": PACKAGE_FORMAT,
        "format_version": PACKAGE_FORMAT_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "generator": {"app": get_settings().app_name},
        "exported_by": exported_by,
        "items": items,
    }


def write_manifest(zf: zipfile.ZipFile, manifest: dict) -> None:
    zf.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=2))


def _attach_origin(db: Session, state: _ExportState, items: list[dict], manifest: dict) -> None:
    """Herkunft für „Links reparieren“.

    Oben ``source`` (Hosts dieser Instanz), je Seite ``origin.slugs`` — alle
    nicht gelöschten Slugs und Custom-Slugs, auch private/abgelaufene.
    """
    manifest["source"] = relink.source_block(db)
    slugs = relink.page_slugs(db, state.page_paths)
    by_path = {path: slugs.get(pid, []) for pid, path in state.page_paths.items()}

    def walk(nodes: list[dict]) -> None:
        for node in nodes:
            if node.get("type") == "folder":
                walk(node.get("children", []))
            elif node.get("type") == "page":
                node["origin"] = {"slugs": by_path.get(node["path"], [])}

    walk(items)


def build_package(
    db: Session,
    user_id: int,
    *,
    page_ids: Iterable[int] = (),
    folder_ids: Iterable[int] = (),
    exported_by: str | None = None,
) -> BuiltPackage:
    """Baut ein Paket aus eigenen Seiten/Ordnern in eine Temp-Datei.

    Elemente, die bereits in einem ebenfalls gewählten Ordner stecken,
    werden nicht doppelt aufgenommen.
    """
    page_ids = list(dict.fromkeys(page_ids))
    folder_ids = list(dict.fromkeys(folder_ids))
    if not page_ids and not folder_ids:
        raise AppError(422, "SELECTION_EMPTY", "Bitte mindestens ein Element auswählen.")

    folders = db.execute(
        select(Folder).where(
            Folder.id.in_(folder_ids), Folder.user_id == user_id, Folder.deleted_at.is_(None)
        )
    ).scalars().all() if folder_ids else []
    pages = db.execute(
        select(Page).where(
            Page.id.in_(page_ids), Page.user_id == user_id, Page.deleted_at.is_(None)
        )
    ).scalars().all() if page_ids else []
    if len(folders) != len(folder_ids):
        raise NotFound("folder", "Mindestens ein Ordner wurde nicht gefunden.")
    if len(pages) != len(page_ids):
        raise NotFound("page", "Mindestens eine Seite wurde nicht gefunden.")

    chosen = {f.id for f in folders}
    # Ordner, deren Vorfahre ebenfalls gewählt ist, fallen weg (kommen rekursiv mit).
    root_folders = [f for f in folders if not (_ancestor_ids(db, f.parent_id) & chosen)]
    root_pages = [p for p in pages if not (_ancestor_ids(db, p.folder_id) & chosen)]
    root_folders.sort(key=lambda f: (f.name.lower(), f.id))
    root_pages.sort(key=lambda p: (p.title.lower(), p.id))

    max_bytes, max_pages = import_caps()
    fd, tmp_name = tempfile.mkstemp(prefix="htmlshare-export-", suffix=".zip")
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            state = new_export_state(zf, max_bytes=max_bytes, max_pages=max_pages)
            items = export_items(db, state, root_folders, root_pages)
            manifest = base_manifest(items, exported_by=exported_by)
            _attach_origin(db, state, items, manifest)
            write_manifest(zf, manifest)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise

    if len(items) == 1:
        title = items[0].get("title") or items[0].get("name")
    else:
        title = f"{len(items)} Elemente"
    return BuiltPackage(
        path=tmp,
        title=title,
        download_name=safe_segment(title, "Export") + PACKAGE_SUFFIX,
        page_count=state.pages,
        folder_count=state.folders,
        size_bytes=tmp.stat().st_size,
        unpacked_bytes=state.unpacked,
    )


# --- Eingebettete Videos ----------------------------------------------------

def embedded_videos(
    db: Session, user_id: int, *, page_ids: Iterable[int] = (), folder_ids: Iterable[int] = ()
) -> list[Page]:
    """Eigene Videos, die die Auswahl einbettet, die aber nicht in der Auswahl sind.

    Senden und Export bieten damit
    „Mitsenden“ an. Gesucht wird wie bei „Links reparieren“ in den
    HTML-Dateien der aktiven Version nach ``/p/<slug>`` — absolut nur auf den
    Hosts dieser Instanz. Fremde oder gelöschte IDs → 404.
    """
    page_ids = list(dict.fromkeys(page_ids))
    folder_ids = list(dict.fromkeys(folder_ids))
    selected: set[int] = set()
    if page_ids:
        found = db.execute(
            select(Page.id).where(
                Page.id.in_(page_ids), Page.user_id == user_id, Page.deleted_at.is_(None)
            )
        ).scalars().all()
        if len(found) != len(page_ids):
            raise NotFound("page", "Mindestens eine Seite wurde nicht gefunden.")
        selected.update(found)
    for fid in folder_ids:
        selected.update(relink._folder_page_ids(db, user_id, fid))
    if not selected:
        return []

    rows = db.execute(
        select(PageShare.slug, PageShare.custom_slug, Page)
        .join(Page, Page.id == PageShare.page_id)
        .where(
            Page.user_id == user_id,
            Page.deleted_at.is_(None),
            Page.kind == video_service.KIND,
            PageShare.deleted_at.is_(None),
        )
    ).all()
    by_slug: dict[str, Page] = {}
    for slug, custom, page in rows:
        if page.id in selected:
            continue
        for s in (slug, custom):
            if s:
                by_slug[s] = page
    if not by_slug:
        return []

    own_hosts = {h for h in relink.source_block(db).values() if h}
    missing: dict[int, Page] = {}
    pages = db.execute(
        select(Page).where(Page.id.in_(selected), Page.kind == "html").order_by(Page.id)
    ).scalars().all()
    for page in pages:
        for path in relink._html_files(storage.active_version_dir(page)):
            try:
                if path.stat().st_size > relink.MAX_SCAN_BYTES:
                    continue
                text = path.read_bytes().decode("utf-8", "surrogateescape")
            except OSError:
                continue
            for m in relink.LINK_RE.finditer(text):
                target = by_slug.get(m.group("slug"))
                if target is None:
                    continue
                host = (m.group("host") or "").lower()
                if host:
                    if host not in own_hosts:
                        continue
                else:
                    before = text[m.start() - 1] if m.start() > 0 else ""
                    if before not in relink._RELATIVE_PREFIX:
                        continue
                missing[target.id] = target
    return sorted(missing.values(), key=lambda p: (p.title.lower(), p.id))


# --- Import: Prüfen ---------------------------------------------------------

def is_package(zf: zipfile.ZipFile) -> bool:
    return MANIFEST_NAME in zf.namelist()


def _clean_relpath(value: str) -> PurePosixPath:
    p = PurePosixPath(value)
    if (
        not value
        or value.startswith("/")
        or "\\" in value
        or any(part in ("", ".", "..") for part in value.split("/"))
    ):
        raise _package_invalid(f"Unsicherer Pfad im Paket: {value[:80]}")
    return p


@dataclass
class _Plan:
    """Geprüfter Import-Plan — erst danach wird geschrieben."""

    manifest: PackageManifest
    total_bytes: int = 0
    page_count: int = 0
    max_depth: int = 0  # Anzahl verschachtelter Ordner-Ebenen im Paket
    expected: dict[str, int] = field(default_factory=dict)  # ZIP-Name → Größe


def read_raw_manifest(zf: zipfile.ZipFile):
    """``manifest.json`` als JSON-Wert — Größe und Syntax geprüft, Schema nicht."""
    try:
        info = zf.getinfo(MANIFEST_NAME)
    except KeyError as exc:
        raise _package_invalid("Paket enthält keine manifest.json.") from exc
    if info.file_size > MAX_MANIFEST_BYTES:
        raise _package_invalid("manifest.json ist zu groß.")
    try:
        return json.loads(zf.read(info).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise _package_invalid("manifest.json ist kein gültiges JSON.") from exc


def is_backup(zf: zipfile.ZipFile) -> bool:
    """Paket mit Block ``backup`` im Manifest — eine Sicherung je Konto."""
    if not is_package(zf):
        return False
    try:
        raw = read_raw_manifest(zf)
    except AppError:
        return False
    return isinstance(raw, dict) and isinstance(raw.get("backup"), dict)


def read_manifest(zf: zipfile.ZipFile) -> PackageManifest:
    raw = read_raw_manifest(zf)
    if isinstance(raw, dict) and isinstance(raw.get("format_version"), int):
        if raw["format_version"] > PACKAGE_FORMAT_VERSION:
            raise AppError(
                422, "PACKAGE_VERSION_UNSUPPORTED",
                "Das Paket stammt aus einer neueren Programmversion und kann hier nicht importiert werden.",
                field="file",
            )
    try:
        return PackageManifest.model_validate(raw)
    except PydanticValidationError as exc:
        raise _package_invalid("manifest.json hat ein ungültiges Format.") from exc


def _plan_import(
    zf: zipfile.ZipFile,
    *,
    extra_allowed: dict[str, int] | None = None,
    caps: tuple[int, int] | None = None,
) -> _Plan:
    """Prüft ein Paket vollständig, bevor geschrieben wird.

    ``extra_allowed`` (Pfad → Größe) sind zusätzliche Dateien unter
    ``.htmlshare/``, die nicht zu einer Seite gehören — etwa die
    ``account.json`` einer Sicherung. ``caps`` ersetzt die Import-Grenzen
    (Bytes, Seiten).
    """
    plan = _Plan(manifest=read_manifest(zf))
    max_bytes, max_pages = caps or import_caps()

    def walk(nodes, depth: int) -> None:
        for node in nodes:
            _clean_relpath(node.path)
            if node.path.split("/", 1)[0].lower() == META_DIR:
                raise _package_invalid("Reservierter Pfad im Paket.")
            if isinstance(node, PackageFolder):
                plan.max_depth = max(plan.max_depth, depth + 1)
                walk(node.children, depth + 1)
                continue
            plan.page_count += 1
            names = {f.path for f in node.files}
            if node.entry_file not in names:
                raise _package_invalid(f"Einstiegsdatei fehlt: {node.title[:80]}")
            if node.kind == youtube_service.KIND:
                # YouTube-Seite: genau youtube.json, dazu höchstens Startbild
                # und Offline-Kopie — nichts anderes.
                if node.entry_file != youtube_service.ENTRY_NAME or not names <= {
                    youtube_service.ENTRY_NAME, youtube_service.POSTER_NAME,
                    youtube_service.OFFLINE_NAME,
                }:
                    raise _package_invalid(f"Ungültiges YouTube-Video: {node.title[:80]}")
            else:
                # Eine .mp4 als Startdatei gibt es nur bei Seiten der Art „video“.
                allowed_ext = (
                    video_service.VIDEO_EXT if node.kind == video_service.KIND else storage.ALLOWED_EXT
                )
                if PurePosixPath(node.entry_file).suffix.lower() not in allowed_ext:
                    raise _package_invalid(f"Einstiegsdatei hat einen unerlaubten Typ: {node.title[:80]}")
            for f in node.files:
                _clean_relpath(f.path)
                name = f"{node.path}/{f.path}"
                if name in plan.expected:
                    raise _package_invalid(f"Doppelter Pfad im Paket: {name[:80]}")
                plan.expected[name] = f.size
                plan.total_bytes += f.size
            if node.cover:
                cover = _clean_relpath(node.cover)
                if (
                    cover.parts[:2] != (META_DIR, "covers")
                    or cover.suffix.lower() not in storage.ALLOWED_COVER_EXT
                ):
                    raise _package_invalid("Ungültiges Titelbild im Paket.")
                if node.cover in plan.expected:
                    raise _package_invalid("Doppelter Pfad im Paket.")
                plan.expected[node.cover] = -1  # Größe unbekannt, nur Existenz

    walk(plan.manifest.items, 0)

    for name, size in (extra_allowed or {}).items():
        extra_path = _clean_relpath(name)
        if extra_path.parts[0] != META_DIR or name in plan.expected or size < 0:
            raise _package_invalid("Ungültige Zusatzdatei im Paket.")
        plan.expected[name] = size

    if plan.page_count == 0:
        raise _package_invalid("Paket enthält keine Seiten.")
    if plan.page_count > max_pages:
        raise AppError(413, "IMPORT_TOO_MANY_PAGES", f"Paket enthält mehr als {max_pages} Seiten.")
    if plan.total_bytes > max_bytes:
        raise AppError(413, "IMPORT_TOO_LARGE", "Entpackte Import-Größe überschreitet das Limit.")

    actual: dict[str, zipfile.ZipInfo] = {}
    for info in zf.infolist():
        if stat.S_ISLNK(info.external_attr >> 16):
            raise _package_invalid("Paket enthält Symlinks (nicht erlaubt).")
        if info.is_dir() or info.filename == MANIFEST_NAME:
            continue
        actual[info.filename] = info
    extra = set(actual) - set(plan.expected)
    if extra:
        raise _package_invalid(f"Paket enthält nicht beschriebene Dateien: {sorted(extra)[0][:80]}")
    for name, size in plan.expected.items():
        info = actual.get(name)
        if info is None:
            raise _package_invalid(f"Datei fehlt im Paket: {name[:80]}")
        if size >= 0 and info.file_size != size:
            raise _package_invalid(f"Dateigröße passt nicht: {name[:80]}")
        if size < 0 and info.file_size > storage._max_upload_bytes():
            raise _package_invalid("Titelbild ist zu groß.")
    return plan


# --- Import: Schreiben ------------------------------------------------------

def _extract_verified(zf: zipfile.ZipFile, name: str, dest: Path, sha256: str) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    h = hashlib.sha256()
    with zf.open(name, "r") as src, dest.open("wb") as out:
        for chunk in iter(lambda: src.read(_CHUNK), b""):
            h.update(chunk)
            out.write(chunk)
    if h.hexdigest() != sha256:
        raise _package_invalid(f"Prüfsumme stimmt nicht: {name[:80]}")


def remove_page_dirs(page_uuids) -> None:
    """Seitenordner eines gescheiterten Imports entfernen."""
    for u in page_uuids:
        shutil.rmtree(storage.UPLOAD_ROOT / str(u), ignore_errors=True)


def write_plan(
    db: Session,
    user: CurrentUser,
    zf: zipfile.ZipFile,
    plan: _Plan,
    *,
    target_folder_id: int | None,
    version_source: str,
    note: str,
    default_share: bool = True,
    page_paths: dict[str, Page] | None = None,
    folder_paths: dict[str, Folder] | None = None,
    created_uuids: list | None = None,
    record_origin: bool = False,
    templates: bool = False,
) -> ImportSummary:
    """Legt Ordner und Seiten eines geprüften Plans an. Caller commitet.

    Alle Prüfungen (``_plan_import``, Tiefe, Kontingent) liegen beim
    Aufrufer. Scheitert etwas, werden die schon geschriebenen
    Seitenordner entfernt; die Datenbank rollt der Aufrufer zurück.
    ``default_share=False`` legt keine ``Standard``-Freigabe an (die
    Sicherung je Konto bringt ihre eigenen mit); ``page_paths`` und
    ``folder_paths`` sammeln Paketpfad → angelegtes Objekt,
    ``created_uuids`` die UUIDs der angelegten Seiten (für das Aufräumen,
    wenn der Aufrufer danach scheitert). ``record_origin`` übernimmt die
    Herkunft (alte Slugs, Quell-Hosts) an die neuen Seiten — nur beim
    Paket-Import und Postkorb, nicht beim Einspielen einer Sicherung.
    ``templates``: Vermerk „Vorlage“ übernehmen (nur Sicherung, ADR 0015);
    sonst wird daraus eine normale Seite.
    """
    from . import knowledge as knowledge_service

    origin_hosts = relink.clean_hosts(plan.manifest.source) if record_origin else []
    summary = ImportSummary(mode="package", target_folder_id=target_folder_id)
    if created_uuids is None:
        created_uuids = []

    def create(nodes, parent_id: int | None, top: bool) -> None:
        for node in nodes:
            if isinstance(node, PackageFolder):
                folder = Folder(user_id=user.id, parent_id=parent_id, name=node.name.strip()[:120] or "Ordner")
                db.add(folder)
                db.flush()
                summary.folders_created += 1
                if folder_paths is not None:
                    folder_paths[node.path] = folder
                if top:
                    summary.root_folder_ids.append(folder.id)
                create(node.children, folder.id, False)
                continue
            _create_page(node, parent_id, top)

    def _create_page(node: PackagePage, folder_id: int | None, top: bool) -> None:
        as_template = bool(
            templates and node.template is not None and (node.kind or "html") == "html"
            and knowledge_service.template_key_free(db, user.id, node.template.key)
        )
        page = Page(
            user_id=user.id, folder_id=None if as_template else folder_id,
            title=node.title.strip()[:200] or "Seite", is_template=as_template,
        )
        if record_origin:
            slugs = relink.clean_slugs(node.origin)
            if slugs is not None:
                page.origin_slugs = slugs
                page.origin_hosts = origin_hosts
                summary._origin_recorded = True
        db.add(page)
        db.flush()
        created_uuids.append(page.uuid)
        vdir = storage.first_version_dir(page)
        for f in node.files:
            _extract_verified(zf, f"{node.path}/{f.path}", vdir / f.path, f.sha256)
        entry_file, manifest = node.entry_file, None
        if node.kind == "scorm":
            manifest = _scorm_from_dir(db, vdir)
            if manifest is None:
                summary.skipped.append(
                    ImportSkipped(
                        path=node.title[:200],
                        reason="Als normale Seite übernommen: SCORM ist hier aus "
                        "oder das Manifest ist ungültig.",
                    )
                )
            else:
                entry_file = scorm_service.first_launch_path(manifest)
        is_video = node.kind == video_service.KIND
        if is_video:
            # Der Angabe im Paket nicht trauen: Der Dateikopf muss ein MP4 sein.
            with open(vdir / entry_file, "rb") as fh:
                if not video_service.looks_like_mp4(fh.read(12)):
                    raise _package_invalid(f"Kein gültiges Video: {node.title[:80]}")
        youtube_meta = None
        if node.kind == youtube_service.KIND:
            youtube_meta = _youtube_from_dir(
                vdir, node.title, keep_offline=version_source != "transfer"
            )
        storage.register_first_version(
            db,
            page,
            entry_file=entry_file,
            source=version_source,
            note=note[:500],
            scorm_manifest=manifest,
            kind=video_service.KIND if is_video else None,
            youtube_meta=youtube_meta,
        )
        if youtube_meta is not None:
            # Das Startbild ist das Cover; ein mitgeschicktes Cover wäre dasselbe Bild.
            youtube_service.set_cover(page, (vdir / youtube_service.POSTER_NAME).is_file())
        elif node.cover:
            page.cover_filename = storage.save_cover_bytes(
                page, zf.read(node.cover), PurePosixPath(node.cover).suffix.lower()
            )
        if node.pdf:
            page.pdf_enabled = True
        if as_template:
            knowledge_service.register_template(db, user.user, page, node.template.model_dump())
            summary._templates_created += 1
        elif default_share:
            shares_service.create_default_page_share(db, page, is_public=True)
        if page_paths is not None:
            page_paths[node.path] = page
        summary._created_page_ids.append(page.id)
        summary.pages_created += 1
        if top:
            summary.root_page_ids.append(page.id)

    try:
        create(plan.manifest.items, target_folder_id, True)
    except BaseException:
        remove_page_dirs(created_uuids)
        raise
    return summary


def import_package(
    db: Session,
    user: CurrentUser,
    *,
    source: str | Path | BinaryIO,
    target_folder_id: int | None,
    request=None,
    version_source: str = "import",
    note: str | None = None,
    audit_payload: dict | None = None,
) -> ImportSummary:
    """Spielt ein Paket in das Konto von ``user`` ein. Caller commitet.

    ``version_source`` ist ``import`` (Datei-Import) oder ``transfer``
    (angenommene Sendung); ``note`` landet als Herkunftsvermerk an v1.
    """
    _verify_target(db, user.id, target_folder_id)
    try:
        zf = zipfile.ZipFile(source)
    except zipfile.BadZipFile as exc:
        raise AppError(422, "FIELD_INVALID", "Ungültige ZIP-Datei.", field="file") from exc

    with zf:
        plan = _plan_import(zf)
        if _folder_depth(db, target_folder_id) + plan.max_depth > MAX_FOLDER_DEPTH - 1:
            raise AppError(
                400, "FOLDER_DEPTH_EXCEEDED",
                f"Importierte Struktur überschreitet die maximale Ordner-Tiefe von {MAX_FOLDER_DEPTH}.",
            )
        storage.check_quota(db, user.id, storage.effective_quota_mb(db, user.user), plan.total_bytes)

        note = note or f"Import aus Paket vom {localtime.now().strftime('%d.%m.%Y')}"
        summary = write_plan(
            db, user, zf, plan,
            target_folder_id=target_folder_id,
            version_source=version_source,
            note=note,
            record_origin=True,
        )

    # Mitgeschickte Videos: Verweise der
    # neuen Seiten auf Videos aus demselben Paket sofort auf die eigene Kopie
    # umbiegen — sonst hinge die Kopie still am Video des Absenders. Alle
    # anderen Links bleiben dem Knopf „Links reparieren“ überlassen.
    if summary._origin_recorded and summary._created_page_ids:
        db.flush()
        created = db.execute(
            select(Page).where(Page.id.in_(summary._created_page_ids)).order_by(Page.id)
        ).scalars().all()
        video_ids = {p.id for p in created if p.kind == video_service.KIND}
        if video_ids:
            outcome = relink.repair(
                db, user.id, [p for p in created if p.id not in video_ids],
                request=request, only_targets=video_ids,
            )
            summary.videos_linked = outcome.links_rewritten

    # Links nur zählen, nichts umschreiben. Gezählt wird über
    # alle eigenen Seiten mit Herkunft — eine neue Seite kann Links in früher
    # angenommenen Seiten reparierbar machen.
    if summary._origin_recorded:
        before = dict(
            db.execute(
                select(Page.id, Page.relink_pending).where(
                    Page.user_id == user.id, Page.relink_pending > 0
                )
            ).all()
        )
        db.flush()
        scans = relink.scan_user(db, user.id)
        new_ids = set(summary._created_page_ids)
        grown = [
            pid for pid, scan in scans.items()
            if pid not in new_ids and scan.repairable > before.get(pid, 0)
        ]
        summary.links = relink.report(scans, [*summary._created_page_ids, *grown])

    audit.write(
        db,
        action="package.imported",
        actor_user_id=user.id,
        target_type="folder",
        target_id=target_folder_id,
        payload={
            "folders_created": summary.folders_created,
            "pages_created": summary.pages_created,
            "bytes": plan.total_bytes,
            "source": version_source,
            **(audit_payload or {}),
        },
        request=request,
    )
    return summary
