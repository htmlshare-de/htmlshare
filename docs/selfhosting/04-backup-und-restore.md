# Sicherung und Wiederherstellung

## Was von Haus aus gesichert wird und was nicht

| Was | Wo | von Haus aus |
|---|---|---|
| Datenbank: Konten, Seiten-Verzeichnis, Freigaben, Einstellungen, Audit-Log | Volume `db-data` | täglich `pg_dump` durch `db-backup` ins Volume `db-backups`, 30 Tage |
| Hochgeladene Dateien: Seiten, Bilder, Videos, Sicherungen der Konten | Volume `uploads` | **nicht** |
| `.env` mit den Schlüsseln | Verzeichnis der Installation | **nicht** |
| Sicherung vor jedem Update | `/var/backups/htmlshare/<instanz>/` oder `~/htmlshare-backups/<instanz>/` | durch `scripts/deploy.sh`, die letzten 10 |

Alle diese Sicherungen liegen **auf demselben Server**. Sie helfen bei einem
Bedienfehler, nicht bei einem kaputten Server, einem gelöschten VM-Image oder
Verschlüsselung durch Schadsoftware. Eine Datenbank ohne die Dateien aus
`uploads` ist wenig wert, und beides ohne den `ENCRYPTION_KEY` aus der `.env`
nur zum Teil.

## 3-2-1

Die übliche Regel: **3** Kopien der Daten, auf **2** verschiedenen Speichern,
**1** davon außer Haus. Für HTMLShare heißt das:

1. die laufende Instanz,
2. die tägliche Sicherung auf dem Server (`db-backups` und der Ordner unten),
3. eine Kopie bei einem anderen Anbieter oder auf einem Speicher der Schule,
   verschlüsselt, weil sie personenbezogene Daten enthält.

Die `.env` gehört nicht in diese Kopie. Leg sie einmal in einen
Passwort-Manager und nach jeder Änderung erneut. Dort gehört auch das Passwort
der Verschlüsselung hin, sonst ist die Kopie außer Haus nach einem Ausfall
nicht lesbar.

## Sicherung außer Haus mit rclone

[rclone](https://rclone.org) kopiert Dateien zu fast jedem Speicher (SFTP,
S3, WebDAV, Nextcloud, …) und verschlüsselt sie auf Wunsch vorher.

### Einmal einrichten

```sh
sudo apt install rclone
sudo rclone config
```

Lege in `rclone config` zwei Ziele an:

1. `extern`: den Speicher selbst, etwa Typ `sftp` mit Host, Benutzer und
   Schlüssel deines Speicheranbieters.
2. `extern-crypt`: Typ `crypt`, als `remote` den Ordner `extern:htmlshare`,
   mit zwei neuen Passwörtern. Beide gehören in den Passwort-Manager.

Prüfen:

```sh
sudo rclone lsd extern:
sudo rclone mkdir extern-crypt:
```

Erwartet: keine Fehlermeldung.

### Das Skript

Speichere es als `/usr/local/sbin/htmlshare-sicherung` und passe die drei
Werte oben an:

```bash
#!/bin/bash
# Sicherung von Datenbank und Uploads, dann Kopie außer Haus.
set -euo pipefail

STACK=/opt/htmlshare                    # Verzeichnis mit docker-compose.yml und .env
ZIEL=/var/backups/htmlshare-extern      # lokaler Zwischenordner
REMOTE=extern-crypt:                    # Ziel aus rclone config
TAGE=30                                 # so lange bleiben Kopien außer Haus

cd "$STACK"
umask 077
mkdir -p "$ZIEL"
TS=$(date +%Y%m%d-%H%M)
VER=$(docker compose exec -T app python -c 'from app.version import APP_VERSION; print(APP_VERSION)')

# Erst die Datenbank, dann die Dateien: So fehlt in der Sicherung höchstens
# eine Datei, die die Datenbank noch nicht kennt, nie umgekehrt.
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' \
    | gzip > "$ZIEL/db-$VER-$TS.sql.gz.tmp"
gzip -t "$ZIEL/db-$VER-$TS.sql.gz.tmp"
mv "$ZIEL/db-$VER-$TS.sql.gz.tmp" "$ZIEL/db-$VER-$TS.sql.gz"

docker compose exec -T app tar czf - -C /app/uploads . > "$ZIEL/uploads-$VER-$TS.tar.gz.tmp"
gzip -t "$ZIEL/uploads-$VER-$TS.tar.gz.tmp"
mv "$ZIEL/uploads-$VER-$TS.tar.gz.tmp" "$ZIEL/uploads-$VER-$TS.tar.gz"

rclone copy "$ZIEL" "$REMOTE" --include '*.gz'
rclone delete "$REMOTE" --min-age "${TAGE}d"
find "$ZIEL" -name '*.gz' -mtime +2 -delete

echo "Sicherung $VER-$TS fertig"
```

```sh
sudo chmod 700 /usr/local/sbin/htmlshare-sicherung
sudo /usr/local/sbin/htmlshare-sicherung
sudo rclone ls extern-crypt:
```

