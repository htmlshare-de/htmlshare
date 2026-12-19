# ADR 0013: Videos über einen eigenen Umwandlungsdienst in H.264 umwandeln

Datum: 2026-12-18
Status: **angenommen**

Hebt den früheren Ausschluss „kein ffmpeg, keine Umwandlung“ für Videoseiten
auf.

## Kontext

Videos vom iPhone oder iPad kommen als `.mov`, oft in HEVC. Viele Browser
unter Windows spielen das nicht ab, und HTMLShare nahm bisher nur `.mp4`
an. Lehrkräfte sollen solche Videos direkt hochladen können. Der Server
wandelt sie in eine H.264-MP4 in wählbarer Größe um, im Hintergrund, auch
nach dem Abmelden.

Dafür liest **ffmpeg fremde Dateien**. In den Lesern für Videoformate und
Codecs gab es immer wieder Sicherheitslücken. Dazu belegt eine Umwandlung
jeden Kern, den sie bekommt, und kleine Server haben oft nur 2 Kerne.
Beides bestimmt die Architektur.

## Entscheidung

### Eigener Container `transcoder`

ffmpeg läuft in einem eigenen Dienst nach dem Muster des Renderers
(ADR 0004), nicht im App-Container. Er bekommt nur, was er braucht:

- **zwei eigene Volumes**: `video-in` mit den Originalen, nur lesend, und
  `video-out` für die Ergebnisse. Er hat **kein** Upload-Volume, also
  keinen Zugriff auf die Seiten der Lehrkräfte.
- ein eigenes Kennwort (`TRANSCODER_TOKEN`), keine Datenbank-Zugangsdaten,
  kein `APP_SECRET`, kein `ENCRYPTION_KEY`
- ein eigenes Netz `transcode` mit `internal: true`: nur App und Dienst,
  **kein Weg nach außen**, keine Datenbank
- `read_only`, tmpfs `/tmp` (64 MB), `cap_drop: ALL`, `no-new-privileges`,
  `pids_limit: 128`
- Benutzer mit UID 999 wie `app` im App-Image, weil beide in `video-out`
  schreiben
- **CPU- und Speichergrenze** (`TRANSCODER_CPUS`, Vorgabe 1.0;
  `TRANSCODER_MEM`, Vorgabe 1g), damit die App auf kleinen Hosts bedienbar
  bleibt

Der Dienst hat fünf Aufrufe (`/healthz`, `/probe`, `POST /jobs`,
`GET /jobs/{job}`, `DELETE /jobs/{job}`). Aufträge kennt er nur im
Speicher. Nach einem Neustart antwortet er für sie mit 404, und die App
startet sie neu.

### Was ffmpeg lesen darf

- Pfade baut nur der Dienst, aus einer geprüften UUID: `/in/<uuid>.orig`
  und `/out/<uuid>(.part).mp4`.
- Eingabe nur mit `-protocol_whitelist file -f mov`. Damit wird nur MOV/MP4
  gelesen und kein anderes Format erraten. Verweise auf weitere Dateien
  (`enable_drefs`) bleiben aus.
- Decoder werden fest vorgegeben (`-c:v`, `-c:a` vor `-i`), und zwar aus
  der eigenen Prüfung des Dienstes, nicht aus Angaben der App. Erlaubt
  sind:
  - Video: H.264, HEVC, MPEG-4
  - Ton: AAC, ALAC, MP3, PCM 16/24 Bit
- Metadaten (`-map_metadata -1`), Kapitel, Untertitel und Datenspuren
  fallen weg, also auch Aufnahmeort und Gerät.
- Zeitgrenze je Umwandlung: Länge × 6, mindestens 60 s, höchstens 2 h.

### ffmpeg selbst gebaut, nur mit dem Nötigen

Das Debian-Paket brachte ein Image von 842 MB mit, darunter LLVM, Mesa,
Vulkan und Dutzende Codecs. Deshalb wird ffmpeg
selbst gebaut (mehrstufiges `transcoder/Dockerfile`):

- `--disable-everything --disable-autodetect --disable-network`
- dazu nur: MOV-Leser, MP4-Ausgabe, die erlaubten Decoder, libx264 und
  AAC, die Filter aus `build_command`, Protokolle `file` und `pipe`
