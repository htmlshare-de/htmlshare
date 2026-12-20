"""YouTube-Seiten.

``pages.kind`` erlaubt zusätzlich 'youtube': eine Seite, deren Startdatei
``youtube.json`` ist (services/youtube.py). ``page_versions.youtube`` hält die
ausgewertete Datei dieser Version, wie ``page_versions.scorm`` das Manifest.

Für „Offline vorhalten“ (Etappe 2) bekommen die Video-Aufträge schon hier den
Status ``fetching`` (vor ``uploaded``) und die Felder ``origin``,
``youtube_id``, ``clip_start_s``, ``clip_end_s`` und ``rights_basis``. Der
Index „ein offener Auftrag je Konto“ zählt ``fetching`` mit.

``ui.youtube`` steht in der Vorgabe des Standardmodus. Hat die
Administration die Liste ``ui_standard_items`` schon gespeichert, hängt die
Migration den Punkt an (wie 0051 für ``ui.mcp``, Merker
``ui_youtube_standard_added``); sichtbar wird er erst mit ``youtube_enabled``.

Downgrade macht YouTube-Seiten zu normalen Seiten (die Dateien bleiben und
werden als Datei ausgeliefert) und löscht YouTube-Aufträge.

Revision ID: 0057
Revises: 0056
Create Date: 2026-12-20
"""
from __future__ import annotations

import json
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0057"
down_revision: Union[str, None] = "0056"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_OLD_STATUSES = "'uploaded','probed','queued','running','done','failed','cancelled'"
_NEW_STATUSES = "'fetching'," + _OLD_STATUSES
_OLD_OPEN = "status IN ('uploaded','probed','queued','running')"
_NEW_OPEN = "status IN ('fetching','uploaded','probed','queued','running')"


_ITEMS_KEY = "ui_standard_items"
_MARKER_KEY = "ui_youtube_standard_added"
_ITEM = "ui.youtube"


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


def _one_open_index(where: str) -> None:
    op.drop_index("uq_video_jobs_one_open", table_name="video_jobs")
    op.create_index(
        "uq_video_jobs_one_open",
        "video_jobs",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text(where),
    )


def upgrade() -> None:
    op.drop_constraint(op.f("ck_pages_kind"), "pages", type_="check")
    op.create_check_constraint(
        op.f("ck_pages_kind"), "pages", "kind IN ('html','scorm','video','youtube')"
    )
    op.add_column(
        "page_versions",
        sa.Column("youtube", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )

    op.drop_constraint(op.f("ck_video_jobs_status"), "video_jobs", type_="check")
    op.create_check_constraint(
        op.f("ck_video_jobs_status"), "video_jobs", f"status IN ({_NEW_STATUSES})"
    )
    op.add_column(
        "video_jobs",
        sa.Column("origin", sa.String(8), nullable=False, server_default="upload"),
    )
    op.add_column("video_jobs", sa.Column("youtube_id", sa.String(11), nullable=True))
    op.add_column("video_jobs", sa.Column("clip_start_s", sa.Integer(), nullable=True))
    op.add_column("video_jobs", sa.Column("clip_end_s", sa.Integer(), nullable=True))
    op.add_column("video_jobs", sa.Column("rights_basis", sa.String(12), nullable=True))
    op.create_check_constraint(
        op.f("ck_video_jobs_origin"), "video_jobs", "origin IN ('upload','youtube')"
    )
    op.create_check_constraint(
        op.f("ck_video_jobs_rights_basis"),
        "video_jobs",
        "rights_basis IS NULL OR rights_basis IN ('own','permission','license')",
    )
    _one_open_index(_NEW_OPEN)
    _add_standard_item(op.get_bind())


def downgrade() -> None:
    _remove_standard_item(op.get_bind())
    op.execute("DELETE FROM video_jobs WHERE origin = 'youtube' OR status = 'fetching'")
    _one_open_index(_OLD_OPEN)
    op.drop_constraint(op.f("ck_video_jobs_rights_basis"), "video_jobs", type_="check")
    op.drop_constraint(op.f("ck_video_jobs_origin"), "video_jobs", type_="check")
    for col in ("rights_basis", "clip_end_s", "clip_start_s", "youtube_id", "origin"):
        op.drop_column("video_jobs", col)
    op.drop_constraint(op.f("ck_video_jobs_status"), "video_jobs", type_="check")
    op.create_check_constraint(
        op.f("ck_video_jobs_status"), "video_jobs", f"status IN ({_OLD_STATUSES})"
    )

    op.drop_column("page_versions", "youtube")
    op.execute("UPDATE pages SET kind = 'html' WHERE kind = 'youtube'")
    op.drop_constraint(op.f("ck_pages_kind"), "pages", type_="check")
    op.create_check_constraint(
        op.f("ck_pages_kind"), "pages", "kind IN ('html','scorm','video')"
    )
