---
titel: SCORM-Pakete
rolle: lehrkraefte
routen: []
stand: 2026-12-15
oeffentlich: true
braucht: scorm_enabled
---

SCORM ist das übliche Format für Lernmodule aus Autorenwerkzeugen wie Storyline, iSpring, Captivate oder Lumi. HTMLShare spielt solche Pakete ab, zeigt ein Inhaltsverzeichnis mit allen Lerneinheiten und kann Fortschritt und Ergebnisse speichern. Unterstützt werden SCORM 1.2 und SCORM 2004.

Siehst du den Knopf **SCORM-Paket** nicht, ist die Funktion an eurer Instanz ausgeschaltet oder steht nur im Expertenmodus – siehe [Standard- und Expertenmodus](modus.md).

## Wie lade ich ein SCORM-Paket hoch?

1. Exportier das Lernmodul in deinem Autorenwerkzeug als SCORM-Paket. Du bekommst eine ZIP-Datei; sie enthält die Datei `imsmanifest.xml`.
2. Klick im Dashboard auf **SCORM-Paket** (auf schmaleren Bildschirmen nur das Symbol mit dem Doktorhut) und wähl die ZIP-Datei.
3. Warte, bis die Kachel erscheint.

![Dashboard mit dem Knopf „SCORM-Paket“ neben „Hochladen“ und einer Kachel mit dem Etikett „SCORM · 4“](../bilder/lehrkraefte/scorm-1.png)

Du kannst die ZIP-Datei auch einfach in die Ablage ziehen: Ein SCORM-Paket wird automatisch erkannt. Die Ablage nennt auch die Größengrenze für SCORM-Pakete; sie ist meist höher als für normale Dateien.

Die Kachel trägt das Etikett **SCORM**, bei mehreren Lerneinheiten mit deren Zahl.

## Wie gebe ich das Paket frei?

Genau wie jede andere Seite: Link kopieren, QR-Code zeigen, Passwort und Ablauf einstellen. Siehe [Freigaben](freigaben.md).

## Was sehen die Schüler:innen?

Statt der nackten Seite öffnet sich eine Abspielseite mit einer Leiste oben:

- **Inhaltsverzeichnis** links mit allen Lerneinheiten, ein- und ausblendbar,
- **Zurück** und **Weiter** zum Wechseln zwischen den Einheiten,
- eine Fortschrittsanzeige,
- der Knopf **Code**, wenn das Speichern eingeschaltet ist.

![Abspielseite eines SCORM-Pakets aus Sicht der Schüler:innen: Leiste mit Titel, Fortschritt, Knopf „Code“ sowie „Zurück“ und „Weiter“, links das Inhaltsverzeichnis](../bilder/lehrkraefte/scorm-2.png)

## Wie merkt sich das Paket den Fortschritt?

Damit der Fortschritt auf dem Server liegt und Schüler:innen auf einem anderen Gerät weitermachen können, schaltest du an der Freigabe **Eingaben der Schüler:innen speichern** ein:

1. ⋮ → **Eigenschaften** → Reiter **Freigaben** → Stift an der Freigabe.
2. Unter **Eingaben der Schüler:innen speichern** die Stufe **Weitermachen** oder **Weitermachen und Einsammeln** wählen.
3. **Speichern**.

Sobald ein Kind in einer Lerneinheit etwas macht, bekommt es über den Knopf **Code** seinen Code. Damit macht es auf einem anderen Gerät weiter. Alles Weitere zu Stufen und Codes steht unter [Eingaben speichern](eingaben-speichern.md).

## Wie sehe ich Fortschritt und Ergebnisse?

Bei der Stufe **Weitermachen und Einsammeln** öffnest du im Reiter **Freigaben** den Link **Ergebnisse**. Für SCORM-Pakete zeigt die Tabelle je Code:

| Spalte | Bedeutung |
| --- | --- |
| **Fortschritt** | abgeschlossene Einheiten von allen, zum Beispiel „3 / 4“; ein grüner Haken heißt: alle abgeschlossen |
| **Punkte** | Ergebnis in Prozent, wenn das Paket Punkte meldet |
| **Zeit** | Bearbeitungszeit |
| **Version** | mit welcher Version des Pakets gearbeitet wurde |

**Details** klappt je Code auf: Status, Punkte und Zeit je Einheit („offen“, „begonnen“, „abgeschlossen“, „bestanden“, „nicht bestanden“) und – wenn das Paket sie meldet – die einzelnen Antworten mit Frage, Antwort und Ergebnis.

Zum Herunterladen gibt es **Export CSV (Einheiten)**, **Export CSV (Antworten)** und **Export JSON**.

> **Hinweis:** Was hier ankommt, hängt vom Paket ab. Meldet das Autorenwerkzeug keine Punkte oder Antworten, bleiben die Spalten leer.

## Was sind Partner-Apps?

Manche Werkzeuge, zum Beispiel Scormit, können SCORM-Pakete direkt in dein Konto senden, wenn die Administration das eingerichtet hat. Solche Seiten kommen als nicht öffentliche Seiten an und tragen auf der Kachel ein Etikett „aus …“ mit dem Namen der App. Die Freigabe stellst du selbst ein.

Deine Verbindungen stehen auf der Seite **KI & Verbindungen** in der Karte **Verbundene Partner-Apps**. Die Administration bestätigt jede Verbindung; **Trennen** kannst du sie selbst. Seiten, die schon angekommen sind, bleiben bei dir.

## Gut zu wissen

- Ein SCORM-Paket zählt wie jede Seite zu deinem Speicherkontingent. Große Pakete füllen es schnell – siehe [Profil](profil.md).
- **Links reparieren** fasst die Dateien von SCORM-Paketen nicht an.
- Auf dem Server wird der Fortschritt nur gespeichert, wenn die Freigabe öffentlich ist und eine Speicher-Stufe gewählt wurde.
