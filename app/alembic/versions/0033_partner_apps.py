"""Partner-Apps und Kontenzuordnung (ADR 0008).


Hin (rein additiv, keine Daten-Änderung):

1. Tabelle ``partner_apps`` (Schlüssel als SHA-256, Aktionen, Pflicht-Ablauf,
   Widerruf, Erinnerung; ``created_by`` → ``users`` ON DELETE SET NULL).
2. Tabelle ``partner_links`` (Zuordnung je Person; ``user_id`` → ``users``
   ON DELETE CASCADE, ``decided_by`` ON DELETE SET NULL).
3. ``pages.partner_app_id`` (nullable, ON DELETE SET NULL).
4. ``page_versions.source`` erlaubt zusätzlich ``partner``.

Die neuen Rechte (``system.partner_apps``, ``admin.partner_links``,
``tokens.partner``) trägt der Start-Abgleich ``permissions.sync_code_to_db``
mit ihren Standards ein — wie bei jedem neuen Recht seit 0032.

Rückweg: ``partner``-Versionen werden ``upload``, Spalte und Tabellen
verschwinden.

Revision ID: 0033
Revises: 0032
Create Date: 2026-11-08
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0033"
down_revision: Union[str, Sequence[str], None] = "0032"
branch_labels = None
depends_on = None

_SOURCES_OLD = "('upload','rollback','github','import','transfer','mcp')"
_SOURCES_NEW = "('upload','rollback','github','import','transfer','mcp','partner')"


def upgrade() -> None:
    op.create_table(
        "partner_apps",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("key_hash", sa.String(), nullable=False),
        sa.Column("key_prefix", sa.String(), nullable=False),
        sa.Column("actions", JSONB(), nullable=False, server_default="[]"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("key_rotated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("use_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reminder_sent_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL",
                name=op.f("fk_partner_apps_created_by_users"),
            ),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("key_hash", name=op.f("uq_partner_apps_key_hash")),
        sa.CheckConstraint("length(name) > 0", name=op.f("ck_partner_apps_name_nonempty")),
    )
    op.create_index(
        "ux_partner_apps_name_active",
        "partner_apps",
        [sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )

    op.create_table(
        "partner_links",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "partner_app_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "partner_apps.id", ondelete="CASCADE",
                name=op.f("fk_partner_links_partner_app_id_partner_apps"),
            ),
            nullable=False,
        ),
        sa.Column("ref", sa.String(), nullable=False),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("proposed_email", sa.String(), nullable=True),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_partner_links_user_id_users"),
            ),
            nullable=True,
        ),
        sa.Column(
            "proposed_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "decided_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name=op.f("fk_partner_links_decided_by_users"),
            ),
            nullable=True,
        ),
        sa.Column("disconnected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("disconnected_by", sa.String(), nullable=True),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("ref", name=op.f("uq_partner_links_ref")),
        sa.CheckConstraint(
            "status IN ('pending','confirmed','rejected','disconnected')",
            name=op.f("ck_partner_links_status"),
        ),
        sa.CheckConstraint(
            "disconnected_by IS NULL OR disconnected_by IN ('user','admin','partner')",
            name=op.f("ck_partner_links_disconnected_by"),
        ),
    )
    op.create_index(
        "ux_partner_links_confirmed",
        "partner_links",
        ["partner_app_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'confirmed'"),
    )
    op.create_index(
        "ux_partner_links_pending",
        "partner_links",
        ["partner_app_id", "proposed_email"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index("ix_partner_links_user_id", "partner_links", ["user_id"])

    op.add_column(
        "pages",
        sa.Column(
            "partner_app_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "partner_apps.id", ondelete="SET NULL",
                name=op.f("fk_pages_partner_app_id_partner_apps"),
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_pages_partner_app_id",
        "pages",
        ["partner_app_id"],
        postgresql_where=sa.text("partner_app_id IS NOT NULL"),
    )

    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source", "page_versions", f"source IN {_SOURCES_NEW}"
    )


def downgrade() -> None:
    op.execute("UPDATE page_versions SET source = 'upload' WHERE source = 'partner'")
    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source", "page_versions", f"source IN {_SOURCES_OLD}"
    )
    op.drop_index("ix_pages_partner_app_id", table_name="pages")
    op.drop_column("pages", "partner_app_id")
    op.drop_index("ix_partner_links_user_id", table_name="partner_links")
    op.drop_index("ux_partner_links_pending", table_name="partner_links")
    op.drop_index("ux_partner_links_confirmed", table_name="partner_links")
    op.drop_table("partner_links")
    op.drop_index("ux_partner_apps_name_active", table_name="partner_apps")
    op.drop_table("partner_apps")
