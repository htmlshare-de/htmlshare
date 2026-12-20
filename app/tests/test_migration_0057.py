"""Migration 0057, Datenteil: ``ui.youtube`` in gespeicherte Listen des Standardmodus.

Wie bei 0051 läuft nur der Datenteil direkt gegen die Test-DB (Schema steht
schon auf ``head``); das Schema prüft der Migrations-Rundlauf der Suite.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from sqlalchemy import text

from app.db import engine
from app.services import settings as settings_repo

_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0057_youtube.py"
_spec = importlib.util.spec_from_file_location("mig_0057", _PATH)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)  # type: ignore[union-attr]


def _run(step: str) -> None:
    with engine.begin() as conn:
        MigrationContext.configure(conn)
        getattr(mig, step)(conn)


def _items(db):
    db.expire_all()
    return settings_repo.get_scalar(db, "ui_standard_items", None)


def _marker(db):
    db.expire_all()
    return settings_repo.get_scalar(db, "ui_youtube_standard_added", None)


def test_saved_list_gets_ui_youtube_and_downgrade_removes_it(db):
    settings_repo.set_value(db, "ui_standard_items", ["ui.folders", "ui.mcp"])
    db.commit()
    _run("_add_standard_item")
    assert _items(db) == ["ui.folders", "ui.mcp", "ui.youtube"]
    assert _marker(db) is True
    _run("_add_standard_item")  # zweimal schadet nicht
    assert _items(db) == ["ui.folders", "ui.mcp", "ui.youtube"]
    _run("_remove_standard_item")
    assert _items(db) == ["ui.folders", "ui.mcp"]
    assert _marker(db) is None


def test_list_with_ui_youtube_stays(db):
    settings_repo.set_value(db, "ui_standard_items", ["ui.youtube", "ui.folders"])
    db.commit()
    _run("_add_standard_item")
    assert _marker(db) is None
    _run("_remove_standard_item")
    assert _items(db) == ["ui.youtube", "ui.folders"]


def test_without_saved_list_nothing_is_written(db):
    _run("_add_standard_item")
    with engine.connect() as conn:
        keys = {r[0] for r in conn.execute(text("SELECT key FROM app_settings"))}
    assert "ui_standard_items" not in keys and "ui_youtube_standard_added" not in keys
