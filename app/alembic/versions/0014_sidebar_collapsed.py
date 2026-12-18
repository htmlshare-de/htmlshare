"""Eingeklappte Dashboard-Seitenleiste pro User.

Ergänzt ``users`` um eine Spalte:
- ``sidebar_collapsed`` — Ordner-/Filter-Seitenleiste im Dashboard (ab lg)
  eingeklappt. Liegt bewusst in der DB statt im Browser: Die Einstellung
  soll Logout/Login und Gerätewechsel überstehen.

Revision ID: 0014
Revises: 0013
Create Date: 2026-09-24
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0014"
down_revision: Union[str, Sequence[str], None] = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "sidebar_collapsed", sa.Boolean(), nullable=False, server_default=sa.false()
        ),
    )


def downgrade() -> None:
    op.drop_column("users", "sidebar_collapsed")
