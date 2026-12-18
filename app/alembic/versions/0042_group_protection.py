"""Schutz je Gruppe, Etappe A: Notschalter und Speichergrenze.


Rein additiv: fünf Spalten an ``groups``. ``lock_mode`` NULL = nicht
gesperrt, ``max_storage_mb`` NULL = keine Grenze. Bestehende Zeilen bleiben
unverändert; Freigaben und ihre Adressen werden nicht angefasst.

Revision ID: 0042
Revises: 0041
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0042"
down_revision: Union[str, Sequence[str], None] = "0041"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("groups", sa.Column("lock_mode", sa.String(), nullable=True))
    op.add_column("groups", sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "groups",
        sa.Column(
            "locked_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name=op.f("fk_groups_locked_by_users")
            ),
            nullable=True,
        ),
    )
    op.add_column(
        "groups", sa.Column("lock_note", sa.String(), nullable=False, server_default="")
    )
    op.add_column("groups", sa.Column("max_storage_mb", sa.Integer(), nullable=True))
    op.create_check_constraint(
        op.f("ck_groups_lock_mode"),
        "groups",
        "lock_mode IS NULL OR lock_mode IN ('readonly', 'offline')",
    )
    op.create_check_constraint(
        op.f("ck_groups_lock_note_length"), "groups", "length(lock_note) <= 500"
    )
    op.create_check_constraint(
        op.f("ck_groups_max_storage_mb"),
        "groups",
        "max_storage_mb IS NULL OR max_storage_mb BETWEEN 1 AND 10000000",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_groups_max_storage_mb"), "groups", type_="check")
    op.drop_constraint(op.f("ck_groups_lock_note_length"), "groups", type_="check")
    op.drop_constraint(op.f("ck_groups_lock_mode"), "groups", type_="check")
    op.drop_column("groups", "max_storage_mb")
    op.drop_column("groups", "lock_note")
    op.drop_column("groups", "locked_by")
    op.drop_column("groups", "locked_at")
    op.drop_column("groups", "lock_mode")
