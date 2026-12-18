"""Datenschutz-Check für hochgeladene Seiten (Etappe 1).

Statische Analyse einer Version: Welche fremden Adressen ruft die Seite
beim Öffnen ab, welche ``http:``-Adressen blockiert der Browser, wo stecken
große eingebettete base64-Blöcke, welche relativ verlinkten Dateien
fehlen im ZIP, legt die Seite Daten im Browser-Speicher ab, und enthält
sie Inhalte, die nicht in eine Schülerseite gehören (Material für
Lehrkräfte, selbstgebaute Abgabe-Codes, Namensabfrage)?

``analyse`` ist rein: kein Netz, keine Datenbank, nur Lesen unter ``vdir``.
Der Bericht **informiert und blockiert nie** — jede Ausnahme wird gefangen
und als ``{"level": "error"}`` zurückgegeben, der Upload läuft durch.

Die Hosttabelle unten (``KNOWN_HOSTS``) wird per PR gepflegt. Sie hängt mit
der CSP der Pages-Auslieferung (``routers/public_pages.py``) und dem
KI-Prompt (``templates/prompts/ki-seite.txt.j2``) zusammen.
"""
from __future__ import annotations

import hashlib
import logging
import os
import posixpath
import re
import time
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

from sqlalchemy.orm import Session

from . import settings as settings_repo
from .responses import RESERVED_DIR

log = logging.getLogger(__name__)

# Wird erhöht, wenn sich die Analyse ändert; ältere Berichte werden beim
# nächsten Lesen neu berechnet.
ANALYZER_VERSION = 3

SCAN_EXT = {".html", ".htm", ".css", ".js", ".svg"}
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MAX_HOSTS = 50
MAX_HTTP = 50
MAX_MISSING = 50
MAX_BLOBS = 10
MAX_STORAGE = 20
MAX_CONTENT = 20
SAMPLE_LEN = 200
# Ab dieser Länge (Zeichen der base64-Kodierung) gilt ein eingebetteter Block
# als groß (Entscheidung 6 im Plan).
BLOB_MIN_BYTES = 256 * 1024
SLOW_LOG_SECONDS = 1.0

LEVELS = ("ok", "warn", "alert", "error")

# Kategorien: tracker = rot; fonts/video/cdn = „Schriften/Medien/CDN“ (gelb);
# other = sonstige fremde Adresse (gelb).
KNOWN_HOSTS: dict[str, str] = {
    # Tracker / Werbung
    "googletagmanager.com": "tracker",
    "google-analytics.com": "tracker",
    "analytics.google.com": "tracker",
    "doubleclick.net": "tracker",
    "googlesyndication.com": "tracker",
    "googleadservices.com": "tracker",
    "connect.facebook.net": "tracker",
    "facebook.com": "tracker",
    "hotjar.com": "tracker",
    "hotjar.io": "tracker",
    "clarity.ms": "tracker",
    "plausible.io": "tracker",
    "matomo.cloud": "tracker",
    "mixpanel.com": "tracker",
    "segment.com": "tracker",
    "segment.io": "tracker",
    "amplitude.com": "tracker",
    "scorecardresearch.com": "tracker",
    "adservice.google.com": "tracker",
    "ads-twitter.com": "tracker",
    "analytics.tiktok.com": "tracker",
    # Schriften
    "fonts.googleapis.com": "fonts",
    "fonts.gstatic.com": "fonts",
    "use.typekit.net": "fonts",
    "fonts.bunny.net": "fonts",
    "use.fontawesome.com": "fonts",
    "kit.fontawesome.com": "fonts",
    # Video / Medien
    "youtube.com": "video",
    "youtube-nocookie.com": "video",
    "youtu.be": "video",
    "ytimg.com": "video",
    "googlevideo.com": "video",
    "vimeo.com": "video",
    "vimeocdn.com": "video",
    # CDN
    "cdn.jsdelivr.net": "cdn",
    "cdnjs.cloudflare.com": "cdn",
    "unpkg.com": "cdn",
    "ajax.googleapis.com": "cdn",
    "code.jquery.com": "cdn",
    "cdn.tailwindcss.com": "cdn",
    "stackpath.bootstrapcdn.com": "cdn",
    "maxcdn.bootstrapcdn.com": "cdn",
    "esm.sh": "cdn",
    "cdn.skypack.dev": "cdn",
}

