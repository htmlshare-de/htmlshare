---
titel: Benutzer verwalten
rolle: admin
routen: ["/admin/users", "/admin/bestaetigen"]
nur_superadmin: false
stand: 2026-11-25
---

Unter Admin → **Benutzer** lädst du Personen ein, änderst ihre Daten und ihren Speicher, sperrst Konten und löschst sie. Diese Seite erklärt jede Aktion und die Abfrage „Admin-Bereich bestätigen“, die beim Betreten des Admin-Bereichs erscheinen kann.

## Die Benutzerliste

![Benutzerliste mit den Spalten Benutzer, E-Mail, Rolle, Status, Speicher, Erstellt und Aktionen; ein Konto trägt das Kennzeichen „abgelaufen“, eines „bis 30.11.2026“](../bilder/admin/benutzer-1.png)

Oben rechts wählst du, welche Konten die Liste zeigt: **Alle**, **Aktiv**, **Inaktiv**, **Einladung offen**, **Ohne Zugangsdaten**, **Abgelaufen** oder **Gelöscht**.

Die Spalte **Status** zeigt Kennzeichen:

| Kennzeichen | Bedeutung |
|---|---|
| **aktiv** | Konto kann sich anmelden |
| **inaktiv** | Konto ist von Hand gesperrt (deaktiviert) |
| **bis TT.MM.JJJJ** | befristetes Konto: bis einschließlich diesem Tag nutzbar |
| **abgelaufen**, darunter „Löschung am …“ | Das Ablaufdatum ist vorbei, das Konto ist gesperrt; am genannten Datum wird es endgültig gelöscht |
| **Einladung offen** | Die Person hat ihre Einladung noch nicht eingelöst |
| **gelöscht**, darunter „endgültig ab …“ | Konto liegt im Papierkorb; ab dem Datum wird es endgültig gelöscht |
| **ohne Zugangsdaten** | über einen Einladungscode registriert, ohne E-Mail und Passwort |
| **Einladungscode** | über einen Einladungscode registriert |
| **IServ** | Anmeldung über IServ ist möglich |
| **2FA** | Zwei-Faktor-Anmeldung für den Admin-Bereich ist eingerichtet |
| **2FA Pflicht** | Zwei-Faktor-Anmeldung ist für dieses Konto Pflicht |

In der Spalte **Rolle** steht zusätzlich **eigene Rechte**, wenn die Rechte des Kontos von der Rolle abweichen (siehe [Rollen und Rechte](rollen-und-rechte.md)).

Die Spalte **Speicher** zeigt belegten Speicher und Kontingent mit einem Balken. **Vorgabe** heißt: Das Konto folgt dem Wert aus den Einstellungen. **eigener Wert** heißt: Das Konto hat ein eigenes Kontingent.

Alle Aktionen erreichst du über den Knopf mit den drei Punkten am Ende der Zeile.

![Geöffnetes Aktionen-Menü eines Kontos mit Bearbeiten, Rechte, Rolle wechseln, Deaktivieren, Passwort-Reset und Löschen](../bilder/admin/benutzer-2.png)

## Wer hat ein Konto angelegt?

In der Spalte **Status** steht unter den Kennzeichen eine Zeile **Zugang durch**:

- **Zugang durch *Name***: Ein Admin hat das Konto eingeladen oder mit Startpasswort angelegt.
- **Zugang über Einladungscode von *Name***: Die Person hat sich mit einem Einladungscode registriert, den dieser Admin erstellt hat.
- **Zugang über IServ (selbst angelegt)**: Das Konto ist beim ersten Anmelden über IServ entstanden.
- **Zugang: nicht erfasst**: Für ältere Konten und das erste Konto der Einrichtung liegt keine Angabe vor.

Gehört der Anlegende nicht zu deiner Gruppe, steht dort nur „ein Superadmin“ oder „ein anderes Konto“. Alle Vorgänge mit Datum findest du im [Audit-Log](audit-log.md) über den Knopf **Zugänge**.

## Ein Konto einladen

