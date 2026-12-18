"""Eingaben der Schüler:innen serverseitig speichern.

``page_shares.responses_mode`` — Stufe je Freigabe:
- ``off`` (Standard), ``resume`` (Weitermachen, Lehrkraft sieht nichts),
  ``collect`` (Weitermachen und Einsammeln).

``share_responses`` — ein Stand je Code und Freigabe. Der Code ist der
einzige Schlüssel zum Stand; es gibt weder Namen noch IP-Adressen.

Achtung beim Downgrade: Tabelle und Spalte entfallen, die gespeicherten
Stände sind dann weg.


Revision ID: 0018
Revises: 0017
Create Date: 2026-10-13
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018"
down_revision: Union[str, Sequence[str], None] = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "page_shares",
        sa.Column("responses_mode", sa.String(), nullable=False, server_default="off"),
    )
    # op.f(): fertiger Name, die Naming-Convention hängt nichts mehr davor.
    op.create_check_constraint(
        op.f("ck_page_shares_responses_mode"),
        "page_shares",
        "responses_mode IN ('off','resume','collect')",
    )
    op.create_table(
        "share_responses",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "share_id",
            sa.BigInteger(),
            sa.ForeignKey("page_shares.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("code", sa.String(), nullable=False),
        sa.Column(
            "state",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("page_version", sa.Integer(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("score_max", sa.Float(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "uq_share_responses_share_code",
        "share_responses",
        ["share_id", "code"],
        unique=True,
    )
    op.create_index("ix_share_responses_updated", "share_responses", ["updated_at"])


def downgrade() -> None:
    op.drop_index("ix_share_responses_updated", table_name="share_responses")
    op.drop_index("uq_share_responses_share_code", table_name="share_responses")
    op.drop_table("share_responses")
    op.drop_constraint(op.f("ck_page_shares_responses_mode"), "page_shares", type_="check")
    op.drop_column("page_shares", "responses_mode")