_CATEGORY_RANK = {"tracker": 0, "fonts": 1, "video": 2, "cdn": 3, "other": 4}

# Schemata, die nichts von fremden Servern laden (oder erst beim Klick).
_IGNORED_SCHEMES = ("data:", "blob:", "about:", "javascript:", "mailto:", "tel:")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")
_HOST_OK_RE = re.compile(r"""^[^\s/\\<>"'`]+$""")

# Attribute, die beim Öffnen einen Abruf auslösen.
_SRC_TAGS = {"script", "img", "iframe", "frame", "audio", "video", "source", "track", "embed"}
_LINK_REL_NO_FETCH = {"canonical", "alternate", "author", "help", "license"}

_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.S)
_CSS_URL_RE = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^)"'\s]*))\s*\)""", re.I)
_CSS_IMPORT_RE = re.compile(r"""@import\s+(?:"([^"]*)"|'([^']*)')""", re.I)
_JS_URL_RE = re.compile(r"""["'`]((?:https:)?//([A-Za-z0-9.-]+)[^"'`\s<>]*)""")
_BASE64_RE = re.compile(r";base64,", re.I)
_BASE64_RUN_RE = re.compile(r"[A-Za-z0-9+/=\s]*")
_REFRESH_URL_RE = re.compile(r"url\s*=\s*['\"]?([^'\"\s;]+)", re.I)

# Browser-Speicher in Skripten.
# Alle Seiten einer Instanz teilen sich diesen Speicher (ADR 0005). Gesucht
# wird nach den Namen, wie der Browser sie schreibt; bei Cookies zählt nur
# das Schreiben — Lesen allein legt nichts ab.
_STORAGE_RES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("localStorage", re.compile(r"\blocalStorage\b")),
    ("sessionStorage", re.compile(r"\bsessionStorage\b")),
    ("indexedDB", re.compile(r"\bindexedDB\b")),
    ("cookie", re.compile(r"\bdocument\s*\.\s*cookie\s*=(?!=)")),
)

# Inhalts-Signale. Gesucht wird im Rohtext
# von HTML, SVG und Skripten — KI-gebaute Seiten setzen ihre Oberfläche oft
# erst per JavaScript aus Zeichenketten zusammen, der Parser sähe sie nicht.
# Die Listen werden per PR gepflegt (wie ``KNOWN_HOSTS``). Bewusst NICHT
# enthalten: „Lehrer“, „Lösung“, „Note“, „Klassenarbeit“ — Alltagswörter in
# Sachtexten und bei Aufgaben zur Selbstkontrolle.
_OE = r"(?:ö|oe|&ouml;)"
_UE = r"(?:ü|ue|&uuml;)"
_AE = r"(?:ä|ae|&auml;)"


def _terms(*pairs: tuple[str, str]) -> tuple[tuple[str, re.Pattern[str]], ...]:
    return tuple((label, re.compile(pattern, re.I)) for label, pattern in pairs)


