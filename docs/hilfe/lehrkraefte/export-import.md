---
titel: Export und Import
rolle: lehrkraefte
routen: []
stand: 2026-12-03
oeffentlich: true
---

Mit dem Export lädst du Seiten und Ordner als eine Datei herunter, ein sogenanntes Paket mit der Endung `.htmlshare.zip`. Das Paket lässt sich in ein anderes Konto oder an einer anderen Instanz wieder importieren. So nimmst du Material mit oder gibst es an Kolleg:innen außerhalb eurer Instanz weiter.

**Exportieren** und **Paket / ZIP importieren** stehen in der Voreinstellung nur im Expertenmodus. Siehst du die Einträge nicht, ist die Funktion an eurer Instanz ausgeschaltet oder steht nur im Expertenmodus – siehe [Standard- und Expertenmodus](modus.md).

## Wie exportiere ich Seiten oder Ordner?

- **Eine Seite:** ⋮-Menü der Kachel → **Exportieren**.
- **Ein Ordner mit Inhalt:** ⋮-Menü des Ordners → **Exportieren**.
- **Mehrere auf einmal:** Kacheln oder Ordner anhaken und in der Leiste **Exportieren** wählen.

Der Browser lädt eine Datei `.htmlshare.zip` herunter. Pack sie nicht aus – sie wird als Ganzes wieder importiert.

Hat eine der Seiten ein [Video](videos.md) von dir eingebaut, das nicht in der Auswahl ist, fragt der Browser vorher, ob das Video mit ins Paket soll. Mit **OK** kommt es mit; beim Import zeigt die Seite dann sofort auf die mit importierte Kopie des Videos. Mit **Abbrechen** entsteht das Paket ohne Video, die Seite lädt es weiter aus deiner Freigabe.

## Wie importiere ich ein Paket?

1. Wenn der Inhalt in einem bestimmten Ordner landen soll, wähl links zuerst diesen Ordner.
2. Klick auf den Pfeil neben **Hochladen** → **Paket / ZIP importieren**.
3. Wähl die Datei `.htmlshare.zip`.

Danach meldet HTMLShare, wie viele Seiten in wie vielen Ordnern angelegt wurden. Jede importierte Seite ist eine eigene Kopie mit eigenem, öffentlichem Link. Prüf unter [Freigaben](freigaben.md), ob das so bleiben soll.

## Kann ich auch ein gewöhnliches ZIP mit Ordnern importieren?

Ja, über denselben Menüpunkt. Bei einem ZIP, das kein HTMLShare-Paket ist, wird jeder Ordner im ZIP ein Ordner im Dashboard und jede HTML-Datei eine eigene Seite. Einträge, die keine HTML-Datei sind, werden übersprungen; die Meldung nennt ihre Zahl.

> **Nicht verwechseln:** Ein ZIP mit `index.html` auf der obersten Ebene, das du über **Hochladen** hochlädst, wird *eine* Seite mit all ihren Dateien (siehe [Hochladen](hochladen.md)). **Paket / ZIP importieren** macht aus einem ZIP dagegen *viele* Seiten.

## Was ist „Links reparieren“?

Verweisen deine Seiten aufeinander, zeigen diese Links nach einem Import, nach dem Annehmen im [Postkorb](postkorb.md) oder nach dem Einspielen einer [Sicherung](sicherung.md) noch auf die ursprünglichen Seiten. Werden die geändert oder gelöscht, landen deine Schüler:innen am falschen Ort oder auf „Seite nicht gefunden“.

HTMLShare zählt solche Links nach dem Import und fragt nach:

![Dialog „Links zwischen den Seiten reparieren?“ mit der Zahl der betroffenen Links und den Knöpfen „Später“ und „Links reparieren“](../bilder/lehrkraefte/export-import-1.png)

1. Klick auf **Links reparieren**. Die Links zeigen danach auf deine eigenen Kopien.
2. Die Meldung nennt, wie viele Links in wie vielen Seiten repariert wurden.

Jede betroffene Seite bekommt dafür eine neue Version. Das Original holst du unter [Versionen](versionen.md) jederzeit zurück. Es wird nie etwas ohne deinen Klick umgeschrieben.

Hast du **Später** gewählt, findest du **Links reparieren (…) …** im ⋮-Menü der Seite oder des Ordners, solange es reparierbare Links gibt. Die Zahl in Klammern nennt, wie viele es sind.

## Was wird nicht repariert?

- Links auf Seiten, die nicht mit importiert oder mitgeschickt wurden,
- Links auf Ordner,
- die Dateien von SCORM-Paketen,
- Links auf deine Seiten, die keine öffentliche Freigabe haben. Die Meldung weist darauf hin: Gib die Zielseite frei und repariere dann erneut.

## Paket, Sicherung, Postkorb – was nehme ich wann?

| Ziel | Werkzeug |
| --- | --- |
| Einzelne Seiten oder Ordner an Kolleg:innen derselben Instanz geben | [Postkorb](postkorb.md) |
| Einzelne Seiten oder Ordner in ein anderes Konto oder an eine andere Instanz mitnehmen | Paket exportieren und importieren |
| Das ganze Konto samt Freigaben und Tags sichern oder umziehen | [Sicherung](sicherung.md) |

Eine Sicherung des Kontos lässt sich hier nicht importieren. Wählst du versehentlich eine Sicherungsdatei, bietet HTMLShare an, ins Profil zu **Sicherung einspielen** zu wechseln.
