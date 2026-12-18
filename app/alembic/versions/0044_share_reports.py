"""Schutz je Gruppe, Etappe D: „Seite melden“ und Sperre einzelner Freigaben.


Rein additiv: Tabelle ``share_reports`` und je drei Spalten an
``page_shares`` und ``folder_shares``. ``blocked_at`` NULL = nicht gesperrt.
Bestehende Zeilen bleiben unverändert — Kürzel, ``custom_slug`` und damit
alle Adressen werden nicht angefasst.

Revision ID: 0044
Revises: 0043
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0044"
down_revision: Union[str, Sequence[str], None] = "0043"
branch_labels = None
depends_on = None

SHARE_TABLES = ("page_shares", "folder_shares")


def upgrade() -> None:
    for table in SHARE_TABLES:
        op.add_column(table, sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=True))
        op.add_column(
            table,
            sa.Column(
                "blocked_by",
                sa.BigInteger(),
                sa.ForeignKey(
                    "users.id", ondelete="SET NULL", name=op.f(f"fk_{table}_blocked_by_users")
                ),
                nullable=True,
            ),
        )
        op.add_column(table, sa.Column("block_reason", sa.String(500), nullable=True))

    op.create_table(
        "share_reports",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("share_kind", sa.String(8), nullable=False),
        sa.Column("share_id", sa.BigInteger(), nullable=False),
        sa.Column(
            "owner_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_share_reports_owner_id_users")
            ),
            nullable=False,
        ),
        sa.Column(
            "group_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "groups.id", ondelete="SET NULL", name=op.f("fk_share_reports_group_id_groups")
            ),
            nullable=True,
        ),
        sa.Column("reason", sa.String(20), nullable=False),
        sa.Column("text", sa.String(1000), nullable=False, server_default=""),
        sa.Column("contact_email", sa.String(254), nullable=True),
        sa.Column("ip_hash", sa.String(64), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="open"),
        sa.Column(
            "handled_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name=op.f("fk_share_reports_handled_by_users")
            ),
            nullable=True,
        ),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(500), nullable=False, server_default=""),
        sa.CheckConstraint(
            "share_kind IN ('page', 'folder')", name=op.f("ck_share_reports_share_kind")
        ),
        sa.CheckConstraint(
            "status IN ('open', 'dismissed', 'blocked')", name=op.f("ck_share_reports_status")
        ),
    )
    op.create_index(
        "ix_share_reports_share", "share_reports", ["share_kind", "share_id", "status"]
    )
    op.create_index("ix_share_reports_status", "share_reports", ["status", "group_id"])


def downgrade() -> None:
    op.drop_index("ix_share_reports_status", table_name="share_reports")
    op.drop_index("ix_share_reports_share", table_name="share_reports")
    op.drop_table("share_reports")
    for table in SHARE_TABLES:
        op.drop_column(table, "block_reason")
        op.drop_column(table, "blocked_by")
        op.drop_column(table, "blocked_at")
