# ADR 0005 — Eingaben der Schüler:innen speichern: Code statt Konto

Datum: 2026-10-13
Status: **angenommen** (Ebene 1 + 2 freigegeben, ADR 0005) · Beta

## Kontext

Lehrkräfte wünschen sich, dass Eingaben, die Schüler:innen in einer
HTML-Seite machen, nicht nur im Browser des Geräts liegen: das Kind soll auf
einem anderen Gerät weitermachen können (Etappe A), später soll die Lehrkraft
die Eingaben einsehen können (Etappe B).

HTMLShare hatte bis dahin ein klares Versprechen: Schüler:innen haben kein
Konto, und von ihnen fallen keine Daten an (ADR 0001). Die Seiten selbst sind
beliebiges HTML von Lehrkräften und laufen alle im selben Origin `pages.X`.

## Entscheidung

### Ein Code statt eines Kontos

Die App vergibt bei der ersten Eingabe einen Code (8 Zeichen, ohne
verwechselbare Zeichen, 31⁸ ≈ 8,5 · 10¹¹ Möglichkeiten). Wer den Code kennt,
liest und schreibt den Stand. Es gibt keine Namen, keine Klassenlisten, keine
IP-Adressen am Stand. Der Code liegt im `localStorage` des Geräts; auf einem
anderen Gerät tippt das Kind ihn ein oder öffnet seinen persönlichen Link
(`…#hs=CODE`, das Fragment erreicht den Server nie).

Der Code steht im Klartext in der Datenbank. In Etappe B muss die Lehrkraft
ihn sehen, um einen Stand einem Kind zuzuordnen („sag mir deinen Code“); sein
Schutzwert entspricht dem eines Freigabe-Slugs.

### Je Freigabe einschaltbar, im System standardmäßig aus

`page_shares.responses_mode`: `off`, `resume` (Weitermachen, die Lehrkraft
sieht nichts), `collect` (Einsammeln, Etappe B). Darüber steht der
Admin-Schalter `responses_enabled` (Standard aus). Private Freigaben speichern
nie.

Ein Wechsel von `resume` auf `collect` ist nur ohne vorhandene Stände
möglich: Wer unter „Weitermachen“ gespeichert hat, dem hat die Seite zugesagt,
dass niemand mitliest.

### Die App fügt das Skript ein

Die Seiten wissen nichts von der Funktion. Beim Ausliefern setzt die App ein
`<script>`-Tag als erstes Element in den `<head>`; die Datei auf der Platte
bleibt unverändert. Das Skript sichert Formularfelder von selbst und bietet
`HTMLShare.load()/save()/submit()` für Seiten, deren Zustand in JavaScript
steckt. Vorschau (`/pv/`), Owner-Vorschau und der Vorschau-Renderer bekommen
kein Skript.

### Klicks mitschreiben und abspielen (Nachtrag 2026-10-13)

Der erste Praxistest zeigte: Die meisten Unterrichtsseiten haben keine
Formularfelder, sondern Knöpfe, und halten Punkte und Fortschritt nur in
Variablen ihres Skripts. Das eingefügte Skript kann diesen Zustand nicht
lesen — aber es kann ihn **wiederherstellen lassen**: Es schreibt mit, welche
Knöpfe das Kind in welcher Reihenfolge drückt, und drückt sie beim nächsten
Öffnen noch einmal. Die Seite rechnet dabei selbst.

Dafür greift das Skript tiefer in die Seite ein als vorher, und zwar bevor
deren eigene Skripte laufen:

- **`Math.random` liefert je Kind dieselbe Folge** (Startwert im Stand und im
  `localStorage`). Sonst passten die Klicks nicht zu gemischten Antworten. Neue
  Aufgaben gibt es über „Von vorn beginnen“ in der Marke.
- **Einmalige `setTimeout`-Wartezeiten bis 5 s werden beim Abspielen vorgespult**,
  sonst dauerte es bei Seiten mit Pause vor der nächsten Frage zu lange oder träfe
  den falschen Knopf.
- **`confirm`/`prompt` werden mitgeschrieben** und beim Abspielen wieder
  beantwortet; `alert`, `window.open` und Ton sind währenddessen stumm.
- **Die Seite ist gesperrt, bis der Stand steht** (und in der Lehrkraft-Ansicht
  dauerhaft).

Knöpfe werden am sichtbaren Text wiedererkannt, nicht an der Stelle. Passt einer
nicht, bricht das Abspielen ab und behält nur den Teil, der geklappt hat — lieber
ein halber Stand als ein falscher. Ein Klick, der die Seite neu lädt („Neu
starten“), leert die Folge; Safari meldet das Neuladen erst nach dem Klick, deshalb
wartet das Abspielen nach jedem Knopf beim ersten Mal kurz ab, und als Notbremse
wird die Folge verworfen, wenn die Seite dreimal hintereinander direkt nach dem
Abspielen neu lädt.

Abschaltbar je Seite (`<meta name="htmlshare-clicks" content="off">`) und von
selbst aus, sobald die Seite `HTMLShare.load()`/`save()` benutzt. Felder ohne
`name` und `id` werden nach ihrer Reihenfolge gesichert (`~textarea:0`).

Geprüft wird das nicht mit pytest, sondern in echten Browsern:
`scripts/e2e/responses_e2e.py` (Chromium, WebKit, Firefox).

### Schnittstelle unter `/p/{slug}/_hs/`

