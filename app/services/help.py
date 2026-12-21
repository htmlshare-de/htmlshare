"""Rollenbezogene Hilfe aus ``docs/hilfe`` (Markdown mit Frontmatter).

Aufbau des Ordners (Skill „app-hilfe-doku“):

- ``<bereich>/<seite>.md`` mit Frontmatter ``titel``, ``rolle``, ``routen``,
  ``stand`` (und im Bereich ``admin`` optional ``nur_superadmin``); im Bereich
  ``lehrkraefte`` zusätzlich ``oeffentlich``, ``braucht``, ``beschreibung``
  für die öffentliche Hilfe (unten, „Öffentliche Hilfe“)
- ``hilfe-index.json``: Route → Hilfeseite je Bereich (für „Hilfe zu dieser
  Seite“); erzeugt von ``scripts/doku-index.py`` aus dem Frontmatter
- ``neuigkeiten.md``: ``## Datum`` mit ``### <Bereichsname>`` darunter
- ``bilder/<bereich>/…png`` und ``videos/<name>.mp4`` (+ Poster, ``.de.vtt``);
  welche Videos es gibt, steht in ``VIDEOS``

Die Seiten gehören zum Repo und sind vertrauenswürdig; sie werden einmal
gelesen und im Prozess gehalten (``reload()`` für Tests). Rohes HTML im
Markdown ist trotzdem abgeschaltet.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from markdown_it import MarkdownIt
from sqlalchemy.orm import Session

from ..models import User
from . import group_settings
from . import settings as settings_repo

HELP_DIR = Path("docs/hilfe")

# Bereich → Anzeigename. Reihenfolge = Reihenfolge in der Übersicht.
AREAS: dict[str, str] = {
    "lehrkraefte": "Lehrkräfte",
    "admin": "Administration",
}
# Wer welchen Bereich sieht: Lehrkräfte nur ihren, Admins beide.
_AREAS_BY_ROLE: dict[str, tuple[str, ...]] = {
    "teacher": ("lehrkraefte",),
    "admin": ("lehrkraefte", "admin"),
    "superadmin": ("lehrkraefte", "admin"),
}


@dataclass(frozen=True)
class HelpVideo:
    """Ein Erklärvideo: ``videos/<name>.mp4`` (+ ``-poster.jpg``, ``.de.vtt``)."""

    name: str  # Dateistamm und Adresse (/info/video/<name>)
    area: str  # wer es in der Hilfe sieht
    title: str  # leer = „<App> kurz erklärt“
    text: str  # ein Satz für die öffentliche Seite
    page: str = ""  # Hilfeseite des Bereichs, die das Video oben zeigt
    # Darf bei eingeschaltetem ``help_video_public`` ohne Anmeldung gezeigt
    # werden. Das Admin-Video bleibt immer hinter der Anmeldung.
    public: bool = False
    # Das Video hat eine Sprecherstimme von ElevenLabs. Unter dem Player steht
    # dann, dass sie KI-generiert ist.
    ai_voice: bool = False

    @property
    def files(self) -> tuple[str, ...]:
        return (f"{self.name}.mp4", f"{self.name}-poster.jpg", f"{self.name}.de.vtt")


# Reihenfolge = Reihenfolge in der Übersicht. Das Video ``<bereich>`` ist der
# Überblick des Bereichs.
VIDEOS: tuple[HelpVideo, ...] = (
    HelpVideo(
        "lehrkraefte", "lehrkraefte", "",
        "Ein kurzer Überblick für Lehrkräfte: Seiten hochladen, freigeben und im Unterricht nutzen.",
        public=True,
    ),
    HelpVideo(
        "lehrkraefte-ki", "lehrkraefte", "Seite mit KI bauen",
        "So lässt du dir von einer KI eine Lernseite bauen: KI-Prompt kopieren, Wunsch dazuschreiben, "
        "Ergebnis einfügen.",
        page="ki", public=True,
    ),
    HelpVideo(
        "lehrkraefte-ki-aufraeumen", "lehrkraefte", "Mit KI sortieren und aufräumen",
        "So lässt du einen verbundenen KI-Assistenten deine Seiten in Ordner sortieren und aufräumen. "
        "Er schlägt vor, du sagst Ja. Der KI-Chat im Video ist nachgestellt.",
        page="ordner-und-tags", public=True, ai_voice=True,
    ),
    HelpVideo(
        "admin", "admin", "",
        "Ein kurzer Überblick für die Administration.",
    ),
    HelpVideo(
        "admin-iserv", "admin", "IServ anbinden",
        "So richtest du für deine Gruppe die Anmeldung über den IServ der Schule ein: Client im IServ "
        "anlegen, Zugangsdaten eintragen, prüfen, einschalten. Die Bilder aus dem IServ sind nachgestellt.",
        page="iserv-einrichten",
    ),
)

# --- Öffentliche Hilfe -------------------
#
# Nur dieser Bereich kann ohne Anmeldung gezeigt werden. Der Wert kommt nie
# aus einer Adresse; der Admin-Bereich ist damit auch als Möglichkeit
# ausgeschlossen.
PUBLIC_AREA = "lehrkraefte"
# Schalter der Instanz, an die eine öffentliche Seite gebunden sein darf
# (Kopf ``braucht``). Ist der Schalter aus, gehört die Seite nicht zur
# öffentlichen Hilfe.
PUBLIC_SWITCHES: tuple[str, ...] = (
    "api_tokens_enabled",
    "responses_enabled",
    "feedback_enabled",
    "links_enabled",
    "transfers_enabled",
    "scorm_enabled",
    "backups_enabled",
    "video_enabled",
    "youtube_enabled",
    "knowledge_enabled",
)
PUBLIC_URL = "/info/hilfe"
PUBLIC_IMAGE_URL = "/info/hilfe/bilder/"
_DESCRIPTION_MAX = 160

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_IMAGE_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.(png|jpg)$")
_MEDIA_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*\.(png|jpg|mp4|vtt)$")
_MEDIA_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "mp4": "video/mp4",
    "vtt": "text/vtt; charset=utf-8",
}


@dataclass(frozen=True)
class HelpPage:
    area: str
    slug: str
    title: str
    routes: tuple[str, ...]
    superadmin_only: bool
    updated: str
    html: str
    # Öffentliche Hilfe: Kopf ``oeffentlich: true`` (nur im Bereich der
    # Lehrkräfte wirksam) und ``braucht`` (einer aus ``PUBLIC_SWITCHES``).
    public: bool = False
    needs: str = ""
    lead: str = ""  # erster Absatz als reiner Text
    description: str = ""  # ``beschreibung`` oder ``lead``, höchstens 160 Zeichen

    @property
    def url(self) -> str:
        return f"/hilfe/themen/{self.area}/{self.slug}"


@dataclass(frozen=True)
class PublicPage:
    """Eine Hilfeseite in der Fassung ohne Anmeldung."""

    slug: str
    title: str
    updated: str
    description: str
    html: str
    images: frozenset[str]  # Dateinamen der Bilder, die die Seite zeigt

    @property
    def url(self) -> str:
        return f"{PUBLIC_URL}/{self.slug}"


@dataclass(frozen=True)
class PublicHelp:
    """Die öffentliche Hilfe zu einem Stand der Schalter aus ``PUBLIC_SWITCHES``."""

    pages: tuple[PublicPage, ...]
    hidden: tuple[HelpPage, ...]  # öffentlich markiert, aber die Funktion ist aus
    images: frozenset[str]
    intro: str  # erster Absatz aus ``index.md``
    description: str
    updated: str

    def page(self, slug: str) -> PublicPage | None:
        return next((p for p in self.pages if p.slug == slug), None)


@dataclass(frozen=True)
class NewsEntry:
    date: str
    html_by_area: dict[str, str]


@dataclass
class _Store:
    pages: dict[tuple[str, str], HelpPage] = field(default_factory=dict)
    index: dict[str, dict[str, str]] = field(default_factory=dict)
    news: list[NewsEntry] = field(default_factory=list)
    # Markdown der Lehrkräfte-Seiten (für die öffentliche Fassung) und die
    # fertigen Fassungen je Stand der Schalter.
    sources: dict[str, str] = field(default_factory=dict)
    public: dict[tuple[bool, ...], PublicHelp] = field(default_factory=dict)


_store: _Store | None = None


# --- Markdown -----------------------------------------------------------------


def _md() -> MarkdownIt:
    md = MarkdownIt("commonmark", {"html": False}).enable("table")

    def _open_table(tokens, idx, options, env):
        return '<div class="table-responsive"><table class="table table-sm align-middle">'

    def _close_table(tokens, idx, options, env):
        return "</table></div>"

    def _open_blockquote(tokens, idx, options, env):
        return '<blockquote class="help-note">'

    default_image = md.renderer.rules["image"]

    def _image(tokens, idx, options, env):
        tokens[idx].attrSet("class", "img-fluid rounded border help-img")
        tokens[idx].attrSet("loading", "lazy")
        return default_image(tokens, idx, options, env)

    md.renderer.rules["table_open"] = _open_table
    md.renderer.rules["table_close"] = _close_table
    md.renderer.rules["blockquote_open"] = _open_blockquote
    md.renderer.rules["image"] = _image
    return md


def _resolve(area: str, target: str) -> str:
    """Relative Verweise aus dem Markdown auf App-Adressen umschreiben."""
    if re.match(r"^(https?:|mailto:|/|#)", target):
        return target
    path, _, anchor = target.partition("#")
    parts = [p for p in path.split("/") if p not in ("", ".")]
    cur = [area]
    for p in parts:
        if p == "..":
            if cur:
                cur.pop()
        else:
            cur.append(p)
    suffix = f"#{anchor}" if anchor else ""
    if cur and cur[0] == "bilder":
        return "/hilfe/" + "/".join(cur)
    if cur == ["neuigkeiten.md"]:
        return "/hilfe/neu" + suffix
    if len(cur) == 2 and cur[1].endswith(".md"):
        slug = cur[1][:-3]
        if slug == "index":
            return "/hilfe/themen" + (suffix or f"#{cur[0]}")
        return f"/hilfe/themen/{cur[0]}/{slug}{suffix}"
    return target


def _render(md: MarkdownIt, area: str, text: str) -> str:
    tokens = md.parse(text)
    for tok in tokens:
        for child in tok.children or []:
            if child.type == "link_open":
                child.attrSet("href", _resolve(area, child.attrGet("href") or ""))
            elif child.type == "image":
                child.attrSet("src", _resolve(area, child.attrGet("src") or ""))
    return md.renderer.render(tokens, md.options, {})


def _resolve_public(target: str, reachable: frozenset[str]) -> str | None:
    """Verweis für die Fassung ohne Anmeldung, oder ``None`` = nur der Text.

    Es bleibt nur stehen, was ohne Konto erreichbar ist: eine öffentliche
    Hilfeseite, ein Bild der Lehrkräfte-Hilfe, eine Sprungmarke, eine fremde
    Webseite. Alles andere (App-Adressen, Neuigkeiten, Admin-Bereich, nicht
    öffentliche oder ausgeschaltete Seiten) wird zu Text.
    """
    if re.match(r"^(https?://|mailto:|#)", target):
        return target
    if target.startswith("/"):
        return None
    path, _, anchor = target.partition("#")
    cur = [PUBLIC_AREA]
    for p in path.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if cur:
                cur.pop()
        else:
            cur.append(p)
    if len(cur) == 3 and cur[:2] == ["bilder", PUBLIC_AREA] and _IMAGE_RE.match(cur[2]):
        return PUBLIC_IMAGE_URL + cur[2]
    if len(cur) == 2 and cur[0] == PUBLIC_AREA and cur[1].endswith(".md"):
        slug = cur[1][:-3]
        if slug == "index":
            return PUBLIC_URL
        if slug in reachable:
            return f"{PUBLIC_URL}/{slug}" + (f"#{anchor}" if anchor else "")
    return None


def _render_public(md: MarkdownIt, text: str, reachable: frozenset[str]) -> tuple[str, frozenset[str]]:
    """Wie ``_render``, aber mit den Regeln aus ``_resolve_public``.

    Liefert dazu die Dateinamen der gezeigten Bilder; nur diese gibt
    ``public_image`` heraus.
    """
    tokens = md.parse(text)
    images: set[str] = set()
    for tok in tokens:
        if not tok.children:
            continue
        kept = []
        drop_close = False
        for child in tok.children:
            if child.type == "link_open":
                href = _resolve_public(child.attrGet("href") or "", reachable)
                if href is None:
                    drop_close = True
                    continue
                child.attrSet("href", href)
                if href.startswith(PUBLIC_IMAGE_URL):
                    images.add(href[len(PUBLIC_IMAGE_URL):])
            elif child.type == "link_close" and drop_close:
                drop_close = False
                continue
            elif child.type == "image":
                src = _resolve_public(child.attrGet("src") or "", reachable)
                # Bilder nur aus der eigenen Hilfe, nie von fremden Seiten.
                if src is None or not src.startswith(PUBLIC_IMAGE_URL):
                    continue
                child.attrSet("src", src)
                images.add(src[len(PUBLIC_IMAGE_URL):])
            kept.append(child)
        # Ein Verweis, von dem nichts übrig ist (sein Bild fiel weg), fällt mit.
        tok.children = [
            child for i, child in enumerate(kept)
            if not (
                child.type == "link_open" and i + 1 < len(kept) and kept[i + 1].type == "link_close"
                or child.type == "link_close" and i > 0 and kept[i - 1].type == "link_open"
            )
        ]
    return md.renderer.render(tokens, md.options, {}), frozenset(images)


def _lead(md: MarkdownIt, text: str) -> str:
    """Erster Absatz als reiner Text (ohne Auszeichnung, ohne Bilder)."""
    tokens = md.parse(text)
    for i, tok in enumerate(tokens[:-1]):
        if tok.type != "paragraph_open" or tok.level != 0:
            continue
        parts = []
        for child in tokens[i + 1].children or []:
            if child.type in ("text", "code_inline"):
                parts.append(child.content)
            elif child.type in ("softbreak", "hardbreak"):
                parts.append(" ")
        lead = " ".join("".join(parts).split())
        if lead:
            return lead
    return ""


def _shorten(text: str, limit: int = _DESCRIPTION_MAX) -> str:
    """Auf ``limit`` Zeichen kürzen, an einer Wortgrenze."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,;:–-(") + "…"


