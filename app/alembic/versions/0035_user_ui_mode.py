"""Standard- und Expertenmodus je Konto.


Hin (rein additiv):

1. ``users.ui_mode`` (VARCHAR(10) NOT NULL DEFAULT 'expert') mit CHECK auf
   ``standard`` und ``expert``. Alle Bestandskonten bekommen ``expert`` (R2):
   Wer HTMLShare schon nutzt, verliert keinen Knopf.

Neue Konten bekommen den Modus aus der Einstellung ``ui_mode_default``
(Standard ``standard``); das setzt der Code beim Anlegen, nicht die DB.

Rückweg: Spalte und CHECK verschwinden. Die Einstellungen
``ui_mode_default`` und ``ui_standard_items`` bleiben in ``app_settings``
stehen und stören ältere Versionen nicht.

Revision ID: 0035
Revises: 0034
Create Date: 2026-11-08
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0035"
down_revision: Union[str, Sequence[str], None] = "0034"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("ui_mode", sa.String(length=10), nullable=False, server_default="expert"),
    )
    op.create_check_constraint(
        op.f("ck_users_ui_mode"), "users", "ui_mode IN ('standard','expert')"
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_users_ui_mode"), "users", type_="check")
    op.drop_column("users", "ui_mode")
