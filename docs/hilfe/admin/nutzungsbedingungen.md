---
titel: Nutzungsbedingungen
rolle: admin
routen: ["/admin/nutzungsbedingungen"]
nur_superadmin: false
stand: 2026-12-20
---

Jede Person mit Konto muss den Nutzungsbedingungen zustimmen, bevor sie die App nutzt. Unter Admin → **Nutzungsbedingungen** bearbeitest du den Text und legst fest, wie oft die Zustimmung erneuert wird. Impressum und Datenschutzerklärung pflegst du an anderer Stelle; auch das steht auf dieser Seite.

> **Hinweis:** Sind [Gruppen](gruppen.md) eingeschaltet, gelten die Nutzungsbedingungen für alle Gruppen. Dann sehen und ändern sie nur Superadmins.

## Die mitgelieferte Vorlage

HTMLShare bringt einen Vorlagentext mit. Er deckt typische Punkte für eine schulisch betriebene Plattform ab. Über dem Editor steht deshalb der Hinweis „Vorlage — keine Rechtsberatung.“

> **Achtung:** Lass den Text durch die Schulleitung oder die Datenschutzbeauftragte bzw. den Datenschutzbeauftragten gegenlesen, bevor du die Instanz produktiv nutzt.

Solange du die Vorlage nicht veränderst, ersetzt ein Update sie automatisch durch die neueste Fassung; alle bestätigen dann einmal neu. Hast du den Text angepasst, bleibt er bei Updates unberührt. Neue Absätze der Vorlage musst du dann selbst übernehmen.

## Den Text bearbeiten

![Seite „Nutzungsbedingungen“ mit Version, Datum der letzten Änderung, Re-Acceptance-Intervall und dem Textfeld](../bilder/admin/nutzungsbedingungen-1.png)

1. Öffne Admin → **Nutzungsbedingungen**.
2. Ändere den Text im Feld **Text der Nutzungsbedingungen**. Es ist reiner Text; Absätze bleiben erhalten.
3. Klicke auf **Speichern**. Es erscheint „Gespeichert.“

Beim Speichern berechnet die App die **Version** neu. Das Feld **Version** zeigt eine kurze Kennung, **Zuletzt geändert** das Datum.

**Was nach dem Speichern passiert:** Hat sich die Version geändert, müssen alle Konten beim nächsten Aufruf der App erneut zustimmen. Wer ablehnt, wird abgemeldet.

## Nur einen Tippfehler korrigieren

Soll niemand neu zustimmen müssen, etwa weil du nur einen Schreibfehler behebst:

1. Ändere den Text.
2. Setze das Häkchen bei **Trivial-Korrektur (kein Re-Trigger für User)**.
3. Klicke auf **Speichern**.

Die Version bleibt dann unverändert.

> **Achtung:** Nutze die Trivial-Korrektur nur für Änderungen ohne inhaltliche Bedeutung. Ändert sich, was die Nutzer:innen zusagen, müssen sie neu zustimmen.

## Zustimmung regelmäßig erneuern

Das Feld **Re-Acceptance-Intervall (Tage, 0 = nur bei Versionswechsel)** legt fest, nach wie vielen Tagen alle erneut zustimmen müssen, auch wenn sich der Text nicht geändert hat. Die Vorgabe ist 90 Tage. Mit 0 fragt die App nur nach einer Textänderung.

## Zur Vorlage zurückkehren

**Vorlage einfügen** überschreibt den Inhalt des Editors nach einer Rückfrage mit einem Platzhaltertext. Gespeichert wird erst mit einem Klick auf **Speichern**. Willst du den Vorgang abbrechen, lade die Seite neu, ohne zu speichern.

## Wo die Zustimmung festgehalten wird

Zustimmung, Ablehnung und jede Änderung des Textes stehen im [Audit-Log](audit-log.md) (Einträge, die mit `terms.` beginnen). Bei der Selbstregistrierung über einen [Einladungscode](einladungscodes.md) gehört die Zustimmung zum Formular.

## Impressum und Datenschutzerklärung

Diese beiden Texte stehen nicht hier, sondern unter Admin → **Einstellungen**, Reiter **Anmeldung und Konten**, in der Karte „Registrierung & Startseite“.

1. Öffne Admin → **Einstellungen** und wähle den Reiter **Anmeldung und Konten**.
2. Trage den Text in die Felder **Impressum** und **Datenschutz** ein. Es ist reiner Text; Absätze bleiben erhalten.
3. Klicke in der Karte auf **Speichern**.

Die Texte erscheinen danach unter `/impressum` und `/datenschutz`, als Link auf der Anmeldeseite und im Hilfe-Menü (Fragezeichen oben rechts). Lässt du ein Feld leer, gibt es die Seite und den Link nicht.

Was in die Datenschutzerklärung gehört, hängt von deinen Einstellungen ab. Eine Übersicht der gespeicherten Daten findest du unter [Datenschutz](datenschutz.md).
