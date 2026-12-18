"""PDF-Knopf je Seite: Schüler:innen speichern ihr Blatt als PDF.


Rein additiv: eine Spalte an ``pages``. Vorgabe ``false`` — ohne dass die
Lehrkraft den Knopf einschaltet, bleibt jede Seite genau wie bisher.

Revision ID: 0050
Revises: 0049
Create Date: 2026-12-08
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0050"
down_revision: Union[str, Sequence[str], None] = "0049"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column(
            "pdf_enabled", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("pages", "pdf_enabled")
