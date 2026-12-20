"""Protokolle als JSON oder Text (``LOG_FORMAT``).

Eine Zeile JSON je Eintrag mit ``ts`` (UTC, ISO 8601), ``level``, ``logger``,
``msg`` und bei Ausnahmen ``exc``. Nur Standardbibliothek. Die Logger von
Uvicorn laufen über denselben Handler, damit auch die Zugriffszeilen im
gleichen Format stehen. Neue Felder mit Personenbezug kommen nicht dazu.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone

TEXT_FORMAT = "%(levelname)s:%(name)s:%(message)s"
UVICORN_LOGGERS = ("uvicorn", "uvicorn.error", "uvicorn.access")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        elif record.exc_text:
            entry["exc"] = record.exc_text
        return json.dumps(entry, ensure_ascii=False)


def configure(level: str = "INFO", fmt: str = "text") -> None:
    """Root-Handler setzen; Uvicorn-Logger reichen an ihn weiter."""
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter() if fmt == "json" else logging.Formatter(TEXT_FORMAT))
    root = logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
    root.addHandler(handler)
    root.setLevel(level)
    if fmt == "json":
        for name in UVICORN_LOGGERS:
            log = logging.getLogger(name)
            for old in list(log.handlers):
                log.removeHandler(old)
            log.propagate = True
            # ``logging.config.fileConfig`` (z. B. Alembic im selben Prozess)
            # schaltet bestehende Logger ab; dann gingen Zugriffszeilen still verloren.
            log.disabled = False
