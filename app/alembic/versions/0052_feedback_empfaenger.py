"""Feedback-Empfänger ohne Vorgabe im Code.

Reine Datenmigration. Bis 0.37 stand in der Vorgabe von
``feedback_recipient`` eine feste Adresse des Entwicklers; seit 0.38 ist die
Vorgabe leer, und jede Instanz trägt ihren Empfänger selbst ein. Damit
bestehende Instanzen nichts merken, schreibt die Migration den bisherigen
Wert fest in ``app_settings`` — aber nur, wenn es schon mindestens ein Konto
gibt und kein Wert gespeichert ist. Eine frische Installation hat bei der
Migration noch kein Konto und bekommt nichts. Ein gespeicherter Wert bleibt,
wie er ist.

Rückweg: nichts. Der geschriebene Wert entspricht der alten Vorgabe, ältere
Stände verhalten sich mit ihm genauso wie ohne ihn. Freigabe-Adressen
bleiben unberührt.

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-18
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0052"
down_revision: Union[str, Sequence[str], None] = "0051"
branch_labels = None
depends_on = None

KEY = "feedback_recipient"
OLD_DEFAULT = "kontakt@htmlshare.de"


def upgrade() -> None:
    conn = op.get_bind()
    stored = conn.execute(
        sa.text("SELECT 1 FROM app_settings WHERE key = :k"), {"k": KEY}
    ).first()
    if stored is not None:
        return
    has_users = conn.execute(sa.text("SELECT 1 FROM users LIMIT 1")).first()
    if has_users is None:
        return
    conn.execute(
        sa.text(
            "INSERT INTO app_settings (key, value) VALUES (:k, CAST(:v AS JSONB)) "
            "ON CONFLICT (key) DO NOTHING"
        ),
        {"k": KEY, "v": json.dumps({"v": OLD_DEFAULT})},
    )


def downgrade() -> None:
    pass
