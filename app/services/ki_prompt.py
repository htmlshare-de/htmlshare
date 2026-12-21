"""Kontextprompt für Seiten, die eine KI baut — die Regeln von HTMLShare als Text.

Lehrkräfte kopieren ihn unter ``/hilfe/ki-prompt``, geben ihn der KI zuerst
und hängen ihren Wunsch an. Grenzwerte und Host kommen live aus Config und
Einstellungen, der Abschnitt „Eingaben speichern“ erscheint nur, wenn die
Funktion an ist, der Abschnitt „Direkt veröffentlichen“ nur, wenn der
MCP-Endpunkt wirksam ist (``api_tokens_enabled`` und ``mcp_enabled``). Vorlage: ``app/templates/prompts/ki-seite.txt.j2``;
die Regel-Abschnitte stehen in ``_regeln.txt.j2`` und gehen auch in den Skill
``lernseite-bauen`` (``services/mcp_skills.py``).

Ändern sich die Regeln (neue Inhalte, andere Grenzen), ``PROMPT_VERSION``
hochzählen — so erkennt man weitergereichte alte Fassungen.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from sqlalchemy.orm import Session

from ..config import get_settings
from . import mcp_tools
from . import responses as responses_svc
from . import settings as settings_repo

PROMPT_VERSION = "6 (2026-12)"
FILENAME = "HTMLShare-KI-Prompt.txt"

# Reiner Text: kein Autoescape, sonst würden < und & in Beispielen verbogen.
_env = Environment(
    loader=FileSystemLoader("app/templates/prompts"),
    autoescape=False,
    undefined=StrictUndefined,
    keep_trailing_newline=True,
)


def context(db: Session) -> dict:
    """Werte für die Vorlagen — auch für die Skills (``services/mcp_skills.py``)."""
    pages_host = (
        settings_repo.get_scalar(db, "pages_host", "")
        or settings_repo.get_scalar(db, "share_host", "")
        or "SEITEN-ADRESSE"
    )
    return dict(
        version=PROMPT_VERSION,
        pages_host=pages_host,
        max_mb=get_settings().max_upload_mb,
        max_kb=responses_svc.max_state_bytes(db) // 1024,
        reserved_dir=responses_svc.RESERVED_DIR,
        responses_enabled=responses_svc.is_enabled(db),
        mcp_enabled=mcp_tools.is_enabled(db),
        mcp_max_mb=mcp_tools.html_limit_bytes() // (1024 * 1024),
        # Mein Wissen (ADR 0015): Instanz oder irgendeine Gruppe an — je Instanz
        # gleich, damit die Skills für alle Konten denselben Text haben (K5).
        knowledge_any=knowledge_any(db),
    )


def knowledge_any(db: Session) -> bool:
    from . import group_settings
    from . import knowledge as knowledge_svc

    return group_settings.scoped_or_any(db, knowledge_svc.setting_on)


@dataclass
class KnowledgeOptions:
    """„Mein Wissen einbeziehen“ (ADR 0015, W6): Hausregeln und gewählte Themen."""

    include: bool = False
    topics: list[str] = field(default_factory=list)


def _knowledge_block(db: Session, user, options: KnowledgeOptions | None) -> dict | None:
    """Gültige Hausregeln und Themen des Kontos für den Prompt. Vorlagen-HTML
    steht nie im Prompt. ``None``, wenn nichts dazukommt."""
    from . import knowledge as knowledge_svc

    if user is None or options is None or not options.include:
        return None
    if not knowledge_svc.is_on(db, user):
        return None
    rules = [
        {"key": it.entry.key, "title": it.active.title, "body": (it.active.body or "").strip()}
        for it in knowledge_svc.rules(db, user.id)
    ]
    topics = []
    for key in dict.fromkeys(options.topics):
        for it in knowledge_svc.by_key(db, user.id, key):
            if it.entry.kind == "topic":
                topics.append({
                    "key": it.entry.key, "title": it.active.title,
                    "use_when": it.active.use_when, "body": (it.active.body or "").strip(),
                })
    return {"rules": rules, "topics": topics}


def render(db: Session, user=None, knowledge: KnowledgeOptions | None = None) -> str:
    """Ohne ``knowledge`` (oder ohne ``include``) Byte für Byte der allgemeine Text."""
    return _env.get_template("ki-seite.txt.j2").render(
        **context(db), knowledge=_knowledge_block(db, user, knowledge)
    )