# Ein Treffer genügt → Signal ``teacher`` (rot).
TEACHER_STRONG = _terms(
    ("Erwartungshorizont", r"Erwartungshorizont"),
    ("Lösungsmaske", rf"L{_OE}sungsmaske"),
    ("Lehrkraftdatei", r"Lehrkraft-?(?:datei|fassung|version)"),
    ("Lehrerfassung", r"Lehrer(?:innen)?-?(?:fassung|version|datei)"),
    ("Klassenübersicht", rf"Klassen{_UE}bersicht"),
    ("Lehrerpasswort", r"Lehrer(?:innen)?-?(?:passwort|kennwort|pin|code)\b"),
)
# Nur im <title> → Signal ``teacher`` (rot).
TEACHER_TITLE = _terms(
    ("Lehrkraft", rf"\bLehrkr(?:aft|{_AE}fte)"),
    ("Lehrerversion", r"\bLehrer(?:innen)?-?(?:version|fassung|handreichung|material|exemplar)"),
)
# Erst zwei verschiedene → Signal ``teacher_maybe`` (gelb).
TEACHER_WEAK = _terms(
    ("Notenschlüssel", rf"Notenschl{_UE}ssel"),
    ("Lernerfolgskontrolle", r"Lernerfolgskontrolle"),
    ("Musterlösung", rf"Musterl{_OE}sung"),
    ("Bewertungsraster", r"Bewertungsraster"),
    ("Lösungsvorschlag", rf"L{_OE}sungsvorschl{_AE}?g"),
    ("Punkteverteilung", r"Punkteverteilung"),
    ("Lehrerbereich", r"(?:Lehrer(?:innen)?|Lehrkraft)-?(?:bereich|modus|ansicht|zugang|login)"),
)
# Die Seite verpackt Antworten selbst: base64 ist keine Verschlüsselung.
# ``btoa`` allein zählt nicht (Bilder, Downloads).
SUBMISSION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "btoa+JSON.stringify",
        re.compile(
            r"\bbtoa\s*\([^;]{0,200}?JSON\.stringify\s*\("
            r"|JSON\.stringify\s*\([^;]{0,200}?\bbtoa\s*\("
        ),
    ),
    (
        "atob+JSON.parse",
        re.compile(
            r"JSON\.parse\s*\([^;]{0,200}?\batob\s*\("
            r"|\batob\s*\([^;]{0,200}?JSON\.parse\s*\("
        ),
    ),
)
# Namensabfrage: Beschriftung eines Felds oder dessen Kennung.
NAME_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Beschriftung",
        re.compile(
            r"\b(?:Dein|Deinen|Ihr|Ihren|Euer|Euren)\s+(?:Vor-\s*und\s+Nach)?namen?\b"
            r"|\bVor-?\s*(?:und\s+Nach)?name\b|\bNachname\b"
            r"|\bName\s+und\s+(?:deine\s+)?Klasse\b"
            r"|\bName\s+eintragen\b|\bNamen\s+eingeben\b",
            re.I,
        ),
    ),
    (
        "Feldkennung",
        re.compile(
            r"""\b(?:id|name)\s*=\s*\\?["'](?:s?name|vorname|nachname|schueler_?name"""
            r"""|student_?name|user_?name|player_?name|spielername)\\?["']""",
            re.I,
        ),
    ),
)
SIGNALS = ("teacher", "teacher_maybe", "submission", "name")
_WEIGHT_RANK = {"strong": 0, "title": 1, "weak": 2, None: 3}

# Eingebettete data:-Blöcke vor der Inhalts-Suche entfernen: Sie machen oft
# den Großteil der Datei aus und liefern Zufallstreffer in base64-Text.
_DATA_BLOCK_RE = re.compile(r"data:[\w/+.-]+;base64,[A-Za-z0-9+/=\s]+")
_TITLE_RE = re.compile(r"<title[^>]*>([^<]{0,300})", re.I)


def _short(value: str) -> str:
    value = value.strip()
    return value if len(value) <= SAMPLE_LEN else value[: SAMPLE_LEN - 1] + "…"


def categorize(host: str) -> str:
    """Kategorie eines Hosts per Suffix-Abgleich mit ``KNOWN_HOSTS``."""
    parts = host.split(".")
    for i in range(len(parts) - 1):
        cat = KNOWN_HOSTS.get(".".join(parts[i:]))
        if cat:
            return cat
    return "other"


# --- Sammler ----------------------------------------------------------------


