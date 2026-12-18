# Mitmachen

Schön, dass du helfen willst. HTMLShare ist ein kleines Projekt, das in der
Freizeit gepflegt wird. Damit Beiträge gut ankommen, hier die Regeln.

## Sprache

Oberfläche, Doku, Issues und Commit-Nachrichten sind **Deutsch**. Code,
Bezeichner und Kommentare folgen dem Stil der Datei, die du änderst (Kommentare
meist Deutsch, Bezeichner Englisch). Texte für Lehrkräfte und Schüler:innen:
kurze Sätze, keine Fachbegriffe ohne Erklärung, du-Form.

## Bevor du loslegst

- **Fehler:** Such kurz in den Issues, ob es ihn schon gibt. Sonst ein Issue
  mit der Vorlage „Fehler“.
- **Neue Funktion:** Erst ein Issue mit der Vorlage „Idee“, dann Code. So
  klären wir vorher, ob sie zum Projekt passt; große Pull Requests ohne
  Absprache werden oft nicht übernommen.
- **Sicherheitslücke:** nicht als Issue, siehe [SECURITY.md](SECURITY.md).
- Gute Einstiegsaufgaben tragen das Label `good first issue`.

## Lokal starten

Mit Docker, wie eine Instanz:

```sh
git clone https://github.com/htmlshare-de/htmlshare.git
cd htmlshare
cp .env.example .env
for key in POSTGRES_PASSWORD APP_SECRET ENCRYPTION_KEY RENDERER_TOKEN; do
  sed -i "s/^$key=.*/$key=$(openssl rand -hex 32)/" .env
done
docker compose up -d --build
```

Dann `http://share.localhost:8000` öffnen. Im Einrichtungsassistenten
`share.localhost` als App-Subdomain und `pages.localhost` als Page-Subdomain
eintragen; Browser lösen `*.localhost` selbst auf `127.0.0.1` auf.

Beispieldaten (Konten, Ordner, Seiten, Freigaben) legt dieser Befehl an,
aber nur, wenn die App mit `HTMLSHARE_DEMO_SEED=1` läuft (etwa über eine
eigene `docker-compose.override.yml`):

```sh
docker compose exec app python -m app.cli seed-demo --share-host share.localhost --pages-host pages.localhost
```

Nach einer Änderung am Code: `docker compose up -d --build app`.

## Tests

Die Tests brauchen PostgreSQL 16. `app/tests/conftest.py` legt neben der
Datenbank aus `DATABASE_URL` eine eigene `htmlshare_test` an und leert ihre
Tabellen vor jedem Test; die Daten der Instanz bleiben unberührt. Trotzdem:
nie gegen eine Instanz mit echten Daten testen.

Ohne Docker, wie in CI (`.github/workflows/ci.yml`):

```sh
python3.12 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
bash scripts/fetch-vendor.sh
export DATABASE_URL=postgresql+psycopg://htmlshare:geheim@localhost:5432/htmlshare
export APP_SECRET=nur-fuer-tests ENCRYPTION_KEY=$(openssl rand -hex 32)
export PREVIEWS_ENABLED=false UPLOAD_ROOT=/tmp/htmlshare-uploads
python -m pytest -q
```

Weitere Teile:

```sh
python -m pytest -q deploy/tests             # Deploy-Skripte, ohne Datenbank
cd renderer && python -m pytest -q tests     # Renderer, braucht Playwright mit Chromium
```

- Die ganze Suite dauert eine Weile. Während der Arbeit reichen die betroffenen
  Testdateien und `app/tests/isolation/` (Trennung zwischen Konten und Gruppen).
- Jede Änderung am Verhalten bringt ihren Test mit, im selben Commit.
- Ein Fehler, der behoben wird, bekommt einen Test, der ohne die Korrektur scheitert.

## Was nie kaputtgehen darf

- **Freigabe-Links** `/p/…` und `/f/…` bleiben über alle Versionen und
  Migrationen gleich. Schüler:innen haben sie auf Arbeitsblättern und in
  QR-Codes. Eine Änderung, die einen Link verschiebt, wird nicht übernommen.
- **Trennung der Hostnamen:** Unter `pages.…` gibt es keine Anmeldung und
  keine Cookies außer dem CSRF-Cookie.
- **Datenbank-Migrationen** (`app/alembic/versions/`) laufen beim Start von
  selbst und müssen auf einer bestehenden Instanz mit Daten funktionieren.
  Eine Migration ändert man nicht mehr, wenn sie in einer Version war.

## Zweige und Commits

- Arbeite auf einem eigenen Zweig, etwa `feat/linksammlung-ordner` oder
  `fix/qr-code-gross`.
- Commit-Nachrichten im Stil des Repos: `feat: …`, `fix: …`, `docs: …`,
  `test: …`, `chore: …`, `refactor: …`, optional mit Bereich wie
  `feat(tls): …`. Danach ein kurzer deutscher Satz, was sich für wen ändert.
- Ein Commit, ein Thema.
- Kein `--force` auf fremde Zweige, keine Umschreibung der Geschichte von `main`.

## Herkunft der Beiträge (DCO)

Mit jedem Commit bestätigst du das
[Developer Certificate of Origin 1.1](https://developercertificate.org/): Der
Beitrag stammt von dir oder du darfst ihn unter der Lizenz des Projekts
weitergeben. Das zeigst du mit einer Zeile `Signed-off-by:` in jeder
Commit-Nachricht, die Git selbst anhängt:

```sh
git commit -s -m "fix: QR-Code auch bei langen Titeln lesbar"
```

Der Name in der Zeile ist dein echter Name oder der Name, unter dem du im
Projekt auftrittst, mit einer erreichbaren Mailadresse. Ein Pull Request ohne
diese Zeile in allen Commits wird von der Prüfung „DCO“ abgelehnt. Nachholen
für den letzten Commit: `git commit --amend -s --no-edit`, für mehrere:
`git rebase --signoff main`, danach `git push --force-with-lease` auf deinen
eigenen Zweig.

Beiträge stehen unter derselben Lizenz wie das Projekt
(AGPL-3.0-or-later). Eine zusätzliche Vereinbarung (CLA) gibt es nicht.

## Pull Requests

- Gegen `main`, mit ausgefüllter Vorlage.
- Grüne Tests, auch `deploy/tests`, wenn du Skripte oder Compose-Dateien änderst.
- Änderungen an der Oberfläche: ein Bildschirmfoto vorher und nachher.
- Neue oder geänderte Funktionen: Hilfe unter `docs/hilfe/` und `CHANGELOG.md`
  (Abschnitt „Unreleased“) mit anpassen.
- Neue Daten über Personen: `docs/datenschutz.md` mit anpassen.

Für alle Beiträge gilt der [Verhaltenskodex](CODE_OF_CONDUCT.md).
