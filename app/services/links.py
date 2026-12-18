"""Linksammlung: Adressen, Ordner, Grenzen und Bild-Ablage.


Gemeinsam für die REST-API (``routers/links.py``), den Vorschau-Job
(``services/link_previews.py``), die Sicherung und den Aufräumlauf. Audit
und Commit macht der Aufrufer.

Bilder liegen unter ``uploads/_links/<uuid>/<variante>.webp``. Alle
Varianten bleiben liegen, damit das Umschalten der Bild-Art sofort wirkt
und nichts neu abgerufen wird.
"""
from __future__ import annotations

import base64
import binascii
import io
import os
import re
import shutil
import uuid as uuid_mod
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageOps
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..exceptions import AppError, NotFound, ValidationError
from ..models import Link, LinkFolder, Page, PageShare, User
from ..models.content import LINK_IMAGE_MODES, LINK_VARIANTS
from ..schemas.folder import MAX_FOLDER_DEPTH
from . import settings as settings_repo
from . import shares as shares_service
from . import storage, throttle

LINKS_DIR = "_links"
URL_MAX = 2000
HOST_MAX = 255
TITLE_MAX = 200
NOTE_MAX = 1000
NAME_MAX = 120
BULK_MAX = 20
MAX_PER_ACCOUNT_MIN = 10
MAX_PER_ACCOUNT_MAX = 5000
MAX_PER_ACCOUNT_DEFAULT = 500

# Sicherung: eigene Bilder liegen als base64 in account.json.
# Die Datei darf beim Einspielen höchstens 5 MB haben — deshalb eine feste
# Obergrenze für alle Bilder zusammen; was nicht mehr passt, wird ohne Bild
# gesichert und beim Einspielen neu erzeugt.
EXPORT_IMAGES_MAX_CHARS = 2 * 1024 * 1024
EXPORT_IMAGE_MAX_CHARS = 400 * 1024

IMAGE_SIZE = (640, 360)
ICON_SIZE = (64, 64)
CUSTOM_MAX_BYTES = 5 * 1024 * 1024
CUSTOM_EXT = {".png", ".jpg", ".jpeg", ".webp"}
MAX_IMAGE_PIXELS = 50_000_000

# Reihenfolge bei ``image_mode='auto'``.
AUTO_ORDER = ("shot", "site", "icon")
_MODE_VARIANT = {"screenshot": "shot", "site": "site", "icon": "icon", "custom": "custom"}

_CONTROL_RE = re.compile(r"[\x00-\x20\x7f]")
_SHARE_PATH_RE = re.compile(r"^/p/([^/?#]+)")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# --- Schalter und Grenzen ------------------------------------------------------

def is_enabled(db: Session) -> bool:
    """Schalter ``links_enabled`` (Instanz, je Gruppe abschaltbar; Vorgabe aus)."""
    return bool(settings_repo.get_scalar(db, "links_enabled", False))


def ensure_enabled(db: Session) -> None:
    if not is_enabled(db):
        raise AppError(403, "LINKS_DISABLED", "Die Linksammlung ist auf dieser Instanz ausgeschaltet.")


def max_per_account(db: Session) -> int:
    try:
        value = int(settings_repo.get_scalar(db, "links_max_per_account", MAX_PER_ACCOUNT_DEFAULT))
    except (TypeError, ValueError):
        value = MAX_PER_ACCOUNT_DEFAULT
    return max(MAX_PER_ACCOUNT_MIN, min(MAX_PER_ACCOUNT_MAX, value))


def count_active(db: Session, user_id: int) -> int:
    return int(
        db.execute(
            select(func.count()).select_from(Link).where(
                Link.user_id == user_id, Link.deleted_at.is_(None)
            )
        ).scalar_one()
    )


def ensure_capacity(db: Session, user_id: int, extra: int = 1) -> None:
    """409 ``LINK_LIMIT_REACHED``, wenn ``extra`` weitere Links nicht mehr passen."""
    limit = max_per_account(db)
    if count_active(db, user_id) + extra > limit:
        raise AppError(
            409,
            "LINK_LIMIT_REACHED",
            f"Die Linksammlung fasst höchstens {limit} Links je Konto. "
            "Lösche zuerst Links, die du nicht mehr brauchst.",
        )


