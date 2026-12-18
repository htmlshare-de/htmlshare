"""Selbstregistrierung per Einladungscode (ADR 0006).

``signup_invites`` — eine Einladung, die der Admin anlegt:
- ``batch`` (Stapel): N Codes à eine Nutzung, für Druckbogen
- ``pool`` (Kontingent-Code): ein Code für bis zu N Registrierungen

``signup_codes`` — die einlösbaren Codes. In der DB liegt der SHA-256-Hex;
``token_enc`` hält den Klartext AES-GCM-verschlüsselt, damit der Admin
Druckbogen und Beamer-QR später erneut öffnen kann.

``users.email`` wird optional: selbst registrierte Konten dürfen ohne
Zugangsdaten bestehen. Der Partial-Index ``uq_users_email_active`` auf
``lower(email)`` lässt mehrere NULL zu und bleibt unverändert.
``users.signup_code_id`` hält die Herkunft fest.

Achtung beim Downgrade: Scheitert, solange Konten ohne E-Mail existieren
(die Spalte kann dann nicht wieder NOT NULL werden). Einladungen gehen
verloren.


Revision ID: 0019
Revises: 0018
Create Date: 2026-11-04
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0019"
down_revision: Union[str, Sequence[str], None] = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "signup_invites",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("label", sa.String(), nullable=False),
        sa.Column("storage_mb", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_by",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("kind IN ('batch','pool')", name=op.f("ck_signup_invites_kind")),
        sa.CheckConstraint("length(label) > 0", name=op.f("ck_signup_invites_label_nonempty")),
        sa.CheckConstraint(
            "storage_mb BETWEEN 1 AND 10000", name=op.f("ck_signup_invites_storage_mb")
        ),
    )
    op.create_table(
        "signup_codes",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "invite_id",
            sa.BigInteger(),
            sa.ForeignKey("signup_invites.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(), nullable=False, unique=True),
        sa.Column("token_enc", sa.String(), nullable=False),
        sa.Column("prefix", sa.String(12), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False),
        sa.Column("used_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "max_uses BETWEEN 1 AND 200", name=op.f("ck_signup_codes_max_uses")
        ),
        sa.CheckConstraint(
            "used_count >= 0 AND used_count <= max_uses",
            name=op.f("ck_signup_codes_used_count"),
        ),
    )
    op.create_index("ix_signup_codes_invite", "signup_codes", ["invite_id"])

    op.alter_column("users", "email", existing_type=sa.String(), nullable=True)
    op.add_column(
        "users",
        sa.Column(
            "signup_code_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "signup_codes.id",
                ondelete="SET NULL",
                name=op.f("fk_users_signup_code_id_signup_codes"),
            ),
            nullable=True,
        ),
    )
    op.create_index("ix_users_signup_code", "users", ["signup_code_id"])


def downgrade() -> None:
    conn = op.get_bind()
    missing = conn.execute(sa.text("SELECT count(*) FROM users WHERE email IS NULL")).scalar()
    if missing:
        raise RuntimeError(
            f"{missing} Konto/Konten ohne E-Mail — erst Zugangsdaten nachtragen "
            "oder die Konten löschen, dann erneut zurückrollen."
        )
    op.drop_index("ix_users_signup_code", table_name="users")
    op.drop_constraint(
        op.f("fk_users_signup_code_id_signup_codes"), "users", type_="foreignkey"
    )
    op.drop_column("users", "signup_code_id")
    op.alter_column("users", "email", existing_type=sa.String(), nullable=False)
    op.drop_index("ix_signup_codes_invite", table_name="signup_codes")
    op.drop_table("signup_codes")
    op.drop_table("signup_invites")
