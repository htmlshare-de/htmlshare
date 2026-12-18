"""Migration 0052: alter Feedback-Empfänger bleibt auf bestehenden Instanzen.

Die Migration läuft hier direkt gegen die Test-DB (Schema steht schon auf
``head``); geprüft wird nur ihr Datenteil.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.db import engine
from app.services import settings as settings_repo

_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0052_feedback_empfaenger.py"
_spec = importlib.util.spec_from_file_location("mig_0052", _PATH)
mig = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mig)  # type: ignore[union-attr]


def _run(step: str) -> None:
    with engine.begin() as conn:
        ctx = MigrationContext.configure(conn)
        with Operations.context(ctx):
            getattr(mig, step)()


def _stored_keys() -> set[str]:
    with engine.connect() as conn:
        return {r[0] for r in conn.execute(text("SELECT key FROM app_settings"))}


def _recipient(db):
    db.expire_all()
    return settings_repo.get_scalar(db, "feedback_recipient", None)


def test_code_default_is_empty():
    assert settings_repo.DEFAULTS["feedback_recipient"] == ""


def test_instance_with_account_keeps_old_recipient(db, completed_setup):
    assert "feedback_recipient" not in _stored_keys()
    _run("upgrade")
    assert _recipient(db) == mig.OLD_DEFAULT
    _run("upgrade")  # zweimal schadet nicht
    assert _recipient(db) == mig.OLD_DEFAULT
    _run("downgrade")  # tut nichts
    assert _recipient(db) == mig.OLD_DEFAULT


def test_fresh_database_gets_nothing(db):
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 0
    _run("upgrade")
    assert "feedback_recipient" not in _stored_keys()
    assert _recipient(db) == ""


def test_stored_value_stays(db, completed_setup):
    settings_repo.set_value(db, "feedback_recipient", "schule@example.org")
    db.commit()
    _run("upgrade")
    assert _recipient(db) == "schule@example.org"


def test_stored_empty_value_stays_empty(db, completed_setup):
    """Wer den Empfänger bewusst geleert hat, bekommt ihn nicht zurück."""
    settings_repo.set_value(db, "feedback_recipient", "")
    db.commit()
    _run("upgrade")
    assert _recipient(db) == ""