class _Collector:
    """Sammelt Funde über alle Dateien einer Version."""

    def __init__(self, vdir: Path, own_hosts: set[str]):
        self.vdir = vdir
        self.own = {h.strip().lower().rstrip(".") for h in own_hosts if h and h.strip()}
        self.hosts: dict[str, dict[str, Any]] = {}
        self.http: dict[str, dict[str, Any]] = {}
        self.blobs: list[dict[str, Any]] = []
        self.missing: list[dict[str, Any]] = []
        # (api, Datei) -> Anzahl Fundstellen
        self.storage: dict[tuple[str, str], int] = {}
        # (Signal, Gewicht, Begriff, Datei) -> Anzahl Fundstellen
        self.content: dict[tuple[str, str | None, str, str], int] = {}
        self._missing_seen: set[tuple[str, str]] = set()
        self.truncated = False
        # Kleinbuchstaben-Pfad -> tatsächlicher Pfad (Hinweis bei Windows-ZIPs)
        self.files: set[str] = set()
        self.files_lower: dict[str, str] = {}
        for root, _dirs, names in os.walk(vdir):
            for name in names:
                rel = (Path(root) / name).relative_to(vdir).as_posix()
                self.files.add(rel)
                self.files_lower.setdefault(rel.lower(), rel)

    # -- fremde Adressen --

    def _add_host(self, table: dict, host: str, ref: str, *, in_js: bool) -> None:
        entry = table.get(host)
        if entry is None:
            entry = {"host": host, "count": 0, "sample": _short(ref), "in_js": in_js}
            table[host] = entry
        entry["count"] += 1
        if not in_js and entry["in_js"]:
            # Ein sicherer Abruf schlägt die bloße Erwähnung im Skript.
            entry["in_js"] = False
            entry["sample"] = _short(ref)

    def ref(self, ref: str | None, src_file: str, *, check_missing: bool = True) -> None:
        """Einen Verweis bewerten, der beim Öffnen abgerufen wird."""
        if ref is None:
            return
        ref = ref.strip()
        if not ref or ref.startswith("#"):
            return
        low = ref.lower()
        if low.startswith(_IGNORED_SCHEMES):
            return
        if low.startswith("//"):
            self._external("https:" + ref, ref, in_js=False)
            return
        if low.startswith(("http:", "https:")):
            self._external(ref, ref, in_js=False)
            return
        if _SCHEME_RE.match(ref):
            return  # ftp:, sms:, … — nichts, was der Browser beim Öffnen lädt
        if check_missing:
            self._relative(ref, src_file)

    def js_mention(self, url: str) -> None:
        """Absolute https-Adresse als Literal in einem Skript."""
        self._external(url if not url.startswith("//") else "https:" + url, url, in_js=True)

    def _external(self, url: str, raw: str, *, in_js: bool) -> None:
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower().rstrip(".")
        except ValueError:
            return
        if not host or not _HOST_OK_RE.match(host):
            return
        if host in self.own:
            return
        if parts.scheme.lower() == "http":
            if not in_js:
                self._add_host(self.http, host, raw, in_js=False)
            return
        if in_js and "." not in host:
            return
        self._add_host(self.hosts, host, raw, in_js=in_js)

    # -- fehlende Dateien --

    def _relative(self, ref: str, src_file: str) -> None:
        path = ref.split("#", 1)[0].split("?", 1)[0]
        path = unquote(path)
        if not path.strip():
            return
        if path.startswith("/"):
            # Auf dem pages-Host zeigt ein führender / ins Leere.
            self._add_missing(ref, src_file, "leading_slash")
            return
        base = posixpath.dirname(src_file)
        norm = posixpath.normpath(posixpath.join(base, path))
        if norm == ".." or norm.startswith("../"):
            # Außerhalb der Version — nie lesen, immer fehlend.
            self._add_missing(ref, src_file, None)
            return
        if norm.split("/", 1)[0] == RESERVED_DIR:
            return  # Schnittstelle für gespeicherte Eingaben
        if norm in self.files or norm == ".":
            return
        if path.endswith("/"):
            # Verzeichnis-Verweis: zählt als vorhanden, wenn darin etwas liegt.
            prefix = norm.rstrip("/") + "/"
            if any(f.startswith(prefix) for f in self.files):
                return
        if norm.lower() in self.files_lower:
            self._add_missing(ref, src_file, "case")
            return
        self._add_missing(ref, src_file, None)

    def _add_missing(self, ref: str, src_file: str, hint: str | None) -> None:
        key = (src_file, ref)
        if key in self._missing_seen:
            return
        self._missing_seen.add(key)
        self.missing.append({"ref": _short(ref), "file": _short(src_file), "hint": hint})

    # -- Browser-Speicher --

    def scan_storage(self, text: str, src_file: str) -> None:
        """Speicher-APIs in Skript-Text zählen (Inline, ``.js``, Event-Attribute)."""
        for api, pattern in _STORAGE_RES:
            n = len(pattern.findall(text))
            if n:
                key = (api, src_file)
                self.storage[key] = self.storage.get(key, 0) + n

    # -- Inhalts-Signale --

    def _add_content(
        self, signal: str, weight: str | None, term: str, src_file: str, n: int
    ) -> None:
        if n:
            key = (signal, weight, term, src_file)
            self.content[key] = self.content.get(key, 0) + n

    def scan_content(self, text: str, src_file: str, *, document: bool) -> None:
        """Rohtext einer Datei nach Inhalts-Signalen durchsuchen.

        Gespeichert wird nur der Begriff aus der Liste, nie der umgebende
        Seitentext. ``document``: HTML/SVG — dort zählt zusätzlich ``<title>``.
        """
        text = _DATA_BLOCK_RE.sub("", text)
        for term, pattern in TEACHER_STRONG:
            self._add_content("teacher", "strong", term, src_file, len(pattern.findall(text)))
        for term, pattern in TEACHER_WEAK:
            self._add_content("teacher", "weak", term, src_file, len(pattern.findall(text)))
        if document:
            title = _TITLE_RE.search(text)
            if title:
                for term, pattern in TEACHER_TITLE:
                    if pattern.search(title.group(1)):
                        self._add_content("teacher", "title", term, src_file, 1)
        for term, pattern in SUBMISSION_PATTERNS:
            self._add_content("submission", None, term, src_file, len(pattern.findall(text)))
        for term, pattern in NAME_PATTERNS:
            self._add_content("name", None, term, src_file, len(pattern.findall(text)))

    # -- große base64-Blöcke --

    def scan_blobs(self, text: str, src_file: str) -> None:
        for m in _BASE64_RE.finditer(text):
            run = _BASE64_RUN_RE.match(text, m.end())
            length = (run.end() - run.start()) if run else 0
            if length >= BLOB_MIN_BYTES:
                self.blobs.append({"file": _short(src_file), "kb": round(length / 1024)})


