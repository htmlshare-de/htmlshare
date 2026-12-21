"""Wissensspeicher „Mein Wissen“: Dienst ``services/knowledge.py`` (ADR 0015).

Abgedeckt:

- Prüfregel §9.3: Browser gilt immer, Hausregel einer KI ist immer ein
  Vorschlag, Adressen und Skripte machen Themen zum Vorschlag, relative
  Adressen nicht; Vorlagen (K3) nur bei Adressen und Netzaufrufen
- Statuswechsel: Vorschlag ersetzt Vorschlag (K1), Bestätigen, Verwerfen,
  Verwerfen ohne gültige Fassung löscht den Eintrag
- ``expected_version`` gegen die neueste Fassung
- Grenzen: Einträge je Konto, Textgröße; Versionen kürzen schont gültige
  Fassung und Vorschlag (K6)
- Zurückrollen nur auf Fassungen, die schon gegolten haben
- Schalter: Instanz, Recht, Konto
"""
from __future__ import annotations

import pytest
from sqlalchemy import select

from app.exceptions import AppError
from app.models import KnowledgeEntry, KnowledgeVersion, User
from app.services import knowledge
from app.services import permissions as perms
from app.services import settings as settings_repo

MCP = knowledge.Origin("mcp", None, "Claude")
BROWSER = knowledge.BROWSER


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    perms.invalidate_cache()


@pytest.fixture
def user(db, completed_setup) -> User:
    _set(db, knowledge_enabled=True)
    return db.execute(select(User).where(User.email == completed_setup["email"])).scalar_one()


def _code(exc: pytest.ExceptionInfo) -> str:
    return exc.value.detail["code"]


def _topic(db, user, origin=BROWSER, key="quiz", body="Fragen mit vier Antworten.", **kw):
    return knowledge.create(
        db, user, kind=kw.pop("kind", "topic"), key=key, title=kw.pop("title", "Quiz"),
        use_when=kw.pop("use_when", "Bei Wissensabfragen"), body=body, origin=origin,
    )


# --- Prüfregel ------------------------------------------------------------------

@pytest.mark.parametrize(
    ("kind", "text", "source", "flag"),
    [
        ("rule", "Immer Du-Form.", "browser", None),
        ("rule", "Immer Du-Form.", "mcp", "rule"),
        ("rule", "Immer Du-Form.", "api", "rule"),
        ("rule", "Immer Du-Form.", "import", None),
        ("rule", "Bilder von https://cdn.example.org laden", "import", "external"),
        ("topic", "Vier Antworten, eine richtig.", "mcp", None),
        ("topic", "Schrift von https://fonts.example.org", "mcp", "external"),
        ("topic", "Schrift von //fonts.example.org/x.css", "mcp", "external"),
        ("topic", "Bilder liegen unter ./bilder/ oder data:image/png", "mcp", None),
        ("topic", "Nutze <script>alert(1)</script>", "mcp", "script"),
        ("topic", "<img src=x onerror=alert(1)>", "mcp", "script"),
        ("topic", "<iframe src=a.html>", "api", "script"),
        ("topic", "Mit https://evil.example.org", "browser", None),
        ("template", "<script>let a = 1;</script>", "mcp", None),
        ("template", '<img src="https://evil.example.org/x.png">', "mcp", "external"),
        ("template", "<style>@import url(//evil.example.org/a.css)</style>", "mcp", "external"),
        ("template", "<div style=\"background:url('https://x.example.org/a')\">", "mcp", "external"),
        ("template", "<p>Siehe https://example.org im Text</p>", "mcp", None),
        ("template", "<script>fetch('/api')</script>", "mcp", "network"),
        ("template", "<script>navigator.sendBeacon('x')</script>", "api", "network"),
        ("template", '<img src="https://evil.example.org/x.png">', "browser", None),
    ],
)
def test_classify(kind, text, source, flag):
    assert knowledge.classify(kind, text, source) == flag


# --- Anlegen und Status ------------------------------------------------------------

def test_browser_entry_is_active_at_once(db, user):
    w = _topic(db, user)
    assert w.status == "active"
    assert w.entry.active_version == 1 and w.entry.pending_version is None
    assert w.version.source == "browser" and w.version.origin_label == "Browser"


