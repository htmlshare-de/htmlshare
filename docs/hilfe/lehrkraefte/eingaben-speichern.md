---
titel: Eingaben speichern
rolle: lehrkraefte
routen: ["/ergebnisse/{share_id}"]
stand: 2026-11-11
oeffentlich: true
braucht: responses_enabled
---

Normalerweise bleibt alles, was Schüler:innen in eine Seite eintippen, nur auf ihrem Gerät. Mit „Eingaben speichern“ liegen die Eingaben auf dem Server: Jedes Kind bekommt einen Code und macht damit auf einem anderen Gerät oder in der nächsten Stunde weiter. Auf Wunsch siehst du die Eingaben und lädst sie als Tabelle herunter. Niemand meldet sich an, und es werden keine Namen gespeichert.

Die Funktion ist als **Beta** gekennzeichnet und kann sich noch ändern. Siehst du die Auswahl in der Freigabe nicht, ist die Funktion an eurer Instanz ausgeschaltet oder steht nur im Expertenmodus – siehe [Standard- und Expertenmodus](modus.md).

## Welche Stufen gibt es?

| Stufe | Was passiert |
| --- | --- |
| **Aus** | Eingaben bleiben nur auf dem Gerät. |
| **Weitermachen** | Eingaben werden gespeichert. Du siehst sie nicht, nur die Anzahl der gespeicherten Stände. |
| **Weitermachen und Einsammeln** | Wie „Weitermachen“, zusätzlich siehst du je Code, was eingegeben wurde. Die Seite zeigt den Schüler:innen an, dass du mitlesen kannst. |

Die Stufe gilt je Freigabe. Du kannst also für die 7a einsammeln und für die 7b nur „Weitermachen“ anbieten.

## Wie schalte ich das Speichern ein?

1. Öffne an der Kachel ⋮ → **Eigenschaften** → Reiter **Freigaben**.
2. Klick an der Freigabe auf den Stift – oder leg mit **Neue Freigabe** eine eigene an, zum Beispiel je Klasse eine.
3. Wähl unter **Eingaben der Schüler:innen speichern** die Stufe.
4. Klick im blauen Kasten auf **Speichern**.

![Freigabe-Editor mit der Auswahl „Eingaben der Schüler:innen speichern“ (Beta) unter dem Ablaufdatum, gewählt ist „Weitermachen und Einsammeln“](../bilder/lehrkraefte/eingaben-speichern-1.png)

Link und QR-Code der Freigabe bleiben gleich. Das Speichern geht nur bei öffentlichen Freigaben, mit oder ohne Passwort.

> **Vorher entscheiden:** Auf „Einsammeln“ lässt sich nur umstellen, solange noch keine Stände gespeichert sind. Was unter „Weitermachen“ eingegeben wurde, bleibt für dich unsichtbar – das wurde den Kindern so zugesagt.

## Was sehen die Schüler:innen?

1. Das Kind öffnet den Link wie immer und fängt an zu arbeiten.
2. Nach der ersten Eingabe erscheint unten rechts eine kleine Marke mit seinem Code, zum Beispiel `K7MQ-4XTP`. Lass die Klasse den Code ins Heft schreiben.
3. Auf demselben Gerät geht es beim nächsten Öffnen von selbst weiter.
4. Auf einem anderen Gerät: Marke antippen, Code eingeben, **Übernehmen**. Oder vorher **Persönlichen Link kopieren** und sich selbst schicken.

Die Marke zeigt auch, ob gespeichert ist („Gespeichert“, „Keine Verbindung – wird später gespeichert“ …). Bei „Einsammeln“ steht dort „Deine Lehrerin oder dein Lehrer kann deine Eingaben sehen.“ Mehr dazu unter [Was Schüler:innen sehen](schueleransicht.md).

## Welche Seiten funktionieren damit?

