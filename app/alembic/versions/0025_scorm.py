"""SCORM-Pakete.

- ``pages.kind``: 'html' (wie bisher) oder 'scorm'.
- ``page_versions.scorm``: ausgewertetes ``imsmanifest.xml`` je Version.
- ``scorm_attempts``: SCORM-Datensatz je Code (``share_responses``) und
  Lerneinheit; wird mit der Code-Zeile gelöscht.

Downgrade löscht alle SCORM-Stände und macht SCORM-Seiten zu normalen
Bündeln (die Dateien bleiben, die Startdatei der ersten Einheit ist
weiterhin ``entry_file``).

Revision ID: 0025
Revises: 0024
Create Date: 2026-11-05
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0025"
down_revision: Union[str, Sequence[str], None] = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pages",
        sa.Column("kind", sa.String(), nullable=False, server_default="html"),
    )
    # op.f(): fertiger Name, die Naming-Convention hängt nichts mehr davor.
    op.create_check_constraint(
        op.f("ck_pages_kind"), "pages", "kind IN ('html','scorm')"
    )
    op.add_column("page_versions", sa.Column("scorm", JSONB(), nullable=True))

    op.create_table(
        "scorm_attempts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column(
            "response_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "share_responses.id",
                ondelete="CASCADE",
                name=op.f("fk_scorm_attempts_response_id_share_responses"),
            ),
            nullable=False,
        ),
        sa.Column("sco_key", sa.String(100), nullable=False),
        sa.Column("page_version", sa.Integer(), nullable=False),
        sa.Column("cmi", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("completion", sa.String(20), nullable=True),
        sa.Column("success", sa.String(10), nullable=True),
        sa.Column("score_scaled", sa.Float(), nullable=True),
        sa.Column("score_raw", sa.Float(), nullable=True),
        sa.Column("score_max", sa.Float(), nullable=True),
        sa.Column("total_time_s", sa.Integer(), nullable=True),
        sa.Column("size_bytes", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scorm_attempts")),
        sa.UniqueConstraint(
            "response_id", "sco_key", name=op.f("uq_scorm_attempts_response_sco")
        ),
    )
    op.create_index(
        op.f("ix_scorm_attempts_response_id"), "scorm_attempts", ["response_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_scorm_attempts_response_id"), table_name="scorm_attempts")
    op.drop_table("scorm_attempts")
    op.drop_column("page_versions", "scorm")
    op.drop_constraint(op.f("ck_pages_kind"), "pages", type_="check")
    op.drop_column("pages", "kind")
