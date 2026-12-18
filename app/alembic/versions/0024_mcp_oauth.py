"""OAuth 2.1 für den MCP-Endpunkt (ADR 0007, Phase 2).

- ``oauth_clients``: per Dynamic Client Registration (RFC 7591) angelegte
  Clients; ein Client-Secret nur als SHA-256-Hex.
- ``oauth_authorization_codes``: einmalige Codes mit PKCE-Challenge (S256),
  Ressource und Scopes; nur der Hash.
- ``oauth_refresh_tokens``: rotierende Refresh-Tokens je Verbindung; nur
  der Hash.
- ``api_tokens.oauth_client_id`` / ``api_tokens.resource``: Eine Verbindung
  ist eine Zeile in ``api_tokens``; ``resource`` bindet ihre Zugriffstokens
  an den MCP-Endpunkt (RFC 8707).

Downgrade löscht alle OAuth-Verbindungen (ihre ``api_tokens``-Zeilen) und
die drei Tabellen.

Revision ID: 0024
Revises: 0023
Create Date: 2026-11-05
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0024"
down_revision: Union[str, Sequence[str], None] = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "oauth_clients",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("client_id", sa.String(), nullable=False),
        sa.Column("client_name", sa.String(), nullable=False),
        sa.Column("redirect_uris", JSONB(), nullable=False),
        sa.Column("token_endpoint_auth_method", sa.String(), nullable=False),
        sa.Column("client_secret_hash", sa.String(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("client_id", name=op.f("uq_oauth_clients_client_id")),
        sa.CheckConstraint(
            "token_endpoint_auth_method IN ('none','client_secret_post','client_secret_basic')",
            name=op.f("ck_oauth_clients_auth_method"),
        ),
        sa.CheckConstraint(
            "length(client_name) > 0", name=op.f("ck_oauth_clients_client_name_nonempty")
        ),
    )

    op.add_column(
        "api_tokens",
        sa.Column(
            "oauth_client_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "oauth_clients.id",
                ondelete="CASCADE",
                name=op.f("fk_api_tokens_oauth_client_id_oauth_clients"),
            ),
            nullable=True,
        ),
    )
    op.add_column("api_tokens", sa.Column("resource", sa.String(), nullable=True))
    op.create_index(
        "ix_api_tokens_oauth_client_id", "api_tokens", ["oauth_client_id"],
        postgresql_where=sa.text("oauth_client_id IS NOT NULL"),
    )

    op.create_table(
        "oauth_authorization_codes",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("code_hash", sa.String(), nullable=False),
        sa.Column(
            "client_id", sa.BigInteger(),
            sa.ForeignKey("oauth_clients.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "user_id", sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("redirect_uri", sa.String(), nullable=False),
        sa.Column("scopes", JSONB(), nullable=False),
        sa.Column("code_challenge", sa.String(), nullable=False),
        sa.Column("resource", sa.String(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "api_token_id", sa.BigInteger(),
            sa.ForeignKey("api_tokens.id", ondelete="SET NULL"), nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("code_hash", name=op.f("uq_oauth_authorization_codes_code_hash")),
    )

    op.create_table(
        "oauth_refresh_tokens",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column(
            "api_token_id", sa.BigInteger(),
            sa.ForeignKey("api_tokens.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("token_hash", name=op.f("uq_oauth_refresh_tokens_token_hash")),
    )
    op.create_index(
        "ix_oauth_refresh_tokens_api_token_id", "oauth_refresh_tokens", ["api_token_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_oauth_refresh_tokens_api_token_id", table_name="oauth_refresh_tokens")
    op.drop_table("oauth_refresh_tokens")
    op.drop_table("oauth_authorization_codes")
    # OAuth-Verbindungen haben ohne die Tabellen keine Bedeutung mehr.
    op.execute("DELETE FROM api_tokens WHERE oauth_client_id IS NOT NULL")
    op.drop_index("ix_api_tokens_oauth_client_id", table_name="api_tokens")
    op.drop_column("api_tokens", "resource")
    op.drop_column("api_tokens", "oauth_client_id")
    op.drop_table("oauth_clients")
