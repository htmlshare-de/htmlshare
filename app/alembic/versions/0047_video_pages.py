"""Videos als eigene Seiten.

``pages.kind`` erlaubt zusätzlich 'video': eine Seite, deren Startdatei eine
``video.mp4`` ist (services/video.py). Keine neue Spalte.

Downgrade macht Video-Seiten zu normalen Seiten; die Dateien bleiben und
werden weiter als Datei ausgeliefert.

Revision ID: 0047
Revises: 0046
Create Date: 2026-12-03
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op

revision: str = "0047"
down_revision: Union[str, Sequence[str], None] = "0046"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_pages_kind"), "pages", type_="check")
    op.create_check_constraint(
        op.f("ck_pages_kind"), "pages", "kind IN ('html','scorm','video')"
    )


def downgrade() -> None:
    op.execute("UPDATE pages SET kind = 'html' WHERE kind = 'video'")
    op.drop_constraint(op.f("ck_pages_kind"), "pages", type_="check")
    op.create_check_constraint(
        op.f("ck_pages_kind"), "pages", "kind IN ('html','scorm')"
    )