1. Klicke oben rechts auf **Einladen**.
2. Trage im Dialog „Konto einladen“ **Vorname**, **Nachname** und **E-Mail** ein.
3. Wähle die **Rolle**. Als Admin lädst du Lehrkräfte ein. „Admin“ und „Superadmin“ sehen nur Superadmins; für „Superadmin“ ist zusätzlich ein Code aus der Authenticator-App nötig. Soll jemand Admin werden, wende dich an den Superadmin; die Kontaktadresse steht unter der Auswahl.
4. Klicke auf **Einladung senden**.

Die Person bekommt eine Mail mit einem Link, über den sie ihr Passwort festlegt. Das Konto steht bis dahin auf **Einladung offen**.

**Wenn keine Mail verschickt werden kann** (kein Mailversand eingerichtet oder Versand gescheitert), erscheint über der Liste ein gelber Kasten: „Mail konnte nicht verschickt werden. Bitte den folgenden Link manuell übermitteln“. Klicke auf **Kopieren** und gib den Link auf einem sicheren Weg weiter.

Denselben Kasten siehst du mit dem Hinweis „Die Tagesgrenze für Mails ist erreicht“, wenn deine Gruppe oder die Instanz heute schon ihre Zahl an Mails verschickt hat. Die Einladung ist trotzdem angelegt; gib den Link selbst weiter.

Wie lange der Link gilt, stellst du unter Admin → Einstellungen → „Token-Gültigkeitsdauer“ ein (Vorgabe 7 Tage). Ist er abgelaufen, wählst du im Aktionen-Menü **Einladung erneut**.

Sollen sich viele Personen selbst registrieren, etwa in einer Fortbildung, nutze [Einladungscodes](einladungscodes.md).

## Ein Konto bearbeiten

Wähle im Aktionen-Menü **Bearbeiten**. Im Dialog änderst du:

- **Vorname**, **Nachname**, **E-Mail (Login)**
- **Rolle** (siehe [Rollen und Rechte](rollen-und-rechte.md))
- **Speicherkontingent**
- **Konto gültig bis** (nicht bei Superadmins)

Klicke auf **Speichern**.

### Ablaufdatum je Konto

![Dialog „User bearbeiten“ mit dem hervorgehobenen Feld „Konto gültig bis“](../bilder/admin/benutzer-3.png)

Mit **Konto gültig bis** befristest du ein Konto. Leer heißt unbefristet. Das Datum ist der letzte Tag, an dem das Konto nutzbar ist; in der Nacht danach wird es gesperrt. Ein Datum in der Vergangenheit nimmt die App nicht an.

Ein abgelaufenes Konto unterscheidet sich von einem von Hand gesperrten:

- Die Person kann sich weiter anmelden, sieht aber nur die Seite „Konto abgelaufen“ und lädt dort eine Sicherung ihrer Seiten herunter.
- Solange sie keine Sicherung geladen hat, bekommt sie alle 30 Tage eine Erinnerung per Mail.
- 90 Tage nach der Sperre wird das Konto endgültig gelöscht (Frist einstellbar unter Einstellungen → „Befristete Konten“).

**Verlängern:** Trage ein neues Datum ein oder leere das Feld. Das Konto ist sofort wieder aktiv, und die Freigaben gehen wieder. API-Tokens bleiben beendet. „Aktivieren“ gibt es bei abgelaufenen Konten nicht, weil das Datum sonst in der Vergangenheit bliebe.

Beim Anlegen vieler Konten setzt du das Datum bequemer an der Einladung (siehe [Einladungscodes](einladungscodes.md)).

### Speicher je Konto

Im Abschnitt **Speicherkontingent** steht in Klammern, wie viel das Konto belegt.

- **Vorgabe (… MB)**: Das Konto folgt dem Wert aus Admin → Einstellungen → „Speicher je Konto“. Änderst du die Vorgabe, ändert sich das Kontingent mit.
- **Eigener Wert:** Trage das Kontingent in MB ein (0 bis 10240).

