"""Datenschutz-Bericht je Version: ``page_versions.privacy_report``.

Der Bericht des Datenschutz-Checks (services/privacy_check.py) gehört genau
einer Version und verschwindet mit ihr — deshalb eine JSONB-Spalte statt
einer eigenen Tabelle. NULL heißt: noch nicht berechnet (Bestand) oder
Check abgeschaltet; der Bestand füllt sich beim ersten Lesen.

Ein Index auf ``(page_id, version)`` existiert bereits als
``uq_page_versions_page_id`` (Migration 0001).

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-05
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0021"
down_revision: Union[str, Sequence[str], None] = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "page_versions",
        sa.Column("privacy_report", postgresql.JSONB(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("page_versions", "privacy_report")
