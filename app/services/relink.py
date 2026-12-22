"""Links zwischen Seiten aus einem Paket auf die eigenen Kopien umbiegen.

Beim Senden (Postkorb) oder Exportieren merkt sich das Paket je Seite die
alten Slugs (``origin.slugs``) und oben die Hosts der Quell-Instanz
(``source``). Der Import speichert beides an der neuen Seite
(``pages.origin_slugs``/``origin_hosts``, Migration 0034) und schreibt
**nichts** um. Erst „Links reparieren“ legt je betroffener Seite eine neue
Version an, in der die Links auf die öffentlichen Freigaben der eigenen
Kopien zeigen; das Original bleibt als ältere Version zurückholbar.

Erkannt wird im Text aller ``.html``/``.htm``-Dateien der aktiven Version
(Attribute und Skripte):

- ``https://<quell-host>/p/<alt>`` — nur, wenn der Host ein Quell-Host ist;
- wurzelrelativ ``/p/<alt>`` — nur direkt nach ``"``, ``'``, `````, ``(``,
  ``=`` oder Leerraum (sonst wäre ``https://fremd.de/foo/p/abc`` ein Treffer).

``/f/…`` (Ordner) bleibt immer unverändert. SCORM-Seiten sind Ziel, ihre
eigenen Dateien werden nie umgeschrieben. Seiten ohne Herkunft
(hochgeladen, MCP, Partner-Apps, Altpakete) werden nicht angefasst.
Eingespielte Sicherungen haben seit 0.11.0 eine Herkunft; ältere Sicherungen bekommen sie beim
Einspielen aus ``backup.instance`` und ``account.json``.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..exceptions import NotFound
from ..models import Folder, Page, PageShare
from ..schemas.import_zip import LinkReport
from . import settings as settings_repo

SLUG_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
HOST_RE = re.compile(r"^[a-z0-9.-]+(:\d+)?$")
MAX_SLUGS_PER_PAGE = 50
MAX_HOSTS = 4
MAX_HOST_LEN = 253
# Größere HTML-Dateien werden nicht durchsucht (Schutz vor sehr großen Dateien).
MAX_SCAN_BYTES = 10 * 1024 * 1024
HTML_SUFFIXES = (".html", ".htm")

LINK_RE = re.compile(
    r"(?:https?://(?P<host>[A-Za-z0-9.-]+(?::\d+)?))?"
    r"/p/(?P<slug>[A-Za-z0-9_-]{1,64})"
    r"(?=[/?#\"'`\s<>)\\]|$)"
)
# Zeichen, nach denen ein wurzelrelativer Link stehen darf.
_RELATIVE_PREFIX = set("\"'`(=") | set(" \t\r\n\f\v")


# --- Manifest-Angaben prüfen (Eingabe aus fremden Paketen) ---------------------

def clean_slugs(raw: Any) -> list[str] | None:
    """``origin`` einer Paket-Seite → gültige Slug-Liste; ``None`` ohne Herkunft.

    Nachsichtig: Ungültiges wird verworfen, nie ein Abbruch. Mehr als
    ``MAX_SLUGS_PER_PAGE`` werden abgeschnitten.
    """
    if not isinstance(raw, dict):
        return None
    slugs = raw.get("slugs")
    if not isinstance(slugs, list):
        return None
    out: list[str] = []
    for s in slugs:
        if isinstance(s, str) and SLUG_RE.match(s) and s not in out:
            out.append(s)
            if len(out) >= MAX_SLUGS_PER_PAGE:
                break
    return out


def clean_hosts(raw: Any) -> list[str]:
    """``source`` des Manifests → gültige Hosts (klein geschrieben)."""
    if not isinstance(raw, dict):
        return []
    out: list[str] = []
    for key in ("pages_host", "share_host"):
        value = raw.get(key)
        if not isinstance(value, str):
            continue
        host = value.strip().lower()
        if host and len(host) <= MAX_HOST_LEN and HOST_RE.match(host) and host not in out:
            out.append(host)
    return out[:MAX_HOSTS]


def source_block(db: Session) -> dict:
    """``source`` fürs Manifest: die Hosts dieser Instanz."""
    values = settings_repo.get_many(db, ["pages_host", "share_host"])
    return {
        "pages_host": _scalar(values.get("pages_host")) or "",
        "share_host": _scalar(values.get("share_host")) or "",
    }


def _scalar(value: Any) -> str:
    if isinstance(value, dict) and "v" in value:
        value = value["v"]
    return str(value or "").strip().lower()


def page_slugs(db: Session, page_ids: Iterable[int]) -> dict[int, list[str]]:
    """Alle nicht gelöschten Slugs und Custom-Slugs je Seite (für den Export)."""
    ids = list(page_ids)
    if not ids:
        return {}
    rows = db.execute(
        select(PageShare.page_id, PageShare.slug, PageShare.custom_slug)
        .where(PageShare.page_id.in_(ids), PageShare.deleted_at.is_(None))
        .order_by(PageShare.page_id, PageShare.created_at, PageShare.id)
    ).all()
    out: dict[int, list[str]] = {}
    for page_id, slug, custom in rows:
        bucket = out.setdefault(page_id, [])
        for s in (custom, slug):
            if s and s not in bucket and len(bucket) < MAX_SLUGS_PER_PAGE:
                bucket.append(s)
    return out


# --- Erkennung -------------------------------------------------------------------

@dataclass
class _Context:
    """Zuordnung für ein Konto — einmal je Lauf aufgebaut."""

    own_pages_host: str
    # alter Slug → Kandidaten (eigene, nicht gelöschte Seiten mit Herkunft)
    by_old_slug: dict[str, list[Page]]
    # Seite → primärer öffentlicher Slug (älteste lebende öffentliche Freigabe)
    public_slug: dict[int, str]
    # aktuelle, lebende Slugs aller eigenen Seiten (Idempotenz)
    own_live_slugs: set[str]


@dataclass
class _Hit:
    start: int
    end: int
    kind: str  # repairable | private_target | external
    replacement: str | None = None


@dataclass
class PageScan:
    page_id: int
    repairable: int = 0
    private_targets: int = 0
    external: int = 0
    # relativer Pfad → neuer Text (nur bei ``rewrite=True``)
    rewritten: dict[str, bytes] = field(default_factory=dict)


def _origin_pages(db: Session, user_id: int) -> list[Page]:
    return list(
        db.execute(
            select(Page).where(
                Page.user_id == user_id,
                Page.deleted_at.is_(None),
                Page.origin_slugs.is_not(None),
                # Vorlagen ändern nur über „Mein Wissen“ (ADR 0015).
                Page.is_template.is_(False),
            ).order_by(Page.id)
        ).scalars().all()
    )


def _build_context(db: Session, user_id: int, origin_pages: list[Page]) -> _Context:
    by_old: dict[str, list[Page]] = {}
    for p in origin_pages:
        for s in p.origin_slugs or []:
            by_old.setdefault(s, []).append(p)

    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(PageShare)
        .join(Page, Page.id == PageShare.page_id)
        .where(
            PageShare.user_id == user_id,
            PageShare.deleted_at.is_(None),
            Page.deleted_at.is_(None),
        )
        .order_by(PageShare.page_id, PageShare.created_at, PageShare.id)
    ).scalars().all()
    public_slug: dict[int, str] = {}
    live: set[str] = set()
    for s in rows:
        live.add(s.slug)
        if s.custom_slug:
            live.add(s.custom_slug)
        expired = s.expires_at is not None and s.expires_at <= now
        if s.is_public and not expired and s.page_id not in public_slug:
            public_slug[s.page_id] = s.custom_slug or s.slug

    own_pages_host = settings_repo.get_scalar(db, "pages_host", "") or ""
    return _Context(
        own_pages_host=str(own_pages_host).strip().lower(),
        by_old_slug=by_old,
        public_slug=public_slug,
        own_live_slugs=live,
    )


def _pick_target(candidates: list[Page], source: Page) -> Page:
    """Mehrere eigene Seiten mit demselben alten Slug (z. B. zweimal dieselbe
    Sendung angenommen): die ID-nächste gewinnt — Seiten eines Imports
    bekommen fortlaufende IDs, so zeigt jede Kopie auf ihre Geschwister."""
    return min(candidates, key=lambda p: (abs(p.id - source.id), p.id))


def _scan_text(
    text: str, source: Page, ctx: _Context, only_targets: set[int] | None = None
) -> list[_Hit]:
    """``only_targets``: nur Links auf diese eigenen Seiten betrachten; alle
    anderen bleiben unerwähnt (sofortiges Umbiegen mitgeschickter Videos)."""
    hits: list[_Hit] = []
    source_hosts = set(source.origin_hosts or [])
    for m in LINK_RE.finditer(text):
        host = (m.group("host") or "").lower()
        slug = m.group("slug")
        if not host:
            before = text[m.start() - 1] if m.start() > 0 else ""
            if before not in _RELATIVE_PREFIX:
                continue
        candidates = ctx.by_old_slug.get(slug)
        target = _pick_target(candidates, source) if candidates else None
        if only_targets is not None and (target is None or target.id not in only_targets):
            continue
        if slug in ctx.own_live_slugs:
            # Zeigt schon auf eine eigene Freigabe (Idempotenz) — außer ein
            # absoluter Link auf die alte Instanz, deren Slug hier frei war und
            # deshalb blieb (Sicherung von einer anderen Instanz):
            # Dann stimmt nur der Host nicht.
            stale_host = (
                host
                and host in source_hosts
                and host != ctx.own_pages_host
                and target is not None
            )
            if not stale_host:
                continue
        if host:
            if target is not None and host in set(target.origin_hosts or []):
                pass
            elif host in source_hosts:
                hits.append(_Hit(m.start(), m.end(), "external"))
                continue
            else:
                continue
        elif target is None:
            hits.append(_Hit(m.start(), m.end(), "external"))
            continue
        new_slug = ctx.public_slug.get(target.id)
        if new_slug is None:
            hits.append(_Hit(m.start(), m.end(), "private_target"))
            continue
        if host and ctx.own_pages_host:
            replacement = f"https://{ctx.own_pages_host}/p/{new_slug}"
        else:
            replacement = f"/p/{new_slug}"
        hits.append(_Hit(m.start(), m.end(), "repairable", replacement))
    return hits


def _html_files(vdir: Path) -> list[Path]:
    if not vdir.is_dir():
        return []
    out = []
    for p in sorted(vdir.rglob("*")):
        if p.is_file() and not p.is_symlink() and p.suffix.lower() in HTML_SUFFIXES:
            out.append(p)
    return out


def _scan_page(
    page: Page, ctx: _Context, *, rewrite: bool, only_targets: set[int] | None = None
) -> PageScan:
    from . import storage  # spät: storage ruft refresh_page auf

    result = PageScan(page_id=page.id)
    if (page.kind or "html") == "scorm" or page.origin_slugs is None:
        return result
    vdir = storage.active_version_dir(page)
    for path in _html_files(vdir):
        try:
            if path.stat().st_size > MAX_SCAN_BYTES:
                continue
            raw = path.read_bytes()
        except OSError:
            continue
        # surrogateescape: unveränderte Bytes bleiben exakt erhalten.
        text = raw.decode("utf-8", "surrogateescape")
        hits = _scan_text(text, page, ctx, only_targets)
        repl = [h for h in hits if h.kind == "repairable"]
        result.repairable += len(repl)
        result.private_targets += sum(1 for h in hits if h.kind == "private_target")
        result.external += sum(1 for h in hits if h.kind == "external")
        if rewrite and repl:
            parts: list[str] = []
            pos = 0
            for h in repl:
                parts.append(text[pos:h.start])
                parts.append(h.replacement or "")
                pos = h.end
            parts.append(text[pos:])
            new_text = "".join(parts)
            result.rewritten[path.relative_to(vdir).as_posix()] = new_text.encode(
                "utf-8", "surrogateescape"
            )
    return result


# --- Zählen ------------------------------------------------------------------------

def scan_user(db: Session, user_id: int) -> dict[int, PageScan]:
    """Zählt die Links aller eigenen Seiten mit Herkunft; setzt ``relink_pending``."""
    pages = _origin_pages(db, user_id)
    if not pages:
        return {}
    ctx = _build_context(db, user_id, pages)
    out: dict[int, PageScan] = {}
    for p in pages:
        scan = _scan_page(p, ctx, rewrite=False)
        out[p.id] = scan
        if p.relink_pending != scan.repairable:
            p.relink_pending = scan.repairable
    return out


def refresh_page(db: Session, page: Page) -> None:
    """``relink_pending`` einer Seite nach einer neuen Version neu zählen."""
    if page.origin_slugs is None:
        return
    db.flush()
    ctx = _build_context(db, page.user_id, _origin_pages(db, page.user_id))
    page.relink_pending = _scan_page(page, ctx, rewrite=False).repairable


def refresh_user(db: Session, user_id: int) -> None:
    """Nach Löschen/Wiederherstellen/Freigabe-Änderung: alle Seiten mit Herkunft
    eines Kontos neu zählen (ein Ziel kann dazukommen oder wegfallen).
    Gelöschte Seiten stehen danach auf 0, damit kein Zähler hängen bleibt."""
    db.flush()
    if not has_origin_pages(db, user_id):
        return
    scan_user(db, user_id)
    stale = db.execute(
        select(Page).where(
            Page.user_id == user_id,
            Page.deleted_at.is_not(None),
            Page.relink_pending != 0,
        )
    ).scalars().all()
    for p in stale:
        p.relink_pending = 0


def report(
    scans: dict[int, PageScan],
    page_ids: Iterable[int],
) -> LinkReport:
    """Zählung über ``page_ids`` für ``ImportSummary.links``."""
    rep = LinkReport()
    for pid in page_ids:
        s = scans.get(pid)
        if s is None:
            continue
        rep.repairable += s.repairable
        rep.private_targets += s.private_targets
        rep.external += s.external
        if s.repairable:
            rep.pages_affected += 1
            rep.page_ids.append(pid)
    return rep


# --- Reparieren -------------------------------------------------------------------

def _folder_page_ids(db: Session, user_id: int, folder_id: int) -> list[int]:
    root = db.execute(
        select(Folder.id).where(
            Folder.id == folder_id, Folder.user_id == user_id, Folder.deleted_at.is_(None)
        )
    ).scalar_one_or_none()
    if root is None:
        raise NotFound("folder", "Ordner nicht gefunden.")
    ids = [root]
    frontier = [root]
    while frontier:
        children = db.execute(
            select(Folder.id).where(
                Folder.parent_id.in_(frontier),
                Folder.user_id == user_id,
                Folder.deleted_at.is_(None),
            )
        ).scalars().all()
        frontier = [c for c in children if c not in ids]
        ids.extend(frontier)
    return list(
        db.execute(
            select(Page.id).where(
                Page.folder_id.in_(ids), Page.user_id == user_id, Page.deleted_at.is_(None)
            )
        ).scalars().all()
    )


def resolve_selection(
    db: Session, user_id: int, *, page_ids: list[int], folder_id: int | None
) -> list[Page]:
    """Eigene, nicht gelöschte Seiten der Auswahl; fremde/gelöschte → 404."""
    ids = list(dict.fromkeys(page_ids))
    if folder_id is not None:
        ids.extend(i for i in _folder_page_ids(db, user_id, folder_id) if i not in ids)
    if not ids:
        return []
    pages = db.execute(
        select(Page).where(
            Page.id.in_(ids), Page.user_id == user_id, Page.deleted_at.is_(None)
        ).order_by(Page.id)
    ).scalars().all()
    if len(pages) != len(ids):
        raise NotFound("page", "Mindestens eine Seite wurde nicht gefunden.")
    return [p for p in pages if not p.is_template]


@dataclass
class RepairOutcome:
    pages_changed: int = 0
    links_rewritten: int = 0
    private_targets: int = 0
    external: int = 0
    versions: list[dict] = field(default_factory=list)


def repair(
    db: Session,
    user_id: int,
    pages: list[Page],
    *,
    request=None,
    only_targets: set[int] | None = None,
) -> RepairOutcome:
    """Neue Version je Seite mit reparierbaren Links. Caller commitet.

    ``only_targets``: nur Links umbiegen, die auf diese eigenen Seiten zeigen.
    """
    from . import audit, storage

    out = RepairOutcome()
    origin = _origin_pages(db, user_id)
    if not origin:
        return out
    ctx = _build_context(db, user_id, origin)
    for page in pages:
        scan = _scan_page(page, ctx, rewrite=True, only_targets=only_targets)
        out.private_targets += scan.private_targets
        out.external += scan.external
        if not scan.repairable or not scan.rewritten:
            continue
        written = storage.write_patched_files(
            db, page, scan.rewritten,
            source="relink",
            note=f"Links angepasst: {scan.repairable}",
        )
        out.pages_changed += 1
        out.links_rewritten += scan.repairable
        out.versions.append({"page_id": page.id, "version": written.version})
        audit.write(
            db,
            action="page.relinked",
            actor_user_id=user_id,
            target_type="page",
            target_id=page.id,
            payload={"links": scan.repairable, "version": written.version},
            request=request,
        )
    # Zähler aller Seiten mit Herkunft neu setzen (die geänderten stehen danach auf 0).
    scan_user(db, user_id)
    return out


def has_origin_pages(db: Session, user_id: int) -> bool:
    return db.execute(
        select(Page.id).where(
            Page.user_id == user_id,
            or_(Page.origin_slugs.is_not(None), Page.relink_pending != 0),
        ).limit(1)
    ).first() is not None
