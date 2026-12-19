"""Aufträge der Video-Umwandlung (ADR 0013).

Rein additiv: Tabelle ``video_jobs`` und vier Spalten an
``video_upload_links``. Bestehende Tabellen und damit alle
Freigabe-Adressen bleiben unberührt.

Revision ID: 0054
Revises: 0053
Create Date: 2026-12-18
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0054"
down_revision: Union[str, Sequence[str], None] = "0053"
branch_labels = None
depends_on = None

_STATUSES = "'uploaded','probed','queued','running','done','failed','cancelled'"


def _ts(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade() -> None:
    op.create_table(
        "video_jobs",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("uuid", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE", name=op.f("fk_video_jobs_user_id_users")),
            nullable=False,
        ),
        sa.Column("group_id", sa.BigInteger(), nullable=True),
        sa.Column("source", sa.String(8), nullable=False, server_default="web"),
        sa.Column("status", sa.String(12), nullable=False, server_default="uploaded"),
        sa.Column(
            "target_folder_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "folders.id", ondelete="SET NULL", name=op.f("fk_video_jobs_target_folder_id_folders")
            ),
            nullable=True,
        ),
        sa.Column(
            "target_page_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "pages.id", ondelete="SET NULL", name=op.f("fk_video_jobs_target_page_id_pages")
            ),
            nullable=True,
        ),
        # Ziel „neue Version“ gewählt? Bleibt stehen, auch wenn die Seite
        # inzwischen gelöscht ist (target_page_id → NULL): Dann scheitert der
        # Auftrag, statt still eine neue Seite anzulegen.
        sa.Column("wants_version", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("title", sa.String(200), nullable=False, server_default=""),
        sa.Column("is_public", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("original_name", sa.String(255), nullable=False, server_default=""),
        sa.Column("original_bytes", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("probe", postgresql.JSONB(), nullable=True),
        sa.Column("target_mb", sa.Integer(), nullable=True),
        sa.Column("preset", sa.String(8), nullable=True),
        sa.Column("params", postgresql.JSONB(), nullable=True),
        sa.Column("notify_mail", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("progress", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("eta_s", sa.Integer(), nullable=True),
        sa.Column("attempts", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("error_code", sa.String(40), nullable=True),
        sa.Column("error", sa.String(500), nullable=True),
        sa.Column(
            "result_page_id",
            sa.BigInteger(),
            sa.ForeignKey(
                "pages.id", ondelete="SET NULL", name=op.f("fk_video_jobs_result_page_id_pages")
            ),
            nullable=True,
        ),
        sa.Column("result_bytes", sa.BigInteger(), nullable=True),
        sa.Column("api_token_id", sa.BigInteger(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        _ts("probed_at"),
        _ts("queued_at"),
        _ts("started_at"),
        _ts("progress_at"),
        _ts("finished_at"),
        _ts("original_deleted_at"),
        _ts("mail_sent_at"),
        _ts("seen_at"),
        sa.CheckConstraint(f"status IN ({_STATUSES})", name=op.f("ck_video_jobs_status")),
        sa.CheckConstraint("source IN ('web','api','mcp')", name=op.f("ck_video_jobs_source")),
        sa.CheckConstraint(
            "preset IS NULL OR preset IN ('klein','mittel','gross','eigen')",
            name=op.f("ck_video_jobs_preset"),
        ),
        sa.CheckConstraint("progress BETWEEN 0 AND 100", name=op.f("ck_video_jobs_progress")),
        sa.UniqueConstraint("uuid", name=op.f("uq_video_jobs_uuid")),
    )
    op.create_index(
        "uq_video_jobs_one_open",
        "video_jobs",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status IN ('uploaded','probed','queued','running')"),
    )
    op.create_index("ix_video_jobs_status_queued", "video_jobs", ["status", "queued_at"])
    op.create_index("ix_video_jobs_user_created", "video_jobs", ["user_id", "created_at"])

    op.add_column("video_upload_links", sa.Column("target_mb", sa.Integer(), nullable=True))
    op.add_column("video_upload_links", sa.Column("preset", sa.String(8), nullable=True))
    op.add_column(
        "video_upload_links",
        sa.Column("notify_mail", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    # Auftrag, den die Einmal-Adresse angelegt hat (Statusanzeige nach dem Upload).
    op.add_column(
        "video_upload_links",
        sa.Column(
            "job_id", sa.BigInteger(),
            sa.ForeignKey("video_jobs.id", ondelete="SET NULL"), nullable=True,
        ),
    )


def downgrade() -> None:
    op.drop_column("video_upload_links", "job_id")
    op.drop_column("video_upload_links", "notify_mail")
    op.drop_column("video_upload_links", "preset")
    op.drop_column("video_upload_links", "target_mb")
    op.drop_index("ix_video_jobs_user_created", table_name="video_jobs")
    op.drop_index("ix_video_jobs_status_queued", table_name="video_jobs")
    op.drop_index("uq_video_jobs_one_open", table_name="video_jobs")
    op.drop_table("video_jobs")
