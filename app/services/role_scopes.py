"""Weiterleitung auf ``services/permissions`` (ADR 0009).

Früher Rollen-Scope-Matrix nur für API-Scopes; seit Migration 0032 trägt die
Tabelle ``role_scopes`` alle Rechte. Neue Aufrufer importieren
``services.permissions`` direkt.
"""
from __future__ import annotations

from .permissions import (  # noqa: F401
    invalidate_cache,
    load_for_role,
    seed_initial,
    sync_code_to_db,
)
