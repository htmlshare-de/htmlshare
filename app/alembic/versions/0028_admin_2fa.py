"""Optionale Zwei-Faktor-Anmeldung (TOTP) für den Admin-Bereich.

- ``user_totp``: ein TOTP-Secret je Konto, nur verschlüsselt
  (``secret_enc``, AES-256-GCM mit ``ENCRYPTION_KEY``). ``confirmed_at`` NULL
  heißt „Einrichtung angefangen, noch nicht bestätigt“. ``last_counter`` ist
  der Zeitschritt des zuletzt angenommenen Codes (Replay-Schutz),
  ``failed_count``/``locked_until`` die Sperre nach 5 Fehlversuchen.
- ``user_recovery_codes``: Wiederherstellungscodes, nur als SHA-256-Hash,
  je einmal gültig (``used_at``).
- ``sessions.mfa_valid_until``: bis wann die Sitzung den Admin-Bereich ohne
  neue Abfrage betreten darf (gleitend verlängert).
- ``users.mfa_required``: Pflicht je Konto, wirkt wie die Richtlinie
  ``required`` für dieses eine Konto.

Downgrade löscht beide Tabellen samt Secrets und die zwei Spalten.

Revision ID: 0028
Revises: 0027
Create Date: 2026-11-06
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0028"
down_revision: Union[str, Sequence[str], None] = "0027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_totp",
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id", ondelete="CASCADE", name=op.f("fk_user_totp_user_id_users")
            ),
            nullable=False,
        ),
        sa.Column("secret_enc", sa.String(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_counter", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("failed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_user_totp")),
    )
    op.create_table(
        "user_recovery_codes",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "users.id",
                ondelete="CASCADE",
                name=op.f("fk_user_recovery_codes_user_id_users"),
            ),
            nullable=False,
        ),
        sa.Column("code_hash", sa.String(64), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_user_recovery_codes")),
        sa.UniqueConstraint("code_hash", name=op.f("uq_user_recovery_codes_code_hash")),
    )
    op.create_index(
        op.f("ix_user_recovery_codes_user_id"), "user_recovery_codes", ["user_id"]
    )
    op.add_column(
        "sessions",
        sa.Column("mfa_valid_until", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "users",
        sa.Column("mfa_required", sa.Boolean(), nullable=False, server_default="false"),
    )


def downgrade() -> None:
    op.drop_column("users", "mfa_required")
    op.drop_column("sessions", "mfa_valid_until")
    op.drop_index(op.f("ix_user_recovery_codes_user_id"), table_name="user_recovery_codes")
    op.drop_table("user_recovery_codes")
    op.drop_table("user_totp")
