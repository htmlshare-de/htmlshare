"""Index auf ``audit_log.occurred_at`` für die Löschfrist.

Die Löschfrist (``audit_retention_days``, services/audit.py) löscht im
nächtlichen Aufräumlauf alles mit ``occurred_at < cutoff``. Die
vorhandenen Indizes führen mit ``actor_user_id`` bzw. ``action`` und
helfen dabei nicht; ohne eigenen Index liefe jeder Lauf als Seq-Scan über
die ganze Tabelle.

Revision ID: 0020
Revises: 0019
Create Date: 2026-11-04
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0020"
down_revision: Union[str, Sequence[str], None] = "0019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_audit_log_occurred_at", "audit_log", ["occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_audit_log_occurred_at", table_name="audit_log")
