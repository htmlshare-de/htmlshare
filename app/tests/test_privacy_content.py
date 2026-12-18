"""Inhalts-Signale im Datenschutz-Check.

Reine Analyse ohne DB und Netz. Die Fixtures sind nachgebaute Minimal-Seiten;
die Seiten aus dem Vorfall enthalten lizenziertes Material und gehören nicht
ins Repo.
"""
from __future__ import annotations

from pathlib import Path

from app.services import privacy_check as pc

OWN = {"share.example.org", "pages.example.org"}


def _run(tmp_path: Path, files: dict[str, str], entry: str = "index.html") -> dict:
    for name, content in files.items():
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))
    return pc.analyse(tmp_path, entry, OWN)


def _terms(report: dict, signal: str) -> set[str]:
    return {c["term"] for c in report["content"] if c["signal"] == signal}


# --- Lehrermaterial -----------------------------------------------------------


def test_strong_term_in_script_string_is_teacher_alert(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<title>Zeitreise</title><script>"
        "var h = '<h3>Erwartungshorizont</h3><p>Erwartungshorizont zu Test 1</p>';"
        "</script>"
    )})
    assert r["signals"] == ["teacher"]
    assert r["level"] == "alert"
    hit = next(c for c in r["content"] if c["term"] == "Erwartungshorizont")
    assert hit == {
        "signal": "teacher", "weight": "strong", "term": "Erwartungshorizont",
        "file": "index.html", "count": 2,
    }


def test_title_marks_teacher_file(tmp_path):
    r = _run(tmp_path, {"index.html": "<title>Einheit, Industrie – Lehrkraft</title><p>Hallo</p>"})
    assert r["signals"] == ["teacher"]
    assert r["level"] == "alert"
    assert r["content"][0]["weight"] == "title"
    assert r["content"][0]["term"] == "Lehrkraft"


def test_title_word_in_body_alone_is_no_signal(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<title>Demokratie</title><p>Frag deine Lehrkraft, wenn du nicht weiterkommst.</p>"
    )})
    assert r["signals"] == []
    assert r["level"] == "ok"


def test_everyday_words_are_no_signal(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<title>Kaiserreich</title>"
        "<p>Die Lehrerin Anna Kohn führte Tagebuch. Banknoten wurden gedruckt.</p>"
        "<p>Gibt es Fußnoten? Die Lösung steht unten. Klassenarbeit am Freitag. Deine Note zählt.</p>"
    )})
    assert r["signals"] == []
    assert r["content"] == []
    assert r["level"] == "ok"


def test_single_weak_term_is_no_signal(tmp_path):
    r = _run(tmp_path, {"index.html": "<p>Der Notenschlüssel steht am Anfang der Zeile.</p>"})
    assert r["signals"] == []
    assert r["content"] == []
    assert r["level"] == "ok"


def test_two_weak_terms_are_teacher_maybe_warn(tmp_path):
    r = _run(tmp_path, {
        "index.html": "<p>Notenschlüssel</p><script src='a.js'></script>",
        "a.js": "var t = 'Bewertungsraster';",
    })
    assert r["signals"] == ["teacher_maybe"]
    assert r["level"] == "warn"
    assert _terms(r, "teacher_maybe") == {"Notenschlüssel", "Bewertungsraster"}
    assert all(c["weight"] == "weak" for c in r["content"])


def test_teacher_mode_alone_is_no_signal(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<script>// ?solutions=1 → Lehrer-Modus, alle Lösungen sichtbar\n"
        "var TEACHER_MODE = true; var x = 'Lehrermodus';</script>"
    )})
    assert r["signals"] == []
    assert r["level"] == "ok"


def test_umlaut_spellings(tmp_path):
    for i, word in enumerate(("L&ouml;sungsmaske", "Loesungsmaske", "LÖSUNGSMASKE", "Klassenuebersicht")):
        r = _run(tmp_path / str(i), {"index.html": f"<p>{word}</p>"})
        assert r["signals"] == ["teacher"], word


def test_strong_and_weak_terms_are_listed_together(tmp_path):
    r = _run(tmp_path, {"index.html": "<p>Lösungsmaske</p><p>Musterlösung</p>"})
    assert r["signals"] == ["teacher"]
    assert [(c["term"], c["weight"]) for c in r["content"]] == [
        ("Lösungsmaske", "strong"), ("Musterlösung", "weak"),
    ]


