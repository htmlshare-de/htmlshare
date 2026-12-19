# Überblick: HTMLShare selbst betreiben

HTMLShare ist ein Werkzeug für den Schulalltag. Lehrkräfte laden HTML-Seiten
hoch, zum Beispiel Arbeitsblätter, Quizze oder kleine Lernanwendungen, die sie
selbst oder mit einer KI gebaut haben. Jede Seite bekommt einen festen Link,
den Schüler:innen ohne Konto öffnen. Dazu kommen Ordner, Versionen, Passwörter
und Ablaufdaten für Freigaben, Gruppen für mehrere Schulen und eine
Anmeldung über IServ.

Diese Anleitung richtet sich an Menschen, die einen Linux-Server mit Docker
betreuen können, aber HTMLShare noch nie gesehen haben. Sie beschreibt eine
Instanz für eine Schule oder einen Schulverbund.

> Das Projekt kommt ohne Support und ohne Garantie für Wartung. Wer eine
> Instanz betreibt, ist für sie verantwortlich: für Updates, Sicherungen und
> den Datenschutz (siehe [`06-datenschutz-hinweise.md`](06-datenschutz-hinweise.md)).

## Aufbau in zehn Zeilen

1. `app`: die Anwendung (FastAPI). Sie liefert die Oberfläche, die API und die
   freigegebenen Seiten aus und spielt beim Start neue Datenbank-Versionen ein.
2. `db`: PostgreSQL 16. Nur `app` und `db-backup` erreichen sie.
3. `db-backup`: zieht einmal am Tag eine Sicherung der Datenbank und hält 30 Tage vor.
4. `renderer`: erzeugt Vorschaubilder mit Chromium, streng abgeschottet,
   ohne Datenbank und ohne Port nach außen. Ohne ihn läuft alles, nur ohne Bilder.
   Ebenso abgeschottet wandelt `transcoder` Videos in H.264 um, wenn ein
   Superadmin das einschaltet (Vorgabe aus).
5. Ein Reverse Proxy macht HTTPS: der eingebaute `caddy` (Variante A oder C)
   oder ein eigener (Variante B), siehe [`02-tls-und-proxy.md`](02-tls-und-proxy.md).
6. Zwei Hostnamen zeigen auf dieselbe App: `share.…` für die Oberfläche,
   `pages.…` für die freigegebenen Seiten. Die Trennung ist eine Sicherheitsfunktion.
7. Netze: `internal` (app, db, db-backup), `render` (app, renderer), `transcode` (app, transcoder), bei A und C dazu `edge` (app, caddy).
8. Daten liegen in Docker-Volumes: `db-data`, `db-backups`, `uploads`, `video-in` und `video-out` (nur während einer Umwandlung), bei A und C `caddy-data`.
9. Alle Einstellungen für den Start stehen in der `.env`, alles Weitere stellt
   man im Browser ein (Einrichtungsassistent, Admin-Bereich).
10. Updates laufen über `scripts/deploy.sh` mit einer Versionsnummer, siehe [`05-updates.md`](05-updates.md).

Warum zwei Hostnamen? Hochgeladene Seiten enthalten fremde Skripte. Liefen sie
unter derselben Adresse wie die Oberfläche, könnten sie die Anmeldung einer
Lehrkraft lesen. Unter `pages.…` gibt es keine Anmeldung, die sie lesen
könnten. Mehr dazu in [`../architecture.md`](../architecture.md).

## Was der Server braucht

| | Empfehlung | Anmerkung |
|---|---|---|
| CPU | 2 vCPU | Vorschaubilder kosten kurz Rechenzeit; eine Video-Umwandlung belegt einen Kern (`TRANSCODER_CPUS`) |
| RAM | 4 GB | Renderer und Umwandlungsdienst dürfen je bis 1 GB nehmen |
| Platte | 20 GB plus Uploads | die Images brauchen rund 5 GB, davon fast 4 GB für den Renderer; mit Video-Umwandlung dazu Arbeitsplatz für Originale (Vorgabe höchstens 2 GB) |
| System | Linux mit Docker Engine und Docker Compose 2.24.4 oder neuer | geprüft mit Debian 13; Windows und macOS nicht |
| Netz | zwei DNS-Einträge, bei Variante A die Ports 80 und 443 aus dem Internet | |
| Optional | ein Mailkonto (SMTP) | ohne Mail gibt es Einladungslinks zum Kopieren |

Den Platz für Uploads bestimmen Lehrkräfte und der Speicher je Konto (Vorgabe
500 MB, im Admin-Bereich einstellbar). Für 50 Lehrkräfte, die ihn ausschöpfen,
sind das 25 GB.
Sicherungen brauchen noch einmal so viel, auf einem anderen System (siehe
[`04-backup-und-restore.md`](04-backup-und-restore.md)).

## Was es grob kostet

Eine gemietete VM dieser Größe kostet je nach Anbieter einige Euro bis etwa
fünfzehn Euro im Monat. Dazu kommen die Domain und Speicher für die Sicherung
außer Haus, jeweils meist wenige Euro. Ein vorhandener Server der Schule oder
des Schulträgers tut es auch. Wichtiger als der Preis: Der Anbieter verarbeitet
personenbezogene Daten im Auftrag und braucht einen Vertrag dafür (siehe
[`06-datenschutz-hinweise.md`](06-datenschutz-hinweise.md)).

## Die Anleitungen

| Datei | Inhalt |
|---|---|
| [`01-schnellstart.md`](01-schnellstart.md) | in zehn Schritten von der leeren VM zur laufenden Instanz |
| [`02-tls-und-proxy.md`](02-tls-und-proxy.md) | HTTPS: eingebauter Caddy, eigener Proxy oder eigene Zertifikate |
| [`03-mail.md`](03-mail.md) | Mailversand einrichten |
| [`04-backup-und-restore.md`](04-backup-und-restore.md) | Sicherung nach 3-2-1 und Wiederherstellung |
| [`05-updates.md`](05-updates.md) | Updates, Zwischenstopps, Rückweg |
| [`06-datenschutz-hinweise.md`](06-datenschutz-hinweise.md) | was der Betreiber klären muss |
| [`07-fehlersuche.md`](07-fehlersuche.md) | typische Fehler und wie man sie findet |

Die Hilfe für Admins und Lehrkräfte steckt in der App selbst (Menü **Hilfe**)
und liegt als Text unter [`../hilfe/`](../hilfe/).
