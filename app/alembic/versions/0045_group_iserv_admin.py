"""IServ je Gruppe: Der Admin der Gruppe darf die Verbindung selbst einrichten.


Rein additiv: eine Spalte an ``groups``. Vorgabe ``false`` — ohne Freigabe
durch einen Superadmin bleibt alles wie bisher.

Revision ID: 0045
Revises: 0044
Create Date: 2026-11-27
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0045"
down_revision: Union[str, Sequence[str], None] = "0044"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "groups",
        sa.Column(
            "iserv_admin_may_connect",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("groups", "iserv_admin_may_connect")
