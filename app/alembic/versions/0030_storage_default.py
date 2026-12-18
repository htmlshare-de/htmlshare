"""Speicherkontingent: app-weite Vorgabe, einzelne Konten weichen ab.

``users.storage_mb`` wird nullable: ``NULL`` = das Konto folgt der Vorgabe
``default_storage_mb`` (app_settings), eine Zahl = eigener Wert.

Einordnung der Bestandskonten:
- Die Vorgabe übernimmt bei eingeschaltetem IServ den bisherigen
  ``iserv_default_quota_mb`` (die meisten Konten kommen dann von dort),
  sonst den bisherigen ``default_storage_mb`` (Standard für Admin-Konten
  seit 0.6.0), sonst 500. ``iserv_default_quota_mb`` entfällt.
- Konten **ohne** Einladungscode, deren Wert gleich dieser Vorgabe ist,
  folgen künftig der Vorgabe (``NULL``). Alle anderen — Einladungskonten und
  individuell geänderte — behalten ihren Wert. Für niemanden ändert sich
  dadurch das wirksame Kontingent.

Rückweg: ``NULL`` wird mit der Vorgabe befüllt, IServ-Vorgabe wieder
angelegt, Spalte wieder NOT NULL.


Revision ID: 0030
Revises: 0029
Create Date: 2026-11-05
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0030"
down_revision: Union[str, Sequence[str], None] = "0029"
branch_labels = None
depends_on = None

FALLBACK_MB = 500


def _setting_int(conn, key: str) -> int | None:
    row = conn.execute(
        sa.text("SELECT value FROM app_settings WHERE key = :k"), {"k": key}
    ).scalar_one_or_none()
    if row is None:
        return None
    value = row.get("v") if isinstance(row, dict) else row
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _setting_bool(conn, key: str) -> bool:
    row = conn.execute(
        sa.text("SELECT value FROM app_settings WHERE key = :k"), {"k": key}
    ).scalar_one_or_none()
    value = row.get("v") if isinstance(row, dict) else row
    return value is True


def _put_setting(conn, key: str, value: int) -> None:
    conn.execute(
        sa.text(
            "INSERT INTO app_settings (key, value) VALUES (:k, CAST(:v AS jsonb)) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ),
        {"k": key, "v": f'{{"v": {int(value)}}}'},
    )


def upgrade() -> None:
    conn = op.get_bind()
    iserv_mb = _setting_int(conn, "iserv_default_quota_mb")
    admin_mb = _setting_int(conn, "default_storage_mb")
    order = (iserv_mb, admin_mb) if _setting_bool(conn, "iserv_enabled") else (admin_mb, iserv_mb)
    default_mb = next((v for v in order if v is not None), FALLBACK_MB)
    _put_setting(conn, "default_storage_mb", default_mb)
    conn.execute(sa.text("DELETE FROM app_settings WHERE key = 'iserv_default_quota_mb'"))

    op.alter_column("users", "storage_mb", nullable=True, server_default=None)
    conn.execute(
        sa.text(
            "UPDATE users SET storage_mb = NULL "
            "WHERE signup_code_id IS NULL AND storage_mb = :d"
        ),
        {"d": default_mb},
    )
    op.create_check_constraint(
        op.f("ck_users_storage_mb"),
        "users",
        "storage_mb IS NULL OR storage_mb BETWEEN 0 AND 10240",
    )


def downgrade() -> None:
    conn = op.get_bind()
    default_mb = _setting_int(conn, "default_storage_mb")
    if default_mb is None:
        default_mb = FALLBACK_MB
    op.drop_constraint(op.f("ck_users_storage_mb"), "users", type_="check")
    conn.execute(
        sa.text("UPDATE users SET storage_mb = :d WHERE storage_mb IS NULL"),
        {"d": default_mb},
    )
    op.alter_column(
        "users", "storage_mb", nullable=False, server_default=sa.text("100")
    )
    _put_setting(conn, "iserv_default_quota_mb", default_mb)
