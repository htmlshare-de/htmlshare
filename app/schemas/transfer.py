"""Schemata für den Versand an Kolleg:innen (Postkorb, ``/api/v1/transfers``)."""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

TransferStatus = Literal["pending", "accepted", "declined", "withdrawn", "expired"]


class PersonOut(BaseModel):
    """Eintrag der Empfängerliste — bewusst ohne E-Mail (Datenschutz)."""

    id: int
    display_name: str


class TransferCreate(BaseModel):
    page_ids: List[int] = Field(default=[], max_length=500)
    folder_ids: List[int] = Field(default=[], max_length=500)
    recipient_ids: List[int] = Field(min_length=1, max_length=50)
    note: Optional[str] = Field(default=None, max_length=500)


class TransferAccept(BaseModel):
    target_folder_id: Optional[int] = None


class TransferOut(BaseModel):
    id: int
    status: TransferStatus
    title: str
    page_count: int
    folder_count: int
    size_bytes: int
    note: Optional[str] = None
    sender: PersonOut
    recipient: PersonOut
    created_at: datetime
    expires_at: datetime
    decided_at: Optional[datetime] = None
    # Nach dem Annehmen: oberste neue Elemente (nur für die Empfänger:in).
    root_folder_ids: List[int] = []
    root_page_ids: List[int] = []


class InboxCount(BaseModel):
    pending: int
    # Eigene gesendete, noch nicht abgeholte Sendungen (zurückziehbar).
    sent_pending: int = 0


class TransferTreeNode(BaseModel):
    type: Literal["folder", "page"]
    name: str
    # Nur bei Seiten: Art (html | scorm | video) und Größe aller Dateien.
    kind: Optional[str] = None
    size_bytes: Optional[int] = None
    children: List["TransferTreeNode"] = []


TransferTreeNode.model_rebuild()
