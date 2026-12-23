# HTMLShare

Ein Open-Source-Werkzeug für den Schulalltag, entstanden aus der Praxis einer
Lehrkraft. Lehrkräfte laden HTML-Seiten hoch, zum Beispiel Arbeitsblätter,
Quizze oder kleine Lernanwendungen, die sie selbst oder mit einer KI gebaut
haben. Jede Seite bekommt einen festen Link. Schüler:innen öffnen ihn ohne
Konto, auf jedem Gerät.

Eine Schule oder ein Schulträger betreibt HTMLShare selbst, auf einem eigenen
oder gemieteten Server mit Docker.

![Dashboard einer Lehrkraft mit Ordnern, Upload-Fläche und Kacheln mit Vorschaubildern](docs/hilfe/bilder/lehrkraefte/schnellstart-1.png)

> **Ohne Support und ohne Garantie für Wartung.** Das Projekt bietet kein
> Hosting an und betreut keine Instanzen. Wer HTMLShare betreibt, ist dafür
> verantwortlich: für Updates, Sicherungen und den Datenschutz.

## Was es kann

**Für Lehrkräfte**

- HTML-Dateien, ZIP-Pakete mit `index.html`, PDFs und Bilder hochladen oder
  HTML-Code direkt einfügen
- feste Links und QR-Codes, je Seite mehrere Freigaben mit Passwort und Ablaufdatum
- ganze Ordner mit einem Link teilen (`/f/…`), neue Seiten erscheinen von selbst
- Versionen mit Rückweg, Ordner, Tags, Papierkorb, Vorschaubilder auf den Kacheln
- ein fertiger Prompt, mit dem eine KI Seiten baut, die HTMLShare ausliefern kann;
  KI-Assistenten können Seiten auf Wunsch auch direkt veröffentlichen (MCP)
- Seiten an Kolleg:innen schicken (Postkorb), Linksammlung, Sicherung des eigenen Kontos
- als Beta: Eingaben von Schüler:innen speichern, SCORM-Pakete, Videos

**Für Admins**

- Einrichtungsassistent im Browser, Einladungen, Rollen und Rechte, Gruppen für
  mehrere Schulen auf einer Instanz
- Anmeldung über IServ, Zwei-Faktor-Anmeldung für den Admin-Bereich
- Datenschutz-Check beim Hochladen, Audit-Log, Zugriffsgrenzen, befristete Konten
- Updates mit Versionsnummer, Sicherung vorher und Rückweg, auf Wunsch aus dem
  Admin-Bereich

**Technik**

- FastAPI, PostgreSQL 16, Jinja2, Bootstrap, htmx, Alpine.js, alles in Docker Compose
- zwei Hostnamen: Oberfläche und freigegebene Seiten liegen getrennt, damit
  hochgeladene Skripte nicht an die Anmeldung kommen
- alles, was die Oberfläche kann, geht auch über die REST-API (`/docs` in jeder Instanz)
- Vorschaubilder aus einem abgeschotteten Container mit Chromium

![Freigaben einer Seite: zwei Links für zwei Klassen, mit Ablaufdatum und gespeicherten Eingaben](docs/hilfe/bilder/lehrkraefte/freigaben-1.png)

## Selbst betreiben

Du brauchst einen Linux-Server mit Docker, zwei DNS-Einträge und etwa eine
Stunde. Los geht es mit dem [Schnellstart](docs/selfhosting/01-schnellstart.md).

| Anleitung | |
|---|---|
| [Überblick](docs/selfhosting/00-ueberblick.md) | Aufbau, was der Server braucht, Kosten |
| [Schnellstart](docs/selfhosting/01-schnellstart.md) | von der leeren VM zur laufenden Instanz |
| [HTTPS und Proxy](docs/selfhosting/02-tls-und-proxy.md) | eingebauter Caddy oder eigener Proxy |
| [Mail](docs/selfhosting/03-mail.md) | Mailversand einrichten |
| [Sicherung](docs/selfhosting/04-backup-und-restore.md) | 3-2-1 und Wiederherstellung |
| [Updates](docs/selfhosting/05-updates.md) | Versionen, Zwischenstopps, Rückweg |
| [Datenschutz](docs/selfhosting/06-datenschutz-hinweise.md) | was der Betreiber klären muss |
| [Fehlersuche](docs/selfhosting/07-fehlersuche.md) | typische Fehler mit Diagnose |

Die Hilfe für Lehrkräfte und Admins steckt in der App (Menü **Hilfe**) und
liegt unter [`docs/hilfe/`](docs/hilfe/), etwa
[IServ einrichten](docs/hilfe/admin/iserv-einrichten.md) oder
[Backup und Update](docs/hilfe/admin/backup-und-update.md).

![Seite „Seite von einer KI bauen lassen“ mit dem Prompt zum Kopieren](docs/hilfe/bilder/lehrkraefte/ki-1.png)

## Mitmachen

Fehler melden, Ideen vorschlagen, Code beitragen: siehe
[CONTRIBUTING.md](CONTRIBUTING.md). Sicherheitslücken bitte nicht als
öffentliches Issue, sondern wie in [SECURITY.md](SECURITY.md) beschrieben.
Für alle Beiträge gilt der [Verhaltenskodex](CODE_OF_CONDUCT.md).

Wie die Teile zusammenspielen: [docs/ARCHITEKTUR.md](docs/ARCHITEKTUR.md),
Entscheidungen in [docs/adr/](docs/adr/).

## Projektseite

[htmlshare.de](https://htmlshare.de) ist die Instanz und Projektseite des
Maintainers. Dort gibt es kein Hosting für andere Schulen.

## Lizenz und Name

HTMLShare steht unter der **GNU Affero General Public License, Version 3 oder
später** (AGPL-3.0-or-later), siehe [LICENSE](LICENSE). Wer eine veränderte
Fassung im Netz anbietet, muss den Nutzer:innen ihren Quellcode zugänglich
machen. Jede Instanz verlinkt dafür unter `/ueber` und in den Fußzeilen den
Quellcode. Die Adresse einer veränderten Fassung stellt man im Admin-Bereich
unter **Einstellungen**, Karte „Quellcode“ ein.

**Eigene Instanz, Fork, kommerzielles Hosting:** Eine Instanz für die eigene
Schule ist willkommen. Auch ein kommerzielles Angebot ist nach der Lizenz
möglich, wenn der Quellcode offen bleibt und der Urheberhinweis aus
[NOTICE](NOTICE) stehen bleibt. Der Name „HTMLShare“ und das Logo gehören dazu
nicht: Ein Angebot trägt einen eigenen Namen, ein kommerzieller Gebrauch des
Namens braucht eine Absprache (siehe [TRADEMARK.md](TRADEMARK.md)).

Mitgelieferte Bibliotheken und ihre Lizenzen:
[THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md). Zum Namen „HTMLShare“:
[TRADEMARK.md](TRADEMARK.md).
