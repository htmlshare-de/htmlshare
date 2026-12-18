"""Gruppen: eine Instanz für mehrere Schulen und Kurse (Etappe A).

Siehe ADR 0010.

Hin (rein additiv, kein Backfill):

1. Tabelle ``groups`` (Name, Kürzel, dazu die Regeln je Gruppe:
   ``default_storage_mb`` und ``max_users``, beide NULL = keine Regel).
1a. Tabelle ``group_denied_permissions``: Rechte, die es in einer Gruppe
   nicht gibt.
2. ``users.group_id``, ``signup_invites.group_id`` (FK, RESTRICT) und
   ``audit_log.group_id`` (FK, SET NULL), alle NULL-fähig mit Index.

Ohne den Schalter ``groups_enabled`` bleiben alle ``group_id`` leer und die
App verhält sich wie vorher. Zugeordnet wird erst beim Einschalten
(``services/groups.enable``).

Rückweg: Spalten und Tabelle fallen weg; die Zuordnungen gehen verloren.

Revision ID: 0038
Revises: 0037
Create Date: 2026-11-25
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0038"
down_revision: Union[str, Sequence[str], None] = "0037"
branch_labels = None
depends_on = None

_TABLES = (
    ("users", "RESTRICT"),
    ("signup_invites", "RESTRICT"),
    ("audit_log", "SET NULL"),
)


def upgrade() -> None:
    op.create_table(
        "groups",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("slug", sa.String(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="SET NULL", name=op.f("fk_groups_created_by_users")
            ),
            nullable=True,
        ),
        sa.Column("default_storage_mb", sa.Integer(), nullable=True),
        sa.Column("max_users", sa.Integer(), nullable=True),
        sa.CheckConstraint("length(name) BETWEEN 1 AND 80", name=op.f("ck_groups_name_length")),
        sa.CheckConstraint(
            "default_storage_mb IS NULL OR default_storage_mb BETWEEN 0 AND 10240",
            name=op.f("ck_groups_default_storage_mb"),
        ),
        sa.CheckConstraint(
            "max_users IS NULL OR max_users BETWEEN 1 AND 100000",
            name=op.f("ck_groups_max_users"),
        ),
        sa.CheckConstraint("slug ~ '^[a-z0-9-]{3,40}$'", name=op.f("ck_groups_slug_format")),
        sa.UniqueConstraint("slug", name=op.f("uq_groups_slug")),
    )
    op.create_index("uq_groups_name_lower", "groups", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "group_denied_permissions",
        sa.Column(
            "group_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "groups.id",
                ondelete="CASCADE",
                name=op.f("fk_group_denied_permissions_group_id_groups"),
            ),
            primary_key=True,
        ),
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column(
            "set_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "set_by",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name=op.f("fk_group_denied_permissions_set_by_users"),
            ),
            nullable=True,
        ),
    )
    for table, ondelete in _TABLES:
        op.add_column(
            table,
            sa.Column(
                "group_id",
                sa.BigInteger(),
                sa.ForeignKey(
                    "groups.id",
                    ondelete=ondelete,
                    name=op.f(f"fk_{table}_group_id_groups"),
                ),
                nullable=True,
            ),
        )
        op.create_index(f"ix_{table}_group_id", table, ["group_id"])


def downgrade() -> None:
    op.execute("DELETE FROM app_settings WHERE key IN ('groups_enabled', 'groups_default_id')")
    for table, _ondelete in reversed(_TABLES):
        op.drop_index(f"ix_{table}_group_id", table_name=table)
        op.drop_constraint(op.f(f"fk_{table}_group_id_groups"), table, type_="foreignkey")
        op.drop_column(table, "group_id")
    op.drop_table("group_denied_permissions")
    op.drop_index("uq_groups_name_lower", table_name="groups")
    op.drop_table("groups")