def split_frontmatter(raw: str) -> tuple[dict, str]:
    """``---``-Kopf lesen: ``schlüssel: wert``, Werte als JSON, sonst Text."""
    raw = raw.replace("\r\n", "\n").lstrip("﻿")
    if not raw.startswith("---\n"):
        return {}, raw
    head, sep, body = raw[4:].partition("\n---\n")
    if not sep:
        return {}, raw
    meta: dict = {}
    for line in head.splitlines():
        key, colon, value = line.partition(":")
        if not colon or not key.strip():
            continue
        value = value.strip()
        try:
            meta[key.strip()] = json.loads(value)
        except ValueError:
            meta[key.strip()] = value.strip("\"'")
    return meta, body


# --- Laden ----------------------------------------------------------------------


def _load() -> _Store:
    store = _Store()
    if not HELP_DIR.is_dir():
        return store
    md = _md()
    for area in AREAS:
        for path in sorted((HELP_DIR / area).glob("*.md")):
            meta, body = split_frontmatter(path.read_text(encoding="utf-8"))
            slug = path.stem
            routes = meta.get("routen") or []
            needs = str(meta.get("braucht") or "")
            lead = _lead(md, body)
            if area == PUBLIC_AREA:
                store.sources[slug] = body
            store.pages[(area, slug)] = HelpPage(
                area=area,
                slug=slug,
                title=str(meta.get("titel") or slug),
                routes=tuple(str(r) for r in routes) if isinstance(routes, list) else (),
                superadmin_only=bool(meta.get("nur_superadmin")),
                updated=str(meta.get("stand") or ""),
                html=_render(md, area, body),
                # Öffentlich nur mit ausdrücklichem ``true``, nur für
                # Lehrkräfte, nie die Übersichtsdatei; ein unbekannter
                # Schalter in ``braucht`` hält die Seite verborgen.
                public=(
                    area == PUBLIC_AREA
                    and slug != "index"
                    and meta.get("oeffentlich") is True
                    and (not needs or needs in PUBLIC_SWITCHES)
                ),
                needs=needs if area == PUBLIC_AREA else "",
                lead=lead,
                description=_shorten(str(meta.get("beschreibung") or "") or lead),
            )
    index_path = HELP_DIR / "hilfe-index.json"
    if index_path.is_file():
        store.index = json.loads(index_path.read_text(encoding="utf-8"))
    news_path = HELP_DIR / "neuigkeiten.md"
    if news_path.is_file():
        store.news = _parse_news(md, news_path.read_text(encoding="utf-8"))
    return store


