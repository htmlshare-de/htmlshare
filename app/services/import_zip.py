"""Struktur-Import: ZIP → virtuelle Ordner + je HTML eine Page.

Im Gegensatz zum Einzel-ZIP-Upload (``storage.write_new_version`` mit
``index.html`` im Root → **eine** Page) spiegelt dieser Pfad die komplette
Ordnerstruktur einer ZIP auf das System:

- Jeder Verzeichnis-Pfad in der ZIP wird ein virtueller ``Folder``
  (``parent_id``-Kette), aufgehängt unter ``target_folder_id`` (oder Root).
- Jede ``.html``/``.htm``-Datei wird eine eigene ``Page`` (Onepager) mit
  Version v1 (``index.html``) und einer Default-``Standard``-Share.
- Nicht-HTML-Einträge werden übersprungen und in der Zusammenfassung
  zurückgemeldet.

Atomarität:
- Sicherheits- und Limit-Checks laufen **vor** dem ersten Schreibvorgang.
- DB-Schreibvorgänge bleiben uncommittet; ``get_db`` rollt bei einer
  Exception automatisch zurück (``Session.close``).
- Bereits auf die Platte geschriebene Page-Verzeichnisse werden bei einer
  Exception explizit entfernt — sonst bliebe Datei-Müll ohne DB-Bezug.

Sicherheit (wie beim bestehenden ZIP-Pfad):
- Symlink-Reject, ``..``-Verbot, Cap auf die entpackte Gesamtgröße.
- macOS-Resource-Forks (``__MACOSX/``, ``._*``) werden ignoriert.
"""
from __future__ import annotations

import io
import re
import shutil
import stat
import zipfile
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..exceptions import AppError, NotFound, ValidationError
from ..models import Folder, Page
from ..schemas.folder import MAX_FOLDER_DEPTH
from ..schemas.import_zip import ImportSkipped, ImportSummary
from . import audit, shares as shares_service, storage

if TYPE_CHECKING:
    from ..deps import CurrentUser

HTML_EXT = (".html", ".htm")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


# --- Helfer -----------------------------------------------------------------

def _import_caps() -> tuple[int, int]:
    s = get_settings()
    return s.max_import_mb * 1024 * 1024, s.max_pages_per_import


def _derive_title(html: bytes, fallback: str) -> str:
    """Titel aus dem ``<title>``-Tag, Fallback = Dateiname ohne Endung."""
    match = _TITLE_RE.search(html.decode("utf-8", "ignore"))
    if match:
        title = re.sub(r"\s+", " ", match.group(1)).strip()
        if title:
            return title[:200]
    return (fallback.strip()[:200]) or "Seite"


def _sanitize_folder_name(name: str) -> str:
    cleaned = name.strip()
    return cleaned[:120] if cleaned else "Ordner"


def _folder_depth(db: Session, fid: int | None) -> int:
    """Anzahl Kanten von der Wurzel (Root-Folder = 0, ``None`` = -1)."""
    if fid is None:
        return -1
    depth = 0
    cur: int | None = fid
    seen: set[int] = set()
    while cur is not None:
        if cur in seen or len(seen) > MAX_FOLDER_DEPTH + 5:
            raise AppError(500, "FOLDER_CYCLE_DETECTED", "Ordnerstruktur defekt.")
        seen.add(cur)
        parent = db.execute(
            select(Folder.parent_id).where(Folder.id == cur)
        ).scalar_one_or_none()
        if parent is None:
            return depth
        depth += 1
        cur = parent
    return depth


