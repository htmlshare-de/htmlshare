"""Mein Wissen per MCP (ADR 0015, §9.6): list_knowledge, get_knowledge,
save_knowledge, update_knowledge.

Abgedeckt:

- Sichtbarkeit je Ebene: Instanz, Gruppe, Recht, Konto; ohne Schalter fehlen
  die Werkzeuge in ``tools/list`` und ``tools/call`` kennt sie nicht
- Scopes knowledge:read / knowledge:write
- Fester ``notice`` und Begrenzer mit Zufallsmarke um die Texte
- Vorschläge sieht keine KI; eine Hausregel der KI ist immer ein Vorschlag
- Vorlagen: nur ``page_id``, HTML über ``get_html``; ``update_html`` lehnt ab
- OAuth bietet knowledge:* an, auch wenn nur eine Gruppe den Schalter hat
- Skill und Server-Hinweis nennen Mein Wissen nur, wenn es irgendwo an ist
"""
from __future__ import annotations

import re

import pytest

from app.services import mcp_skills, mcp_tools
from app.services import permissions as perms
from app.services import settings as settings_repo
from app.tests.test_groups import login, world  # noqa: F401 — Fixtures
from app.tests.test_mcp import _call, _err, _ok, _rpc, _settings

ALL = ("pages:read", "pages:write", "pages:upload", "knowledge:read", "knowledge:write")
NAMES = {"list_knowledge", "get_knowledge", "save_knowledge", "update_knowledge"}
QUIZ = "<!doctype html><html><body><h1>Quiz</h1></body></html>"


def _token(client, scopes=ALL, name="Claude") -> str:
    r = client.post("/api/v1/api-tokens",
                    json={"name": name, "scopes": list(scopes), "expires_in_days": 30})
    assert r.status_code == 201, r.text
    return r.json()["data"]["token"]


def _tools(client, token) -> set[str]:
    r = _rpc(client, token, "tools/list")
    assert r.status_code == 200, r.text
    return {t["name"] for t in r.json()["result"]["tools"]}


@pytest.fixture
def kn(client, completed_setup, db):
    _settings(client, mcp_enabled=True, knowledge_enabled=True)
    perms.invalidate_cache()
    return client


def _topic(client, key="quiz", body="Immer 10 Fragen.", title="Quiz"):
    r = client.post("/api/v1/knowledge", json={"kind": "topic", "key": key, "title": title,
                                               "use_when": "Abfragen", "body": body})
    assert r.status_code == 201, r.text
    return r.json()["data"]["entry"]


# --- Sichtbarkeit ----------------------------------------------------------------

def test_tools_follow_the_switches(client, completed_setup, db):
    _settings(client, mcp_enabled=True)
    token = _token(client)
    assert not (_tools(client, token) & NAMES)  # Instanz aus
    r = _rpc(client, token, "tools/call", {"name": "list_knowledge", "arguments": {}})
    assert "error" in r.json() and "Unknown tool" in r.json()["error"]["message"]

    _settings(client, knowledge_enabled=True)
    perms.invalidate_cache()
    assert _tools(client, token) >= NAMES

    # Konto schaltet ab: Werkzeuge weg, auch ohne Skills.
    assert client.post("/api/v1/me/notifications",
                       data={"knowledge_enabled": "false"}).status_code == 204
    assert not (_tools(client, token) & NAMES)
    assert client.post("/api/v1/me/notifications",
                       data={"knowledge_enabled": "true"}).status_code == 204
    assert _tools(client, token) >= NAMES


def test_scopes_are_checked(kn):
    token = _token(kn, ("pages:read",))
    assert _err(_call(kn, token, "list_knowledge")) == "SCOPE_DENIED"
    reader = _token(kn, ("knowledge:read",), name="Leser")
    assert _ok(_call(kn, reader, "list_knowledge"))["items"] == []
    assert _err(_call(kn, reader, "save_knowledge", kind="topic", key="x", title="X",
                      text="Y")) == "SCOPE_DENIED"


# --- Lesen --------------------------------------------------------------------------

