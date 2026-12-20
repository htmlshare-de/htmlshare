# Updates

HTMLShare erscheint in Versionen mit Git-Tags der Form `vX.Y.Z`, Vorabversionen
als `vX.Y.Z-rcN`. Was sich geändert hat, steht in `CHANGELOG.md` und auf der
Release-Seite des Projekts. Lies vor jedem Update den Abschnitt der neuen
Version, vor allem, was unter „Changed“ steht.

## Update von Hand

Im Verzeichnis der Installation:

```sh
cd /opt/htmlshare
sh scripts/deploy.sh v0.40.0
```

Das Skript

1. holt die Tags vom Repo und prüft, bevor es etwas ändert: Gibt es den Tag,
   liegt er auf `main`, ist er neuer als der laufende Stand (kein Downgrade),
   passt er zu Kanal, Sperre und Zwischenstopp (siehe unten)?
2. sichert die Datenbank nach `/var/backups/htmlshare/<instanz>/` oder, ohne
   Schreibrecht dort, nach `~/htmlshare-backups/<instanz>/`. Es behält die
   letzten 10 Sicherungen.
3. checkt den Tag aus, baut die Images (oder holt sie fertig, siehe unten) und
   startet die Dienste neu. Neue Datenbank-Versionen spielt die App beim Start
   selbst ein.
4. wartet bis zu drei Minuten, dass `http://127.0.0.1:${APP_PORT}/healthz` die
   neue Version meldet.

Die letzte Zeile sagt, wie es ausging:

| Ende | Exit | Bedeutung |
|---|---|---|
| `[deploy] RESULT state=succeeded` | 0 | die neue Version läuft |
| `[deploy] RESULT state=rejected` | 2 | abgelehnt, nichts geändert; der Grund steht davor |
| `[deploy] RESULT state=rolled_back` | 3 | die neue Version kam nicht hoch, die Datenbank war noch unverändert, die alte läuft wieder |
| `[deploy] RESULT state=failed` | 1 | gescheitert, Rücknahme von Hand nötig (siehe unten); der Pfad der Sicherung steht hinter `backup=` |

Weitere Aufrufe:

```sh
sh scripts/deploy.sh --rebuild          # laufenden Stand neu bauen, etwa nach einer Änderung der .env
sh scripts/deploy.sh v0.40.0 --unpin    # trotz Sperre auf genau diese Version
```

## Laufende Version prüfen

```sh
curl -fsS http://127.0.0.1:8000/healthz
git describe --tags
```

`APP_PORT` statt `8000`, falls geändert. Im Browser zeigt Admin → **Updates und
Wartung** Version und Datenbank-Revision.

## Zwischenstopps

Manche Versionen setzen eine bestimmte Vorversion voraus, etwa weil eine
Datenbank-Anpassung in zwei Schritten geschieht. Das steht im Tag selbst in
`deploy/upgrade.json` (`min_from`). Fehlt der Zwischenstopp, lehnt das Skript
ab:

```text
[deploy] Abgelehnt: Zwischenstopp nötig: erst v0.41.0, dann v0.43.0
```

Dann erst auf die genannte Version gehen, danach auf die gewünschte.

## Kanal, Sperre, Ort der Sicherung

Einstellungen je Instanz stehen, wenn gewünscht, in
`/etc/htmlshare-updater/<instanz>.conf` (Instanzname: `HTMLSHARE_INSTANCE`
aus der `.env`, sonst `COMPOSE_PROJECT_NAME`). Die Datei ist ein
Shell-Schnipsel:

```sh
CHANNEL=stable            # 'rc' nimmt auch Vorabversionen
PINNED=                   # z. B. v0.40.0: nur diese Version, bis die Sperre aufgehoben ist
BACKUP_DIR=/var/backups/htmlshare/htmlshare
KEEP_BACKUPS=10
PULL_IMAGES=0             # 1: fertige Images aus der Registry statt selbst bauen
IMAGE_BASE=ghcr.io/htmlshare-de/htmlshare
```

Mit `PULL_IMAGES=1` holt das Skript `IMAGE_BASE:<tag>`,
`IMAGE_BASE-renderer:<tag>` und `IMAGE_BASE-transcoder:<tag>`, mit Profil
`youtube-offline` dazu `IMAGE_BASE-ytfetch:api1`. Sind sie nicht erreichbar,
baut es selbst. Das rollende `ytfetch:api1` holt der Update-Dienst zusätzlich
jeden Tag (Timer `htmlshare-updater-ytfetch@<instanz>`); ohne Profil tut der
Timer nichts.

## Update-Dienst und Updates aus dem Admin-Bereich

Wer Updates im Browser anstoßen oder automatisch einspielen will, richtet den
Update-Dienst ein. Er läuft auf dem Host unter einem eigenen Benutzer,
prüft regelmäßig auf neue Versionen und ruft dasselbe `scripts/deploy.sh` auf:

```sh
sudo sh deploy/updater/install.sh htmlshare /opt/htmlshare --channel stable
```

Wann neue Versionen von selbst kommen, stellt ein Superadmin im Admin-Bereich
ein (Admin → Updates und Wartung, „Automatische Updates“: Wochentage, Uhrzeit, nur
Fehlerbehebungen oder alle, Reifezeit). Der ältere Schalter `--auto` holt
dagegen jede Nacht um 03:00 die neueste erlaubte Version; beides zusammen
nicht einschalten. Mit `--admin-mail` meldet der Dienst das Ergebnis per Mail. Alle Schalter und die Schritte danach beschreibt die
Hilfe [`../hilfe/admin/backup-und-update.md`](../hilfe/admin/backup-und-update.md),
Abschnitte „Update-Dienst einrichten“ und „Updates aus dem Admin-Bereich“.

## Rückweg

- **Automatisch** (`state=rolled_back`): Nichts tun außer die Ursache suchen,
  `docker compose logs --tail 80 app`.
- **Von Hand** (`state=failed`): Die Datenbank ist schon angepasst und passt
  nicht mehr zur alten Version. Zurück geht es nur mit der Sicherung, die vor
  dem Update entstand. Die Schritte stehen in der Hilfe
  [`../hilfe/admin/backup-und-update.md`](../hilfe/admin/backup-und-update.md),
  Abschnitt „Rücknahme“. Alles, was seit dem Update in die Datenbank kam, geht
  dabei verloren.

Ein Downgrade auf eine ältere Version ohne Sicherung gibt es nicht.

## Vor einem Update

- Den Abschnitt der Version in `CHANGELOG.md` lesen.
- Prüfen, ob die letzte Sicherung außer Haus geklappt hat
  ([`04-backup-und-restore.md`](04-backup-und-restore.md)).
- Die Einstellungen prüfen: `docker compose exec app python -m app.doctor`
  muss „Keine Befunde.“ melden oder nur Warnungen, die du kennst
  ([Prüfen und überwachen](07-fehlersuche.md#prüfen-und-überwachen)).
- Nicht während des Unterrichts: Die App ist beim Neustart einige Sekunden
  bis Minuten nicht erreichbar.
