---
titel: YouTube-Videos teilen
rolle: lehrkraefte
routen: []
stand: 2026-12-20
oeffentlich: true
braucht: youtube_enabled
---

Ein Video von YouTube gibst du deiner Klasse am besten nicht als YouTube-Link. Sonst landen die Schüler:innen direkt bei YouTube: Google erfährt sofort, wer die Seite öffnet, es läuft Werbung, und danach schlägt YouTube weitere Videos vor.

HTMLShare macht aus der YouTube-Adresse eine eigene Seite. Deine Schüler:innen sehen zuerst eine Seite eures Servers mit Titel und Startbild. **Bis sie auf „Abspielen“ klicken, geht nichts an YouTube.** Startbild und Titel hat der Server beim Anlegen einmal selbst geholt.

Fehlt bei dir der rote Knopf mit dem YouTube-Zeichen neben **Hochladen**, ist die Funktion an eurer Instanz ausgeschaltet. Frag dann eure Administration.

## Ein Video teilen

1. Kopier bei YouTube die Adresse des Videos (aus der Adresszeile oder über **Teilen**).
2. Klick im Dashboard auf den roten Knopf mit dem YouTube-Zeichen neben **Hochladen** (oder im Menü am Pfeil neben **Hochladen** auf **YouTube-Video teilen**). Noch schneller: Drück einfach **Strg+V**. Eine kopierte YouTube-Adresse öffnet den Dialog von selbst.
3. HTMLShare sucht das Video und übernimmt den Titel. Du kannst ihn ändern.
4. Willst du nur einen Teil zeigen, trag **Start** und **Ende** ein, zum Beispiel `2:10` und `5:30`. Lässt du beides leer, läuft das ganze Video. Stand in der Adresse schon eine Startzeit (`t=…`), ist sie übernommen.
5. Klick auf **Seite anlegen**.

Die neue Kachel zeigt das Startbild und das rote Abzeichen **YouTube**. Link und QR-Code gibst du weiter wie bei jeder anderen Seite ([Freigaben](freigaben.md)).

## Was die Schüler:innen sehen

- Titel, Kanal und Startbild, darüber den Knopf **Abspielen**.
- Einen Hinweis: Beim Abspielen lädt das Video von YouTube (Google). Google erfährt dabei die IP-Adresse und kann Werbung zeigen.
- Das Kästchen **Auf diesem Gerät immer erlauben**. Haken sie es an, merkt sich der Browser die Wahl, und YouTube-Seiten eurer Instanz spielen auf diesem Gerät künftig ohne Nachfrage. Das gilt auch für alle, die das Gerät danach benutzen. Mit **Erlaubnis zurücknehmen** unter dem Video lässt sich das wieder löschen.
- Den Link **Auf YouTube öffnen**, falls jemand das Video lieber direkt bei YouTube schaut.

Gemerkt wird die Wahl nur im Browser des Geräts. Der Server speichert davon nichts.

## Werbung

Werbung lässt sich bei einem eingebetteten YouTube-Video nicht abschalten. Ob ein Video Werbung zeigt, entscheiden der Kanal und YouTube. HTMLShare sorgt nur dafür, dass vor dem Klick nichts geladen wird und dass am Ende keine Videos fremder Kanäle vorgeschlagen werden.

## Ausschnitt ändern

An der Kachel ⋮ → **Ausschnitt ändern**. Der Link bleibt gleich. Von einem YouTube-Video bleibt nur die aktuelle Fassung, Versionen gibt es dafür nicht. Ist das Video offline vorgehalten, lösch erst die Offline-Kopie; danach lässt sich der Ausschnitt ändern.

## Offline vorhalten

> **Beta:** Diese Funktion ist neu und wird noch erprobt. Klappt das Herunterladen nicht, bleibt die Seite gleich und das Video verweist weiter auf YouTube.

Hat eure Administration es eingeschaltet, kann der Server ein Video **einmal von YouTube herunterladen**. Danach sehen deine Schüler:innen es direkt von eurem Server: ohne YouTube, ohne Werbung, ohne Klick auf eine Erlaubnis, und auch dann, wenn das Schulnetz YouTube sperrt.

