"""Pages: server_default für is_public auf false (safe-by-default).

Bestehende Zeilen bleiben unverändert; nur der Default für künftige
INSERTs ohne explizites is_public wird gekippt. Schützt unbeaufsichtigte
API-Clients (z.B. Claude Code) davor, Pages versehentlich öffentlich
anzulegen.

Revision ID: 0004
Revises: 0003
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "pages",
        "is_public",
        server_default=sa.text("false"),
        existing_type=sa.Boolean(),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "pages",
        "is_public",
        server_default=sa.text("true"),
        existing_type=sa.Boolean(),
        existing_nullable=False,
    )
