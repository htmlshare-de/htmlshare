"""Ersatzadressen für den MCP-Endpunkt (middleware.McpAliasMiddleware, ADR 0012).

Wer als Konnektor-URL die Domain, ``/mcp``, ``/dashboard`` oder
``/einstellungen`` einträgt, landet trotzdem beim MCP-Endpunkt — aber nur mit
JSON-POST auf dem Share-Host. Alles andere bleibt wie vorher.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog
from app.routers import mcp as mcp_router

HOST = "share.example.org"
ALIASES = ["/", "/mcp", "/dashboard", "/einstellungen"]
PRM = f"https://{HOST}/.well-known/oauth-protected-resource/api/v1/mcp"
LEGACY = "2025-11-25"


def _settings(client, **values) -> None:
    r = client.put("/api/v1/admin/settings", json=values)
    assert r.status_code == 204, r.text


def _token(client) -> str:
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "ki", "scopes": ["pages:read", "pages:write", "pages:upload"],
              "expires_in_days": 30},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["token"]


def _rpc(c, path, method, *, token=None, msg_id=1, params=None):
    body = {"jsonrpc": "2.0", "id": msg_id, "method": method}
    if params is not None:
        body["params"] = params
    headers = {"MCP-Protocol-Version": LEGACY, "Accept": "application/json, text/event-stream"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return c.post(path, json=body, headers=headers)


@pytest.fixture
def mcp_on(client, completed_setup):
    _settings(client, mcp_enabled=True)
    mcp_router._ALIAS_LOGGED.clear()
    return client


@pytest.fixture
def anon():
    from app.main import app

    with TestClient(app, base_url=f"http://{HOST}") as c:
        yield c


# --- Ersatzadressen wirken wie /api/v1/mcp --------------------------------------


@pytest.mark.parametrize("alias", ALIASES)
def test_alias_without_token_is_401_with_challenge(mcp_on, anon, alias):
    r = _rpc(anon, alias, "ping")
    assert r.status_code == 401, r.text
    assert r.json()["error"]["code"] == "AUTH_REQUIRED"
    assert f'resource_metadata="{PRM}"' in r.headers["WWW-Authenticate"]


@pytest.mark.parametrize("alias", ALIASES + ["/mcp/", "/dashboard/"])
def test_alias_with_token_works(mcp_on, anon, alias):
    token = _token(mcp_on)
    r = _rpc(anon, alias, "ping", token=token)
    assert r.status_code == 200, r.text
    assert r.json() == {"jsonrpc": "2.0", "id": 1, "result": {}}
    r = _rpc(anon, alias, "tools/list", token=token)
    assert r.status_code == 200, r.text
    assert any(t["name"] == "list_pages" for t in r.json()["result"]["tools"])


def test_alias_names_the_right_address_only_there(mcp_on, anon):
    token = _token(mcp_on)
    params = {"protocolVersion": LEGACY, "capabilities": {},
              "clientInfo": {"name": "pytest", "version": "1"}}
    hint = f"Die richtige Adresse ist https://{HOST}/api/v1/mcp."
    via_alias = _rpc(anon, "/dashboard", "initialize", token=token, params=params).json()
    assert hint in via_alias["result"]["instructions"]
    direct = _rpc(anon, "/api/v1/mcp", "initialize", token=token, params=params).json()
    assert hint not in direct["result"]["instructions"]


def test_alias_use_is_logged_once_per_token_and_day(mcp_on, anon, db):
    token = _token(mcp_on)
    for _ in range(3):
        assert _rpc(anon, "/dashboard", "ping", token=token).status_code == 200
    assert _rpc(anon, "/api/v1/mcp", "ping", token=token).status_code == 200
    rows = db.scalars(select(AuditLog).where(AuditLog.action == "mcp.alias_used")).all()
    assert len(rows) == 1
    assert rows[0].payload["alias"] == "/dashboard"
    assert rows[0].payload["via"] == "mcp"


def test_alias_keeps_all_checks(mcp_on, anon):
    token = _token(mcp_on)
    # Fremde Herkunft wie beim Endpunkt selbst
    r = anon.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                  headers={"Authorization": f"Bearer {token}", "Origin": "https://evil.example"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "ORIGIN_FORBIDDEN"
    # Browser-Sitzung statt Token bleibt abgewiesen
    r = mcp_on.post("/dashboard", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "BEARER_REQUIRED"
    # MCP aus: Ersatzadresse ist so zu wie der Endpunkt
    _settings(mcp_on, mcp_enabled=False)
    assert _rpc(anon, "/mcp", "ping", token=token).status_code == _rpc(
        anon, "/api/v1/mcp", "ping", token=token).status_code


# --- Alles andere bleibt, wie es war ----------------------------------------------


def test_get_requests_are_unchanged(mcp_on, anon):
    r = anon.get("/dashboard", follow_redirects=False)
    assert r.status_code in (302, 303, 307), r.status_code  # zur Anmeldung
    assert mcp_on.get("/dashboard").status_code == 200
    assert mcp_on.get("/einstellungen").status_code == 200
    assert anon.get("/mcp").status_code == 404


@pytest.mark.parametrize("alias", ALIASES)
def test_non_json_post_is_unchanged(mcp_on, anon, alias):
    # Formular ohne CSRF-Kopf: wie bisher von der CSRF-Prüfung abgewiesen
    r = anon.post(alias, data={"jsonrpc": "2.0"})
    assert r.status_code == 403
    assert "WWW-Authenticate" not in r.headers
    # JSON mit anderem Medientyp zählt nicht
    r = anon.post(alias, content=b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
                  headers={"Content-Type": "text/plain"})
    assert r.status_code == 403
    assert "WWW-Authenticate" not in r.headers


def test_other_paths_and_pages_host_are_untouched(mcp_on, pages_client):
    token = _token(mcp_on)
    from app.main import app

    with TestClient(app, base_url=f"http://{HOST}") as anon:
        for path in ("/p/abc", "/f/abc", "/hilfe", "/api/v1/mcpx"):
            r = _rpc(anon, path, "ping", token=token)
            assert r.status_code != 200 or "jsonrpc" not in r.text, path
    # Pages-Host: keine Ersatzadresse
    r = _rpc(pages_client, "/mcp", "ping", token=token)
    assert r.status_code == 404
    r = _rpc(pages_client, "/", "ping", token=token)
    assert r.status_code == 404


def test_content_type_with_charset_counts(mcp_on, anon):
    token = _token(mcp_on)
    r = anon.post("/", content=b'{"jsonrpc":"2.0","id":7,"method":"ping"}', headers={
        "Content-Type": "application/json; charset=utf-8",
        "Authorization": f"Bearer {token}",
        "MCP-Protocol-Version": LEGACY,
    })
    assert r.status_code == 200, r.text
    assert r.json()["id"] == 7
