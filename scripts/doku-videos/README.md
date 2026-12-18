# Erklärvideos für die Hilfe

Kurze Videos (höchstens 4 Minuten) unter `docs/hilfe/videos/`: `<name>.mp4`,
`<name>-poster.jpg`, `<name>.de.vtt`. Welche Videos die App kennt, steht in
`VIDEOS` in `app/services/help.py`: je Zielgruppe der Überblick (`lehrkraefte`,
`admin`) und für Lehrkräfte zusätzlich `lehrkraefte-ki` („Seite mit KI bauen“,
oben auf der Hilfeseite „KI“) und `lehrkraefte-ki-aufraeumen` („Mit KI sortieren
und aufräumen“, oben auf der Hilfeseite „Ordner und Tags“). Die App liefert sie selbst aus
(`/hilfe/videos/…`, die Lehrkräfte-Videos bei eingeschaltetem Schalter auch
unter `/info/video/<name>`).

| Datei | Zweck |
|---|---|
| `docs/hilfe/videos/<name>-drehbuch.md` | Szenen, Dauer, Einblendetexte |
| `ki-chat.html`, `ki-quiz.html` | Nachgestellter KI-Chat und seine „Antwort“ für `lehrkraefte-ki` und `lehrkraefte-ki-aufraeumen` (keine echte KI, keine Marke; gehört nicht zur App). Auch das Bild `ki-5.png` kommt daraus. |
| `schulserver.html` | Nachgestellte Verwaltung eines Schulservers für `admin-iserv` (keine echte Software, keine Marke; gehört nicht zur App). Auch die Bilder `iserv-einrichten-*.png` kommen daraus. |
| `aufnahme.py` | Playwright nimmt die Szenen im Demo-Stack auf (1920×1080, Einblendungen, sichtbarer Mauszeiger) |
| `schnitt.py` | ffmpeg setzt Einspieler, Aufnahme, Musik und Sprecherstimme zusammen, schreibt Vorschaubild und Untertitel |
| `docs/hilfe/videos/musik/` | Musikstück und `LIZENZ.txt` |
| `texte/<name>.json` | Nur bei Videos mit Sprecherstimme: je Szene `id`, `einblendung`, `sprechtext` |
| `texte/stimme.json`, `texte/aussprache.json` | Stimme, Modell und Einstellungen bei ElevenLabs; Ersatz-Schreibweisen für Wörter, die falsch klingen |
| `sprechtext.py` | Liest die Texte, findet die Sprachstücke, teilt die Untertitel (für die drei Skripte) |
| `sprache.py` | Erzeugt die Sprachstücke bei ElevenLabs |
| `docs/hilfe/videos/sprache/` | Fertige Sprachstücke (`<hash>.mp3`, `<hash>.json`). Die App liefert sie nicht aus. |

Der **Einspieler** (Logo der Schule, App-Name, Zielgruppe) kommt aus der
zentralen Vorlage des Skills „app-hilfe-doku“
(`~/.claude/skills/app-hilfe-doku/assets/einspieler/`), damit alle Videos der
Schule gleich beginnen. Die Vorlage gehört nicht in dieses Repo und wird hier
nicht geändert.

## Ablauf

Voraussetzung ist der Demo-Stack aus `scripts/doku-screenshots/README.md` —
nur erfundene Daten, nie eine echte Instanz.

0. **Sprachstücke** (nur bei Videos mit Sprecherstimme, siehe unten) müssen
   vor der Aufnahme da sein: Die Aufnahme hält jede Szene so lange, wie ihr
   Sprachstück dauert.

1. **Aufnehmen** (im Ordner des Demo-Stacks):

   ```sh
   DOKU=$(docker compose exec -T -e PYTHONPATH=/app app python - \
     < scripts/doku-screenshots/prep.py | grep '^DOKU ' | cut -c6-)
   docker run --rm --network host --entrypoint python \
     -e DOKU_JSON="$DOKU" -e LANG=de_DE.UTF-8 -e LC_ALL=de_DE.UTF-8 -e LANGUAGE=de \
     -e PYTHONPATH=/scripts/doku-screenshots \
     -v "$PWD/scripts:/scripts:ro" -v "$PWD/out:/out" \
     htmlshare-doku-renderer:local /scripts/doku-videos/aufnahme.py
   ```

   Ergebnis: `out/video/<bereich>.webm` und `<bereich>.json` (Zeitmarken der
   Einblendungen). Ein Video einzeln: `… aufnahme.py lehrkraefte-ki`.

   Für ein Video mit Sprecherstimme sieht der Container die Sprachstücke über
   zwei Zusätze im Aufruf:

   ```sh
     -e DOKU_SPRACHE=/sprache -v "$PWD/docs/hilfe/videos/sprache:/sprache:ro"    ```

