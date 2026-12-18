"""Sprecherstimme der Erklärvideos (``scripts/doku-videos``).

- Texte je Video laden, Grenzen, Drehbuch und Textdatei tragen dieselben
  Einblendungen
- zu jeder Szene liegt das Sprachstück im Repo, nichts liegt überzählig herum
- Untertitel aus den Zeitmarken: ohne Marken, in der Reihenfolge der Sätze
- kein Schlüssel im Repo

Ohne Netz und ohne ElevenLabs: Die Zeitmarken sind hier erfunden.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

from app.services import help as help_svc

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "doku-videos"
if not (_SCRIPTS / "sprechtext.py").is_file():  # pragma: no cover — Image ohne scripts/
    pytest.skip("scripts/doku-videos fehlt", allow_module_level=True)

_spec = importlib.util.spec_from_file_location("sprechtext", _SCRIPTS / "sprechtext.py")
st = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = st  # die Datenklasse darin sucht ihr Modul dort
_spec.loader.exec_module(st)

# Sprachstücke und Drehbücher liegen in docs/hilfe/videos/ und sind nicht
# öffentlich (Nutzungsbedingungen des Sprachdienstes). Ohne sie gibt es hier
# nichts zu prüfen.
if not st.ablage().is_dir():  # pragma: no cover — öffentliches Repo
    pytest.skip("docs/hilfe/videos/sprache fehlt (nicht öffentlich)", allow_module_level=True)

VIDEOS = st.videos()


def _marken(text: str, je_sekunde: float = 15.0) -> dict:
    """Erfundene Zeitmarken: jedes Zeichen gleich lang."""
    beginn = [i / je_sekunde for i in range(len(text))]
    return {"zeichen": list(text), "beginn": beginn, "ende": [b + 1 / je_sekunde for b in beginn]}


def _szene(text: str) -> "st.Szene":
    return st.Szene("x", "Einblendung", text, text)


def test_there_is_a_spoken_video():
    assert "lehrkraefte-ki-aufraeumen" in VIDEOS
    assert not {"stimme", "aussprache"} & set(VIDEOS)


@pytest.mark.parametrize("video", VIDEOS)
def test_texts_match_script_and_app(video):
    szenen = st.szenen(video)
    assert szenen and all(len(s.sprechtext) <= st.MAX_ZEICHEN for s in szenen)
    # Das Video ist in der App als gesprochen markiert (Hinweis „KI-generiert“).
    assert any(v.name == video and v.ai_voice for v in help_svc.VIDEOS)
    # Drehbuch und Textdatei tragen dieselben Einblendungen in derselben Reihenfolge.
    drehbuch = (help_svc.HELP_DIR / "videos" / f"{video}-drehbuch.md").read_text(encoding="utf-8")
    zeilen = [z.split("|") for z in drehbuch.splitlines() if re.match(r"\|\s*\d+\s*\|", z)]
    einblendungen = [z[3].strip() for z in zeilen if z[3].strip() not in ("–", "-")]
    assert einblendungen == [s.einblendung for s in szenen]
    assert [z[4].strip() for z in zeilen if z[3].strip() not in ("–", "-")] == [s.sprechtext for s in szenen]


def test_every_scene_has_its_clip_and_nothing_is_left_over():
    cfg = st.stimme()
    assert cfg["stimme"], "in texte/stimme.json ist keine Stimme gewählt"
    gebraucht = set()
    for video in VIDEOS:
        for s in st.szenen(video):
            if not s.sprechtext:
                continue
            teil = st.stueck(s, cfg)
            assert teil, f"{video}/{s.id}: Sprachstück fehlt (sprache.py laufen lassen)"
            ton, angaben = teil
            gebraucht.add(ton.stem)
            assert angaben["gesendet"] == st.gesendet(s.sprechtext)
            assert len(angaben["zeichen"]) == len(angaben["beginn"]) == len(angaben["ende"])
            assert 0.5 < angaben["laenge"] < 20
            # Die echten Zeitmarken ergeben Untertitel ohne Marken, in zeitlicher Folge.
            teile = st.untertitel(s, angaben)
            assert teile and all("[" not in text for *_, text in teile)
            assert all(a < b for a, b, _ in teile)
            assert all(teile[i][1] <= teile[i + 1][0] for i in range(len(teile) - 1))
            assert "".join(t for *_, t in teile).replace(" ", "") == st._MARKE.sub("", s.untertitel).replace(" ", "")
    vorhanden = {p.stem for p in st.ablage().iterdir() if p.suffix in (".mp3", ".json")}
    assert vorhanden == gebraucht


def test_clip_name_depends_on_text_voice_and_settings():
    cfg = st.stimme()
    a = st.kennung("Hallo.", cfg, "stimme-1")
    assert a == st.kennung("Hallo.", cfg, "stimme-1") and len(a) == 16
    assert a != st.kennung("Hallo!", cfg, "stimme-1")
    assert a != st.kennung("Hallo.", cfg, "stimme-2")
    anders = {**cfg, "einstellungen": {**cfg["einstellungen"], "style": 0.1}}
    assert a != st.kennung("Hallo.", anders, "stimme-1")


def test_pronunciation_replaces_whole_words_only():
    regeln = [("IServ", "Ei Sörf"), ("HTMLShare", "H T M L Share")]
    assert st.gesendet("HTMLShare und IServ.", regeln) == "H T M L Share und Ei Sörf."
    assert st.gesendet("IServer bleibt.", regeln) == "IServer bleibt."


def test_captions_one_per_sentence_without_tags():
    text = "[excited] Erster Satz mit einigen Wörtern darin. [laughs] Zweiter Satz mit einigen Wörtern darin. [laughs]"
    teile = st.untertitel(_szene(text), _marken(text))
    assert [t for *_, t in teile] == [
        "Erster Satz mit einigen Wörtern darin.",
        "Zweiter Satz mit einigen Wörtern darin.",
    ]
    # Der erste Untertitel beginnt nach der Marke, der zweite nach dem Lachen.
    assert teile[0][0] == pytest.approx(len("[excited] ") / 15, abs=0.02)
    assert teile[1][0] == pytest.approx(text.index("Zweiter") / 15, abs=0.02)
    assert teile[0][1] < teile[1][0]


def test_captions_follow_sentences_when_spelling_differs():
    szene = _szene("HTMLShare räumt gründlich für dich auf. Danach ist wirklich alles sortiert.")
    laut = st.gesendet(szene.sprechtext, [("HTMLShare", "H T M L Share")])
    teile = st.untertitel(szene, _marken(laut))
    assert [t for *_, t in teile] == [
        "HTMLShare räumt gründlich für dich auf.",
        "Danach ist wirklich alles sortiert.",
    ]
    assert teile[1][0] == pytest.approx(laut.index("Danach") / 15, abs=0.02)


def test_short_sentences_join_and_long_ones_split():
    kurz = "Bäm! Deine Seiten liegen sauber in Ordnern."
    assert [t for *_, t in st.untertitel(_szene(kurz), _marken(kurz))] == [kurz]
    lang = ("Wenn du viele Seiten hast und nicht mehr weißt, wo was liegt, "
            "dann hilft dir der Assistent beim Sortieren in Ordner.")
    teile = st.untertitel(_szene(lang), _marken(lang))
    assert len(teile) == 2 and all(len(t) <= 2 * st.ZEILE for *_, t in teile)
    assert teile[0][2].endswith(",") and teile[1][2].startswith("dann")
    assert all(len(z) <= st.ZEILE + 3 for *_, t in teile for z in st.umbruch(t).split("\n"))


def test_no_api_key_in_the_repo():
    muster = re.compile(r"sk_[0-9a-f]{20,}")
    dateien = [p for p in _SCRIPTS.rglob("*") if p.suffix in (".py", ".json", ".md", ".html")]
    dateien += list(st.ablage().glob("*.json"))
    assert dateien
    for p in dateien:
        assert not muster.search(p.read_text(encoding="utf-8")), p.name
    for p in st.ablage().glob("*.json"):
        assert set(json.loads(p.read_text(encoding="utf-8"))) >= {"text", "gesendet", "laenge", "zeichen"}
