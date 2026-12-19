---
titel: Hochladen
rolle: lehrkraefte
routen: []
stand: 2026-12-19
oeffentlich: true
---

Jede hochgeladene Datei wird eine eigene Seite mit eigener Kachel und eigenem Link. Du kannst eine Datei hochladen, HTML-Code direkt einfügen oder ein ZIP mit mehreren Dateien verwenden. Eine vorhandene Seite aktualisierst du über eine neue Version – der Link bleibt dabei gleich.

Den Eintrag **Paket / ZIP importieren** und den Knopf **SCORM-Paket** siehst du nur, wenn die Funktion an eurer Instanz eingeschaltet ist und du im Expertenmodus bist – siehe [Standard- und Expertenmodus](modus.md).

## Welche Dateien gehen?

| Datei | Ergebnis |
| --- | --- |
| `.html`, `.htm` | eine Seite |
| `.pdf`, Bilder | eine Seite, die die Datei anzeigt |
| `.zip` mit `index.html` auf der obersten Ebene | eine Seite mit allen Dateien aus dem ZIP (Bilder, CSS, weitere HTML-Dateien) |
| SCORM-Paket (ZIP mit `imsmanifest.xml`) | ein Lernmodul, siehe [SCORM-Pakete](scorm.md) |
| `.mp4` | ein Video zum Einbauen in deine Seiten, siehe [Videos](videos.md). Nur, wenn es an eurer Instanz eingeschaltet ist. |
| `.mov`, `.m4v` | ein Video, das HTMLShare erst in eine `.mp4` umwandelt, siehe [Videos](videos.md). Nur, wenn an eurer Instanz die Umwandlung an ist. |

Wie groß eine Datei höchstens sein darf, legt die Administration fest. Der Dialog zum Code-Einfügen zeigt die Grenze unten rechts an.

## Wie lade ich eine Datei hoch?

1. Wenn die Seite in einem bestimmten Ordner landen soll, wähl links zuerst den Ordner, zum Beispiel „Erdkunde 7b“.
2. Klick auf **Hochladen** und wähl die Datei aus. Oder zieh die Datei auf die Fläche **Datei hier ablegen**.
3. Warte, bis „Datei wird hochgeladen…“ verschwindet. Die neue Kachel erscheint in der Liste.

Pro Vorgang wird eine Datei hochgeladen. Der Titel ist zunächst der Dateiname ohne Endung; du änderst ihn unter ⋮ → **Eigenschaften**. Die Seite bekommt sofort eine öffentliche Freigabe, also einen Link, den jede:r mit Kenntnis des Links öffnen kann. Soll das anders sein, stell es unter [Freigaben](freigaben.md) um.

![Aufgeklapptes Menü neben „Hochladen“ mit den Einträgen „Datei hochladen“, „HTML-Code einfügen“ und „Paket / ZIP importieren“](../bilder/lehrkraefte/hochladen-1.png)

> **Tipp:** Auf dem Handy oder Tablet gibt es unten rechts einen runden Knopf zum Hochladen.

## Wie füge ich HTML-Code direkt ein?

Praktisch, wenn dir eine KI den Code im Chat ausgibt und du keine Datei speichern willst.

1. Kopier den HTML-Code in die Zwischenablage.
2. Drück im Dashboard **Strg+V**. Oder klick auf den Pfeil neben **Hochladen** → **HTML-Code einfügen**.
3. Es öffnet sich **HTML-Code veröffentlichen**. Trag einen **Titel** ein (bleibt das Feld leer, wird er aus dem `<title>` der Seite übernommen) und wähl einen **Ordner**.
4. Lass das Häkchen **Öffentlich** gesetzt, wenn die Seite gleich per Link erreichbar sein soll.
5. Im Reiter **Vorschau** prüfst du, ob die Seite richtig aussieht.
6. Klick auf **Veröffentlichen**.