| Deine Seite enthält | Was du tun musst |
| --- | --- |
| Formularfelder (Textfelder, Auswahllisten, Kästchen) | Nichts. Sie werden von selbst gesichert. |
| Knöpfe zum Anklicken (Quiz, Zuordnen per Klick) | Nichts. Die gedrückten Knöpfe werden mitgeschrieben und beim nächsten Öffnen in derselben Reihenfolge wieder gedrückt. |
| Ziehen, Zeichnen, Zeitmessung | Die Seite muss ihren Stand selbst übergeben. Der [KI-Prompt](ki.md) erklärt einer KI, wie das geht. |
| Mehrere HTML-Dateien in einem ZIP | Funktioniert. Der Code gilt für alle Dateien. |

> **Tipp:** Probier jede Seite einmal aus: Link öffnen, ein paar Aufgaben lösen, Seite neu laden. Steht alles wieder da, passt es.

## Wie sehe ich die Ergebnisse?

Nur bei der Stufe „Weitermachen und Einsammeln“:

1. ⋮ → **Eigenschaften** → Reiter **Freigaben**.
2. Klick an der Freigabe auf den Link **Ergebnisse**.

![Seite „Ergebnisse“ mit Tabelle: Code, Zuletzt geändert, Abgegeben, Punkte, Version und den Knöpfen „Ansehen“ und Löschen; darüber Aktualisieren, Export CSV, Export JSON und „Alle löschen“](../bilder/lehrkraefte/eingaben-speichern-2.png)

Die Seite **Ergebnisse** zeigt eine Zeile je Code:

- **Zuletzt geändert:** wann das Kind zuletzt gearbeitet hat.
- **Abgegeben** und **Punkte:** erscheinen nur, wenn die Seite das meldet.
- **Version:** mit welcher Version der Seite gespeichert wurde. Ein Warndreieck heißt: Der Stand stammt von einer älteren Version als der aktiven.
- **Ansehen:** öffnet die Seite so, wie das Kind sie ausgefüllt hat, nur lesend.

Mit **Aktualisieren** lädst du die Liste neu, etwa während die Klasse arbeitet. Bei SCORM-Paketen sieht die Tabelle etwas anders aus – siehe [SCORM-Pakete](scorm.md).

## Wie ordne ich einen Code einem Kind zu?

Gar nicht automatisch – es gibt keine Namen. Lass dir die Codes nennen oder führ selbst eine Liste. Das ist Absicht: So liegen auf dem Server keine Daten, die ohne dein Zutun einer Person zuzuordnen sind.

## Wie exportiere ich die Ergebnisse?

Auf der Seite **Ergebnisse**:

- **Export CSV:** eine Tabelle für Excel und Co., eine Zeile je Code.
- **Export JSON:** alles im Rohformat, etwa zum Weiterverarbeiten.

## Wie lösche ich gespeicherte Stände?

- Einzeln: auf der Seite **Ergebnisse** das Papierkorb-Symbol in der Zeile.
- Alle: **Alle löschen** auf der Seite **Ergebnisse** oder im Freigabe-Editor neben der Anzahl der gespeicherten Stände.

Danach kann das Kind mit seinem Code nicht mehr weitermachen. Stände werden außerdem automatisch gelöscht, wenn sie lange nicht mehr geändert wurden, und zusammen mit der Freigabe. Die Frist und die Höchstzahl der Stände je Freigabe legt die Administration fest.

## Was muss ich beim Datenschutz beachten?

- Bau keine Namensfelder in die Seiten ein und bitte die Klasse, keine Namen einzutragen.
- Wer den Code kennt, sieht den Stand. Codes gehören nicht an die Tafel.
- Für Noten und verbindliche Abgaben ist das Aufgabenmodul eurer Schulplattform der richtige Ort.
- Sollen Eingaben in eine [Sicherung](sicherung.md), muss die Administration das eigens erlauben.

## Gut zu wissen

- Zwei Geräte gleichzeitig mit demselben Code: Die letzte Eingabe gewinnt.
- Code verloren? Auf demselben Gerät steht er weiter in der Marke. Auf einem anderen Gerät kommt das Kind ohne Code nicht an seinen Stand.
- Neue Aufgaben bei Seiten mit Zufall gibt es über **Von vorn beginnen** in der Marke. Dabei wird alles gelöscht, was das Kind auf dieser Seite eingegeben hat.
