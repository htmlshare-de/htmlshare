"""Geführter Rundgang: gesehene Version pro User.

Ergänzt ``users`` um eine Spalte:
- ``tour_seen_version`` — höchste Rundgang-Version, die das Konto beendet
  oder übersprungen hat. ``NULL`` = nie gesehen → Rundgang startet einmal
  automatisch. Bestandskonten bleiben bewusst ``NULL``: der Rundgang ist für alle neu.

Revision ID: 0016
Revises: 0015
Create Date: 2026-09-28
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0016"
down_revision: Union[str, Sequence[str], None] = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("tour_seen_version", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "tour_seen_version")
