"""Skills und Aufräum-Werkzeuge über MCP (ADR 0011, services/mcp_skills.py)."""
from __future__ import annotations

import base64
import hashlib
import re

import pytest
from sqlalchemy import select

from app.models import AuditLog, Folder, Page
from app.services import ki_prompt, mcp_skills, mcp_tools

from .test_mcp import (  # noqa: F401 — Fixtures und Helfer
    LEGACY,
    _call,
    _err,
    _modern,
    _ok,
    _rest_page,
    _rpc,
    _settings,
    _token,
    _versions,
    anon,
    mcp_on,
)

ALL_SCOPES = ("pages:read", "pages:write", "pages:upload", "folders:read", "folders:write")
OLD_TOOLS = ["list_pages", "get_html", "publish_html", "update_html", "patch_html",
             "rollback_page"]
NEW_TOOLS = ["get_regeln", "list_folders", "create_folder", "move_page", "rename_page",
             "trash_page", "versions_overview", "purge_old_versions"]
EXT = "io.modelcontextprotocol/skills"
HTML = b"<!doctype html><html><body><h1>Hallo</h1></body></html>"


@pytest.fixture
def skills_on(mcp_on):
    _settings(mcp_on, mcp_skills_enabled=True)
    return mcp_on


def _b64(value: str) -> str:
    return "=?base64?" + base64.b64encode(value.encode()).decode() + "?="


def _folder(client, token, **arguments) -> dict:
    """``create_folder`` — eigenes ``name``-Argument, deshalb nicht über ``_call``."""
    r = _rpc(client, token, "tools/call", {"name": "create_folder", "arguments": arguments})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _read(client, token, uri, **kw):
    return _modern(client, token, "resources/read", {"uri": uri},
                   headers={"Mcp-Name": uri, **kw.pop("headers", {})}, **kw)


# --- Schalter ---------------------------------------------------------------


def test_switch_off_keeps_everything_as_before(mcp_on):
    assert mcp_on.get("/api/v1/admin/settings").json()["data"]["mcp_skills_enabled"] is False
    token = _token(mcp_on, ALL_SCOPES)
    res = _modern(mcp_on, token, "server/discover").json()["result"]
    assert set(res["capabilities"]) == {"tools"}
    assert "get_regeln" not in res["instructions"]
    tools = _modern(mcp_on, token, "tools/list").json()["result"]["tools"]
    assert [t["name"] for t in tools] == OLD_TOOLS
    for method in ("skills/list", "resources/list"):
        r = _modern(mcp_on, token, method)
        assert r.status_code == 404
        assert r.json()["error"]["code"] == -32601
    # Auch ohne passenden Mcp-Name: unbekannte Methode, kein Kopfzeilen-Fehler.
    r = _modern(mcp_on, token, "resources/read", {"uri": "skill://lernseite-bauen/SKILL.md"})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == -32601
    # Neue Werkzeuge gibt es dann nicht — auch nicht „versteckt“.
    r = _rpc(mcp_on, token, "tools/call", {"name": "trash_page", "arguments": {"page_id": 1}})
    assert r.json()["error"]["code"] == -32602


def test_admin_card_has_switch(skills_on):
    assert 'x-model="form.mcp_skills_enabled"' in skills_on.get("/admin/system").text


# --- Protokoll ---------------------------------------------------------------


def test_discover_declares_extension_and_cache_hints(skills_on):
    token = _token(skills_on)
    res = _modern(skills_on, token, "server/discover").json()["result"]
    assert res["capabilities"]["resources"] == {}
    assert res["capabilities"]["extensions"] == {EXT: {}}
    assert "get_regeln" in res["instructions"]
    assert res["ttlMs"] >= 0 and res["cacheScope"] == "private"

    res = _modern(skills_on, token, "tools/list").json()["result"]
    assert [t["name"] for t in res["tools"]] == OLD_TOOLS + NEW_TOOLS
    assert res["ttlMs"] >= 0 and res["cacheScope"] == "private"
    by_name = {t["name"]: t for t in res["tools"]}
    for name in ("trash_page", "purge_old_versions"):
        assert by_name[name]["annotations"]["destructiveHint"] is True
    for name in ("get_regeln", "list_folders", "versions_overview"):
        assert by_name[name]["annotations"]["readOnlyHint"] is True