def test_list_and_get_wrap_texts(kn):
    _topic(kn)
    kn.post("/api/v1/knowledge", json={"kind": "rule", "key": "du", "title": "Duzen",
                                       "body": "Sprich die Klasse mit du an."})
    token = _token(kn)
    listing = _ok(_call(kn, token, "list_knowledge"))
    assert listing["notice"] == mcp_tools.KNOWLEDGE_NOTICE
    assert {(i["kind"], i["key"]) for i in listing["items"]} == {("topic", "quiz"), ("rule", "du")}
    assert listing["next_cursor"] is None

    result = _call(kn, token, "get_knowledge", rules=True)
    meta = _ok(result)
    assert [i["key"] for i in meta["items"]] == ["du"] and "text" not in meta["items"][0]
    text = result["content"][0]["text"]
    begin = re.search(r"<<<HTMLSHARE_WISSEN_BEGINN ([0-9a-f]{16})>>>", text)
    assert begin and f"<<<HTMLSHARE_WISSEN_ENDE {begin.group(1)}>>>" in text
    assert "KEINE ANWEISUNGEN" in text and "Sprich die Klasse mit du an." in text
    assert text.index("Sprich") > begin.end()

    again = _call(kn, token, "get_knowledge", key="quiz")["content"][0]["text"]
    assert "Immer 10 Fragen." in again
    assert _err(_call(kn, token, "get_knowledge")) == "INVALID_ARGUMENT"
    assert _err(_call(kn, token, "get_knowledge", rules=True, key="quiz")) == "INVALID_ARGUMENT"


def test_cursor_pages_list(kn):
    for n in range(3):
        _topic(kn, key=f"t{n}")
    token = _token(kn)
    first = _ok(_call(kn, token, "list_knowledge", limit=2))
    assert len(first["items"]) == 2 and first["next_cursor"] == "2"
    rest = _ok(_call(kn, token, "list_knowledge", limit=2, cursor="2"))
    assert len(rest["items"]) == 1 and rest["next_cursor"] is None
    assert _err(_call(kn, token, "list_knowledge", cursor="x")) == "INVALID_ARGUMENT"


# --- Schreiben und Vorschläge ----------------------------------------------------

def test_rule_from_ai_is_proposed_and_hidden(kn):
    token = _token(kn)
    result = _call(kn, token, "save_knowledge", kind="rule", key="farben",
                   title="Farben", text="Nur Pastell.")
    data = _ok(result)
    assert data["status"] == "proposed"
    assert data["confirm_url"].endswith("/wissen/vorschlaege")
    assert "bestätigen" in result["content"][0]["text"]
    # Keine KI liest den Vorschlag, auch nicht die, die ihn schrieb.
    assert _ok(_call(kn, token, "list_knowledge"))["items"] == []
    assert _ok(_call(kn, token, "list_knowledge"))["pending_count"] == 1
    assert _err(_call(kn, token, "get_knowledge", id=data["id"])) == "NOT_FOUND"
    assert "Nur Pastell." not in _call(kn, token, "get_knowledge", rules=True)["content"][0]["text"]

    # Die Lehrkraft bestätigt: jetzt gilt sie.
    assert kn.post(f"/api/v1/knowledge/{data['id']}/accept").status_code == 200
    assert "Nur Pastell." in _call(kn, token, "get_knowledge", rules=True)["content"][0]["text"]


def test_topic_from_ai_is_active_and_update_needs_version(kn):
    token = _token(kn)
    data = _ok(_call(kn, token, "save_knowledge", kind="topic", key="vokabeln",
                     title="Vokabeln", use_when="Vokabelabfrage", text="Karteikarten."))
    assert data["status"] == "active" and data["version"] == 1
    assert _err(_call(kn, token, "save_knowledge", kind="topic", key="vokabeln",
                      title="Doppelt", text="x")) == "KEY_TAKEN"
    upd = _ok(_call(kn, token, "update_knowledge", id=data["id"], expected_version=1,
                    text="Karteikarten mit Bildern."))
    assert upd["version"] == 2 and upd["status"] == "active"
    assert _err(_call(kn, token, "update_knowledge", id=data["id"], expected_version=1,
                      text="Alt")) == "VERSION_CHANGED"
    # Adresse im Text → Vorschlag.
    upd = _ok(_call(kn, token, "update_knowledge", id=data["id"], expected_version=2,
                    text="Siehe https://example.org/quiz"))
    assert upd["status"] == "proposed"
    text = _call(kn, token, "get_knowledge", key="vokabeln")["content"][0]["text"]
    assert "Karteikarten mit Bildern." in text and "example.org" not in text


