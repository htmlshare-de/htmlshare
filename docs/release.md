# Versionen und Releases

Wie HTMLShare Versionen bekommt und wie eine Instanz sie ausrollt. Für
Betreiber einer eigenen Instanz steht der kurze Weg in
[`selfhosting/05-updates.md`](selfhosting/05-updates.md).

## Regeln

- Eine Version ist ein Git-Tag `vX.Y.Z` (SemVer), ohne Signatur. Eine
  Vorabversion heißt `vX.Y.Z-rcN` und ordnet sich vor `vX.Y.Z` ein.
- Tags setzt **nur der Maintainer**, nach Bedarf, ohne festen Takt.
- Fehlerbehebungen gibt es nur für die neueste Linie, also keine Release-Zweige.
- Einen Tag nie verschieben oder neu setzen. Ist ein Tag falsch, folgt die
  nächste Nummer.
- Jede Version bekommt eine gestaltete Update-Info, auch eine reine
  Fehlerbehebung (siehe „Update-Info“ unten). Ohne sie ist der Release-PR rot.

## Tests

- Jeder Pull Request und jeder Push auf `main` lässt `.github/workflows/ci.yml`
  laufen: die App-Tests mit Postgres 16, die Tests der Deploy-Skripte, die
  Renderer-Tests mit Chromium und die Tests des Umwandlungsdienstes mit dem
  selbst gebauten ffmpeg (keine Pflichtprüfung).
- Vor einem Release läuft die ganze Suite auf genau dem Stand, der getaggt wird.
  `release.yml` lässt sie vor dem Bauen der Images noch einmal laufen.
- Lokal: siehe [`CONTRIBUTING.md`](../CONTRIBUTING.md). Tests teilen sich eine
  Datenbank, also nie zwei Läufe gleichzeitig gegen dieselbe.

## Wer darf Versionen herausgeben? (Tag-Schutz auf GitHub)

Ein gewöhnlicher Tag auf `main` genügt, damit `deploy.sh` und der Update-Dienst
eine Version annehmen. **Wer einen Tag `v*` anlegen kann, kann auf einem Host mit
Update-Dienst Code ausrollen lassen.** Deshalb gehört eine Regel dazu:

1. GitHub → Repository → Settings → Rules → Rulesets → **New tag ruleset**.
2. Name `versions-tags`, Enforcement **Active**.
3. Target tags: Muster `v*`.
4. Regeln: **Restrict creations**, **Restrict updates**, **Restrict
   deletions**.
5. Bypass list: nur der Maintainer (Repository admin).

Zugangstokens mit Schreibrecht auf das Repo sparsam vergeben; mit der Regel
oben können sie keine Versions-Tags anlegen.

## Schutz für `main`

Getaggt wird immer ein Commit auf `main`. Damit dort nur geprüfter Code landet,
gilt eine zweite Regel:

1. GitHub → Repository → Settings → Rules → Rulesets → **New branch ruleset**.
2. Name `main nur per PR mit grüner CI`, Enforcement **Active**.
3. Target branches: **Default branch**.
4. Regeln: **Restrict deletions**, **Block force pushes**, **Require a pull
   request before merging** (0 Freigaben, damit ein einzelner Maintainer
   weiterkommt) und **Require status checks to pass** mit den vier Jobs aus
   `ci.yml`: „DCO (Signed-off-by in jedem Commit)“, „App (pytest, Postgres 16)“,
   „Deploy-Skripte (sh, git, ssh-keygen)“ und „Renderer (pytest, Chromium)“.
5. Bypass list: Repository admin, nur **For pull requests**. Im Notfall lässt
   sich so ein Pull Request trotz roter Prüfung mergen; direkt auf `main`
   pushen kann niemand.

Heißt ein Job in `ci.yml` anders, muss die Liste der Pflichtprüfungen mit.
Sonst wartet jeder Pull Request auf eine Prüfung, die nie kommt.

## Eine Version herausgeben

1. **Release-PR** `chore(release): X.Y.Z`:
   - In `CHANGELOG.md` `## [Unreleased]` in `## [X.Y.Z] — JJJJ-MM-TT` umbenennen
     und darüber ein neues, leeres `## [Unreleased]` anlegen.
   - Die Links am Ende anpassen: `[Unreleased]` vergleicht ab `vX.Y.Z`, dazu
     kommt `[X.Y.Z]` als Vergleich mit dem vorigen Tag.
   - `DEV_VERSION` in `app/version.py` auf die nächste Version mit `-dev` setzen
     (z. B. `0.6.1-dev`).
   - `deploy/upgrade.json` prüfen (Zwischenstopp, siehe unten).
   - Die Update-Info `app/templates/mail/updates/X.Y.Z-<name>/` anlegen, falls
     sie noch fehlt (siehe „Update-Info“). Der Test
     `test_newest_release_has_update_mail` prüft das.
