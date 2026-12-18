"""Linksammlung: Tabellen ``link_folders`` und ``links``.


Rein additiv: zwei neue Tabellen. ``folders``, ``folder_shares``, ``pages``
und ``page_shares`` werden nicht angefasst — Kürzel und damit alle Adressen
unter ``/p/`` und ``/f/`` bleiben, wie sie sind.

Revision ID: 0046
Revises: 0045
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0046"
down_revision: Union[str, Sequence[str], None] = "0045"
branch_labels = None
depends_on = None


def _stamps() -> list[sa.Column]:
    return [
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    ]


def upgrade() -> None:
    op.create_table(
        "link_folders",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_link_folders_user_id_users")
            ),
            nullable=False,
        ),
        sa.Column(
            "parent_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "link_folders.id",
                ondelete="CASCADE",
                name=op.f("fk_link_folders_parent_id_link_folders"),
            ),
            nullable=True,
        ),
        sa.Column("name", sa.String(120), nullable=False),
        *_stamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_link_folders")),
    )
    op.create_index("ix_link_folders_user_parent", "link_folders", ["user_id", "parent_id"])

    op.create_table(
        "links",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("uuid", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name=op.f("fk_links_user_id_users")),
            nullable=False,
        ),
        sa.Column(
            "folder_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "link_folders.id", ondelete="CASCADE", name=op.f("fk_links_folder_id_link_folders")
            ),
            nullable=True,
        ),
        sa.Column("url", sa.String(2000), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("fetched_title", sa.String(200), nullable=True),
        sa.Column("note", sa.String(1000), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("image_mode", sa.String(), nullable=False, server_default="auto"),
        sa.Column(
            "variants",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("preview_state", sa.String(), nullable=False, server_default="pending"),
        sa.Column("preview_attempts", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("preview_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "internal_page_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "pages.id", ondelete="SET NULL", name=op.f("fk_links_internal_page_id_pages")
            ),
            nullable=True,
        ),
        *_stamps(),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_links")),
        sa.UniqueConstraint("uuid", name=op.f("uq_links_uuid")),
        sa.CheckConstraint("url ~ '^https?://'", name=op.f("ck_links_url_scheme")),
        sa.CheckConstraint(
            "image_mode IN ('auto','screenshot','site','icon','custom')",
            name=op.f("ck_links_image_mode"),
        ),
        sa.CheckConstraint(
            "preview_state IN ('pending','ready','failed')", name=op.f("ck_links_preview_state")
        ),
    )
    op.create_index("ix_links_user_folder", "links", ["user_id", "folder_id"])
    op.create_index(
        "ix_links_preview_pending",
        "links",
        ["updated_at"],
        postgresql_where=sa.text("preview_state = 'pending' AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    # Die Bilder unter uploads/_links/ bleiben liegen und sind danach verwaist.
    op.drop_index("ix_links_preview_pending", table_name="links")
    op.drop_index("ix_links_user_folder", table_name="links")
    op.drop_table("links")
    op.drop_index("ix_link_folders_user_parent", table_name="link_folders")
    op.drop_table("link_folders")
