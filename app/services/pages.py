"""Service-Layer für das Anlegen von Pages.

REST (``POST /api/v1/pages``) und der MCP-Endpunkt (``publish_html``)
legen eine Page auf demselben Weg an: Quota prüfen, Ordner prüfen, erste
Version schreiben, Default-Share anlegen. Audit und Commit bleiben beim
Caller, weil sich die Audit-Payload unterscheidet.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..exceptions import AppError
from ..models import Folder, Page, PageShare
from . import permissions, privacy_check, scorm, video
from . import shares as shares_service
from . import storage


UPLOAD_KINDS = ("auto", "html", "scorm")


def resolve_kind(
    db: Session,
    *,
    requested: str | None,
    content: bytes,
    upload_filename: str,
    page_kind: str | None = None,
    user=None,
) -> str:
    """Art des Uploads bestimmen: ``html``, ``scorm`` oder ``video``.

    Videos: Eine ``.mp4`` ist immer
    ``video`` — mit Schalter ``video_enabled`` und Recht ``feature.video``,
    sonst 403. Eine Video-Seite bleibt ``video``; was nicht passt, lehnt der
    Speicher-Layer mit 409 ab.

    ``user``: Konto der Anfrage — ohne Recht ``feature.scorm`` gilt der
    Schalter für dieses Konto als aus (Funktionsrechte).

    - ``requested="scorm"`` (SCORM-Knopf): nur mit eingeschaltetem Schalter.
    - ``auto`` (Dropzone, Standard): ZIP mit ``imsmanifest.xml`` im Root
      wird bei eingeschaltetem Schalter ein SCORM-Paket.
    - Neue Version (``page_kind`` gesetzt): eine SCORM-Seite bleibt SCORM;
      eine HTML-Seite bekommt nur dann „scorm“ (→ 409 im Speicher-Layer),
      wenn das ZIP ein reines SCORM-Paket ohne ``index.html`` ist.
    """
    if page_kind == "scorm":
        return "scorm"
    requested = (requested or "auto").lower()
    if requested not in UPLOAD_KINDS:
        raise AppError(400, "KIND_INVALID", "Unbekannte Art des Uploads.", field="kind")
    if page_kind == video.KIND or (requested == "auto" and video.is_video_name(upload_filename)):
        if not video.is_enabled(db):
            raise AppError(
                403, "VIDEO_DISABLED", "Videos sind auf dieser Instanz nicht eingeschaltet."
            )
        if user is not None and not permissions.has(db, user, "feature.video"):
            raise AppError(403, "PERMISSION_DENIED", "Videos sind für dein Konto nicht freigegeben.")
        return video.KIND
    enabled = scorm.is_enabled(db)
    if requested == "scorm":
        if not enabled:
            raise AppError(403, "SCORM_DISABLED", "SCORM-Pakete sind auf dieser Instanz nicht eingeschaltet.")
        if user is not None and not permissions.has(db, user, "feature.scorm"):
            raise AppError(403, "PERMISSION_DENIED", "SCORM-Pakete sind für dein Konto nicht freigegeben.")
        return "scorm"
    if enabled and user is not None and not permissions.has(db, user, "feature.scorm"):
        enabled = False
    if requested == "html" or not enabled:
        return "html"
    if not (upload_filename or "").lower().endswith(".zip"):
        return "html"
    names = scorm.zip_names(content)
    if not names or scorm.manifest_member(names) is None:
        return "html"
    if page_kind == "html" and any(n.lower() == "index.html" for n in names):
        return "html"
    return "scorm"


def verify_folder(db: Session, folder_id: int | None, user_id: int) -> None:
    """400 ``FOLDER_INVALID``, wenn der Ordner nicht der Person gehört."""
    if folder_id is None:
        return
    ok = db.execute(
        select(Folder.id).where(
            Folder.id == folder_id,
            Folder.user_id == user_id,
            Folder.deleted_at.is_(None),
        )
    ).first()
    if not ok:
        raise AppError(400, "FOLDER_INVALID", "Ordner ungültig.", field="folder_id")


@dataclass
class CreatedPage:
    page: Page
    written: storage.WrittenVersion
    share: PageShare
    # True: öffentlich gewünscht, aber privat angelegt, weil der
    # Datenschutz-Check Material für Lehrkräfte vermutet.
    held_private: bool = False


def create_page(
    db: Session,
    *,
    user_id: int,
    quota_mb: int,
    title: str,
    content: bytes,
    upload_filename: str,
    folder_id: int | None = None,
    is_public: bool = False,
    password: str | None = None,
    source: str = "upload",
    note: str | None = "initial",
    kind: str = "html",
    source_path: Path | None = None,
    limit_bytes: int | None = None,
) -> CreatedPage:
    """Neue Page mit erster Version und Default-``Standard``-Share.

    Die Share bekommt einen zufälligen Slug und den Standard-Ablauf;
    ``is_public`` und ``password`` steuern die Share, nicht die Page.
    Bilder werden zugleich Cover. Der Caller schreibt das Audit und commitet.

    Ausnahme: Vermutet der
    Datenschutz-Check Material für Lehrkräfte (Signal ``teacher``) und soll
    die Share öffentlich **ohne Passwort** sein, wird sie privat angelegt
    (``held_private``). Die Lehrkraft kann sie danach selbst öffentlich
    stellen — es ist ein anderer Ausgangszustand, keine Sperre.
    """
    if source_path is not None:
        # Ergebnis einer Video-Umwandlung (ADR 0013): Das Budget „Uploads je
        # Konto“ hat schon das Original gezählt.
        incoming = source_path.stat().st_size
        if not incoming:
            raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
        storage.check_quota(db, user_id, quota_mb, incoming, budget=False)
    else:
        if not content:
            raise AppError(400, "FILE_EMPTY", "Datei ist leer.", field="file")
        storage.check_quota(db, user_id, quota_mb, len(content))
    verify_folder(db, folder_id, user_id)

    page = Page(user_id=user_id, folder_id=folder_id, title=title.strip())
    db.add(page)
    db.flush()

    written = storage.write_new_version(
        db,
        page,
        content=content,
        upload_filename=upload_filename,
        source=source,
        note=note,
        kind=kind,
        source_path=source_path,
        limit_bytes=limit_bytes,
    )
    if storage.is_image(upload_filename):
        page.cover_filename = f"{written.relative_dir}/{written.entry_file}"

    _level, _hosts, signals = privacy_check.summary(written.privacy_report)
    held_private = bool(is_public and not password and "teacher" in (signals or []))
    share = shares_service.create_default_page_share(
        db, page, is_public=is_public and not held_private, password=password
    )
    return CreatedPage(page=page, written=written, share=share, held_private=held_private)
