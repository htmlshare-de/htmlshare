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

from jinja2 import Environment, FileSystemLoader, StrictUndefined
from sqlalchemy.orm import Session

from ..config import get_settings
from . import mcp_tools
from . import responses as responses_svc
from . import settings as settings_repo

PROMPT_VERSION = "5 (2026-12)"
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


def render(db: Session) -> str:
    return _env.get_template("ki-seite.txt.j2").render(**context(db))
