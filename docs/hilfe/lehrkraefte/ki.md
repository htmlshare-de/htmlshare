---
titel: KI
rolle: lehrkraefte
routen: ["/einstellungen", "/hilfe/ki-prompt"]
stand: 2026-12-15
oeffentlich: true
---

Viele Seiten in HTMLShare entstehen mit Hilfe einer KI wie ChatGPT, Claude oder Gemini. Drei Dinge helfen dir dabei: der KI-Prompt (damit die KI Seiten baut, die hier funktionieren), die Verbindung eines KI-Assistenten mit deinem Konto (damit er Seiten selbst veröffentlicht) und der Datenschutz-Check (damit du siehst, ob eine Seite fremde Server anfragt).

Der KI-Prompt, die Verbindung mit KI-Assistenten und der Datenschutz-Check lassen sich je Instanz ein- und ausschalten. Die Verbindung mit KI-Assistenten findest du oben im Menü unter **KI & Verbindungen** oder im Fragezeichen-Menü unter **KI-Assistent verbinden**.

> **Video:** Oben auf dieser Seite zeigt das Video **Seite mit KI bauen** den Ablauf in gut zwei Minuten. Wie ein verbundener Assistent sortiert und aufräumt, zeigt das Video **Mit KI sortieren und aufräumen** in den Hilfethemen und oben auf der Seite [Ordner und Tags](ordner-und-tags.md). Der KI-Chat ist in beiden nachgestellt: Deine KI sieht anders aus und antwortet anders, die Schritte in HTMLShare sind dieselben. Die Sprecherstimme im zweiten Video ist KI-generiert.

## Wozu brauche ich den KI-Prompt?

KIs bauen gern Seiten mit Dingen, die HTMLShare nicht ausliefern kann: Server-Code, Formulare an fremde Dienste oder Schriften aus dem Netz. Der KI-Prompt ist ein fertiger Text, der der KI die Regeln vorab erklärt – eine Datei, kein Server-Code, alles lokal.

## Wie baue ich eine Seite mit dem KI-Prompt?

1. Klick oben rechts auf das Fragezeichen → **KI-Prompt für neue Seiten**. Oder klick in der Ablage des Dashboards auf **KI-Prompt kopieren**.
2. Klick auf **Prompt kopieren** und füg den Text als erste Nachricht in einen neuen KI-Chat ein.
3. Schreib direkt darunter deinen Wunsch, zum Beispiel „Ein Quiz mit 10 Fragen zu den Hauptstädten Europas, Klasse 7“.
4. Lade die fertige Datei hoch – oder kopier den Code und drück im Dashboard **Strg+V** (siehe [Hochladen](hochladen.md)).
5. Soll die KI etwas ändern, schreib es ihr im selben Chat. Die neue Fassung fügst du über das ⋮-Menü der Kachel mit **Neue Version aus Code** ein; der Link bleibt gleich (siehe [Versionen](versionen.md)).

![Seite „Seite von einer KI bauen lassen“ mit den Knöpfen „Als .txt“ und „Prompt kopieren“, der Anleitung in drei Schritten und dem Prompt-Text](../bilder/lehrkraefte/ki-1.png)

Mit **Als .txt** lädst du den Prompt als Textdatei herunter, etwa um ihn in einem KI-Projekt dauerhaft zu hinterlegen.

> **Tipp:** Unter dem Text steht die Fassung des Prompts. Nach einem Update von HTMLShare lohnt es sich, ihn neu zu kopieren.

Ist „Eingaben speichern“ an eurer Instanz eingeschaltet, erklärt der Prompt der KI auch das. Einschalten musst du es danach selbst in der Freigabe – siehe [Eingaben speichern](eingaben-speichern.md).

## Was heißt „KI-Assistenten verbinden“?

Statt Code hin- und herzukopieren, kannst du einem KI-Assistenten erlauben, direkt mit deinem Konto zu arbeiten. Er kann dann auf deinen Wunsch deine Seiten auflisten, lesen, veröffentlichen und ändern. Technisch läuft das über eine Schnittstelle namens MCP.

Wichtig für dich:

- Der Assistent sieht nur deine eigenen Seiten.
- Neue Seiten sind zunächst nicht öffentlich. Die Freigabe stellst du selbst ein.
- Jede Änderung wird eine neue Version, die du unter [Versionen](versionen.md) zurückholen kannst.

## Was kann der Assistent beim Sortieren und Aufräumen?

