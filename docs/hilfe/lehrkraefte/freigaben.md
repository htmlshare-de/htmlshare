---
titel: Freigaben
rolle: lehrkraefte
routen: ["/freigaben", "/dashboard"]
stand: 2026-11-27
oeffentlich: true
---

Eine Freigabe ist ein Link auf eine Seite oder einen Ordner. Du legst je Freigabe fest, ob sie öffentlich ist, ob sie ein Passwort braucht und wann sie abläuft. Eine Seite kann mehrere Freigaben haben, zum Beispiel eine pro Klasse. So kannst du den Link der 7b abschalten, ohne dass die 7a etwas merkt.

Das Feld für eine eigene Adresse, die Auswahl **Eingaben der Schüler:innen speichern** und der Menüpunkt **Statistik** erscheinen in der Voreinstellung erst im Expertenmodus. Siehst du etwas nicht, ist die Funktion an eurer Instanz ausgeschaltet oder steht nur im Expertenmodus – siehe [Standard- und Expertenmodus](modus.md).

## Wie gebe ich eine Seite frei?

Eine hochgeladene Seite hat bereits eine öffentliche Freigabe. Du musst also nur den Link weitergeben:

1. Öffne an der Kachel das ⋮-Menü.
2. **Link kopieren** legt den Link in die Zwischenablage. **QR-Code** zeigt ihn groß zum Abscannen.

Steht im Menü stattdessen **Privat – erst freigeben …**, hat die Seite keine öffentliche Freigabe. Die Kachel trägt dann das Etikett „privat“. Ein Klick auf den Eintrag führt dich direkt zu den Freigaben.

## Wie stelle ich Passwort und Ablauf ein?

1. ⋮-Menü der Kachel → **Eigenschaften** → Reiter **Freigaben**.
2. Klick an der Freigabe auf den Stift (**Bearbeiten**).
3. Stell ein, was du brauchst:
   - **Name der Freigabe:** nur für dich, etwa „Klasse 7b“.
   - **Öffentlich — jeder mit dem Link kann öffnen (ohne Login):** Ist der Schalter aus, ist die Freigabe privat. Dann siehst nur du die Seite, wenn du angemeldet bist; alle anderen bekommen „Seite nicht gefunden“.
   - **Passwort:** Wer den Link öffnet, muss es eingeben. Um es wieder zu entfernen, **Passwort entfernen** anhaken.
   - **Ablauf:** Datum und Uhrzeit, ab wann der Link nicht mehr funktioniert – oder **unbegrenzt (läuft nie ab)**.
4. Klick im blauen Kasten auf **Speichern**.

![Dialog „Eigenschaften“ im Reiter „Freigaben“ mit zwei Freigaben („Klasse 7a“ öffentlich, „Klasse 7b“ mit Schlüssel-Symbol) und den Knöpfen Bearbeiten, Link kopieren, QR-Code und Löschen](../bilder/lehrkraefte/freigaben-1.png)

Neue Freigaben sind standardmäßig 365 Tage aktiv. Nach dem Ablauf sehen Schüler:innen eine neutrale Seite „Nicht mehr verfügbar“.

> **Hinweis:** Das Passwort wird nicht im Klartext gespeichert. Du kannst es später nicht nachschlagen, nur neu setzen.

## Wie lege ich mehrere Freigaben für eine Seite an?

1. ⋮-Menü → **Eigenschaften** → Reiter **Freigaben**.
2. Klick auf **Neue Freigabe**.
3. Gib einen Namen ein, zum Beispiel „Klasse 7a“, und stell Passwort und Ablauf ein.
4. **Speichern**. Wiederhol das für jede weitere Lerngruppe.

Jede Freigabe hat ihren eigenen Link und QR-Code. Die Knöpfe rechts an jeder Zeile gelten für genau diese Freigabe: **Bearbeiten**, **Link kopieren**, **QR-Code**, **Löschen**. Oben steht, wie viele Freigaben du schon angelegt hast und wie viele möglich sind. Auf der Kachel steht ab der zweiten Freigabe „2 Links“.

Die Einträge **Link kopieren** und **QR-Code** im ⋮-Menü der Kachel beziehen sich auf die Hauptfreigabe der Seite. Für die Links der anderen Freigaben nimm die Knöpfe im Reiter **Freigaben**.

## Wie vergebe ich eine eigene Adresse?

Normalerweise endet der Link auf eine zufällige Zeichenfolge. Für einen Link, den man sich merken oder abtippen kann:

1. Freigabe bearbeiten (Stift).
2. Im Feld **Custom-Slug (URL-Pfad, optional)** die gewünschte Endung eintragen, zum Beispiel `hauptstaedte-7b`.
3. **Speichern**.

Erlaubt sind Buchstaben ohne Umlaute, Ziffern, Bindestrich und Unterstrich; mindestens zwei Zeichen. Die Adresse muss an eurer Instanz noch frei sein. Lässt du das Feld leer, bleibt die zufällige Adresse.

Der ursprüngliche Link mit der zufälligen Endung funktioniert daneben weiter; schon verteilte QR-Codes bleiben also gültig.

> **Achtung:** Ersetzt du später eine eigene Adresse durch eine andere oder löschst sie, funktioniert die bisherige eigene Adresse nicht mehr.

## Wie zeige ich einen QR-Code?