2. **Einspieler** je Zielgruppe mit der zentralen Vorlage erzeugen:

   ```sh
   ~/.claude/skills/app-hilfe-doku/assets/einspieler/einspieler.sh \
     --app HTMLShare --zielgruppe "für Lehrkräfte" --aus out/einspieler-lehrkraefte.mp4
   ```

3. **Schneiden**:

   ```sh
   python3 scripts/doku-videos/schnitt.py lehrkraefte --roh out/video \
     --einspieler out/einspieler-lehrkraefte.mp4 \
     --musik docs/hilfe/videos/musik/calm-piano-1.mp3 --ziel docs/hilfe/videos
   ```

4. **Prüfen:** Einzelbilder an mehreren Stellen ansehen (keine echten Daten,
   keine Fehlermeldungen, Texte lesbar), Länge höchstens 4:00, Datei unter
   etwa 60 MB.

Für `lehrkraefte-ki` und `lehrkraefte-ki-aufraeumen` gilt der Einspieler „für
Lehrkräfte“ (Schritt 2 wie beim Überblick, Schritt 3 mit dem Namen des Videos).
In `lehrkraefte-ki-aufraeumen` erledigt die Aufnahme das, was der Assistent
„tut“, über die API; ältere Versionen löscht sie nicht wirklich. Zwischenablage und KI-Chat sind in
dieser Aufnahme nachgestellt; das steht im Drehbuch.

Ändert sich für eine Zielgruppe etwas Sichtbares, das im Video vorkommt:
Drehbuch und `aufnahme.py` anpassen und das Video neu erzeugen.

## Sprecherstimme

`lehrkraefte-ki-aufraeumen` wird gesprochen (ElevenLabs, Stimme „Brian“). Die
anderen Videos haben keine Textdatei unter `texte/` und laufen wie bisher nur
mit Musik. Die App spricht ElevenLabs nie an; der Dienst wird nur hier beim
Erzeugen gebraucht. Unter dem Video steht in der App „Die Sprecherstimme ist
KI-generiert.“ (`ai_voice` in `VIDEOS`, `app/services/help.py`).

**Texte.** `texte/<name>.json` trägt je Szene die Einblendung und den
Sprechtext (geduzt, höchstens zwei kurze Sätze, höchstens 160 Zeichen, keine
Namen, keine echten Daten). `aufnahme.py` ruft die Szene mit `f.scene("<id>")`
auf. Der Sprechtext ist zugleich der Untertitel. `[excited]` und `[laughs]`
sind Marken für die Stimme: Sie werden nicht vorgelesen und stehen nicht im
Untertitel. Klingt ein Wort falsch, kommt es mit seiner Sprechweise in
`texte/aussprache.json`; im Untertitel bleibt die normale Schreibweise.

**Sprachstücke erzeugen.** Der Schlüssel liegt nur in der Umgebung, nie im
Repo:

```sh
set -a; . ~/doku-work/elevenlabs.env; set +a
python3 scripts/doku-videos/sprache.py lehrkraefte-ki-aufraeumen --probe   # zeigt, was fehlt
python3 scripts/doku-videos/sprache.py lehrkraefte-ki-aufraeumen           # erzeugt es
python3 scripts/doku-videos/sprache.py --aufraeumen                        # löscht, was kein Video mehr braucht
```

Ein Stück heißt nach dem Hash aus gesendetem Text, Stimme, Modell und
Einstellungen. Was schon da ist, wird nicht neu erzeugt und kostet nichts.
Dieselbe Eingabe klingt bei ElevenLabs nicht jedes Mal gleich; deshalb liegen
die Stücke im Repo. Mit `--stimmprobe sortieren,ordner --aus out/stimmprobe`
entstehen dieselben Szenen mit jeder Stimme aus `kandidaten` in
`texte/stimme.json`.

**Danach** wie oben aufnehmen (mit den zwei Zusätzen) und schneiden.
`schnitt.py` legt jedes Stück 0,4 Sekunden nach der Einblendung seiner Szene,
senkt die Musik unter der Stimme auf ein Drittel und schreibt die Untertitel
aus dem Sprechtext. Ändert sich ein Satz: Sprachstück neu erzeugen, neu
aufnehmen, neu schneiden.

An ElevenLabs gehen nur die Sprechtexte. Sie bleiben dort im Verlauf des
Kontos.