2. Nach dem Merge den Merge-Commit taggen und hochladen:

   ```sh
   git fetch origin
   git tag -a vX.Y.Z origin/main -m "HTMLShare X.Y.Z"
   git push origin vX.Y.Z
   ```

3. Den Rest erledigt `.github/workflows/release.yml`: Es prüft Tag und
   CHANGELOG-Abschnitt (`sh scripts/changelog-section.sh X.Y.Z`), lässt die
   Tests laufen, baut `ghcr.io/htmlshare-de/htmlshare:vX.Y.Z`,
   `ghcr.io/htmlshare-de/htmlshare-renderer:vX.Y.Z` und
   `ghcr.io/htmlshare-de/htmlshare-transcoder:vX.Y.Z` und legt das GitHub-Release
   mit dem CHANGELOG-Abschnitt als Text an. Scheitert ein Schritt, gibt es kein
   Release; der Tag bleibt trotzdem stehen.

`APP_VERSION` in `app/version.py` ist nur die Rückfall-Version für Stände ohne
Tag (`DEV_VERSION`). Die laufende Version kommt aus dem Tag: `deploy.sh` und
`release.yml` geben sie als Build-Argument `APP_VERSION` mit.

**Zwischenstopp:** Verlangt eine Version, dass vorher eine bestimmte andere
lief, trägt der Release-PR das in `deploy/upgrade.json` ein, z. B.
`{"min_from": "0.7.0", "reason": "Migration der Freigaben in zwei Schritten"}`.
Sonst bleibt dort `null`.

**Vorabversion** (`vX.Y.Z-rcN`): kein Release-PR, nur der Tag auf `origin/main`.
Gedacht ist sie für eine Test-Instanz (siehe unten).

## Update-Info

Zu jeder Version gehört eine gestaltete Mail, die ein Superadmin unter
Admin → Banner und Mails („Update-Info“, Inhalt **Vorlage**) an alle Konten schickt.
Sie kommt mit dem Release auf jede Instanz und erscheint dort erst, wenn die
Version läuft.

- Ordner `app/templates/mail/updates/X.Y.Z-<name>/`, `<name>` klein mit
  Bindestrichen, z. B. `0.40.1-fehlerbehebungen`.
- `vorlage.json` mit `titel`, `betreff` (Platzhalter `{app_name}`),
  `ab_version` (genau `X.Y.Z`), `braucht` (Schalter, ohne die die Mail nicht
  angeboten wird; meist leer) und `bilder` (Name → Datei).
- `mail.html` erbt von `_rahmen.html`. Blöcke zu abschaltbaren Funktionen
  stehen in `{% if on.<schalter> %}`, damit sie fehlen, wo die Funktion aus ist.
- Bilder als `.jpg` oder `.png`, je höchstens 300 KB; sie gehen als
  eingebettete Anhänge mit. Keine fremden Adressen, kein Zählpixel.
- Geschrieben für Lehrkräfte: was sie davon merken, kurz, ohne Fachwörter. Bei
  einer reinen Fehlerbehebung genügt ein kurzer Text ohne Bild.
- Vor dem Merge eine Testmail an sich selbst schicken (Test-Instanz oder
  lokal) und in einem Mailprogramm ansehen.

## Ausrollen

Auf dem Host im Stack-Verzeichnis, als der Benutzer, dem der Checkout gehört:

```sh
sh scripts/deploy.sh v0.6.1
```

`deploy.sh` holt die Tags und prüft vor dem ersten Schreiben:

- Tag vorhanden, Form `vX.Y.Z(-rcN)`, auf `main`.
- Neuer als der laufende Stand (kein Downgrade). Dazwischenliegende Versionen
  dürfen übersprungen werden, die Migrationen laufen beim Start mit.
- Kanal: `stable` nimmt keine Vorabversionen.
- Sperre: `PINNED` in `/etc/htmlshare-updater/<instanz>.conf`.
- Zwischenstopp: `min_from` aus `deploy/upgrade.json` im Tag.

Dann sichert es die Datenbank nach `/var/backups/htmlshare/<instanz>/`
(die letzten 10 bleiben; ohne Schreibrecht dort nach `~/htmlshare-backups/`),
checkt den Tag aus, baut die Images (oder holt sie mit `PULL_IMAGES=1` aus
GHCR), startet und wartet, bis `/healthz` die neue Version meldet. Kommt die App
nicht hoch und ist keine Migration gelaufen, startet es wieder den alten Stand
(Exit 3). Ist eine Migration gelaufen, bleibt nur die Sicherung (Exit 1).
Abgelehnt ohne Änderung: Exit 2.

