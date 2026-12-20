---
titel: Backup und Update
rolle: admin
routen: []
nur_superadmin: true
stand: 2026-12-20
---

Diese Seite beschreibt, wie die Daten deiner Instanz gesichert werden, wie du eine Sicherung zurückspielst und wie du eine neue Version einspielst – auf dem Server oder aus dem Admin-Bereich. Alle Befehle führst du auf dem Server im Verzeichnis der Installation aus, in den Beispielen `/opt/htmlshare`.

## Was gesichert werden muss

| Was | Wo es liegt | Wie es gesichert wird |
|---|---|---|
| Datenbank (Konten, Seiten-Verzeichnis, Freigaben, Einstellungen, Audit-Log) | Docker-Volume `db-data` | automatisch täglich durch den Container `db-backup`, 30 Tage aufbewahrt, im Volume `db-backups` |
| Hochgeladene Dateien (Seiten, Bilder, Sicherungen der Konten) | Docker-Volume `uploads` | **nicht automatisch** – über die Sicherung des ganzen Servers oder des Volumes |
| Datei `.env` mit den Schlüsseln | im Verzeichnis der Installation | von Hand, zum Beispiel im Passwort-Manager |

Ein Docker-Volume ist ein Speicherbereich, den Docker außerhalb der Container verwaltet; er bleibt bei Updates erhalten.

> **Achtung:** Die tägliche Sicherung liegt auf demselben Server wie die Datenbank. Sie schützt vor Bedienfehlern, nicht vor dem Ausfall des Servers. Sichere den Server oder die Volumes zusätzlich an einen anderen Ort. Ohne die Dateien aus `uploads` ist eine Datenbank-Sicherung allein wenig wert, und ohne den `ENCRYPTION_KEY` aus der `.env` sind hinterlegte Geheimnisse unlesbar.

Die Sicherung, die Lehrkräfte von ihrem eigenen Konto ziehen können, ist etwas anderes; sie ist unter [Sicherung](../lehrkraefte/sicherung.md) beschrieben.

## Datenbank-Sicherung

### Vorhandene Sicherungen anzeigen

Dieser Befehl listet die automatischen Sicherungen mit Größe und Datum:

```sh
docker compose exec db-backup sh -c 'ls -lh /backups/'
```

Die Dateien heißen `htmlshare-JJJJMMTT-HHMM.sql.gz`. Fehlen aktuelle Dateien, zeigt dieser Befehl das Protokoll der Sicherung:

```sh
docker compose logs --tail 50 db-backup
```

### Sofort eine Sicherung ziehen

Dieser Befehl schreibt den aktuellen Stand der Datenbank als komprimierte Datei in das aktuelle Verzeichnis, zum Beispiel vor einer größeren Änderung:

```sh
docker compose exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB" | gzip' > manuell-$(date +%Y%m%d-%H%M).sql.gz
```

Dieser Befehl prüft, ob die Datei vollständig ist; er gibt nichts aus, wenn alles stimmt:

```sh
gzip -t manuell-*.sql.gz
```

Vor jedem Update mit `scripts/deploy.sh` entsteht außerdem von selbst eine Sicherung (siehe unten).

### Wiederherstellung üben

Probiere die Wiederherstellung gelegentlich aus. Die folgenden Befehle spielen eine Sicherung in eine **getrennte** Test-Datenbank ein; die laufende Datenbank bleibt unberührt. Ersetze den Dateinamen durch einen aus der Liste.

Test-Datenbank anlegen:

```sh
docker compose exec db-backup sh -c 'createdb -h db -U "$POSTGRES_USER" htmlshare_restore_test'
```

Sicherung einspielen:

```sh
docker compose exec db-backup sh -c 'gunzip -c /backups/htmlshare-JJJJMMTT-HHMM.sql.gz | psql -q -h db -U "$POSTGRES_USER" -d htmlshare_restore_test'
```

Prüfen, ob Konten und Seiten enthalten sind (der Befehl gibt zwei Zahlen aus):

```sh
docker compose exec db-backup sh -c 'psql -h db -U "$POSTGRES_USER" -d htmlshare_restore_test -Atc "select count(*) from users; select count(*) from pages;"'
```

Test-Datenbank wieder entfernen:

```sh
docker compose exec db-backup sh -c 'dropdb -h db -U "$POSTGRES_USER" htmlshare_restore_test'
```

### Wiederherstellung im Ernstfall

> **Achtung:** Diese Schritte ersetzen die laufende Datenbank durch den Stand der Sicherung. Alles, was danach entstanden ist, geht verloren. Ziehe vorher eine Sicherung des jetzigen Stands (Abschnitt „Sofort eine Sicherung ziehen“).