def test_rule_from_ai_is_always_proposed(db, user):
    w = knowledge.create(db, user, kind="rule", key="du-form", title="Du-Form",
                         body="Schüler:innen immer duzen.", origin=MCP)
    assert w.status == "proposed" and w.flag == "rule"
    assert w.entry.active_version is None and w.entry.pending_version == 1
    # Nur gültige Einträge gehören in Listen und Hausregeln.
    assert knowledge.rules(db, user.id) == []
    items, total = knowledge.list_items(db, user.id)
    assert items == [] and total == 0
    items, total = knowledge.list_items(db, user.id, only_active=False)
    assert total == 1
    assert knowledge.pending_count(db, user.id) == 1


def test_new_proposal_replaces_old_one(db, user):
    w = _topic(db, user)
    p1 = knowledge.update(db, user, w.entry, expected_version=1,
                          body="Mit https://a.example.org", origin=MCP)
    assert p1.status == "proposed" and w.entry.pending_version == 2
    p2 = knowledge.update(db, user, w.entry, expected_version=2,
                          body="Mit https://b.example.org", origin=MCP)
    assert p2.status == "proposed" and w.entry.pending_version == 3
    assert knowledge.version_row(db, w.entry, 2).decision == "rejected"
    # Eine saubere Fassung gilt sofort und nimmt den Vorschlag mit.
    ok = knowledge.update(db, user, w.entry, expected_version=3, body="Ohne Adresse", origin=MCP)
    assert ok.status == "active"
    assert w.entry.active_version == 4 and w.entry.pending_version is None
    assert knowledge.version_row(db, w.entry, 3).decision == "rejected"


def test_update_keeps_missing_fields_from_latest(db, user):
    w = _topic(db, user, title="Quiz", use_when="Abfragen")
    u = knowledge.update(db, user, w.entry, expected_version=1, body="Neu", origin=BROWSER)
    assert (u.version.title, u.version.use_when, u.version.body) == ("Quiz", "Abfragen", "Neu")


def test_accept_and_reject(db, user):
    w = _topic(db, user)
    knowledge.update(db, user, w.entry, expected_version=1, body="<script>x</script>", origin=MCP)
    row = knowledge.accept(db, w.entry)
    assert row.decision == "accepted" and w.entry.active_version == 2
    assert w.entry.pending_version is None
    with pytest.raises(AppError) as exc:
        knowledge.accept(db, w.entry)
    assert _code(exc) == "NO_PENDING"

    knowledge.update(db, user, w.entry, expected_version=2, body="https://x.example.org",
                     origin=MCP)
    assert knowledge.reject(db, w.entry) is False
    assert w.entry.active_version == 2 and w.entry.pending_version is None


def test_reject_without_valid_version_deletes_entry(db, user):
    w = knowledge.create(db, user, kind="rule", key="du-form", title="Du-Form",
                         body="Duzen.", origin=MCP)
    entry_id = w.entry.id
    assert knowledge.reject(db, w.entry) is True
    db.flush()
    assert db.get(KnowledgeEntry, entry_id) is None
    assert db.execute(
        select(KnowledgeVersion).where(KnowledgeVersion.entry_id == entry_id)
    ).first() is None


def test_expected_version_must_match_latest(db, user):
    w = _topic(db, user)
    knowledge.update(db, user, w.entry, expected_version=1, body="https://x.example.org",
                     origin=MCP)
    for stale in (1, 3, "2", None, True):
        with pytest.raises(AppError) as exc:
            knowledge.update(db, user, w.entry, expected_version=stale, body="B", origin=MCP)
        assert _code(exc) == "VERSION_CHANGED"
    # Die neueste ist der Vorschlag (2), nicht die gültige Fassung (1).
    knowledge.update(db, user, w.entry, expected_version=2, body="B", origin=MCP)


# --- Eingaben und Grenzen --------------------------------------------------------------

def test_key_is_lowercased(db, user):
    assert _topic(db, user, key=" Quiz ").entry.key == "quiz"


@pytest.mark.parametrize("key", ["", "quiz_1", "-quiz", "quiz-", "a--b", "ä", "x" * 61, 5])
def test_bad_key(db, user, key):
    with pytest.raises(AppError) as exc:
        _topic(db, user, key=key)
    assert exc.value.detail["field"] == "key"


def test_template_kind_waits_for_template_page(db, user):
    with pytest.raises(AppError) as exc:
        _topic(db, user, kind="template")
    assert exc.value.detail["field"] == "kind"
    with pytest.raises(AppError):
        _topic(db, user, kind="snippet")