# --- Adresse ---------------------------------------------------------------------

def normalize_url(raw: str, field: str = "url") -> tuple[str, str]:
    """Adresse prüfen → ``(url, host)``.

    Nur ``http``/``https`` mit Hostname, ohne Zugangsdaten in der Adresse.
    Ob das Ziel im öffentlichen Netz liegt, prüft nicht die App, sondern der
    Netzfilter des Renderers beim Abruf.
    """
    url = (raw or "").strip()
    if not url:
        raise ValidationError("Bitte eine Adresse eingeben.", field=field)
    if "://" not in url and not url.lower().startswith(("javascript:", "data:", "file:", "mailto:")):
        url = "https://" + url  # „example.org/seite“ ist gemeint wie getippt
    if len(url) > URL_MAX:
        raise ValidationError(f"Die Adresse ist zu lang (höchstens {URL_MAX} Zeichen).", field=field)
    if _CONTROL_RE.search(url):
        raise ValidationError("Die Adresse enthält Leerzeichen oder Steuerzeichen.", field=field)
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        _ = parts.port  # ungültiger Port wirft ValueError
    except ValueError as exc:
        raise ValidationError("Das ist keine gültige Adresse.", field=field) from exc
    if parts.scheme.lower() not in ("http", "https"):
        raise ValidationError(
            "Nur Adressen mit http:// oder https:// lassen sich speichern.", field=field
        )
    if not host or len(host) > HOST_MAX:
        raise ValidationError("Das ist keine gültige Adresse.", field=field)
    if parts.username is not None or parts.password is not None:
        raise ValidationError(
            "Adressen mit Benutzername oder Passwort lassen sich nicht speichern.", field=field
        )
    # Schema klein schreiben — die Prüfregel der Datenbank verlangt es.
    url = parts.scheme.lower() + url[len(parts.scheme):]
    return url, host


def clean_text(value: str | None, limit: int, *, single_line: bool = True) -> str | None:
    """Leerraum säubern und kürzen; leer wird ``None``."""
    text = " ".join((value or "").split()) if single_line else (value or "").strip()
    return text[:limit] or None


# --- Eigene Seiten ---------------------------------------------------

def _own_hosts(db: Session) -> set[str]:
    hosts = (settings_repo.get_scalar(db, key, "") for key in ("share_host", "pages_host"))
    return {str(host).strip().lower() for host in hosts if host}


def internal_page(db: Session, user_id: int, url: str) -> Page | None:
    """Seite dieser Instanz, auf die ``url`` zeigt — wenn ihr Bild gezeigt werden darf.

    Erlaubt: die Seite gehört dem Konto, oder die Freigabe ist öffentlich,
    ohne Passwort, nicht abgelaufen und nicht gesperrt.
    """
    parts = urlsplit(url)
    if (parts.hostname or "").lower() not in _own_hosts(db):
        return None
    match = _SHARE_PATH_RE.match(parts.path or "")
    if match is None:
        return None
    share: PageShare | None = shares_service.find_page_share_by_slug(db, match.group(1))
    if share is None:
        return None
    page = db.get(Page, share.page_id)
    if page is None or page.deleted_at is not None:
        return None
    if page.user_id == user_id:
        return page
    expired = share.expires_at is not None and share.expires_at <= _now()
    if share.is_public and not share.password_hash and not share.blocked_at and not expired:
        return page
    return None


# --- Ordner ----------------------------------------------------------------------

def own_folder(db: Session, user_id: int, fid: int, *, trashed: bool = False) -> LinkFolder:
    """Eigener Link-Ordner — sonst 404. ``trashed``: nur aus dem Papierkorb."""
    stmt = select(LinkFolder).where(LinkFolder.id == fid, LinkFolder.user_id == user_id)
    stmt = stmt.where(
        LinkFolder.deleted_at.is_not(None) if trashed else LinkFolder.deleted_at.is_(None)
    )
    folder = db.execute(stmt).scalar_one_or_none()
    if folder is None:
        raise NotFound("link_folder", "Ordner nicht gefunden.")
    return folder