# --- Parser -----------------------------------------------------------------


def _scan_css(text: str, src_file: str, col: _Collector, check_missing: bool = True) -> None:
    text = _CSS_COMMENT_RE.sub("", text)
    for m in _CSS_IMPORT_RE.finditer(text):
        value = m.group(1) if m.group(1) is not None else m.group(2)
        col.ref(value, src_file, check_missing=check_missing)
    for m in _CSS_URL_RE.finditer(text):
        value = next((g for g in m.groups() if g is not None), "")
        col.ref(value, src_file, check_missing=check_missing)


def _scan_js(text: str, src_file: str, col: _Collector) -> None:
    for m in _JS_URL_RE.finditer(text):
        col.js_mention(m.group(1))
    col.scan_storage(text, src_file)


def _srcset_urls(value: str) -> list[str]:
    out = []
    for candidate in value.split(","):
        candidate = candidate.strip()
        if candidate:
            out.append(candidate.split()[0])
    return out


class _DocParser(HTMLParser):
    """HTML- und SVG-Dokumente: Abrufe aus Attributen, ``<style>``, ``<script>``."""

    def __init__(self, src_file: str, col: _Collector, *, svg: bool):
        super().__init__(convert_charrefs=True)
        self.src_file = src_file
        self.col = col
        self.svg = svg
        self.refs: list[str] = []
        self.css_chunks: list[str] = []
        self.js_chunks: list[str] = []
        # Event-Attribute (onclick, onload, …) — nur für die Speicher-Suche.
        self.handler_chunks: list[str] = []
        self.has_base = False
        self._in: str | None = None  # "style" | "script"

    def handle_starttag(self, tag, attrs):
        a: dict[str, str | None] = {}
        for k, v in attrs:
            a.setdefault(k, v)
        refs = self.refs
        if tag == "base" and a.get("href"):
            self.has_base = True
        if tag in _SRC_TAGS:
            refs.append(a.get("src"))
        if tag == "input" and (a.get("type") or "").lower() == "image":
            refs.append(a.get("src"))
        if tag in {"img", "source"} and a.get("srcset"):
            refs.extend(_srcset_urls(a["srcset"] or ""))
        if tag == "video":
            refs.append(a.get("poster"))
        if tag == "object":
            refs.append(a.get("data"))
        if tag == "link":
            rels = set((a.get("rel") or "").lower().split())
            if not rels or not rels.issubset(_LINK_REL_NO_FETCH):
                refs.append(a.get("href"))
        if tag == "meta" and (a.get("http-equiv") or "").lower() == "refresh":
            m = _REFRESH_URL_RE.search(a.get("content") or "")
            if m:
                refs.append(m.group(1))
        # SVG: href/xlink:href (in .svg-Dateien an allem außer <a>, in HTML an
        # eingebetteten <image>/<use>/<feimage>).
        if (self.svg and tag != "a") or tag in {"image", "use", "feimage"}:
            refs.append(a.get("href"))
            refs.append(a.get("xlink:href"))
        if a.get("style"):
            self.css_chunks.append(a["style"] or "")
        for k, v in a.items():
            if v and k.startswith("on"):
                self.handler_chunks.append(v)
        if tag == "style":
            self._in = "style"
        elif tag == "script" and not a.get("src"):
            self._in = "script"

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in {"style", "script"}:
            self._in = None

    def handle_endtag(self, tag):
        if tag in {"style", "script"}:
            self._in = None

    def handle_data(self, data):
        if self._in == "style":
            self.css_chunks.append(data)
        elif self._in == "script":
            self.js_chunks.append(data)


