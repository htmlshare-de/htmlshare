---
titel: Versionen
rolle: lehrkraefte
routen: []
stand: 2026-12-03
oeffentlich: true
---

Jedes Mal, wenn du eine Seite aktualisierst, entsteht eine neue Version. Die älteren Fassungen bleiben erhalten. So kannst du jederzeit zurück, wenn eine Änderung daneben ging, und der Link deiner Schüler:innen bleibt immer derselbe.

Eine Ausnahme sind [Videos](videos.md): Von einem Video bleibt nur die aktuelle Version erhalten.

## Wann entsteht eine neue Version?

- wenn du eine neue Datei hochlädst (⋮ → **Neue Version hochladen** oder Datei auf die Kachel ziehen),
- wenn du Code einfügst (⋮ → **Neue Version aus Code**),
- wenn du eine ältere Version wiederherstellst,
- wenn du **Links reparieren** nutzt (siehe [Export und Import](export-import.md)),
- wenn ein verbundener KI-Assistent oder ein Werkzeug mit API-Token die Seite ändert (siehe [KI](ki.md)).

Wie du eine neue Version hochlädst, steht unter [Hochladen](hochladen.md).

## Wie sehe ich die Versionen einer Seite?

Öffne an der Kachel ⋮ → **Versionen**.

![Dialog „Versionen“ mit Tabelle: Version, Quelle, Größe, Datum, Notiz, Check; die aktive Version ist grün markiert, ältere haben den Knopf „Wiederherstellen“](../bilder/lehrkraefte/versionen-1.png)

Die Tabelle zeigt je Version:

| Spalte | Bedeutung |
| --- | --- |
| **Version** | laufende Nummer (v1, v2, …) |
| **Quelle** | wie die Version entstanden ist, zum Beispiel durch Hochladen |
| **Größe** | Speicherbedarf dieser Fassung |
| **Datum** | wann sie angelegt wurde |
| **Notiz** | Anmerkung, falls eine mitgegeben wurde |
| **Check** | Ergebnis des Datenschutz-Checks (nur, wenn er eingeschaltet ist); ein Klick öffnet den Bericht |

Die Version, die deine Schüler:innen gerade sehen, ist grün hinterlegt und trägt das Etikett **aktiv**.

## Wie hole ich eine ältere Version zurück?

1. ⋮ → **Versionen**.
2. Klick in der Zeile der gewünschten Fassung auf **Wiederherstellen** und bestätige die Rückfrage.

Die alte Fassung wird dabei als neue, aktive Version angelegt. Es geht also nichts verloren: Auch die Fassung, die du gerade ersetzt hast, bleibt in der Liste. Der Link ändert sich nicht.

## Wie viele Versionen werden aufbewahrt?

Unten im Dialog steht die Grenze: „Max. … Versionen werden behalten.“ Ist sie erreicht, wird beim nächsten Hochladen die älteste Version entfernt, die nicht aktiv ist. Die Zahl legt die Administration fest.

## Zählen ältere Versionen zu meinem Speicherplatz?

Nein. Zu deinem Speicherkontingent zählt nur die aktive Version jeder Seite. Ältere Versionen belegen aber Platz auf dem Server.

## Wie räume ich ältere Versionen auf?

Wenn sich viele alte Fassungen angesammelt haben, löschst du sie auf einmal:

1. Öffne das [Profil](profil.md).
2. Bei **Speicherkontingent** steht die Zeile „Ältere Versionen: …“. Klick darunter auf **Aufräumen …**.
3. Entscheide, ob **Je Seite die letzte Vorversion behalten** angehakt bleibt. Mit Häkchen kannst du bei jeder Seite noch einen Schritt zurück.
4. Der graue Kasten zeigt, wie viele Versionen gelöscht werden und wie viel Platz das spart.
5. Klick auf **Endgültig löschen**.

Die aktive Version jeder Seite bleibt immer erhalten, Seiten im Papierkorb bleiben unberührt. Die Zeile und der Knopf erscheinen nur, wenn es ältere Versionen oder gespeicherte Eingaben gibt.

> **Achtung:** Das Löschen ist endgültig. Willst du die alten Fassungen vorher sichern, leg eine [Sicherung](sicherung.md) mit dem Häkchen **Ältere Versionen** an.

## Kann ich beim Aufräumen auch Eingaben der Schüler:innen löschen?

Ja. Gibt es zu deinen Seiten gespeicherte Eingaben, zeigt der Dialog den Schalter **Gespeicherte Eingaben der Schüler:innen mit löschen**. Er ist beim Öffnen immer aus. Schaltest du ihn ein, nennt der graue Kasten zusätzlich, wie viele Eingaben in wie vielen Seiten gelöscht werden.

Gelöscht werden Zwischenstände und Abgaben; die Codes der Schüler:innen gelten danach nicht mehr. Die Freigaben und ihre Links bleiben, wie sie sind. Mehr zu den Eingaben steht unter [Eingaben speichern](eingaben-speichern.md).

> **Achtung:** Auch das ist endgültig. Brauchst du die Abgaben noch, exportiere sie vorher auf der Seite **Ergebnisse**.

## Kann ich beim Aufräumen etwas ausnehmen?

Ja, über **Ausnahmen** im Dialog. Ohne Angaben wird alles gelöscht. Die Ausnahmen gelten für ältere Versionen und für Eingaben gemeinsam:

- **Nur löschen, was älter ist als …**: Wähl einen Tag. Gelöscht wird nur, was davor liegt. Bei Versionen zählt das Hochladedatum, bei Eingaben die letzte Änderung. So bleibt zum Beispiel das laufende Halbjahr erhalten.
- **Diese Seiten ausnehmen**: Such die Seite über das Feld und klick sie an. Sie erscheint darunter als Marke und behält ihre älteren Versionen und ihre Eingaben. Das Kreuz an der Marke nimmt die Ausnahme zurück.

Der graue Kasten rechnet nach jeder Änderung neu.