def _parse_news(md: MarkdownIt, raw: str) -> list[NewsEntry]:
    _, body = split_frontmatter(raw)
    by_name = {name: area for area, name in AREAS.items()}
    entries: list[NewsEntry] = []
    for block in re.split(r"(?m)^## ", body)[1:]:
        date, _, rest = block.partition("\n")
        html_by_area: dict[str, str] = {}
        for part in re.split(r"(?m)^### ", rest)[1:]:
            name, _, text = part.partition("\n")
            area = by_name.get(name.strip())
            if area and text.strip():
                # Verweise in den Neuigkeiten stehen relativ zu docs/hilfe.
                html_by_area[area] = _render(md, "", text).replace(
                    'href="//', 'href="/'
                )
        if html_by_area:
            entries.append(NewsEntry(date=date.strip(), html_by_area=html_by_area))
    return entries


def _get() -> _Store:
    global _store
    if _store is None:
        _store = _load()
    return _store


def reload() -> None:
    global _store
    _store = None


# --- Abfragen -------------------------------------------------------------------


def areas_for(user: User) -> tuple[str, ...]:
    return _AREAS_BY_ROLE.get(user.role, ())


def pages_in(area: str) -> list[HelpPage]:
    """Seiten eines Bereichs: Schnellstart zuerst, Häufige Fragen zuletzt."""
    order = {"schnellstart": 0, "installation": 0, "haeufige-fragen": 2}
    pages = [p for (a, s), p in _get().pages.items() if a == area and s != "index"]
    return sorted(pages, key=lambda p: (order.get(p.slug, 1), p.title.lower()))