Im selben Origin und unterhalb des Seitenpfads, damit das Passwort-Cookie
einer Freigabe (Pfad `/p/{slug}`) weiter greift. Der Code reist im Kopf
`X-HS-Code`, nicht in einem Cookie — damit gibt es keinen CSRF-Vektor, und der
eigene Kopf erzwingt bei fremden Origins einen Preflight, den die App nicht
beantwortet. `_hs` ist als Ordnername in Bündeln gesperrt.

### Grenzen gegen Missbrauch

Der Endpunkt ist anonym beschreibbar. Eine ganze Klasse kommt aber von einer
IP-Adresse (Schul-NAT), deshalb:

| Vorgang | Grenze | Schlüssel |
|---|---|---|
| Code anlegen | 120 je Stunde | IP |
| Schreiben | 30 je Minute | Freigabe + Code |
| Lesen | 300 je 5 Minuten | IP |
| unbekannter Code | 20 je 5 Minuten, danach 429 | IP |

Dazu 64 KB je Stand und 300 Stände je Freigabe (einstellbar). Die Zähler
liegen im Prozess (`limits`, kommt mit slowapi); bei einem Neustart beginnen
sie neu, was bei einem Uvicorn-Prozess genügt.

### Löschen

Stände verfallen 90 Tage nach der letzten Änderung (einstellbar), gehen mit
der Freigabe und können von der Besitzerin jederzeit gelöscht werden. Export,
Paket, Postkorb und Import nehmen weder Schalter noch Stände mit.

### Einsicht

Nur die Besitzerin der Freigabe, nur mit Browser-Anmeldung. Admins bekommen
404, API-Tokens 403.

## Bewusst in Kauf genommen

- **Gemeinsamer Origin.** Das Skript einer Seite von Lehrkraft X kann den
  `localStorage` lesen, in dem der Code für eine Seite von Lehrkraft Y liegt,
  und damit deren Schnittstelle aufrufen. Das galt für lokal gespeicherte
  Stände schon immer. Bei eingeladenen Kolleg:innen vertretbar; sauber lösen
  würde es nur eine Subdomain je Freigabe (Wildcard-Zertifikat).
  **Nachtrag 17.12.2026 (Gruppen, ADR 0010):** Auf einer Instanz mit mehreren
  Schulen sind die anderen Lehrkräfte keine Kolleg:innen mehr; der Ursprung
  wird trotzdem weiter geteilt (Befund B-02 im Isolationstest, Entscheidung:
  hinnehmen). Begründung: Der Angriff braucht ein Konto mit Namen, das
  absichtlich ein Skript hochlädt (Verstoß gegen § 3 e und § 4 der
  Nutzungsbedingungen, Upload dem Konto zugeordnet, Seite sperrbar), dazu
  dasselbe Gerät, auf dem ein Kind vorher eine Seite der anderen Schule mit
  gespeicherten Eingaben genutzt hat. Erreichbar ist dann der Stand eines
  Kindes zu einer Freigabe, keine Anmeldung und kein Konto. Eine Subdomain
  je Gruppe oder je Freigabe kostet Wildcard-Zertifikat, DNS- und
  Proxy-Umbau auf jeder Instanz und steht dazu nicht im Verhältnis. Neu
  bewerten bei einem Vorfall, bei Konten ohne Einladung oder wenn Eingaben
  mit Noten oder Gesundheitsdaten genutzt werden.
- **Wer den Code hat, hat den Stand.** Ein abgeschriebener oder
  weitergegebener Code öffnet die Eingaben. Es gibt keinen zweiten Faktor.
- **Abspielen ist eine Annäherung.** Ziehen und Ablegen, Zeichnen,
  Tastatur-Spiele, Zeitmessung, Zufall aus der Uhrzeit und nachgeladene Inhalte
  lassen sich so nicht wiederherstellen; solche Seiten brauchen die
  ausdrückliche Schnittstelle. Töne und Animationen laufen beim Abspielen
  erneut ab, und eine Seite, die bei einem Klick etwas an einen fremden Server
  schickt, täte das noch einmal.
- **Das Skript verändert die Laufzeit der Seite** (`Math.random`, `setTimeout`,
  Meldefenster). Das gilt nur für Freigaben, die speichern.
- **Letzter Schreiber gewinnt.** Zwei Geräte gleichzeitig mit demselben Code
  überschreiben sich.
- **Datenschutz.** Auch ohne Namen sind es Eingaben Minderjähriger, und
  Freitextfelder können alles enthalten. Deshalb der Admin-Schalter, die kurze
  Frist und der Hinweis an die Lehrkraft; die Freigabe durch die
  Datenschutzbeauftragte bleibt Sache der Schule (`docs/datenschutz.md`).

## Verworfen

| Alternative | Warum nicht |
|---|---|
| Schüler-Konten / IServ-Anmeldung für Schüler:innen | personenbezogene Konten Minderjähriger, widerspricht ADR 0001 |
| Namensfeld oder vorbereitete Code-Liste | Namen auf dem Server; zunächst bewusst nur der anonyme Code |
| Cookie statt Code im Kopf | `pages.X` soll cookie-frei bleiben; in eingebetteten Seiten ohnehin gesperrt |
| Eigene Bibliothek, die Lehrkräfte einbinden müssen | bestehende Seiten liefen nicht ohne Umbau |
| `localStorage` der Seiten spiegeln | Schlüssel aller Seiten liegen im selben Origin durcheinander |
