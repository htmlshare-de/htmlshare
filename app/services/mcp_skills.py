"""Eingebaute Skills des MCP-Endpunkts (ADR 0011).

MCP-Erweiterung ``io.modelcontextprotocol/skills`` (SEP-2640, Stand Beta,
geprüft am 2026-11-30 gegen modelcontextprotocol.io und das Repo
``modelcontextprotocol/ext-skills``): Ein Skill ist ein Ordner mit einer
``SKILL.md`` (YAML-Frontmatter ``name`` + ``description``, darunter die
Anleitung). Der Server nennt ihn in ``skills/list`` mit Prüfsumme und Größe
jeder Datei und liefert die Datei über ``resources/read``.

Hier steht nur der Katalog und das Rendern, transportunabhängig wie
``mcp_tools.py``; das Protokoll macht ``routers/mcp.py``. Clients ohne die
Erweiterung bekommen denselben Text über das Werkzeug ``get_regeln``.

Grundsätze:
- **Nur eingebaute Skills**, keine Texte von Konten — sonst würde fremder
  Text zur Anweisung für die KI jeder verbundenen Lehrkraft.
- Der Inhalt hängt von der Instanz ab (Host, Grenzen, „Eingaben speichern“),
  nie von der Person.
- Prüfsumme und Größe kommen aus genau den Bytes, die ausgeliefert werden.
- Namen nur ``a-z``, ``0-9`` und ``-`` (Agent-Skills-Spec), keine Umlaute.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Callable

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from sqlalchemy.orm import Session

from . import ki_prompt
from . import responses as responses_svc
from . import settings as settings_repo
from . import video as video_service
from . import video_jobs

EXTENSION_ID = "io.modelcontextprotocol/skills"
URI_PREFIX = "skill://"
SKILL_FILE = "SKILL.md"
MIME_TYPE = "text/markdown"
# Frische-Hinweis für Clients; der Text ändert sich nur mit Einstellungen
# oder einem Update.
TTL_MS = 300_000
# Je Instanz gleich, aber nur mit Token lesbar: nicht in geteilte Caches.
CACHE_SCOPE = "private"

# Reiner Text: kein Autoescape. Zweiter Pfad für die gemeinsamen Regeln.
_env = Environment(
    loader=FileSystemLoader(["app/templates/skills", "app/templates/prompts"]),
    autoescape=False,
    undefined=StrictUndefined,
    keep_trailing_newline=True,
)


@dataclass(frozen=True)
class SkillSpec:
    name: str
    description: str
    # ``None`` = immer; sonst nur, wenn die Funktion auf der Instanz an ist.
    available: Callable[[Session], bool] | None = None

    @property
    def uri(self) -> str:
        return f"{URI_PREFIX}{self.name}/{SKILL_FILE}"

    @property
    def frontmatter(self) -> dict:
        return {"name": self.name, "description": self.description}


SKILLS: list[SkillSpec] = [
    SkillSpec(
        "lernseite-bauen",
        "Regeln für Lernseiten, die auf HTMLShare laufen sollen. Vor dem Bauen "
        "oder Überarbeiten einer HTML-Seite für Schüler:innen lesen.",
    ),
    SkillSpec(
        "seite-veroeffentlichen",
        "Eine fertige HTML-Seite auf HTMLShare veröffentlichen, eine bestehende "
        "Seite gezielt ändern oder eine ältere Version zurückholen.",
    ),
    SkillSpec(
        "seite-pruefen",
        "Eine bestehende HTMLShare-Seite auf Datenschutz, Technik und Bedienung "
        "prüfen und die Mängel nach Zustimmung in einer neuen Version beheben.",
    ),
    SkillSpec(
        "eingaben-speichern",
        "Eine Seite so umbauen, dass HTMLShare die Eingaben der Schüler:innen "
        "speichern kann (Felder, Quiz, eigener Spielstand).",
        available=responses_svc.is_enabled,
    ),
    SkillSpec(
        "seite-differenzieren",
        "Aus einer Lernseite Fassungen für verschiedene Lernstände machen "
        "(leicht, mittel, schwer) und als eigene Seiten anlegen.",
    ),
    SkillSpec(
        "seiten-sortieren",
        "Die eigenen Seiten auf HTMLShare in sinnvolle Ordner sortieren: "
        "Struktur vorschlagen, nach Zustimmung Ordner anlegen und Seiten verschieben.",
    ),
    SkillSpec(
        "versionen-aufraeumen",
        "Ältere Versionen der eigenen Seiten auf HTMLShare zählen und nach "
        "ausdrücklicher Zustimmung endgültig löschen.",
    ),
    SkillSpec(
        "konto-aufraeumen",
        "Das eigene HTMLShare-Konto aufräumen: doppelte Seiten und Entwürfe "
        "finden, in den Papierkorb legen, umbenennen, sortieren, alte Versionen löschen.",
    ),
    SkillSpec(
        "video-einbetten",
        "Ein Video auf HTMLShare ablegen und in eine Lernseite einbetten: "
        "Hochlade-Adresse holen, Einbett-Adresse finden, die Zeile in die Seite setzen.",
        available=video_service.is_enabled,
    ),
]

_BY_NAME: dict[str, SkillSpec] = {s.name: s for s in SKILLS}


def available(db: Session) -> list[SkillSpec]:
    """Skills, die auf dieser Instanz gelten (Reihenfolge wie ``SKILLS``)."""
    return [s for s in SKILLS if s.available is None or s.available(db)]


def by_name(db: Session, name: object) -> SkillSpec | None:
    spec = _BY_NAME.get(name) if isinstance(name, str) else None
    if spec is None or (spec.available is not None and not spec.available(db)):
        return None
    return spec


def by_uri(db: Session, uri: object) -> SkillSpec | None:
    """Nur die genaue Adresse ``skill://<name>/SKILL.md`` — nichts wird aufgelöst."""
    if not isinstance(uri, str) or not uri.startswith(URI_PREFIX):
        return None
    name, sep, rest = uri[len(URI_PREFIX):].partition("/")
    if not sep or rest != SKILL_FILE:
        return None
    return by_name(db, name)


