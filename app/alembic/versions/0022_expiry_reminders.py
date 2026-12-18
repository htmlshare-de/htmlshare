"""Erinnerungsmail vor dem Ablauf von Freigaben und API-Tokens.

- ``page_shares``/``folder_shares``/``api_tokens.reminder_sent_for``: das
  ``expires_at``, zu dem zuletzt erinnert wurde (services/reminders.py).
  Gleiches Datum → keine zweite Mail; ein verlängerter oder verkürzter
  Ablauf erinnert erneut, ohne dass das Ändern etwas zurücksetzen muss.
- ``users.notify_expiry``: Profil-Schalter, analog ``notify_transfers``
  aus 0015.

Keine neuen Indizes (0005 hat die Ablauf-Indizes), kein Backfill: Der
erste Lauf nach dem Einschalten erinnert an alles im Vorlauf, gesammelt
in einer Mail je Person.

Revision ID: 0022
Revises: 0021
Create Date: 2026-11-05
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0022"
down_revision: Union[str, Sequence[str], None] = "0021"
branch_labels = None
depends_on = None

_TABLES = ("page_shares", "folder_shares", "api_tokens")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column("reminder_sent_for", sa.DateTime(timezone=True), nullable=True),
        )
    op.add_column(
        "users",
        sa.Column("notify_expiry", sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column("users", "notify_expiry")
    for table in reversed(_TABLES):
        op.drop_column(table, "reminder_sent_for")
