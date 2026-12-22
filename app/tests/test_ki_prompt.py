"""KI-Prompt (services/ki_prompt.py, /hilfe/ki-prompt, /hilfe/ki-prompt.txt).

- Grenzwerte und Host im Text kommen live aus Config/Einstellungen
- Abschnitt „Eingaben speichern“ nur bei ``responses_enabled``, Nummern lückenlos
- Abschnitt „Direkt veröffentlichen“ nur bei wirksamem MCP (beide Schalter)
- Seite und Download nur mit Login
"""
from __future__ import annotations

import itertools
import re

import pytest

from markupsafe import escape

from app.config import get_settings
from app.services import ki_prompt, mcp_tools
from app.services import settings as settings_repo


def _set(db, key: str, value) -> None:
    settings_repo.set_value(db, key, value)
    db.commit()


def _headings(text: str) -> list[int]:
    return [int(n) for n in re.findall(r"^## (\d+)\.", text, re.M)]


def test_prompt_uses_live_limits(db, completed_setup):
    _set(db, "pages_host", "pages.beispiel.test")
    _set(db, "responses_enabled", True)
    _set(db, "responses_max_kb", 48)
    text = ki_prompt.render(db)
    mb = get_settings().max_upload_mb
    assert f"{mb} MB pro Datei" in text
    assert f"höchstens {mb * 4} MB" in text
    assert "höchstens 48 KB" in text
    assert "https://pages.beispiel.test/p/<kennung>" in text
    assert "`_hs`" in text
    assert f"v{ki_prompt.PROMPT_VERSION}" in text
    assert text.rstrip().endswith("Mein Wunsch für die Seite:")


def test_responses_section_only_when_enabled(db, completed_setup):
    _set(db, "responses_enabled", True)
    on = ki_prompt.render(db)
    assert "HTMLShare.submit" in on
    assert "siehe Abschnitt 7" in on
    assert "## 7. Eingaben der Schüler:innen speichern" in on
    assert _headings(on) == [1, 2, 3, 4, 5, 6, 7, 8, 9]

    _set(db, "responses_enabled", False)
    off = ki_prompt.render(db)
    # Die Eingaben-Schnittstelle darf nicht auftauchen. „HTMLSharePrint“ aus
    # dem Abschnitt „Druckversion“ ist eine andere Funktion und bleibt.
    for name in ("HTMLShare.load", "HTMLShare.save", "HTMLShare.submit", "window.HTMLShare)"):
        assert name not in off
    assert "Abschnitt 7" not in off
    assert _headings(off) == [1, 2, 3, 4, 5, 6, 7, 8]


@pytest.mark.parametrize("responses", [True, False])
def test_print_section_always_there(db, completed_setup, responses):
    """Der PDF-Knopf hängt nicht an „Eingaben speichern“."""
    _set(db, "responses_enabled", responses)
    text = ki_prompt.render(db)
    number = 8 if responses else 7
    assert f"## {number}. Druckversion" in text
    assert "window.HTMLSharePrint" in text
    assert "data-hs-print" in text
    # Die Seite soll nichts selbst nachladen.
    assert "keine PDF-Bibliothek" in text


@pytest.mark.parametrize("responses", [True, False])
def test_no_results_in_browser_storage(db, completed_setup, responses):
    """Ergebnisse nie selbst im Browser speichern."""
    _set(db, "responses_enabled", responses)
    text = ki_prompt.render(db)
    section = text[text.index("## 4. Speichern im Browser"):text.index("## 5.")]
    assert "NIE selbst im Browser" in section
    assert "IndexedDB" in section
    assert ("siehe Abschnitt 7" in section) is responses


@pytest.mark.parametrize("responses", [True, False])
def test_nothing_for_teachers_in_the_page(db, completed_setup, responses):
    """Kein Lehrermaterial, keine eigenen Abgabe-Codes."""
    _set(db, "responses_enabled", responses)
    text = ki_prompt.render(db)
    section = text[text.index("## 5. Nur für die Klasse"):text.index("## 6. Links")]
    assert "auch\nüber den Quelltext" in section
    assert "kein Notenschlüssel" in section
    assert "„Lehrerpasswort“" in section
    assert "ZWEITE, getrennte" in section
    assert "Keine selbstgebauten Abgabe-Codes" in section
    assert "Ein Namensfeld nur" in section
    # Der Verweis auf die eingebaute Funktion nur, wenn es sie gibt.
    assert ("Abschnitt 7" in section) is responses
    assert ("keine Antworten\n  einsammeln kann" in section) is (not responses)


def test_page_shows_prompt(client, db, completed_setup):
    html = client.get("/hilfe/ki-prompt").text
    assert 'id="ki-prompt-copy"' in html
    # Im <textarea> HTML-escaped, inhaltlich derselbe Text
    assert str(escape(ki_prompt.render(db))) in html


def test_txt_download(client, db, completed_setup):
    r = client.get("/hilfe/ki-prompt.txt")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert ki_prompt.FILENAME in r.headers["content-disposition"]
    assert r.text == ki_prompt.render(db)


def test_linked_from_menu_dashboard_and_hilfe(client, completed_setup):
    version = client.get("/api/v1/me/terms").json()["data"]["version"]
    client.post("/api/v1/me/accept-terms", json={"version": version})
    dashboard = client.get("/dashboard").text
    # Hilfe-Menü + Ablagefläche + Code-einfügen-Fenster + Datenschutz-Check
    assert dashboard.count('href="/hilfe/ki-prompt"') == 4
    assert 'href="/hilfe/ki-prompt"' in client.get("/hilfe").text


