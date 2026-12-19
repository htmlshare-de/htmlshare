---
titel: Wartung und Banner
rolle: admin
routen: ["/admin/wartung"]
nur_superadmin: false
stand: 2026-12-15
---

Unter Admin → **Wartung & Banner** informierst du alle Nutzer:innen: mit einem Hinweis-Banner in der App und mit Mails an alle aktiven Konten. Superadmins sehen hier außerdem die laufende Version, starten Updates und erzeugen Vorschaubilder neu. Welche Karten du siehst, hängt von deinen Rechten ab.

| Karte | Wer sieht sie |
|---|---|
| Version und Updates | Superadmin, wenn „Updates im Admin-Bereich anzeigen“ eingeschaltet ist |
| In-App-Banner | Konten mit dem Recht „Nutzungsbedingungen, Banner, Info-Mail“ |
| Wartungs-Mail an alle aktiven Nutzer:innen | wie oben |
| Update-Info an alle aktiven Nutzer:innen | wie oben |
| Vorschaubilder | Superadmin |

Ganz oben stehen immer drei Angaben zum laufenden Stand: **Version**, **Commit** (die genaue Kennung des Programmstands) und **Datenbank-Revision**. Nenne diese Angaben, wenn du einen Fehler meldest.

## In-App-Banner

Der Banner ist ein Hinweis, der allen angemeldeten Nutzer:innen oben in der App angezeigt wird, zum Beispiel vor einem Update.

![Karte „In-App-Banner“ mit Start, Ende, Banner-Text, Status und den Knöpfen zum Speichern und Entfernen](../bilder/admin/wartung-1.png)

1. Trage **Start (lokale Zeit)** und **Ende (lokale Zeit)** ein. In diesem Zeitraum ist der Banner sichtbar; danach verschwindet er von selbst.
2. Trage den **Banner-Text (max. 500 Zeichen)** ein, zum Beispiel „Update am Mittwoch 18:00–18:30, kurze Downtime möglich.“
3. Klicke auf **Banner speichern**.

Unter den Feldern zeigt **Status**, ob der Banner gerade **aktiv** oder **inaktiv** ist.

**Banner sofort entfernen** löscht Text und Zeitraum nach einer Rückfrage. Dasselbe erreichst du, indem du den Text leerst und speicherst.

## Wartungs-Mail an alle aktiven Nutzer:innen

Mit dieser Karte kündigst du ein Wartungsfenster per Mail an. Die App baut aus deinen Angaben eine einheitliche Mail. Sie enthält automatisch den Hinweis, dass nach einem Update vereinzelt Fehler auftreten können und gern gemeldet werden dürfen.

1. Passe den **Betreff** an.
2. Trage **Wartungs-Start (lokale Zeit)** und **Wartungs-Ende (lokale Zeit)** ein.
3. Ergänze bei Bedarf eine **Zusätzliche Notiz (optional)**.
4. Klicke auf **Vorschau**. Unter den Knöpfen erscheint die Mail, und du siehst, an wie viele Empfänger:innen sie geht.
5. Klicke auf **Test an mich**. Du bekommst die Mail an deine eigene Adresse; es erscheint „Test-Mail an dich verschickt.“
6. Wenn alles stimmt, klicke auf **An alle senden** und bestätige die Rückfrage.

Danach erscheint „Versand eingereiht.“ mit der Zahl der Empfänger und der geschätzten Dauer. Nach Abschluss zeigt **Letzter Versand**, wie viele Mails gesendet wurden und ob welche fehlgeschlagen sind.

> **Achtung:** Der Versand lässt sich nicht abbrechen. Schicke dir immer zuerst die Test-Mail. Voraussetzung ist ein eingerichteter Mailversand (siehe [Konfiguration](konfiguration.md)).

> **Hinweis:** Für Rundmails gilt die Tagesgrenze für Mails. Hätte eine Rundmail mehr Empfänger, als heute noch gehen, zeigt die Vorschau einen gelben Hinweis, und der Versand wird ganz abgelehnt. Siehe [Konfiguration](konfiguration.md).

