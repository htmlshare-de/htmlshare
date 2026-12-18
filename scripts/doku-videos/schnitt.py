"""Aus Rohaufnahme, Einspieler und Musik das fertige Erklärvideo schneiden.

    python3 schnitt.py <bereich> --roh out/video --einspieler einspieler.mp4 \
        --musik docs/hilfe/videos/musik/calm-piano-1.mp3 --ziel docs/hilfe/videos

Braucht ffmpeg. Schreibt ``<bereich>.mp4`` (H.264 + AAC, ``+faststart``),
``<bereich>-poster.jpg`` und ``<bereich>.de.vtt``. Erneut ausführbar.

Gibt es zu den Szenen der Aufnahme Sprachstücke (``sprache.py``, Texte unter
``texte/``), kommt die Sprecherstimme dazu: Jedes Stück beginnt kurz nach der
Einblendung seiner Szene, die Musik wird darunter leiser, und die Untertitel
tragen den gesprochenen Text. Ohne Sprachstücke entsteht ein Video nur mit
Musik, und die Untertitel sind die Einblendungen.

Der Einspieler kommt aus der zentralen Vorlage des Skills „app-hilfe-doku“
(``~/.claude/skills/app-hilfe-doku/assets/einspieler/einspieler.sh``), damit
alle Videos der Schule gleich beginnen. Einen Abspann gibt es nicht: Bild und
Musik blenden am Ende aus.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import sprechtext

INTRO = 4.5  # Länge des Einspielers
BLEND = 0.6  # Überblendung Einspieler → Aufnahme
FADE_OUT = 1.2
MUSIC_VOLUME = 0.22
MUSIC_UNDER_VOICE = 1 / 3  # Anteil der Musik, solange gesprochen wird
DUCK_DOWN, DUCK_UP = 0.3, 0.5  # so weich geht die Musik hinunter und wieder hinauf
VOICE_MEAN_DB = -21.0  # jedes Sprachstück wird auf diese mittlere Lautstärke gebracht
VOICE_GAIN_MAX = 6.0  # … aber höchstens um so viele dB verändert
MAX_SECONDS = 240


def stamp(seconds: float) -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{ms:03d}"


def voice_gain(clip: Path) -> float:
    """Verstärkung in dB, die das Sprachstück auf ``VOICE_MEAN_DB`` bringt."""
    log = subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostats", "-i", str(clip), "-af", "volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True,
    ).stderr
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", log)
    if not mean:
        return 0.0
    return max(-VOICE_GAIN_MAX, min(VOICE_GAIN_MAX, VOICE_MEAN_DB - float(mean.group(1))))


def voices(bereich: str, cues: list[dict], offset: float) -> list[dict]:
    """Sprachstücke der Szenen: Datei, Beginn im fertigen Video, Länge, Untertitel."""
    if bereich not in sprechtext.videos():
        return []
    szenen = {s.id: s for s in sprechtext.szenen(bereich)}
    out = []
    for cue in cues:
        szene = szenen.get(cue.get("id", ""))
        teil = sprechtext.stueck(szene) if szene else None
        if not teil:
            continue
        ton, angaben = teil
        start = cue["start"] + offset + sprechtext.VORLAUF
        out.append({
            "id": szene.id, "file": ton, "start": start, "length": angaben["laenge"],
            "captions": [(start + a, start + b, text) for a, b, text in sprechtext.untertitel(szene, angaben)],
        })
    return out


def music_volume(spoken: list[dict]) -> str:
    """Lautstärke der Musik als ffmpeg-Ausdruck: leiser, solange gesprochen wird."""
    if not spoken:
        return str(MUSIC_VOLUME)
    ramps = [
        f"clip((t-{v['start'] - DUCK_DOWN:.2f})/{DUCK_DOWN},0,1)"
        f"*clip(({v['start'] + v['length'] + DUCK_UP:.2f}-t)/{DUCK_UP},0,1)"
        for v in spoken
    ]
    return f"'{MUSIC_VOLUME}*(1-{1 - MUSIC_UNDER_VOICE:.3f}*min(1,{'+'.join(ramps)}))':eval=frame"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("bereich")
    ap.add_argument("--roh", required=True, type=Path)
    ap.add_argument("--einspieler", required=True, type=Path)
    ap.add_argument("--musik", required=True, type=Path)
    ap.add_argument("--ziel", required=True, type=Path)
    args = ap.parse_args()

    meta = json.loads((args.roh / f"{args.bereich}.json").read_text(encoding="utf-8"))
    start, duration = float(meta["start"]), float(meta["duration"])
    total = INTRO + duration - BLEND
    if total > MAX_SECONDS:
        print(f"Zu lang: {total:.0f} s (höchstens {MAX_SECONDS} s). Drehbuch kürzen.")
        return 1
    args.ziel.mkdir(parents=True, exist_ok=True)
    video = args.ziel / f"{args.bereich}.mp4"
    offset = INTRO - BLEND
    spoken = voices(args.bereich, meta["cues"], offset)

    filters = (
        # xfade braucht auf beiden Seiten feste Bildrate und gleiche Zeitbasis.
        f"[1:v]setpts=PTS-STARTPTS,scale=1920:1080:flags=lanczos,fps=30,format=yuv420p,settb=AVTB[rec];"
        f"[0:v]setpts=PTS-STARTPTS,fps=30,format=yuv420p,settb=AVTB[in];"
        f"[in][rec]xfade=transition=fade:duration={BLEND}:offset={INTRO - BLEND},"
        f"fade=t=out:st={total - FADE_OUT:.2f}:d={FADE_OUT}[v];"
        f"[2:a]atrim=0:{total:.2f},asetpts=PTS-STARTPTS,aformat=sample_rates=44100:channel_layouts=stereo,"
        f"volume={music_volume(spoken)},"
        f"afade=t=in:d=1.5,afade=t=out:st={total - 3:.2f}:d=3[{'music' if spoken else 'a'}]"
    )
    voice_inputs: list[str] = []
    for i, v in enumerate(spoken):
        voice_inputs += ["-i", str(v["file"])]
        filters += (
            f";[{3 + i}:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={voice_gain(v['file']):.1f}dB,"
            f"adelay={int(round(v['start'] * 1000))}:all=1[v{i}]"
        )
    if spoken:
        # level=disabled: sonst zieht der Limiter die ganze Mischung auf Vollpegel hoch.
        filters += (
            ";[music]" + "".join(f"[v{i}]" for i in range(len(spoken)))
            + f"amix=inputs={len(spoken) + 1}:normalize=0:duration=first,alimiter=limit=0.89:level=disabled[a]"
        )
    subprocess.run(
        [
            "ffmpeg", "-y", "-loglevel", "error",
            "-i", str(args.einspieler),
            "-ss", f"{start:.2f}", "-t", f"{duration:.2f}", "-i", str(args.roh / f"{args.bereich}.webm"),
            "-stream_loop", "-1", "-i", str(args.musik),
            *voice_inputs,
            "-filter_complex", filters, "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-t", f"{total:.2f}",
            str(video),
        ],
        check=True,
    )
    # Vorschaubild: kurz nach dem Einspieler, mit der ersten Einblendung.
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{INTRO + 2.5:.2f}", "-i", str(video),
         "-frames:v", "1", "-vf", "scale=1280:-1", "-q:v", "3",
         str(args.ziel / f"{args.bereich}-poster.jpg")],
        check=True,
    )

    # Untertitel: der gesprochene Text; Szenen ohne Sprachstück behalten ihre Einblendung.
    by_id = {v["id"]: v for v in spoken}
    captions: list[tuple[float, float, str]] = []
    for cue in meta["cues"]:
        v = by_id.get(cue.get("id", ""))
        if v:
            captions += v["captions"]
        else:
            captions.append((cue["start"] + offset, cue.get("end", duration) + offset, cue["text"]))
    captions.sort()
    lines = ["WEBVTT", ""]
    for i, (start, end, text) in enumerate(captions, 1):
        if i < len(captions):
            end = min(end, captions[i][0] - 0.05)
        lines += [str(i), f"{stamp(start)} --> {stamp(min(end, total))}", sprechtext.umbruch(text), ""]
    (args.ziel / f"{args.bereich}.de.vtt").write_text("\n".join(lines), encoding="utf-8", newline="\n")

    size_mb = video.stat().st_size / 1_048_576
    print(f"{video}: {total:.0f} s, {size_mb:.1f} MB, {len(captions)} Untertitel, {len(spoken)} Sprachstücke")
    if size_mb > 60:
        print("Warnung: über 60 MB — crf erhöhen oder Drehbuch kürzen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