Einstellungen je Instanz in `/etc/htmlshare-updater/<instanz>.conf` (Shell-Syntax,
alle optional): `CHANNEL=stable|rc`, `PINNED=v0.5.3`,
`BACKUP_DIR=…`, `KEEP_BACKUPS=10`, `PULL_IMAGES=0|1`, `HEALTH_TIMEOUT=180`,
`IMAGE_BASE=ghcr.io/htmlshare-de/htmlshare` (woher `PULL_IMAGES=1` die Images
holt: `<IMAGE_BASE>:<tag>` und `<IMAGE_BASE>-renderer:<tag>`).
Der Instanzname kommt aus `HTMLSHARE_INSTANCE` in der `.env`, sonst aus
`COMPOSE_PROJECT_NAME`.

## Update-Dienst auf dem Host

Damit sich eine Instanz aus dem Admin-Bereich aktualisieren lässt, läuft auf
dem Host `htmlshare-updater` (systemd, Benutzer `htmlupd`, Gruppe `docker`).
Die App selbst hat keinen Docker-Zugriff: Sie schreibt nur
`request.json` mit einer Zielversion in ihr Austauschverzeichnis; der Dienst
prüft alles selbst und ruft `deploy.sh <version>` auf.

| Datei im Austauschverzeichnis | schreibt | Inhalt |
|---|---|---|
| `releases.json` | Host, stündlich und nach jedem Update | Instanz, Kanal, Sperre, laufende Version, mögliche Ziele mit Text, `allowed`/`blocked_reason` |
| `request.json` | App (atomar) | `request_id`, `target`, `requested_by`, `requested_at` — gezählt wird nur `target` |
| `status.json` | Host | `request_id`, `state` (`rejected`/`running`/`succeeded`/`failed`/`rolled_back`), Meldung, Sicherung, letzte Protokollzeilen |

Pfade: Austausch `/var/lib/htmlshare-updater/<instanz>/queue` (in der App
`/app/update-queue`, `.env`: `UPDATE_QUEUE_HOST_DIR`), übernommene Aufträge
und Protokolle daneben unter `requests/` und `logs/`.

Units (Vorlagen mit dem Instanznamen): `htmlshare-updater@<i>.path` startet
`htmlshare-updater@<i>.service`, sobald ein Auftrag liegt;
`htmlshare-updater-refresh@<i>.timer` aktualisiert stündlich die Liste;
`htmlshare-updater-auto@<i>.timer` holt um 03:00 (Europe/Berlin) die neueste
erlaubte Version, nur wenn `AUTO_UPDATE=1`. Ersetzt durch den Zeitplan im
Admin-Bereich (siehe unten); beides zusammen nicht einschalten.
Scheitert ein Update, schickt der Host selbst eine Mail (`ADMIN_MAIL`,
`MAIL_FROM`, `SMTP_URL` in der Konfiguration), weil die App dann vielleicht
nicht läuft.

Einrichten (als root, im Stack-Verzeichnis):

```sh
sudo sh deploy/updater/install.sh <instanz> /opt/htmlshare \
  --admin-mail admin@example.org --mail-from htmlshare@example.org \
  --smtp smtp://mail.example.org:25
cd /opt/htmlshare && sudo -u htmlupd sh scripts/deploy.sh --rebuild
```

Danach gehört der Checkout `htmlupd`; von Hand ausrollen also mit
`sudo -u htmlupd sh scripts/deploy.sh vX.Y.Z`. Status:
`systemctl list-timers 'htmlshare-updater*'`,
`journalctl -u 'htmlshare-updater*@<instanz>*'`.

## Updates aus dem Admin-Bereich

Voraussetzungen auf einer Instanz (einmalig):

1. Update-Dienst auf dem Host eingerichtet (Abschnitt oben).
2. Admin → Updates und Wartung, Karte „Updates aus dem Admin-Bereich“: Schalter an.
3. Updates starten Superadmins. Ernennen im Benutzer-Bereich (frischer
   TOTP-Code) oder auf dem Server:
   `docker compose exec app python -m app.cli grant-superadmin <email>`
   (herabstufen mit `revoke-superadmin`).
4. Wer das Recht hat, richtet im Profil die Zwei-Faktor-Anmeldung ein — auch
   wenn die Richtlinie für den Admin-Bereich auf „off“ steht.

Ablauf: Admin → Updates und Wartung, Karte „Version und Updates“ zeigt die laufende
Version und die möglichen Ziele mit ihrem CHANGELOG-Text. „Auf … aktualisieren“
fragt nach „jetzt“ oder einem Zeitpunkt (Vorschlag 02:00), dem Banner und dem
**aktuellen Code aus der Authenticator-App** (Wiederherstellungscodes gelten
hier nicht). Alle aktiven Admins bekommen eine Mail; geplante Updates lassen
sich bis zum Start abbrechen. Während des Updates ist die App kurz weg; die
Karte wartet und lädt neu, sobald die neue Version antwortet. Scheitert das
Update, steht in der Karte, ob automatisch zurückgerollt wurde oder ob die
Sicherung nötig ist (Pfad dort und in der Mail des Hosts).