def get_page(area: str, slug: str) -> HelpPage | None:
    if not _SLUG_RE.match(slug):
        return None
    return _get().pages.get((area, slug))


def _route_pattern(route: str) -> re.Pattern[str]:
    parts = re.split(r"\{[^}]+\}", route)
    return re.compile("^" + "[^/]+".join(re.escape(p) for p in parts) + "/?$")


def page_for_route(path: str, areas: tuple[str, ...]) -> HelpPage | None:
    """Hilfeseite zur aktuellen Adresse. Für Admins gewinnt der Admin-Bereich."""
    path = path.split("?", 1)[0] or "/"
    index = _get().index
    for area in sorted(areas, key=lambda a: a != "admin"):
        for route, slug in index.get(area, {}).items():
            if _route_pattern(route).match(path):
                page = get_page(area, slug)
                if page is not None:
                    return page
    return None


def news_for(areas: tuple[str, ...]) -> list[tuple[str, list[tuple[str, str]]]]:
    """``[(Datum, [(Bereichsname, HTML), …]), …]`` — nur die eigenen Bereiche."""
    out = []
    for entry in _get().news:
        parts = [(AREAS[a], entry.html_by_area[a]) for a in areas if a in entry.html_by_area]
        if parts:
            out.append((entry.date, parts))
    return out


