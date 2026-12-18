"""User-Schema: Email statt Username, Vor-/Nachname, is_system-Flag.

Bewusste Abweichung — Begründung in
``docs/adr/0002-email-as-username.md``.

- ``users.first_name`` (TEXT NOT NULL DEFAULT '') — wird beim Login angezeigt
- ``users.last_name``  (TEXT NOT NULL DEFAULT '') — analog
- ``users.is_system``  (BOOL NOT NULL DEFAULT false) — ersetzt die
  ``username.startswith('_')``-Heuristik aus dem Admin-Filter
- Daten-Migration: ``first_name = COALESCE(username, '')``;
  ``is_system = (username LIKE '\\_%' ESCAPE '\\')``
- ``uq_users_username_active``-Index entfällt
- ``users.username``-Spalte entfällt

Bestehender Setup-Admin (``username='admin'``) bekommt damit
``first_name='admin'`` und ``last_name=''`` als Migrations-Default.
Pflicht-Modal beim ersten Login ist bewusst nicht enthalten — User
ergänzen den Namen im Profil-Tab, wenn sie möchten.

Revision ID: 0007
Revises: 0006
Create Date: 2026-05-20
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: Union[str, Sequence[str], None] = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "first_name", sa.String, nullable=False, server_default=sa.text("''")
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "last_name", sa.String, nullable=False, server_default=sa.text("''")
        ),
    )
    op.add_column(
        "users",
        sa.Column(
            "is_system", sa.Boolean, nullable=False, server_default=sa.text("false")
        ),
    )

    # Daten-Migration: Username-Wert auf first_name spiegeln, System-Marker
    # über das alte _-Prefix auswerten.
    op.execute(
        r"""
        UPDATE users
        SET first_name = COALESCE(username, ''),
            is_system  = (username LIKE E'\\_%' ESCAPE E'\\')
        """
    )

    op.drop_index("uq_users_username_active", table_name="users")
    op.drop_column("users", "username")


def downgrade() -> None:
    op.add_column(
        "users",
        sa.Column(
            "username", sa.String, nullable=False, server_default=sa.text("''")
        ),
    )
    # Best-effort: username aus first_name rekonstruieren
    op.execute(
        "UPDATE users SET username = first_name WHERE first_name <> ''"
    )
    op.create_index(
        "uq_users_username_active",
        "users",
        ["username"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    op.drop_column("users", "is_system")
    op.drop_column("users", "last_name")
    op.drop_column("users", "first_name")