⋮-Menü → **QR-Code**. Der Code erscheint groß, darunter steht der Link mit **Kopieren**. **In neuem Tab** öffnet das Bild einzeln – von dort kannst du es speichern oder drucken. **Zurück** schließt die Anzeige.

## Wie bette ich eine Seite ein?

Du kannst eine öffentliche Seite in Moodle, IServ oder ein anderes System einbauen, das HTML erlaubt:

1. ⋮-Menü → **Einbetten**.
2. Klick auf **Snippet kopieren**.
3. Füg das Iframe-Snippet im Zielsystem ein.

Darunter steht der **Direkte Link**, falls das Zielsystem nur eine Adresse erwartet.

## Wie gebe ich einen ganzen Ordner frei?

1. ⋮-Menü des Ordners → **Eigenschaften & Freigabe** → Reiter **Freigaben**.
2. **Neue Freigabe** anlegen, wie bei einer Seite.
3. Danach bietet das ⋮-Menü des Ordners **Link kopieren** und **QR-Code**.

Schüler:innen sehen eine Übersicht mit den Seiten und Unterordnern des Ordners. Ein freigegebener Ordner trägt in der linken Leiste ein kleines Teilen-Symbol.

## Wo sehe ich alle meine Freigaben?

Klick in der linken Leiste des Dashboards auf die Karte **Freigaben**. Die Seite listet alle Freigaben von Seiten und Ordnern mit **Element**, **Freigabe-Name**, **URL** und **Ablauf**.

![Seite „Freigaben“ mit Tabelle aller Freigaben, farbigen Ablauf-Etiketten und dem Knopf „+1 Jahr“ in jeder Zeile](../bilder/lehrkraefte/freigaben-2.png)

- Die Farbe des Etiketts in der Spalte **Ablauf** zeigt, wie dringend es ist: grün (noch lange), gelb (in höchstens 14 Tagen), rot (abgelaufen), grau (unbegrenzt).
- **+1 Jahr** verschiebt den Ablauf um ein Jahr. War die Freigabe schon abgelaufen, zählt das Jahr ab heute.
- Ein Klick auf die Zeile öffnet einen Dialog, in dem du **Name der Freigabe**, **Öffentlich** und **Ablauf** änderst oder die **Freigabe löschen** kannst. Passwort und eigene Adresse änderst du im Dashboard unter **Eigenschaften** → **Freigaben**.

Die Karte **Freigaben** im Dashboard zeigt außerdem direkt die Freigaben, die in den nächsten 14 Tagen ablaufen.

## Wie werde ich an ablaufende Links erinnert?

Ist die Erinnerung an eurer Instanz eingeschaltet, bekommst du einige Tage vor dem Ablauf morgens eine E-Mail mit allen öffentlichen Freigaben, die bald ablaufen. Der Link in der Mail führt zur Seite **Freigaben** und hebt die betroffene Zeile hervor; dort verlängerst du mit **+1 Jahr**.

Die Mail schaltest du im [Profil](profil.md) unter **Benachrichtigungen** ab.

## Was passiert, wenn ich eine Freigabe lösche?

Der Link funktioniert sofort nicht mehr, auch gedruckte QR-Codes nicht. Die Seite selbst bleibt erhalten. Willst du den Zugang nur vorübergehend sperren, stell die Freigabe besser auf privat (Schalter **Öffentlich** aus) – dann bleibt der Link derselbe, wenn du sie wieder öffnest.

## Kann ich sehen, wie oft eine Seite geöffnet wurde?

Auf jeder Kachel steht neben dem Auge die Zahl der Aufrufe. Im Expertenmodus zeigt ⋮ → **Statistik** den Verlauf über 7, 30 oder 90 Tage oder ein Jahr. Gezählt werden Aufrufe, keine Personen – du siehst nicht, wer die Seite geöffnet hat.

## Wenn eine Freigabe gesperrt wurde

Die Administration kann eine einzelne Freigabe sperren, zum Beispiel nach einer Meldung. Du erkennst das am roten Etikett „von der Administration gesperrt“ mit dem Grund, und du bekommst eine Mail. Das Etikett steht in der Freigaben-Verwaltung der Seite und in der Übersicht **Freigaben**; dort steht die gesperrte Freigabe ganz oben, und der Link aus der Mail führt direkt zu ihr.

![Seite „Freigaben“: Die Freigabe „Dauerlink“ steht oben mit dem hervorgehobenen roten Etikett „von der Administration gesperrt“ und dem Grund; in der Spalte „Ablauf“ steht „Adresse zeigt eine Hinweisseite“](../bilder/lehrkraefte/freigaben-3.png)

- Die Adresse zeigt so lange eine Hinweisseite.
- Du kannst die Freigabe löschen, aber nicht ändern. Ein Klick auf die Zeile zeigt dir Grund und Datum der Sperre.
- Solange die Sperre gilt, erinnert dich die App nicht an den Ablauf dieser Freigabe: Verlängern geht erst wieder, wenn die Sperre aufgehoben ist.
- Für dieselbe Seite lässt sich keine neue Freigabe anlegen, bis die Sperre aufgehoben ist.
- Hebt die Administration die Sperre auf, gilt dieselbe Adresse wieder.

Deine anderen Seiten und Freigaben sind davon nicht betroffen.
