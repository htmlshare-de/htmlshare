"""Versionsquelle ``mcp`` für Änderungen über den MCP-Endpunkt.

- ``page_versions.source``: CHECK um ``mcp`` erweitert. Versionen, die ein
  KI-Assistent über ``/api/v1/mcp`` anlegt (``publish_html``,
  ``update_html``, ``patch_html``), tragen diese Quelle; ein Rollback
  bleibt ``rollback``.

Downgrade setzt vorhandene ``mcp``-Versionen auf ``upload`` zurück, damit
der alte CHECK wieder greift.

Revision ID: 0023
Revises: 0022
Create Date: 2026-11-05
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0023"
down_revision: Union[str, Sequence[str], None] = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source",
        "page_versions",
        "source IN ('upload','rollback','github','import','transfer','mcp')",
    )


def downgrade() -> None:
    op.execute("UPDATE page_versions SET source = 'upload' WHERE source = 'mcp'")
    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source",
        "page_versions",
        "source IN ('upload','rollback','github','import','transfer')",
    )
