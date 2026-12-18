"""Linksammlung für neue Instanzen aus.

Reine Datenmigration. Bis 0.37 war ``links_enabled`` in der Vorgabe an. Für
Vorschaubilder ruft der Renderer jede gespeicherte Adresse ab, die fremde
Seite sieht dabei die Adresse der Instanz. Seit 0.38 ist die Vorgabe deshalb
aus (Datenschutz durch Voreinstellung), und ein Admin schaltet die
Linksammlung bewusst ein. Damit bestehende Instanzen nichts merken, schreibt
die Migration den bisherigen Wert fest in ``app_settings`` — aber nur, wenn
es schon mindestens ein Konto gibt und kein Wert gespeichert ist. Eine
frische Installation bekommt nichts. Ein gespeicherter Wert und die
Einstellungen je Gruppe bleiben, wie sie sind.

Rückweg: nichts. Der geschriebene Wert entspricht der alten Vorgabe.
Freigabe-Adressen bleiben unberührt.

Revision ID: 0053
Revises: 0052
Create Date: 2026-12-18
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0053"
down_revision: Union[str, Sequence[str], None] = "0052"
branch_labels = None
depends_on = None

KEY = "links_enabled"
OLD_DEFAULT = True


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
