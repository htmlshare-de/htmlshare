"""``app_settings.updated_by``: ON DELETE SET NULL.

Der Fremdschlüssel aus ``0001`` hatte kein ``ondelete`` (= NO ACTION). Ein
Konto, das je eine Systemeinstellung gespeichert hat, ließ sich dadurch nicht
endgültig löschen — und weil der Nachtlauf alles in einer Transaktion
committet, rollte er dann jede Nacht komplett zurück.

Der Name des Constraints wird aus ``pg_constraint`` gelesen: ``0001`` entstand
ohne verlässliche Naming-Convention (Postgres-Standard wäre
``app_settings_updated_by_fkey``). Neu angelegt wird er mit dem Namen nach
``app/db.py`` (``fk_app_settings_updated_by_users``).

Rückweg: wieder ohne ``ondelete``.


Revision ID: 0031
Revises: 0030
Create Date: 2026-11-07
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0031"
down_revision: Union[str, Sequence[str], None] = "0030"
branch_labels = None
depends_on = None

FK_NAME = "fk_app_settings_updated_by_users"


def _drop_existing_fk(conn) -> None:
    names = conn.execute(
        sa.text(
            "SELECT c.conname FROM pg_constraint c "
            "JOIN pg_class t ON t.oid = c.conrelid "
            "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY (c.conkey) "
            "WHERE t.relname = 'app_settings' AND c.contype = 'f' "
            "AND a.attname = 'updated_by'"
        )
    ).scalars().all()
    for name in names:
        op.drop_constraint(name, "app_settings", type_="foreignkey")


def upgrade() -> None:
    _drop_existing_fk(op.get_bind())
    op.create_foreign_key(
        FK_NAME, "app_settings", "users", ["updated_by"], ["id"], ondelete="SET NULL"
    )


def downgrade() -> None:
    _drop_existing_fk(op.get_bind())
    op.create_foreign_key(FK_NAME, "app_settings", "users", ["updated_by"], ["id"])
