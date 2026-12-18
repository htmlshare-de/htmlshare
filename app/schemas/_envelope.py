"""Response-Envelope nach erfolgreiche und Fehler-Antworten."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class Meta(BaseModel):
    """Allgemeine Metadaten, immer in einer erfolgreichen Antwort."""

    version: str = "v1"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class Pagination(BaseModel):
    """Pagination-Metadaten für Listen-Endpunkte."""

    total: int
    limit: int
    offset: int


class Envelope(BaseModel, Generic[T]):
    """Erfolgs-Envelope `{data, meta}`."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    data: T
    meta: Meta = Field(default_factory=Meta)


class ListMeta(Meta):
    """``Meta`` plus ``pagination`` — wird automatisch von ``page_meta`` befüllt."""

    pagination: Pagination


class ListEnvelope(BaseModel, Generic[T]):
    """Listen-Envelope mit Pagination-Meta. Pflicht für Endpunkte mit
    ``page_meta()``, sonst filtert Pydantic das ``pagination``-Feld beim
    Serialisieren aus (``Envelope.meta`` ist nur ``Meta``)."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    data: T
    meta: ListMeta


class ErrorBody(BaseModel):
    code: str
    message: str
    field: str | None = None


class ErrorEnvelope(BaseModel):
    """Fehler-Envelope `{error: {...}}`."""

    error: ErrorBody


def envelope(data: T) -> Envelope[T]:
    """Bequeme Erstellung eines Erfolg-Envelopes ohne Boilerplate."""
    return Envelope(data=data)


def page_meta(total: int, limit: int, offset: int) -> ListMeta:
    """Pagination-Meta für Listen-Antworten."""
    return ListMeta(pagination=Pagination(total=total, limit=limit, offset=offset))
