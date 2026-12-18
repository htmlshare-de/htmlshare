"""Herkunft importierter Seiten für „Links reparieren“.


Hin (rein additiv):

1. ``pages.origin_slugs`` (JSONB, NULL = keine Herkunft) — alte Slugs der
   Seite beim Absender.
2. ``pages.origin_hosts`` (JSONB, NULL) — Quell-Hosts aus dem Manifest.
3. ``pages.relink_pending`` (INTEGER NOT NULL DEFAULT 0) — Zahl der
   reparierbaren Links (Menü/Hinweis).
4. ``page_versions.source`` erlaubt zusätzlich ``relink``.

Bestehende Seiten bekommen keine Herkunft: Bereits angenommene Kopien
erhalten kein Reparatur-Angebot.

Rückweg: ``relink``-Versionen werden ``upload``, die Spalten verschwinden.

Revision ID: 0034
Revises: 0033
Create Date: 2026-11-08
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0034"
down_revision: Union[str, Sequence[str], None] = "0033"
branch_labels = None
depends_on = None

_SOURCES_OLD = "('upload','rollback','github','import','transfer','mcp','partner')"
_SOURCES_NEW = "('upload','rollback','github','import','transfer','mcp','partner','relink')"


def upgrade() -> None:
    op.add_column("pages", sa.Column("origin_slugs", JSONB(), nullable=True))
    op.add_column("pages", sa.Column("origin_hosts", JSONB(), nullable=True))
    op.add_column(
        "pages",
        sa.Column("relink_pending", sa.Integer(), nullable=False, server_default="0"),
    )
    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source", "page_versions", f"source IN {_SOURCES_NEW}"
    )


def downgrade() -> None:
    op.execute("UPDATE page_versions SET source = 'upload' WHERE source = 'relink'")
    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source", "page_versions", f"source IN {_SOURCES_OLD}"
    )
    op.drop_column("pages", "relink_pending")
    op.drop_column("pages", "origin_hosts")
    op.drop_column("pages", "origin_slugs")
