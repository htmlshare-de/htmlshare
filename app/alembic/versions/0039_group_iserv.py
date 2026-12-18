"""Gruppen, Etappe B: IServ je Gruppe.

Siehe ADR 0010.

Hin (rein additiv, kein Backfill):

1. ``groups`` bekommt die IServ-Werte (Adresse, Client-ID, verschlüsseltes
   Secret, Selbstanlage, Kennzeichen), eine Ansprechperson und den Schalter
   ``listed_on_login``. Die **Standardgruppe** nutzt die IServ-Spalten nicht:
   Ihr IServ ist der der Instanz und bleibt in ``app_settings``.
2. Die IServ-Kennung wird je Gruppe eindeutig statt über alle Konten:
   ``uq_users_iserv_uuid_active`` weicht ``uq_users_group_iserv_uuid_active``
   auf ``(COALESCE(group_id, 0), iserv_uuid)``. Ohne ``COALESCE`` ginge die
   Eindeutigkeit auf Instanzen ohne Gruppen verloren — Postgres hält leere
   Werte in eindeutigen Indizes für verschieden.

Rückweg: Der alte Index verlangt wieder Eindeutigkeit über alle Konten. Gibt
es dieselbe Kennung inzwischen in zwei Gruppen, scheitert der Rückweg mit
einer Fehlermeldung — dann zuerst eine der beiden Verknüpfungen lösen.

Revision ID: 0039
Revises: 0038
Create Date: 2026-11-25
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0039"
down_revision: Union[str, Sequence[str], None] = "0038"
branch_labels = None
depends_on = None

_WHERE = "deleted_at IS NULL AND iserv_uuid IS NOT NULL"

_TEXT_COLUMNS = (
    ("iserv_issuer", ""),
    ("iserv_client_id", ""),
    ("iserv_teacher_markers", "lehrer,teacher,kollegium"),
    ("contact_name", ""),
    ("contact_email", ""),
)
_BOOL_COLUMNS = ("iserv_enabled", "iserv_autocreate", "listed_on_login")


def upgrade() -> None:
    for name in _BOOL_COLUMNS:
        op.add_column(
            "groups",
            sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    for name, default in _TEXT_COLUMNS:
        op.add_column(
            "groups",
            sa.Column(name, sa.String(), nullable=False, server_default=default),
        )
    op.add_column("groups", sa.Column("iserv_client_secret_enc", sa.String(), nullable=True))

    op.drop_index("uq_users_iserv_uuid_active", table_name="users")
    op.create_index(
        "uq_users_group_iserv_uuid_active",
        "users",
        [sa.text("COALESCE(group_id, 0)"), "iserv_uuid"],
        unique=True,
        postgresql_where=sa.text(_WHERE),
    )


def downgrade() -> None:
    op.drop_index("uq_users_group_iserv_uuid_active", table_name="users")
    op.create_index(
        "uq_users_iserv_uuid_active",
        "users",
        ["iserv_uuid"],
        unique=True,
        postgresql_where=sa.text(_WHERE),
    )
    op.drop_column("groups", "iserv_client_secret_enc")
    for name, _default in reversed(_TEXT_COLUMNS):
        op.drop_column("groups", name)
    for name in reversed(_BOOL_COLUMNS):
        op.drop_column("groups", name)
