"""ToS-Re-Acceptance — pro User die letzte Zustimmung festhalten.

Ergänzt ``users`` um zwei Spalten:
- ``terms_accepted_at`` — Zeitstempel der letzten Zustimmung (UTC, nullable)
- ``terms_accepted_version`` — Version-String (z. B. ``v-a3f1c8d2``), gegen
  den die aktuelle Fassung verglichen wird

Beide Spalten sind nullable, weil Bestands-User vor der ersten Aufforderung
noch keine Zustimmung haben (sie sehen das Modal beim nächsten Login).

Kein Index — die Spalten werden ausschließlich pro Single-User-Lookup
gelesen (Session-Auth schlägt vorher auf ``users.id`` ein).

Revision ID: 0009
Revises: 0008
Create Date: 2026-05-21
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: Union[str, Sequence[str], None] = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("terms_accepted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("terms_accepted_version", sa.String(20), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("users", "terms_accepted_version")
    op.drop_column("users", "terms_accepted_at")
