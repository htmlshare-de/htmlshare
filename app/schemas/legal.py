"""Pydantic-Schemata für die Nutzungsbedingungen (Admin- und User-Sicht)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class TermsAdminOut(BaseModel):
    """Admin-Sicht: aktueller Text + Metadaten."""

    text: str
    version: str
    interval_days: int
    last_updated_at: datetime


class TermsAdminUpdate(BaseModel):
    """Admin-Update — Text und/oder Intervall.

    ``trivial=True`` markiert eine kosmetische Änderung: Text wird neu
    gespeichert, Version (und damit Re-Acceptance) bleibt unverändert.
    """

    text: str = Field(min_length=10, max_length=50_000)
    interval_days: int = Field(ge=0, le=3650)
    trivial: bool = False


class TermsForUserOut(BaseModel):
    """User-Sicht: was im Modal angezeigt wird."""

    text: str
    version: str
    needs_acceptance: bool


class TermsAcceptIn(BaseModel):
    """Pflicht-Body für Accept — Version schützt vor Stale-Modal-Race."""

    version: str = Field(min_length=3, max_length=20)


class TermsRejectIn(BaseModel):
    """Pflicht-Body für Reject — gleicher Schutz; geht zusätzlich ins Audit."""

    version: str = Field(min_length=3, max_length=20)