1. App anhalten, damit niemand mehr schreibt:

   ```sh
   docker compose stop app
   ```

2. Datenbank leeren und neu anlegen:

   ```sh
   docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
   ```

3. Sicherung einspielen. Für eine automatische Sicherung aus dem Volume `db-backups`:

   ```sh
   docker compose exec -T db-backup sh -c 'gunzip -c /backups/htmlshare-JJJJMMTT-HHMM.sql.gz | psql -q -h db -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
   ```

   Für eine Datei, die auf dem Server liegt (eigene Sicherung oder Sicherung eines Updates):

   ```sh
   gunzip -c /pfad/zur/sicherung.sql.gz | docker compose exec -T db sh -c 'psql -q -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
   ```

4. App wieder starten:

   ```sh
   docker compose start app
   ```

5. Prüfen: Melde dich als Superadmin an und sieh unter Admin → **Updates und Wartung** nach, ob **Version** und **Datenbank-Revision** angezeigt werden.

Die Sicherung muss zum Programmstand passen: Eine Sicherung aus einer älteren Version bringt die App beim Start selbst auf den aktuellen Stand. Eine Sicherung aus einer **neueren** Version passt nicht zu einem älteren Programmstand.

## Versionen

Jede Version von HTMLShare trägt eine Nummer wie `v0.12.0`. Vorabversionen zum Testen heißen `v0.12.0-rc1`. Dein Server spielt nur Versionen ein, die auf der Hauptlinie des Programmstands liegen. Wer Versionen herausgeben darf, regelt die Stelle, die sie herausgibt, an der Quelle (Tag-Schutz auf GitHub). Eine digitale Unterschrift der Versionen prüft der Server seit 0.14.0 nicht mehr; eine vorhandene Datei `/etc/htmlshare-updater/allowed_signers` darf liegen bleiben.

Welche Version läuft, siehst du als Superadmin unter Admin → **Updates und Wartung**, auf der Admin-Übersicht in der Kachel **Instanz** oder mit diesem Befehl:

```sh
curl -fsS http://127.0.0.1:8000/healthz
```

Steht in deiner `.env` bei `APP_PORT` eine andere Zahl, setze sie statt `8000` ein.

## Update auf dem Server: `scripts/deploy.sh <version>`

Dieser Befehl spielt genau die genannte Version ein:

```sh
sh scripts/deploy.sh v0.12.0
```

Ist der Update-Dienst eingerichtet, gehört das Verzeichnis dem Benutzer `htmlupd`. Dann lautet der Befehl:

```sh
sudo -u htmlupd sh scripts/deploy.sh v0.12.0
```

**Was das Skript prüft, bevor es etwas ändert:**

- Die Version gibt es und sie gehört zur Hauptlinie.
- Sie ist neuer als der laufende Stand. Ein Zurück auf eine ältere Version lehnt das Skript ab. Versionen dazwischen dürfen übersprungen werden.
- Vorabversionen nimmt nur eine Instanz im Kanal `rc`.
- Die Instanz ist nicht auf eine Version festgesetzt.
- Verlangt die Version einen Zwischenstopp, muss zuerst die genannte Version laufen.

**Was es dann tut:**

1. Es sichert die Datenbank nach `/var/backups/htmlshare/<instanz>/`. Fehlt dort das Schreibrecht, landet die Sicherung in `~/htmlshare-backups/<instanz>/`. Die letzten 10 Sicherungen bleiben erhalten. Der Dateiname beginnt mit `pre-`.
2. Es holt den Programmstand der Version, baut die Container und startet sie. Anpassungen an der Datenbank (Migrationen) laufen beim Start von selbst.
3. Es wartet, bis die App die neue Version meldet.

**Die letzte Zeile der Ausgabe** beginnt mit `[deploy] RESULT` und nennt das Ergebnis:

| Ergebnis | Bedeutung | Was tun |
|---|---|---|
| `state=succeeded` | Die neue Version läuft. | nichts |
| `state=rejected` | Abgelehnt, nichts wurde geändert. Der Grund steht dahinter. | Grund beheben, erneut starten |
| `state=rolled_back` | Der Start ist gescheitert, die Datenbank war unverändert, die alte Version läuft wieder. | Protokoll ansehen, Ursache klären |
| `state=failed` | Der Start ist gescheitert und die Datenbank wurde bereits angepasst, oder auch die alte Version kam nicht hoch. | Abschnitt „Rücknahme“ |

Weitere Aufrufe:

Dieser Befehl baut den laufenden Stand neu, zum Beispiel nach einer Änderung an der `.env`:

