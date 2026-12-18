"""Folder-Sharing: Slug, is_public, Passwort, Ablaufdatum auf folders.

Revision ID: 0002
Revises: 0001
Create Date: 2026-05-17
"""
from __future__ import annotations

import secrets
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Erweitere `folders` um die Freigabe-Felder analog zu `pages`."""

    # 1) Spalten anlegen — slug initial nullable, damit wir Werte für Bestand befüllen können
    op.add_column("folders", sa.Column("slug", sa.String, nullable=True))
    op.add_column("folders", sa.Column("custom_slug", sa.String, nullable=True))
    op.add_column(
        "folders",
        sa.Column("is_public", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("folders", sa.Column("password_hash", sa.String, nullable=True))
    op.add_column("folders", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))

    # 2) Slugs für bestehende Ordner generieren
    bind = op.get_bind()
    rows = bind.execute(sa.text("SELECT id FROM folders WHERE slug IS NULL")).fetchall()
    for row in rows:
        # extrem unwahrscheinliche Kollision, aber Sicherheit pro Slug
        while True:
            candidate = secrets.token_urlsafe(8)[:8]
            existing = bind.execute(
                sa.text("SELECT 1 FROM folders WHERE slug = :s"), {"s": candidate}
            ).first()
            if not existing:
                break
        bind.execute(
            sa.text("UPDATE folders SET slug = :s WHERE id = :id"),
            {"s": candidate, "id": row.id},
        )

    # 3) Slug jetzt NOT NULL
    op.alter_column("folders", "slug", nullable=False)

    # 4) Partial-Unique-Indexes analog zu pages (Soft-Delete-kompatibel)
    op.create_index(
        "uq_folders_slug",
        "folders",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_folders_custom_slug",
        "folders",
        ["custom_slug"],
        unique=True,
        postgresql_where=sa.text("custom_slug IS NOT NULL AND deleted_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_folders_custom_slug", table_name="folders")
    op.drop_index("uq_folders_slug", table_name="folders")
    op.drop_column("folders", "expires_at")
    op.drop_column("folders", "password_hash")
    op.drop_column("folders", "is_public")
    op.drop_column("folders", "custom_slug")
    op.drop_column("folders", "slug")
