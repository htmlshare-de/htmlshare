# ADR 0014: YouTube-Videos offline vorhalten (Dienst `ytfetch`)

Datum: 2026-12-20
Status: **angenommen**

Baut auf ADR 0013 (Video-Umwandlung) auf. Etappe 1 der YouTube-Seiten
(Art `youtube`, Modus „verweisen“) braucht keine eigene Entscheidung: Sie
holt nur Titel und Startbild und lässt YouTube erst nach dem Klick laden.

## Kontext

Eine YouTube-Seite verweist zunächst nur auf YouTube. Beim Abspielen lädt der
Browser der Schülerin den Player von Google: IP-Adresse an Google, mögliche
Werbung, und in vielen Schulnetzen ist `youtube-nocookie.com` gesperrt.
Lehrkräfte sollen ein Video deshalb auch **offline vorhalten** können: Der
Server holt es einmal und liefert es danach selbst aus.

Dafür muss der Server Videos von YouTube herunterladen. Das hat drei Seiten:

- **Recht.** Die Nutzungsbedingungen von YouTube verbieten das Herunterladen
  ohne Erlaubnis. Zulässig ist es bei eigenen Videos, mit Erlaubnis der
  Rechteinhaber oder bei einer freien Lizenz, die das erlaubt.
- **Technik.** YouTube ändert laufend etwas. `yt-dlp` zieht meist nach
  wenigen Tagen nach und braucht inzwischen eine JavaScript-Laufzeit (Deno)
  für die Signaturen. Von Rechenzentren aus verlangt YouTube öfter eine
  Bestätigung („kein Bot“).
- **Sicherheit.** `yt-dlp` verarbeitet Antworten eines fremden Dienstes und
  führt dessen JavaScript in Deno aus.

## Entscheidung

### Eigener Container `ytfetch`

Der Abruf läuft in einem eigenen Dienst, nach dem Muster von `renderer` und
`transcoder`:

- **nur mit Compose-Profil `youtube-offline`**; ohne Profil gibt es den Dienst
  nicht, und die App zeigt „Offline vorhalten“ nicht an
- eigenes Netz `ytfetch` **mit** Weg nach außen (YouTube), aber ohne
  Datenbank und ohne die anderen Dienste
- eigenes Kennwort `YTFETCH_TOKEN`, keine Datenbank-Zugangsdaten, kein
  `APP_SECRET`
- schreibt nur ins Volume `video-in` der Umwandlung, erst in
  `/in/.ytfetch/<auftrag>/`, dann mit einem `rename` nach `/in/<auftrag>.orig`
  (Entscheidung H: kein tmpfs, Videos sind zu groß)
- `read_only`, tmpfs `/tmp` (64 MB), `cap_drop: ALL`, `no-new-privileges`,
  `pids_limit: 128`, `YTFETCH_CPUS` (0.5) und `YTFETCH_MEM` (512 MB)
- bekommt **nur eine Video-ID** (11 Zeichen), nie eine Adresse; holt nur
  H.264 mit AAC bis zur gewählten Höhe; Grenzen für Länge und Größe setzt
  die App je Auftrag
- `yt-dlp` mit `--ignore-config --no-plugin-dirs --no-cache-dir --no-playlist`,
  ohne Info-JSON, Vorschaubild, Untertitel, Kommentare
- ein eigenes, minimales ffmpeg (nur `mov`-Demuxer, `mp4`-Muxer, keine
  Decoder und Encoder): Es setzt Bild und Ton nur zusammen. Umwandeln tut
  weiter allein `transcoder`
- Deno in fester Version mit geprüfter SHA-256

### Weg eines Auftrags

`VideoJob` mit `origin = 'youtube'` und dem neuen ersten Schritt `fetching`:

```
fetching → uploaded → probed → queued → running → done
```

Ab `uploaded` ist es eine gewöhnliche Umwandlung (ADR 0013): prüfen, Größe
wählen (die Stufe aus dem Dialog), umwandeln. Das Ergebnis wird eine neue
Version der YouTube-Seite mit `video.mp4`; `youtube.json` sagt dann
`mode: "offline"`. Die Abspielseite zeigt ein `<video>` von der eigenen
Instanz und lädt nichts von YouTube.

- **Nur die aktuelle Version** bleibt (Entscheidung B), wie bei Videos.
- **Ein offener Auftrag je Konto** (E), gemeinsam mit Video-Uploads.
- **Ausschnitt:** Der Transcoder schneidet (`start_s`, Länge = Ausschnitt;
  D). Er meldet das in `/healthz` als `features: ["start_s"]` (I). Fehlt
  das, gibt es eine Offline-Kopie nur ohne Ausschnitt.
- **Größe:** klein / mittel / groß holt höchstens 480p / 720p / 1080p (J);
  das Ergebnis hält die Grenze für Videos ein.
- Keine neue Migration (K): `video_jobs` hat die Spalten seit 0057.
- **Löschen** der Kopie schreibt eine neue Version mit `mode: "link"`.

### Rechte und Bestätigung

- Schalter `youtube_offline_enabled` (Vorgabe aus, nur mit
  `youtube_enabled`, je Gruppe abschaltbar) und Recht
  `feature.youtube_offline` (Lehrkräfte und Admins).
- Vor jedem Auftrag wählt die Lehrkraft eine Grundlage (eigenes Video,
  Erlaubnis, freie Lizenz) und bestätigt einen festen Text. Beides steht
  im Audit-Protokoll (`youtube.offline_confirmed`) und in
  `video_jobs.rights_basis`, **nicht** in `youtube.json` (L): Die Datei
  reist im Export mit, die Bestätigung gilt nur für diese Instanz.
- Der Postkorb gibt eine YouTube-Seite nur im Modus „verweisen“ weiter (C);
  die Kollegin muss selbst bestätigen. Export und Sicherung behalten die
  Kopie.

### Keine Umgehung (G, M)

Keine Cookies, keine Anmeldung, kein PO-Token-Plugin, keine Proxys. Verlangt
YouTube eine Bestätigung (`BOT_CHECK`), scheitert der Auftrag mit einer
klaren Meldung; die Seite verweist weiter auf YouTube.

### Aktualität (F)

Das Image `ytfetch:api1` ist **rollend**: Der Workflow `ytfetch-weekly.yml`
baut es jeden Montag mit dem neuesten `yt-dlp` aus `main` neu, testet es
und schiebt `:api1` und `:api1-<yt-dlp-Version>`. Jedes Release schiebt
zusätzlich `:<tag>`. Der Update-Dienst holt `:api1` täglich
(`htmlshare-updater <instanz> ytfetch`, nur mit Profil und `PULL_IMAGES=1`)
und startet nur diesen Dienst neu. `api` in `/healthz` ist die Schnittstelle
zur App; eine neue Schnittstelle bekäme `:api2`.

## Folgen

- Wer das Profil einschaltet, **trägt als Betreiber die rechtliche
  Verantwortung** dafür, wie die Instanz es nutzt. Admin-Karte und
  Selbst-Hosten-Anleitung sagen das.
- Rechenzentrums-Adressen bekommen öfter `BOT_CHECK`. Auf solchen Hosts
  klappt die Offline-Kopie unter Umständen selten; das ist hingenommen.
- Ein weiterer Dienst mit Internetzugang. Er sieht keine Daten der Instanz
  außer Video-IDs.
- Die Tests holen nichts von YouTube: Ein Ersatz für `yt-dlp` spielt die
  Fälle durch; ein Test prüft, dass das echte `yt-dlp` alle Optionen kennt.