def test_term_inside_data_block_is_ignored(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<img src="data:image/png;base64,AAAAErwartungshorizontAAAALehrerpasswortAAAA==">'
    )})
    assert r["signals"] == []


def test_css_file_is_not_searched(tmp_path):
    r = _run(tmp_path, {
        "index.html": '<link rel="stylesheet" href="a.css">',
        "a.css": "/* Erwartungshorizont */ .x{color:red}",
    })
    assert r["signals"] == []


# --- eigene Abgabe-Codes ------------------------------------------------------


def test_btoa_with_json_is_submission_warn(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<script>function enc(S){ return btoa(unescape(encodeURIComponent("
        "JSON.stringify({a:S.a})))); }</script>"
    )})
    assert r["signals"] == ["submission"]
    assert r["level"] == "warn"
    assert _terms(r, "submission") == {"btoa+JSON.stringify"}


def test_atob_with_json_parse_is_submission(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<script>function dec(c){ return JSON.parse(decodeURIComponent(escape(atob(c)))); }</script>"
    )})
    assert _terms(r, "submission") == {"atob+JSON.parse"}


def test_btoa_alone_or_far_apart_is_no_submission(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<script>var b = btoa(bild); var s = 1;\n"
        "var j = JSON.stringify(stand);</script>"
    )})
    assert r["signals"] == []
    assert r["level"] == "ok"


# --- Namensabfrage ------------------------------------------------------------


def test_name_field_alone_keeps_level_ok(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<label>Dein Name <input type="text" id="meta-name" placeholder="Dein Name"></label>'
    )})
    assert r["signals"] == ["name"]
    assert r["level"] == "ok"
    assert _terms(r, "name") == {"Beschriftung"}


def test_name_field_built_in_script_string(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<script>var h = '<b>Dein Name und deine Klasse</b>"
        "<input type=\"text\" id=\"sname\" data-act=\"name\">';</script>"
    )})
    assert r["signals"] == ["name"]
    assert _terms(r, "name") == {"Beschriftung", "Feldkennung"}


def test_name_with_submission_is_warn(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<input id="vorname"><script>var c = btoa(JSON.stringify({n:1}));</script>'
    )})
    assert r["signals"] == ["submission", "name"]
    assert r["level"] == "warn"


def test_other_names_are_no_name_field(tmp_path):
    r = _run(tmp_path, {"index.html": (
        "<p>Der Name der Stadt ist gesucht. Tiernamen zeigen.</p>"
        '<input name="q-1" id="dateiname">'
    )})
    assert r["signals"] == []


# --- Zusammenspiel ------------------------------------------------------------


def test_teacher_with_tracker_stays_alert(tmp_path):
    r = _run(tmp_path, {"index.html": (
        '<script async src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>'
        "<p>Erwartungshorizont</p>"
    )})
    assert r["level"] == "alert"
    assert r["signals"] == ["teacher"]


def test_content_is_capped(tmp_path):
    files = {"index.html": "<p>start</p>"}
    for i in range(30):
        files[f"t{i:02d}.html"] = "<p>Erwartungshorizont</p>"
    r = _run(tmp_path, files)
    assert len(r["content"]) == pc.MAX_CONTENT
    assert r["content_total"] == 30


def test_report_v2_is_outdated():
    key = pc.hosts_key(OWN)
    assert not pc.is_current({"v": 2, "level": "ok", "hk": key}, key)
    assert pc.is_current({"v": pc.ANALYZER_VERSION, "level": "ok", "hk": key}, key)


def test_summary_carries_signals(tmp_path):
    r = _run(tmp_path, {"index.html": "<title>Test – Lehrkraft</title>"})
    assert pc.summary(r) == ("alert", [], ["teacher"])
    # Bericht ohne das Feld (älter) → leere Liste, unbekannte Werte fallen weg.
    assert pc.summary({"v": 2, "level": "ok"}) == ("ok", [], [])
    assert pc.summary({"v": 3, "level": "warn", "signals": ["name", "x"]}) == ("warn", [], ["name"])
    assert pc.summary(None) == (None, None, None)
