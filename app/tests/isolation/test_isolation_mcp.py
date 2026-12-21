"""Isolation, Ebene B: MCP-Werkzeuge und OAuth (Bereich 9).

Jedes Werkzeug aus ``services/mcp_tools.TOOLS`` wird von Konten aus B und
ohne Gruppe aufgerufen — mit API-Token und mit einem über OAuth geholten
Zugriffstoken (gemeinsamer, instanzweiter OAuth-Client). Wo das Werkzeug eine
Seite oder einen Ordner nimmt, steht die ID aus A darin. Erwartet: Fehler,
kein Marker, Daten von A unverändert. Gegenprobe: Die Besitzerin bekommt
mit demselben Aufruf ihre Daten.
"""
from __future__ import annotations

import pytest

from app.services import mcp_tools
from app.tests.isolation.conftest import MARK, _token, diff, leak_scan, snapshot
from app.tests.test_mcp_oauth import CALLBACK, RESOURCE, _consent, _pkce, _register
from app.tests.test_mcp_oauth import _token as _oauth_token

URL = "/api/v1/mcp"
HEADERS = {"MCP-Protocol-Version": "2025-11-25", "Accept": "application/json, text/event-stream"}
# Nimmt eine ID nur als Filter: eine leere Liste ist richtig, solange kein Marker kommt.
FILTER_TOOLS = {"list_pages"}


def _args(tool, w) -> dict:
    """Pflichtfelder und alle ID-Felder; IDs aus A."""
    props = tool.input_schema.get("properties", {})
    required = set(tool.input_schema.get("required", []))
    ids = {"page_id": w.a["page"], "folder_id": w.a["folder"], "parent_id": w.a["folder"],
           # Mein Wissen: Eintrags-ID (ADR 0015)
           "id": w.a["knowledge"]}
    fill = {
        "html": "<p>gekapert</p>", "title": "Gekapert", "name": "Gekapert", "version": 1,
        "replacements": [{"old": "Geheim", "new": "Gekapert"}], "expected_versions": 0,
        "kind": "topic", "key": "gekapert", "expected_version": 1,
    }
    out = {k: v for k, v in ids.items() if k in props}
    for key in required - set(out):
        assert key in fill, f"{tool.name}: kein Wert für {key}"
        out[key] = fill[key]
    return out


def _takes_ids(tool) -> bool:
    return bool({"page_id", "folder_id", "parent_id", "id"} & set(tool.input_schema.get("properties", {})))


def _call(c, bearer: str, name: str, args: dict):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    return c.post(URL, json=body, headers={**HEADERS, "Authorization": f"Bearer {bearer}"})


def _oauth_access(w, browser_key: str, anon, client_id: str) -> str:
    verifier, challenge = _pkce()
    params = _consent(w.sessions[browser_key], client_id, challenge)
    r = _oauth_token(anon, grant_type="authorization_code", code=params["code"], code_verifier=verifier,
                     client_id=client_id, redirect_uri=CALLBACK, resource=RESOURCE)
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture
def mcp_world(two_tenants, open_client):
    """Bearer je Angreifer: API-Token und OAuth über einen gemeinsamen Client."""
    w = two_tenants
    anon = open_client()
    client_id = _register(anon)["client_id"]
    bearers = {}
    for key in ("teacher_b1", "admin_b", "teacher_nogroup", "admin_nogroup"):
        bearers[f"{key}_token"] = _token(w.sessions[key])
        bearers[f"{key}_oauth"] = _oauth_access(w, key, anon, client_id)
    owner = {
        "token": _token(w.sessions["teacher_a1"]),
        "oauth": _oauth_access(w, "teacher_a1", anon, client_id),
    }
    return w, anon, bearers, owner


def test_every_tool_is_covered():
    """Ein neues Werkzeug ohne ID-Feld wird hier nur auf den Marker geprüft;
    das ist Absicht, aber bewusst: die Liste nennt sie."""
    without_ids = sorted(t.name for t in mcp_tools.TOOLS if not _takes_ids(t))
    assert without_ids == sorted([
        "get_regeln", "list_folders", "purge_old_versions", "versions_overview",
        # Nimmt eine Auftragsnummer (UUID), keine Seiten-ID; fremde Aufträge
        # prüft test_video_link_jobs.py.
        "video_job_status",
        # Mein Wissen: nur eigene Einträge, legt höchstens einen eigenen an.
        "list_knowledge", "save_knowledge",
    ]), without_ids


@pytest.mark.parametrize("tool_name", sorted(t.name for t in mcp_tools.TOOLS))
def test_tools_with_ids_of_a(tool_name, mcp_world):
    w, anon, bearers, owner = mcp_world
    tool = mcp_tools.TOOLS_BY_NAME[tool_name]
    args = _args(tool, w)
    before = snapshot()
    problems = []
    for name, bearer in bearers.items():
        r = _call(anon, bearer, tool_name, args)
        if leak_scan(r):
            problems.append(f"{name}: Marker in der Antwort")
            continue
        if not _takes_ids(tool) or tool_name in FILTER_TOOLS:
            continue
        result = r.json().get("result") if r.status_code == 200 else None
        if result is not None and result.get("isError") is False:
            problems.append(f"{name}: Werkzeug lief mit IDs aus A: {str(result)[:200]}")
    changes = [c for c in diff(before, snapshot()) if not c.endswith(": neu")]
    assert not problems, problems
    assert not changes, changes


@pytest.mark.parametrize("kind", ["token", "oauth"])
def test_owner_reaches_own_page(kind, mcp_world):
    """Gegenprobe: Mit dem Bearer der Besitzerin kommt der Marker zurück."""
    w, anon, _, owner = mcp_world
    r = _call(anon, owner[kind], "get_html", {"page_id": w.a["page"]})
    assert r.status_code == 200 and r.json()["result"]["isError"] is False, r.text
    assert MARK in r.text
    r = _call(anon, owner[kind], "list_pages", {})
    assert MARK in r.text


def test_oauth_grant_of_a_is_invisible_and_irrevocable_for_b(mcp_world, db):
    """Bereich 9: „Verbundene Apps“ von A tauchen bei B nicht auf; B kann sie nicht trennen."""
    from sqlalchemy import select

    from app.models import ApiToken

    w, anon, _, owner = mcp_world
    grant = db.execute(
        select(ApiToken.id).where(
            ApiToken.user_id == w.users["teacher_a1"].id, ApiToken.oauth_client_id.is_not(None)
        )
    ).scalar_one()
    for name in ("lehrkraft_b", "admin_b", "lehrkraft_ohne_gruppe", "admin_ohne_gruppe"):
        c = w.attackers[name]
        listed = c.get("/api/v1/oauth/connections").json()["data"]
        assert grant not in {g["id"] for g in listed}, name
        r = c.post(f"/api/v1/oauth/connections/{grant}/revoke")
        assert r.status_code == 404, (name, r.status_code, r.text)
    r = _call(anon, owner["oauth"], "get_html", {"page_id": w.a["page"]})
    assert r.json()["result"]["isError"] is False, "Grant von A wurde getrennt"
