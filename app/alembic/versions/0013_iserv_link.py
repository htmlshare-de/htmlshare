"""IServ-Verknüpfung: iserv_uuid + Zeitstempel auf ``users``.

Additive Erweiterung für die IServ-Anmeldung (Ebene 2, ADR 0003). Drei
Spalten, ein Partial-Unique-Index — keine Datenänderung an Bestandskonten,
kein Verhalten ändert sich, solange ``iserv_enabled`` aus ist.

Der Index folgt exakt dem Muster von ``uq_users_email_active`` aus 0001:
Eine IServ-Kennung ist genau einmal **aktiv** vergeben, wird nach einem
Soft-Delete aber wieder frei. Ohne das ``WHERE`` könnte eine gelöschte
Lehrkraft nie zurückkehren, weil ihre UUID dauerhaft belegt bliebe.

Revision ID: 0013
Revises: 0012
Create Date: 2026-09-08
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0013"
down_revision: Union[str, Sequence[str], None] = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("iserv_uuid", sa.String, nullable=True))
    op.add_column(
        "users",
        sa.Column("iserv_linked_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("iserv_last_login_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_users_iserv_uuid_active",
        "users",
        ["iserv_uuid"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL AND iserv_uuid IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_users_iserv_uuid_active", table_name="users")
    op.drop_column("users", "iserv_last_login_at")
    op.drop_column("users", "iserv_linked_at")
    op.drop_column("users", "iserv_uuid")
