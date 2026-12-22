"""Wissensspeicher („Mein Wissen“, ADR 0015).

Zwei neue Tabellen:

- ``knowledge_entries``: ein Eintrag je Konto, Art (``rule`` Hausregel,
  ``topic`` Wissen zu einer Seitenart, ``template`` Vorlage) und Schlüssel.
  ``active_version`` zeigt auf die gültige, ``pending_version`` auf einen
  offenen Vorschlag. Eine Vorlage verweist auf ihre Seite (``page_id``).
- ``knowledge_versions``: jede Fassung mit Herkunft (Quelle, Token, Name des
  Tokens bzw. OAuth-Clients als Kopie) und dem Grund, warum sie ein Vorschlag
  wurde (``flag``).

Dazu ``pages.is_template`` (Vorlagenseite, ohne Freigabe) und
``users.knowledge_enabled`` (Schalter des Kontos, Vorgabe an).

``ui.knowledge`` steht in der Vorgabe des Standardmodus. Hat die
Administration die Liste ``ui_standard_items`` schon gespeichert, hängt die
Migration den Punkt an (wie 0057 für ``ui.youtube``, Merker
``ui_knowledge_standard_added``); sichtbar wird er erst mit
``knowledge_enabled``.

Sonst rein additiv: Kein vorhandener Datensatz wird umgebaut, kein Kürzel
und keine Adresse unter ``/p/`` oder ``/f/`` ändert sich.

Downgrade löscht den Wissensspeicher. Vorlagenseiten bleiben als normale
Seiten ohne Freigabe stehen.

Revision ID: 0058
Revises: 0057
Create Date: 2026-12-21
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0058"
down_revision: Union[str, None] = "0057"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ITEMS_KEY = "ui_standard_items"
_MARKER_KEY = "ui_knowledge_standard_added"
_ITEM = "ui.knowledge"


def _read_items(conn) -> tuple[list | None, bool]:
    row = conn.execute(
        sa.text("SELECT value FROM app_settings WHERE key = :k"), {"k": _ITEMS_KEY}
    ).first()
    if row is None:
        return None, False
    value = row[0]
    if isinstance(value, dict) and "v" in value:
        inner = value["v"]
        return (inner if isinstance(inner, list) else None), True
    return (value if isinstance(value, list) else None), False


def _write_items(conn, items: list, wrapped: bool) -> None:
    conn.execute(
        sa.text(
            "UPDATE app_settings SET value = CAST(:v AS JSONB), updated_at = now() "
            "WHERE key = :k"
        ),
        {"v": json.dumps({"v": items} if wrapped else items), "k": _ITEMS_KEY},
    )


def _add_standard_item(conn) -> None:
    items, wrapped = _read_items(conn)
    if items is None or _ITEM in items:
        return
    _write_items(conn, [*items, _ITEM], wrapped)
    conn.execute(
        sa.text(
            "INSERT INTO app_settings (key, value) VALUES (:k, CAST(:v AS JSONB)) "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ),
        {"k": _MARKER_KEY, "v": json.dumps({"v": True})},
    )


def _remove_standard_item(conn) -> None:
    marker = conn.execute(
        sa.text("SELECT 1 FROM app_settings WHERE key = :k"), {"k": _MARKER_KEY}
    ).first()
    if marker is None:
        return
    items, wrapped = _read_items(conn)
    if items is not None and _ITEM in items:
        _write_items(conn, [i for i in items if i != _ITEM], wrapped)
    conn.execute(sa.text("DELETE FROM app_settings WHERE key = :k"), {"k": _MARKER_KEY})


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column("is_template", sa.Boolean(), nullable=False, server_default="false"),
    )
    op.create_index(
        "ix_pages_templates",
        "pages",
        ["user_id"],
        postgresql_where=sa.text("is_template"),
    )
    op.add_column(
        "users",
        sa.Column("knowledge_enabled", sa.Boolean(), nullable=False, server_default="true"),
    )

    op.create_table(
        "knowledge_entries",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("uuid", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_knowledge_entries_user_id_users")
            ),
            nullable=False,
        ),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("key", sa.String(60), nullable=False),
        sa.Column(
            "page_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "pages.id", ondelete="CASCADE", name=op.f("fk_knowledge_entries_page_id_pages")
            ),
            nullable=True,
        ),
        sa.Column("active_version", sa.Integer(), nullable=True),
        sa.Column("pending_version", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_entries")),
        sa.UniqueConstraint("uuid", name=op.f("uq_knowledge_entries_uuid")),
        sa.UniqueConstraint(
            "user_id", "kind", "key", name=op.f("uq_knowledge_entries_user_kind_key")
        ),
        sa.CheckConstraint(
            "kind IN ('rule','topic','template')", name=op.f("ck_knowledge_entries_kind")
        ),
        sa.CheckConstraint(
            "key ~ '^[a-z0-9]+(-[a-z0-9]+)*$'", name=op.f("ck_knowledge_entries_key_format")
        ),
        sa.CheckConstraint(
            "(kind = 'template') = (page_id IS NOT NULL)",
            name=op.f("ck_knowledge_entries_template_page"),
        ),
        sa.CheckConstraint(
            "active_version IS NOT NULL OR pending_version IS NOT NULL",
            name=op.f("ck_knowledge_entries_has_version"),
        ),
    )
    op.create_index("ix_knowledge_entries_user_kind", "knowledge_entries", ["user_id", "kind"])
    op.create_index("ix_knowledge_entries_page", "knowledge_entries", ["page_id"])

    op.create_table(
        "knowledge_versions",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "entry_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "knowledge_entries.id",
                ondelete="CASCADE",
                name=op.f("fk_knowledge_versions_entry_id_knowledge_entries"),
            ),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("use_when", sa.String(300), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=True),
        sa.Column("page_version", sa.Integer(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column(
            "token_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "api_tokens.id",
                ondelete="SET NULL",
                name=op.f("fk_knowledge_versions_token_id_api_tokens"),
            ),
            nullable=True,
        ),
        sa.Column("origin_label", sa.String(120), nullable=False, server_default=""),
        sa.Column("flag", sa.String(), nullable=True),
        sa.Column("decision", sa.String(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_knowledge_versions")),
        sa.UniqueConstraint(
            "entry_id", "version", name=op.f("uq_knowledge_versions_entry_version")
        ),
        sa.CheckConstraint(
            "source IN ('browser','mcp','api','import','backup')",
            name=op.f("ck_knowledge_versions_source"),
        ),
        sa.CheckConstraint(
            "flag IS NULL OR flag IN ('rule','external','script','network')",
            name=op.f("ck_knowledge_versions_flag"),
        ),
        sa.CheckConstraint(
            "decision IS NULL OR decision IN ('accepted','rejected')",
            name=op.f("ck_knowledge_versions_decision"),
        ),
    )
    op.create_index("ix_knowledge_versions_token", "knowledge_versions", ["token_id"])

    _add_standard_item(op.get_bind())


def downgrade() -> None:
    _remove_standard_item(op.get_bind())
    op.drop_index("ix_knowledge_versions_token", table_name="knowledge_versions")
    op.drop_table("knowledge_versions")
    op.drop_index("ix_knowledge_entries_page", table_name="knowledge_entries")
    op.drop_index("ix_knowledge_entries_user_kind", table_name="knowledge_entries")
    op.drop_table("knowledge_entries")
    op.drop_column("users", "knowledge_enabled")
    op.drop_index("ix_pages_templates", table_name="pages")
    op.drop_column("pages", "is_template")