def _parents(db: Session, user_id: int) -> dict[int, int | None]:
    return dict(
        db.execute(
            select(LinkFolder.id, LinkFolder.parent_id).where(
                LinkFolder.user_id == user_id, LinkFolder.deleted_at.is_(None)
            )
        ).all()
    )


def depth_of(parents: dict[int, int | None], fid: int | None) -> int:
    """Tiefe eines Ordners (oberste Ebene = 0, ``None`` = -1)."""
    depth = -1
    seen: set[int] = set()
    cur = fid
    while cur is not None:
        if cur in seen:
            raise AppError(500, "FOLDER_CYCLE_DETECTED", "Ordnerstruktur defekt.")
        seen.add(cur)
        depth += 1
        cur = parents.get(cur)
    return depth


def subtree_ids(parents: dict[int, int | None], root_id: int) -> list[int]:
    """``root_id`` und alle Nachfahren (aus der Eltern-Tabelle)."""
    children: dict[int | None, list[int]] = {}
    for fid, parent in parents.items():
        children.setdefault(parent, []).append(fid)
    out, stack = [root_id], [root_id]
    while stack:
        for child in children.get(stack.pop(), []):
            out.append(child)
            stack.append(child)
    return out


def _subtree_height(parents: dict[int, int | None], root_id: int) -> int:
    ids = set(subtree_ids(parents, root_id))
    base = depth_of(parents, root_id)
    return max(depth_of(parents, fid) for fid in ids) - base


def create_folder(db: Session, user_id: int, name: str, parent_id: int | None) -> LinkFolder:
    if parent_id is not None:
        own_folder(db, user_id, parent_id)
        if depth_of(_parents(db, user_id), parent_id) + 1 >= MAX_FOLDER_DEPTH:
            raise AppError(
                400, "FOLDER_DEPTH_EXCEEDED",
                f"Maximale Ordner-Tiefe von {MAX_FOLDER_DEPTH} Ebenen erreicht.",
            )
    folder = LinkFolder(user_id=user_id, parent_id=parent_id, name=name.strip())
    db.add(folder)
    db.flush()
    return folder


def move_folder(db: Session, folder: LinkFolder, parent_id: int | None) -> None:
    if parent_id is not None:
        if parent_id == folder.id:
            raise AppError(400, "FOLDER_INVALID_PARENT", "Ein Ordner kann nicht in sich selbst liegen.")
        own_folder(db, folder.user_id, parent_id)
        parents = _parents(db, folder.user_id)
        if parent_id in set(subtree_ids(parents, folder.id)):
            raise AppError(
                400, "FOLDER_CYCLE",
                "Ein Ordner kann nicht in einen seiner Unterordner verschoben werden.",
            )
        if depth_of(parents, parent_id) + 1 + _subtree_height(parents, folder.id) >= MAX_FOLDER_DEPTH:
            raise AppError(
                400, "FOLDER_DEPTH_EXCEEDED",
                f"Verschieben würde die maximale Tiefe von {MAX_FOLDER_DEPTH} Ebenen überschreiten.",
            )
    folder.parent_id = parent_id
    folder.updated_at = _now()


def trash_folder(db: Session, folder: LinkFolder) -> tuple[int, int]:
    """Ordner mit Unterordnern und Links in den Papierkorb → ``(Ordner, Links)``.

    Alle bekommen denselben Zeitstempel; daran erkennt ``restore_folder``,
    was zusammen gelöscht wurde.
    """
    ids = subtree_ids(_parents(db, folder.user_id), folder.id)
    now = _now()
    links = db.execute(
        Link.__table__.update()
        .where(Link.folder_id.in_(ids), Link.user_id == folder.user_id, Link.deleted_at.is_(None))
        .values(deleted_at=now)
    )
    db.execute(
        LinkFolder.__table__.update().where(LinkFolder.id.in_(ids)).values(deleted_at=now)
    )
    return len(ids), int(links.rowcount or 0)