Erwartet: `Sicherung 0.39.0-… fertig`, danach am Ziel eine Datei
`db-<version>-<zeit>.sql.gz` und eine `uploads-<version>-<zeit>.tar.gz`. Die
Versionsnummer im Namen sagt dir später, welchen Programmstand du zum
Wiederherstellen brauchst.

### Jede Nacht

```sh
echo '15 2 * * * root /usr/local/sbin/htmlshare-sicherung >> /var/log/htmlshare-sicherung.log 2>&1' \
    | sudo tee /etc/cron.d/htmlshare-sicherung
```

Sieh ab und zu in `/var/log/htmlshare-sicherung.log` nach. Eine Sicherung,
deren Fehler niemand bemerkt, gibt es nicht.

Wer den ganzen Server sichert (Snapshot beim Anbieter, Backup der VM), hat
die Volumes schon dabei. Das ersetzt die Kopie außer Haus nur, wenn diese
Sicherung woanders liegt als der Server.

## Wiederherstellen in eine frische Instanz

Für den Fall, dass der Server weg ist. Du brauchst: die `.env` aus dem
Passwort-Manager, die Zugangsdaten zu `extern-crypt` und eine Sicherung
`db-<version>-<zeit>.sql.gz` mit der passenden `uploads-…`.

1. **Neuer Server:** Schritte 1 bis 3 aus dem [Schnellstart](01-schnellstart.md),
   mit der Version aus dem Dateinamen der Sicherung oder einer neueren.
2. **`.env` zurück:** die gesicherte `.env` nach `/opt/htmlshare/.env` legen
   (`chmod 600`). Keine neuen Schlüssel erzeugen.
3. **Sicherung holen:** rclone wie oben einrichten, mit denselben Passwörtern
   für `extern-crypt`, dann:

   ```sh
   sudo rclone ls extern-crypt:
   sudo rclone copy extern-crypt: /var/backups/htmlshare-restore --include '*-0.39.0-20261218-0215.*'
   ```

   Setze Version und Zeit deiner Sicherung ein.

4. **Nur die Datenbank starten** und warten, bis sie bereit ist. Die App darf
   noch nicht laufen, sonst legt sie ein leeres Schema an:

   ```sh
   cd /opt/htmlshare
   docker compose up -d db
   docker compose ps db
   ```

   Erwartet: `db` mit `(healthy)`.

5. **Datenbank einspielen:**

   ```sh
   gunzip -c /var/backups/htmlshare-restore/db-*.sql.gz \
       | docker compose exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' > /dev/null
   ```

   Erwartet: keine Ausgabe. Eine Fehlermeldung bricht den Import ab; dann
   Schritt 4 mit einem leeren Volume wiederholen (`docker compose down -v`,
   nur auf dem neuen Server!).

6. **Dateien einspielen:** Erst das Image der App bauen, dann die Dateien mit
   ihm ins Volume `uploads` entpacken. So gehören sie dem Benutzer der App.

   ```sh
   docker compose build app
   docker compose run --rm --no-deps -T --entrypoint tar app xzf - -C /app/uploads \
       < /var/backups/htmlshare-restore/uploads-*.tar.gz
   ```

7. **Alles starten** mit der Version aus Schritt 1:

   ```sh
   sh scripts/deploy.sh v0.39.0 --rebuild
   ```

   Ist der Programmstand neuer als die Sicherung, spielt die App beim Start die
   fehlenden Datenbank-Versionen selbst ein. Älter als die Sicherung darf er
   nicht sein.

8. **Prüfen:** Anmelden, ein paar Kacheln öffnen, ein paar `/p/`-Links aus
   dem Unterricht aufrufen. Die Links sind dieselben wie vorher. Danach
   `/var/backups/htmlshare-restore` löschen.

Ist nur die Datenbank kaputt und der Server heil, reicht der kürzere Weg aus
der Hilfe: [`../hilfe/admin/backup-und-update.md`](../hilfe/admin/backup-und-update.md),
Abschnitt „Wiederherstellung im Ernstfall“.

## Geprüft

Am 2026-12-18 auf einem Testsystem (Debian 13, Docker Compose 5.8) mit
Variante A durchgespielt: Instanz mit Demo-Daten und fünf öffentlichen
Seiten, Sicherung mit dem Skript oben (rclone 1.76, Ziel `crypt` über einen
lokalen Ordner), dann `docker compose down -v`, lokale Kopien gelöscht, neuer
Checkout, Wiederherstellung nach den Schritten 1 bis 7. Ergebnis: alle fünf
`/p/`-Links mit demselben Inhalt, gleiche Zahl von Konten, Seiten, Versionen
und Freigaben, alle Dateien aus der Sicherung zurück und im Besitz der App,
bestehende Anmeldungen gültig. Nicht geprüft: ein echter Speicher außer Haus
(SFTP, S3) und der Weg über `cron`.

Übe die Wiederherstellung einmal im Jahr auf einem zweiten Server. Erst dann
weißt du, dass die Sicherung taugt.
