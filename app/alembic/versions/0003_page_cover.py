"""Page-Vorschau: cover_filename auf pages.

Revision ID: 0003
Revises: 0002
Create Date: 2026-05-17
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: Union[str, Sequence[str], None] = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pages", sa.Column("cover_filename", sa.String, nullable=True))


def downgrade() -> None:
    op.drop_column("pages", "cover_filename")
