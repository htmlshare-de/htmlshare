"""Gruppen, Etappe C: Einstellungen je Gruppe.

Siehe ADR 0010.

Rein additiv: Tabelle ``group_settings`` mit einer Zeile je abweichender
Einstellung. Keine Zeile = die Gruppe folgt der Instanz. Welche Schlüssel
erlaubt sind, steht im Code (``services/group_settings.py``), nicht in der
Datenbank.

Revision ID: 0040
Revises: 0039
Create Date: 2026-11-25
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0040"
down_revision: Union[str, Sequence[str], None] = "0039"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "group_settings",
        sa.Column(
            "group_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "groups.id", ondelete="CASCADE", name=op.f("fk_group_settings_group_id_groups")
            ),
            primary_key=True,
        ),
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("value", postgresql.JSONB(), nullable=False),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name=op.f("fk_group_settings_updated_by_users")
            ),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("group_settings")