Zeitplan („Automatische Updates“ in derselben Karte, `PUT
/api/v1/admin/updates/auto`, frischer TOTP-Code): Wochentage, Uhrzeit
(Ortszeit, Vorgabe 16:00), Umfang `patch` (gleiche erste und zweite Zahl, keine
Vorabversion) oder `all`, Reifezeit in Tagen (Vorgabe 2, gemessen am Datum des
Tags). Der Takt der App legt für den nächsten Termin einen geplanten Auftrag
(`kind=plan`) an; Banner erst 24 Stunden vorher. Gescheiterte oder von Hand
abgebrochene Versionen plant er nicht noch einmal. Der Host bleibt unverändert.

## Test-Instanz

Eine Test-Instanz bekommt Vorabversionen (`vX.Y.Z-rcN`) und Updates aus dem
Admin-Bereich, bevor sie eine echte Instanz erreichen. Sie hat **nur
Dummy-Daten** und schickt keine Mail nach außen. Eine Vorlage liegt in
`deploy/test-instance/`:

- `compose.test.yml` ergänzt `docker-compose.yml` und wird über `COMPOSE_FILE`
  in der `.env` eingebunden (Vorlage `env.test.example`). `deploy.sh` und der
  Update-Dienst brauchen dafür nichts Besonderes.
- Zwei Tailscale-Sidecars machen Oberfläche und Seiten unter zwei Hostnamen im
  Tailnet erreichbar, mit HTTPS-Zertifikat von Tailscale. Die App traut genau
  den festen Adressen der beiden Sidecars (`TRUSTED_PROXIES`).
- Mailpit fängt jede Mail ab und leitet nichts weiter.
- Die App lauscht nur auf `127.0.0.1` (Healthcheck von `deploy.sh`).
- `python -m app.cli seed-demo` legt Konten `admin@`, `lehrkraft1@` und
  `lehrkraft2@demo.example.org` mit Beispielseiten an. Er läuft nur mit
  `HTMLSHARE_DEMO_SEED=1` (setzt nur `compose.test.yml`) und bricht ab, sobald
  es ein Konto außerhalb von `@demo.example.org` gibt.

Einrichten, kurz:

1. In der Tailscale-Konsole zwei Auth-Keys mit einem eigenen Tag anlegen
   (nicht wiederverwendbar, vorab freigegeben, kurze Gültigkeit). Die Keys
   gehören nur in die `.env` auf dem Host, nie in ein Repo.
2. Checkout und `.env`:

   ```sh
   git clone https://github.com/htmlshare-de/htmlshare.git /opt/htmlshare-test
   cd /opt/htmlshare-test
   cp deploy/test-instance/env.test.example .env
   ```

   In der `.env` `POSTGRES_PASSWORD`, `APP_SECRET`, `ENCRYPTION_KEY` und
   `RENDERER_TOKEN` je mit `openssl rand -hex 32` setzen, dazu
   `TS_AUTHKEY_SHARE` und `TS_AUTHKEY_PAGES`.
3. Update-Dienst mit Kanal `rc` und automatischem Update:

   ```sh
   sudo sh deploy/updater/install.sh test /opt/htmlshare-test \
     --channel rc --auto \
     --admin-mail admin@demo.example.org --mail-from htmlshare-test@demo.example.org \
     --smtp smtp://127.0.0.1:11025
   ```

4. Erste Version und Dummy-Daten:

   ```sh
   sudo -u htmlupd sh scripts/deploy.sh vX.Y.Z-rcN
   docker compose exec app python -m app.cli seed-demo \
     --share-host <share-hostname-im-tailnet> \
     --pages-host <pages-hostname-im-tailnet>
   ```

   `seed-demo` gibt die Passwörter der Demo-Konten genau einmal aus
   (`--reset-passwords` vergibt neue).
5. Die Auth-Keys in der `.env` wieder leeren. Die Anmeldung liegt in den
   Volumes `ts-share-state` und `ts-pages-state`.

**Prüfen:** `/healthz` unter der Oberflächen-Adresse meldet die Version. Eine
Seite unter der Seiten-Adresse öffnen. „Passwort vergessen“ schicken, die Mail
muss in Mailpit liegen. `docker compose logs app` zeigt als Client die
Tailnet-IP des Aufrufers, nicht die Adresse eines Sidecars.

**Rückbau:** `docker compose down -v` im Stack, die beiden Geräte in der
Tailscale-Konsole entfernen, `systemctl disable --now 'htmlshare-updater*@test*'`.
