# Bildschirmfotos für die Hilfe

Die Bilder unter `docs/hilfe/bilder/` entstehen automatisch aus einem
**Demo-Stack mit erfundenen Daten** — nie aus einer echten Instanz.

| Datei | Zweck |
|---|---|
| `compose.doku.yml` | Ergänzung für den Demo-Stack (kein Login-Limit, Port nur an 127.0.0.1) |
| `prep.py` | läuft im App-Container: richtet die Instanz ein, legt Demo-Konten unter `@demo.example.org` an, schaltet alle Funktionen ein, vergibt frische Zufallspasswörter |
| `material.py` | erfundene Beispielseiten und ein kleines SCORM-Paket |
| `aufnahmen.py` | läuft im Playwright-Container: legt Inhalte an und nimmt die Bilder auf |

Welche Bilder es gibt und was sie zeigen sollen, steht in
`docs/hilfe/bilder/<bereich>/aufnahmen.json`. Zu jedem Eintrag gehört in
`aufnahmen.py` eine gleichnamige Funktion (`freigaben-1.png` → `freigaben_1`).

## Demo-Stack einrichten (einmalig)

Auf einem Docker-Host in einem eigenen Ordner, mit dem Stand, den die Hilfe
beschreiben soll:

```sh
cp .env.example .env
```

In der `.env` setzen: `COMPOSE_PROJECT_NAME=htmlshare-doku`, `APP_PORT=18041`,
`COMPOSE_FILE=docker-compose.yml:scripts/doku-screenshots/compose.doku.yml`
und für `POSTGRES_PASSWORD`, `APP_SECRET`, `ENCRYPTION_KEY`, `RENDERER_TOKEN`
je einen Zufallswert (`python3 -c "import secrets; print(secrets.token_hex(32))"`).
Dann:

```sh
docker compose up -d --build
```

## Bilder aufnehmen

```sh
mkdir -p out && chmod 777 out
DOKU=$(docker compose exec -T -e PYTHONPATH=/app -e DOKU_EXPIRE=1 app python - \
  < scripts/doku-screenshots/prep.py | grep '^DOKU ' | cut -c6-)
docker run --rm --network host --entrypoint python \
  -e DOKU_JSON="$DOKU" -e LANG=de_DE.UTF-8 -e LC_ALL=de_DE.UTF-8 -e LANGUAGE=de \
  -e PYTHONPATH=/scripts/doku-screenshots \
  -v "$PWD/scripts:/scripts:ro" -v "$PWD/out:/out" \
  htmlshare-doku-renderer:local /scripts/doku-screenshots/aufnahmen.py
cp -r out/bilder/. docs/hilfe/bilder/
```

- Einzelne Bilder: Namensanfang anhängen, z. B. `… aufnahmen.py freigaben wartung-2`.
- `prep.py` bricht ab, wenn es ein Konto außerhalb von `@demo.example.org` gibt
  oder `share_host` auf etwas anderes als die Demo-Adresse zeigt.
- `DOKU_EXPIRE=1` setzt den Ablauf der Freigabe mit der Nummer 1 (Seite
  „Bruchrechnen – Übungsblatt“) in die Vergangenheit, damit die Seite
  „Freigaben“ auch ein rotes Etikett zeigt.
- `prep.py` legt zwei befristete Konten mit je zwei Seiten an: „Paul Kramer“
  läuft in zehn Tagen ab (rotes Banner), „Greta Sommer“ ist abgelaufen und
  gesperrt (Seite „Konto abgelaufen“, Kennzeichen in der Benutzerliste).
- `aufnahmen.py` legt die erfundene Seite „Klassenarbeit Europa – Lehrkraft“
  an. Der Datenschutz-Check hält sie für Material für Lehrkräfte; sie bleibt
  deshalb privat und dient den Bildern `ki-3` und `ki-4`.
- Die Bilder zu Gruppen (`gruppen-1`, `gruppen-2`, `gruppen-3`, `gruppen-4`, `benutzer-4`,
  `einladungscodes-3`) schalten die Gruppen ein, legen die Demo-Gruppen
  „Kollegium St. Beispiel“, „Fortbildung KI-Seiten“ und „Partnerschule
  Musterstadt“ an und schalten die Gruppen danach wieder aus. Alle anderen
  Bilder zeigen deshalb weiter eine Instanz ohne Gruppen.
- Die Bilder zu „Schutz je Gruppe“ (`konfiguration-6`, `gruppen-5`, `gruppen-6`,
  `haeufige-fragen-1`, `meldungen-1` bis `-3`, `freigaben-3`) stellen ihren
  Zustand selbst her und nehmen ihn zurück: Sperre einer Gruppe, Speichergrenze,
  Sperre der Freigabe „Dauerlink“. Die zwei Meldungen je Lauf werden am Ende
  abgewiesen und bleiben im Reiter „Erledigt“ der Demo-Instanz stehen.
- Für `konfiguration-5` legt `prep.py` bei jedem Lauf erfundene Einträge im
  Protokoll der Zugriffsgrenzen an (Adressen aus den Dokumentations-Netzen).
  Im Demo-Stack sind die Grenzen selbst abgeschaltet (`DISABLE_RATE_LIMIT`).
- Die Bilder zu Videos (`videos-1` bis `-4`) legen den Ordner „Videos“ mit dem
  erfundenen Video `demo-video.mp4` und der Seite „Der Wasserkreislauf“ an. Das
  Video ist eine mit ffmpeg erzeugte Texttafel, als **VP9 im MP4-Behälter**:
  Das Chromium des Aufnahme-Containers spielt kein H.264 ab.
- Die Bilder zu Mein Wissen (`mein-wissen-1` bis `-6`, `konfiguration-12`)
  legen die Hausregeln und Themen von Lena Berger bei jedem Lauf frisch an und
  einmal die Vorlage `quiz`. Den offenen Vorschlag schreibt ein kurzlebiges
  API-Token „KI-Assistent (Beispiel)“, das gleich danach widerrufen wird. Der
  Dialog „Als Vorlage verwenden“ und die Vorschau der Wissensblöcke werden
  nicht gespeichert. `update-info-wissen` legt das Bild der Update-Info unter
  `out/update/0.45.0-mein-wissen/wissen.jpg` ab; es gehört nach
  `app/templates/mail/updates/0.45.0-mein-wissen/`.
- Belegt eine andere Sitzung den Demo-Stack, einen zweiten daneben stellen:
  eigener Ordner, eigenes `COMPOSE_PROJECT_NAME`, eigener `APP_PORT`, und beim
  Aufnehmen `-e DOKU_PORT=<port>` sowie das Renderer-Image des zweiten Stacks.
- Die Umgebungsvariablen `LANG`/`LC_ALL`/`LANGUAGE` sorgen für deutsche
  Datumsfelder im Browser.
- Der Browser erreicht den Stack unter `share.demo.example.org` und
  `pages.demo.example.org` (Umleitung auf `127.0.0.1:18041` nur im
  Aufnahme-Browser). Deshalb stehen in den Bildern keine echten Adressen.
- Scheitert ein Bild, legt das Skript `out/fehler-<bild>-<konto>.png` ab und
  macht mit dem nächsten weiter.

Nach dem Lauf **jedes neue Bild ansehen**: richtige Seite, keine
Fehlermeldung, keine echten Daten.