def _trashed_subtree(db: Session, folder: LinkFolder) -> list[int]:
    """Ordner des Teilbaums, die im selben Zug gelöscht wurden."""
    rows = db.execute(
        select(LinkFolder.id, LinkFolder.parent_id).where(
            LinkFolder.user_id == folder.user_id, LinkFolder.deleted_at == folder.deleted_at
        )
    ).all()
    return subtree_ids(dict(rows), folder.id)


def restore_folder(db: Session, folder: LinkFolder) -> tuple[int, int]:
    """Ordner samt Inhalt zurückholen → ``(Ordner, Links)``."""
    stamp = folder.deleted_at
    ids = _trashed_subtree(db, folder)
    link_count = int(
        db.execute(
            select(func.count()).select_from(Link).where(
                Link.folder_id.in_(ids), Link.deleted_at == stamp
            )
        ).scalar_one()
    )
    ensure_capacity(db, folder.user_id, link_count)
    if folder.parent_id is not None:
        parent = db.get(LinkFolder, folder.parent_id)
        if parent is None or parent.deleted_at is not None:
            folder.parent_id = None  # der alte Platz ist weg: oberste Ebene
    db.flush()
    db.execute(
        Link.__table__.update()
        .where(Link.folder_id.in_(ids), Link.deleted_at == stamp)
        .values(deleted_at=None)
    )
    db.execute(
        LinkFolder.__table__.update().where(LinkFolder.id.in_(ids)).values(deleted_at=None)
    )
    return len(ids), link_count


def purge_folder(db: Session, folder: LinkFolder) -> list[uuid_mod.UUID]:
    """Ordner endgültig löschen. Liefert die UUIDs der Links für ``remove_files``."""
    rows = db.execute(
        select(LinkFolder.id, LinkFolder.parent_id).where(LinkFolder.user_id == folder.user_id)
    ).all()
    ids = subtree_ids(dict(rows), folder.id)
    uuids = list(db.execute(select(Link.uuid).where(Link.folder_id.in_(ids))).scalars().all())
    db.delete(folder)  # Unterordner und Links fallen über die Fremdschlüssel weg
    db.flush()
    return uuids


# --- Links -----------------------------------------------------------------------

def own_link(db: Session, user_id: int, lid: int, *, trashed: bool | None = False) -> Link:
    """Eigener Link — sonst 404. ``trashed=None``: egal, ob im Papierkorb."""
    stmt = select(Link).where(Link.id == lid, Link.user_id == user_id)
    if trashed is True:
        stmt = stmt.where(Link.deleted_at.is_not(None))
    elif trashed is False:
        stmt = stmt.where(Link.deleted_at.is_(None))
    link = db.execute(stmt).scalar_one_or_none()
    if link is None:
        raise NotFound("link", "Link nicht gefunden.")
    return link


def next_position(db: Session, user_id: int, folder_id: int | None) -> int:
    stmt = select(func.max(Link.position)).where(
        Link.user_id == user_id, Link.deleted_at.is_(None)
    )
    stmt = stmt.where(Link.folder_id.is_(None) if folder_id is None else Link.folder_id == folder_id)
    current = db.execute(stmt).scalar_one()
    return 0 if current is None else int(current) + 1


def _apply_target(db: Session, link: Link) -> None:
    """Nach neuer Adresse: eigene Seite erkennen, Vorschau einreihen."""
    page = internal_page(db, link.user_id, link.url)
    link.internal_page_id = page.id if page is not None else None
    link.fetched_title = clean_text(page.title, TITLE_MAX) if page is not None else None
    link.preview_attempts = 0
    link.preview_state = "ready" if page is not None else "pending"
    link.preview_updated_at = _now() if page is not None else None