```sh
sh scripts/deploy.sh --rebuild
```

### Einstellungen je Instanz

Die Datei `/etc/htmlshare-updater/<instanz>.conf` steuert das Verhalten. Alle Angaben sind freiwillig. Der Name der Instanz steht als `HTMLSHARE_INSTANCE` in der `.env`; fehlt er, gilt `COMPOSE_PROJECT_NAME`.

| Angabe | Bedeutung | Vorgabe |
|---|---|---|
| `CHANNEL` | `stable` (nur fertige Versionen) oder `rc` (auch Vorabversionen) | `stable` |
| `PINNED` | setzt die Instanz auf eine Version fest, zum Beispiel `PINNED="v0.12.0"` | leer |
| `BACKUP_DIR` | Ordner für die Sicherungen vor einem Update | `/var/backups/htmlshare/<instanz>` |
| `KEEP_BACKUPS` | wie viele dieser Sicherungen bleiben | `10` |
| `HEALTH_TIMEOUT` | wie viele Sekunden das Skript auf die neue Version wartet | `180` |
| `AUTO_UPDATE` | `1` spielt nachts um 03:00 Uhr von selbst die neueste erlaubte Version ein. Besser ist der Zeitplan im Admin-Bereich (Abschnitt „Automatische Updates“); beides zusammen nicht einschalten. | `0` |
| `ADMIN_MAIL`, `MAIL_FROM`, `SMTP_URL` | Mail des Servers, wenn ein Update scheitert | leer |

## Update-Dienst einrichten

Der Update-Dienst ist ein kleines Programm auf dem Server. Er ist die Voraussetzung dafür, Updates aus dem Admin-Bereich zu starten. Die App selbst hat aus Sicherheitsgründen keinen Zugriff auf Docker: Sie hinterlegt nur einen Auftrag mit der gewünschten Version. Der Dienst prüft alles selbst noch einmal und ruft dann `scripts/deploy.sh <version>` auf.

Falls der Server den Programmstand nur mit einem Schlüssel abrufen darf, brauchst du diesen Zugangsschlüssel.

Dieser Befehl richtet den Dienst für die Instanz `htmlshare` ein. Er legt den Benutzer `htmlupd` an, schreibt die Einstellungsdatei, richtet die Zeitsteuerung ein und übergibt das Verzeichnis an `htmlupd`:

```sh
sudo sh deploy/updater/install.sh htmlshare /opt/htmlshare --deploy-key /pfad/zum/zugangsschluessel --admin-mail admin@example.org --mail-from htmlshare@example.org --smtp smtp://mail.example.org:25
```

Die Angaben `--deploy-key`, `--admin-mail`, `--mail-from` und `--smtp` sind freiwillig. Mit den Mail-Angaben meldet der Server selbst, wenn ein Update scheitert – die App läuft dann vielleicht nicht.

Danach muss die App einmal neu starten, damit sie den Austauschordner sieht:

```sh
cd /opt/htmlshare && sudo -u htmlupd sh scripts/deploy.sh --rebuild
```

Dieser Befehl zeigt, ob die Zeitsteuerung des Dienstes läuft:

```sh
systemctl list-timers 'htmlshare-updater*'
```

Dieser Befehl zeigt das Protokoll des Dienstes:

```sh
journalctl -u 'htmlshare-updater*' --since today
```

Der Dienst aktualisiert stündlich und nach jedem Update die Liste der verfügbaren Versionen.

## Updates aus dem Admin-Bereich

### Einmalige Voraussetzungen

1. Der Update-Dienst ist auf dem Server eingerichtet (Abschnitt oben).
2. Unter Admin → **Updates und Wartung** ist in der Karte „Updates aus dem Admin-Bereich“ der Schalter **Updates im Admin-Bereich anzeigen** eingeschaltet und gespeichert.
3. Du bist Superadmin (siehe [Rollen und Rechte](rollen-und-rechte.md)).
4. Du hast im Profil die Zwei-Faktor-Anmeldung eingerichtet. Das ist für Updates immer Pflicht, auch wenn die Richtlinie für den Admin-Bereich auf „Aus“ steht.

![Karte „Updates aus dem Admin-Bereich“ auf der Seite „Updates und Wartung“ mit dem Schalter „Updates im Admin-Bereich anzeigen“](../bilder/admin/backup-und-update-1.png)

### Ablauf

1. Öffne Admin → **Updates und Wartung**. Die Karte „Version und Updates“ zeigt die laufende Version und die möglichen Ziele mit ihrem Release-Text.
2. Klicke bei der gewünschten Version auf **Auf … aktualisieren …**.
3. Wähle **Jetzt** oder **Geplant** mit Datum und Uhrzeit.
4. Entscheide, ob ein Hinweis-Banner für alle gesetzt wird.
5. Trage den aktuellen **Code aus der Authenticator-App** ein und starte.

