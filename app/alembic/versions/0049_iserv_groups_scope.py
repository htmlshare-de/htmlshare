"""IServ: Scope für die Gruppen je Anbindung einstellbar.

IServ hat ``iserv:groups`` abgekündigt und bietet neu angelegten Clients nur
noch ``iserv:auth:groups:v1`` an. Rein additiv: Spalte
``groups.iserv_groups_scope`` mit der Vorgabe ``iserv:groups`` — bestehende
Anbindungen bleiben, wie sie sind. Für die Standardgruppe steht der Wert in
``app_settings`` (``iserv_groups_scope``). Freigabe-Adressen bleiben unberührt.

Revision ID: 0049
Revises: 0048
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0049"
down_revision: Union[str, Sequence[str], None] = "0048"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "groups",
        sa.Column(
            "iserv_groups_scope", sa.String(), nullable=False, server_default="iserv:groups"
        ),
    )


def downgrade() -> None:
    op.drop_column("groups", "iserv_groups_scope")
