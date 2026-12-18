"""Dashboard-Sort-Pref pro User.

Ergänzt ``users`` um eine Spalte:
- ``dashboard_sort`` — gewünschte Sortierung der Page-Kacheln im Dashboard
  (``title_asc`` / ``title_desc`` / ``updated_desc`` / ``updated_asc``)

Nullable: Bestands-User haben noch keine Wahl getroffen, das Frontend
fällt im Code auf ``title_asc`` zurück (Default = "Name A-Z").

Revision ID: 0010
Revises: 0009
Create Date: 2026-05-22
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: Union[str, Sequence[str], None] = "0009"
branch_labels = None
depends_on = None


_ALLOWED = ("title_asc", "title_desc", "updated_desc", "updated_asc")


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("dashboard_sort", sa.String(20), nullable=True),
    )
    op.create_check_constraint(
        "dashboard_sort",
        "users",
        "dashboard_sort IS NULL OR dashboard_sort IN ("
        + ", ".join(f"'{v}'" for v in _ALLOWED)
        + ")",
    )


def downgrade() -> None:
    op.drop_constraint("dashboard_sort", "users", type_="check")
    op.drop_column("users", "dashboard_sort")
