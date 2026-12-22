---
titel: Mein Wissen
rolle: lehrkraefte
routen: ["/wissen", "/wissen/einfuegen", "/wissen/vorschlaege", "/wissen/{entry_id}"]
stand: 2026-12-22
oeffentlich: true
braucht: knowledge_enabled
---

In „Mein Wissen“ hältst du fest, wie deine Seiten aussehen sollen: Hausregeln, Wissen zu Seitenarten wie Quiz oder Vokabelabfrage und Vorlagen als Grundgerüst. Jede KI, die du mit deinem Konto verbindest, liest hier nach. Das Wissen bleibt bei dir auf HTMLShare, nicht beim Anbieter der KI. Wechselst du von ChatGPT zu Claude oder zurück, kennt die neue KI deine Vorgaben sofort.

Siehst du unter deinem Namen oben keinen Eintrag **Mein Wissen**, ist die Funktion an eurer Instanz oder in deiner Gruppe ausgeschaltet.

> **Wichtig:** Leg in Mein Wissen keine Daten über Schüler:innen ab. Keine Namen, keine Noten, keine Klassen mit Personenbezug. Was hier steht, liest jede KI, die du verbindest.

## Was gehört wohin?

- **Hausregeln** gelten für jede Seite. Beispiele: „Sprich die Klasse mit du an“, „Schrift mindestens 18 Pixel“, „Keine Bilder aus dem Netz“.
- **Themen** gelten für eine Seitenart. Ein Thema „Quiz“ sagt etwa: zehn Fragen, falsche Antworten am Ende wiederholen, Auswertung mit Punkten.
- **Vorlagen** sind fertige Seiten als Grundgerüst, zum Beispiel dein bewährtes Quiz mit Farben und Aufbau. Eine Vorlage hat keine Freigabe und liegt in keinem Ordner.

Jeder Eintrag hat einen **Schlüssel**, einen Kurznamen wie `quiz` oder `vokabelabfrage`. Thema und Vorlage zur selben Seitenart bekommen denselben Schlüssel, dann findet die KI beides zusammen. Dazu kommt **Wann passt es?**, ein Satz, an dem die KI erkennt, wann der Eintrag gemeint ist.

## Wie lege ich etwas an?

1. Klick oben auf deinen Namen und dann auf **Mein Wissen**.
2. Wähl den Reiter **Hausregeln** oder **Themen** und klick auf **Neue Hausregel** bzw. **Neues Thema**.
3. Füll Schlüssel, Titel, „Wann passt es?“ und den Text aus. Der Text darf Markdown enthalten, etwa Listen mit `-`.
4. Klick auf **Speichern**. Was du selbst schreibst, gilt sofort.

![Mein Wissen mit dem Reiter „Hausregeln“: drei Hausregeln, eine davon mit dem Kennzeichen „Vorschlag offen“, darüber der Hinweis „1 Vorschlag wartet auf dich.“ und rot umrahmt der Knopf „Neue Hausregel“](../bilder/lehrkraefte/mein-wissen-1.png)

Jede Änderung wird eine neue Version. Unter **Versionen** holst du eine frühere Fassung mit **Zurückholen** zurück.

## Wie mache ich eine Seite zur Vorlage?

1. Öffne im Dashboard an der Kachel einer HTML-Seite das Menü ⋮.
2. Wähl **Als Vorlage verwenden …**.
3. Gib einen Schlüssel, einen Titel und „Wann passt diese Vorlage?“ an und klick auf **Als Vorlage speichern**.

![Dialog „Als Vorlage verwenden“ für die Seite „Hauptstädte Europas“ mit den Feldern Schlüssel, Titel und „Wann passt diese Vorlage?“ und dem Knopf „Als Vorlage speichern“](../bilder/lehrkraefte/mein-wissen-2.png)

HTMLShare legt dabei eine **Kopie** an. Die Seite selbst, ihre Freigaben und ihr Link bleiben, wie sie sind. Deine Vorlagen findest du im Dashboard links in der Seitenleiste unter **Vorlagen**. Dort lädst du mit **Neue Version** eine geänderte HTML-Datei hoch oder legst eine Vorlage in den Papierkorb. Aus dem Papierkorb holst du sie wie eine Seite zurück.

![Dashboard mit dem Bereich „Vorlagen“: links rot umrahmt der Eintrag „Vorlagen“, rechts die Kachel „Quiz-Grundgerüst“ mit Vorschaubild und den Knöpfen Ansehen, Versionen und Neue Version](../bilder/lehrkraefte/mein-wissen-3.png)