def _verify_target(db: Session, user_id: int, target_folder_id: int | None) -> None:
    if target_folder_id is None:
        return
    exists = db.execute(
        select(Folder.id).where(
            Folder.id == target_folder_id,
            Folder.user_id == user_id,
            Folder.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if exists is None:
        raise NotFound("folder", "Ziel-Ordner nicht gefunden.")


# --- Haupteinstieg ----------------------------------------------------------

def import_structure_zip(
    db: Session,
    user: CurrentUser,
    *,
    content: bytes,
    target_folder_id: int | None,
    request,
) -> ImportSummary:
    """Spiegelt eine ZIP-Struktur auf Folders + Pages. Caller commitet."""
    max_bytes, max_pages = _import_caps()
    if len(content) > max_bytes:
        raise AppError(
            413, "IMPORT_TOO_LARGE", "ZIP überschreitet die Maximalgröße für den Import."
        )

    _verify_target(db, user.id, target_folder_id)

    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as exc:
        raise ValidationError("Ungültige ZIP-Datei.", field="file") from exc

    with zf:
        html_entries: list[tuple[PurePosixPath, zipfile.ZipInfo]] = []
        skipped: list[ImportSkipped] = []
        total = 0

        for info in zf.infolist():
            name = info.filename
            # macOS-Resource-Forks/AppleDouble ignorieren (kein "skipped"-Lärm)
            if name.startswith("__MACOSX/") or PurePosixPath(name).name.startswith("._"):
                continue
            if stat.S_ISLNK(info.external_attr >> 16):
                raise ValidationError("ZIP enthält Symlinks (nicht erlaubt).", field="file")
            if info.is_dir():
                continue
            ppath = PurePosixPath(name)
            if ".." in ppath.parts:
                raise ValidationError("Unsicherer ZIP-Eintrag.", field="file")
            if ppath.suffix.lower() not in HTML_EXT:
                skipped.append(ImportSkipped(path=name, reason="Keine HTML-Datei (übersprungen)"))
                continue
            total += info.file_size
            if total > max_bytes:
                raise AppError(
                    413, "IMPORT_TOO_LARGE", "Entpackte Import-Größe überschreitet das Limit."
                )
            html_entries.append((ppath, info))

        if not html_entries:
            raise ValidationError("ZIP enthält keine HTML-Dateien.", field="file")
        if len(html_entries) > max_pages:
            raise AppError(
                413, "IMPORT_TOO_MANY_PAGES",
                f"ZIP enthält mehr als {max_pages} HTML-Seiten.",
            )

        # Tiefe gegen MAX_FOLDER_DEPTH prüfen (tiefster Ordner muss <= MAX-1 sein).
        base_depth = _folder_depth(db, target_folder_id)
        max_dir_segments = max(len(p.parts) - 1 for p, _ in html_entries)
        if base_depth + max_dir_segments > MAX_FOLDER_DEPTH - 1:
            raise AppError(
                400, "FOLDER_DEPTH_EXCEEDED",
                f"Importierte Struktur überschreitet die maximale Ordner-Tiefe von {MAX_FOLDER_DEPTH}.",
            )

        # Quota gegen die entpackte Gesamtgröße vorab prüfen.
        storage.check_quota(db, user.id, storage.effective_quota_mb(db, user.user), total)

        # --- Ordnerbaum anlegen (Eltern vor Kindern) ---------------------
        folder_cache: dict[tuple[str, ...], int | None] = {(): target_folder_id}
        folders_created = 0
        dir_paths = sorted(
            {tuple(p.parts[:-1]) for p, _ in html_entries}, key=len
        )
        for parts in dir_paths:
            for i in range(1, len(parts) + 1):
                prefix = parts[:i]
                if prefix in folder_cache:
                    continue
                folder = Folder(
                    user_id=user.id,
                    parent_id=folder_cache[prefix[:-1]],
                    name=_sanitize_folder_name(prefix[-1]),
                )
                db.add(folder)
                db.flush()
                folder_cache[prefix] = folder.id
                folders_created += 1

        # --- Pages anlegen ------------------------------------------------
        created_uuids: list = []
        pages_created = 0
        try:
            for ppath, info in html_entries:
                folder_id = folder_cache[tuple(ppath.parts[:-1])]
                html_bytes = zf.read(info)
                page = Page(
                    user_id=user.id,
                    folder_id=folder_id,
                    title=_derive_title(html_bytes, ppath.stem),
                )
                db.add(page)
                db.flush()
                created_uuids.append(page.uuid)
                storage.write_new_version(
                    db, page,
                    content=html_bytes,
                    upload_filename=ppath.name,
                    note="Struktur-Import",
                )
                # Wie beim Hochladen: neue, öffentliche Standard-Freigabe
                # (Entscheidung 2026-09-29, alle Importwege gleich).
                shares_service.create_default_page_share(db, page, is_public=True)
                pages_created += 1
        except Exception:
            # FS-Cleanup: bereits geschriebene Page-Verzeichnisse entfernen.
            # Der DB-Rollback passiert über get_db (Session.close).
            for u in created_uuids:
                shutil.rmtree(storage.UPLOAD_ROOT / str(u), ignore_errors=True)
            raise

    audit.write(
        db,
        action="import.zip",
        actor_user_id=user.id,
        target_type="folder",
        target_id=target_folder_id,
        payload={
            "folders_created": folders_created,
            "pages_created": pages_created,
            "skipped": len(skipped),
            "bytes": total,
        },
        request=request,
    )

    return ImportSummary(
        target_folder_id=target_folder_id,
        folders_created=folders_created,
        pages_created=pages_created,
        skipped=skipped,
    )
