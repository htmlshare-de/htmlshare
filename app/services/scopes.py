"""Weiterleitung auf den Rechte-Katalog ``services/permissions``.

Scope-Schlüssel ``<resource>:<action>`` sind die Einträge der Gruppe ``api``
im Katalog; ``admin_only`` heißt dort ``min_role != "teacher"``.
"""
from __future__ import annotations

from . import permissions as _p

WILDCARD = _p.WILDCARD

# Lesesicht wie früher: Schlüssel -> {label, admin_only}.
SCOPES: dict[str, dict] = {
    k: {"label": _p.CATALOG[k].label, "admin_only": _p.CATALOG[k].min_role != "teacher"}
    for k in sorted(_p.api_scope_keys())
}


def all_scope_keys() -> set[str]:
    return _p.api_scope_keys()


def admin_only_scopes() -> set[str]:
    return {k for k in _p.api_scope_keys() if _p.CATALOG[k].min_role != "teacher"}


def is_known(scope: str) -> bool:
    return scope in _p.api_scope_keys()


def label_of(scope: str) -> str:
    return _p.label_of(scope)