def _context(db: Session) -> dict:
    ctx = ki_prompt.context(db)
    ctx["trash_days"] = int(settings_repo.get_scalar(db, "cleanup_soft_delete_days", 30) or 30)
    ctx["video_max_mb"] = video_service.max_upload_bytes(db) // (1024 * 1024)
    # Umwandlung (ADR 0013): instanzweit; ob das Konto sie darf, sagt das
    # Ergebnis von ``video_upload_link`` (``converts``).
    ctx["video_convert"] = video_jobs.configured() and video_jobs.is_enabled(db)
    ctx["video_input_mb"] = video_jobs.max_input_bytes(db) // (1024 * 1024)
    return ctx


def body(db: Session, spec: SkillSpec) -> str:
    """Die Anleitung ohne Frontmatter (für ``get_regeln``)."""
    return _env.get_template(f"{spec.name}.md.j2").render(**_context(db))


def render(db: Session, spec: SkillSpec) -> str:
    """Vollständige ``SKILL.md``. JSON-Text ist gültiges YAML in Anführungszeichen."""
    description = json.dumps(spec.description, ensure_ascii=False)
    return f"---\nname: {spec.name}\ndescription: {description}\n---\n\n{body(db, spec)}"


def content(db: Session, spec: SkillSpec) -> bytes:
    """Genau die Bytes, die ``resources/read`` als Text ausliefert."""
    return render(db, spec).encode("utf-8")


def _manifest_item(uri: str, data: bytes) -> dict:
    return {
        "uri": uri,
        "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
        "size": len(data),
    }


def entry(db: Session, spec: SkillSpec) -> dict:
    """Eintrag für ``skills/list`` und ``skills/get``."""
    return {
        "uri": spec.uri,
        "frontmatter": spec.frontmatter,
        "resources": [_manifest_item(spec.uri, content(db, spec))],
    }


def resource(db: Session, spec: SkillSpec) -> dict:
    """Eintrag für ``resources/list``."""
    return {
        "uri": spec.uri,
        "name": spec.name,
        "description": spec.description,
        "mimeType": MIME_TYPE,
        "size": len(content(db, spec)),
    }