def create_link(
    db: Session,
    user: User,
    *,
    url: str,
    title: str | None = None,
    note: str | None = None,
    folder_id: int | None = None,
    image_mode: str = "auto",
    count_budget: bool = True,
    check_capacity: bool = True,
) -> Link:
    """Legt einen Link an (``flush``, kein Commit).

    Zählt gegen ``budget_links`` und die Obergrenze je Konto; die Sicherung
    schaltet beides ab.
    """
    clean_url, host = normalize_url(url)
    if folder_id is not None:
        own_folder(db, user.id, folder_id)
    if check_capacity:
        ensure_capacity(db, user.id)
    if count_budget:
        throttle.hit_budget(db, "budget_links", user)
    link = Link(
        user_id=user.id,
        folder_id=folder_id,
        url=clean_url,
        host=host,
        title=clean_text(title, TITLE_MAX),
        note=clean_text(note, NOTE_MAX, single_line=False),
        position=next_position(db, user.id, folder_id),
        image_mode=image_mode if image_mode in LINK_IMAGE_MODES else "auto",
        variants=[],
    )
    _apply_target(db, link)
    db.add(link)
    db.flush()
    return link


def change_url(db: Session, user: User, link: Link, url: str) -> bool:
    """Neue Adresse setzen. ``True``, wenn sie sich geändert hat.

    Erzeugte Bilder und der geholte Titel gehören zur alten Adresse und
    werden verworfen; ein eigenes Bild bleibt.
    """
    clean_url, host = normalize_url(url)
    if clean_url == link.url:
        return False
    throttle.hit_budget(db, "budget_links", user)
    link.url, link.host = clean_url, host
    drop_generated(link)
    _apply_target(db, link)
    return True


def request_refresh(db: Session, user: User, link: Link) -> None:
    """„Vorschaubild neu erzeugen“: wieder einreihen."""
    throttle.hit_budget(db, "budget_links", user)
    _apply_target(db, link)


def trash_link(link: Link) -> None:
    link.deleted_at = _now()


def restore_link(db: Session, link: Link) -> None:
    ensure_capacity(db, link.user_id)
    if link.folder_id is not None:
        folder = db.get(LinkFolder, link.folder_id)
        if folder is None or folder.deleted_at is not None:
            link.folder_id = None  # der Ordner liegt selbst im Papierkorb
    link.deleted_at = None
    link.position = next_position(db, link.user_id, link.folder_id)


def search_filter(q: str):
    needle = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return or_(
        Link.title.ilike(needle, escape="\\"),
        Link.fetched_title.ilike(needle, escape="\\"),
        Link.note.ilike(needle, escape="\\"),
        Link.host.ilike(needle, escape="\\"),
    )


# --- Bilder ----------------------------------------------------------------------

def link_dir(link_uuid: uuid_mod.UUID | str) -> Path:
    return storage.UPLOAD_ROOT / LINKS_DIR / str(link_uuid)


def variant_path(link: Link, variant: str) -> Path:
    if variant not in LINK_VARIANTS:
        raise ValueError(variant)
    return link_dir(link.uuid) / f"{variant}.webp"


def shown_variant(link: Link) -> str | None:
    """Welche Bild-Variante die Kachel zeigt — nach ``image_mode`` und Bestand.

    Eine gewählte Art, die es (noch) nicht gibt, fällt auf ``auto`` zurück,
    damit die Kachel nicht leer bleibt.
    """
    have = set(link.variants or [])
    wanted = _MODE_VARIANT.get(link.image_mode)
    if wanted in have:
        return wanted
    if link.image_mode == "icon":
        return None  # Symbol gewählt, aber kein Favicon: Kachel ohne Bild
    for variant in AUTO_ORDER:
        if variant in have:
            return variant
    return "custom" if "custom" in have else None