def _scan_document(text: str, src_file: str, col: _Collector, *, svg: bool) -> None:
    parser = _DocParser(src_file, col, svg=svg)
    try:
        parser.feed(text)
        parser.close()
    except Exception:  # noqa: BLE001 — kaputtes Markup: Funde bis hierher zählen
        log.debug("privacy_check: parser stopped in %s", src_file, exc_info=True)
    # Mit <base href> lösen relative Verweise woanders auf — dann keine
    # Prüfung auf fehlende Dateien für dieses Dokument.
    check_missing = not parser.has_base
    for ref in parser.refs:
        col.ref(ref, src_file, check_missing=check_missing)
    for chunk in parser.css_chunks:
        _scan_css(chunk, src_file, col, check_missing)
    for chunk in parser.js_chunks:
        _scan_js(chunk, src_file, col)
    for chunk in parser.handler_chunks:
        col.scan_storage(chunk, src_file)


# --- Hauptfunktion ----------------------------------------------------------


def _scan_order(vdir: Path, entry: str) -> list[str]:
    files = []
    for root, _dirs, names in os.walk(vdir):
        for name in names:
            rel = (Path(root) / name).relative_to(vdir).as_posix()
            if Path(name).suffix.lower() in SCAN_EXT:
                files.append(rel)
    files.sort()
    if entry in files:
        files.remove(entry)
        files.insert(0, entry)
    return files