Liegt der Wert unter dem belegten Speicher, erscheint der Hinweis „Weniger als bereits belegt: Die Seiten bleiben erhalten, neue Uploads werden abgelehnt.“

## Gruppen in der Benutzerliste

Dieser Abschnitt gilt nur, wenn ein Superadmin die [Gruppen](gruppen.md) eingeschaltet hat.

**Als Admin** siehst du nur die Konten deiner Gruppe. Oben neben der Überschrift steht „Gruppe: …“. Konten, die du einlädst, kommen in deine Gruppe.

**Als Superadmin** siehst du in der Vorgabe ebenfalls deine eigene Gruppe. Daneben stehen zwei Bedienelemente:

- die **Auswahl der Gruppe**: zeigt die Konten einer anderen Gruppe,
- **Alle Benutzer anzeigen**: zeigt alle Konten der Instanz. Die Spalte **Gruppe** nennt die Zugehörigkeit.

![Benutzerliste eines Superadmins mit der Auswahl der Gruppe, dem hervorgehobenen Haken „Alle Benutzer anzeigen“ und der Spalte „Gruppe“](../bilder/admin/benutzer-4.png)

So hängst du ein Konto in eine andere Gruppe (nur Superadmin):

1. Klicke in der Zeile auf die drei Punkte und dann auf **Bearbeiten**.
2. Wähle im Feld **Gruppe** die neue Gruppe.
3. Klicke auf **Speichern**.

Seiten, Freigaben und bereits zugestellte Sendungen bleiben erhalten. Im Postkorb sieht das Konto danach nur noch die neue Gruppe. Hat die Zielgruppe ihre Höchstzahl an Konten erreicht, lehnt die App das Umhängen ab.

Im Dialog „Konto einladen“ wählst du als Superadmin ebenfalls die **Gruppe** des neuen Kontos.

## Passwort zurücksetzen

Wähle im Aktionen-Menü **Passwort-Reset** und bestätige. Die Person bekommt eine Mail mit einem Link zum Setzen eines neuen Passworts; es erscheint „Reset-Mail wurde verschickt.“ Ohne Mailversand zeigt die App den Link wie bei der Einladung zum Kopieren an.

Bei Konten **ohne Zugangsdaten** heißt der Menüpunkt **Anmelde-Link erzeugen**. Die App zeigt dann einen Link und einen QR-Code. Die Person scannt den Code oder öffnet den Link, legt E-Mail und Passwort fest und ist danach wieder angemeldet. Der Link gilt einmal.

## Ein Konto sperren (deaktivieren)

Sperren ist der richtige Weg, wenn jemand vorübergehend keinen Zugang haben soll.

1. Wähle im Aktionen-Menü **Deaktivieren**.
2. Bestätige die Rückfrage.

Danach steht das Konto auf **inaktiv**. Seine Freigaben sind nicht mehr erreichbar, Sitzungen und API-Tokens enden. Seiten und Dateien bleiben erhalten. Mit **Aktivieren** hebst du die Sperre auf.

## Ein Konto löschen

Löschen läuft in zwei Stufen. Die erste lässt sich rückgängig machen, die zweite nicht.

### Stufe 1: In den Papierkorb

1. Wähle im Aktionen-Menü **Löschen**.
2. Der Dialog „Konto löschen“ nennt die Folgen:
   - Freigaben sind ab sofort nicht mehr erreichbar.
   - Sitzungen und API-Tokens enden, offene Sendungen im Postkorb werden geschlossen.
   - Seiten, Dateien und Eingaben bleiben für die Papierkorb-Frist erhalten.
   - Danach wird das Konto mit allen Daten endgültig gelöscht.
3. Klicke auf **In den Papierkorb**.

Das Konto erscheint jetzt nur noch im Filter **Gelöscht** (und unter **Alle**) mit dem Kennzeichen **gelöscht** und dem Datum „endgültig ab …“. Die Frist stellst du unter Admin → Einstellungen → „Papierkorb“ ein (Vorgabe 30 Tage).

### Wiederherstellen