- Ergebnis: **240 MB** Image, davon etwa 150 MB Python und Grundschicht. In
  der Binärdatei steckt kein Leser für ein anderes Format. Ein Test
  (`test_service_ffmpeg_is_minimal`) hält das fest. Der MPEG-4-Decoder
  zieht den H.263-Decoder mit, der nie benutzt wird.
- Die Quelle kommt per HTTPS von `ffmpeg.org/releases` und wird gegen eine
  fest eingetragene SHA-256 geprüft. ffmpeg veröffentlicht keine
  `.sha256`-Dateien. Die Prüfsumme wurde beim ersten Laden am 2026-12-18
  festgehalten. Laufzeit-Bibliotheken (`libx264`, `libzimg`) kommen aus
  Debian.

### Ablauf in der App

Auftrag in der Tabelle `video_jobs` und Takt `video_jobs_tick` im
APScheduler (alle 5 s, eine Advisory-Sperre), wie bei den Sicherungen.

- Die App nimmt das Original an (`PUT /api/v1/video-jobs/upload`), legt es
  in `video-in` ab und lässt es prüfen. Dann schlägt sie drei Größen vor
  (klein, mittel, groß) und bietet einen Regler; die Person wählt.
  Über dem Original liegt die Wahl höchstens, wenn das Original kleiner
  als 1 MB ist oder unter der Untergrenze für seine Länge liegt (HEVC
  braucht weniger Daten als H.264); dann sagt der Dialog das vorher.
- Je Konto ist höchstens ein Auftrag offen, die Zahl gleichzeitiger
  Umwandlungen der Instanz ist einstellbar (Vorgabe 1).
- Ist das Ergebnis fertig, legt die App eine Videoseite an oder eine neue
  Version, löscht das Original und schickt auf Wunsch eine Mail.
- Das Original wird nicht behalten; der Dialog sagt das vorher.
- Schalter `video_convert_enabled` (Vorgabe aus) für die Instanz und je
  Gruppe; Grenzen für Upload-Größe, Länge und Arbeitsplatz nur für die
  Instanz.

## Folgen

- **Pflege:** ffmpeg aktualisiert sich nicht mit Debian. Bei einer neuen
  Version oder einer Sicherheitsmeldung `FFMPEG_VERSION` und
  `FFMPEG_SHA256` im Dockerfile zusammen ändern. Dann Image und Test-Image
  bauen und die Tests laufen lassen:
  ```
  docker build -t htmlshare-transcoder:dev transcoder
  docker build -t htmlshare-transcoder-test:dev -f transcoder/tests/Dockerfile transcoder
  docker run --rm --read-only --tmpfs /tmp:size=512m --cap-drop ALL htmlshare-transcoder-test:dev
  ```
  Die Tests erzeugen ihre Beispiele mit einem vollen Debian-ffmpeg, das nur
  im Test-Image liegt.
- **Erster Bau** auf einem Host dauert länger, weil ffmpeg kompiliert wird
  (mit 16 Kernen wenige Minuten, auf 2 Kernen deutlich mehr). Danach kommt er aus dem Cache, solange sich die Version nicht
  ändert.
- **Geschwindigkeit:** Ein Kern des Xeon E5-2698 v4 schafft 1080p → 720p
  mit 1,5 Mbit/s bei 0,7-facher Echtzeit. Ein Video von 4 Minuten braucht
  dort also etwa 6 Minuten. Neuere Prozessoren sind pro Kern schneller.
  In einer VM lohnt ein CPU-Typ mit AVX2 (etwa `x86-64-v3` statt
  `kvm64`).
- **Volumes:** Wer ein leeres Volume zuerst einhängt, gibt ihm den
  Besitzer. Deshalb gehören `/in` und `/out` im Dienst-Image und
  `/app/video/in` und `/app/video/out` im App-Image der UID 999. Erprobt
  für beide Reihenfolgen, auch nur lesend zuerst.
- **Ohne Dienst** läuft die App weiter. Mit ausgeschaltetem Schalter bleibt
  alles wie vor der Umwandlung, mit eingeschaltetem warten Aufträge.
