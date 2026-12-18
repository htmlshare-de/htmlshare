# ADR 0004 — Vorschaubilder über einen eigenen Renderer-Container

Datum: 2026-10-12
Status: **angenommen** (Ebene 1 + 2 freigegeben, ADR 0004)

## Kontext

Die Kacheln im Dashboard sollen automatisch ein Bild der Seite zeigen. Ein
Bild einer HTML-Seite braucht einen echten Browser, der sie rendert —
einschließlich JavaScript, denn viele Unterrichtsseiten bauen ihren Inhalt
erst per Skript auf.

Damit läuft **fremder Code auf dem Server**: hochgeladenes HTML, auch von
Kolleg:innen über den Postkorb. Ohne Schutz könnte so eine Seite vom Server
aus interne Adressen abrufen (Datenbank, Reverse Proxy, Hypervisor,
Tailscale-Netz). Das bestimmt die Architektur.

## Entscheidung

### Eigener Container `renderer`

Chromium (Playwright) läuft in einem eigenen Dienst, nicht im App-Container
(ein Prozess pro Container). Der Dienst hat genau einen Endpunkt:
„rendere Verzeichnis X, Einstiegsdatei Y“ → PNG.

Er bekommt nur, was er braucht:

- das Upload-Volume **nur lesend**,
- ein eigenes Kennwort (`RENDERER_TOKEN`) — **keine** Datenbank-Zugangsdaten,
  kein `APP_SECRET`, kein `ENCRYPTION_KEY`,
- ein eigenes Netz `render` mit der App; im Netz `internal` (Datenbank) hängt
  er nicht,
- keinen veröffentlichten Port.

Gehärtet: Nicht-Root (`pwuser`), schreibgeschütztes Wurzel-Dateisystem,
`cap_drop: ALL`, `no-new-privileges`, Speicher- und Prozess-Limit. Die
Chromium-Sandbox bleibt **an**; dafür braucht der Container das
Seccomp-Profil von Playwright (User-Namespaces) und `SYS_CHROOT` in der
Capability-Obergrenze — ohne startet der Browser nicht (auf der Docker-VM
ausprobiert). Der Prozess selbst hält die Fähigkeit nicht.

### Chromium ohne eigenen Netzweg

Die Seite wird unter der erfundenen Adresse `http://vorschau.invalid/`
geladen. **Jede** Anfrage wird abgefangen und vom Renderer-Code beantwortet:

- Dateien der Seite kommen direkt aus dem Versions-Verzeichnis (mit
  Pfad-Prüfung). Es gibt weder Cookies noch signierte Links noch
  Zugriffszähler.
- Externe Adressen (CDN-Stile, Schriften) sind erlaubt — sonst sähen viele
  Vorschauen ungestylt aus. Der Renderer löst den Namen selbst auf, verlangt,
  dass alle Adressen öffentlich sind (`ipaddress.is_global`), und verbindet
  sich **genau zu der geprüften Adresse**. Zwischen Prüfung und Abruf greift
  damit kein DNS-Trick. Weiterleitungen werden Station für Station neu
  geprüft. Nur `GET`/`HEAD`, ohne Cookies, Zugangsdaten und Referer.
- Chromium selbst hängt an einem toten Proxy. Was nicht abgefangen wird
  (WebSockets, WebRTC, Beacons), läuft ins Leere.

Grenzen: 20 s je Seite, 5 s und 5 MB je Abruf, 80 Abrufe je Seite, ein
Render zur Zeit.

### Warteschlange in der Datenbank, Job im App-Prozess

Jede neue aktive Version setzt `pages.preview_state = 'pending'`. Ein
APScheduler-Job arbeitet die offenen Seiten nacheinander ab. Kein Upload
wartet auf ein Bild, und der Nachlauf für den Bestand ist derselbe Weg: Der
Spalten-Standard der Migration ist `pending`.

Die Vorschau ist nie Voraussetzung für etwas anderes. Ist der Renderer nicht
erreichbar, bleiben die Seiten offen und die App läuft unverändert weiter.

### Anzeige ist eine Einstellung pro Konto

Erzeugt wird immer. Ob die Kacheln Bilder zeigen, entscheidet
`users.show_previews` erst bei der Anzeige.

## Verworfene Alternativen

- **Chromium im App-Container** — verstößt gegen „ein Prozess pro Container“ und gäbe fremdem
  Code Zugriff auf Datenbank-Netz und App-Geheimnisse.
- **`wkhtmltoimage`** — eingestellt, veraltete Rendering-Engine.
- **Fertige Dienste (gotenberg, browserless)** — die Netzsperre lässt sich
  dort nicht je Anfrage so fein steuern (Auflösen, Prüfen, Verbinden zur
  geprüften Adresse).
- **Alles Externe sperren** — maximal sicher, aber Seiten mit CDN-Stilen
  wirken in der Vorschau kaputt (Entscheidung 1 im Plan).
- **Vorschau im Browser der Lehrkraft erzeugen** (iframe + Canvas) —
  funktioniert nicht für Seiten, die nie im Dashboard geöffnet wurden, und
  nicht für Importe und Postkorb-Annahmen.
- **Redis/Celery als Warteschlange** — für ein Bild je Upload übertrieben
  (APScheduler reicht).

## Folgen

- Ein vierter Container; das Renderer-Image ist groß (Chromium, rund 1 GB)
  und braucht beim Rendern einige hundert MB RAM.
- Beim Rendern ruft der **Server** externe Adressen ab, die in einer Seite
  eingebunden sind. Das steht in `docs/datenschutz.md`.
- Das Bild ist eine Momentaufnahme des Seitenanfangs kurz nach dem Laden.
  Seiten mit Ladeanimation zeigen unter Umständen wenig; der Ausweg ist das
  Titelbild von Hand, das Vorrang hat.
- Bei einem Update von Playwright müssen Image-Tag (`renderer/Dockerfile`)
  und Paketversion (`renderer/requirements.txt`) zusammen angehoben werden.