def test_requires_login(client, completed_setup):
    client.post("/api/v1/auth/logout")
    for url in ("/hilfe/ki-prompt", "/hilfe/ki-prompt.txt"):
        r = client.get(url, follow_redirects=False)
        assert r.status_code == 303, url
        assert r.headers["location"] == "/"


MCP_HEADING = "Direkt veröffentlichen"
MCP_TOOLS = ("publish_html", "update_html", "patch_html", "list_pages", "get_html", "rollback_page")


@pytest.mark.parametrize(
    "responses,tokens,mcp", list(itertools.product([True, False], repeat=3))
)
def test_mcp_section_only_when_mcp_effective(db, completed_setup, responses, tokens, mcp):
    _set(db, "responses_enabled", responses)
    _set(db, "api_tokens_enabled", tokens)
    _set(db, "mcp_enabled", mcp)
    text = ki_prompt.render(db)
    # Mit „Eingaben speichern“ ein Abschnitt mehr; „Druckversion“ ist immer
    # dabei.
    base = [1, 2, 3, 4, 5, 6, 7, 8, 9] if responses else [1, 2, 3, 4, 5, 6, 7, 8]
    if tokens and mcp:
        assert MCP_HEADING in text
        assert _headings(text) == base + [base[-1] + 1]
        assert f"## {base[-1] + 1}. {MCP_HEADING}" in text
    else:
        assert MCP_HEADING not in text
        assert "publish_html" not in text
        assert _headings(text) == base
    assert text.rstrip().endswith("Mein Wunsch für die Seite:")


def test_mcp_section_names_real_tools_and_limit(db, completed_setup):
    _set(db, "api_tokens_enabled", True)
    _set(db, "mcp_enabled", True)
    text = ki_prompt.render(db)
    known = {t.name for t in mcp_tools.TOOLS}
    for name in MCP_TOOLS:
        assert name in known, name
        assert f"`{name}`" in text, name
    # Kein Werkzeug im Text, das es nicht gibt (z. B. delete_*).
    assert "delete_" not in text
    assert f"höchstens {mcp_tools.html_limit_bytes() // (1024 * 1024)} MB" in text
    assert "ausdrücklich" in text
    assert "`is_public`" in text


def test_page_hint_only_when_mcp_effective(client, db, completed_setup):
    _set(db, "api_tokens_enabled", True)
    _set(db, "mcp_enabled", True)
    page = client.get("/hilfe/ki-prompt").text
    assert 'data-hs="ki-prompt-mcp"' in page
    assert 'href="/einstellungen#ki-assistenten"' in page
    _set(db, "api_tokens_enabled", False)
    assert 'data-hs="ki-prompt-mcp"' not in client.get("/hilfe/ki-prompt").text
    _set(db, "api_tokens_enabled", True)
    _set(db, "mcp_enabled", False)
    assert 'data-hs="ki-prompt-mcp"' not in client.get("/hilfe/ki-prompt").text


# --- Mein Wissen (ADR 0015, W6) ------------------------------------------------------

def _knowledge(client, db):
    from app.services import permissions as perms

    _set(db, "knowledge_enabled", True)
    perms.invalidate_cache()
    client.post("/api/v1/knowledge", json={"kind": "rule", "key": "du", "title": "Duzen",
                                           "body": "Sprich die Klasse mit du an."})
    client.post("/api/v1/knowledge", json={"kind": "topic", "key": "quiz", "title": "Quiz",
                                           "use_when": "Abfragen", "body": "Immer 10 Fragen."})
    client.post("/api/v1/knowledge", json={"kind": "template", "key": "quiz",
                                           "title": "Quiz-Vorlage",
                                           "html": "<!doctype html><p>GEHEIM-HTML</p>"})


def test_without_knowledge_option_text_is_unchanged(client, completed_setup, db):
    from app.models import User
    from sqlalchemy import select

    before = ki_prompt.render(db)
    _knowledge(client, db)
    user = db.execute(select(User).where(User.email == completed_setup["email"])).scalar_one()
    assert ki_prompt.render(db) == before
    assert ki_prompt.render(db, user, None) == before
    assert ki_prompt.render(db, user, ki_prompt.KnowledgeOptions(include=False)) == before
    r = client.get("/hilfe/ki-prompt.txt")
    assert r.text == before


def test_knowledge_option_adds_rules_and_topics(client, completed_setup, db):
    _knowledge(client, db)
    text = client.get("/hilfe/ki-prompt.txt", params={"wissen": "1"}).text
    assert "Sprich die Klasse mit du an." in text and "Immer 10 Fragen." not in text
    assert "```htmlshare-wissen" in text and "GEHEIM-HTML" not in text
    assert text.rstrip().endswith("Mein Wunsch für die Seite:")
    nums = _headings(text)
    assert nums == list(range(1, len(nums) + 1))

    text = client.get("/hilfe/ki-prompt.txt", params={"wissen": "1", "themen": "quiz,Unsinn!"}).text
    assert "Immer 10 Fragen." in text and "Mein Wissen zu: Quiz" in text

    page = client.get("/hilfe/ki-prompt").text
    assert 'data-hs="ki-prompt-knowledge"' in page and 'id="ki-prompt-wissen"' in page
    assert "Sprich die Klasse mit du an." in page  # vorgewählt

    # Konto schaltet ab: kein Kästchen, kein Wissen im Text.
    client.post("/api/v1/me/notifications", data={"knowledge_enabled": "false"})
    page = client.get("/hilfe/ki-prompt").text
    assert 'data-hs="ki-prompt-knowledge"' not in page
    assert "Sprich die Klasse" not in client.get("/hilfe/ki-prompt.txt", params={"wissen": "1"}).text
