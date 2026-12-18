---
titel: Als PDF speichern
rolle: lehrkraefte
routen: []
stand: 2026-12-08
---

Auf vielen Schul-iPads ist Drucken gesperrt. Damit fehlt auch der Weg „Drucken → Als PDF speichern“, mit dem Schüler:innen ihr ausgefülltes Arbeitsblatt sonst sichern. HTMLShare kann stattdessen selbst eine PDF bauen – mit allem, was die Schüler:innen eingetragen haben.

Die PDF entsteht **im Gerät des Kindes**. Es geht nichts an den Server, und es wird nichts gespeichert.

## Einschalten

Der Knopf ist für jede Seite einzeln einzuschalten und von sich aus aus.

1. Auf der Kachel **⋮ → Eigenschaften** öffnen.
2. Im Reiter **Allgemein** ganz unten **PDF-Knopf für Schüler:innen** anschalten.
3. **Speichern**.

Auf der Kachel steht danach das Zeichen **PDF**. Gilt für alle Links dieser Seite, auch wenn sie in einer Ordner-Freigabe liegt.

## Was die Klasse sieht

Unten rechts auf der Seite erscheint ein kleiner Knopf **PDF**. Antippen, kurz warten („Blatt 1 von 2 …“), dann stehen zwei Möglichkeiten bereit:

- **Teilen / in App öffnen** – das Teilen-Blatt des Geräts. Darüber geht die PDF direkt in GoodNotes, in die Dateien-App oder in eine Mail.
- **Herunterladen** – die Datei landet in den Downloads.

Ist auch [Eingaben speichern](eingaben-speichern.md) eingeschaltet, sitzt der PDF-Knopf über der Marke „Gespeichert“.

## Wie gut das Blatt aussieht

Ohne weiteres Zutun kommt auf das Blatt, was auf dem Schirm steht – bei einem einfachen Arbeitsblatt genau richtig. Lange Seiten werden auf mehrere A4-Blätter verteilt (höchstens 30).

Weniger gut wird es bei Seiten, die am Bildschirm gedacht sind: dunkler Hintergrund, Reiter oder Akkordeons (zu sieht man nur die offene Klappe), ein Quiz, das immer nur die aktuelle Frage zeigt. Dafür kann die Seite eine eigene **Druckfassung** mitbringen; der [KI-Prompt](ki.md) enthält die Regeln dafür, du kannst also einfach „bitte mit Druckfassung“ dazusagen.

> **Wichtig:** Druck-CSS (`@media print`) allein reicht nicht – die PDF entsteht aus den Bildschirm-Stilen. Die Druckfassung muss ein eigenes Element sein.

Prüfen kannst du das Blatt selbst: Seite in der Vorschau öffnen, den PDF-Knopf antippen. Du brauchst dafür keine Freigabe zu öffnen.

## Grenzen

- Die PDF ist ein Bild der Seite. Im PDF kann man nicht nach Text suchen oder markieren – fürs Abheften und für Heft-Apps ist das kein Problem.
- Bilder von fremden Servern, Zeichenflächen (Canvas, WebGL) und eingebettete Fremdseiten (`<iframe>`) können fehlen.
- Auf alten iPads dauert eine lange Seite einige Sekunden.
- Passwortfelder erscheinen auf dem Blatt so verdeckt, wie der Browser sie zeigt.
- SCORM-Pakete haben den Knopf nicht.
