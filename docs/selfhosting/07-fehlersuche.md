# Fehlersuche

Erst eingrenzen, dann suchen. Alle Befehle laufen im Verzeichnis der
Installation (`/opt/htmlshare`).

```sh
docker compose ps                       # laufen alle Dienste, ist app (healthy)?
curl -fsS http://127.0.0.1:8000/healthz # antwortet die App am Proxy vorbei?
docker compose logs --tail 80 app       # was meldet die App?
docker compose exec app python -m app.doctor   # stimmen die Einstellungen?
```

Antwortet `/healthz` mit `"status":"ok"`, läuft die App. Mehr zur
Startprüfung und zu `/readyz` unter [Prüfen und überwachen](#prüfen-und-überwachen). Dann liegt der
Fehler bei DNS, Zertifikat oder Proxy. Statt `8000` gilt dein `APP_PORT`.

Fehler, die man in der Oberfläche sieht (Anmeldung, Rechte, Mail,
Vorschaubilder, Updates), beschreibt die Hilfe
[`../hilfe/admin/fehlersuche.md`](../hilfe/admin/fehlersuche.md).

## Start

| Wenn … | dann … |
|---|---|
| `docker compose` einen Fehler zu `!override` meldet | ist Compose zu alt. `docker compose version` muss 2.24.4 oder neuer zeigen. |
| Compose meldet `SHARE_HOST fehlt in der .env (Variante A)` oder `TLS_CERT_DIR fehlt …` | fehlt der genannte Wert in der `.env`, siehe [`02-tls-und-proxy.md`](02-tls-und-proxy.md). |
| `app` immer neu startet oder `(unhealthy)` bleibt | steht der Grund im Protokoll der App. Häufig: `APP_SECRET` oder `ENCRYPTION_KEY` fehlt, oder die Datenbank lehnt die Anmeldung ab (nächste Zeile). |
| im Protokoll `password authentication failed` steht | wurde `POSTGRES_PASSWORD` nach dem ersten Start geändert. Postgres übernimmt das Passwort nur beim allerersten Start. Alten Wert zurück in die `.env`, oder das Passwort in der Datenbank ändern (`ALTER USER`). |
| `scripts/deploy.sh` mit `permission denied … docker.sock` abbricht | ist dein Benutzer nicht in der Gruppe `docker` (Schnellstart, Schritt 1), oder du hast dich danach nicht neu angemeldet. |
| `scripts/deploy.sh` mit `Abgelehnt: …` endet | steht der Grund in der Zeile; nichts wurde geändert. Siehe [`05-updates.md`](05-updates.md). |
| Git `dubious ownership` meldet | gehört der Checkout nach der Einrichtung des Update-Dienstes dem Benutzer `htmlupd`. Befehle dann mit `sudo -u htmlupd` davor. |
| `renderer` nicht startet, die App aber schon | fehlen meist User-Namespaces im Kernel oder die Seccomp-Datei. Die App läuft ohne Renderer weiter, nur ohne Vorschaubilder. `docker compose logs --tail 50 renderer` |

## DNS

```sh
getent hosts share.example.org pages.example.org
```

Beide Namen müssen auf die öffentliche Adresse des Servers (A) oder des Proxys
(B) zeigen. Ein neuer Eintrag braucht je nach Anbieter Minuten bis Stunden.
Zeigt der Server selbst etwas anderes als ein Rechner außerhalb, fragt er
einen anderen DNS-Server; das ist für Let's Encrypt egal, für deine Tests
nicht.

## Zertifikat (Variante A und C)

```sh
docker compose logs --tail 100 caddy | grep -iE 'error|challenge|certificate'
```

| Meldung von Caddy | Ursache |
|---|---|
| `NXDOMAIN`, `no valid A records` | DNS-Eintrag fehlt oder gilt noch nicht |
| `Timeout during connect`, `connection refused` | Port 80 oder 443 ist von außen zu (Firewall des Servers oder des Anbieters) |
| `rateLimited`, `too many certificates` | zu viele Versuche; Let's Encrypt sperrt für einige Zeit. Fehler beheben und warten, nicht ständig neu starten |
| `loading certificates: open /certs/…` (C) | Datei fehlt oder heißt anders: `fullchain.pem` und `privkey.pem` in `TLS_CERT_DIR` |
| `certificate is valid for …, not …` im Browser (C) | das Zertifikat deckt nicht beide Hostnamen ab |

Von einem Rechner außerhalb prüfen, ob Port 80 ankommt:

```sh
curl -sI http://share.example.org/ | head -1
```

Erwartet: `HTTP/1.1 308 Permanent Redirect` (Caddy leitet auf https um).

## Ports

```sh
sudo ss -ltnp | grep -E ':(80|443|8000) '
```

Meldet Compose `port is already allocated` oder `address already in use`,
belegt schon ein anderes Programm den Port, oft ein Webserver aus dem
System (`apache2`, `nginx`). Dann diesen beenden oder Variante B nehmen.

## Falscher Host

| Wenn … | dann … |
|---|---|
| die Oberfläche ohne Gestaltung erscheint | rufst du sie unter einer anderen Adresse auf, als im Assistenten eingetragen ist (etwa per IP). |
| `421` mit `WRONG_HOST` oder „Diese Seite ist nur über die konfigurierten Subdomains erreichbar.“ kommt | stimmt der Host-Header nicht mit den eingetragenen Hostnamen überein. Prüfe die Schreibweise unter Admin → Einstellungen, Karte „Branding & Subdomains“, und ob dein Proxy den Host-Header unverändert weitergibt. |
| `/p/…`-Links mit `421` und „Seiten werden nur unter https://… ausgeliefert“ antworten | rufst du den Link unter einer Adresse auf, die die App nicht kennt, etwa per IP. |
| die Oberfläche geht, freigegebene Seiten aber nicht | fehlt der DNS-Eintrag oder der Proxy-Eintrag für `pages.…`, oder das Zertifikat deckt ihn nicht ab. |

```sh
curl -s -o /dev/null -w '%{http_code}\n' -H 'Host: pages.example.org' http://127.0.0.1:8000/p/gibt-es-nicht
```

Erwartet: `404`. Kommt `421`, ist der Hostname in der App anders eingetragen.

## Proxy und `TRUSTED_PROXIES`

Anzeichen: Die Anmelde-Sperre trifft alle gleichzeitig, Cookies tragen kein
`Secure`, der HSTS-Header fehlt.

```sh
curl -sI https://share.example.org/healthz | grep -i strict-transport
docker compose logs --tail 5 app
```

Fehlt die HSTS-Zeile oder steht im Protokoll vorn die Adresse des Proxys statt
die des Browsers, steht der Proxy nicht in `TRUSTED_PROXIES` oder setzt
`X-Forwarded-For` und `X-Forwarded-Proto` nicht. Bei Variante A und C setzt
die Compose-Datei den Wert selbst; dann stimmt meist etwas an einer eigenen
`docker-compose.override.yml` nicht. Nach einer Änderung:
`sh scripts/deploy.sh --rebuild`.

Brechen große Uploads mit `413` ab, ist im Proxy `client_max_body_size` (oder
das Gegenstück) zu klein.

## Mail

| Wenn … | dann … |
|---|---|
| die Testmail mit Zeitüberschreitung scheitert | blockiert eine Firewall den Port, oft Port 25 beim Anbieter des Servers. 587 oder 465 nehmen. |
| `authentication failed` kommt | Benutzer oder Passwort falsch, oder der Anbieter verlangt ein App-Passwort. |
| `certificate verify failed` oder `wrong version number` kommt | passt die Verschlüsselung nicht zum Port: 587 mit STARTTLS, 465 mit SSL/TLS. |
| die Testmail ankommt, Einladungen aber im Spam landen | fehlen SPF oder DKIM für die Domain des Absenders. |

```sh
docker compose logs app | grep -iE 'smtp|mail' | tail -20
```

Mehr in [`03-mail.md`](03-mail.md).

## Speicher

```sh
df -h /
docker system df
```

Ist die Platte voll, fallen zuerst Uploads und Sicherungen aus. Platz schaffen:

```sh
docker image prune -f      # alte Images nach Updates
docker builder prune -f    # Zwischenstände vom Bauen
```

Was in den Volumes liegt:

```sh
docker compose exec app du -sh /app/uploads
docker compose exec db-backup du -sh /backups
```

„Der Speicher deiner Schule ist voll“ beim Hochladen ist etwas anderes: Das
ist eine Grenze in der App für eine ganze Gruppe, einstellbar im
Admin-Bereich.

## Rechte

| Wenn … | dann … |
|---|---|
| das Sicherungsskript mit `Permission denied` scheitert | lief es nicht als root, oder `ZIEL` gehört einem anderen Benutzer. |
| `scripts/deploy.sh` die Sicherung in `~/htmlshare-backups` statt `/var/backups/htmlshare` legt | fehlt dir das Schreibrecht in `/var/backups/htmlshare/<instanz>`. Das ist gewollt, kein Fehler. |
| Caddy den Schlüssel in `TLS_CERT_DIR` nicht lesen kann | liegen die Dateien auf einem Dateisystem, das der Docker-Daemon nicht einbinden darf, oder ein Sicherheitsmodul (SELinux, AppArmor) verhindert es. `docker compose logs caddy` nennt die Datei. |

## Prüfen und überwachen

Ab 0.43 gibt es drei Hilfen, die auch ein Überwachungsprogramm nutzen kann.

**Einstellungen prüfen.** Die Startprüfung liest die `.env` und nennt jeden
Fehler mit Zeile und Vorschlag, ohne Werte zu zeigen:

```sh
docker compose exec app python -m app.doctor   # Umgebung der laufenden App
docker compose run --rm --no-deps -T app python -m app.doctor --env /dev/stdin < .env
```

Der zweite Befehl prüft die Datei selbst, auch vor dem ersten Start. Er
findet Windows-Zeilenenden, Kommentare hinter Werten, Platzhalter wie
`change-me-please`, einen `ENCRYPTION_KEY` in falscher Form und Zeichen im
Datenbank-Passwort, die die Verbindung zerbrechen (`@ : / ? # %`). Ist alles
in Ordnung, steht dort „Keine Befunde.“ Dieselbe Prüfung läuft bei jedem
Start der App; Befunde stehen im Protokoll und als Karte „Startprüfung“
unter Admin → Updates und Wartung. Die App startet in diesem Release
trotzdem.

**Bereitschaft.** `/readyz` antwortet mit 200 `{"status": "ready"}`, wenn
die Datenbank erreichbar ist und auf dem Migrationsstand des Images steht.
Sonst kommt 503 mit `DB_UNREACHABLE` oder `MIGRATION_PENDING`, ohne
Fehlertext. `/healthz` prüft die Datenbank nicht und bleibt der Test für
Docker.

```sh
curl -fsS http://127.0.0.1:8000/readyz
```

**Protokolle.** Die App schreibt im Betrieb eine Zeile JSON je Eintrag
(`ts`, `level`, `logger`, `msg`, bei Fehlern `exc`). Mit `LOG_FORMAT=text`
in der `.env` kommt das alte Format zurück. Alle Container rotieren ihre
Protokolle: höchstens fünf Dateien zu 10 MB je Dienst. Das gilt auch, wenn
Docker sonst einen anderen Protokoll-Treiber nutzt. Nur Fehler der App
zeigen:

```sh
docker compose logs --no-log-prefix app | jq -c 'select(.level=="ERROR" or .level=="WARNING")'
```

## YouTube offline vorhalten

Läuft der Abrufdienst, und welche Version von `yt-dlp` hat er?

```sh
docker compose ps ytfetch
docker compose exec ytfetch python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/healthz').read().decode())"
docker compose logs --tail 50 ytfetch
```

- **`ytfetch` fehlt in `docker compose ps`:** `COMPOSE_PROFILES=youtube-offline`
  steht nicht in der `.env`, oder der Dienst wurde nach dem Eintrag noch nicht
  gestartet (`docker compose up -d`).
- **Admin-Karte „Abrufdienst nicht erreichbar“:** `YTFETCH_TOKEN` fehlt oder
  ist in App und Dienst verschieden. Nach einer Änderung beide neu starten.
- **Aufträge scheitern mit „YouTube verlangt eine Bestätigung“ (`BOT_CHECK`):**
  YouTube hält die Adresse des Servers für einen Bot, häufig bei Rechenzentren.
  HTMLShare umgeht das nicht. Später erneut versuchen.
- **Viele Aufträge scheitern mit „ließ sich nicht holen“ (`FETCH_FAILED`):**
  YouTube hat etwas geändert. Ein neues `yt-dlp` kommt mit dem wöchentlichen
  Image; von Hand: `htmlshare-updater <instanz> ytfetch` (mit `PULL_IMAGES=1`).

## Wenn nichts davon passt

Sammle Version (`curl -fsS http://127.0.0.1:8000/healthz`), die Ausgabe von
`docker compose ps` und die letzten 80 Zeilen des Protokolls, ohne
Passwörter, Tokens und Adressen von Personen. Damit kannst du im Projekt
ein Issue öffnen. Sicherheitslücken gehören nicht in ein Issue, siehe
`SECURITY.md`.