![Dialog „HTML-Code veröffentlichen“ mit Titel, Ordner, Häkchen „Öffentlich“, den Reitern „Code“ und „Vorschau“ und eingefügtem HTML-Code](../bilder/lehrkraefte/hochladen-2.png)

Ist der Code nur ein Ausschnitt ohne HTML-Grundgerüst, erscheint das Häkchen **Fragment erkannt — in HTML-Grundgerüst einbetten (UTF-8, viewport)**. Lass es gesetzt, dann werden Umlaute richtig angezeigt und die Seite passt sich an Handys an.

> **Hinweis:** Eingefügter Code ist immer eine einzelne Datei. Bilder oder CSS-Dateien, auf die der Code verweist, fehlen dann. Dafür ein ZIP hochladen.

## Wie lade ich ein ZIP mit mehreren Dateien hoch?

Braucht deine Seite Bilder, CSS oder weitere HTML-Dateien, pack alles in ein ZIP. Wichtig: Die Datei `index.html` muss auf der obersten Ebene des ZIP liegen, nicht in einem Unterordner. Dann lädst du das ZIP hoch wie jede andere Datei.

Sieht die Seite nach dem Hochladen „kaputt“ aus (keine Farben, keine Bilder), fehlen meist Dateien oder die Pfade stimmen nicht. Der [Datenschutz-Check](ki.md) meldet fehlende Dateien direkt nach dem Hochladen.

Ein ZIP mit ganzer Ordnerstruktur, aus dem viele einzelne Seiten werden sollen, ist etwas anderes – siehe [Export und Import](export-import.md).

## Wie aktualisiere ich eine Seite, ohne den Link zu ändern?

Lade nie eine korrigierte Fassung als neue Seite hoch, wenn der Link schon verteilt ist. Nimm stattdessen eine neue Version:

1. Öffne an der Kachel das ⋮-Menü → **Neue Version hochladen** und wähl die Datei.
2. Es erscheint der Dialog **Neue Version hochladen** mit Seite, aktueller Version und neuer Datei. Prüf, ob es die richtige Seite ist.
3. Klick auf **Neue Version anlegen**.

Link, Passwort, Tags, Ordner und Statistik bleiben unverändert. Die bisherige Fassung bleibt unter [Versionen](versionen.md) erhalten.

Weitere Wege zum selben Ziel:

- Zieh die neue Datei direkt auf die Kachel der Seite. Die Kachel bekommt einen grünen Rahmen, danach erscheint derselbe Bestätigungsdialog.
- ⋮-Menü → **Neue Version aus Code**: fügt eingefügten HTML-Code als neue Version an.
- Im Dialog **Versionen** gibt es unten ebenfalls **Neue Version hochladen**.

## Was passiert nach dem Hochladen?

- **Vorschaubild:** Die Kachel zeigt nach einigen Sekunden ein Bild der Seite, solange steht dort „Vorschau wird erstellt …“. Mit dem Bild-Knopf neben der Sortierung blendest du alle Kachelbilder aus oder ein. Ein eigenes **Titelbild** setzt du unter ⋮ → **Eigenschaften** → **Allgemein**. Die Vorschau siehst nur du.
- **Datenschutz-Check:** Lädt die Seite Inhalte von fremden Servern oder enthält sie vermutlich Material für Lehrkräfte, erscheint unten rechts ein Hinweis mit **Details**. Hochgeladen ist die Seite trotzdem. Hält der Check sie für Material für Lehrkräfte, gibt HTMLShare sie zunächst nicht öffentlich frei; das änderst du unter **Eigenschaften** → **Freigaben**. Mehr unter [KI](ki.md).

## Wie lösche ich eine Seite?

⋮-Menü → **In Papierkorb**. Die Seite liegt dann im **Papierkorb** in der linken Leiste und wird nach einer Frist (standardmäßig 30 Tage) endgültig gelöscht. Bis dahin holst du sie dort mit dem grünen Pfeil-Knopf (**Wiederherstellen**) zurück.
