---
titel: Installation
rolle: admin
routen: ["/setup"]
nur_superadmin: true
stand: 2026-12-20
---

Diese Seite führt dich von einem leeren Server bis zur fertig eingerichteten Instanz. Du brauchst dafür Zugriff auf die Kommandozeile des Servers. Die Beispiele verwenden die Adressen `share.example.org` und `pages.example.org` und das Verzeichnis `/opt/htmlshare`; ersetze sie durch deine eigenen. Eine ausführlichere Anleitung mit allen Varianten steht in der [Selbsthosting-Doku](https://github.com/htmlshare-de/htmlshare/blob/main/docs/selfhosting/00-ueberblick.md) des Projekts.

## Was du brauchst

- Einen Linux-Server mit **Docker** und **Docker Compose** (Docker Compose startet mehrere zusammengehörige Programme, sogenannte Container, mit einem Befehl).
- **Git**, um den Programmstand zu holen.
- **HTTPS** über einen Reverse Proxy. Ein Reverse Proxy nimmt die Anfragen aus dem Internet entgegen und reicht sie an die App weiter. HTMLShare bringt einen mit (Caddy, holt die Zertifikate selbst); du kannst auch einen vorhandenen nutzen, etwa Nginx oder Nginx Proxy Manager.
- **Zwei Adressen (Subdomains)**, die beide auf den Reverse Proxy zeigen:
  - `share.example.org` für die Oberfläche, in der Lehrkräfte arbeiten,
  - `pages.example.org` für die freigegebenen Seiten, die Schüler:innen öffnen.
- Optional einen Mailserver (SMTP) für Einladungen und „Passwort vergessen“.
- Etwa 1 GB freien Platz zusätzlich für den Container, der die Vorschaubilder erzeugt.

> **Achtung:** Die Trennung in zwei Adressen ist eine Sicherheitsfunktion. Hochgeladene Seiten enthalten fremde Skripte. Liefen sie unter derselben Adresse wie die Oberfläche, könnten sie die Anmeldung einer Lehrkraft auslesen. Richte deshalb immer beide Adressen ein.

## Schritt 1: Programmstand holen

Dieser Befehl legt das Verzeichnis an und lädt HTMLShare in einer festen Version hinein:

```sh
sudo install -d -o "$USER" /opt/htmlshare
git clone --branch v0.39.0 https://github.com/htmlshare-de/htmlshare.git /opt/htmlshare
cd /opt/htmlshare
```

Nimm statt `v0.39.0` die neueste Version von der Release-Seite des Projekts. Alle weiteren Befehle führst du in diesem Verzeichnis aus.

## Schritt 2: Die Datei `.env` anlegen

Die Datei `.env` enthält die Grundeinstellungen und die geheimen Schlüssel deiner Instanz. Dieser Befehl kopiert die Vorlage:

```sh
cp .env.example .env
```

Erzeuge dann vier zufällige Schlüssel. Jeder Aufruf gibt eine neue Zeichenkette aus:

```sh
openssl rand -hex 32
```

Öffne `.env` in einem Editor (zum Beispiel `nano .env`) und trage die Werte ein:

| Variable | Bedeutung | Was du einträgst |
|---|---|---|
| `COMPOSE_PROJECT_NAME` | Vorsilbe für die Namen der Container | kann `htmlshare` bleiben |
| `APP_NAME` | Anzeigename; lässt sich später in der Oberfläche ändern | z. B. `HTMLShare` |
| `APP_THEME_COLOR` | Akzentfarbe; später änderbar | z. B. `#0d6efd` |
| `APP_PORT` | Port, unter dem die App auf dem Server erreichbar ist | `8000`, wenn frei |
| `TRUSTED_PROXIES` | IP-Adresse deines Reverse Proxys (mehrere mit Komma) | z. B. `192.0.2.10` |
| `POSTGRES_PASSWORD` | Passwort der Datenbank | ein eigenes, langes Passwort |
| `APP_SECRET` | sichert die Anmeldung (Sitzungs-Cookies) | 1. Zufallswert |
| `ENCRYPTION_KEY` | verschlüsselt hinterlegte Geheimnisse in der Datenbank | 2. Zufallswert |
| `RENDERER_TOKEN` | Kennwort zwischen App und Vorschaubild-Container | 3. Zufallswert |
| `MAX_UPLOAD_MB` | größte erlaubte Datei je Upload | `10` oder mehr |
| `MAX_VERSIONS` | wie viele Versionen je Seite aufbewahrt werden | `10` |
| `PREVIEWS_ENABLED` | automatische Vorschaubilder an (`true`) oder aus (`false`) | `true` |
| `LOG_LEVEL` | Ausführlichkeit der Protokolle | `INFO` |

`STORAGE_QUOTA_MB` wird nicht mehr ausgewertet. Den Speicher je Konto stellst du später in der Oberfläche ein (siehe [Konfiguration](konfiguration.md)).

> **Achtung:** Ändere `POSTGRES_PASSWORD`, `APP_SECRET` und `ENCRYPTION_KEY` **vor** dem ersten Start und danach nicht mehr. Bewahre die `.env` zusätzlich an einem sicheren Ort auf (Passwort-Manager). Geht `ENCRYPTION_KEY` verloren, sind das hinterlegte Mail-Passwort, GitHub-Zugänge und alle Zwei-Faktor-Einrichtungen unlesbar.

## Schritt 3: Starten

Dieser Befehl baut die Container und startet sie im Hintergrund. Der erste Start dauert einige Minuten, weil der Browser für die Vorschaubilder geladen wird.

```sh
docker compose up -d --build
```

Prüfe danach, ob alles läuft. Der Befehl listet die Container mit ihrem Zustand:

```sh
docker compose ps
```

Du solltest vier Container sehen: `app` (die Anwendung), `renderer` (Vorschaubilder), `db` (Datenbank) und `db-backup` (tägliche Sicherung der Datenbank), mit dem eingebauten Proxy dazu `caddy`. Bei `app` steht nach kurzer Zeit `healthy`.

Dieser Befehl fragt die App direkt auf dem Server ab und zeigt Zustand und Version:

```sh
curl -fsS http://127.0.0.1:8000/healthz
```

Die Antwort sieht etwa so aus: `{"status":"ok","version":"0.12.0","commit":"…"}`. Hast du `APP_PORT` geändert, setze deinen Port ein.

## Schritt 4: HTTPS für beide Adressen

Beide Adressen, `share.example.org` und `pages.example.org`, brauchen HTTPS und führen zur selben App. Die App erkennt an der aufgerufenen Adresse selbst, ob sie die Oberfläche oder eine freigegebene Seite ausliefern soll. Es gibt drei Wege; die Einzelheiten stehen in [TLS und Proxy](https://github.com/htmlshare-de/htmlshare/blob/main/docs/selfhosting/02-tls-und-proxy.md):

- **A: eingebauter Caddy.** Trage in der `.env` `SHARE_HOST`, `PAGES_HOST` und `ACME_EMAIL` ein und setze `COMPOSE_FILE=docker-compose.yml:docker-compose.caddy.yml`. Caddy holt die Zertifikate selbst; die Ports 80 und 443 müssen frei und von außen erreichbar sein.
- **B: vorhandener Proxy** (Nginx, Nginx Proxy Manager, Traefik). Er leitet beide Adressen an `http://<IP-des-Docker-Servers>:8000` weiter und reicht `Host`, `X-Forwarded-For` und `X-Forwarded-Proto` durch. Fertige Beispiele liegen im Projekt unter `docs/selfhosting/beispiele/`.
- **C: eigene Zertifikate**, etwa von der Schulträger-IT, mit dem eingebauten Caddy.

Bei B gilt außerdem:

- Die erlaubte Größe einer Anfrage (bei Nginx `client_max_body_size`) muss mindestens so groß sein wie die größte Datei, die du zulässt: `MAX_UPLOAD_MB`, SCORM-Pakete (Vorgabe bis 50 MB), Videos (Vorgabe bis 20 MB, höchstens 50 MB) und ZIP-Pakete (bis 200 MB).
- Die IP-Adresse des Reverse Proxys muss in `TRUSTED_PROXIES` in der `.env` stehen. Sonst sieht die App jeden Aufruf als Aufruf des Proxys und setzt keine sicheren Cookies. Nach einer Änderung der `.env` startest du neu mit `docker compose up -d`.

## Schritt 5: Einrichtungsassistent

Öffne im Browser `https://share.example.org`. Solange die Instanz nicht eingerichtet ist, erscheint automatisch der Einrichtungsassistent (`/setup`) mit sechs Schritten. Oben rechts steht „Schritt 1 von 6“.

1. **Willkommen!** Klicke auf **Los geht's**.
2. **Erstes Administrator-Konto.** Trage **Vorname**, **Nachname**, **E-Mail (Login)** und **Passwort (min. 10 Zeichen)** ein und klicke auf **Speichern & weiter**. Dieses Konto wird Superadmin und ist danach sofort angemeldet.
3. **Subdomains & Branding.** Das Feld **App-Subdomain (Lehrkräfte)** ist mit der Adresse vorbelegt, unter der du die Seite gerade aufrufst. Trage bei **Page-Subdomain (öffentliche Links)** die zweite Adresse ein, dazu **App-Name (Anzeige)** und **Akzentfarbe**. Klicke auf **Speichern & weiter**.
   Weicht die eingetragene App-Subdomain von der aufgerufenen Adresse ab, erscheint der Hinweis „Adresse weicht ab.“ Prüfe die Schreibweise. Nur wenn die Adresse wirklich stimmt (etwa weil du den Assistenten vor dem DNS-Eintrag per IP aufrufst), klicke auf **Adresse stimmt, trotzdem speichern**.
4. **SMTP — Mailversand.** Trage **SMTP-Host**, **Port**, **Verschlüsselung**, bei Bedarf **Benutzer** und **Passwort / API-Key**, die **Absenderadresse** und einen **Test-Mail-Empfänger** ein. **Testen & speichern** verschickt eine Test-Mail; klappt das, erscheint „Test-Mail erfolgreich verschickt.“, sonst eine Fehlermeldung. Mit **Überspringen** richtest du Mail später ein; Einladungs-Links zeigt die Benutzerverwaltung dann zum Kopieren an.
5. **Zusammenfassung.** Du siehst, was eingerichtet ist. Klicke auf **Einrichtung abschließen**.
6. **Einrichtung abgeschlossen.** Mit **Zum Dashboard** gelangst du in die App.

> **Achtung:** Nach dem Abschluss liefert die App ihre Oberfläche nur noch unter der eingetragenen App-Subdomain vollständig aus. Unter einer anderen Adresse (zum Beispiel der IP) fehlen dann Skripte und Gestaltung.

## Nach der Einrichtung

Diese Schritte lohnen sich direkt im Anschluss:

1. **Zweiten Superadmin anlegen.** So sperrst du dich nicht aus, wenn ein Konto ausfällt. Siehe [Rollen und Rechte](rollen-und-rechte.md).
2. **Zwei-Faktor-Anmeldung** für den Admin-Bereich einschalten. Siehe [Konfiguration](konfiguration.md).
3. **Mailversand prüfen** unter Admin → **Einstellungen**, Reiter **Mail**, Karte „SMTP-Mailversand“ → **Test senden**.
4. **Nutzungsbedingungen** anpassen und gegenlesen lassen. Siehe [Nutzungsbedingungen](nutzungsbedingungen.md).
5. **Impressum und Datenschutz** eintragen. Siehe [Konfiguration](konfiguration.md).
6. **Sicherung der Dateien** einrichten: Die Datenbank wird täglich automatisch gesichert, die hochgeladenen Dateien nicht. Siehe [Backup und Update](backup-und-update.md).
7. **Lehrkräfte einladen.** Siehe [Benutzer verwalten](benutzer.md).

## Nützliche Befehle

Protokoll der App fortlaufend anzeigen (Abbruch mit Strg+C):

```sh
docker compose logs -f app
```

Alle Container anhalten, ohne Daten zu löschen:

```sh
docker compose stop
```

Wieder starten:

```sh
docker compose up -d
```

> **Achtung:** Verwende nie `docker compose down -v`. Die Option `-v` löscht die Datenbank und alle hochgeladenen Dateien.
