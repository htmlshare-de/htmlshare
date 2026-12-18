"""Automatische Sicherung und Download-Link per Mail.

- ``user_backups.download_token_hash``/``download_token_expires_at``: der
  Download-Link aus der Mail „Sicherung bereit“ (nur mit der Admin-Option
  ``backup_mail_download_link``). Gespeichert wird nur der SHA-256-Hash des
  Tokens; er gilt 24 Stunden ab Versand und für genau einen Download, danach
  wird er geleert. Ein Partial-Unique-Index macht die Suche nach dem Hash
  eindeutig und schnell.
- ``ix_user_backups_unfetched``: ein schmaler Index für die rote Markierung
  „Sicherung abholen“ (fertige, nicht heruntergeladene Sicherung je Person),
  die auf jeder Seite mit Navigation abgefragt wird.
- ``users.backup_mode``: ``remind`` entfällt, stattdessen ``off``
  (Standard) oder ``create`` (automatische Sicherung). Vorhandene
  ``remind``-Werte werden zu ``off``.

Downgrade setzt ``off`` zurück auf ``remind`` und entfernt Spalten und Indizes.

Revision ID: 0027
Revises: 0026
Create Date: 2026-11-06
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0027"
down_revision: Union[str, Sequence[str], None] = "0026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_backups",
        sa.Column("download_token_hash", sa.String(64), nullable=True),
    )
    op.add_column(
        "user_backups",
        sa.Column("download_token_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        op.f("uq_user_backups_download_token_hash"),
        "user_backups",
        ["download_token_hash"],
        unique=True,
        postgresql_where=sa.text("download_token_hash IS NOT NULL"),
    )
    op.create_index(
        op.f("ix_user_backups_unfetched"),
        "user_backups",
        ["user_id"],
        postgresql_where=sa.text(
            "kind = 'export' AND status = 'ready' AND downloaded_at IS NULL"
        ),
    )

    op.drop_constraint(op.f("ck_users_backup_mode"), "users", type_="check")
    op.execute("UPDATE users SET backup_mode = 'off' WHERE backup_mode = 'remind'")
    op.alter_column("users", "backup_mode", server_default="off")
    op.create_check_constraint(
        op.f("ck_users_backup_mode"), "users", "backup_mode IN ('off','create')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_backup_mode"), "users", type_="check")
    op.execute("UPDATE users SET backup_mode = 'remind' WHERE backup_mode = 'off'")
    op.alter_column("users", "backup_mode", server_default="remind")
    op.create_check_constraint(
        op.f("ck_users_backup_mode"), "users", "backup_mode IN ('remind','create')"
    )

    op.drop_index(op.f("ix_user_backups_unfetched"), table_name="user_backups")
    op.drop_index(op.f("uq_user_backups_download_token_hash"), table_name="user_backups")
    op.drop_column("user_backups", "download_token_expires_at")
    op.drop_column("user_backups", "download_token_hash")
