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

An der Kachel ⋮ → **Ausschnitt ändern**. Der Link bleibt gleich. Von einem YouTube-Video bleibt nur die aktuelle Fassung, Versionen gibt es dafür nicht.

## In eine eigene Seite einbauen

Ist die Freigabe öffentlich, findest du an der Kachel ⋮ → **Einbetten** den Code für ein `<iframe>`. Auch dort klicken die Schüler:innen erst auf **Abspielen**, bevor YouTube lädt.

## An Kolleg:innen senden

Eine YouTube-Seite reist im [Postkorb](postkorb.md), im Export und in der [Sicherung](sicherung.md) mit: Titel, Ausschnitt und Startbild.

## Gut zu wissen

- Private, gelöschte und nicht einbettbare Videos lassen sich nicht teilen. HTMLShare sagt dir das beim Anlegen.
- Viele Schulnetze sperren `youtube-nocookie.com`. Dann spielt das Video im Schulnetz nicht ab, zu Hause aber schon. Frag in dem Fall eure IT, ob sie die Adresse freigibt.
- Wird ein Video bei YouTube gelöscht oder privat gestellt, zeigt die Seite weiter Titel und Startbild, spielt aber nicht mehr ab.
