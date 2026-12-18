"""Updates aus dem Admin-Bereich.

- ``users.can_update``: Einzelrecht „Updates“. Wirkt nur zusammen mit der
  Rolle ``admin`` und einer bestätigten Zwei-Faktor-Anmeldung; gesetzt wird es
  nur über die CLI (``python -m app.cli grant-updates``).
- ``app_updates``: ein Auftrag je Zeile. ``request_id`` ist die Kennung im
  Queue-Verzeichnis (``request.json``/``status.json``) — bei Aufträgen aus der
  App gleich ``uuid``, bei nächtlichen Läufen des Host-Dienstes ``auto-…``
  (``kind = 'auto'``, ohne Auslöser). Der Partial-Unique-Index
  ``uq_app_updates_one_active`` lässt höchstens einen offenen Auftrag aus der
  App zu (``scheduled``/``queued``/``running``).

Downgrade löscht die Tabelle samt Verlauf und die Spalte.

Revision ID: 0029
Revises: 0028
Create Date: 2026-11-07
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0029"
down_revision: Union[str, Sequence[str], None] = "0028"
branch_labels = None
depends_on = None

STATUSES = (
    "'scheduled','queued','running','succeeded','failed','rolled_back','rejected','cancelled'"
)


def upgrade() -> None:
    op.add_column(
        "users",
        sa.Column("can_update", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_table(
        "app_updates",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("uuid", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("request_id", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False, server_default="manual"),
        sa.Column("target_version", sa.String(40), nullable=False),
        sa.Column("from_version", sa.String(40), nullable=True),
        sa.Column(
            "requested_by_user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="SET NULL",
                name=op.f("fk_app_updates_requested_by_user_id_users"),
            ),
            nullable=True,
        ),
        sa.Column(
            "requested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("scheduled_for", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("host_state", sa.String(20), nullable=True),
        sa.Column("host_step", sa.String(200), nullable=True),
        sa.Column("host_message", sa.String(2000), nullable=True),
        sa.Column("backup_path", sa.String(500), nullable=True),
        sa.Column("banner_text", sa.String(500), nullable=True),
        sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_app_updates")),
        sa.UniqueConstraint("uuid", name=op.f("uq_app_updates_uuid")),
        sa.UniqueConstraint("request_id", name=op.f("uq_app_updates_request_id")),
        sa.CheckConstraint(f"status IN ({STATUSES})", name=op.f("ck_app_updates_status")),
        sa.CheckConstraint("kind IN ('manual','auto')", name=op.f("ck_app_updates_kind")),
    )
    op.create_index(op.f("ix_app_updates_requested_at"), "app_updates", ["requested_at"])
    # Höchstens ein offener Auftrag aus der App. Der Ausdruck ``(true)`` macht
    # den Index zu einem „Singleton“ über alle Zeilen, die die Bedingung erfüllen.
    op.execute(
        "CREATE UNIQUE INDEX uq_app_updates_one_active ON app_updates ((true)) "
        "WHERE kind = 'manual' AND status IN ('scheduled','queued','running')"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_app_updates_one_active")
    op.drop_index(op.f("ix_app_updates_requested_at"), table_name="app_updates")
    op.drop_table("app_updates")
    op.drop_column("users", "can_update")
