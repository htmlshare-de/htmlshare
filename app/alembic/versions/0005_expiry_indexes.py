"""Indizes auf expires_at für effizientes "läuft demnächst ab"-Lookup.

Die Spalten ``pages.expires_at`` und ``folders.expires_at`` existieren bereits
(0001 bzw. 0002). Diese Migration legt nur Partial-Indizes an — gefiltert auf
aktive, öffentliche Items, weil nur diese für die Sidebar/Freigaben-Seite
relevant sind. Das hält den Index klein und schreibarm.

Revision ID: 0005
Revises: 0004
Create Date: 2026-05-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: Union[str, Sequence[str], None] = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_pages_expires_at",
        "pages",
        ["expires_at"],
        postgresql_where=sa.text(
            "expires_at IS NOT NULL AND deleted_at IS NULL AND is_public = true"
        ),
    )
    op.create_index(
        "ix_folders_expires_at",
        "folders",
        ["expires_at"],
        postgresql_where=sa.text(
            "expires_at IS NOT NULL AND deleted_at IS NULL AND is_public = true"
        ),
    )


def downgrade() -> None:
    op.drop_index("ix_folders_expires_at", table_name="folders")
    op.drop_index("ix_pages_expires_at", table_name="pages")
