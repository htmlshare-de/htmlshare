"""Isolation, Ebene B: Listen und Seiten ohne ID verraten nichts aus A.

Jede
``GET``-Route ohne Pfad-Parameter wird von jedem Angreifer abgerufen; in der
Antwort darf der Marker von A nicht stehen. Admin-Listen zusätzlich mit
``?group=<A>`` und ``?group=all`` → 403 ``GROUP_FORBIDDEN``.

Gegenprobe: Besitzerin, Admin A und Superadmin sehen den Marker.
"""
from __future__ import annotations

import pytest

from app.tests.isolation.conftest import MARK, leak_scan
from app.tests.test_isolation_inventory import _route_keys

# Ohne Abruf: offene Datenströme oder Antworten, die nie Kontodaten tragen.
SKIP = {
    "GET /api/v1/mcp": "SSE-Strom",
    "GET /docs": "statisch", "GET /redoc": "statisch", "GET /docs/oauth2-redirect": "statisch",
    "GET /openapi.json": "statisch",
}

LIST_ROUTES = sorted(
    k for k in _route_keys()
    if k.startswith("GET ") and "{" not in k and k not in SKIP
)
def _group_param_routes() -> list[str]:
    """Admin-Listen, die eine Gruppe wählen lassen (Query-Parameter ``group``)."""
    from app.main import app

    out = []
    for path, ops in app.openapi()["paths"].items():
        op = ops.get("get")
        if op and any(p["in"] == "query" and p["name"] == "group" for p in op.get("parameters", [])):
            out.append(f"GET {path}")
    return sorted(out)


ADMIN_LISTS = _group_param_routes()


def test_lists_of_attackers_hold_no_marker(two_tenants):
    w = two_tenants
    leaks = []
    for key in LIST_ROUTES:
        url = key.split(" ", 1)[1]
        for name, c in w.attackers.items():
            r = c.get(url, follow_redirects=False)
            if leak_scan(r):
                leaks.append(f"{name} {url} ({r.status_code})")
    assert not leaks, leaks


@pytest.mark.parametrize("query", ["group={a}", "group=all"])
def test_admin_lists_refuse_other_groups(two_tenants, query):
    """Fragt ein gebundenes Konto eine andere Gruppe an: 403, kein Marker."""
    w = two_tenants
    q = query.format(a=w.groups["a"])
    assert len(ADMIN_LISTS) >= 6, ADMIN_LISTS
    problems = []
    for key in ADMIN_LISTS:
        url = key.split(" ", 1)[1]
        for name in ("admin_b", "admin_b_token", "admin_ohne_gruppe"):
            r = w.attackers[name].get(f"{url}?{q}", follow_redirects=False)
            if leak_scan(r):
                problems.append(f"{name} {url}?{q}: Marker ({r.status_code})")
            if r.status_code != 403:
                problems.append(f"{name} {url}?{q}: {r.status_code} statt 403")
    assert not problems, problems
    # Gegenprobe: Der Superadmin darf wählen.
    for key in ADMIN_LISTS:
        url = key.split(" ", 1)[1]
        assert w.sessions["root"].get(f"{url}?{q}").status_code == 200, url


def test_counterproof_owner_admin_and_superadmin_see_the_marker(two_tenants):
    w = two_tenants
    checks = [
        ("teacher_a1", "/api/v1/pages"),
        ("teacher_a1", "/api/v1/links"),
        ("teacher_a2", "/api/v1/transfers/inbox"),
        ("teacher_a2", "/api/v1/users/directory"),
        ("admin_a", "/api/v1/admin/users"),
        ("admin_a", "/admin/users"),
        ("admin_a", "/api/v1/admin/signup-invites"),
        ("admin_a", "/api/v1/admin/reports"),
        ("root", f"/api/v1/admin/users?group={w.groups['a']}"),
        ("root", "/api/v1/admin/users?group=all"),
    ]
    missing = []
    for actor, url in checks:
        r = w.sessions[actor].get(url)
        if r.status_code != 200 or MARK not in r.text:
            missing.append(f"{actor} {url}: {r.status_code}")
    assert not missing, missing
