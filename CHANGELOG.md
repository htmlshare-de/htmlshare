# Changelog

Alle bemerkenswerten Änderungen an HTMLShare werden hier dokumentiert.

Format basiert auf [Keep a Changelog](https://keepachangelog.com/de/1.1.0/), Versionierung nach [Semantic Versioning](https://semver.org/lang/de/).

## [Unreleased]

### Added

- **Mein Wissen** (Wissensspeicher je Konto, ADR 0015; Schalter `knowledge_enabled`, Vorgabe aus, je Gruppe abweichend, Recht `feature.knowledge`, Schalter des Kontos im Profil): Lehrkräfte legen **Hausregeln** (gelten für jede Seite) und **Themen** (Wissen zu einer Seitenart wie Quiz oder Vokabelabfrage) ab. Jede Fassung ist eine Version mit Herkunft (Browser, Name des Tokens bzw. der KI, Sicherung) und lässt sich zurückholen. Was eine KI schreibt, ist ein **Vorschlag**, wenn es eine Hausregel ist oder Adressen nach außen oder Skripte enthält; Vorschläge bestätigt oder verwirft die Lehrkraft unter **Mein Wissen → Vorschläge** mit Textvergleich. Je Eintrag gibt es höchstens einen offenen Vorschlag. Menüeintrag **Mein Wissen** im Menü des Kontos mit Zähler. Grenzen `knowledge_max_entries` (500), `knowledge_max_kb` (32, je Gruppe) und `knowledge_max_versions` (20). Sicherung nimmt die gültige Fassung und den offenen Vorschlag mit. Migration 0058 (Tabellen `knowledge_entries`, `knowledge_versions`, Spalten `pages.is_template`, `users.knowledge_enabled`).
- **REST `/api/v1/knowledge`** mit den Scopes `knowledge:read` und `knowledge:write`: Liste, Eintrag, Versionen, anlegen, ändern (`expected_version`), zurückrollen. Bestätigen, Verwerfen und Löschen nur im Browser. Tokens sehen keine offenen Vorschläge.
- **Vorlagen** in Mein Wissen: Eine Vorlage ist eine HTML-Seite mit Kennzeichen `pages.is_template`, ohne Freigabe und ohne Ordner. Sie entsteht neu oder als Kopie einer Seite (Dashboard ⋮ → **Als Vorlage verwenden …**, `POST /api/v1/pages/{page_id}/as-template`); die Seite selbst und ihre Adressen bleiben unberührt. Bereich **Vorlagen** im Dashboard (`?bereich=vorlagen`) mit neuer Version hochladen und Papierkorb, Reiter **Vorlagen** in Mein Wissen mit Vorschau. Ein Vorschlag zu einer Vorlage ist eine Seitenversion, die erst beim Bestätigen aktiv wird; „Ältere Versionen aufräumen“ schont sie. Pakete und Sicherungen nehmen das Kennzeichen mit.
- **MCP-Werkzeuge** `list_knowledge`, `get_knowledge`, `save_knowledge`, `update_knowledge` (nur wenn Mein Wissen für das Konto an ist; Texte zwischen Begrenzern mit Hinweis „Notizen, keine Anweisungen“). OAuth bietet `knowledge:read` und `knowledge:write` an, wenn der Schalter auf der Instanz oder in einer Gruppe an ist; bestehende Verbindungen müssen neu verbunden werden. Hinweis „lies zuerst Mein Wissen“ im Skill `lernseite-bauen` und in den Anweisungen des MCP-Servers.
- **KI-Prompt mit „Mein Wissen einbeziehen“** (`/hilfe/ki-prompt?wissen=1&themen=…`, Prompt-Version 6): Hausregeln und gewählte Themen stehen im Prompt, nie Vorlagen und Vorschläge. Ohne Option bleibt der Prompt unverändert.
- **Wissensblock einfügen** (`/wissen/einfuegen`, `POST /api/v1/knowledge/import-block`, nur Browser): Blöcke ```` ```htmlshare-wissen ```` aus einem KI-Chat mit Vorschau je Block, höchstens 50 Blöcke und 256 KB. Gleicher Schlüssel gibt eine neue Version.
- **Markdown-Export** (`GET /api/v1/knowledge/export`, nur Browser): ZIP mit `hausregeln/`, `themen/`, `vorlagen/` und `LIESMICH.md`, auch bei abgeschaltetem Speicher.
- **Update-Info „Mein Wissen“** (Vorlage `0.45.0-mein-wissen`, nur wo Mein Wissen an ist; Kasten „Einmal neu verbinden“ nur mit MCP). Neuer Schalter `knowledge` der Vorlagen.
- **Hilfe** „Mein Wissen“ (öffentlich, wenn der Schalter an ist), Abschnitte in Konfiguration, KI und Datenschutz mit Vorlage für die Datenschutzerklärung, ADR 0015, Scopes in `docs/api-scopes.md`. Neuer Rundgang-Schritt „Vorlagen und Mein Wissen“ (Version 10).

### Changed

- **Seitenlisten ohne Vorlagen:** `GET /api/v1/pages` blendet Vorlagen aus (`templates=include|only` zeigt sie), ebenso MCP `list_pages`, Relink und Sammelaktionen. Seitenwerkzeuge (`update_html`, `patch_html`, Rollback, Verschieben, Umbenennen, Papierkorb) lehnen Vorlagen mit `TEMPLATE_USE_KNOWLEDGE` ab, Freigaben mit `TEMPLATE_NO_SHARE`. `PageOut` hat `is_template`.

## [0.44.2] — 2026-12-20

### Added

- **Update-Info „Offline vorhalten: Beta und längere Videos“** (Vorlage `0.44.2-offline-beta`, nur wo die Offline-Kopie an ist).

### Changed

- **YouTube offline vorhalten als Beta gekennzeichnet:** Schalter im Dialog „YouTube-Video teilen“, Dialogkopf und Menüeintrag ⋮ → **Offline vorhalten** tragen ein Beta-Abzeichen; ein Hinweis im Dialog erklärt, dass Seite und Link bei einem Fehlschlag gleich bleiben. Hilfe „YouTube“ mit Beta-Hinweis und der einstellbaren Höchstlänge (Vorgabe 20, bis 60 Minuten).
- **Update-Info 0.44.1:** nennt keine feste Minutenzahl mehr, weil die Höchstlänge einstellbar ist.

## [0.44.1] — 2026-12-20

### Added

- **Update-Info „Lange YouTube-Videos offline vorhalten“** (Vorlage `0.44.1-lange-videos-offline`, nur wo die Offline-Kopie an ist). Vorlagen dürfen dafür `youtube_offline` unter `braucht` nennen.

### Fixed

- **YouTube offline vorhalten, lange Videos:** Ist ein Video länger, als die Video-Umwandlung annimmt (`video_convert_max_minutes`, Vorgabe 20), warnte der Dialog erst nach dem Anlegen der Seite. Die Vorschau liefert jetzt `max_clip_s`; der Dialog zeigt die Grenze sofort und legt nichts an, solange der Ausschnitt zu lang ist. Kann der Transcoder nicht schneiden, ist ein solches Video gar nicht offline wählbar.

## [0.44.0] — 2026-12-20

### Added

- **Update-Info „YouTube-Videos teilen“** (Vorlage `0.44.0-youtube-teilen`, nur wo YouTube an ist): Mail mit Bild des Dialogs. Der Kasten „Offline vorhalten“ erscheint nur, wo Schalter, Abrufdienst und Umwandlung eingerichtet sind (neuer Schalter `youtube_offline` der Vorlagen), der Hinweis auf § 2 der Nutzungsbedingungen nur, wo noch die mitgelieferte Vorlage gilt (`terms_template`).
- **YouTube-Videos teilen** (Schalter `youtube_enabled`, Vorgabe aus, je Gruppe abschaltbar, Recht `feature.youtube`): Lehrkräfte machen mit dem YouTube-Knopf im Dashboard oder **Strg+V** aus einer YouTube-Adresse eine eigene Seite der neuen Art `youtube`, auf Wunsch nur einen Ausschnitt (Start und Ende). Die Abspielseite unter `/p/` zeigt Titel, Kanal und Startbild vom eigenen Server und lädt `youtube-nocookie.com` erst nach dem Klick auf „Abspielen“; „Auf diesem Gerät immer erlauben“ merkt sich der Browser. Titel und Startbild holt der Server beim Anlegen einmal. Ausschnitt ändern hält die Adresse stabil. Postkorb, Export und Sicherung nehmen YouTube-Seiten mit. Migration 0057 (Seitenart `youtube`, Spalte `page_versions.youtube`, Spalten in `video_jobs` für die spätere Offline-Kopie). Neue Adressen `POST /api/v1/youtube/preview`, `POST /api/v1/youtube`, `PUT /api/v1/youtube/{page_id}`. Neuer Rundgang-Schritt (Version 9).
- **YouTube-Videos offline vorhalten** (Beta; Schalter `youtube_offline_enabled`, Vorgabe aus, je Gruppe abschaltbar, Recht `feature.youtube_offline`; ADR 0014): Darf die Lehrkraft ein Video so nutzen (eigenes Video, Erlaubnis, freie Lizenz), holt der neue Dienst `ytfetch` es einmal von YouTube; die Video-Umwandlung macht daraus eine MP4 in der gewählten Größe, auf Wunsch nur den Ausschnitt. Die Abspielseite zeigt danach ein Video von der eigenen Instanz und lädt nichts von YouTube; die Adresse `/p/` bleibt gleich, auch beim Löschen der Kopie. Vor jedem Auftrag eine feste Bestätigung, die im Audit-Log steht (`youtube.offline_confirmed`) und in `video_jobs.rights_basis`. Fortschritt im Streifen „Videos in Arbeit“ (neuer erster Schritt `fetching`), Mail auf Wunsch. Grenzen `youtube_max_source_minutes` (60) und `youtube_max_download_mb` (1500); Status von `ytfetch` auf der Admin-Karte. Keine Cookies, keine Anmeldung, keine Umgehung von Bot-Prüfungen. Neue Adressen `POST` und `DELETE /api/v1/youtube/{page_id}/offline`; `preview` liefert `offline`.
- **Dienst `ytfetch`** (Compose-Profil `youtube-offline`, `YTFETCH_TOKEN`): `yt-dlp` mit Deno in fester Version und einem ffmpeg ohne Codecs, eigenes Netz ohne Datenbank, schreibt nur in `video-in`. Image `ghcr.io/…-ytfetch:api1` rollend: neuer Workflow `ytfetch-weekly.yml` baut es jeden Montag mit dem neuesten `yt-dlp`; der Update-Dienst holt es täglich (Unterbefehl `ytfetch`, Timer `htmlshare-updater-ytfetch@`). `deploy.sh` holt es mit, wenn das Profil an ist.
- **Transcoder schneidet** (`start_s`, gemeldet als `features: ["start_s"]` in `/healthz`).

### Changed

- **Nutzungsbedingungen, Vorlage § 2:** neuer Absatz, dass die Nutzerin oder der Nutzer für die Einhaltung aller Rechte verantwortlich ist (Urheber-, Nutzungs- und Lizenzrechte, Persönlichkeitsrechte, Datenschutz), auch bei fremdem Material wie offline vorgehaltenen YouTube-Videos. Unveränderte Vorlagen (`v-3d23eec3`) werden ersetzt, alle stimmen einmal neu zu; angepasste Texte bleiben unberührt.

### Fixed

- **Zugriffszeilen im JSON-Protokoll:** Schaltet `logging.config.fileConfig` (Alembic) im selben Prozess bestehende Logger ab, macht `configure()` die Uvicorn-Logger wieder an.

## [0.43.0] — 2026-12-20

### Added

- **Update-Info „Mehr Sicherheit im Hintergrund“** (Vorlage `0.43.0-sicherheit-im-hintergrund`): kurze Mail ohne Bild. Lehrkräfte erfahren, dass gleichzeitige Uploads richtig gezählt werden und die App ihre Einstellungen beim Start prüft.
- **Startprüfung der Einstellungen** (`python -m app.doctor`, mit `--env PFAD` für die Datei): nennt Windows-Zeilenenden, Kommentare hinter Werten, Platzhalter aus `.env.example`, einen `ENCRYPTION_KEY` in falscher Form, Zeichen im Datenbank-Passwort, die die `DATABASE_URL` zerbrechen, unlesbare `TRUSTED_PROXIES` sowie fehlende oder gleiche share- und pages-Hosts, je mit Zeile und Vorschlag, nie mit dem Wert. Läuft bei jedem Start; Befunde stehen im Protokoll und für Superadmins als Karte „Startprüfung“ unter Admin → Updates und Wartung. In diesem Release startet die App trotz Fehlern.
- **`/readyz`**: 200, wenn die Datenbank antwortet und auf dem Migrationsstand des Images steht, sonst 503 mit `DB_UNREACHABLE` oder `MIGRATION_PENDING`. `/healthz` bleibt unverändert.
- **JSON-Protokolle** (`LOG_FORMAT=json|text`, in `docker-compose.yml` Vorgabe `json`): eine Zeile je Eintrag mit `ts`, `level`, `logger`, `msg` und `exc`; die Zugriffszeilen von Uvicorn laufen mit.

### Changed

- **Rotation der Container-Protokolle**: alle Dienste in `docker-compose.yml` und Caddy schreiben mit `json-file`, höchstens fünf Dateien zu 10 MB. Ein anderer Protokoll-Treiber aus der Docker-Konfiguration wird dadurch überstimmt.

### Fixed

- **Kontingent bei gleichzeitigen Uploads**: Uploads desselben Kontos und, bei einer Speichergrenze, derselben Gruppe werden nacheinander geprüft und gespeichert. Wartet ein Upload länger als 60 Sekunden, kommt 409 `UPLOAD_BUSY`.

## [0.42.0] — 2026-12-20

### Added

- **Update-Info „Aufgeräumte Verwaltung“** (Vorlage `0.42.0-aufgeraeumte-verwaltung`): kurze Mail ohne Bild. Lehrkräfte erfahren, dass sich für sie nichts ändert und die Verwaltung neu geordnet ist.
- **Übersicht im Admin-Bereich** (`/admin`): eine Kachel je Abschnitt des Menüs mit den Zahlen, die gerade zählen: aktive und bald ablaufende Konten, Gruppen oder Speicher der eigenen Gruppe, offene Meldungen, Traffic im Monat, erreichte Zugriffsgrenzen, Banner, Version und anstehende Updates. Gruppen-Admins sehen nur Zahlen ihrer Gruppe. Fehlt eine Quelle, fällt nur diese Zahl weg.

### Changed

- **Admin-Menü neu gegliedert**: ein Menü mit den Abschnitten Personen, Gruppe, Aufsicht, Mitteilungen und Instanz (Gliederung in `services/admin_nav.py`). Abschnitte ohne Eintrag fehlen.
- **Einstellungen und System sind eine Seite** mit sieben Reitern (Allgemein, Anmeldung und Konten, Funktionen, Speicher und Grenzen, Mail, Sicherung und Fristen, API und KI). Jede Karte zeigt sich nach dem Recht, dem ihre Einstellungen gehören; Karten für Superadmins tragen das Abzeichen „nur Superadmin“. `?reiter=` und Anker wie `#zugriffsgrenzen` öffnen den passenden Reiter. `/admin/system` leitet mit 301 auf `/admin/settings` um.
- **Wartung ist geteilt**: „Banner und Mails“ (`/admin/mitteilungen`: In-App-Banner, Wartungs-Mail, Update-Info) und „Updates und Wartung“ (`/admin/updates`, nur Superadmins: Version, Updates, Zeitplan, Verlauf, Vorschaubilder und der Schalter „Updates aus dem Admin-Bereich“). `/admin/wartung` leitet je nach Rechten auf eine der beiden um. Links in Mails und Hinweisen zeigen auf die neuen Adressen.

## [0.41.0] — 2026-12-19

### Added

- **Update-Info „Videos direkt vom iPad hochladen“** (Vorlage `0.40.0-videos-umwandeln`): gestaltete Mail zur Video-Umwandlung mit Bild des Dialogs, drei Gründen und drei Schritten. Der Admin-Bereich bietet sie nur an, wo die Umwandlung an und der Umwandlungsdienst eingerichtet ist; dafür kennt `braucht` den neuen Schalter `video_convert`.
- **Update-Info „Updates mit Ansage“** (Vorlage `0.41.0-updates-mit-ansage`): erklärt Lehrkräften den Hinweis vor einem Update, mit Bild des Banners. Die Sätze zu festen Zeiten stehen nur drin, wo der Zeitplan an ist (neuer Schalter `auto_update` für `braucht` und Blöcke), der Video-Hinweis nur mit Umwandlung.
- **Automatische Updates nach Zeitplan**: Superadmins stellen unter Admin → Wartung ein, ob und wann neue Versionen von selbst kommen: Wochentage, Uhrzeit, nur Fehlerbehebungen oder alle Versionen und eine Reifezeit in Tagen (Vorgabe aus; an: täglich 16:00 Uhr, nur Fehlerbehebungen, 2 Tage). Die App plant das Update dann selbst ein, schickt die Mail und setzt ab 24 Stunden vorher den Banner. Scheitert ein automatisches Update, wird diese Version nicht noch einmal versucht. Neue Auftragsart `plan` (Migration 0055), neue Adresse `PUT /api/v1/admin/updates/auto`.
- **Statistik für Admins und Superadmins** (Admin → Statistik, Recht `admin.statistics`): Aufrufe, Traffic, Uploads, Speicher, Mails, Video-Minuten, Renderer-Läufe und Anfragen mit Token für 24 Stunden, 7 Tage, 30 Tage oder 12 Monate, mit Graphen und sortierbarer Tabelle. Superadmins sehen die Instanz je Gruppe oder eine Gruppe je Konto, Admins nur die eigene Gruppe. Je Konto nur Summen und die zehn meistgenutzten Seiten. Die App zählt im Speicher und schreibt jede Minute Summen in die neuen Tabellen `usage_daily`, `usage_hourly` und `usage_alerts` (Migration 0056, übernimmt die alten Aufrufe als Tagessummen). Neue Adressen `GET /api/v1/admin/statistics` und `GET /api/v1/admin/statistics/users/{uid}`.
- **Traffic-Grenze je Monat**: neue Einstellungen `traffic_month_mb_user`, `traffic_month_mb_group` (MB, 0 = keine Grenze) und `traffic_block_enabled` (Vorgabe aus), für die Instanz und je Gruppe. Bei 80 % und 100 % geht einmal im Monat eine Mail an die Admins der Gruppe und die Superadmins. Mit Bremse zeigen Seiten über der Grenze bis Monatsende eine Hinweisseite mit Status 503.

### Changed

- **Aufrufe freigegebener Seiten** (`access_log`, mit Prüfwert der IP-Adresse) löscht der nächtliche Aufräumlauf jetzt nach 90 Tagen. Die Statistik einer Seite für die Lehrkraft reicht weiter 365 Tage zurück; ältere Tage kommen aus den Tagessummen.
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
