"""Sprachstücke der Erklärvideos bei ElevenLabs erzeugen.

    sprache.py <video>                 fehlende Sprachstücke erzeugen
    sprache.py <video> --probe         nur zeigen, was erzeugt würde
    sprache.py <video> --stimmprobe sortieren,ordner --aus out/stimmprobe
                                       dieselben Szenen mit jeder Stimme aus
                                       ``kandidaten`` (für die Wahl der Stimme)
    sprache.py --aufraeumen            Stücke löschen, die kein Video braucht

Der Schlüssel kommt nur aus der Umgebung (``ELEVENLABS_API_KEY``) und wird
nie ausgegeben. Texte, Stimme und Einstellungen stehen unter ``texte/``
(siehe ``sprechtext.py``). Die Stücke liegen unter
``docs/hilfe/videos/sprache/`` als ``<hash>.mp3`` und ``<hash>.json``
(gesendeter Text, Länge, Zeitmarken je Zeichen). Was schon da ist, wird
nicht neu erzeugt und kostet nichts.

Es gehen nur die Sprechtexte hinaus — keine Namen, keine echten Daten.
"""
from __future__ import annotations

import argparse
import base64
import datetime
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

import sprechtext as st

API = "https://api.elevenlabs.io/v1/text-to-speech/{stimme}/with-timestamps?output_format={format}"
GRENZE = 3000  # Zeichen je Lauf ohne --ja


def abruf(text: str, stimme_id: str, cfg: dict, key: str) -> tuple[bytes, dict, str]:
    """Ton, Zeitmarken je Zeichen und die berechneten Credits."""
    body = {
        "text": text,
        "model_id": cfg["modell"],
        "voice_settings": cfg["einstellungen"],
    }
    if cfg.get("startwert") is not None:
        body["seed"] = cfg["startwert"]
    # Die Sprachangabe ist bei den „multilingual“-Modellen nicht erlaubt.
    if cfg.get("sprache") and "multilingual" not in cfg["modell"]:
        body["language_code"] = cfg["sprache"]
    req = urllib.request.Request(
        API.format(stimme=stimme_id, format=cfg["tonformat"]),
        data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"xi-api-key": key, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as res:
            data = json.load(res)
            kosten = res.headers.get("character-cost", "?")
    except urllib.error.HTTPError as exc:
        # Nur Status und Antworttext; Kopfzeilen der Anfrage nie ausgeben.
        raise SystemExit(f"ElevenLabs: {exc.code} {exc.read().decode('utf-8', 'replace')[:400]}") from None
    marken = data.get("alignment") or {}
    if not marken.get("characters"):
        raise SystemExit("ElevenLabs hat keine Zeitmarken geliefert.")
    return base64.b64decode(data["audio_base64"]), marken, kosten


def laenge(ton: Path, marken: dict) -> float:
    """Länge in Sekunden: gemessen mit ffprobe, sonst aus den Zeitmarken."""
    if shutil.which("ffprobe"):
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(ton)],
            capture_output=True, text=True, check=False,
        ).stdout.strip()
        if out:
            return round(float(out), 2)
    return round(marken["character_end_times_seconds"][-1] + 0.2, 2)


def offen(video: str, cfg: dict) -> list[tuple[st.Szene, str, str]]:
    """Szenen ohne Sprachstück: (Szene, gesendeter Text, Hash)."""
    out = []
    for s in st.szenen(video):
        if not s.sprechtext:
            continue
        text = st.gesendet(s.sprechtext)
        name = st.kennung(text, cfg, cfg["stimme"]["id"])
        if not (st.ablage() / f"{name}.mp3").is_file() or not (st.ablage() / f"{name}.json").is_file():
            out.append((s, text, name))
    return out


