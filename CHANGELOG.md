# Changelog

Alle bemerkenswerten Änderungen an HTMLShare werden hier dokumentiert.

Format basiert auf [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

### Added

- **Update-Info „Videos direkt vom iPad hochladen“** (Vorlage `0.40.0-videos-umwandeln`): gestaltete Mail zur Video-Umwandlung mit Bild des Dialogs, drei Gründen und drei Schritten. Der Admin-Bereich bietet sie nur an, wo die Umwandlung an und der Umwandlungsdienst eingerichtet ist; dafür kennt `braucht` den neuen Schalter `video_convert`.

### Changed

- Jede Version bekommt eine gestaltete Update-Info, auch eine reine Fehlerbehebung. Ein Test macht den Release-PR rot, wenn die Vorlage zur neuesten Version im CHANGELOG fehlt; die Regeln für Vorlagen stehen in `docs/release.md`.

### Fixed

- Video-Umwandlung: Die Aussage zu 0.40.0 „größer als das Original wird das Ergebnis nie“ stimmte nicht immer. Ist das Original kleiner als 1 MB oder unter der Untergrenze für seine Länge (etwa ein kurzer HEVC-Schnipsel vom iPhone), wird das H.264-Video größer. Der Dialog sagt das jetzt mit einem Hinweis und schreibt „so groß wie das Original“ nur noch, wenn es stimmt; `video_job_status` liefert dafür `above_original` mit `original_bytes`, `target_mb` und `result_bytes` (#4).

## [0.40.0] — 2026-12-19

### Added

- **Videos umwandeln** (ADR 0013): Lehrkräfte laden `.mov`, `.mp4` oder `.m4v` direkt hoch, etwa vom iPhone oder iPad. Der neue Dienst `transcoder` wandelt sie im Hintergrund in eine H.264-MP4 um. Vorher schlägt ein Dialog drei Größen vor und bietet einen Regler; größer als das Original wird das Ergebnis nie. Ein Streifen im Dashboard zeigt den Fortschritt; die Umwandlung läuft auch nach dem Abmelden weiter, auf Wunsch kommt eine Mail. Das Original wird danach gelöscht. Aus, bis ein Superadmin sie unter Einstellungen → Videos einschaltet; dazu braucht die `.env` ein `TRANSCODER_TOKEN`. Je Gruppe abschaltbar, Grenzen für Größe, Länge und Arbeitsplatz einstellbar. Adressen unter `/api/v1/video-jobs`.
- KI-Assistenten (MCP) legen mit Umwandlung auch `.mov` und `.m4v` ab: `video_upload_link` nimmt Größe und Mail an, die Einmal-Adresse zeigt einen Balken und danach den Stand, das neue Werkzeug `video_job_status` fragt ihn ab. Die Einmal-Adresse nimmt jetzt auch `PUT` (`curl -T`).

### Changed

- Videos als Seiten dürfen jetzt bis 100 MB groß sein (vorher 50 MB).
- `scripts/deploy.sh` und `release.yml` kennen das dritte Image `…-transcoder`.
- `POST /api/v1/pages` antwortet bei eingeschalteter Umwandlung auf `.mov` und `.m4v` mit 422 `VIDEO_USE_JOBS` und nennt die Upload-Adresse für Aufträge; ohne Umwandlung bleibt es bei 415.
- Der Proxy braucht die größere Upload-Grenze auch für `/vu/…` (siehe `docs/selfhosting/beispiele`).

## [0.39.0] — 2026-12-18

Erste öffentliche Version, unter der Lizenz AGPL-3.0-or-later. Der Code
entspricht der letzten Version vor der Veröffentlichung, 0.38.0. Neu gegenüber
den Versionen davor sind vor allem:

### Added

- **HTTPS ohne eigenen Proxy** (Variante A): `docker-compose.caddy.yml` startet Caddy vor der App und holt die Zertifikate für beide Adressen selbst. Mit `docker-compose.tls-dateien.yml` dazu nimmt Caddy eigene Zertifikate (Variante C). Für einen vorhandenen Proxy (Variante B) gibt es Beispiele für Caddy, Nginx und Nginx Proxy Manager. Auswahl über `COMPOSE_FILE` in der `.env`; braucht Docker Compose 2.24.4 oder neuer.
- **Selbsthosting-Doku** unter `docs/selfhosting/`: Überblick, Schnellstart, HTTPS und Proxy, Mail, Sicherung und Wiederherstellung, Updates, Datenschutz, Fehlersuche.
- **Link auf den Quellcode** (AGPL §13): Einstellung „Quellcode“ unter Admin → System, Vorgabe dieses Repo. Wer eine veränderte Fassung betreibt, trägt dort die eigene Adresse ein.
- Projektdateien: README, SECURITY, CONTRIBUTING mit DCO, Verhaltenskodex, TRADEMARK, ARCHITEKTUR, Vorlagen für Issues und Pull Requests, Liste der mitgelieferten Bibliotheken mit ihren Lizenztexten.

### Changed

- Der Feedback-Knopf hat keinen vorgegebenen Empfänger mehr; jede Instanz trägt ihren eigenen ein. Er heißt überall „Feedback“.
- Die Linksammlung ist für neue Instanzen aus, weil ihre Vorschaubilder fremde Seiten abrufen. Ein Admin schaltet sie unter Admin → System ein.
- `deploy.sh` holt fertige Images unter `IMAGE_BASE` (Vorgabe `ghcr.io/htmlshare-de/htmlshare`); ein Fork baut mit `release.yml` unter seinem eigenen Namen.

### Rückblick bis 0.38.0

HTMLShare entstand ab Mai 2026 in einem privaten Repo und lief dort auf einigen
Schulinstanzen. Die Geschichte bis 0.38.0 ist nicht Teil dieses Repos. Der Stand
von 0.38.0 umfasst unter anderem:

- **Seiten teilen:** HTML-Seiten, ZIP-Pakete, SCORM-Pakete und Videos hochladen, mit festem Link und QR-Code freigeben, Ordner-Freigaben, Passwortschutz und Ablaufdatum, Versionen mit Rückweg, Vorschaubilder aus einem eigenen Renderer.
- **Zwei Hostnamen:** Oberfläche unter `share.…`, freigegebene Seiten unter `pages.…`, ohne Sitzung und in einer Sandbox.
- **Für den Unterricht:** Eingaben der Schüler:innen speichern ohne Konto (über einen Code), „Als PDF speichern“ für Tablets ohne Druckfunktion, Linksammlung, Postkorb zum Weitergeben von Seiten unter Kolleg:innen, Pakete exportieren und importieren.
- **Konten und Rechte:** drei Rollen mit einem Katalog einzelner Rechte, Gruppen für mehrere Schulen auf einer Instanz, Anmeldung mit Mail und Passwort, über IServ oder per Einladungscode, Zwei-Faktor-Anmeldung, Standard- und Expertenmodus.
- **KI-Assistenten:** Kontextprompt mit den Regeln für Lernseiten, MCP-Endpunkt mit OAuth und Skills zum Bauen, Prüfen, Veröffentlichen und Aufräumen, API-Tokens mit Scopes, Partner-Apps.
- **Betrieb:** Einrichtungsassistent, Updates aus dem Admin-Bereich über einen eigenen Update-Dienst, tägliche Sicherung der Datenbank, Sicherung und Wiederherstellung der Inhalte je Konto, Wartungsbanner und Update-Info, Zugriffsgrenzen mit Protokoll, Hilfe für alle Rollen in der App, öffentlich schaltbar.
