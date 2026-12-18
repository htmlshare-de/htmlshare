# Schnellstart: von der leeren VM zur laufenden Instanz

Zehn Schritte für die üblichste Einrichtung: ein eigener Server, der aus dem
Internet erreichbar ist, mit dem eingebauten Caddy für HTTPS (Variante A). Steht
schon ein Reverse Proxy vor dem Server, gilt Schritt 6 anders, siehe
[`02-tls-und-proxy.md`](02-tls-und-proxy.md).

In den Beispielen heißen die Hostnamen `share.example.org` und
`pages.example.org`, das Verzeichnis `/opt/htmlshare`. Ersetze sie durch deine.
Alle Befehle laufen als normaler Benutzer mit `sudo`-Recht.

## 1. Docker installieren

Installiere die Docker Engine mit dem Compose-Plugin nach der offiziellen
Anleitung für deine Distribution: <https://docs.docker.com/engine/install/>.
Danach deinen Benutzer in die Gruppe `docker` aufnehmen und neu anmelden:

```sh
sudo usermod -aG docker "$USER"
```

Prüfen:

```sh
docker compose version
```

Erwartet: `Docker Compose version v2.24.4` oder neuer. Ältere Versionen kennen
`!override` in den Compose-Dateien nicht. Dazu brauchst du `git`, `curl` und
`openssl` (unter Debian und Ubuntu: `sudo apt install git curl openssl`).

## 2. DNS-Einträge anlegen

Lege bei deinem DNS-Anbieter zwei Einträge an, die auf die öffentliche Adresse
des Servers zeigen: `share.example.org` und `pages.example.org` (Typ `A`, bei
IPv6 zusätzlich `AAAA`). Prüfen, sobald sie gelten:

```sh
getent hosts share.example.org pages.example.org
```

Erwartet: zweimal die Adresse des Servers. In der Firewall des Servers und des
Anbieters müssen die Ports 80 und 443 (TCP, für HTTP/3 auch 443/UDP) offen sein.
Über Port 80 holt Caddy die Zertifikate.

## 3. Programmstand holen

```sh
sudo install -d -o "$USER" /opt/htmlshare
git clone --branch v0.39.0 https://github.com/htmlshare-de/htmlshare.git /opt/htmlshare
cd /opt/htmlshare
```

Nimm statt `v0.39.0` die neueste Version von der Release-Seite des Projekts.
Alle weiteren Befehle laufen in `/opt/htmlshare`.

Erwartet: `git describe --tags` gibt die Version aus.

## 4. `.env` anlegen und Geheimnisse erzeugen

```sh
cp .env.example .env
chmod 600 .env
for key in POSTGRES_PASSWORD APP_SECRET ENCRYPTION_KEY RENDERER_TOKEN; do
  sed -i "s/^$key=.*/$key=$(openssl rand -hex 32)/" .env
done
```

Erwartet: `grep -c change-me .env` gibt `0` aus.

Lege eine Kopie der `.env` an einem sicheren Ort ab, etwa in einem
Passwort-Manager. Ohne `ENCRYPTION_KEY` sind nach einer Wiederherstellung das
Mail-Passwort, IServ-Zugangsdaten und Zwei-Faktor-Einrichtungen nicht mehr
lesbar.

## 5. Hostnamen und Variante A eintragen

```sh
cat >> .env <<'EOF'

COMPOSE_FILE=docker-compose.yml:docker-compose.caddy.yml
SHARE_HOST=share.example.org
PAGES_HOST=pages.example.org
ACME_EMAIL=admin@example.org
EOF
```

`ACME_EMAIL` ist freiwillig. An diese Adresse schreibt Let's Encrypt, wenn mit
einem Zertifikat etwas nicht stimmt. Prüfen, ob Compose alles findet:

```sh
docker compose config -q && echo ok
```

Erwartet: `ok`. Fehlt ein Wert, nennt Compose ihn, etwa
`SHARE_HOST fehlt in der .env (Variante A)`.

## 6. Bauen und starten

```sh
sh scripts/deploy.sh v0.39.0 --rebuild
```

Das Skript baut die Images aus dem Stand der Version, startet alle Dienste und
wartet, bis die App sich mit dieser Version meldet. Beim ersten Mal dauert das
einige Minuten, weil der Renderer einen Browser mitbringt.

Erwartet: Die letzte Zeile beginnt mit `[deploy] RESULT state=succeeded`.
Danach zeigt `docker compose ps` die Dienste `app`, `caddy`, `db`, `db-backup`
und `renderer`, `app` mit `(healthy)`.

```sh
curl -fsS https://share.example.org/healthz
```

Erwartet: `{"status":"ok","version":"0.39.0",…}`. Kommt stattdessen ein
Zertifikatsfehler, sieh in `docker compose logs caddy` nach (siehe
[`07-fehlersuche.md`](07-fehlersuche.md)).

## 7. Einrichtungsassistent

Öffne `https://share.example.org` im Browser. Der Einrichtungsassistent
(`/setup`) führt in sechs Schritten durch:

1. Willkommen.
2. Erstes Konto. Es wird Superadmin und ist danach angemeldet.
3. Subdomains: **App-Subdomain** `share.example.org`, **Page-Subdomain**
   `pages.example.org`, genau wie `SHARE_HOST` und `PAGES_HOST` in der `.env`.
   Dazu Name und Farbe.
4. Mailversand, siehe [`03-mail.md`](03-mail.md). **Überspringen** geht auch.
5. Zusammenfassung.
6. Fertig.

Die Schritte mit allen Feldern beschreibt die Hilfe
[`../hilfe/admin/installation.md`](../hilfe/admin/installation.md), Abschnitt
„Schritt 5: Einrichtungsassistent“.

## 8. Funktionstest

1. Lege eine Testdatei an, zum Beispiel `test.html` mit dem Inhalt
   `<h1>Hallo</h1>`.
2. Klicke im Dashboard auf **Hochladen** und wähle die Datei.
3. Öffne an der neuen Kachel das ⋮-Menü und wähle **Link kopieren**.
4. Öffne den Link in einem privaten Browserfenster.

Erwartet: Der Link beginnt mit `https://pages.example.org/p/` und zeigt
„Hallo“, ohne Anmeldung. Danach die Testseite wieder löschen.

## 9. Erste Sicherung außer Haus

Die tägliche Sicherung des Containers `db-backup` liegt auf demselben Server
und enthält die hochgeladenen Dateien nicht. Richte jetzt die Sicherung nach
[`04-backup-und-restore.md`](04-backup-und-restore.md) ein und lass sie einmal
von Hand laufen.

Erwartet: Am Sicherungsziel liegen eine Datei `db-….sql.gz` und eine Datei
`uploads-….tar.gz`.

## 10. Was danach kommt

- Einen zweiten Superadmin anlegen, damit du dich nicht aussperrst
  ([`../hilfe/admin/rollen-und-rechte.md`](../hilfe/admin/rollen-und-rechte.md)).
- Impressum, Datenschutzerklärung und Nutzungsbedingungen eintragen
  ([`06-datenschutz-hinweise.md`](06-datenschutz-hinweise.md)).
- Die Zwei-Faktor-Anmeldung für den Admin-Bereich einschalten
  ([`../hilfe/admin/konfiguration.md`](../hilfe/admin/konfiguration.md)).
- Updates planen: [`05-updates.md`](05-updates.md).
- Lehrkräfte einladen ([`../hilfe/admin/benutzer.md`](../hilfe/admin/benutzer.md)).

> **Achtung:** `docker compose down -v` löscht die Datenbank und alle
> hochgeladenen Dateien. Zum Anhalten genügt `docker compose stop`.
