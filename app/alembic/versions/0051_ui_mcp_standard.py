"""„Mit KI-Assistenten verbinden“ im Standardmodus.


Reine Datenmigration. Seit 0.36.0 steht ``ui.mcp`` in der Vorgabe des
Standardmodus (``permissions.UI_ITEMS``). Instanzen, deren Administration die
Liste ``ui_standard_items`` schon gespeichert hat, bekämen die neue Vorgabe
nicht: Ihnen hängt die Migration ``ui.mcp`` an. Ohne gespeicherte Liste gilt
ohnehin die Vorgabe aus dem Code. Die Liste gilt nur für die ganze Instanz,
nicht je Gruppe.

Rückweg: ``ui.mcp`` verschwindet nur, wenn diese Migration es eingetragen hat
(Merker ``ui_mcp_standard_added``). Freigabe-Adressen bleiben unberührt.

Revision ID: 0051
Revises: 0050
Create Date: 2026-12-15
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0051"
down_revision: Union[str, Sequence[str], None] = "0050"
branch_labels = None
depends_on = None

ITEMS_KEY = "ui_standard_items"
MARKER_KEY = "ui_mcp_standard_added"
ITEM = "ui.mcp"


def _read_list(conn) -> tuple[list | None, bool]:
    """Gespeicherte Liste und ob sie als ``{"v": [...]}`` abgelegt ist."""
    row = conn.execute(
        sa.text("SELECT value FROM app_settings WHERE key = :k"), {"k": ITEMS_KEY}
    ).first()
    if row is None:
        return None, False
    value = row[0]
    if isinstance(value, dict) and "v" in value:
        inner = value["v"]
        return (inner if isinstance(inner, list) else None), True
    return (value if isinstance(value, list) else None), False


def _write_list(conn, items: list, wrapped: bool) -> None:
    stored = {"v": items} if wrapped else items
    conn.execute(
        sa.text(
            "UPDATE app_settings SET value = CAST(:v AS JSONB), updated_at = now() "
            "WHERE key = :k"
        ),
        {"v": json.dumps(stored), "k": ITEMS_KEY},
    )


def upgrade() -> None:
    conn = op.get_bind()
    items, wrapped = _read_list(conn)
    if items is None or ITEM in items:
        return
    _write_list(conn, [*items, ITEM], wrapped)
    conn.execute(
        sa.text(
            "INSERT INTO app_settings (key, value) VALUES (:k, CAST(:v AS JSONB)) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ),
        {"k": MARKER_KEY, "v": json.dumps({"v": True})},
    )


def downgrade() -> None:
    conn = op.get_bind()
    marker = conn.execute(
        sa.text("SELECT 1 FROM app_settings WHERE key = :k"), {"k": MARKER_KEY}
    ).first()
    if marker is None:
        return
    items, wrapped = _read_list(conn)
    if items is not None and ITEM in items:
        _write_list(conn, [i for i in items if i != ITEM], wrapped)
    conn.execute(sa.text("DELETE FROM app_settings WHERE key = :k"), {"k": MARKER_KEY})
