"""Inhalts-Pakete + Versand an Kolleg:innen (Postkorb).

- ``page_versions.source``: CHECK um ``import`` (Paket-Import) und
  ``transfer`` (angenommene Sendung) erweitert.
- ``users.notify_transfers``: Mail bei neuer Sendung (Profil-Schalter).
- ``transfer_packages``: Schnappschuss einer Sendung als ``.htmlshare.zip``
  unter ``uploads/_transfers/<uuid>.htmlshare.zip`` — einmal pro
  Sendevorgang, auch bei mehreren Empfänger:innen.
- ``transfers``: eine Zeile pro Empfänger:in mit Status-Lebenszyklus
  ``pending`` → ``accepted`` | ``declined`` | ``withdrawn`` | ``expired``.
- ``role_scopes``: ``transfers:read``/``transfers:write`` für ``admin`` und
  ``teacher`` auf Bestands-Installationen (Neuinstallationen seedet der
  Lifespan-Hook).

Revision ID: 0015
Revises: 0014
Create Date: 2026-09-28
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0015"
down_revision: Union[str, Sequence[str], None] = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source",
        "page_versions",
        "source IN ('upload','rollback','github','import','transfer')",
    )

    op.add_column(
        "users",
        sa.Column("notify_transfers", sa.Boolean(), nullable=False, server_default=sa.true()),
    )

    op.create_table(
        "transfer_packages",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column("uuid", postgresql.UUID(as_uuid=True), nullable=False, unique=True),
        sa.Column(
            "sender_id", sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("title", sa.String, nullable=False),
        sa.Column("page_count", sa.Integer, nullable=False),
        sa.Column("folder_count", sa.Integer, nullable=False),
        sa.Column("size_bytes", sa.BigInteger, nullable=False),
        sa.Column("unpacked_bytes", sa.BigInteger, nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("NOW()"),
        ),
    )

    op.create_table(
        "transfers",
        sa.Column("id", sa.BigInteger, primary_key=True),
        sa.Column(
            "package_id", sa.BigInteger,
            sa.ForeignKey("transfer_packages.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "sender_id", sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column(
            "recipient_id", sa.BigInteger,
            sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("status", sa.String, nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("result", postgresql.JSONB, nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "status IN ('pending','accepted','declined','withdrawn','expired')",
            name="ck_transfers_status",
        ),
        sa.CheckConstraint("sender_id <> recipient_id", name="ck_transfers_not_self"),
    )
    op.create_index("ix_transfers_recipient_status", "transfers", ["recipient_id", "status"])
    op.create_index("ix_transfers_sender_created", "transfers", ["sender_id", "created_at"])
    op.create_index("ix_transfers_package", "transfers", ["package_id"])

    # Für admin UND teacher: sync_code_to_db ergänzt admin nur für Scopes,
    # die noch in *keiner* Rolle stehen — nach dem teacher-Insert griffe er
    # nicht mehr.
    op.execute("""
        INSERT INTO role_scopes (role, scope)
        SELECT r.role, s.scope
        FROM (VALUES ('admin'), ('teacher')) AS r(role)
        CROSS JOIN (VALUES ('transfers:read'), ('transfers:write')) AS s(scope)
        WHERE EXISTS (SELECT 1 FROM role_scopes rs WHERE rs.role = r.role)
        ON CONFLICT DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DELETE FROM role_scopes WHERE scope IN ('transfers:read','transfers:write')")
    op.drop_index("ix_transfers_package", table_name="transfers")
    op.drop_index("ix_transfers_sender_created", table_name="transfers")
    op.drop_index("ix_transfers_recipient_status", table_name="transfers")
    op.drop_table("transfers")
    op.drop_table("transfer_packages")
    op.drop_column("users", "notify_transfers")
    op.execute(
        "UPDATE page_versions SET source = 'upload' WHERE source IN ('import','transfer')"
    )
    op.drop_constraint("ck_page_versions_source", "page_versions", type_="check")
    op.create_check_constraint(
        "ck_page_versions_source",
        "page_versions",
        "source IN ('upload','rollback','github')",
    )
