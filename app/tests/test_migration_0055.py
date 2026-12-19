"""Migration 0055: Auftragsart ``plan`` für den Zeitplan.

Die Test-DB steht schon auf ``head``; geprüft wird, dass Downgrade und
Upgrade sauber hin- und zurückgehen und ``plan`` danach wieder erlaubt ist.
"""
from __future__ import annotations

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db import engine

_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0055_auto_update_plan.py"
_spec = importlib.util.spec_from_file_location("mig_0055", _PATH)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)  # type: ignore[union-attr]

NOW = datetime(2026, 11, 6, 12, 0, tzinfo=timezone.utc)


def _run(step: str) -> None:
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mig, step)()


def _insert(conn, rid: str, kind: str, status: str = "scheduled") -> None:
    conn.execute(
        text(
            "INSERT INTO app_updates (uuid, request_id, kind, target_version, status, "
            "requested_at, updated_at) VALUES (gen_random_uuid(), :rid, :kind, 'v0.6.1', "
            ":status, :now, :now)"
        ),
        {"rid": rid, "kind": kind, "status": status, "now": NOW},
    )


def test_down_and_up_again(db):
    with engine.begin() as conn:
        _insert(conn, "plan-1", "plan")
    _run("downgrade")
    with engine.begin() as conn:
        kinds = [r[0] for r in conn.execute(text("SELECT kind FROM app_updates"))]
        assert kinds == ["manual"]
        with pytest.raises(IntegrityError):
            with conn.begin_nested():
                _insert(conn, "plan-2", "plan", "succeeded")
    _run("upgrade")
    with engine.begin() as conn:
        _insert(conn, "plan-3", "plan", "succeeded")
        # Ein offener manual- und ein offener plan-Auftrag gleichzeitig: nein.
        with pytest.raises(IntegrityError):
            with conn.begin_nested():
                _insert(conn, "plan-4", "plan")
        # Aufträge des Hosts (auto) zählen nicht mit.
        _insert(conn, "auto-1", "auto", "running")
        conn.execute(text("DELETE FROM app_updates"))
