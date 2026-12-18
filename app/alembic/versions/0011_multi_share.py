"""Multi-Share je Page/Folder.

Ebene 2 freigegeben 2026-05-27. Modelliert "Freigabe" als eigene Entität,
sodass jede Page/jeder Folder N Shares mit unterschiedlichen Eigenschaften
(name, slug, custom_slug, is_public, password, expires_at) haben kann.

Bestehende Pages/Folders, die heute Sharing-Felder am Item tragen, werden
in eine "Standard"-Default-Share überführt; die URL bleibt stabil.

Folders ohne aktive Freigabe (kein is_public, kein Passwort, kein Custom-Slug,
kein Expiry) bekommen KEINE Default-Share — sie waren auch heute privat.

Revision ID: 0011
Revises: 0010
Create Date: 2026-05-27
"""
from __future__ import annotations

import secrets
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: Union[str, Sequence[str], None] = "0010"
branch_labels = None
depends_on = None


def _fresh_slug(bind, table: str) -> str:
    """Erzeugt einen freien Slug für ``table`` (page_shares oder folder_shares)."""
    while True:
        candidate = secrets.token_urlsafe(8)[:8]
        existing = bind.execute(
            sa.text(f"SELECT 1 FROM {table} WHERE slug = :s LIMIT 1"),
            {"s": candidate},
        ).first()
        if not existing:
            return candidate


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1) Neue Tabellen
    # ------------------------------------------------------------------
    op.create_table(
        "page_shares",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "page_id",
            sa.BigInteger,
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("slug", sa.String, nullable=False),
        sa.Column("custom_slug", sa.String, nullable=True),
        sa.Column(
            "is_public", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column("password_hash", sa.String, nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("length(name) > 0", name="ck_page_shares_name_nonempty"),
    )
    op.create_index(
        "uq_page_shares_slug",
        "page_shares",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_page_shares_custom_slug",
        "page_shares",
        ["custom_slug"],
        unique=True,
        postgresql_where=sa.text(
            "custom_slug IS NOT NULL AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        "ix_page_shares_page_id",
        "page_shares",
        ["page_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_page_shares_user_expires",
        "page_shares",
        ["user_id", "expires_at"],
        postgresql_where=sa.text(
            "deleted_at IS NULL AND is_public = true AND expires_at IS NOT NULL"
        ),
    )

    op.create_table(
        "folder_shares",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "folder_id",
            sa.BigInteger,
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("slug", sa.String, nullable=False),
        sa.Column("custom_slug", sa.String, nullable=True),
        sa.Column(
            "is_public", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column("password_hash", sa.String, nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("length(name) > 0", name="ck_folder_shares_name_nonempty"),
    )
    op.create_index(
        "uq_folder_shares_slug",
        "folder_shares",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_folder_shares_custom_slug",
        "folder_shares",
        ["custom_slug"],
        unique=True,
        postgresql_where=sa.text(
            "custom_slug IS NOT NULL AND deleted_at IS NULL"
        ),
    )
    op.create_index(
        "ix_folder_shares_folder_id",
        "folder_shares",
        ["folder_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_folder_shares_user_expires",
        "folder_shares",
        ["user_id", "expires_at"],
        postgresql_where=sa.text(
            "deleted_at IS NULL AND is_public = true AND expires_at IS NOT NULL"
        ),
    )

    # ------------------------------------------------------------------
    # 2) access_log.share_id
    # ------------------------------------------------------------------
    op.add_column(
        "access_log",
        sa.Column("share_id", sa.BigInteger, nullable=True),
    )
    op.create_foreign_key(
        "fk_access_log_share_id",
        "access_log",
        "page_shares",
        ["share_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_access_log_share_id",
        "access_log",
        ["share_id", sa.text("accessed_at DESC")],
        postgresql_where=sa.text("share_id IS NOT NULL"),
    )

    # ------------------------------------------------------------------
    # 3) Backfill: jede Page bekommt eine Default-Share
    # ------------------------------------------------------------------
    bind = op.get_bind()

    page_rows = bind.execute(
        sa.text(
            "SELECT id, user_id, slug, custom_slug, is_public, password_hash, "
            "expires_at, deleted_at, created_at, updated_at "
            "FROM pages WHERE slug IS NOT NULL"
        )
    ).fetchall()
    for row in page_rows:
        bind.execute(
            sa.text(
                "INSERT INTO page_shares "
                "(page_id, user_id, name, slug, custom_slug, is_public, "
                " password_hash, expires_at, deleted_at, created_at, updated_at) "
                "VALUES "
                "(:page_id, :user_id, :name, :slug, :custom_slug, :is_public, "
                " :password_hash, :expires_at, :deleted_at, :created_at, :updated_at)"
            ),
            {
                "page_id": row.id,
                "user_id": row.user_id,
                "name": "Standard",
                "slug": row.slug,
                "custom_slug": row.custom_slug,
                "is_public": row.is_public,
                "password_hash": row.password_hash,
                "expires_at": row.expires_at,
                "deleted_at": row.deleted_at,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            },
        )

    # Folder-Backfill: nur Folder, die tatsächlich freigegeben sind ODER
    # eine Identität über custom_slug/Passwort/Expiry tragen. Reine
    # Privat-Folder (nur Organisations-Container) bekommen keine Share.
    folder_rows = bind.execute(
        sa.text(
            "SELECT id, user_id, slug, custom_slug, is_public, password_hash, "
            "expires_at, deleted_at, created_at, updated_at "
            "FROM folders "
            "WHERE slug IS NOT NULL "
            "  AND (is_public = true "
            "       OR custom_slug IS NOT NULL "
            "       OR password_hash IS NOT NULL "
            "       OR expires_at IS NOT NULL)"
        )
    ).fetchall()
    for row in folder_rows:
        bind.execute(
            sa.text(
                "INSERT INTO folder_shares "
                "(folder_id, user_id, name, slug, custom_slug, is_public, "
                " password_hash, expires_at, deleted_at, created_at, updated_at) "
                "VALUES "
                "(:folder_id, :user_id, :name, :slug, :custom_slug, :is_public, "
                " :password_hash, :expires_at, :deleted_at, :created_at, :updated_at)"
            ),
            {
                "folder_id": row.id,
                "user_id": row.user_id,
                "name": "Standard",
                "slug": row.slug,
                "custom_slug": row.custom_slug,
                "is_public": row.is_public,
                "password_hash": row.password_hash,
                "expires_at": row.expires_at,
                "deleted_at": row.deleted_at,
                "created_at": row.created_at,
                "updated_at": row.updated_at,
            },
        )

    # ------------------------------------------------------------------
    # 4) Alte Indexe + Sharing-Spalten droppen
    # ------------------------------------------------------------------
    op.drop_index("uq_pages_slug", table_name="pages")
    op.drop_index("uq_pages_custom_slug", table_name="pages")
    op.drop_column("pages", "custom_slug")
    op.drop_column("pages", "is_public")
    op.drop_column("pages", "password_hash")
    op.drop_column("pages", "expires_at")
    op.drop_column("pages", "slug")

    op.drop_index("uq_folders_slug", table_name="folders")
    op.drop_index("uq_folders_custom_slug", table_name="folders")
    op.drop_column("folders", "custom_slug")
    op.drop_column("folders", "is_public")
    op.drop_column("folders", "password_hash")
    op.drop_column("folders", "expires_at")
    op.drop_column("folders", "slug")


def downgrade() -> None:
    """Rollback. Achtung: Mehrfach-Shares gehen verloren — wir behalten
    pro Item nur die älteste lebende Share als wiederhergestellten Item-Wert.
    """
    # 1) Spalten an pages/folders zurück (zuerst nullable, dann backfill, dann NOT NULL)
    op.add_column("pages", sa.Column("slug", sa.String, nullable=True))
    op.add_column("pages", sa.Column("custom_slug", sa.String, nullable=True))
    op.add_column(
        "pages",
        sa.Column("is_public", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("pages", sa.Column("password_hash", sa.String, nullable=True))
    op.add_column("pages", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))

    op.add_column("folders", sa.Column("slug", sa.String, nullable=True))
    op.add_column("folders", sa.Column("custom_slug", sa.String, nullable=True))
    op.add_column(
        "folders",
        sa.Column("is_public", sa.Boolean, nullable=False, server_default=sa.text("false")),
    )
    op.add_column("folders", sa.Column("password_hash", sa.String, nullable=True))
    op.add_column("folders", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))

    bind = op.get_bind()

    # Pro Page: älteste lebende Share als Wahrheits-Quelle
    bind.execute(
        sa.text(
            "UPDATE pages p SET "
            "  slug = s.slug, "
            "  custom_slug = s.custom_slug, "
            "  is_public = s.is_public, "
            "  password_hash = s.password_hash, "
            "  expires_at = s.expires_at "
            "FROM ( "
            "  SELECT DISTINCT ON (page_id) page_id, slug, custom_slug, is_public, "
            "         password_hash, expires_at "
            "  FROM page_shares "
            "  WHERE deleted_at IS NULL "
            "  ORDER BY page_id, created_at ASC, id ASC "
            ") s "
            "WHERE p.id = s.page_id"
        )
    )
    # Pages ohne Share bekommen einen frischen Random-Slug, damit die
    # NOT-NULL-Constraint nach dem Backfill nicht bricht.
    pages_without_slug = bind.execute(
        sa.text("SELECT id FROM pages WHERE slug IS NULL")
    ).fetchall()
    for row in pages_without_slug:
        candidate = secrets.token_urlsafe(8)[:8]
        bind.execute(
            sa.text("UPDATE pages SET slug = :s WHERE id = :id"),
            {"s": candidate, "id": row.id},
        )
    op.alter_column("pages", "slug", nullable=False)

    # Folders: analog, aber Folders OHNE Share behalten slug=random,
    # is_public bleibt false (Default).
    bind.execute(
        sa.text(
            "UPDATE folders f SET "
            "  slug = s.slug, "
            "  custom_slug = s.custom_slug, "
            "  is_public = s.is_public, "
            "  password_hash = s.password_hash, "
            "  expires_at = s.expires_at "
            "FROM ( "
            "  SELECT DISTINCT ON (folder_id) folder_id, slug, custom_slug, is_public, "
            "         password_hash, expires_at "
            "  FROM folder_shares "
            "  WHERE deleted_at IS NULL "
            "  ORDER BY folder_id, created_at ASC, id ASC "
            ") s "
            "WHERE f.id = s.folder_id"
        )
    )
    folders_without_slug = bind.execute(
        sa.text("SELECT id FROM folders WHERE slug IS NULL")
    ).fetchall()
    for row in folders_without_slug:
        candidate = secrets.token_urlsafe(8)[:8]
        bind.execute(
            sa.text("UPDATE folders SET slug = :s WHERE id = :id"),
            {"s": candidate, "id": row.id},
        )
    op.alter_column("folders", "slug", nullable=False)

    # 2) Indexe + Tabellen rückbaün
    op.create_index(
        "uq_pages_slug",
        "pages",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_pages_custom_slug",
        "pages",
        ["custom_slug"],
        unique=True,
        postgresql_where=sa.text(
            "custom_slug IS NOT NULL AND deleted_at IS NULL"
        ),
    )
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
        postgresql_where=sa.text(
            "custom_slug IS NOT NULL AND deleted_at IS NULL"
        ),
    )

    op.drop_index("ix_access_log_share_id", table_name="access_log")
    op.drop_constraint("fk_access_log_share_id", "access_log", type_="foreignkey")
    op.drop_column("access_log", "share_id")

    op.drop_index("ix_folder_shares_user_expires", table_name="folder_shares")
    op.drop_index("ix_folder_shares_folder_id", table_name="folder_shares")
    op.drop_index("uq_folder_shares_custom_slug", table_name="folder_shares")
    op.drop_index("uq_folder_shares_slug", table_name="folder_shares")
    op.drop_table("folder_shares")

    op.drop_index("ix_page_shares_user_expires", table_name="page_shares")
    op.drop_index("ix_page_shares_page_id", table_name="page_shares")
    op.drop_index("uq_page_shares_custom_slug", table_name="page_shares")
    op.drop_index("uq_page_shares_slug", table_name="page_shares")
    op.drop_table("page_shares")
