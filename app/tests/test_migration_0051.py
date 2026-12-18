"""Migration 0051: ``ui.mcp`` in gespeicherte Listen des Standardmodus.

Die Migration läuft
hier direkt gegen die Test-DB (Schema steht schon auf ``head``); geprüft wird
nur ihr Datenteil.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.db import engine
from app.services import settings as settings_repo

_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0051_ui_mcp_standard.py"
_spec = importlib.util.spec_from_file_location("mig_0051", _PATH)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)  # type: ignore[union-attr]


def _run(step: str) -> None:
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mig, step)()


def _items(db):
    db.expire_all()
    return settings_repo.get_scalar(db, "ui_standard_items", None)


def _marker(db):
    db.expire_all()
    return settings_repo.get_scalar(db, "ui_mcp_standard_added", None)


def test_saved_list_gets_ui_mcp_and_downgrade_removes_it(db):
    settings_repo.set_value(db, "ui_standard_items", ["ui.folders", "ui.tags"])
    db.commit()
    _run("upgrade")
    assert _items(db) == ["ui.folders", "ui.tags", "ui.mcp"]
    assert _marker(db) is True
    _run("upgrade")  # zweimal schadet nicht
    assert _items(db) == ["ui.folders", "ui.tags", "ui.mcp"]
    _run("downgrade")
    assert _items(db) == ["ui.folders", "ui.tags"]
    assert _marker(db) is None


def test_list_with_ui_mcp_stays_and_downgrade_keeps_it(db):
    settings_repo.set_value(db, "ui_standard_items", ["ui.mcp", "ui.folders"])
    db.commit()
    _run("upgrade")
    assert _items(db) == ["ui.mcp", "ui.folders"]
    assert _marker(db) is None
    _run("downgrade")
    assert _items(db) == ["ui.mcp", "ui.folders"]


def test_without_saved_list_nothing_is_written(db):
    _run("upgrade")
    with engine.connect() as conn:
        keys = {r[0] for r in conn.execute(text("SELECT key FROM app_settings"))}
    assert "ui_standard_items" not in keys
    assert "ui_mcp_standard_added" not in keys
