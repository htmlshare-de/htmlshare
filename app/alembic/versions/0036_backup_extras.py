"""Sicherung je Konto, Etappe 5: ältere Versionen und Eingaben als Opt-in.


Hin (rein additiv):

1. ``user_backups.include_versions`` und ``user_backups.include_responses``
   (BOOLEAN NOT NULL DEFAULT false): Was eine Sicherung zusätzlich enthält.
2. ``users.backup_auto_versions`` (BOOLEAN NOT NULL DEFAULT false):
   Automatische Sicherungen nehmen ältere Versionen mit.

Die Einstellung ``backup_responses_allowed`` (Standard aus) steht nur in
``services/settings.py`` (DEFAULTS), nicht in der Datenbank.

Rückweg: Die drei Spalten verschwinden. Eine gespeicherte Einstellung
``backup_responses_allowed`` bleibt in ``app_settings`` stehen und stört
ältere Versionen nicht.

Revision ID: 0036
Revises: 0035
Create Date: 2026-11-08
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0036"
down_revision: Union[str, Sequence[str], None] = "0035"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "user_backups",
        sa.Column("include_versions", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "user_backups",
        sa.Column("include_responses", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "users",
        sa.Column("backup_auto_versions", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("users", "backup_auto_versions")
    op.drop_column("user_backups", "include_responses")
    op.drop_column("user_backups", "include_versions")
