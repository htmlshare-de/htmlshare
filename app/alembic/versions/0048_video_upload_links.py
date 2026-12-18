"""Einmal-Adressen zum Ablegen eines Videos.

Rein additiv: Tabelle ``video_upload_links``. Das MCP-Werkzeug
``video_upload_link`` legt eine Zeile an; ``POST /vu/<token>`` verbraucht
sie. Gespeichert wird nur der SHA-256 des Tokens. Bestehende Tabellen und
damit alle Freigabe-Adressen bleiben unberührt.

Revision ID: 0048
Revises: 0047
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0048"
down_revision: Union[str, Sequence[str], None] = "0047"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "video_upload_links",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_video_upload_links_user_id_users")
            ),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column(
            "folder_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "folders.id",
                ondelete="SET NULL",
                name=op.f("fk_video_upload_links_folder_id_folders"),
            ),
            nullable=True,
        ),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "page_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "pages.id", ondelete="SET NULL", name=op.f("fk_video_upload_links_page_id_pages")
            ),
            nullable=True,
        ),
        sa.Column("api_token_id", sa.BigInteger(), nullable=True),
        sa.UniqueConstraint("token_hash", name=op.f("uq_video_upload_links_token_hash")),
    )
    op.create_index(
        "ix_video_upload_links_user", "video_upload_links", ["user_id", "expires_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_video_upload_links_user", table_name="video_upload_links")
    op.drop_table("video_upload_links")
