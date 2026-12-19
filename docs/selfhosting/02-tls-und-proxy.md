# HTTPS und Reverse Proxy

HTMLShare spricht selbst nur HTTP auf `APP_PORT`. HTTPS macht ein Reverse
Proxy davor. Es gibt drei Wege:

| Variante | Proxy | Zertifikate | Dateien |
|---|---|---|---|
| **A** | eingebauter Caddy | holt Caddy selbst bei Let's Encrypt | `docker-compose.caddy.yml`, `deploy/caddy/Caddyfile` |
| **B** | dein eigener (Nginx, Caddy, Nginx Proxy Manager, …) | macht dein Proxy | Beispiele in [`beispiele/`](beispiele/) |
| **C** | eingebauter Caddy | eigene Dateien, etwa vom Schulträger | zusätzlich `docker-compose.tls-dateien.yml`, `deploy/caddy/Caddyfile.dateien` |

Ohne weitere Einstellung gilt B: Die App lauscht auf `APP_PORT` (Vorgabe
`8000`), und du leitest deinen Proxy darauf. A und C schaltest du über
`COMPOSE_FILE` in der `.env` ein.

## Welche Variante?

1. **Läuft auf dem Server schon ein Webserver auf Port 80 oder 443, oder steht
   ein Proxy davor** (Nginx Proxy Manager, Proxy des Schulnetzes, Load
   Balancer des Anbieters)? → **B**.
2. **Bekommst du die Zertifikate als Dateien** (Schulträger, eigene CA,
   Wildcard-Zertifikat aus einem anderen System)? → **C**.
3. **Sonst**, wenn der Server aus dem Internet auf Port 80 und 443 erreichbar
   ist → **A**. Das ist der kürzeste Weg.
4. Ist der Server gar nicht aus dem Internet erreichbar (nur im Schulnetz), kann
   Let's Encrypt keine Zertifikate per HTTP ausstellen. → **C** mit Zertifikaten
   aus deinem Netz, oder **B** mit einem Proxy, der die DNS-Challenge kann.

Für alle Varianten gilt: Beide Hostnamen (`share.…` und `pages.…`) brauchen
einen DNS-Eintrag, und das Zertifikat muss beide abdecken. Die Hostnamen
trägst du außerdem im Einrichtungsassistenten ein, genau gleich geschrieben.

## Variante A: eingebauter Caddy mit Let's Encrypt

In die `.env`:

```sh
COMPOSE_FILE=docker-compose.yml:docker-compose.caddy.yml
SHARE_HOST=share.example.org
PAGES_HOST=pages.example.org
ACME_EMAIL=admin@example.org
```

Dann starten oder neu starten, bei einer laufenden Instanz mit
`sh scripts/deploy.sh --rebuild`, sonst wie im
[Schnellstart](01-schnellstart.md).

Was die Datei ändert:

- Ein Dienst `caddy` (feste Version) nimmt Port 80 und 443 an, leitet http auf
  https um und holt die Zertifikate. Sie liegen im Volume `caddy-data`.
- Caddy und die App teilen ein eigenes Netz `edge` mit festen Adressen. Die App
  glaubt Angaben zur Client-Adresse nur von Caddy; `TRUSTED_PROXIES` aus der
  `.env` gilt dann nicht.
- Die App lauscht am Host nur noch auf `127.0.0.1:${APP_PORT}`. Dort prüft
  `scripts/deploy.sh`, ob sie läuft. Von außen ist nur Caddy erreichbar.
- Datenbank und Renderer hängen nicht im Netz `edge`.

Voraussetzungen: Port 80 und 443 sind aus dem Internet offen, beide
DNS-Einträge zeigen auf den Server. Let's Encrypt prüft über Port 80 oder 443,
ob der Server zum Namen gehört.

**Wildcard-Zertifikat** (`*.example.org`): Das geht nur über die DNS-Challenge.
Caddy braucht dafür ein Modul für deinen DNS-Anbieter und damit ein eigenes
Image (`xcaddy build --with github.com/caddy-dns/<anbieter>`). Das Projekt
liefert das nicht mit. Wer es braucht, ersetzt in einer eigenen
`docker-compose.override.yml` das Image und das Caddyfile.

## Variante B: eigener Reverse Proxy

Dein Proxy leitet beide Hostnamen an `http://<server>:<APP_PORT>` weiter.
Jeder Proxy muss:

1. den **Host-Header unverändert** weitergeben. Die App entscheidet daran, ob
   sie die Oberfläche oder freigegebene Seiten ausliefert.
   `X-Forwarded-Host` wertet sie nicht aus.
2. **`X-Forwarded-For`** mit der Adresse des Browsers und **`X-Forwarded-Proto`**
   setzen. Nur dann erkennt die App HTTPS, setzt `Secure` an Cookies und den
   HSTS-Header und zählt Zugriffsgrenzen je Browser statt für alle gemeinsam.
