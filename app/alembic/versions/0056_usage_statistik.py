"""Statistik: Tageszeilen, Stundenzeilen, Warnungen der Traffic-Grenze.

Rein additiv. ``usage_daily`` hält je Tag (Ortszeit), Kennzahl, Gruppe, Konto
und Seite eine Summe, ``usage_hourly`` je Stunde (UTC) und Gruppe ohne Konto
und Seite (nur für den 24-Stunden-Graphen). ``usage_alerts`` merkt sich, welche
Warnung der Traffic-Grenze in einem Monat schon verschickt wurde. Keine IP,
keine Uhrzeit einzelner Aufrufe. ``services/usage.py`` schreibt, ``cleanup``
löscht nach den Fristen.

Alte Aufrufe aus ``access_log`` werden als Tagessummen (``views``) übernommen;
Konto und Gruppe vom heutigen Besitzer der Seite. Gelöscht wird hier nichts.

Revision ID: 0056
Revises: 0055
Create Date: 2026-12-19
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0056"
down_revision: Union[str, None] = "0055"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _fk(table: str, col: str, target: str) -> sa.ForeignKey:
    return sa.ForeignKey(
        f"{target}.id", ondelete="SET NULL", name=op.f(f"fk_{table}_{col}_{target}")
    )


# Auch von app/tests/test_usage.py gegen echte Zeilen geprüft.
BACKFILL = """INSERT INTO usage_daily (day, metric, group_id, user_id, page_id, value)
SELECT (a.accessed_at AT TIME ZONE :tz)::date, 'views', u.group_id, p.user_id, a.page_id, count(*)
FROM access_log a JOIN pages p ON p.id = a.page_id
LEFT JOIN users u ON u.id = p.user_id
GROUP BY 1, 3, 4, 5"""


def upgrade() -> None:
    op.create_table(
        "usage_daily",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("metric", sa.String(20), nullable=False),
        sa.Column("group_id", sa.BigInteger(), _fk("usage_daily", "group_id", "groups"), nullable=True),
        sa.Column("user_id", sa.BigInteger(), _fk("usage_daily", "user_id", "users"), nullable=True),
        sa.Column("page_id", sa.BigInteger(), _fk("usage_daily", "page_id", "pages"), nullable=True),
        sa.Column("value", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_usage_daily_key ON usage_daily "
        "(day, metric, (COALESCE(group_id, 0)), (COALESCE(user_id, 0)), (COALESCE(page_id, 0)))"
    )
    op.create_index("ix_usage_daily_group_day", "usage_daily", ["group_id", "day"])
    op.create_index("ix_usage_daily_user_day", "usage_daily", ["user_id", "day"])
    op.create_index("ix_usage_daily_page_day", "usage_daily", ["page_id", "day"])

    op.create_table(
        "usage_hourly",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metric", sa.String(20), nullable=False),
        sa.Column("group_id", sa.BigInteger(), _fk("usage_hourly", "group_id", "groups"), nullable=True),
        sa.Column("value", sa.BigInteger(), nullable=False, server_default="0"),
    )
    op.execute(
        "CREATE UNIQUE INDEX uq_usage_hourly_key ON usage_hourly "
        "(hour, metric, (COALESCE(group_id, 0)))"
    )

    op.create_table(
        "usage_alerts",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("scope", sa.String(8), nullable=False),
        sa.Column("ref", sa.BigInteger(), nullable=False),
        sa.Column("level", sa.String(8), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("scope IN ('user','group')", name=op.f("ck_usage_alerts_scope")),
        sa.CheckConstraint("level IN ('near','hit')", name=op.f("ck_usage_alerts_level")),
        sa.UniqueConstraint("month", "scope", "ref", "level", name=op.f("uq_usage_alerts_month")),
    )

    # Alte Aufrufe als Tagessummen übernehmen (Ortszeit wie die App).
    op.execute(sa.text(BACKFILL).bindparams(tz=_timezone("Europe/Berlin")))


def _timezone(default: str) -> str:
    import os

    return (os.environ.get("APP_TIMEZONE") or default).strip() or default


def downgrade() -> None:
    op.drop_table("usage_alerts")
    op.execute("DROP INDEX IF EXISTS uq_usage_hourly_key")
    op.drop_table("usage_hourly")
    op.execute("DROP INDEX IF EXISTS uq_usage_daily_key")
    op.drop_index("ix_usage_daily_page_day", table_name="usage_daily")
    op.drop_index("ix_usage_daily_user_day", table_name="usage_daily")
    op.drop_index("ix_usage_daily_group_day", table_name="usage_daily")
    op.drop_table("usage_daily")
