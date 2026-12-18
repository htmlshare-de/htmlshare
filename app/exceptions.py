"""Eigene Exception-Klasse, die das Fehler-Envelope erzeugt."""
from __future__ import annotations

from fastapi import HTTPException


class AppError(HTTPException):
    """HTTP-Exception mit stabilem ``code`` und laienverständlicher ``message``.

    Wird vom globalen Exception-Handler in ``app/main.py`` in das 
    Format ``{"error": {"code", "message", "field"}}`` übersetzt.
    """

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        field: str | None = None,
    ) -> None:
        super().__init__(
            status_code=status_code,
            detail={"code": code, "message": message, "field": field},
        )


# Konkrete, oft gebrauchte Fehler — kanonische Codes für UI / Tests
class Unauthorized(AppError):
    def __init__(self, message: str = "Bitte anmelden, um fortzufahren.") -> None:
        super().__init__(401, "AUTH_REQUIRED", message)


class Forbidden(AppError):
    def __init__(self, message: str = "Keine Berechtigung für diese Aktion.") -> None:
        super().__init__(403, "FORBIDDEN", message)


class NotFound(AppError):
    def __init__(
        self, what: str = "Resource", message: str = "Nicht gefunden."
    ) -> None:
        super().__init__(404, f"{what.upper()}_NOT_FOUND", message)


class Conflict(AppError):
    def __init__(self, code: str, message: str, field: str | None = None) -> None:
        super().__init__(409, code, message, field)


class ValidationError(AppError):
    def __init__(self, message: str, field: str | None = None) -> None:
        super().__init__(422, "FIELD_INVALID", message, field)