def build_index() -> dict[str, dict[str, str]]:
    """Route → Seite je Bereich, aus dem Frontmatter (für ``hilfe-index.json``)."""
    index: dict[str, dict[str, str]] = {}
    for area in AREAS:
        routes: dict[str, str] = {}
        # Zwei Durchgänge: Die erste Route einer Seite ist ihre Hauptroute und
        # schlägt Nennungen an zweiter Stelle auf anderen Seiten.
        for first in (True, False):
            for page in pages_in(area):
                for i, route in enumerate(page.routes):
                    if (i == 0) == first:
                        routes.setdefault(route, page.slug)
        index[area] = dict(sorted(routes.items()))
    return index


# --- Bilder und Videos ----------------------------------------------------------


def media_path(kind: str, *parts: str) -> tuple[Path, str] | None:
    """Datei unter ``bilder``/``videos`` mit Medientyp — oder ``None``."""
    if kind not in ("bilder", "videos") or not parts:
        return None
    name = parts[-1]
    if not _MEDIA_RE.match(name) or any(not _SLUG_RE.match(p) for p in parts[:-1]):
        return None
    path = HELP_DIR.joinpath(kind, *parts)
    if not path.is_file():
        return None
    return path, _MEDIA_TYPES[name.rsplit(".", 1)[1]]