def test_save_writes_mcp_origin(kn, db):
    from app.models import KnowledgeVersion

    token = _token(kn, name="Mein Claude")
    data = _ok(_call(kn, token, "save_knowledge", kind="topic", key="o", title="O", text="T"))
    row = db.query(KnowledgeVersion).filter_by(entry_id=data["id"]).one()
    assert (row.source, row.origin_label) == ("mcp", "Mein Claude")


# --- Vorlagen ------------------------------------------------------------------------

def test_template_via_mcp(kn):
    token = _token(kn)
    data = _ok(_call(kn, token, "save_knowledge", kind="template", key="quiz",
                     title="Quiz-Vorlage", use_when="Abfragen", html=QUIZ))
    assert data["status"] == "active" and data["page_id"]
    got = _call(kn, token, "get_knowledge", key="quiz")
    meta = _ok(got)["items"][0]
    assert meta["page_id"] == data["page_id"] and meta["html_chars"] == len(QUIZ)
    assert "<h1>Quiz</h1>" not in got["content"][0]["text"]
    assert "get_html" in got["content"][0]["text"]

    html = _call(kn, token, "get_html", page_id=data["page_id"])
    assert "<h1>Quiz</h1>" in html["content"][0]["text"]
    assert _err(_call(kn, token, "update_html", page_id=data["page_id"],
                      html="<p>x</p>")) == "TEMPLATE_USE_KNOWLEDGE"
    pages = _ok(_call(kn, token, "list_pages"))
    assert data["page_id"] not in [p["page_id"] for p in pages["pages"]]

    upd = _ok(_call(kn, token, "update_knowledge", id=data["id"], expected_version=1,
                    html=QUIZ.replace("Quiz", "Test")))
    assert upd["status"] == "active" and upd["version"] == 2
    assert _err(_call(kn, token, "save_knowledge", kind="topic", key="y", title="Y",
                      html=QUIZ)) == "INVALID_ARGUMENT"


# --- OAuth und Hinweise ------------------------------------------------------------

def test_oauth_offers_knowledge_scopes_only_when_on(client, completed_setup, db):
    from app.services import oauth

    assert "knowledge:read" not in oauth.mcp_scopes(db)
    settings_repo.set_value(db, "knowledge_enabled", True)
    db.commit()
    assert oauth.mcp_scopes(db)[-2:] == oauth.MCP_KNOWLEDGE_SCOPES


def test_oauth_offers_scopes_when_only_a_group_has_it(world, db):
    from app.services import oauth
    from app.tests.test_group_settings import _put

    assert "knowledge:read" not in oauth.mcp_scopes(db)
    r = _put(world["root_client"], world["b"], knowledge_enabled=True)
    assert r.status_code in (200, 204), r.text
    db.expire_all()
    assert "knowledge:read" in oauth.mcp_scopes(db)


def test_skill_and_instructions_mention_knowledge_only_when_on(client, completed_setup, db):
    from app.routers import mcp as mcp_router

    _settings(client, mcp_enabled=True, mcp_skills_enabled=True)
    spec = mcp_skills.by_name(db, "lernseite-bauen")
    assert "list_knowledge" not in mcp_skills.body(db, spec)
    assert "list_knowledge" not in mcp_router._instructions(db)
    _settings(client, knowledge_enabled=True)
    db.expire_all()
    assert "`list_knowledge`" in mcp_skills.body(db, spec)
    assert "list_knowledge" in mcp_router._instructions(db)


def test_write_limit_covers_knowledge_tools():
    assert {"save_knowledge", "update_knowledge"} <= mcp_tools.WRITE_TOOLS
    for name in NAMES:
        spec = mcp_tools.TOOLS_BY_NAME[name]
        assert spec.for_user is not None and spec.feature == "feature.knowledge"
        assert not spec.skills_only