def test_legacy_era_gets_tools_but_no_skills(skills_on):
    token = _token(skills_on)
    res = _rpc(skills_on, token, "initialize", {"protocolVersion": LEGACY}).json()["result"]
    assert set(res["capabilities"]) == {"tools"}
    assert "get_regeln" in res["instructions"]
    names = [t["name"] for t in _rpc(skills_on, token, "tools/list").json()["result"]["tools"]]
    assert names == OLD_TOOLS + NEW_TOOLS
    assert _rpc(skills_on, token, "skills/list").json()["error"]["code"] == -32601


def test_skills_list_matches_delivered_bytes(skills_on):
    token = _token(skills_on)
    r = _modern(skills_on, token, "skills/list")
    assert r.status_code == 200, r.text
    res = r.json()["result"]
    assert res["resultType"] == "complete"
    assert res["cacheScope"] == "private" and isinstance(res["ttlMs"], int)
    names = [s["frontmatter"]["name"] for s in res["skills"]]
    assert names == ["lernseite-bauen", "seite-veroeffentlichen", "seite-pruefen",
                     "seite-differenzieren", "seiten-sortieren", "versionen-aufraeumen",
                     "konto-aufraeumen"]
    for skill in res["skills"]:
        name = skill["frontmatter"]["name"]
        # Agent-Skills-Spec: nur a-z, 0-9 und Bindestrich, höchstens 64 Zeichen.
        assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name) and len(name) <= 64
        assert 1 <= len(skill["frontmatter"]["description"]) <= 1024
        assert skill["uri"] == f"skill://{name}/SKILL.md"
        assert [item["uri"] for item in skill["resources"]] == [skill["uri"]]

        read = _read(skills_on, token, skill["uri"])
        assert read.status_code == 200, read.text
        got = read.json()["result"]
        assert got["cacheScope"] == "private"
        (content,) = got["contents"]
        assert content["uri"] == skill["uri"] and content["mimeType"] == "text/markdown"
        raw = content["text"].encode("utf-8")
        item = skill["resources"][0]
        assert item["size"] == len(raw)
        assert item["digest"] == "sha256:" + hashlib.sha256(raw).hexdigest()
        # Frontmatter der Datei = Frontmatter im Verzeichnis (Feld für Feld).
        assert content["text"].startswith(f"---\nname: {name}\ndescription: ")
        head = content["text"].split("\n---\n", 1)[0]
        assert skill["frontmatter"]["description"] in head

        got = _modern(skills_on, token, "skills/get", {"uri": skill["uri"]}).json()["result"]
        assert got["skill"] == skill
        assert got["cacheScope"] == "private"


def test_resources_list_and_errors(skills_on):
    token = _token(skills_on)
    res = _modern(skills_on, token, "resources/list").json()["result"]
    assert len(res["resources"]) == 7
    first = res["resources"][0]
    assert first["uri"] == "skill://lernseite-bauen/SKILL.md"
    assert first["name"] == "lernseite-bauen" and first["mimeType"] == "text/markdown"
    assert first["size"] > 0

    for uri in ("skill://gibt-es-nicht/SKILL.md", "skill://lernseite-bauen/../x",
                "skill://lernseite-bauen", "file:///etc/passwd", 7):
        r = _modern(skills_on, token, "skills/get", {"uri": uri})
        assert r.json()["error"]["code"] == -32602, uri
    r = _read(skills_on, token, "skill://gibt-es-nicht/SKILL.md")
    assert r.json()["error"]["code"] == -32602
    r = _modern(skills_on, token, "skills/list", {"cursor": "x"})
    assert r.json()["error"]["code"] == -32602


def test_resources_read_needs_matching_name_header(skills_on):
    token = _token(skills_on)
    uri = "skill://lernseite-bauen/SKILL.md"
    r = _modern(skills_on, token, "resources/read", {"uri": uri})
    assert r.status_code == 400 and r.json()["error"]["code"] == -32020
    r = _read(skills_on, token, uri, headers={"Mcp-Name": "skill://konto-aufraeumen/SKILL.md"})
    assert r.status_code == 400 and r.json()["error"]["code"] == -32020
    r = _read(skills_on, token, uri, headers={"Mcp-Name": _b64(uri)})
    assert r.status_code == 200, r.text