def to_webp(data: bytes, *, size: tuple[int, int], top: bool, pad: bool = False) -> bytes:
    """Bild-Bytes → WebP in ``size``. ``pad``: einpassen statt zuschneiden (Favicon)."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > MAX_IMAGE_PIXELS:
                raise ValueError("zu groß")
            image.seek(0)
            image = ImageOps.exif_transpose(image)
            rgba = image.convert("RGBA")
            background = Image.new("RGB", rgba.size, (255, 255, 255))
            background.paste(rgba, mask=rgba.getchannel("A"))
            if pad:
                fitted = ImageOps.pad(
                    background, size, method=Image.Resampling.LANCZOS, color=(255, 255, 255)
                )
            else:
                fitted = ImageOps.fit(
                    background, size, method=Image.Resampling.LANCZOS,
                    centering=(0.5, 0.0 if top else 0.5),
                )
            out = io.BytesIO()
            fitted.save(out, format="WEBP", quality=80, method=4)
            return out.getvalue()
    except Exception as exc:
        raise ValueError("Bild unlesbar.") from exc


def store_variant(link: Link, variant: str, webp: bytes) -> None:
    target = variant_path(link, variant)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(webp)
    os.replace(tmp, target)  # nie ein halbes Bild ausliefern
    if variant not in (link.variants or []):
        link.variants = [*(link.variants or []), variant]


def drop_variant(link: Link, variant: str) -> None:
    variant_path(link, variant).unlink(missing_ok=True)
    link.variants = [v for v in (link.variants or []) if v != variant]


def drop_generated(link: Link) -> None:
    for variant in ("shot", "site", "icon"):
        drop_variant(link, variant)


def save_custom(link: Link, content: bytes, filename: str) -> None:
    ext = Path((filename or "").strip()).suffix.lower()
    if ext not in CUSTOM_EXT:
        raise AppError(415, "IMAGE_TYPE_NOT_ALLOWED", "Das Bild muss PNG, JPG oder WebP sein.")
    if len(content) > CUSTOM_MAX_BYTES:
        raise AppError(413, "IMAGE_TOO_LARGE", "Das Bild ist zu groß (höchstens 5 MB).")
    try:
        webp = to_webp(content, size=IMAGE_SIZE, top=False)
    except ValueError as exc:
        raise AppError(415, "IMAGE_UNREADABLE", "Das Bild lässt sich nicht lesen.") from exc
    store_variant(link, "custom", webp)
    link.image_mode = "custom"
    link.preview_updated_at = _now()


def remove_custom(link: Link) -> None:
    drop_variant(link, "custom")
    if link.image_mode == "custom":
        link.image_mode = "auto"
    link.preview_updated_at = _now()


def image_path(db: Session, link: Link) -> Path | None:
    """Datei, die die Kachel zeigt, oder ``None`` (Kachel mit Symbol)."""
    if link.internal_page_id is not None and link.image_mode in ("auto", "screenshot"):
        # Bei jedem Abruf neu prüfen: Die Freigabe kann inzwischen privat sein.
        page = internal_page(db, link.user_id, link.url)
        if page is not None and page.id == link.internal_page_id and page.preview_state == "ready":
            from . import previews  # spät: previews importiert storage

            path = previews.preview_path(page)
            if path.is_file():
                return path
    variant = shown_variant(link)
    if variant is None:
        return None
    path = variant_path(link, variant)
    return path if path.is_file() else None


def remove_files(uuids) -> int:
    """Bild-Verzeichnisse endgültig löschen. Nach dem Commit aufrufen."""
    root = (storage.UPLOAD_ROOT / LINKS_DIR).resolve()
    removed = 0
    for link_uuid in uuids:
        path = link_dir(link_uuid).resolve()
        if path.parent != root or not path.is_dir():
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed += 1
    return removed


# --- Sicherung des Kontos (services/backups.py, backup_import.py) --------------

def export_data(db: Session, user_id: int) -> dict:
    """Linksammlung für ``account.json``: Ordnerbaum und Links, ohne Papierkorb.

    Erzeugte Bilder fehlen (sie entstehen nach dem Einspielen neu), eigene
    Bilder liegen bei, solange ``EXPORT_IMAGES_MAX_CHARS`` reicht.
    """
    folders = db.execute(
        select(LinkFolder)
        .where(LinkFolder.user_id == user_id, LinkFolder.deleted_at.is_(None))
        .order_by(LinkFolder.id)
    ).scalars().all()
    known = {f.id for f in folders}
    links = db.execute(
        select(Link)
        .where(Link.user_id == user_id, Link.deleted_at.is_(None))
        .order_by(Link.folder_id, Link.position, Link.id)
    ).scalars().all()
    budget = EXPORT_IMAGES_MAX_CHARS
    items: list[dict] = []
    for link in links:
        item = {
            "url": link.url,
            "title": link.title,
            "note": link.note,
            "folder": link.folder_id if link.folder_id in known else None,
            "position": int(link.position or 0),
            "image_mode": link.image_mode,
        }
        if "custom" in (link.variants or []):
            encoded = _encode_custom(link)
            if encoded is not None and len(encoded) <= min(budget, EXPORT_IMAGE_MAX_CHARS):
                item["image"] = encoded
                budget -= len(encoded)
        if item["image_mode"] == "custom" and "image" not in item:
            item["image_mode"] = "auto"
        items.append(item)
    return {
        "folders": [
            {"id": f.id, "parent": f.parent_id if f.parent_id in known else None, "name": f.name}
            for f in folders
        ],
        "items": items,
    }


def _encode_custom(link: Link) -> str | None:
    try:
        return base64.b64encode(variant_path(link, "custom").read_bytes()).decode("ascii")
    except OSError:
        return None


def import_data(
    db: Session, user: User, folders: list[dict], items: list[dict], *, wrapper: str | None
) -> tuple[int, int]:
    """Gesicherte Linksammlung anlegen → ``(Ordner, Links)``. Kein Commit.

    ``wrapper``: Name eines neuen Ordners, in den alles kommt (Einspielen in
    ein Konto, das schon Inhalte hat). Die Obergrenze je Konto und das Budget
    halten das Einspielen nicht auf. Ungültige Einträge werden übersprungen.
    """
    if not folders and not items:
        return 0, 0
    parents = {f["id"]: f.get("parent") for f in folders}
    names = {f["id"]: f["name"] for f in folders}

    def depth(fid: int) -> int:
        seen, cur, d = set(), fid, 0
        while parents.get(cur) is not None and parents[cur] in parents:
            if cur in seen:
                return MAX_FOLDER_DEPTH  # Kreis: wie „zu tief“ behandeln
            seen.add(cur)
            cur, d = parents[cur], d + 1
        return d

    depths = {fid: depth(fid) for fid in parents}
    base_id: int | None = None
    offset = 0
    created_folders = 0
    if wrapper:
        base = LinkFolder(user_id=user.id, parent_id=None, name=wrapper[:NAME_MAX])
        db.add(base)
        db.flush()
        base_id, offset, created_folders = base.id, 1, 1
    new_ids: dict[int, int] = {}
    for fid in sorted(parents, key=lambda i: (depths[i], i)):
        if depths[fid] + offset >= MAX_FOLDER_DEPTH:
            continue  # zu tief: Links daraus landen eine Ebene höher (siehe unten)
        parent = parents.get(fid)
        folder = LinkFolder(
            user_id=user.id,
            parent_id=new_ids.get(parent, base_id) if parent is not None else base_id,
            name=(str(names[fid]).strip() or "Ordner")[:NAME_MAX],
        )
        db.add(folder)
        db.flush()
        new_ids[fid] = folder.id
        created_folders += 1

    def target(fid) -> int | None:
        cur, seen = fid, set()
        while cur is not None and cur not in new_ids and cur not in seen:
            seen.add(cur)  # Kreis in einer beschädigten Sicherung: nicht hängen bleiben
            cur = parents.get(cur)
        return new_ids.get(cur, base_id)

    created_links = 0
    for item in items:
        try:
            clean_url, host = normalize_url(item.get("url") or "")
        except ValidationError:
            continue
        mode = item.get("image_mode") or "auto"
        link = Link(
            user_id=user.id,
            folder_id=target(item.get("folder")),
            url=clean_url,
            host=host,
            title=clean_text(item.get("title"), TITLE_MAX),
            note=clean_text(item.get("note"), NOTE_MAX, single_line=False),
            position=int(item.get("position") or 0),
            image_mode=mode if mode in LINK_IMAGE_MODES else "auto",
            variants=[],
        )
        _apply_target(db, link)
        db.add(link)
        db.flush()
        image = item.get("image")
        stored = False
        if isinstance(image, str) and image:
            try:
                webp = to_webp(base64.b64decode(image, validate=True), size=IMAGE_SIZE, top=False)
                store_variant(link, "custom", webp)
                stored = True
            except (binascii.Error, ValueError, OSError):
                stored = False
        if link.image_mode == "custom" and not stored:
            link.image_mode = "auto"
        created_links += 1
    db.flush()
    return created_folders, created_links
