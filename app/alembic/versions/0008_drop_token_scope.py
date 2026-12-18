"""Tokens v2 — Etappe C: alte ``api_tokens.scope``-Spalte droppen.

Etappe B (Migration 0006) hatte ``scopes`` (JSONB-Liste) additiv eingeführt
und die alte ``scope``-Spalte mit ``CHECK(scope IN ('full','read','upload'))``
parallel behalten, damit das UI weiterlief. Mit der UI-Umstellung in
Etappe C (Multi-Select-Checkboxen) ist die alte Spalte überflüssig.

Diese Migration:
- Droppt den CheckConstraint ``ck_api_tokens_scope``
- Droppt die Spalte ``api_tokens.scope``

Downgrade rekonstruiert die Spalte aus der ``scopes``-Liste:
- ``["*"]``               -> ``'full'``
- ``["pages:upload"]``    -> ``'upload'``
- sonst                   -> ``'read'``

Revision ID: 0008
Revises: 0007
Create Date: 2026-05-21
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: Union[str, Sequence[str], None] = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_api_tokens_scope", "api_tokens", type_="check")
    op.drop_column("api_tokens", "scope")


def downgrade() -> None:
    op.add_column(
        "api_tokens",
        sa.Column(
            "scope", sa.String, nullable=False, server_default=sa.text("'full'")
        ),
    )
    op.execute(
        """
        UPDATE api_tokens SET scope = CASE
            WHEN scopes @> '["*"]'::jsonb            THEN 'full'
            WHEN scopes @> '["pages:upload"]'::jsonb THEN 'upload'
            ELSE 'read'
        END
        """
    )
    op.create_check_constraint(
        "ck_api_tokens_scope",
        "api_tokens",
        "scope IN ('full','read','upload')",
    )