Hat eure Administration „Skills und Aufräum-Werkzeuge“ eingeschaltet, bringt HTMLShare dem Assistenten eigene Anleitungen mit. Du musst den Kontextprompt dann nicht mehr von Hand kopieren, und du kannst ihn um mehr bitten:

- **Seite bauen, prüfen, veröffentlichen:** Er kennt die Regeln von HTMLShare und prüft auf Wunsch auch eine vorhandene Seite.
- **Seite in mehreren Niveaus:** Aus einer Seite macht er Fassungen für verschiedene Lernstände, jede mit eigenem Link.
- **Sortieren:** Er schlägt Ordner vor, legt sie an und sortiert deine Seiten ein. Links ändern sich dabei nicht.
- **Aufräumen:** Er findet doppelte Seiten und Entwürfe, legt sie in den Papierkorb, benennt um und löscht ältere Versionen.

So bittest du ihn zum Beispiel: „Schau dir meine Seiten auf HTMLShare an und schlag mir eine Ordnerstruktur vor.“

![Nachgestellter KI-Chat: Auf die Bitte um eine Ordnerstruktur schlägt der Assistent zwei Ordner mit je drei Seiten vor und fragt „Soll ich das so machen?“](../bilder/lehrkraefte/ki-5.png)

Das Bild zeigt einen nachgestellten Chat. So sollte es bei dir auch ablaufen: erst der Vorschlag, dann deine Antwort, dann die Änderung.

Weitere Bitten, die funktionieren:

- „Prüf meine Seite ‚Hauptstädte Europas‘, bevor ich den Link weitergebe.“
- „Mach aus der Seite ‚Bruchrechnen‘ eine leichtere und eine schwerere Fassung.“
- „Räum mein Konto auf: doppelte Seiten, Entwürfe, alte Versionen.“
- „Wie viel Platz belegen meine alten Versionen?“

Wichtig für dich:

- Der Assistent soll immer erst eine Liste vorschlagen und auf dein Ja warten. Tut er das nicht, brich ab.
- Was im **Papierkorb** landet, holst du im Dashboard zurück. Endgültig löschen kann er Seiten nicht.
- **Ältere Versionen** löscht er endgültig. Die aktuelle Version jeder Seite bleibt immer, die davor normalerweise auch.
- Ordner löschen, den Papierkorb leeren und Freigaben ändern kann er nicht.
- Hast du den Assistenten schon vorher verbunden, fehlen ihm die Rechte für Ordner. Trenn die Verbindung und verbinde neu (siehe unten).

## Kann der Assistent auch Videos ablegen und einbauen?

Ja, wenn eure Administration [Videos](videos.md) eingeschaltet hat.

- **Vorhandenes Video einbauen:** „Bau mein Video ‚Bruchrechnen‘ oben in die Seite ‚Arbeitsblatt Brüche‘ ein.“ Der Assistent findet das Video und setzt die Einbett-Zeile in die Seite. Das geht nur, wenn die Freigabe des Videos öffentlich ist und kein Passwort hat. Sonst sagt er dir das, und du stellst die Freigabe im Dashboard um.
- **Neues Video ablegen:** Ein Video kann der Assistent nicht selbst durchreichen. Er gibt dir stattdessen eine **Hochlade-Adresse**. Du öffnest sie im Browser, wählst die `.mp4` und klickst auf **Hochladen**. Danach sagst du dem Assistenten Bescheid, und er macht weiter. Arbeitet der Assistent auf deinem Computer (zum Beispiel Claude Code), schickt er die Datei selbst dorthin.
- **Video vom iPad oder iPhone:** Wandelt euer Server Videos um (siehe [Videos](videos.md)), nimmt die Hochlade-Adresse auch `.mov` und `.m4v` an. Der Assistent fragt dich vorher, wie groß das Video werden soll, und auf Wunsch kommt eine Mail, wenn es fertig ist. Nach dem Hochladen zeigt die Seite einen Balken und dann den Stand der Umwandlung. Du kannst sie schließen; die Umwandlung läuft weiter. Der Assistent fragt den Stand später selbst ab und baut das Video ein, wenn es fertig ist. Das Original wird danach gelöscht.

Die Hochlade-Adresse gilt 15 Minuten und für genau ein Video. Wer sie hat, kann ein Video in dein Konto legen, aber nichts lesen oder ändern. Gib sie trotzdem nicht weiter.

Das Video bleibt privat, außer du sagst dem Assistenten ausdrücklich, dass es öffentlich sein soll.