def _host_sort_key(entry: dict) -> tuple:
    return (entry["in_js"], _CATEGORY_RANK.get(entry["category"], 9), -entry["count"], entry["host"])


def _analyse(vdir: Path, entry: str, own_hosts: set[str]) -> dict:
    col = _Collector(vdir, own_hosts)
    # Nur HTML/SVG als Einstieg liefern Abrufe; PDF oder Bild: nichts zu prüfen.
    if Path(entry).suffix.lower() in {".html", ".htm", ".svg"}:
        total = 0
        for rel in _scan_order(vdir, entry):
            path = vdir / rel
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size > MAX_FILE_BYTES or total + size > MAX_TOTAL_BYTES:
                col.truncated = True
                continue
            total += size
            text = path.read_bytes().decode("utf-8", errors="replace")
            ext = path.suffix.lower()
            col.scan_blobs(text, rel)
            if ext != ".css":
                col.scan_content(text, rel, document=ext != ".js")
            if ext in {".html", ".htm"}:
                _scan_document(text, rel, col, svg=False)
            elif ext == ".svg":
                _scan_document(text, rel, col, svg=True)
            elif ext == ".css":
                _scan_css(text, rel, col)
            elif ext == ".js":
                _scan_js(text, rel, col)

    hosts = []
    for h in col.hosts.values():
        hosts.append({**h, "category": categorize(h["host"])})
    hosts.sort(key=_host_sort_key)
    http = sorted(col.http.values(), key=lambda e: (-e["count"], e["host"]))
    blobs = sorted(col.blobs, key=lambda b: -b["kb"])
    storage = [
        {"api": api, "file": _short(f), "count": n}
        for (api, f), n in sorted(col.storage.items(), key=lambda kv: (kv[0][1], kv[0][0]))
    ]

    signals, content = _content_result(col)

    level = "ok"
    # Die Namensabfrage allein hebt die Stufe nicht.
    if hosts or http or blobs or col.missing or storage or set(signals) - {"name"}:
        level = "warn"
    # Nur sichere Abrufe heben auf rot; „im Skript erwähnt“ bleibt gelb.
    if any(h["category"] == "tracker" and not h["in_js"] for h in hosts):
        level = "alert"
    if "teacher" in signals:
        level = "alert"

    return {
        "v": ANALYZER_VERSION,
        "level": level,
        "hosts": hosts[:MAX_HOSTS],
        "hosts_total": len(hosts),
        "http_blocked": http[:MAX_HTTP],
        "blobs": blobs[:MAX_BLOBS],
        "missing": col.missing[:MAX_MISSING],
        "missing_total": len(col.missing),
        "storage": storage[:MAX_STORAGE],
        "storage_total": len(storage),
        "signals": signals,
        "content": content[:MAX_CONTENT],
        "content_total": len(content),
        "truncated": col.truncated,
    }


def _content_result(col: _Collector) -> tuple[list[str], list[dict[str, Any]]]:
    """Signale und Fundliste aus den gesammelten Inhalts-Treffern.

    ``teacher``: eindeutiger Begriff oder Titel-Treffer. ``teacher_maybe``:
    sonst mindestens zwei verschiedene schwache Begriffe. Ein einzelner
    schwacher Begriff ist kein Fund und erscheint nicht im Bericht.
    """
    weights = {(sig, weight) for (sig, weight, _term, _file) in col.content}
    weak_terms = {
        term for (sig, weight, term, _file) in col.content if sig == "teacher" and weight == "weak"
    }
    fired: set[str] = set()
    if ("teacher", "strong") in weights or ("teacher", "title") in weights:
        fired.add("teacher")
    elif len(weak_terms) >= 2:
        fired.add("teacher_maybe")
    for sig in ("submission", "name"):
        if (sig, None) in weights:
            fired.add(sig)
    signals = [s for s in SIGNALS if s in fired]
    teacher_as = "teacher" if "teacher" in fired else "teacher_maybe"
    content: list[dict[str, Any]] = []
    for (sig, weight, term, src_file), n in col.content.items():
        shown = teacher_as if sig == "teacher" else sig
        if shown not in fired:
            continue
        content.append(
            {"signal": shown, "weight": weight, "term": term, "file": _short(src_file), "count": n}
        )
    content.sort(
        key=lambda c: (SIGNALS.index(c["signal"]), _WEIGHT_RANK[c["weight"]], c["file"], c["term"])
    )
    return signals, content


