---
titel: Sicherung
rolle: lehrkraefte
routen: []
stand: 2026-11-11
oeffentlich: true
braucht: backups_enabled
---

Eine Sicherung ist eine ZIP-Datei mit deinem ganzen Konto: alle Seiten, Ordner, Tags, Freigaben und Profil-Einstellungen. Du kannst sie herunterladen, aufbewahren und später wieder einspielen – auch in ein anderes Konto oder an einer anderen Instanz, etwa beim Schulwechsel.

Die Karte **Sicherung** steht im [Profil](profil.md). Siehst du sie dort nicht, ist die Funktion an eurer Instanz ausgeschaltet oder für dein Konto nicht freigegeben – frag deine Administration.

## Was steckt in einer Sicherung?

| Enthalten | Auf Wunsch (Häkchen) | Nie enthalten |
| --- | --- | --- |
| alle Seiten, jeweils die aktive Version | **Ältere Versionen** | Statistiken |
| Ordner und Tags | **Eingaben der Schüler:innen** (nur wenn die Administration das erlaubt) | API-Tokens |
| Freigaben | | |
| Profil-Einstellungen | | |

## Wie erstelle ich eine Sicherung?

1. Öffne oben rechts das Konto-Menü → **Profil** und geh zur Karte **Sicherung**.
2. Setz unter **Zusätzlich sichern** die Häkchen, die du brauchst. Daneben steht jeweils die ungefähre Größe; darunter die **Geschätzte Größe** insgesamt und die Obergrenze.
3. Klick auf **Sicherung erstellen**.
4. Die Sicherung entsteht im Hintergrund. Du kannst die Seite verlassen und später wiederkommen.
5. Sobald sie fertig ist, erscheint in der Liste **Herunterladen**.

![Karte „Sicherung“ im Profil mit den Häkchen unter „Zusätzlich sichern“, dem Knopf „Sicherung erstellen“ und einer fertigen Sicherung mit „Herunterladen“ und „Löschen“](../bilder/lehrkraefte/sicherung-1.png)

Die Datei liegt nur einige Tage zum Herunterladen bereit und wird danach automatisch gelöscht; die genaue Frist steht im Text der Karte. Lad sie also zeitnah herunter.

> **Sorgfältig aufbewahren:** Die Datei enthält auch die Passwort-Prüfwerte deiner Freigaben. Mit dem Häkchen **Eingaben der Schüler:innen** enthält sie außerdem personenbezogene Daten – gib sie dann nicht weiter.

Wird die Sicherung mit beiden Häkchen voraussichtlich zu groß, warnt die Karte. Lass dann ein Häkchen weg.

## Wie richte ich die automatische Sicherung ein?

Ist die automatische Sicherung an eurer Instanz verfügbar, steht in der Karte der Abschnitt **Automatische Sicherung**:

1. Schalt den Schalter ein („… automatisch eine Sicherung erstellen“). Wie oft gesichert wird, legt die Administration für alle fest.
2. Haken bei Bedarf **Ältere Versionen mitsichern** an.

Die Sicherung entsteht dann morgens von selbst; eine neue ersetzt die vorige. Bis du sie heruntergeladen hast, ist sie rot markiert: im Konto-Menü mit **Sicherung abholen** und im Profil mit „Neue Sicherung bereit — noch nicht heruntergeladen“. Ist der Mailversand eingerichtet, bekommst du zusätzlich eine E-Mail.

Eingaben der Schüler:innen sind in automatischen Sicherungen nie enthalten.

> **Hinweis:** Enthält die E-Mail einen direkten Download-Link, gilt er nur 24 Stunden und nur für einen Download. Leite die Mail nicht weiter. Ist der Link verbraucht, findest du die Sicherung nach dem Anmelden weiterhin im Profil.

## Wie spiele ich eine Sicherung ein?

1. Profil → Karte **Sicherung** → Abschnitt **Sicherung einspielen**.
2. Wähl unter **Sicherungsdatei (.zip)** die Datei aus. Sie wird hochgeladen und geprüft.
3. Lies die **Vorschau — noch ist nichts eingespielt**. Sie zeigt, wie viele Seiten, Ordner und Freigaben entstehen, wie viel Speicher danach belegt ist und welche Freigaben ihre Adresse behalten.
4. Wähl unter **Wohin?**:
   - **In einen neuen Ordner „Wiederhergestellt am …“ (empfohlen)** oder
   - **Direkt ins Konto, wie in der Sicherung** – nur möglich, solange dein Konto noch keine Seiten hat.
5. Entscheide, ob **Profil-Einstellungen übernehmen (Farbschema, Sortierung, Benachrichtigungen)** angehakt sein soll.
6. Klick auf **Jetzt einspielen**.

![Vorschau vor dem Einspielen einer Sicherung: Zahl der Seiten, Ordner und Freigaben, Speicherbedarf, Auswahl „Wohin?“ und Knopf „Jetzt einspielen“](../bilder/lehrkraefte/sicherung-2.png)

Vorhandene Seiten werden nie überschrieben. Reicht dein Speicherkontingent nicht, sagt die Vorschau das, und **Jetzt einspielen** bleibt gesperrt.

## Was passiert mit meinen Links?

Freigaben behalten ihre Adresse, wenn sie an dieser Instanz noch frei ist. Sonst bekommen sie eine neue; in der Vorschau steht dann „neue Adresse“ statt „Adresse bleibt“. Das betrifft vor allem das Einspielen in dieselbe Instanz, solange die Originale noch existieren.

Nach dem Einspielen bekommst du eine Liste „alter Link → neuer Link“, auch als **Linkliste als CSV**.

> **Tipp:** Verteile die neuen Links, bevor du Seiten an der alten Stelle löschst. Gedruckte QR-Codes zeigen weiter auf die alte Adresse.

Verweisen deine Seiten aufeinander, meldet das Ergebnis „… Links zeigen noch auf die alte Instanz“ und bietet **Links reparieren …** an. Was dabei passiert, steht unter [Export und Import](export-import.md).

## Was wird beim Einspielen nicht übernommen?

- Ältere Versionen, wenn die Ziel-Instanz weniger Versionen je Seite erlaubt: Die ältesten entfallen. Die Vorschau listet sie unter **Entfallende Versionen**.
- Eingaben der Schüler:innen, wenn das Speichern von Eingaben am Ziel ausgeschaltet ist oder die Stände zu alt sind. Die Vorschau nennt die Zahl.
- Eigene Adressen von Freigaben, wenn sie am Ziel nicht möglich sind („eigene Adresse entfällt“).

## Sicherung oder Paket?

Die Sicherung umfasst immer das ganze Konto und wird nur im Profil eingespielt. Willst du einzelne Seiten oder Ordner weitergeben, nimm ein Paket – siehe [Export und Import](export-import.md).
