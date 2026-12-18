"""Tokens v2.4 v0.2.0 Etappe A: Scopes JSONB, use_count, role_scopes.

**Additive Migration.** Die alte Spalte ``api_tokens.scope`` (single TEXT)
bleibt in dieser Etappe **erhalten** — der Service-Layer (Etappe B) liest
sie noch. Erst eine Folge-Migration entfernt sie nach dem Service-Refactor.

Was diese Migration tut:
- ``api_tokens.scopes`` (JSONB list[str]) neu, gefüllt aus dem alten
  ``scope`` (``full``->``["*"]``, ``upload``->``["pages:upload"]``,
  ``read``->``["pages:read","folders:read","tags:read","stats:read"]``).
- ``api_tokens.use_count`` (INT default 0) neu.
- Tabelle ``role_scopes`` neu (Role-Scope-Matrix, DB-gepflegt).

Der Bootstrap-Seed (admin->alle, teacher->alle Nicht-admin_only) läuft
im Lifespan-Hook beim App-Start — diese Migration importiert keinen
App-Code (sonst Zyklen bei späteren Scope-Erweiterungen).

Revision ID: 0006
Revises: 0005
Create Date: 2026-05-20
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006"
down_revision: Union[str, Sequence[str], None] = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "api_tokens",
        sa.Column(
            "scopes",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "api_tokens",
        sa.Column(
            "use_count",
            sa.Integer,
            nullable=False,
            server_default=sa.text("0"),
        ),
    )

    op.execute("""
        UPDATE api_tokens SET scopes = CASE
            WHEN scope = 'full'   THEN '["*"]'::jsonb
            WHEN scope = 'upload' THEN '["pages:upload"]'::jsonb
            WHEN scope = 'read'   THEN '["pages:read","folders:read","tags:read","stats:read"]'::jsonb
            ELSE '[]'::jsonb
        END
        WHERE scopes = '[]'::jsonb
    """)

    op.create_table(
        "role_scopes",
        sa.Column("role", sa.String, primary_key=True),
        sa.Column("scope", sa.String, primary_key=True),
        sa.Column(
            "granted_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "granted_by",
            sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_table("role_scopes")
    op.drop_column("api_tokens", "use_count")
    op.drop_column("api_tokens", "scopes")
