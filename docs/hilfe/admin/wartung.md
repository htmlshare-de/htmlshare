---
titel: Updates und Wartung
rolle: admin
routen: ["/admin/updates", "/admin/wartung"]
nur_superadmin: true
stand: 2026-12-20
---

Unter Admin → **Updates und Wartung** siehst du als Superadmin die laufende Version, startest Updates, planst automatische Updates und erzeugst Vorschaubilder neu. Du findest die Seite im Menü **Admin** im Abschnitt **Instanz**. Banner und Rundmails stehen auf einer eigenen Seite: [Banner und Mails](mitteilungen.md). Bis Version 0.41 hieß die gemeinsame Seite „Wartung & Banner“; die alte Adresse `/admin/wartung` leitet Superadmins hierher.

| Karte | Wer sieht sie |
|---|---|
| Startprüfung | Superadmin, nur wenn beim Start etwas aufgefallen ist |
| Updates aus dem Admin-Bereich | Superadmin |
| Version und Updates (mit Automatische Updates und Verlauf) | Superadmin, wenn „Updates im Admin-Bereich anzeigen“ eingeschaltet ist |
| Vorschaubilder | Superadmin |

Ganz oben stehen immer drei Angaben zum laufenden Stand: **Version**, **Commit** (die genaue Kennung des Programmstands) und **Datenbank-Revision**. Nenne diese Angaben, wenn du einen Fehler meldest.

## Startprüfung

Bei jedem Start prüft HTMLShare die Einstellungen auf dem Server, also die Datei `.env`. Ist dabei etwas aufgefallen, steht oben die Karte **Startprüfung**. Jeder Punkt nennt die Einstellung, was nicht stimmt, und einen Vorschlag. Den Wert selbst zeigt die Karte nie.

- **Fehler** (rot) heißt: Das solltest du bald beheben, etwa einen Platzhalter wie `change-me-please` oder einen Schlüssel in falscher Form. Die App läuft trotzdem weiter.
- **Warnung** (gelb) heißt: Das ist ungewöhnlich, kann aber gewollt sein, etwa ein kurzes Geheimnis.

