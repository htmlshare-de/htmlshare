"""Migration 0053: Linksammlung bleibt auf bestehenden Instanzen an.

Die Migration läuft hier direkt gegen die Test-DB (Schema steht schon auf
``head``); geprüft wird nur ihr Datenteil.
"""
from __future__ import annotations

import importlib.util
import io
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import text

from app.db import engine
from app.services import settings as settings_repo

_PATH = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0053_linksammlung_vorgabe.py"
_spec = importlib.util.spec_from_file_location("mig_0053", _PATH)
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


def _links(db):
    db.expire_all()
    return settings_repo.get_scalar(db, "links_enabled", None)


def test_code_default_is_off():
    assert settings_repo.DEFAULTS["links_enabled"] is False


def test_fresh_instance_has_links_off(db):
    from app.services import links as links_service
    assert links_service.is_enabled(db) is False


def test_instance_with_account_keeps_links_on(db, completed_setup):
    assert "links_enabled" not in _stored_keys()
    _run("upgrade")
    assert _links(db) is True
    _run("upgrade")  # zweimal schadet nicht
    assert _links(db) is True
    _run("downgrade")  # tut nichts
    assert _links(db) is True


def test_fresh_database_gets_nothing(db):
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM users")).scalar() == 0
    _run("upgrade")
    assert "links_enabled" not in _stored_keys()
    assert _links(db) is False


def test_stored_off_stays_off(db, completed_setup):
    """Wer die Linksammlung bewusst ausgeschaltet hat, bekommt sie nicht zurück."""
    settings_repo.set_value(db, "links_enabled", False)
    db.commit()
    _run("upgrade")
    assert _links(db) is False


def test_share_addresses_unchanged(make_teacher, db):
    """Freigabe-Adressen /p/ und /f/ hängen nicht an der Linksammlung."""
    anne, _ = make_teacher()
    r = anne.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Hi</h1>"), "text/html")},
        data={"title": "Quiz", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    page_id = r.json()["data"]["id"]
    before = anne.get(f"/api/v1/pages/{page_id}/shares").json()["data"]
    assert before
    _run("upgrade")
    after = anne.get(f"/api/v1/pages/{page_id}/shares").json()["data"]
    assert [(s["slug"], s["custom_slug"]) for s in after] == [
        (s["slug"], s["custom_slug"]) for s in before
    ]
