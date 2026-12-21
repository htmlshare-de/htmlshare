"""Wissensspeicher „Mein Wissen“ (ADR 0014).

Jede Lehrkraft legt hier Wissen über den Bau ihrer Seiten ab, damit jede per
MCP verbundene KI es lesen und ergänzen kann, nicht nur der Anbieter, bei
dem es entstanden ist. Drei Arten von Einträgen:

- ``rule``: Hausregel, gilt für jede Seite. Von einer KI geschrieben, ist sie
  immer erst ein Vorschlag, den die Lehrkraft im Browser bestätigt.
- ``topic``: Wissen zu einer Seitenart (Quiz, Vokabelabfrage …), wird nur
  beim passenden Thema geladen.
- ``template``: Vorlage; der Inhalt ist eine Seite mit ``is_template``.

Derselbe Schlüssel bündelt Wissen und Vorlage zu einem Thema.

Wirksam ist der Speicher nur, wenn Instanz bzw. Gruppe (``knowledge_enabled``,
über ``group_settings`` schon gruppenbezogen gelesen), Recht
``feature.knowledge`` und der Schalter des Kontos an sind. REST, MCP und Web
benutzen nur diese Schicht; sie committet nicht.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..exceptions import ValidationError
from . import settings as settings_repo

KINDS = ("rule", "topic", "template")

# Grenzen der Einstellungen: (kleinster, größter, Vorgabe).
LIMITS: dict[str, tuple[int, int, int]] = {
    "knowledge_max_entries": (10, 5000, 500),
    "knowledge_max_kb": (1, 256, 32),
    "knowledge_max_versions": (5, 200, 20),
}


def _limit(db: Session, key: str) -> int:
    low, high, default = LIMITS[key]
    try:
        value = int(settings_repo.get_scalar(db, key, default))
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def setting_on(db: Session) -> bool:
    """Schalter ``knowledge_enabled`` (Instanz, je Gruppe abweichend; Vorgabe aus)."""
    return bool(settings_repo.get_scalar(db, "knowledge_enabled", False))


def max_entries(db: Session) -> int:
    return _limit(db, "knowledge_max_entries")


def max_body_bytes(db: Session) -> int:
    return _limit(db, "knowledge_max_kb") * 1024


def max_versions(db: Session) -> int:
    return _limit(db, "knowledge_max_versions")


def check_setting(field: str, value: object) -> int:
    """Prüft eine Grenze aus den Admin-Einstellungen."""
    low, high, _ = LIMITS[field]
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        number = low - 1
    if not (low <= number <= high):
        raise ValidationError(f"Der Wert muss zwischen {low} und {high} liegen.", field=field)
    return number