## Wie verbinde ich claude.ai oder ChatGPT?

Klick oben im Menü auf **KI & Verbindungen**. Die Karte **Mit KI-Assistenten verbinden** führt dich in drei Schritten:

1. **Adresse kopieren:** Klick neben der Adresse auf **Kopieren**. Nimm nicht die Adresse aus der Adresszeile deines Browsers: Die richtige endet auf `/api/v1/mcp`.
2. **In claude.ai einfügen:** Der Link **claude.ai → Connectors** öffnet die passende Seite von claude.ai. Klick dort auf „Benutzerdefinierten Connector hinzufügen“, füg die Adresse ein und gib dem Connector einen Namen, zum Beispiel „HTMLShare“.
3. **Verbinden:** Wähl „Verbinden“. Du landest wieder bei HTMLShare, meldest dich an und bestätigst mit **Erlauben**, was der Assistent darf.

Ein Token brauchst du dafür nicht. ChatGPT und andere Assistenten verbindest du mit derselben Adresse.

> **Tipp:** Hast du aus Versehen nur die Domain oder die Adresse aus der Browserzeile eingetragen, klappt die Verbindung meist trotzdem. Der Assistent bekommt dann die richtige Adresse genannt.

> **Hinweis zu Claude-Konten:** In Team- und Enterprise-Konten von Claude kann nur der Owner Connectors hinzufügen. Im kostenlosen Konto geht genau ein eigener Connector.

![Dialog „App verbinden“ mit fünf angehakten Rechten, darunter „folders:read“ und „folders:write“ für Ordner, und den Knöpfen „Ablehnen“ und „Erlauben“](../bilder/lehrkraefte/ki-6.png)

Die beiden Rechte für Ordner (`folders:read`, `folders:write`) stehen nur in der Liste, wenn eure Administration „Skills und Aufräum-Werkzeuge“ eingeschaltet hat. Ohne sie kann der Assistent Seiten bauen und ändern, aber nicht sortieren. Du kannst einzelne Häkchen wegnehmen, bevor du auf **Erlauben** klickst.

Ist [Mein Wissen](mein-wissen.md) an, stehen dazu `knowledge:read` und `knowledge:write` in der Liste. Damit liest der Assistent deine Hausregeln, Themen und Vorlagen und schlägt Neues vor. **Hast du deinen Assistenten schon früher verbunden, verbinde ihn einmal neu**: Trenn ihn unter **Verbundene Apps** und verbinde ihn wie oben. Erst dann bekommt er die neuen Rechte.

![Seite „KI & Verbindungen“ mit der Karte „Mit KI-Assistenten verbinden“ (drei Schritte mit Adresse und Knopf „Kopieren“) und darunter der Karte „Verbundene Apps“](../bilder/lehrkraefte/ki-2.png)

Für Claude Code steht im Expertenmodus in derselben Karte unter **Für Fortgeschrittene** ein fertiger Befehl. Dafür legst du vorher einen Token an – siehe [API-Tokens](api-tokens.md).

## Wie trenne ich einen Assistenten wieder?

Auf der Seite **KI & Verbindungen** listet die Karte **Verbundene Apps** jede Verbindung mit ihren Rechten, dem Datum und der Zahl der Aufrufe. **Trennen** beendet den Zugriff sofort.

## Was muss ich bei verbundenen Assistenten beachten?

- Was du so bearbeitest, geht an den Anbieter des KI-Assistenten. Gib ihm keine Seiten mit personenbezogenen Daten.
- Seiteninhalte können Anweisungen an die KI enthalten. Prüf, was der Assistent tun will, bevor du zustimmst – besonders bei Seiten, die du von anderen übernommen hast.
- Schau nach einer Änderung durch den Assistenten selbst auf die Seite, bevor du den Link weitergibst.

## Was ist der Datenschutz-Check?

Nach jedem Hochladen prüft HTMLShare, ob die Seite beim Öffnen fremde Server anfragt, etwa Google Fonts, Bibliotheken von einem CDN, eingebettete Videos oder Tracker. Jede solche Anfrage verrät dem fremden Anbieter die IP-Adresse deiner Schüler:innen. Außerdem meldet der Check fehlende Dateien, sehr große eingebettete Bilder und Seiten, die Daten im Browser speichern.

Der Check schaut auch auf den Inhalt: Enthält die Seite vermutlich Material für Lehrkräfte (etwa einen Erwartungshorizont oder eine Lösungsmaske), verpackt sie Antworten in einen eigenen Abgabe-Code oder fragt sie nach dem Namen? Was in einer Seite steht, kann jede:r lesen, der den Link hat, auch über den Quelltext. Verstecken lässt sich dort nichts.