## Was macht die KI damit?

Ist deine KI mit HTMLShare verbunden (siehe [KI](ki.md)), liest sie vor dem Bauen das Inhaltsverzeichnis, holt deine Hausregeln und das Wissen zum Thema. Passt eine Vorlage, baut sie darauf auf. Lernt sie beim Bauen etwas, das für künftige Seiten gilt, fragt sie dich und legt es ab.

Hast du die KI schon vor dieser Funktion verbunden, **verbinde sie einmal neu**. Erst dann bekommt sie die Rechte `knowledge:read` und `knowledge:write`.

Ohne Verbindung geht es auch: Unter **Hilfe → KI-Prompt** kreuzt du **Mein Wissen einbeziehen** an und wählst die passenden Themen. Der kopierte Prompt enthält dann deine Hausregeln und die Themen. Vorlagen stehen nie im Prompt.

![KI-Prompt mit der rot umrahmten Karte „Mein Wissen einbeziehen“: Schalter an, darunter die Themen Lückentext, Quiz und Vokabelabfrage, „Quiz“ angekreuzt](../bilder/lehrkraefte/mein-wissen-6.png)

## Was ist ein Vorschlag?

Manches, was eine KI schreibt, gilt erst, wenn du es bestätigst:

- jede **Hausregel**, die eine KI anlegt oder ändert,
- Texte mit **Adressen** (zum Beispiel `https://…`) oder **Skripten**,
- Vorlagen, die Dateien aus dem Netz laden.

Solange ein Vorschlag offen ist, liest ihn keine KI, auch nicht die, die ihn geschrieben hat. Oben in Mein Wissen steht dann **N Vorschläge warten auf dich**, und im Menü zeigt eine Zahl an, wie viele es sind. Unter **Vorschläge** siehst du die alte und die neue Fassung im Vergleich und den Grund. Klick auf **Übernehmen** oder **Verwerfen**. Steht eine Adresse darin, die du nicht kennst, verwirf den Vorschlag.

![Seite „Vorschläge“: Die Hausregel „Ansprache und Ton“ von „KI-Assistent (Beispiel)“ mit dem Grund „Neue oder geänderte Hausregel einer KI“, im Vergleich grün die neue Zeile, darunter rot umrahmt „Übernehmen“ und daneben „Verwerfen“](../bilder/lehrkraefte/mein-wissen-4.png)

## Wie übernehme ich Wissen aus einem Chat ohne Verbindung?

Hast du den Prompt mit **Mein Wissen einbeziehen** kopiert, gibt die KI neues Wissen am Ende als **Wissensblock** aus. Er beginnt mit ```` ```htmlshare-wissen ````.

1. Kopier die Antwort der KI.
2. Klick in Mein Wissen auf **Wissensblock einfügen** und füg den Text ein.
3. Klick auf **Vorschau**. Je Block steht da „neu“, „ändert“ oder ein Fehler.
4. Klick auf **Speichern**.

![Seite „Wissensblöcke einfügen“ mit der eingefügten Antwort einer KI und darunter, rot umrahmt, die Vorschau: Thema „quiz“ ändert, Thema „gruppenpuzzle“ neu, der dritte Block mit dem Fehler „Die Trennlinie --- zwischen Kopf und Text fehlt.“](../bilder/lehrkraefte/mein-wissen-5.png)

Gibt es den Schlüssel schon, entsteht eine neue Version. Auch hier gilt: Texte mit Adressen oder Skripten werden ein Vorschlag.

## Wie nehme ich mein Wissen mit?

- **Als Markdown herunterladen** oben in Mein Wissen liefert ein ZIP mit je einer Datei pro Eintrag, Vorlagen als HTML. Das geht auch, wenn du Mein Wissen ausgeschaltet hast.
- Die [Sicherung](sicherung.md) deines Kontos enthält Mein Wissen mit, Vorlagen eingeschlossen.

## Wie schalte ich es aus?

Im [Profil](profil.md) steht die Karte **Mein Wissen für KI-Assistenten** mit dem Schalter **Mein Wissen verwenden**. Ausgeschaltet liest keine KI mehr etwas, und die Werkzeuge fehlen ihr. Deine Einträge bleiben erhalten, bis du sie löschst oder dein Konto gelöscht wird.
