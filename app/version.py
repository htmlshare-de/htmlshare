"""App-Version und Build-Stand.

``APP_VERSION`` kommt aus dem Build-Argument gleichen Namens: ``scripts/deploy.sh``
setzt es aus dem Git-Tag (``v0.6.1`` → ``0.6.1``). Ohne Tag gilt
``DEV_VERSION``, die nächste geplante Version mit ``-dev``.
``GIT_COMMIT`` setzt der Build ebenso; ohne Build-Argument steht dort ``unknown``.

Die Sicherung je Konto schreibt beides ins Manifest, entscheidet aber über
die Format-Version, nicht über diese Werte.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

DEV_VERSION = "0.43.1-dev"


def _app_version() -> str:
    value = (os.environ.get("APP_VERSION") or "").strip()
    if value.startswith("v"):
        value = value[1:]
    return value or DEV_VERSION


APP_VERSION = _app_version()


def git_commit() -> str:
    """Kurzer Commit-Hash des laufenden Images oder ``unknown``."""
    value = (os.environ.get("GIT_COMMIT") or "").strip()
    return value[:12] if value else "unknown"


def alembic_revision(db: Session) -> str | None:
    """Aktuelle Migrations-Revision aus der Datenbank."""
    try:
        return db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:  # noqa: BLE001 — Tabelle fehlt nur vor der ersten Migration
        db.rollback()
        return None


@lru_cache(maxsize=1)
def alembic_head() -> str | None:
    """Kopf der Migrationen im Image (``app/alembic``), einmal gelesen."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parent / "alembic"))
    return ScriptDirectory.from_config(cfg).get_current_head()


def info(db: Session | None = None) -> dict:
    out = {"version": APP_VERSION, "commit": git_commit()}
    if db is not None:
        out["alembic_revision"] = alembic_revision(db)
    return out