Wähle beim gelöschten Konto im Aktionen-Menü **Wiederherstellen** und bestätige. Seiten und Freigaben sind dann wieder erreichbar. API-Tokens bleiben beendet; die Person legt bei Bedarf neue an.

### Stufe 2: Endgültig löschen

Nach Ablauf der Frist erledigt das der nächtliche Aufräumlauf von selbst. Du kannst es auch sofort tun, zum Beispiel bei einem Löschwunsch.

1. Stelle den Filter auf **Gelöscht**.
2. Wähle im Aktionen-Menü **Endgültig löschen …**.
3. Der Dialog „Konto endgültig löschen“ zählt auf, was gelöscht wird: Seiten mit Versionen, Ordner, Tags, Freigaben, gespeicherte Eingaben von Schüler:innen, Sicherungen, offene Sendungen, Zwei-Faktor-Daten, API-Tokens und Verbindungen. Im Audit-Log werden Name, E-Mail und Browser entfernt.
4. Tippe zur Bestätigung den angezeigten Text ab (die E-Mail-Adresse des Kontos).
5. Klicke auf **Endgültig löschen**.

> **Achtung:** Das lässt sich nicht rückgängig machen. Angenommene Sendungen bleiben bei den Kolleg:innen, die sie angenommen haben. Sicherungen der Datenbank auf dem Server enthalten das Konto noch, bis sie ablaufen (siehe [Datenschutz](datenschutz.md)).

Das eigene Konto kannst du weder deaktivieren noch löschen.

## Zwei-Faktor-Anmeldung je Konto

Diese Menüpunkte erscheinen nur bei Admin- und Superadmin-Konten:

- **2FA Pflicht** bzw. **2FA Pflicht aufheben**: macht die Zwei-Faktor-Anmeldung für dieses eine Konto zur Pflicht. Ohne Einrichtung kommt das Konto dann nicht mehr in den Admin-Bereich. Der Punkt erscheint nur, wenn die Richtlinie nicht auf „Aus“ steht (siehe [Konfiguration](konfiguration.md)).
- **2FA zurücksetzen**: löscht die Einrichtung und die Wiederherstellungscodes eines anderen Kontos, zum Beispiel nach Verlust des Handys. Das Konto richtet die Zwei-Faktor-Anmeldung danach im Profil neu ein.

Die eigene Zwei-Faktor-Anmeldung setzt du hier nicht zurück; **Abschalten** geht im eigenen Profil. Konten von Superadmins verwaltet nur ein Superadmin.

## Admin-Bereich bestätigen

Ist die Zwei-Faktor-Anmeldung für dein Konto aktiv, erscheint beim ersten Klick auf einen Punkt im Menü **Admin** die Seite „Admin-Bereich bestätigen“.

1. Öffne die Authenticator-App auf deinem Handy.
2. Trage den sechsstelligen Code bei **Code aus der App** ein.
3. Klicke auf **Bestätigen**. Du landest auf der Seite, die du öffnen wolltest.

Die Bestätigung gilt für die eingestellte Zeit (Vorgabe 30 Minuten) und verlängert sich, solange du im Admin-Bereich arbeitest.

**Handy nicht zur Hand:** Klicke auf **Wiederherstellungscode verwenden** und trage einen deiner Wiederherstellungscodes ein. Jeder gilt einmal.

**Fehlermeldungen:**

- „Der Code stimmt nicht oder ist abgelaufen.“ – Warte auf den nächsten Code und prüfe die Uhrzeit des Handys.
- „Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen.“ – Nach fünf falschen Codes ist die Abfrage für 15 Minuten gesperrt.

**Handy und Wiederherstellungscodes verloren:** Bitte einen anderen Admin, in der Benutzerliste **2FA zurücksetzen** zu wählen. Gibt es niemanden, hilft die Kommandozeile auf dem Server (siehe [Fehlersuche](fehlersuche.md)).

Ist die Zwei-Faktor-Anmeldung für dich Pflicht, aber noch nicht eingerichtet, leitet die App dich stattdessen ins Profil zur Karte „Zwei-Faktor-Anmeldung“.