def _video_dict(v: HelpVideo) -> dict | None:
    if v.area not in AREAS or media_path("videos", f"{v.name}.mp4") is None:
        return None
    return {
        "name": v.name,
        "area": v.area,
        "area_name": AREAS[v.area],
        "title": v.title,
        "text": v.text,
        "page": v.page,
        "ai_voice": v.ai_voice,
        "has_poster": media_path("videos", f"{v.name}-poster.jpg") is not None,
        "has_captions": media_path("videos", f"{v.name}.de.vtt") is not None,
    }


def video(name: str) -> dict | None:
    """Video mit diesem Namen, falls bekannt und die MP4-Datei vorliegt."""
    for v in VIDEOS:
        if v.name == name:
            return _video_dict(v)
    return None


def videos_for(area: str) -> list[dict]:
    """Vorliegende Videos eines Bereichs, in der Reihenfolge von ``VIDEOS``."""
    return [d for v in VIDEOS if v.area == area and (d := _video_dict(v)) is not None]


def video_for_page(area: str, slug: str) -> dict | None:
    """Video, das eine Hilfeseite oben zeigt (``HelpVideo.page``)."""
    for v in VIDEOS:
        if v.area == area and v.page and v.page == slug:
            return _video_dict(v)
    return None


def public_videos() -> list[dict]:
    """Vorliegende Videos, die der Schalter ``help_video_public`` öffentlich macht."""
    return [d for v in VIDEOS if v.public and (d := _video_dict(v)) is not None]


def video_of_file(filename: str) -> HelpVideo | None:
    """Zu welchem Video eine Datei unter ``videos/`` gehört."""
    for v in VIDEOS:
        if filename in v.files:
            return v
    return None


def video_public(db: Session, name: str) -> bool:
    """Öffentliche Seite ``/info/video/<name>``: Schalter an, Video erlaubt."""
    return (
        any(v.name == name and v.public for v in VIDEOS)
        and bool(settings_repo.get_scalar(db, "help_video_public", False))
        and video(name) is not None
    )


# --- Öffentliche Hilfe ------------------------------------------------------------
#
# Eine zweite, schmalere Ansicht auf dieselben Dateien: nur der Bereich der
# Lehrkräfte, nur Seiten mit ``oeffentlich: true``, und eine Seite mit
# ``braucht`` nur, solange dieser Schalter der Instanz an ist. Die Fassung
# entsteht beim ersten Abruf und bleibt je Stand der Schalter im Speicher;
# legt jemand im Betrieb einen Schalter um, entsteht sie neu.


def missing_legal_texts(db: Session) -> list[str]:
    """Welche Pflichttexte fehlen („Impressum“, „Datenschutz“)."""
    return [
        label
        for key, label in (("imprint_text", "Impressum"), ("privacy_text", "Datenschutz"))
        if not str(settings_repo.get_scalar(db, key, "") or "").strip()
    ]


