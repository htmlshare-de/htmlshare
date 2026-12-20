# Variante B mit Nginx Proxy Manager

Nginx Proxy Manager (NPM) ist eine Weboberfläche für Nginx und holt die
Zertifikate selbst bei Let's Encrypt. HTMLShare braucht dort **einen
Proxy-Host mit beiden Hostnamen** oder zwei Proxy-Hosts mit denselben
Einstellungen.

> Diese Anleitung ist am laufenden Stack nicht getestet worden. Sie folgt den
> Pflichtangaben aus [`../02-tls-und-proxy.md`](../02-tls-und-proxy.md), die
> für jeden Proxy gelten.

## Proxy-Host anlegen

Unter **Hosts → Proxy Hosts → Add Proxy Host**:

| Reiter | Feld | Wert |
|---|---|---|
| Details | Domain Names | `share.example.org` und `pages.example.org` |
| Details | Scheme | `http` |
| Details | Forward Hostname / IP | Adresse des Hosts mit dem HTMLShare-Stack |
| Details | Forward Port | `APP_PORT` aus der `.env` (Vorgabe `8000`) |
| Details | Websockets Support | aus (HTMLShare braucht keine) |
| SSL | SSL Certificate | „Request a new SSL Certificate“, beide Namen |
| SSL | Force SSL | an |
| SSL | HTTP/2 Support | an |
| SSL | HSTS | aus lassen, HSTS setzt HTMLShare selbst |

Im Reiter **Advanced** (Custom Nginx Configuration):

```nginx
client_max_body_size 256m;
proxy_read_timeout 300s;
proxy_send_timeout 300s;
```

Schaltet ihr die Video-Umwandlung ein (Admin → Einstellungen → Funktionen → Videos), braucht die
Upload-Adressen für Originale eine größere Grenze (Vorgabe 500 MB): die im
Dashboard und die Einmal-Adresse `/vu/…` für KI-Assistenten. Ergänze dafür im
selben Feld:

```nginx
location ~ ^/(api/v1/video-jobs/upload|vu/[^/]+)$ {
    client_max_body_size 510m;
    proxy_pass $forward_scheme://$server:$port;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 600s;
    proxy_send_timeout 600s;
}
```

Eine eigene `location` übernimmt nichts aus dem Proxy-Host, deshalb stehen
`proxy_pass` und die Header darin. `$forward_scheme`, `$server` und `$port`
setzt NPM aus dem Reiter **Details**. Stellst du im Admin-Bereich eine größere
Grenze für Originale ein, heb `client_max_body_size` mit an.

NPM gibt den Host-Header von sich aus unverändert weiter und setzt
`X-Forwarded-For` und `X-Forwarded-Proto`. Mehr ist nicht nötig.

## In der `.env` des Stacks

```sh
# Adresse, unter der die App den NPM sieht (meist die IP des NPM-Hosts)
TRUSTED_PROXIES=192.0.2.20
```

Danach die App neu starten (`docker compose up -d app`).

## Prüfen

- `https://share.example.org/healthz` meldet die Version.
- `docker compose logs --tail 5 app` zeigt nach einem Aufruf vorn die Adresse
  des Browsers, nicht die des NPM. Steht dort die NPM-Adresse, stimmt
  `TRUSTED_PROXIES` nicht.
- Eine Seite hochladen und den Link auf `pages.example.org` öffnen.