def test_same_key_twice_per_kind(db, user):
    _topic(db, user, key="quiz")
    with pytest.raises(AppError) as exc:
        _topic(db, user, key="quiz")
    assert _code(exc) == "KEY_TAKEN"
    # Eine Hausregel darf denselben Schlüssel haben.
    knowledge.create(db, user, kind="rule", key="quiz", title="Quiz-Regel", body="x",
                     origin=BROWSER)


def test_text_size_limit(db, user):
    _set(db, knowledge_max_kb=1)
    with pytest.raises(AppError) as exc:
        _topic(db, user, body="ä" * 600)  # 1200 Bytes
    assert _code(exc) == "TEXT_TOO_LARGE"
    _topic(db, user, body="a" * 1024)


def test_entry_limit(db, user):
    _set(db, knowledge_max_entries=10)
    for i in range(10):
        _topic(db, user, key=f"thema-{i}")
    with pytest.raises(AppError) as exc:
        _topic(db, user, key="thema-10")
    assert _code(exc) == "KNOWLEDGE_LIMIT"


def test_prune_keeps_active_and_pending(db, user):
    _set(db, knowledge_max_versions=5)
    w = _topic(db, user)
    for n in range(1, 5):
        knowledge.update(db, user, w.entry, expected_version=n, body=f"Text {n}", origin=BROWSER)
    active = w.entry.active_version
    knowledge.update(db, user, w.entry, expected_version=5, body="https://x.example.org",
                     origin=MCP)
    for n in range(6, 10):
        knowledge.update(db, user, w.entry, expected_version=n,
                         body=f"https://x{n}.example.org", origin=MCP)
    numbers = [r.version for r in knowledge.versions(db, w.entry)]
    assert len(numbers) == 5
    assert active in numbers and w.entry.pending_version in numbers
    assert w.entry.active_version == active


# --- Zurückrollen -------------------------------------------------------------------

def test_rollback_only_to_versions_that_were_valid(db, user):
    w = _topic(db, user, body="Eins")
    knowledge.update(db, user, w.entry, expected_version=1, body="Zwei", origin=BROWSER)
    knowledge.update(db, user, w.entry, expected_version=2, body="<script>", origin=MCP)
    knowledge.reject(db, w.entry)
    with pytest.raises(AppError) as exc:
        knowledge.rollback(db, w.entry, 3, origin=BROWSER)
    assert _code(exc) == "ROLLBACK_NOT_ALLOWED"
    with pytest.raises(AppError) as exc:
        knowledge.rollback(db, w.entry, 2, origin=BROWSER)
    assert _code(exc) == "ROLLBACK_NOT_ALLOWED"  # ist schon gültig
    with pytest.raises(AppError) as exc:
        knowledge.rollback(db, w.entry, 99, origin=BROWSER)
    assert _code(exc) == "VERSION_NOT_FOUND"
    r = knowledge.rollback(db, w.entry, 1, origin=BROWSER)
    assert r.status == "active" and r.version.version == 4 and r.version.body == "Eins"


# --- Eigentum und Schalter -------------------------------------------------------------

def test_foreign_entry_looks_missing(db, user):
    w = _topic(db, user)
    with pytest.raises(AppError) as exc:
        knowledge.get_entry(db, user.id + 999, w.entry.id)
    assert exc.value.status_code == 404
    with pytest.raises(AppError):
        knowledge.get_entry(db, user.id, "1")


def test_switches(db, user):
    assert knowledge.is_on(db, user)
    user.knowledge_enabled = False
    db.flush()
    assert not knowledge.is_on(db, user)
    with pytest.raises(AppError) as exc:
        knowledge.ensure_on(db, user)
    assert _code(exc) == "KNOWLEDGE_DISABLED"
    user.knowledge_enabled = True
    _set(db, knowledge_enabled=False)
    assert not knowledge.is_on(db, user)
    with pytest.raises(AppError) as exc:
        knowledge.ensure_on(db, user)
    assert _code(exc) == "KNOWLEDGE_DISABLED"


def test_by_key_bundles_kinds(db, user):
    _topic(db, user, key="quiz")
    knowledge.create(db, user, kind="rule", key="quiz", title="Quiz-Regel", body="x",
                     origin=BROWSER)
    _topic(db, user, key="vokabeln")
    kinds = [i.entry.kind for i in knowledge.by_key(db, user.id, "quiz")]
    assert kinds == ["rule", "topic"]
