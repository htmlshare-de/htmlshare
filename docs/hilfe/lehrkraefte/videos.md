---
titel: Videos
rolle: lehrkraefte
routen: []
stand: 2026-12-03
oeffentlich: true
braucht: video_enabled
---

Ein kurzes Video kannst du direkt in HTMLShare ablegen und in deine Seiten einbauen. Das Video liegt dann auf dem Server eurer Instanz und nicht bei YouTube oder einem anderen Dienst. Beim Abspielen gehen keine Daten deiner Schüler:innen an Dritte.

Geht das Hochladen einer `.mp4` bei dir nicht, ist die Funktion an eurer Instanz ausgeschaltet. Frag dann eure Administration.

## Was geht und was nicht?

| | |
| --- | --- |
| Format | nur `.mp4` |
| Größe | legt die Administration fest, Vorgabe 20 MB. Die Fläche **Datei hier ablegen** nennt die Grenze. |
| Umwandeln | Es gibt keine Umwandlung. Das Video wird so abgespielt, wie du es hochlädst. |
| Speicherplatz | Videos zählen in dein Speicherkontingent (siehe [Profil](profil.md)). |

20 MB reichen grob für zwei bis fünf Minuten in ordentlicher Qualität.

## Wie lade ich ein Video hoch?

1. Zieh die `.mp4` auf die Fläche **Datei hier ablegen** oder klick auf **Hochladen**.
2. Es entsteht eine Kachel mit dem Zeichen **Video**. Leg dir am besten einen Ordner „Videos“ an, dann findest du alles an einem Ort (siehe [Ordner und Tags](ordner-und-tags.md)).

![Dashboard im Ordner „Videos“: links die Kachel der Seite „Der Wasserkreislauf“, rechts die Kachel des Videos mit dem rot umrahmten Zeichen „Video“](../bilder/lehrkraefte/videos-1.png)

Das Video bekommt wie jede Seite sofort eine öffentliche Freigabe mit eigenem Link. Öffnest du den Link, spielt der Browser das Video ab.

## Wie baue ich das Video in eine Seite ein?

1. Klick an der Kachel des Videos auf ⋮ → **Einbettcode kopieren**.

   ![Geöffnetes Menü der Video-Kachel mit dem rot umrahmten Eintrag „Einbettcode kopieren“](../bilder/lehrkraefte/videos-2.png)

2. Füg die kopierte Zeile an der passenden Stelle in den HTML-Code deiner Seite ein. Sie sieht so aus:

   ```html
   <video src="https://…/p/abc123" controls preload="metadata" style="max-width:100%"></video>
   ```

3. Lad die Seite hoch oder leg eine neue Version an (siehe [Hochladen](hochladen.md)).

So sehen deine Schüler:innen die Seite danach: Das Video sitzt mitten im Text und startet erst, wenn jemand auf Abspielen klickt.

![Lernseite „Der Wasserkreislauf“ aus Sicht der Schüler:innen: Überschrift, darunter der rot umrahmte Abspieler mit dem Video, darunter zwei Aufgaben](../bilder/lehrkraefte/videos-3.png)

Du kannst dasselbe Video in beliebig viele Seiten einbauen. Arbeitest du mit einer KI, gib ihr die kopierte Zeile mit; sie setzt sie an die richtige Stelle.

> **Hinweis:** Ein eingebautes Video lädt nur, wenn seine Freigabe **öffentlich** ist und **kein Passwort** hat. Sonst bleibt der Abspieler in der Seite leer. Der Menüpunkt **Einbettcode kopieren** sagt dir in dem Fall, woran es liegt, und öffnet die Freigabe.

Wer den Link des Videos kennt, kann es abrufen. Lad deshalb nur Videos hoch, die das vertragen.

## Geht das auch mit einem KI-Assistenten?

Ja. Ein verbundener Assistent findet deine Videos, baut sie in Seiten ein und gibt dir für ein neues Video eine Hochlade-Adresse. Wie das abläuft, steht unter [KI](ki.md).

## Was passiert beim Senden und Exportieren?

Sendest du eine Seite mit eingebautem Video über den [Postkorb](postkorb.md) oder exportierst sie als [Paket](export-import.md), fragt HTMLShare, ob das Video mit soll. Sag ja: Dann bekommt die Kollegin eine eigene Kopie des Videos, und ihre Seite zeigt von selbst darauf. Ohne das Video hängt ihre Seite an deiner Freigabe.

![Dialog „An Kolleg:innen senden“ für die Seite „Der Wasserkreislauf“: rot umrahmt der Hinweis „Die Auswahl bettet ein Video ein, das nicht dabei ist“ mit dem gesetzten Haken „Mitsenden (empfohlen)“](../bilder/lehrkraefte/videos-4.png)

## Wie tausche ich ein Video aus?

Klick an der Kachel auf ⋮ → **Neue Version hochladen** und wähl die neue `.mp4`. Der Link bleibt gleich, alle Seiten zeigen sofort das neue Video.

Anders als bei anderen Seiten bleibt von einem Video **nur die aktuelle Version** erhalten. Das alte Video wird beim Austauschen gelöscht und lässt sich nicht zurückholen. Heb die Datei auf deinem Gerät auf, wenn du sie noch brauchst.

## Personen im Video

Sind Schüler:innen oder andere Personen zu sehen oder zu hören, brauchst du ihre Einwilligung, bei Minderjährigen die der Eltern. Es gelten die Regeln eurer Schule. Im Zweifel nimm ein Video ohne erkennbare Personen, zum Beispiel eine Bildschirmaufnahme.

## Häufige Probleme

**„Dateityp nicht erlaubt“.** Das iPad speichert Aufnahmen als `.mov`. Öffne das Video in einer Schnitt-App (zum Beispiel iMovie) und exportiere es als MP4, oder wandle es am Computer um, zum Beispiel mit dem kostenlosen Programm HandBrake.

**„Das Video ist größer als … MB“.** Verkleinere das Video vor dem Hochladen: kürzen, die Auflösung auf 720p stellen oder stärker komprimieren. Das geht ebenfalls mit HandBrake.

**Das Video läuft am Computer, aber nicht auf dem iPad (oder umgekehrt).** Auch eine `.mp4` kann in einem Format gespeichert sein, das nicht jeder Browser abspielt. Exportiere das Video neu mit der Einstellung **H.264** (für das Bild) und **AAC** (für den Ton). Das spielen alle üblichen Geräte ab.

**Der Abspieler in der Seite bleibt leer.** Prüf die Freigabe des Videos: öffentlich und ohne Passwort. Ist die Freigabe abgelaufen, verlängere sie (siehe [Freigaben](freigaben.md)).