def erzeugen(video: str, cfg: dict, probe: bool, ja: bool) -> int:
    if not cfg.get("stimme"):
        print("In texte/stimme.json ist noch keine Stimme gewählt.")
        return 1
    fehlt = offen(video, cfg)
    zeichen = sum(len(text) for _, text, _ in fehlt)
    print(f"{video}: {len(fehlt)} Sprachstücke fehlen, {zeichen} Zeichen, Stimme {cfg['stimme']['name']}")
    if probe or not fehlt:
        for s, text, name in fehlt:
            print(f"  {s.id:<14} {len(text):>4}  {name}")
        return 0
    if zeichen > GRENZE and not ja:
        print(f"Mehr als {GRENZE} Zeichen in einem Lauf: mit --ja bestätigen.")
        return 1
    key = _key()
    st.ablage().mkdir(parents=True, exist_ok=True)
    for s, text, name in fehlt:
        ton_bytes, marken, kosten = abruf(text, cfg["stimme"]["id"], cfg, key)
        ton = st.ablage() / f"{name}.mp3"
        ton.write_bytes(ton_bytes)
        angaben = {
            "text": s.sprechtext,
            "gesendet": text,
            "stimme": cfg["stimme"],
            "modell": cfg["modell"],
            "einstellungen": cfg["einstellungen"],
            "tonformat": cfg["tonformat"],
            "laenge": laenge(ton, marken),
            "zeichen": marken["characters"],
            "beginn": marken["character_start_times_seconds"],
            "ende": marken["character_end_times_seconds"],
            "erzeugt": datetime.date.today().isoformat(),
        }
        (st.ablage() / f"{name}.json").write_text(
            json.dumps(angaben, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"  {s.id:<14} {angaben['laenge']:>5.1f} s  {kosten} Credits  {name}")
    return 0


def stimmprobe(video: str, cfg: dict, ids: list[str], aus: Path) -> int:
    alle = {s.id: s for s in st.szenen(video)}
    fehlt = [i for i in ids if i not in alle]
    if fehlt:
        print(f"Unbekannte Szenen: {', '.join(fehlt)}")
        return 1
    text = st.gesendet(" ".join(alle[i].sprechtext for i in ids))
    key = _key()
    aus.mkdir(parents=True, exist_ok=True)
    for nr, kandidat in enumerate(cfg["kandidaten"], 1):
        ton_bytes, marken, kosten = abruf(text, kandidat["id"], cfg, key)
        ton = aus / f"{nr}-{kandidat['name'].lower()}.mp3"
        ton.write_bytes(ton_bytes)
        print(f"  {ton.name:<20} {laenge(ton, marken):>5.1f} s  {kosten} Credits")
    return 0


def aufraeumen(cfg: dict) -> int:
    if not cfg.get("stimme") or not st.ablage().is_dir():
        print("Nichts aufzuräumen.")
        return 0
    gebraucht = {
        st.kennung(st.gesendet(s.sprechtext), cfg, cfg["stimme"]["id"])
        for video in st.videos() for s in st.szenen(video) if s.sprechtext
    }
    weg = [p for p in st.ablage().iterdir() if p.suffix in (".mp3", ".json") and p.stem not in gebraucht]
    for p in weg:
        p.unlink()
    print(f"{len(weg)} Dateien gelöscht, {len(gebraucht)} Sprachstücke bleiben.")
    return 0


def _key() -> str:
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key:
        raise SystemExit("ELEVENLABS_API_KEY fehlt in der Umgebung.")
    return key


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("video", nargs="?")
    ap.add_argument("--probe", action="store_true", help="nichts abrufen, nur zeigen")
    ap.add_argument("--ja", action="store_true", help=f"mehr als {GRENZE} Zeichen in einem Lauf erlauben")
    ap.add_argument("--stimmprobe", metavar="SZENEN", help="Szenen (mit Komma) für die Wahl der Stimme")
    ap.add_argument("--aus", type=Path, default=Path("out/stimmprobe"), help="Ziel der Stimmproben")
    ap.add_argument("--aufraeumen", action="store_true")
    args = ap.parse_args()
    cfg = st.stimme()
    if args.aufraeumen:
        return aufraeumen(cfg)
    if not args.video:
        ap.error("Name des Videos fehlt")
    if args.stimmprobe:
        return stimmprobe(args.video, cfg, [i.strip() for i in args.stimmprobe.split(",")], args.aus)
    return erzeugen(args.video, cfg, args.probe, args.ja)


if __name__ == "__main__":
    sys.exit(main())