def test_skill_needs_token_but_no_scope(skills_on, anon):
    token = _token(skills_on, ("pages:upload",))
    assert _modern(skills_on, token, "skills/list").status_code == 200
    assert _ok(_call(skills_on, token, "get_regeln"))["skills"]
    r = anon.post("/api/v1/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "skills/list"})
    assert r.status_code == 401


# --- Inhalt -------------------------------------------------------------------


def test_build_skill_shares_rules_with_context_prompt(skills_on, db):
    spec = mcp_skills.by_name(db, "lernseite-bauen")
    text = mcp_skills.render(db, spec)
    prompt = ki_prompt.render(db)
    start = prompt.index("## 1. Form der Abgabe")
    # Nummer haengt an den eingeschalteten Abschnitten, darum per Muster.
    end = re.search(r"\n## \d+\. Direkt veröffentlichen", prompt).start()
    assert prompt[start:end].strip() in text
    assert "pages.example.org" in text
    assert "Mein Wunsch für die Seite" not in text


def test_responses_skill_only_when_feature_on(skills_on, db):
    token = _token(skills_on)
    assert mcp_skills.by_name(db, "eingaben-speichern") is None
    assert _err(_call(skills_on, token, "get_regeln", skill="eingaben-speichern")) == "NOT_FOUND"
    _settings(skills_on, responses_enabled=True)
    names = [s["frontmatter"]["name"]
             for s in _modern(skills_on, token, "skills/list").json()["result"]["skills"]]
    assert "eingaben-speichern" in names
    result = _call(skills_on, token, "get_regeln", skill="eingaben-speichern")
    assert "HTMLShare.save" in result["content"][0]["text"]


def test_skills_name_only_real_tools(skills_on, db):
    _settings(skills_on, responses_enabled=True)
    known = {t.name for t in mcp_tools.TOOLS}
    for spec in mcp_skills.available(db):
        text = mcp_skills.body(db, spec)
        used = set(re.findall(r"`([a-z]+_[a-z_]+)`", text))
        used -= {"expected_version", "expected_versions", "keep_previous", "is_public",
                 "is_bundle", "share_url", "held_private", "folder_id", "replace_all"}
        assert used <= known, (spec.name, used - known)
        for other in re.findall(r"Skill `([a-z-]+)`", text):
            assert mcp_skills.by_name(db, other) is not None, (spec.name, other)


def test_get_regeln_returns_plain_text(skills_on):
    token = _token(skills_on)
    listing = _ok(_call(skills_on, token, "get_regeln"))["skills"]
    assert listing[0] == {"name": "lernseite-bauen",
                          "description": mcp_skills.SKILLS[0].description}
    result = _call(skills_on, token, "get_regeln", skill="seiten-sortieren")
    assert result["isError"] is False
    assert result["structuredContent"] == {"name": "seiten-sortieren"}
    assert result["content"][0]["text"].startswith("# Seiten in Ordner sortieren")


# --- Ordner und Sortieren ---------------------------------------------------------


def test_folders_create_list_move(skills_on, db):
    token = _token(skills_on, ALL_SCOPES)
    pid, slug = _rest_page(skills_on, HTML)
    assert _ok(_call(skills_on, token, "list_folders")) == {
        "folders": [], "pages_without_folder": 1}

    top = _ok(_folder(skills_on, token, name=" Mathe 7b "))
    assert top["name"] == "Mathe 7b" and top["existed"] is False
    sub = _ok(_folder(skills_on, token, name="Brüche",
                    parent_id=top["folder_id"]))
    # Gleicher Name am selben Ort: kein zweiter Ordner
    again = _ok(_folder(skills_on, token, name="mathe 7B"))
    assert again["folder_id"] == top["folder_id"] and again["existed"] is True
    assert db.query(Folder).count() == 2

    moved = _ok(_call(skills_on, token, "move_page", page_id=pid, folder_id=sub["folder_id"]))
    assert moved == {"page_id": pid, "folder_id": sub["folder_id"]}
    listing = _ok(_call(skills_on, token, "list_folders"))
    assert listing["pages_without_folder"] == 0
    assert [(f["path"], f["page_count"]) for f in listing["folders"]] == [
        ("Mathe 7b", 0), ("Mathe 7b / Brüche", 1)]
    (item,) = _ok(_call(skills_on, token, "list_pages"))["pages"]
    assert item["folder_id"] == sub["folder_id"]
    assert item["is_public"] is True and item["size_bytes"] > 0 and item["created_at"]

    # Die Freigabe-Adresse bleibt gleich (Vorgabe: /p/ ändert sich nie).
    assert item["share_url"].endswith(f"/p/{slug}")
    assert skills_on.get(f"/api/v1/pages/{pid}/shares").json()["data"][0]["slug"] == slug

    assert _ok(_call(skills_on, token, "move_page", page_id=pid, folder_id=None)) == {
        "page_id": pid, "folder_id": None}
    assert _err(_call(skills_on, token, "move_page", page_id=pid)) == "INVALID_ARGUMENT"
    assert _err(_call(skills_on, token, "move_page", page_id=pid, folder_id=99999)) == \
        "FOLDER_INVALID"
    assert _err(_folder(skills_on, token, name="x", parent_id=99999)) == \
        "FOLDER_NOT_FOUND"

    db.expire_all()
    actions = [a.action for a in db.execute(
        select(AuditLog).where(AuditLog.action.in_(["folder.create", "page.updated"]))
    ).scalars().all()]
    assert actions.count("folder.create") == 2 and actions.count("page.updated") == 2
    row = db.execute(select(AuditLog).where(AuditLog.action == "folder.create")).scalars().first()
    assert row.payload["via"] == "mcp" and row.payload["tool"] == "create_folder"


def test_folder_tools_need_folder_scopes(skills_on):
    token = _token(skills_on)  # nur pages:*
    assert _err(_call(skills_on, token, "list_folders")) == "SCOPE_DENIED"
    assert _err(_folder(skills_on, token, name="x")) == "SCOPE_DENIED"
    read_only = _token(skills_on, ("pages:read", "folders:read"))
    pid, _slug = _rest_page(skills_on, HTML)
    assert _err(_call(skills_on, read_only, "move_page", page_id=pid, folder_id=None)) == \
        "SCOPE_DENIED"
    assert _err(_call(skills_on, read_only, "trash_page", page_id=pid)) == "SCOPE_DENIED"
    assert _err(_call(skills_on, read_only, "purge_old_versions", expected_versions=1)) == \
        "SCOPE_DENIED"


def test_only_own_pages_and_folders(skills_on, make_teacher):
    teacher, _uid = make_teacher()
    foreign_pid, _slug = _rest_page(teacher, HTML)
    r = teacher.post("/api/v1/folders", json={"name": "Fremd"})
    assert r.status_code == 201, r.text
    foreign_fid = r.json()["data"]["id"]

    token = _token(skills_on, ALL_SCOPES)  # Token des Admins
    own_pid, _slug = _rest_page(skills_on, HTML)
    assert _ok(_call(skills_on, token, "list_folders"))["folders"] == []
    for name, args in (("move_page", {"page_id": foreign_pid, "folder_id": None}),
                       ("rename_page", {"page_id": foreign_pid, "title": "x"}),
                       ("trash_page", {"page_id": foreign_pid})):
        assert _err(_call(skills_on, token, name, **args)) == "NOT_FOUND", name
    assert _err(_call(skills_on, token, "move_page", page_id=own_pid,
                      folder_id=foreign_fid)) == "FOLDER_INVALID"
    assert _err(_folder(skills_on, token, name="x",
                      parent_id=foreign_fid)) == "FOLDER_NOT_FOUND"


# --- Umbenennen und Papierkorb -------------------------------------------------------


def test_rename_and_trash_keep_address(skills_on, db):
    token = _token(skills_on, ALL_SCOPES)
    pid, slug = _rest_page(skills_on, HTML)
    assert _ok(_call(skills_on, token, "rename_page", page_id=pid, title=" Bruchquiz 7b ")) == {
        "page_id": pid, "title": "Bruchquiz 7b"}
    assert _err(_call(skills_on, token, "rename_page", page_id=pid, title="  ")) == \
        "INVALID_ARGUMENT"
    assert skills_on.get(f"/api/v1/pages/{pid}/shares").json()["data"][0]["slug"] == slug

    out = _ok(_call(skills_on, token, "trash_page", page_id=pid))
    assert out["in_trash"] is True and out["restore_within_days"] == 30
    db.expire_all()
    page = db.get(Page, pid)
    assert page is not None and page.deleted_at is not None  # nur Papierkorb
    assert _ok(_call(skills_on, token, "list_pages"))["total"] == 0
    assert _err(_call(skills_on, token, "trash_page", page_id=pid)) == "NOT_FOUND"

    # Wiederherstellen im Browser bringt Seite und Adresse zurück.
    assert skills_on.post(f"/api/v1/pages/{pid}/restore").status_code == 200
    assert skills_on.get(f"/api/v1/pages/{pid}/shares").json()["data"][0]["slug"] == slug
    row = db.execute(select(AuditLog).where(AuditLog.action == "page.deleted")).scalars().one()
    assert row.payload["via"] == "mcp" and row.payload["tool"] == "trash_page"


# --- Ältere Versionen ------------------------------------------------------------------


def test_purge_needs_matching_count(skills_on, db):
    token = _token(skills_on, ALL_SCOPES)
    pid = _ok(_call(skills_on, token, "publish_html", title="A", html="<p>1</p>"))["page_id"]
    for n in (2, 3, 4):
        _ok(_call(skills_on, token, "update_html", page_id=pid, html=f"<p>{n}</p>"))
    assert len(_versions(db, pid)) == 4

    overview = _ok(_call(skills_on, token, "versions_overview"))
    assert overview["all"]["versions"] == 3 and overview["all"]["pages"] == 1
    assert overview["keep_previous"]["versions"] == 2

    # Falsche Zahl: nichts wird gelöscht.
    result = _call(skills_on, token, "purge_old_versions", expected_versions=3)
    assert _err(result) == "COUNT_CHANGED"
    assert result["structuredContent"]["error"]["versions"] == 2
    assert _err(_call(skills_on, token, "purge_old_versions")) == "INVALID_ARGUMENT"
    assert len(_versions(db, pid)) == 4

    done = _ok(_call(skills_on, token, "purge_old_versions", expected_versions=2))
    assert done == {"pages": 1, "versions": 2, "bytes": done["bytes"], "keep_previous": True}
    assert [v.version for v in _versions(db, pid)] == [3, 4]
    db.expire_all()
    assert db.get(Page, pid).active_version == 4
    assert "<p>4</p>" in _call(skills_on, token, "get_html", page_id=pid)["content"][0]["text"]

    done = _ok(_call(skills_on, token, "purge_old_versions", keep_previous=False,
                     expected_versions=1))
    assert done["versions"] == 1
    assert [v.version for v in _versions(db, pid)] == [4]
    rows = db.execute(
        select(AuditLog).where(AuditLog.action == "page.versions_purged")
    ).scalars().all()
    assert len(rows) == 2 and all(r.payload["via"] == "mcp" for r in rows)


def test_write_limit_covers_new_tools():
    assert {"create_folder", "move_page", "rename_page", "trash_page",
            "purge_old_versions"} <= mcp_tools.WRITE_TOOLS
    for spec in mcp_tools.TOOLS:
        assert spec.writes == (spec.name in mcp_tools.WRITE_TOOLS), spec.name


# --- OAuth ------------------------------------------------------------------------


def test_oauth_offers_folder_scopes_only_with_switch(mcp_on, anon):
    meta = anon.get("/.well-known/oauth-authorization-server").json()
    assert meta["scopes_supported"] == ["pages:read", "pages:write", "pages:upload"]
    _settings(mcp_on, mcp_skills_enabled=True)
    meta = anon.get("/.well-known/oauth-authorization-server").json()
    assert meta["scopes_supported"] == list(ALL_SCOPES)
    r = anon.post("/api/v1/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
    assert 'scope="pages:read pages:write pages:upload folders:read folders:write"' in \
        r.headers["WWW-Authenticate"]