Alle aktiven Admins bekommen eine Mail. Während des Updates ist die App kurz nicht erreichbar; die Karte lädt neu, sobald die neue Version antwortet. Scheitert das Update, steht in der Karte, ob automatisch zurückgenommen wurde oder ob die Sicherung nötig ist. Der Pfad der Sicherung steht dort und in der Mail des Servers.

Alle Einzelheiten der Karte stehen unter [Updates und Wartung](wartung.md).

### Automatische Updates

Unter der Liste der Versionen steht der Bereich **Automatische Updates**. Dort legst du fest, ob und wann neue Versionen von selbst eingespielt werden. Vorgabe ist aus.

1. Klicke auf **Zeitplan ändern …**.
2. Schalte **Updates automatisch einspielen** ein.
3. Wähle die Wochentage und die Uhrzeit (Ortszeit). Vorgabe: jeden Tag um 16:00 Uhr.
4. Wähle, was eingespielt wird: **Nur Fehlerbehebungen** (zum Beispiel von 0.40.0 auf 0.40.1) oder **Alle neuen Versionen**.
5. Lege die **Reifezeit** fest: So viele Tage nach dem Erscheinen wartet eine Version mindestens. Vorgabe: 2 Tage.
6. Trage den aktuellen **Code aus der Authenticator-App** ein und speichere.

So läuft es danach:

- Ist eine passende Version reif, plant die App sie für den nächsten gewählten Termin ein. Das geplante Update steht dann oben in der Karte, mit dem Zusatz „nach Zeitplan“.
- Alle Superadmins bekommen dazu eine Mail. Ab 24 Stunden vor dem Termin sehen alle einen Hinweis-Banner.
- Zum Termin läuft das Update wie eines, das du per Knopf geplant hast: erst die Sicherung, dann die neue Version.
- Scheitert ein automatisches Update, versucht die App diese Version nicht noch einmal. Der Bereich nennt sie; per Knopf kannst du sie trotzdem einspielen. Die nächste neuere Version kommt wieder automatisch.
- Brichst du ein automatisch geplantes Update ab, wird diese Version ebenfalls übersprungen.
- Änderst du den Zeitplan, nimmt die App ein schon geplantes Update zurück und plant es zum neuen Termin. Schaltest du die Automatik aus, entfällt es.
- War die App zum Termin nicht erreichbar, plant sie das Update für den nächsten Termin neu.

Die Uhrzeit gilt als Wanduhr: 16:00 Uhr bleibt 16:00 Uhr, auch nach der Zeitumstellung.

## Rücknahme

**Fall 1 – automatisch:** Kommt die neue Version nicht hoch und wurde die Datenbank noch nicht angepasst, startet das Skript von selbst wieder die alte Version (`state=rolled_back`, in der Oberfläche „Zurückgenommen“). Du musst nichts tun, außer die Ursache zu klären:

```sh
docker compose logs --tail 80 app
```

**Fall 2 – von Hand:** Wurde die Datenbank bereits angepasst (`state=failed`), passt sie nicht mehr zur alten Version. Zurück geht es dann nur über die Sicherung, die vor dem Update entstanden ist. Ihr Pfad steht in der Ausgabe hinter `backup=`.

1. App anhalten:

   ```sh
   docker compose stop app
   ```

2. Den Programmstand der alten Version holen (hier `v0.11.0`):

   ```sh
   git -c advice.detachedHead=false checkout --detach v0.11.0
   ```

3. Die Datenbank aus der Sicherung wiederherstellen: Schritte 2 und 3 aus „Wiederherstellung im Ernstfall“, mit der Datei `pre-…sql.gz`.

4. Den alten Stand bauen und starten:

   ```sh
   sh scripts/deploy.sh --rebuild
   ```

5. Prüfen, ob die alte Version läuft:

   ```sh
   curl -fsS http://127.0.0.1:8000/healthz
   ```

Gehört das Verzeichnis dem Benutzer `htmlupd`, stelle den Befehlen aus Schritt 2 und 4 `sudo -u htmlupd` voran.

> **Achtung:** Bei einer Rücknahme über die Sicherung geht alles verloren, was seit dem Update in der Datenbank entstanden ist. Dateien, die in dieser Zeit hochgeladen wurden, bleiben im Volume `uploads` liegen, sind aber in der wiederhergestellten Datenbank nicht mehr verzeichnet. Hole im Zweifel Unterstützung, bevor du diesen Weg gehst.
