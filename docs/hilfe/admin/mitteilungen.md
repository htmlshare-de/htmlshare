---
titel: Banner und Mails
rolle: admin
routen: ["/admin/mitteilungen"]
nur_superadmin: false
stand: 2026-12-20
---

Unter Admin → **Banner und Mails** informierst du alle Nutzer:innen: mit einem Hinweis-Banner in der App und mit Mails an alle aktiven Konten. Du findest die Seite im Menü **Admin** im Abschnitt **Mitteilungen**. Welche Karten du siehst, hängt von deinen Rechten ab.

| Karte | Wer sieht sie |
|---|---|
| In-App-Banner | Konten mit dem Recht „Nutzungsbedingungen, Banner, Info-Mail“; bei eingeschalteten Gruppen nur Superadmins |
| Wartungs-Mail an alle aktiven Nutzer:innen | Konten mit dem Recht „Nutzungsbedingungen, Banner, Info-Mail“ |
| Update-Info an alle aktiven Nutzer:innen | wie oben |

Version, Updates und Vorschaubilder stehen auf einer eigenen Seite: [Updates und Wartung](wartung.md) (nur Superadmin). Bis Version 0.41 hieß die gemeinsame Seite „Wartung & Banner“; die alte Adresse `/admin/wartung` leitet weiter.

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

> **Achtung:** Der Versand lässt sich nicht abbrechen. Schicke dir immer zuerst die Test-Mail. Voraussetzung ist ein eingerichteter Mailversand (Admin → **Einstellungen**, Reiter **Mail**; siehe [Konfiguration](konfiguration.md)).

> **Hinweis:** Für Rundmails gilt die Tagesgrenze für Mails. Hätte eine Rundmail mehr Empfänger, als heute noch gehen, zeigt die Vorschau einen gelben Hinweis, und der Versand wird ganz abgelehnt. Die Grenze stellt ein Superadmin unter Admin → **Einstellungen**, Reiter **Speicher und Grenzen**, ein. Siehe [Konfiguration](konfiguration.md).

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
