"""Sicherung je Konto.

- ``user_backups``: eine Zeile je angeforderter Sicherung (``kind='export'``)
  bzw. später je hochgeladener Sicherung (``kind='import'``, Etappe 3). Die
  Datei liegt unter ``uploads/_backups/<uuid>.zip``. Ein Partial-Unique-Index
  lässt je Person und Art nur **eine** offene Zeile (``pending``/``running``)
  zu — auch bei zwei gleichzeitigen Anfragen.
- ``users.backup_interval``/``backup_mode``/``backup_last_notified_at``:
  Profilfelder für Erinnerung und automatische Sicherung (Etappe 4). Sie
  kommen schon hier dazu, damit die späteren Etappen keine Migration
  brauchen.

Downgrade löscht die Tabelle samt Zeilen; die Dateien unter ``_backups``
bleiben liegen und werden nicht mehr ausgeliefert.

Revision ID: 0026
Revises: 0025
Create Date: 2026-11-06
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0026"
down_revision: Union[str, Sequence[str], None] = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_backups",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("uuid", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_user_backups_user_id_users")
            ),
            nullable=False,
        ),
        sa.Column("kind", sa.String(), nullable=False, server_default="export"),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("trigger", sa.String(), nullable=False, server_default="manual"),
        sa.Column("size_bytes", sa.BigInteger(), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("folder_count", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("downloaded_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_backups")),
        sa.UniqueConstraint("uuid", name=op.f("uq_user_backups_uuid")),
        sa.CheckConstraint("kind IN ('export','import')", name=op.f("ck_user_backups_kind")),
        sa.CheckConstraint(
            "status IN ('pending','running','ready','failed','expired','applied','deleted')",
            name=op.f("ck_user_backups_status"),
        ),
        sa.CheckConstraint(
            "trigger IN ('manual','scheduled')", name=op.f("ck_user_backups_trigger")
        ),
    )
    op.create_index(
        op.f("ix_user_backups_user_created"), "user_backups", ["user_id", "created_at"]
    )
    op.create_index(
        op.f("ix_user_backups_status_created"), "user_backups", ["status", "created_at"]
    )
    op.create_index(
        op.f("uq_user_backups_one_open"),
        "user_backups",
        ["user_id", "kind"],
        unique=True,
        postgresql_where=sa.text("status IN ('pending','running')"),
    )

    op.add_column(
        "users",
        sa.Column("backup_interval", sa.String(20), nullable=False, server_default="off"),
    )
    op.add_column(
        "users",
        sa.Column("backup_mode", sa.String(20), nullable=False, server_default="remind"),
    )
    op.add_column(
        "users",
        sa.Column("backup_last_notified_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        op.f("ck_users_backup_interval"),
        "users",
        "backup_interval IN ('off','weekly','monthly','quarterly')",
    )
    op.create_check_constraint(
        op.f("ck_users_backup_mode"), "users", "backup_mode IN ('remind','create')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_backup_mode"), "users", type_="check")
    op.drop_constraint(op.f("ck_users_backup_interval"), "users", type_="check")
    op.drop_column("users", "backup_last_notified_at")
    op.drop_column("users", "backup_mode")
    op.drop_column("users", "backup_interval")
    op.drop_index(op.f("uq_user_backups_one_open"), table_name="user_backups")
    op.drop_index(op.f("ix_user_backups_status_created"), table_name="user_backups")
    op.drop_index(op.f("ix_user_backups_user_created"), table_name="user_backups")
    op.drop_table("user_backups")
