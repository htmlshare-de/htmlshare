"""Zeitplan für automatische Updates: Auftragsart ``plan``.

Ein Auftrag mit ``kind = 'plan'`` legt die App selbst an, wenn der Zeitplan
aus Admin → Wartung ein reifes Release findet (``services/updates.plan_auto``).
Er läuft danach wie ein geplanter Auftrag per Knopf.

- Check-Constraint ``kind`` lässt ``plan`` zu.
- ``uq_app_updates_one_active`` gilt für ``manual`` und ``plan`` zusammen:
  Knopf und Zeitplan haben höchstens einen offenen Auftrag.

Downgrade macht ``plan``-Zeilen zu ``manual`` und stellt beides wie vorher her.

Revision ID: 0055
Revises: 0054
Create Date: 2026-12-19
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0055"
down_revision: Union[str, Sequence[str], None] = "0054"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ACTIVE = "('scheduled','queued','running')"


def upgrade() -> None:
    op.drop_constraint(op.f("ck_app_updates_kind"), "app_updates", type_="check")
    op.create_check_constraint(
        op.f("ck_app_updates_kind"), "app_updates", "kind IN ('manual','plan','auto')"
    )
    op.execute("DROP INDEX IF EXISTS uq_app_updates_one_active")
    op.execute(
        "CREATE UNIQUE INDEX uq_app_updates_one_active ON app_updates ((true)) "
        f"WHERE kind IN ('manual','plan') AND status IN {ACTIVE}"
    )


def downgrade() -> None:
    op.execute("UPDATE app_updates SET kind = 'manual' WHERE kind = 'plan'")
    op.execute("DROP INDEX IF EXISTS uq_app_updates_one_active")
    op.execute(
        "CREATE UNIQUE INDEX uq_app_updates_one_active ON app_updates ((true)) "
        f"WHERE kind = 'manual' AND status IN {ACTIVE}"
    )
    op.drop_constraint(op.f("ck_app_updates_kind"), "app_updates", type_="check")
    op.create_check_constraint(op.f("ck_app_updates_kind"), "app_updates", "kind IN ('manual','auto')")
