"""Automatische Vorschaubilder für die Dashboard-Kacheln.

``pages`` bekommt den Zustand der Vorschau:
- ``preview_state`` — ``pending`` (noch zu erzeugen), ``ready``, ``failed``.
  Der Spalten-Standard ``pending`` ist zugleich der Nachlauf für den
  Bestand: nach der Migration stehen alle Seiten in der Warteschlange.
- ``preview_version`` — ``active_version``, aus der das Bild stammt.
- ``preview_attempts`` — Fehlversuche seit dem letzten ``pending``.
- ``preview_updated_at`` — Zeitpunkt des letzten fertigen Bildes
  (Cache-Schlüssel in der Bild-URL).

``users.show_previews`` — Kachelbilder im Dashboard anzeigen (Standard an).

Das Bild selbst liegt als ``uploads/<uuid>/_preview.webp`` im Dateisystem.

Revision ID: 0017
Revises: 0016
Create Date: 2026-10-12
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0017"
down_revision: Union[str, Sequence[str], None] = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column("preview_state", sa.String(), nullable=False, server_default="pending"),
    )
    op.add_column("pages", sa.Column("preview_version", sa.Integer(), nullable=True))
    op.add_column(
        "pages",
        sa.Column("preview_attempts", sa.SmallInteger(), nullable=False, server_default="0"),
    )
    op.add_column(
        "pages", sa.Column("preview_updated_at", sa.DateTime(timezone=True), nullable=True)
    )
    # op.f(): fertiger Name, die Naming-Convention hängt nichts mehr davor.
    op.create_check_constraint(
        op.f("ck_pages_preview_state"),
        "pages",
        "preview_state IN ('pending','ready','failed')",
    )
    op.create_index(
        "ix_pages_preview_pending",
        "pages",
        ["updated_at"],
        postgresql_where=sa.text("preview_state = 'pending' AND deleted_at IS NULL"),
    )
    op.add_column(
        "users",
        sa.Column("show_previews", sa.Boolean(), nullable=False, server_default="true"),
    )


def downgrade() -> None:
    # Die Dateien _preview.webp bleiben liegen; sie werden mit der Seite gelöscht.
    op.drop_column("users", "show_previews")
    op.drop_index("ix_pages_preview_pending", table_name="pages")
    op.drop_constraint(op.f("ck_pages_preview_state"), "pages", type_="check")
    op.drop_column("pages", "preview_updated_at")
    op.drop_column("pages", "preview_attempts")
    op.drop_column("pages", "preview_version")
    op.drop_column("pages", "preview_state")