## Update-Info an alle aktiven Nutzer:innen

Diese Karte verschickt eine Mail über neue Funktionen. Es geht nicht um ein Wartungsfenster, nur um die Neuerungen.

Unter **Inhalt** wählst du zwischen einer **Vorlage** und **Freitext**:

- Eine **Vorlage** kommt mit einem Update und ist fertig gestaltet: kurze Texte, Bilder und ein Knopf, der auf eure Instanz führt. Zu jeder neuen Version gibt es eine eigene Vorlage, auch wenn sie nur Fehler behebt; die neueste ist vorausgewählt. Blöcke zu Funktionen, die bei euch ausgeschaltet sind, fehlen in der Mail. Die Bilder stecken in der Mail selbst und erscheinen sofort, ohne Nachladen aus dem Netz. Es gibt weder Zählpixel noch Klick-Zählung.
- Beim **Freitext** schreibst du die Neuerungen selbst, eine pro Zeile. Jede Zeile wird in der Mail ein eigener Aufzählungspunkt.

![Karte „Update-Info“ mit gewählter Vorlage, vorausgefülltem Betreff und der Vorschau der gestalteten Mail](../bilder/admin/wartung-3.png)

1. Wähle unter **Inhalt** die Vorlage oder **Freitext**.
2. Passe den **Betreff** an. Bei einer Vorlage ist er schon ausgefüllt.
3. Beim Freitext: Trage bei **Neue Funktionen (eine pro Zeile)** die Neuerungen ein.
4. Klicke auf **Vorschau**, dann auf **Test an mich**. Prüfe die Testmail in deinem Mailprogramm.
5. Klicke auf **An alle senden** und bestätige.

Auch hier zeigt **Letzter Versand** das Ergebnis, und auch dieser Versand lässt sich nicht abbrechen.

## Banner und Mails bei eingeschalteten Gruppen

Hat ein Superadmin die [Gruppen](gruppen.md) eingeschaltet, gilt:

- **In-App-Banner:** Der Banner erscheint bei allen Gruppen. Die Karte sehen deshalb nur Superadmins.
- **Wartungs-Mail und Update-Info eines Admins** gehen an die Konten der eigenen Gruppe. Unter den Feldern steht „Geht an die Konten deiner Gruppe …“.
- **Als Superadmin** wählst du im Feld **Empfänger** zwischen **Alle Gruppen** und einer einzelnen Gruppe. Die Zahl im Knopf „An alle senden“ zeigt nach der Vorschau, wie viele Konten die Mail bekommen.

## Version und Updates (nur Superadmin)

Die Karte erscheint, wenn unter Admin → System „Updates im Admin-Bereich anzeigen“ eingeschaltet ist. Die Einrichtung auf dem Server und alle Hintergründe stehen unter [Backup und Update](backup-und-update.md).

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

Darunter legst du im Bereich **Automatische Updates** fest, ob und wann neue Versionen von selbst kommen. Wie das geht, steht unter [Backup und Update](backup-und-update.md#automatische-updates).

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

## Vorschaubilder (nur Superadmin)

Für jede Seite erzeugt der Server automatisch ein Bild für die Kachel im Dashboard.

- Das Kennzeichen zeigt **Renderer erreichbar** oder **Renderer nicht erreichbar** (der Renderer ist der Container, der die Bilder erzeugt).
- Daneben stehen die Zahlen **offen**, **fertig** und **fehlgeschlagen**.
- **Aktualisieren** lädt die Zahlen neu.
- **Alle neu erzeugen** reiht sämtliche Seiten nach einer Rückfrage erneut ein, etwa nach einem Update. Das läuft im Hintergrund; vorhandene Bilder bleiben sichtbar, bis das neue fertig ist.

Steht dort „Automatische Vorschaubilder sind auf dieser Instanz ausgeschaltet“, ist in der Datei `.env` auf dem Server `PREVIEWS_ENABLED=false` gesetzt oder `RENDERER_TOKEN` fehlt (siehe [Installation](installation.md)).
