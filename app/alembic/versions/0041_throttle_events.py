"""Zugriffsgrenzen: Protokoll erreichter Grenzen.


Rein additiv: Tabelle ``throttle_events``. Eine Zeile je 5-Minuten-Fenster,
Grenze, Adresse und Sache, mit Zähler. Die Adresse steht im Klartext;
``services/throttle_log.py`` löscht Zeilen nach 7 Tagen.

Revision ID: 0041
Revises: 0040
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0041"
down_revision: Union[str, Sequence[str], None] = "0040"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "throttle_events",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("bucket", sa.DateTime(timezone=True), nullable=False),
        sa.Column("limit_name", sa.String(40), nullable=False),
        sa.Column("scope", sa.String(8), nullable=False),
        sa.Column("level", sa.String(8), nullable=False),
        sa.Column("blocked", sa.Boolean(), nullable=False),
        sa.Column("ip", sa.String(45), nullable=False, server_default=""),
        sa.Column("subject_kind", sa.String(12), nullable=False, server_default=""),
        sa.Column("subject_ref", sa.String(255), nullable=False, server_default=""),
        sa.Column(
            "group_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "groups.id", ondelete="SET NULL", name=op.f("fk_throttle_events_group_id_groups")
            ),
            nullable=True,
        ),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.Column("last_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "bucket", "limit_name", "scope", "level", "blocked", "ip",
            "subject_kind", "subject_ref", name="uq_throttle_events_bucket",
        ),
    )
    op.create_index("ix_throttle_events_bucket", "throttle_events", ["bucket"])


def downgrade() -> None:
    op.drop_index("ix_throttle_events_bucket", table_name="throttle_events")
    op.drop_table("throttle_events")
