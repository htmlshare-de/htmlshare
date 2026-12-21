"""Schemata für „Mein Wissen“ (``/api/v1/knowledge``, ADR 0015)."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

Kind = Literal["rule", "topic", "template"]
Status = Literal["active", "proposed"]


class KnowledgeVersionOut(BaseModel):
    """Eine Fassung. ``body`` nur, wo sie einzeln abgerufen wird."""

    version: int
    title: str
    use_when: str
    size_bytes: int
    source: str
    origin_label: str
    flag: str | None = None
    flag_text: str | None = None
    decision: str | None = None
    decided_at: datetime | None = None
    created_at: datetime
    was_valid: bool
    body: str | None = None
    page_version: int | None = None
    # Vorlage, einzeln abgerufen: HTML der Startdatei dieser Fassung.
    html: str | None = None


class KnowledgeEntryOut(BaseModel):
    id: int
    uuid: str
    kind: Kind
    key: str
    page_id: int | None = None
    active_version: int | None
    pending_version: int | None
    latest_version: int
    created_at: datetime
    updated_at: datetime
    # Gültige Fassung; ``None`` solange der Eintrag nur ein Vorschlag ist.
    active: KnowledgeVersionOut | None = None
    # Offener Vorschlag — nur bei Browser-Anmeldung.
    pending: KnowledgeVersionOut | None = None


class KnowledgeListOut(BaseModel):
    items: list[KnowledgeEntryOut]
    pending_count: int


class KnowledgeWriteOut(BaseModel):
    """Ergebnis eines Schreibvorgangs: gültig sofort oder Vorschlag."""

    entry: KnowledgeEntryOut
    version: int
    status: Status
    reason: str | None = None


class KnowledgeCreate(BaseModel):
    """``body`` bei Hausregeln und Themen, ``html`` bei Vorlagen."""

    kind: Kind
    key: str = Field(max_length=200)
    title: str = Field(max_length=500)
    use_when: str | None = Field(default=None, max_length=2000)
    body: str | None = None
    html: str | None = None


class KnowledgeUpdate(BaseModel):
    expected_version: int
    title: str | None = Field(default=None, max_length=500)
    use_when: str | None = Field(default=None, max_length=2000)
    body: str | None = None
    html: str | None = None


class KnowledgeFromPage(BaseModel):
    """„Als Vorlage verwenden“: Kopie der aktiven Version einer eigenen Seite."""

    key: str = Field(max_length=200)
    title: str | None = Field(default=None, max_length=500)
    use_when: str | None = Field(default=None, max_length=2000)


class KnowledgeRollback(BaseModel):
    version: int
