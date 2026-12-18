"""Sprechtexte der Erklärvideos: laden, Aussprache anwenden, Sprachstücke finden.

Gemeinsam für ``sprache.py`` (erzeugt die Sprachstücke bei ElevenLabs),
``aufnahme.py`` (eine Szene dauert mindestens so lange wie ihr Sprachstück)
und ``schnitt.py`` (mischt die Stimme ein, schreibt die Untertitel). Nur
Standardbibliothek, läuft auch im Playwright-Container.

Dateien unter ``texte/``:

- ``<video>.json``    je Szene ``id``, ``einblendung``, ``sprechtext`` und,
                      nur wenn er abweichen soll, ``untertitel``
- ``stimme.json``     Stimme, Modell, Einstellungen, Tonformat
- ``aussprache.json`` Liste ``[{"schrift": …, "laut": …}]``: wie ein Wort
                      gesprochen wird, wenn die Schreibweise falsch klingt

Ein Sprachstück heißt nach dem Hash aus gesendetem Text, Stimme, Modell,
Einstellungen und Tonformat. Ändert sich nichts davon, bleibt das Stück.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEXTE = HERE / "texte"
MAX_ZEICHEN = 160  # Sprechtext je Szene
VORLAUF = 0.4  # so viel später als die Einblendung setzt die Stimme ein
SATZZEICHEN = ".?!:"


def ablage() -> Path:
    """Ordner der Sprachstücke (``DOKU_SPRACHE`` setzt ihn im Container)."""
    env = os.environ.get("DOKU_SPRACHE")
    return Path(env) if env else HERE.parents[1] / "docs" / "hilfe" / "videos" / "sprache"


@dataclass(frozen=True)
class Szene:
    id: str
    einblendung: str
    sprechtext: str
    untertitel: str


def _lies(name: str):
    return json.loads((TEXTE / name).read_text(encoding="utf-8"))


def videos() -> list[str]:
    """Namen aller Videos mit Textdatei."""
    fest = {"stimme", "aussprache"}
    return sorted(p.stem for p in TEXTE.glob("*.json") if p.stem not in fest)


def szenen(video: str) -> list[Szene]:
    """Die Szenen eines Videos in der Reihenfolge der Textdatei."""
    out: list[Szene] = []
    for raw in _lies(f"{video}.json")["szenen"]:
        text = (raw.get("sprechtext") or "").strip()
        s = Szene(raw["id"], raw["einblendung"].strip(), text, (raw.get("untertitel") or text).strip())
        if not s.id or not s.einblendung:
            raise ValueError(f"{video}: Szene ohne id oder Einblendung")
        if any(s.id == o.id for o in out):
            raise ValueError(f"{video}: Szene „{s.id}“ steht doppelt")
        if len(s.sprechtext) > MAX_ZEICHEN:
            raise ValueError(f"{video}/{s.id}: Sprechtext hat {len(s.sprechtext)} Zeichen (höchstens {MAX_ZEICHEN})")
        out.append(s)
    return out


def stimme() -> dict:
    return _lies("stimme.json")


def aussprache() -> list[tuple[str, str]]:
    """Ersatz-Schreibweisen, die längste zuerst."""
    regeln = [(r["schrift"], r["laut"]) for r in _lies("aussprache.json")]
    for schrift, laut in regeln:
        if any(z in laut for z in SATZZEICHEN + ","):
            # Die Untertitel ordnen Sätze über die Satzzeichen zu (schnitt.py).
            raise ValueError(f"Aussprache „{schrift}“: Sprechweise darf keine Satzzeichen enthalten")
    return sorted(regeln, key=lambda r: len(r[0]), reverse=True)


def gesendet(text: str, regeln: list[tuple[str, str]] | None = None) -> str:
    """Der Text, wie er an ElevenLabs geht: ganze Wörter nach der Liste ersetzt."""
    for schrift, laut in aussprache() if regeln is None else regeln:
        text = re.sub(rf"(?<!\w){re.escape(schrift)}(?!\w)", laut, text)
    return text


def kennung(text: str, cfg: dict, stimme_id: str) -> str:
    """Hash eines Sprachstücks; ``text`` ist der gesendete Text."""
    teile = {
        "text": text,
        "stimme": stimme_id,
        "modell": cfg["modell"],
        "sprache": cfg.get("sprache"),
        "tonformat": cfg["tonformat"],
        "startwert": cfg.get("startwert"),
        "einstellungen": cfg["einstellungen"],
    }
    roh = json.dumps(teile, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(roh).hexdigest()[:16]


def stueck(szene: Szene, cfg: dict | None = None) -> tuple[Path, dict] | None:
    """Tondatei und Angaben zum Sprachstück einer Szene — oder ``None``.

    ``None`` heißt: kein Sprechtext, keine Stimme gewählt oder noch nicht
    erzeugt. Aufnahme und Schnitt laufen dann für diese Szene wie ohne Stimme.
    """
    cfg = cfg or stimme()
    if not szene.sprechtext or not cfg.get("stimme"):
        return None
    name = kennung(gesendet(szene.sprechtext), cfg, cfg["stimme"]["id"])
    ton, angaben = ablage() / f"{name}.mp3", ablage() / f"{name}.json"
    if not ton.is_file() or not angaben.is_file():
        return None
    return ton, json.loads(angaben.read_text(encoding="utf-8"))


# --- Untertitel -----------------------------------------------------------------

ZEILE = 42  # Zeichen je Zeile, höchstens zwei Zeilen
MIN_DAUER = 1.2  # so lange steht ein Untertitel mindestens, wenn Platz ist
NACHHALL = 0.4  # der letzte Untertitel eines Sprachstücks bleibt kurz stehen
_MARKE = re.compile(r"\[[^\]]*\]\s*")  # Marken wie [laughs] gehören nicht in den Untertitel


def _saetze(text: str) -> list[tuple[int, int]]:
    """Grenzen der Sätze als (Anfang, Ende) im Text; Ende ist ausschließend."""
    out, start = [], 0
    for m in re.finditer(r"[.?!]+(?=\s|$)", text):
        out.append((start, m.end()))
        start = m.end()
    if text[start:].strip():
        out.append((start, len(text)))
    return [(a + len(text[a:b]) - len(text[a:b].lstrip()), b) for a, b in out]


def _komma(text: str) -> int | None:
    """Stelle nach dem Komma, das der Mitte am nächsten liegt."""
    stellen = [m.end() for m in re.finditer(r",(?=\s)", text)]
    return min(stellen, key=lambda i: abs(i - len(text) / 2)) if stellen else None


def umbruch(text: str) -> str:
    """Auf zwei Zeilen verteilen, wenn der Text nicht in eine passt."""
    if len(text) <= ZEILE:
        return text
    luecken = [m.start() for m in re.finditer(" ", text)]
    if not luecken:
        return text
    i = min(luecken, key=lambda i: abs(i - len(text) / 2))
    return text[:i] + "\n" + text[i + 1:]


def untertitel(szene: Szene, angaben: dict) -> list[tuple[float, float, str]]:
    """Untertitel eines Sprachstücks: (Beginn, Ende, Text), Zeiten ab Beginn des Stücks.

    Ein Untertitel je Satz. Sätze, die kürzer als ``MIN_DAUER`` gesprochen
    werden, rücken zum Nachbarn; was länger als zwei Zeilen ist, wird am
    Komma geteilt. Die Zeiten kommen aus den Zeitmarken je Zeichen. Zugeordnet
    wird über die Reihenfolge der Sätze, weil der gesendete Text anders
    geschrieben sein kann als der Untertitel (Aussprache, Marken).
    """
    zeichen, beginn, ende = angaben["zeichen"], angaben["beginn"], angaben["ende"]
    laut = "".join(zeichen)
    schrift = _MARKE.sub("", szene.untertitel).strip()
    ganz = [(beginn[0], ende[-1], schrift)]
    if len(laut) != len(zeichen):  # eine Marke je Zeichen, sonst stimmt der Index nicht
        return ganz

    def spanne(a: int, b: int) -> tuple[float, float]:
        """Zeit des Abschnitts laut[a:b], ohne Marken und Leerraum am Rand."""
        stumm = [False] * len(laut)
        for m in _MARKE.finditer(laut):
            stumm[m.start():m.end()] = [True] * (m.end() - m.start())
        idx = [i for i in range(a, b) if not stumm[i] and not laut[i].isspace()]
        return (beginn[idx[0]], ende[idx[-1]]) if idx else (beginn[a], ende[b - 1])

    # Marken ausblenden (gleich lang), damit ein „[laughs]“ am Ende kein eigener Satz wird.
    s_laut = _saetze(_MARKE.sub(lambda m: " " * len(m.group()), laut))
    s_schrift = _saetze(schrift)
    if not s_laut or len(s_laut) != len(s_schrift):
        return ganz
    teile = [[*spanne(a, b), schrift[c:d], laut[a:b], a] for (a, b), (c, d) in zip(s_laut, s_schrift)]

    # Zu lange Sätze am Komma teilen (das n-te Komma im Untertitel ist das n-te im gesendeten Text).
    lang: list[list] = []
    for t0, t1, text, roh, a in teile:
        k = _komma(text) if len(text) > 2 * ZEILE else None
        n = text[:k].count(",") if k else 0
        stellen = [m.end() for m in re.finditer(r",", _MARKE.sub(lambda m: " " * len(m.group()), roh))]
        if k and n <= len(stellen):
            schnitt = a + stellen[n - 1]
            lang.append([*spanne(a, schnitt), text[:k].strip(), "", a])
            lang.append([*spanne(schnitt, a + len(roh)), text[k:].strip(), "", schnitt])
        else:
            lang.append([t0, t1, text, roh, a])

    # Kurz gesprochene Sätze zum Nachbarn rücken, solange zwei Zeilen reichen.
    kurz = True
    while kurz and len(lang) > 1:
        kurz = False
        for i, (t0, t1, text, *_ ) in enumerate(lang):
            if t1 - t0 >= MIN_DAUER:
                continue
            j = i + 1 if i + 1 < len(lang) else i - 1
            lo, hi = min(i, j), max(i, j)
            neu = lang[lo][2] + " " + lang[hi][2]
            if len(neu) > 2 * ZEILE:
                continue
            lang[lo:hi + 1] = [[lang[lo][0], lang[hi][1], neu, "", lang[lo][4]]]
            kurz = True
            break

    out = []
    for i, (t0, t1, text, *_ ) in enumerate(lang):
        bis = lang[i + 1][0] - 0.05 if i + 1 < len(lang) else t1 + NACHHALL
        out.append((round(t0, 2), round(max(bis, t0 + 0.3), 2), text))
    return out