def public_active(db: Session) -> bool:
    """Wird die öffentliche Hilfe gerade gezeigt?

    Nur wenn alles zugleich gilt: Einrichtung abgeschlossen, Schalter
    ``help_public`` an, Impressum und Datenschutz gefüllt. Die beiden Texte
    kann auch ein Admin ohne Superadmin-Rolle leeren; dann ruht die
    öffentliche Hilfe von selbst, bis der Text wieder da ist.
    """
    return (
        settings_repo.is_setup_complete(db)
        and bool(settings_repo.get_scalar(db, "help_public", False))
        and not missing_legal_texts(db)
    )


def _switch_state(db: Session) -> tuple[bool, ...]:
    # Es zählt der Wert der Instanz, nicht der einer Gruppe: Die Seite sieht
    # für alle gleich aus, ob angemeldet oder nicht.
    with group_settings.scope(db, None):
        return tuple(bool(settings_repo.get_scalar(db, key)) for key in PUBLIC_SWITCHES)


def _build_public(state: tuple[bool, ...]) -> PublicHelp:
    store = _get()
    on = dict(zip(PUBLIC_SWITCHES, state))
    marked = [p for p in pages_in(PUBLIC_AREA) if p.public]
    shown = [p for p in marked if not p.needs or on.get(p.needs, False)]
    reachable = frozenset(p.slug for p in shown)
    md = _md()
    pages = []
    for p in shown:
        html, images = _render_public(md, store.sources.get(p.slug, ""), reachable)
        pages.append(
            PublicPage(
                slug=p.slug, title=p.title, updated=p.updated,
                description=p.description, html=html, images=images,
            )
        )
    index = store.pages.get((PUBLIC_AREA, "index"))
    return PublicHelp(
        pages=tuple(pages),
        hidden=tuple(p for p in marked if p.slug not in reachable),
        images=frozenset().union(*(p.images for p in pages)),
        intro=index.lead if index else "",
        description=index.description if index else "",
        updated=max((p.updated for p in pages), default=""),
    )


def public_help(db: Session) -> PublicHelp:
    """Die öffentliche Hilfe zum aktuellen Stand der Schalter.

    Ob sie überhaupt gezeigt wird, entscheidet ``public_active``; diese
    Funktion sagt nur, was dazugehört.
    """
    store = _get()
    state = _switch_state(db)
    found = store.public.get(state)
    if found is None:
        found = store.public[state] = _build_public(state)
    return found


def public_page(db: Session, slug: str) -> PublicPage | None:
    if not _SLUG_RE.match(slug):
        return None
    return public_help(db).page(slug)


def public_image(db: Session, name: str) -> tuple[Path, str] | None:
    """Bild der Lehrkräfte-Hilfe, wenn eine gerade öffentliche Seite es zeigt."""
    if not _IMAGE_RE.match(name) or name not in public_help(db).images:
        return None
    return media_path("bilder", PUBLIC_AREA, name)


def public_help_videos(db: Session) -> list[dict]:
    """Videos für die öffentliche Übersicht: nur was ``video_public`` erlaubt.

    Ein Video, das zu einer Hilfeseite gehört, erscheint nur, solange diese
    Seite selbst gezeigt wird. Sonst stünde es in der Übersicht, obwohl die
    Funktion an der Instanz aus ist.
    """
    public = public_help(db)
    return [
        v for v in public_videos()
        if v["area"] == PUBLIC_AREA
        and video_public(db, v["name"])
        and (not v["page"] or public.page(v["page"]) is not None)
    ]


def public_help_video(db: Session, slug: str) -> dict | None:
    """Video oben auf einer öffentlichen Hilfeseite, falls es öffentlich ist."""
    v = video_for_page(PUBLIC_AREA, slug)
    return v if v is not None and video_public(db, v["name"]) else None


def public_summary(db: Session) -> dict:
    """Für die Karte in den Einstellungen: wie viele Seiten dazugehören und
    welche fehlen, weil ihre Funktion an der Instanz aus ist."""
    public = public_help(db)
    return {
        "shown": len(public.pages),
        "total": len(public.pages) + len(public.hidden),
        "hidden": [p.title for p in public.hidden],
    }