Ändern kannst du die Einstellungen nur auf dem Server, nicht in der App. Wer den Server betreut, findet die Befehle unter [Fehlersuche: Prüfen und überwachen](https://github.com/htmlshare-de/htmlshare/blob/main/docs/selfhosting/07-fehlersuche.md#prüfen-und-überwachen) in der Selbsthosting-Doku. Nach dem Ändern startet die App neu, und die Karte verschwindet, wenn alles stimmt.

## Updates aus dem Admin-Bereich

**Updates im Admin-Bereich anzeigen** blendet auf dieser Seite die Karte „Version und Updates“ ein: laufende Version, verfügbare Versionen mit Release-Text und den Verlauf. Ein Update anstoßen kann jeder Superadmin, und jedes Update verlangt einen frischen Code aus der Authenticator-App. Voraussetzung ist der Update-Dienst auf dem Server; ohne ihn zeigt die Karte „Kein Update-Dienst eingerichtet“. Klicke nach dem Umschalten auf **Speichern**. Alles Weitere unter [Backup und Update](backup-und-update.md).

![Karte „Updates aus dem Admin-Bereich“ auf der Seite „Updates und Wartung“ mit dem Schalter „Updates im Admin-Bereich anzeigen“](../bilder/admin/backup-und-update-1.png)

## Version und Updates

Die Karte erscheint, wenn oben auf dieser Seite **Updates im Admin-Bereich anzeigen** eingeschaltet ist. Die Einrichtung auf dem Server und alle Hintergründe stehen unter [Backup und Update](backup-und-update.md).

![Karte „Version und Updates“ mit der laufenden Version, dem Kanal und der Liste der verfügbaren Versionen](../bilder/admin/wartung-2.png)

### Was die Karte zeigt

- **Läuft:** die laufende Version, dazu **Kanal**, **Instanz** und das Alter der Liste („Stand der Liste: vor … Min.“). Der Server aktualisiert die Liste stündlich.
- **Kein Update-Dienst eingerichtet.** Auf dieser Instanz lassen sich Updates nur auf dem Server einspielen.
- **Diese Instanz ist auf … festgesetzt.** Updates sind gesperrt; aufheben lässt sich das nur auf dem Server.
- **Für Updates ist die Zwei-Faktor-Anmeldung Pflicht.** Richte sie zuerst im Profil ein.
- Die Liste der verfügbaren Versionen, die neueste zuerst. **Release-Text anzeigen** zeigt, was die Version ändert. Kennzeichen: **Vorabversion**, **Zwischenstopp nötig: erst …** (du musst zuerst die genannte Version einspielen), **gesperrt** oder **nicht erlaubt**.
- „Keine neuere Version verfügbar.“, wenn die Instanz aktuell ist.

### Ein Update starten

1. Lies den Release-Text der Version.
2. Klicke auf **Auf … aktualisieren …**.
3. Wähle **Jetzt** oder **Geplant**. Bei „Geplant“ trägst du **Datum und Uhrzeit (Ortszeit)** ein; vorgeschlagen ist 02:00 Uhr.
4. Lass **Hinweis-Banner für alle Nutzer:innen setzen** angehakt, damit alle den Hinweis sehen.
5. Trage bei **Code aus der Authenticator-App** den aktuellen Code ein. Wiederherstellungscodes gelten hier nicht.
6. Klicke auf **Update jetzt starten** bzw. **Update planen**.

Alle aktiven Admins bekommen eine Mail. Vor dem Update sichert der Server die Datenbank. Während des Updates ist die App kurz nicht erreichbar; die Karte zeigt „App startet neu …“ und lädt von selbst neu, sobald die neue Version antwortet.

Ein geplantes Update brichst du bis zum Start mit **Geplantes Update abbrechen** ab.

### Automatische Updates

Unter der Liste der Versionen steht der Bereich **Automatische Updates**. Dort legst du fest, ob und wann neue Versionen von selbst eingespielt werden. Die Vorgabe ist aus.

1. Klicke auf **Zeitplan ändern …**.
2. Schalte **Updates automatisch einspielen** ein.
3. Wähle die Wochentage und die **Uhrzeit (Ortszeit)**.
4. Wähle, was eingespielt wird: **Nur Fehlerbehebungen** oder **Alle neuen Versionen**.
5. Lege die **Reifezeit** fest: So viele Tage nach dem Erscheinen wartet eine Version mindestens.
6. Trage den aktuellen **Code aus der Authenticator-App** ein und speichere.

Ein Update nach Zeitplan steht danach oben in der Karte mit dem Zusatz „nach Zeitplan“. Alle Einzelheiten, auch was bei einem gescheiterten automatischen Update passiert, stehen unter [Backup und Update](backup-und-update.md#automatische-updates).

### Verlauf

Die Tabelle **Verlauf** zeigt die letzten Aufträge mit **Angefordert**, **Ziel**, **Von**, **Ausgelöst von**, **Status** und **Meldung**. Bei Updates nach Zeitplan steht unter **Ausgelöst von** „Zeitplan“.

| Status | Bedeutung |
|---|---|
| Geplant | wartet auf den eingestellten Zeitpunkt |
| Übergeben | an den Server übergeben, noch nicht begonnen |
| Läuft | Update wird gerade eingespielt |
| Erfolgreich | neue Version läuft |
| Zurückgenommen | Start gescheitert, die alte Version läuft wieder |
| Fehlgeschlagen | Start gescheitert, Eingreifen auf dem Server nötig |
| Abgelehnt | der Server hat den Auftrag nicht angenommen; Grund in der Meldung |
| Abgebrochen | geplantes Update wurde abgebrochen |

Bei **Fehlgeschlagen** steht in der Meldung, wo die Sicherung der Datenbank liegt. Wie du damit zurückkehrst, steht unter [Backup und Update](backup-und-update.md).

## Vorschaubilder

Für jede Seite erzeugt der Server automatisch ein Bild für die Kachel im Dashboard.

- Das Kennzeichen zeigt **Renderer erreichbar** oder **Renderer nicht erreichbar** (der Renderer ist der Container, der die Bilder erzeugt).
- Daneben stehen die Zahlen **offen**, **fertig** und **fehlgeschlagen**.
- **Aktualisieren** lädt die Zahlen neu.
- **Alle neu erzeugen** reiht sämtliche Seiten nach einer Rückfrage erneut ein, etwa nach einem Update. Das läuft im Hintergrund; vorhandene Bilder bleiben sichtbar, bis das neue fertig ist.

Steht dort „Automatische Vorschaubilder sind auf dieser Instanz ausgeschaltet“, ist in der Datei `.env` auf dem Server `PREVIEWS_ENABLED=false` gesetzt oder `RENDERER_TOKEN` fehlt (siehe [Installation](installation.md)).
