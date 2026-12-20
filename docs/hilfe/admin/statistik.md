---
titel: Statistik
rolle: admin
routen: ["/admin/statistik"]
nur_superadmin: false
stand: 2026-12-20
---

Unter Admin → **Statistik** siehst du, wie stark die Instanz genutzt wird: wie oft Seiten aufgerufen werden, wie viel sie ausliefern, wie viel hochgeladen wird und was im Hintergrund läuft. Damit erkennst du früh, wenn eine Gruppe oder ein Konto ungewöhnlich viel Last erzeugt, und kannst Grenzen setzen.

Die Zahlen zeigen die Last auf der Instanz. Sie sind nicht dafür gedacht, die Arbeit einzelner Lehrkräfte zu bewerten.

## Wer was sieht

| Rolle | Sieht |
|---|---|
| Superadmin | die ganze Instanz mit einer Zeile je Gruppe; nach Wahl eine Gruppe mit einer Zeile je Konto |
| Admin | nur die eigene Gruppe mit einer Zeile je Konto |

Ohne [Gruppen](gruppen.md) ist alles eine Gruppe: Auch ein Admin sieht dann die ganze Instanz.

Dafür braucht das Konto das Recht **Statistik: Last und Traffic der Gruppe ansehen**. Admins haben es in der Vorgabe. Ein Superadmin kann es einer Gruppe unter Gruppen → **Regeln** nehmen.

## Zeiträume und Graphen

Oben wählst du den Zeitraum: **24 Stunden**, **7 Tage**, **30 Tage** oder **12 Monate**. Darunter stehen die Summen als Kacheln:

| Kachel | Bedeutung |
|---|---|
| Aufrufe | wie oft freigegebene Seiten geöffnet wurden |
| Traffic | wie viele MB die Seiten ausgeliefert haben, mit Bildern, Videos und anderen Dateien |
| Uploads | wie viele MB hochgeladen wurden |
| Speicher (jetzt) | belegter Speicher im Moment |
| Mails | verschickte Mails |
| Video-Umwandlung | Minuten, die die Umwandlung gearbeitet hat |
| Renderer-Läufe | erzeugte Vorschaubilder und Vorschauen der Linksammlung |
| KI- und API-Anfragen | Anfragen mit einem Token, zum Beispiel vom KI-Assistenten |
| Erreichte Grenzen | wie oft eine Traffic-Grenze in diesem Monat erreicht wurde |

Drei Graphen zeigen den Verlauf: „Aufrufe und Traffic“, „Uploads und Speicher“ und „Arbeit im Hintergrund“. In der Ansicht der Instanz trennt der Traffic-Graph die fünf größten Gruppen, der Rest heißt „übrige“. Unter jedem Graphen klappt „Als Tabelle“ dieselben Zahlen auf.

Die Tabelle darunter lässt sich nach jeder Spalte sortieren, vorgegeben ist der Traffic. Bei einem Konto zeigt **Seiten** die zehn meistgenutzten Seiten im Zeitraum, mit Aufrufen und MB. Besucher sieht niemand.

Bei 24 Stunden zählen die Zeilen je Konto seit gestern 0 Uhr, weil die App Stunden nur je Gruppe festhält.

## Wie gezählt wird

- Die App zählt im Arbeitsspeicher und schreibt die Zahlen jede Minute in die Datenbank. Neue Aufrufe erscheinen deshalb mit bis zu einer Minute Verzögerung.
- Gezählt wird nur die Auslieferung über die Seiten-Adresse. Wenn du oder die Lehrkraft eine Seite in der Vorschau öffnet, zählt das nicht.
- Lädt ein Browser nur einen Teil einer Datei (zum Beispiel beim Spulen in einem Video), zählt nur dieser Teil.
- Gehört ein Konto zu einer anderen Gruppe, zählen neue Zahlen ab dann für die neue Gruppe. Alte Zahlen bleiben bei der alten.

## Traffic-Grenze

Damit eine einzelne Seite nicht den ganzen Server auslastet, kannst du den Traffic je Monat begrenzen. Die Grenzen stehen bei den anderen Zugriffsgrenzen:

- für die Instanz unter Admin → **Einstellungen**, Reiter **Speicher und Grenzen**, Karte **Zugriffsgrenzen** → „Traffic je Monat“ (nur Superadmin),
- für eine Gruppe unter Gruppen → **Einstellungen** → „Zugriffsgrenzen“ (nur Superadmin).

| Einstellung | Bedeutung |
|---|---|
| Traffic je Konto und Monat (MB) | Grenze für jedes Konto; 0 = keine Grenze |
| Traffic je Gruppe und Monat (MB) | Grenze für alle Konten einer Gruppe zusammen; 0 = keine Grenze |
| An der Traffic-Grenze bremsen | aus: nur warnen; an: Seiten über der Grenze zeigen bis Monatsende einen Hinweis |

Bei 80 % und bei 100 % geht einmal im Monat eine Mail an die Admins der Gruppe und an die Superadmins. Die Lehrkraft bekommt keine Mail; was zu tun ist, entscheidet ihr.

Ist die Bremse an und die Grenze erreicht, zeigen die Seiten des Kontos (oder der Gruppe) mit Status 503 den Hinweis „Diesen Monat stark genutzt“. Anmeldung, Dashboard und Hilfe sind nie gebremst. Am Monatsersten oder sobald du die Grenze anhebst, laufen die Seiten innerhalb einer Minute wieder.

## Wie lange die Zahlen bleiben

| Was | Frist |
|---|---|
| einzelne Aufrufe (mit Prüfwert der IP-Adresse) | 90 Tage |
| Zahlen je Stunde und Gruppe | 8 Tage |
| Zahlen je Tag, Konto und Seite | 13 Monate |

Die Statistik einer Seite, die Lehrkräfte selbst sehen, reicht weiter 365 Tage zurück: Ältere Aufrufe kommen aus den Zahlen je Tag. Mehr dazu unter [Datenschutz](datenschutz.md).