**Das darfst du nur, wenn du das Video so nutzen darfst:** Es ist dein eigenes, du hast die Erlaubnis der Rechteinhaber, oder es steht unter einer freien Lizenz (zum Beispiel Creative Commons). Ohne Erlaubnis verbieten die Nutzungsbedingungen von YouTube das Herunterladen. Für die Einhaltung aller Rechte bist du selbst verantwortlich; so steht es auch in § 2 der Nutzungsbedingungen von HTMLShare. Bist du unsicher, lass das Video einfach verlinkt.

So geht es:

1. Beim Anlegen: Schalte im Dialog **Offline vorhalten** ein. An einer vorhandenen Kachel: ⋮ → **Offline vorhalten**.
2. Wähl die **Größe**: Klein (480p), Mittel (720p) oder Groß (1080p).
3. Wähl, worauf du dich stützt: eigenes Video, Erlaubnis oder freie Lizenz. Erkennt HTMLShare eine Creative-Commons-Lizenz, steht das dabei.
4. Bestätige mit dem Häkchen, dass du das Video so nutzen darfst. Diese Bestätigung speichert der Server im Protokoll.
5. Klick auf **Seite anlegen** bzw. **Offline vorhalten**.

Oben im Dashboard siehst du dann den Fortschritt: erst **Wird von YouTube geholt**, dann **Wird umgewandelt**. Du kannst die Seite schließen; auf Wunsch kommt eine Mail, wenn die Kopie fertig ist. Bis dahin verweist die Seite weiter auf YouTube. Ist die Kopie fertig, trägt die Kachel **YouTube · offline**. **Der Link bleibt derselbe.**

Hast du einen Ausschnitt gewählt, speichert der Server nur diesen Teil. Wie lang eine Offline-Kopie höchstens sein darf, stellt eure Administration ein (Vorgabe 20 Minuten, bis 60 möglich). Ist ein Video länger, zeigt der Dialog das sofort; wähl dann oben Start und Ende für einen kürzeren Ausschnitt.

Zurück zum Verweisen: An der Kachel ⋮ → **Offline-Kopie löschen**. Das Video lädt dann wieder von YouTube, wenn jemand auf **Abspielen** klickt.

Klappt es nicht, bleibt die Seite verlinkt, und du siehst den Grund oben im Dashboard. Häufige Gründe:

- **YouTube verlangt eine Bestätigung.** YouTube hält den Server manchmal für einen Bot. Versuch es später noch einmal.
- **Das Video ist zu lang** oder zu groß für die Grenzen eurer Instanz.
- **Altersbeschränkte, private und Live-Videos** lassen sich nicht offline vorhalten.

## In eine eigene Seite einbauen

Ist die Freigabe öffentlich, findest du an der Kachel ⋮ → **Einbetten** den Code für ein `<iframe>`. Auch dort klicken die Schüler:innen erst auf **Abspielen**, bevor YouTube lädt.

## An Kolleg:innen senden

Eine YouTube-Seite reist im [Postkorb](postkorb.md), im Export und in der [Sicherung](sicherung.md) mit: Titel, Ausschnitt und Startbild. Eine Offline-Kopie bleibt in Export und Sicherung dabei. Im Postkorb kommt die Seite dagegen nur verlinkt an; die Kollegin entscheidet selbst, ob sie das Video offline vorhält.

## Gut zu wissen

- Private, gelöschte und nicht einbettbare Videos lassen sich nicht teilen. HTMLShare sagt dir das beim Anlegen.
- Viele Schulnetze sperren `youtube-nocookie.com`. Dann spielt das Video im Schulnetz nicht ab, zu Hause aber schon. Frag in dem Fall eure IT, ob sie die Adresse freigibt.
- Wird ein Video bei YouTube gelöscht oder privat gestellt, zeigt die Seite weiter Titel und Startbild, spielt aber nicht mehr ab.
