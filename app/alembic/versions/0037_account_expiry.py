"""Konten mit Ablaufdatum: Sperre, Sicherung, Erinnerung, Löschung.


Hin (rein additiv):

1. ``signup_invites.account_valid_until`` (DATE NULL): Konten aus dieser
   Einladung gelten bis einschließlich diesem Tag.
2. ``users.valid_until`` (DATE NULL): letzter gültiger Tag, NULL = unbefristet.
3. ``users.expired_at`` (TIMESTAMPTZ NULL): Zeitpunkt der Sperre durch
   Ablauf, Start der Löschfrist.
4. ``users.expiry_warned_for`` (DATE NULL) und ``users.expiry_reminded_at``
   (TIMESTAMPTZ NULL): Merker für die Mails vor und nach der Sperre.
5. Check ``expired_at IS NULL OR valid_until IS NOT NULL`` und Teilindex
   auf ``valid_until``.
6. ``user_backups.trigger`` kennt zusätzlich ``expiry``.

Kein Backfill: Bestandskonten bleiben unbefristet.

Rückweg: Sicherungen mit ``trigger='expiry'`` werden zu ``scheduled``; durch
Ablauf gesperrte Konten bleiben gesperrt (``is_active`` bleibt ``false``),
verlieren aber Datum und Löschfrist.

Revision ID: 0037
Revises: 0036
Create Date: 2026-11-20
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0037"
down_revision: Union[str, Sequence[str], None] = "0036"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("signup_invites", sa.Column("account_valid_until", sa.Date(), nullable=True))
    op.add_column("users", sa.Column("valid_until", sa.Date(), nullable=True))
    op.add_column("users", sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("expiry_warned_for", sa.Date(), nullable=True))
    op.add_column(
        "users", sa.Column("expiry_reminded_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_users_expired_needs_date"),
        "users",
        "expired_at IS NULL OR valid_until IS NOT NULL",
    )
    op.create_index(
        "ix_users_valid_until",
        "users",
        ["valid_until"],
        postgresql_where=sa.text("valid_until IS NOT NULL"),
    )
    op.drop_constraint(op.f("ck_user_backups_trigger"), "user_backups", type_="check")
    op.create_check_constraint(
        op.f("ck_user_backups_trigger"),
        "user_backups",
        "trigger IN ('manual','scheduled','expiry')",
    )


def downgrade() -> None:
    op.execute("UPDATE user_backups SET trigger = 'scheduled' WHERE trigger = 'expiry'")
    op.drop_constraint(op.f("ck_user_backups_trigger"), "user_backups", type_="check")
    op.create_check_constraint(
        op.f("ck_user_backups_trigger"),
        "user_backups",
        "trigger IN ('manual','scheduled')",
    )
    op.drop_index("ix_users_valid_until", table_name="users")
    op.drop_constraint(op.f("ck_users_expired_needs_date"), "users", type_="check")
    op.drop_column("users", "expiry_reminded_at")
    op.drop_column("users", "expiry_warned_for")
    op.drop_column("users", "expired_at")
    op.drop_column("users", "valid_until")
    op.drop_column("signup_invites", "account_valid_until")