def analyse(vdir: Path, entry: str, own_hosts: set[str]) -> dict:
    """Bericht für eine Version. Wirft nie — bei Fehlern ``level: error``."""
    try:
        return _analyse(Path(vdir), entry, own_hosts)
    except Exception:  # noqa: BLE001 — der Check darf den Upload nie stören
        log.exception("privacy_check: analysis failed for %s", vdir)
        return {"v": ANALYZER_VERSION, "level": "error"}


# --- Einbindung (Einstellungen, Cache) --------------------------------------


def is_enabled(db: Session) -> bool:
    """Instanzweiter Schalter ``privacy_check_enabled`` (Standard an)."""
    return bool(settings_repo.get_scalar(db, "privacy_check_enabled", True))


def parse_extra_hosts(raw: str | None) -> list[str]:
    """Zusatz-Allowlist: ein Host pro Zeile (Komma geht auch), leer = keine."""
    if not raw:
        return []
    out = []
    for part in re.split(r"[\n,]", str(raw)):
        part = part.strip().lower().rstrip(".")
        if part and part not in out:
            out.append(part)
    return out


def own_hosts(db: Session) -> set[str]:
    """Eigene Hosts: ``share_host``, ``pages_host`` und die Zusatz-Allowlist."""
    values = settings_repo.get_many(db, ["share_host", "pages_host", "privacy_check_extra_hosts"])
    hosts = set(parse_extra_hosts(_scalar(values.get("privacy_check_extra_hosts"))))
    for key in ("share_host", "pages_host"):
        value = str(_scalar(values.get(key)) or "").strip().lower()
        if value:
            hosts.add(value)
    return hosts


def _scalar(value: Any) -> Any:
    if isinstance(value, dict) and "v" in value:
        return value["v"]
    return value


def hosts_key(hosts: set[str]) -> str:
    """Kurzer Fingerabdruck der eigenen Hosts — ändern sie sich, wird neu berechnet."""
    return hashlib.sha256("\n".join(sorted(hosts)).encode()).hexdigest()[:12]


def build_report(db: Session, vdir: Path, entry: str) -> dict:
    """``analyse`` mit den Hosts aus den Einstellungen, plus Messpunkt."""
    own = own_hosts(db)
    started = time.monotonic()
    report = analyse(vdir, entry, own)
    elapsed = time.monotonic() - started
    if elapsed >= SLOW_LOG_SECONDS:
        log.info("privacy_check: %.2fs for %s", elapsed, vdir)
    report["hk"] = hosts_key(own)
    return report


def is_current(report: Any, key: str) -> bool:
    """Bericht passt zur Analyse-Version und zu den aktuellen eigenen Hosts."""
    return (
        isinstance(report, dict)
        and isinstance(report.get("v"), int)
        and report["v"] >= ANALYZER_VERSION
        and report.get("hk") == key
    )


def summary(report: Any) -> tuple[str | None, list[str] | None, list[str] | None]:
    """``(privacy_level, privacy_hosts, privacy_signals)`` für Listen — ohne Neuberechnung."""
    if not isinstance(report, dict) or report.get("level") not in LEVELS:
        return None, None, None
    hosts = [h["host"] for h in report.get("hosts") or [] if isinstance(h, dict) and "host" in h]
    signals = [s for s in report.get("signals") or [] if s in SIGNALS]
    return report["level"], hosts, signals