![Bericht des Datenschutz-Checks mit rotem Etikett „Achtung“ und dem Abschnitt „Material für Lehrkräfte“, darunter die gefundenen Begriffe](../bilder/lehrkraefte/ki-3.png)

Der Check verhindert nie das Hochladen. Er zeigt dir nur, was du wissen solltest.

## Wo sehe ich das Ergebnis?

- **Direkt nach dem Hochladen:** Gibt es etwas zu sehen, erscheint unten rechts der Hinweis **Datenschutz-Check**. **Details** öffnet den Bericht.
- **Auf der Kachel:** Ein rotes Schild-Symbol heißt, dass die Seite einen Tracker einbindet oder vermutlich Material für Lehrkräfte enthält.
- **Unter Versionen:** Die Spalte **Check** zeigt das Ergebnis je Version; ein Klick öffnet den Bericht.
- **Im Reiter Freigaben:** Bei Seiten mit Hinweisen steht dort eine kurze Warnung mit **Details**. Enthält die Seite vermutlich Material für Lehrkräfte, fragt HTMLShare nach, bevor du sie öffentlich ohne Passwort freigibst.

| Etikett | Bedeutung |
| --- | --- |
| **unauffällig** | keine fremden Abrufe, keine fehlenden Dateien |
| **Hinweise** | fremde Anbieter, fehlende Dateien, Speichern im Browser oder ein eigener Abgabe-Code |
| **Achtung** | die Seite bindet einen Tracker ein oder enthält vermutlich Material für Lehrkräfte |
| **nicht geprüft** | die Seite konnte nicht geprüft werden; hochgeladen ist sie trotzdem |

## Was mache ich, wenn der Check etwas meldet?

- **Fremde Anbieter:** Bitte die KI, alles lokal einzubauen – der KI-Prompt verlangt genau das. Bei Schriften hilft eine Systemschrift (`system-ui, sans-serif`) oder die Schriftdatei im ZIP.
- **Fehlende Dateien:** Bilder oder Stile fehlen im Upload. Pack sie mit ins ZIP (siehe [Hochladen](hochladen.md)).
- **Große eingebettete Daten:** Leg große Bilder als eigene Datei ins ZIP, statt sie in die HTML-Datei einzubetten. Das macht die Seite schneller.
- **Speichert Daten im Browser:** Alle Seiten eurer Instanz teilen sich diesen Speicher. Antworten oder Ergebnisse von Schüler:innen gehören dort nicht hin; nutz dafür [Eingaben speichern](eingaben-speichern.md).
- **Material für Lehrkräfte:** HTMLShare gibt so eine Seite beim Hochladen nicht öffentlich frei; der Link funktioniert dann nur für dich. Gib diese Seite nicht an die Klasse weiter. Stell die Freigabe auf privat oder setz ein Passwort, das die Klasse nicht kennt. Für die Klasse lässt du eine eigene Seite ohne Lösungen zu Tests, Notenschlüssel und Klassenübersicht bauen. Ist die Meldung ein Fehlalarm, etwa weil das Wort im Sachtext vorkommt, kannst du sie übergehen.
![Freigabe in Bearbeitung mit der roten Rückfrage „Diese Seite enthält vermutlich Material für Lehrkräfte“ und den Knöpfen „Zurück“ und „Trotzdem öffentlich freigeben“](../bilder/lehrkraefte/ki-4.png)

- **Eigener Abgabe-Code:** Die Seite verpackt Antworten in einen Text, den Schüler:innen dir schicken sollen. Der ist nicht verschlüsselt; wer ihn bekommt, liest alles. Nutz stattdessen [Eingaben speichern](eingaben-speichern.md) in der Stufe „Einsammeln“.
- **Fragt nach dem Namen:** Für ein Arbeitsblatt zum Ausdrucken ist das in Ordnung. Zusammen mit einem Abgabe-Code stehen Name und Antworten lesbar beieinander; dann lass das Namensfeld weg.

> **Hinweis:** Der Check sucht in den Dateien nach Adressen und typischen Begriffen und findet mindestens die genannten. Was ein Skript erst beim Klicken zusammensetzt oder von fremden Servern nachlädt, kann er nicht sehen, und Material für Lehrkräfte erkennt er nur an üblichen Bezeichnungen.
