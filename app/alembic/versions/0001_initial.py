"""Initial-Schema für HTMLShare (13 Tabellen, Indexes inkl. partial-unique).

Revision ID: 0001
Revises:
Create Date: 2026-05-16
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Lege alle Pflicht- und App-Tabellen samt Indexes an."""

    # pgcrypto wird für gen_random_uuid() (pages.uuid-Default) benoetigt
    # und kann auch von zukünftigen Migrations vorausgesetzt werden.
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    # --- users ---------------------------------------------------------
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("username", sa.String, nullable=False),
        sa.Column("email", sa.String, nullable=False),
        sa.Column("password_hash", sa.String, nullable=True),
        sa.Column(
            "role", sa.String, nullable=False, server_default=sa.text("'teacher'")
        ),
        sa.Column(
            "is_active", sa.Boolean, nullable=False, server_default=sa.text("true")
        ),
        sa.Column(
            "must_change_pw",
            sa.Boolean,
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column(
            "storage_mb", sa.Integer, nullable=False, server_default=sa.text("100")
        ),
        sa.Column("theme_pref", sa.String, nullable=True),
        sa.Column(
            "invited_by",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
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
        sa.CheckConstraint("role IN ('admin','teacher')", name="ck_users_role"),
        sa.CheckConstraint(
            "theme_pref IN ('light','dark')", name="ck_users_theme_pref"
        ),
    )
    # Partial unique für Soft-Delete-Wiedereinführbarkeit
    op.create_index(
        "uq_users_username_active",
        "users",
        ["username"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "uq_users_email_active",
        "users",
        [sa.text("lower(email)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # --- sessions ------------------------------------------------------
    op.create_table(
        "sessions",
        sa.Column("token", sa.String, primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_hash", sa.String, nullable=True),
        sa.Column("user_agent", sa.String, nullable=True),
    )
    op.create_index("ix_sessions_user", "sessions", ["user_id"])

    # --- user_tokens (invite + reset) ----------------------------------
    op.create_table(
        "user_tokens",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String, nullable=False, unique=True),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.CheckConstraint(
            "kind IN ('invite','password_reset')", name="ck_user_tokens_kind"
        ),
    )
    op.create_index(
        "ix_user_tokens_user_kind",
        "user_tokens",
        ["user_id", "kind"],
        postgresql_where=sa.text("used_at IS NULL"),
    )

    # --- api_tokens ----------------------------------------------------
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("token_hash", sa.String, nullable=False, unique=True),
        sa.Column("prefix", sa.String, nullable=False),
        sa.Column(
            "scope", sa.String, nullable=False, server_default=sa.text("'full'")
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("length(name) > 0", name="ck_api_tokens_name_nonempty"),
        sa.CheckConstraint(
            "scope IN ('full','read','upload')", name="ck_api_tokens_scope"
        ),
    )
    op.create_index(
        "ix_api_tokens_user",
        "api_tokens",
        ["user_id"],
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    # --- app_settings --------------------------------------------------
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String, primary_key=True),
        sa.Column("value", postgresql.JSONB, nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_by", sa.BigInteger, sa.ForeignKey("users.id"), nullable=True
        ),
    )

    # --- audit_log -----------------------------------------------------
    op.create_table(
        "audit_log",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "actor_user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String, nullable=False),
        sa.Column("target_type", sa.String, nullable=True),
        sa.Column("target_id", sa.BigInteger, nullable=True),
        sa.Column("payload", postgresql.JSONB, nullable=True),
        sa.Column("ip", sa.String, nullable=True),
        sa.Column("user_agent", sa.String, nullable=True),
    )
    op.create_index(
        "ix_audit_log_actor_user_id",
        "audit_log",
        ["actor_user_id", sa.text("occurred_at DESC")],
    )
    op.create_index(
        "ix_audit_log_action",
        "audit_log",
        ["action", sa.text("occurred_at DESC")],
    )

    # --- folders -------------------------------------------------------
    op.create_table(
        "folders",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "parent_id",
            sa.BigInteger,
            sa.ForeignKey("folders.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("name", sa.String, nullable=False),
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
    )
    op.create_index(
        "ix_folders_user_id",
        "folders",
        ["user_id", "parent_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # --- pages ---------------------------------------------------------
    op.create_table(
        "pages",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "folder_id",
            sa.BigInteger,
            sa.ForeignKey("folders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "uuid",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("slug", sa.String, nullable=False),
        sa.Column("custom_slug", sa.String, nullable=True),
        sa.Column("title", sa.String, nullable=False),
        sa.Column(
            "active_version", sa.Integer, nullable=False, server_default=sa.text("1")
        ),
        sa.Column(
            "entry_file",
            sa.String,
            nullable=False,
            server_default=sa.text("'index.html'"),
        ),
        sa.Column(
            "is_public", sa.Boolean, nullable=False, server_default=sa.text("true")
        ),
        sa.Column("password_hash", sa.String, nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "downloads", sa.Integer, nullable=False, server_default=sa.text("0")
        ),
        sa.Column(
            "storage_bytes",
            sa.BigInteger,
            nullable=False,
            server_default=sa.text("0"),
        ),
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
    )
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
        postgresql_where=sa.text("custom_slug IS NOT NULL AND deleted_at IS NULL"),
    )
    op.create_index(
        "ix_pages_user_id",
        "pages",
        ["user_id", "folder_id"],
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # --- page_versions -------------------------------------------------
    op.create_table(
        "page_versions",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "page_id",
            sa.BigInteger,
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("entry_file", sa.String, nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("note", sa.String, nullable=True),
        sa.Column("source", sa.String, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "source IN ('upload','rollback','github')", name="ck_page_versions_source"
        ),
        sa.UniqueConstraint("page_id", "version", name="uq_page_versions_page_id"),
    )

    # --- tags ----------------------------------------------------------
    op.create_table(
        "tags",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "user_id",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String, nullable=False),
        sa.Column(
            "color",
            sa.String,
            nullable=False,
            server_default=sa.text("'#0d6efd'"),
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(r"color ~ '^#[0-9a-fA-F]{6}$'", name="ck_tags_color_hex"),
    )
    op.create_index(
        "uq_tags_user_name",
        "tags",
        ["user_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # --- page_tags -----------------------------------------------------
    op.create_table(
        "page_tags",
        sa.Column(
            "page_id",
            sa.BigInteger,
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "tag_id",
            sa.BigInteger,
            sa.ForeignKey("tags.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )

    # --- github_links --------------------------------------------------
    op.create_table(
        "github_links",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "page_id",
            sa.BigInteger,
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("repo", sa.String, nullable=False),
        sa.Column(
            "branch", sa.String, nullable=False, server_default=sa.text("'main'")
        ),
        sa.Column(
            "file_path",
            sa.String,
            nullable=False,
            server_default=sa.text("'index.html'"),
        ),
        sa.Column("gh_token_enc", sa.String, nullable=True),
        sa.Column("webhook_secret", sa.String, nullable=False),
        sa.Column(
            "auto_sync", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_event_id", sa.String, nullable=True),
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
    )

    # --- access_log ----------------------------------------------------
    op.create_table(
        "access_log",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "page_id",
            sa.BigInteger,
            sa.ForeignKey("pages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "accessed_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column("ip_hash", sa.String, nullable=True),
    )
    op.create_index(
        "ix_access_log_page_id",
        "access_log",
        ["page_id", sa.text("accessed_at DESC")],
    )


def downgrade() -> None:
    """Rollback in umgekehrter Abhängigkeitsreihenfolge."""
    op.drop_index("ix_access_log_page_id", table_name="access_log")
    op.drop_table("access_log")
    op.drop_table("github_links")
    op.drop_table("page_tags")
    op.drop_index("uq_tags_user_name", table_name="tags")
    op.drop_table("tags")
    op.drop_table("page_versions")
    op.drop_index("ix_pages_user_id", table_name="pages")
    op.drop_index("uq_pages_custom_slug", table_name="pages")
    op.drop_index("uq_pages_slug", table_name="pages")
    op.drop_table("pages")
    op.drop_index("ix_folders_user_id", table_name="folders")
    op.drop_table("folders")
    op.drop_index("ix_audit_log_action", table_name="audit_log")
    op.drop_index("ix_audit_log_actor_user_id", table_name="audit_log")
    op.drop_table("audit_log")
    op.drop_table("app_settings")
    op.drop_index("ix_api_tokens_user", table_name="api_tokens")
    op.drop_table("api_tokens")
    op.drop_index("ix_user_tokens_user_kind", table_name="user_tokens")
    op.drop_table("user_tokens")
    op.drop_index("ix_sessions_user", table_name="sessions")
    op.drop_table("sessions")
    op.drop_index("uq_users_email_active", table_name="users")
    op.drop_index("uq_users_username_active", table_name="users")
    op.drop_table("users")
