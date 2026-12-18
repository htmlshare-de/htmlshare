"""Schutz je Gruppe, Etappe C: Zähler für verschickte und gehaltene Mails.


Rein additiv: Tabelle ``mail_usage``. Eine Zeile je Kalendertag (Ortszeit),
Gruppe und Art der Mail. Keine Adressen, keine Betreffs.
``services/mail_limits.py`` löscht Zeilen nach 90 Tagen.

Revision ID: 0043
Revises: 0042
Create Date: 2026-11-26
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0043"
down_revision: Union[str, Sequence[str], None] = "0042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "mail_usage",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column(
            "group_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "groups.id", ondelete="CASCADE", name=op.f("fk_mail_usage_group_id_groups")
            ),
            nullable=True,
        ),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("sent", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("held", sa.Integer(), nullable=False, server_default="0"),
    )
    # NULL = ohne Gruppe; für die Eindeutigkeit zählt es als 0.
    op.execute(
        "CREATE UNIQUE INDEX uq_mail_usage_day_group_kind "
        "ON mail_usage (day, (COALESCE(group_id, 0)), kind)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_mail_usage_day_group_kind")
    op.drop_table("mail_usage")