3. in der `.env` unter **`TRUSTED_PROXIES`** stehen, mit der Adresse, unter der
   die App den Proxy sieht. Mehrere Adressen trennst du mit Komma.
4. Uploads bis **256 MB** durchlassen (`client_max_body_size` bei Nginx).
   `MAX_UPLOAD_MB` gilt für einzelne Dateien; ein Paket (ZIP-Import) darf bis
   200 MB groß sein, SCORM-Pakete, Videos und Sicherungen der Konten haben
   eigene Grenzen im Admin-Bereich. Mit eingeschalteter Video-Umwandlung
   kommen Originale bis zu ihrer eigenen Grenze (Vorgabe 500 MB) über
   `/api/v1/video-jobs/upload` und über die Einmal-Adressen `/vu/…` für
   KI-Assistenten. Erlaube die größere Grenze nur dort, mit
   `proxy_read_timeout` von 600 s; die Beispiele unten zeigen das. Caddy hat
   keine eigene Grenze für Uploads.

Den HSTS-Header setzt die App selbst; setze ihn im Proxy nicht zusätzlich.
Websockets braucht HTMLShare nicht. Gepuffert werden darf: Es gibt keine
Server-Sent Events, gestreamt werden nur Dateien und Bilder.

Nach einer Änderung an `TRUSTED_PROXIES`:

```sh
sh scripts/deploy.sh --rebuild
```

Beispiele, jeweils mit Kommentaren:

- [`beispiele/caddy-extern.Caddyfile`](beispiele/caddy-extern.Caddyfile): Caddy auf einem anderen Host
- [`beispiele/nginx-extern.conf`](beispiele/nginx-extern.conf): Nginx mit Zertifikaten von certbot
- [`beispiele/npm.md`](beispiele/npm.md): Nginx Proxy Manager

## Variante C: eingebauter Caddy mit eigenen Zertifikaten

Leg das Zertifikat mit der ganzen Kette als `fullchain.pem` und den
Schlüssel als `privkey.pem` in einen Ordner, etwa `/etc/htmlshare/certs`:

```sh
sudo install -d -m 0755 /etc/htmlshare/certs
sudo install -m 0644 fullchain.pem /etc/htmlshare/certs/fullchain.pem
sudo install -m 0600 privkey.pem /etc/htmlshare/certs/privkey.pem
```

Caddy läuft im Container als root und liest den Schlüssel trotz `0600`. Das
Zertifikat muss beide Hostnamen enthalten (als Subject Alternative Name oder
als Wildcard).

In die `.env`:

```sh
COMPOSE_FILE=docker-compose.yml:docker-compose.caddy.yml:docker-compose.tls-dateien.yml
SHARE_HOST=share.example.org
PAGES_HOST=pages.example.org
TLS_CERT_DIR=/etc/htmlshare/certs
```

Caddy bindet den Ordner nur lesend ein, holt keine Zertifikate und leitet
weiter http auf https um. Nach jeder Verlängerung lädt Caddy die neuen
Dateien mit:

```sh
docker compose exec caddy caddy reload --config /etc/caddy/Caddyfile
```

Am besten hängst du diesen Befehl an das Werkzeug, das die Zertifikate
erneuert. Mit einem eigenen Nginx statt Caddy ist das Variante B; das
Nginx-Beispiel zeigt die Zeilen für eigene Zertifikatsdateien.

## Prüfen

```sh
curl -sI https://share.example.org/healthz | grep -iE '^(HTTP|strict-transport)'
curl -s -o /dev/null -w '%{http_code}\n' https://pages.example.org/p/gibt-es-nicht
```

Erwartet: `HTTP/2 200` und eine Zeile `strict-transport-security`, dann `404`.
Fehlt HSTS, kommt `X-Forwarded-Proto` nicht an oder der Proxy steht nicht in
`TRUSTED_PROXIES`.

Ob die App die Adresse des Browsers sieht, zeigt ihr Protokoll. Ruf
`https://share.example.org/healthz` im Browser auf und dann auf dem Server:

```sh
docker compose logs --tail 5 app
```

Erwartet: In der Zeile mit `GET /healthz` steht vorn die Adresse deines
Browsers (bzw. deines Internetanschlusses), nicht die des Proxys. Steht dort
der Proxy, fehlt er in `TRUSTED_PROXIES` oder setzt `X-Forwarded-For` nicht.

Was am Testsystem geprüft ist und was nicht: A und C liefen mit Caddys
interner CA und einem selbst erzeugten Zertifikat, das Nginx-Beispiel mit
Nginx 1.29. Nicht geprüft sind ein echtes Zertifikat von Let's Encrypt, der
Nginx Proxy Manager und die DNS-Challenge.
