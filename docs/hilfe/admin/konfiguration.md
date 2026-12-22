---
titel: Konfiguration
rolle: admin
routen: ["/admin/settings", "/admin/system"]
nur_superadmin: false
stand: 2026-12-22
---

Alle Einstellungen der Instanz stehen auf einer Seite: Admin → **Einstellungen**. Die Seite hat sieben Reiter: **Allgemein**, **Anmeldung und Konten**, **Funktionen**, **Speicher und Grenzen**, **Mail**, **Sicherung und Fristen** sowie **API und KI**. Jede Karte hat ihren eigenen Knopf zum Speichern. Nach dem Speichern erscheint oben kurz „Gespeichert.“

Die Adresse merkt sich den Reiter, zum Beispiel `/admin/settings?reiter=grenzen`. So kannst du einen Reiter als Lesezeichen ablegen oder weitergeben. Ein Link auf eine Karte, etwa `/admin/settings#zugriffsgrenzen`, öffnet gleich den passenden Reiter. Die frühere Seite **System** gibt es nicht mehr; `/admin/system` führt hierher.

## Wer darf was ändern?

Admins sehen die Karten, die ihnen gehören. Superadmins sehen zusätzlich die Karten mit dem Abzeichen **nur Superadmin**; das sind die Karten der früheren Seite „System“. Ein Reiter, in dem du keine Karte siehst, fehlt ganz. Als Admin siehst du deshalb zum Beispiel den Reiter **Mail** nicht.

In den Karten für Admins sind einzelne Felder und Schalter für Admins ausgegraut oder gar nicht sichtbar. Der Hinweis dazu lautet „Ausgegraute Felder stellt ein Superadmin ein.“ Die Regel dahinter: Admins ändern Werte und Fristen, Superadmins schalten ganze Funktionen ein und aus und hinterlegen Adressen und Zugangsdaten.

| Karte | Admin ändert | nur Superadmin |
|---|---|---|
| Branding & Subdomains | App-Name, Akzentfarbe | App-Subdomain, Page-Subdomain |
| Kontakt der Administration | Name und E-Mail | – |
| Anmeldung über IServ | Zugelassene IServ-Rollen und -Gruppen, automatisches Anlegen | IServ-Adresse, Client-ID, Client-Secret, Einschalten |
| Versand an Kolleg:innen (Postkorb) | Abholfrist, Höchstzahlen | Schalter „Senden an Kolleg:innen erlauben“ |
| Eingaben speichern | Aufbewahrung in Tagen | Schalter, Höchstzahl und Größe der Stände |
| Registrierung & Startseite | Speicher neuer Konten, Infoseite, Impressum, Datenschutz | Schalter „Selbstregistrierung per Einladungscode erlauben“ |

Alle übrigen Karten ohne Abzeichen ändern Admins vollständig.

> **Mit Gruppen:** Sind [Gruppen](gruppen.md) eingeschaltet, sehen Admins einer Gruppe die Seite „Einstellungen“ nicht. Was für alle Gruppen gilt, stellen dann nur Superadmins ein. Jede Gruppe kann von den Vorgaben abweichen; das steht oben auf der Seite als Hinweis mit dem Weg zu Admin → **Gruppen** → „Einstellungen“.

Ganz oben auf der Seite stehen drei Kennzahlen: **Benutzer**, **Seiten** und **belegter Speicher**.

![Seite „Einstellungen“ mit den drei Kennzahlen Benutzer, Seiten und belegter Speicher und den ersten Karten](../bilder/admin/konfiguration-1.png)

## Reiter „Allgemein“

### App-Icon

Das Icon erscheint im Browser-Tab, in der Navigation und auf dem Startbildschirm, wenn jemand die App dort ablegt.

1. Wähle über das Dateifeld ein quadratisches PNG aus (am besten 512 × 512 Pixel, höchstens 5 MB).
2. Klicke auf **Icon hochladen**.
3. Mit **Auf Standard zurücksetzen** entfernst du dein Icon wieder.

### Branding & Subdomains

- **App-Name** und **Akzentfarbe** bestimmen Namen und Farbe der Oberfläche.
- **App-Subdomain** und **Page-Subdomain** (nur Superadmin) sind die beiden Adressen der Instanz, zum Beispiel `share.example.org` und `pages.example.org`. Trage nur den Namen ein, ohne `https://`.

Klicke auf **Speichern**. Weicht die App-Subdomain von der Adresse ab, unter der du die App gerade aufrufst, erscheint die Warnung „Adresse weicht ab.“ Nur wenn der neue Name per DNS und Reverse Proxy schon erreichbar ist, klicke auf **Adresse stimmt, trotzdem speichern**.

> **Achtung:** Nach einer Änderung der App-Subdomain liefert die App ihre Oberfläche nur noch unter der neuen Adresse vollständig aus. Richte zuerst DNS und Reverse Proxy ein (siehe [Installation](installation.md)), ändere dann die Adresse.

### Kontakt der Administration

In der Karte **Kontakt der Administration** trägst du ein, an wen sich Lehrkräfte und Admins wenden: eine **E-Mail**-Adresse und freiwillig einen **Namen**. Klicke danach auf **Speichern**. Die Angaben erscheinen an diesen Stellen:

![Karte „Kontakt der Administration“ mit den Feldern „Name (freiwillig)“ und „E-Mail“ und dem Knopf „Speichern“](../bilder/admin/konfiguration-7.png)

- im Hinweis „Admins ernennt nur ein Superadmin. Soll jemand Admin werden, wende dich an …“ in der Benutzerverwaltung,
- in der Meldung, wenn eine Anmeldung über IServ abgelehnt wird. Diese Meldung ist ohne Anmeldung sichtbar, die Angaben sind also öffentlich.
- auf jeder Seite der öffentlichen Hilfe, wenn ein Superadmin sie eingeschaltet hat (siehe unten „Hilfe öffentlich zeigen“). Dort steht: „Du möchtest … ausprobieren? Schreib an …“. Ohne eingetragene E-Mail-Adresse fehlt dieser Satz.

Bleiben die Felder leer, steht dort „die Administration dieser Instanz“ bzw. „der Betreiber dieser Instanz“. Die Karte gibt es auch bei eingeschalteten Gruppen.

### Quellcode (nur Superadmin)

HTMLShare steht unter der GNU AGPL. Wer eine veränderte Fassung als Webdienst betreibt, muss den Nutzer:innen den Quellcode anbieten. Dafür steht im Hilfe-Menü und im Fuß der öffentlichen Hilfe der Link „Quellcode (AGPL)“.

- **Adresse des Quellcodes**: Hast du den Code verändert, trag hier die Adresse deines Quellcodes ein. Nur Adressen mit `https://` sind möglich.
- Ein leeres Feld blendet den Link aus.

Klicke auf **Speichern**.

### Hilfe und Erklärvideo

Die Hilfethemen und Videos sehen alle angemeldeten Konten über das Fragezeichen oben rechts unter „Alle Hilfethemen“. Mit dem Schalter **Videos für Lehrkräfte öffentlich zeigen** sind die drei Videos für Lehrkräfte zusätzlich ohne Anmeldung erreichbar, zum Beispiel als Link in einer Infomail: der Überblick (`/info/video/lehrkraefte`), „Seite mit KI bauen“ (`/info/video/lehrkraefte-ki`) und „Mit KI sortieren und aufräumen“ (`/info/video/lehrkraefte-ki-aufraeumen`). Die Adressen stehen nach dem Einschalten unter dem Schalter. Das Video für die Administration bleibt immer hinter der Anmeldung. Klicke auf **Speichern**.

Ob auch die Hilfeseiten für Lehrkräfte ohne Anmeldung lesbar sind, entscheidet ein Superadmin in der Karte darunter (siehe „Hilfe öffentlich zeigen“). Beide Schalter sind unabhängig voneinander. Die öffentliche Hilfe zeigt die Videos nur, wenn **Videos für Lehrkräfte öffentlich zeigen** an ist.

### Hilfe öffentlich zeigen (nur Superadmin)

Mit dem Schalter **Hilfe für Lehrkräfte öffentlich zeigen** ist die Hilfe für Lehrkräfte ohne Anmeldung lesbar, zum Beispiel für Kolleg:innen, die HTMLShare noch nicht kennen. Auch Suchmaschinen finden die Seiten dann. Die Vorgabe ist aus.

![Karte „Hilfe öffentlich zeigen“ im Reiter „Allgemein“ mit dem Schalter „Hilfe für Lehrkräfte öffentlich zeigen“, der Adresse der öffentlichen Hilfe und der Zahl der Hilfeseiten, die dazugehören](../bilder/admin/konfiguration-10.png)

**Was öffentlich wird**

- die Übersicht unter `/info/hilfe` und die einzelnen Hilfeseiten für Lehrkräfte unter `/info/hilfe/<seite>`, mit ihren Bildern,
- die Videos für Lehrkräfte, aber nur, wenn zusätzlich **Videos für Lehrkräfte öffentlich zeigen** an ist (Karte „Hilfe und Erklärvideo“ im selben Reiter),
- eine Liste der öffentlichen Hilfeseiten für Suchmaschinen unter `/sitemap.xml`.

**Was nie öffentlich wird**

- die Hilfe für die Administration und ihre Videos,
- die Neuigkeiten, der Rundgang, der Kurzüberblick und der KI-Prompt,
- Seiten, Freigaben und Konten der Lehrkräfte.

![Öffentliche Hilfe ohne Anmeldung: schmaler Kopf mit „Anmelden“, Einleitung, Hinweis „Du liest die Hilfe ohne Anmeldung“ und die Liste der Hilfeseiten](../bilder/admin/konfiguration-11.png)

**So schaltest du ein**

1. Trage im Reiter **Anmeldung und Konten**, Karte „Registrierung & Startseite“, **Impressum** und **Datenschutz** ein. Ohne beide Texte lässt sich der Schalter nicht einschalten; die Karte zeigt dann einen gelben Hinweis.
2. Ergänze die Datenschutzerklärung der Instanz um die öffentliche Hilfe (siehe [Datenschutz](datenschutz.md)).
3. Prüfe im Reiter **Allgemein** die Karte **Kontakt der Administration**. Steht dort eine E-Mail-Adresse, erscheint sie mit dem Namen auf jeder öffentlichen Hilfeseite.
4. Schalte **Hilfe für Lehrkräfte öffentlich zeigen** ein und klicke auf **Speichern**. Unter dem Schalter steht die Adresse zum Weitergeben.

**Was du wissen solltest**

- **Ausgeschaltete Funktionen fehlen.** Eine Hilfeseite erscheint nur, wenn ihre Funktion an der Instanz eingeschaltet ist. Das betrifft API-Tokens, Eingaben speichern, Feedback, Linksammlung, Postkorb, SCORM-Pakete, Sicherung und Videos. Die Karte zeigt, wie viele Seiten gerade dazugehören und welche fehlen. Schaltest du eine Funktion später ein oder aus, folgt die öffentliche Hilfe sofort. Abweichungen einzelner Gruppen spielen dafür keine Rolle; es zählt der Wert der Instanz.
- **Fehlt ein Rechtstext, ruht die Hilfe.** Leert später jemand das Impressum oder den Datenschutz, antworten alle öffentlichen Hilfeseiten mit „nicht gefunden“, bis der Text wieder da ist. Der Schalter bleibt dabei an.
- **Verweise führen nicht hinter die Anmeldung.** In der öffentlichen Fassung zeigen Verweise nur auf andere öffentliche Hilfeseiten. Was dort nicht öffentlich ist, steht als normaler Text da. Oben auf jeder Seite steht ein Hinweis, dass die beschriebenen Knöpfe erst nach der Anmeldung zu sehen sind.
- **Kein Cookie.** Beim Lesen der öffentlichen Hilfe setzt die App kein Cookie.
- **Zwischenspeicher.** Browser und Proxys dürfen die Seiten fünf Minuten vorhalten, Bilder und Videos einen Tag. Nach dem Ausschalten kann eine Seite deshalb noch bis zu fünf Minuten lang erscheinen.
- **Wer findet die Hilfe?** Solange sie öffentlich ist, steht auf der Anmeldeseite unten und auf der Infoseite oben der Verweis **Hilfe**. Angemeldete sehen in den Hilfethemen die Zeile „Diese Hilfe ist auch ohne Anmeldung lesbar“ mit der Adresse.
- **Nur Superadmins** sehen und ändern den Schalter. Je Gruppe lässt er sich nicht einstellen. Jede Änderung steht im [Audit-Log](audit-log.md).

## Reiter „Anmeldung und Konten“

### Registrierung & Startseite

- **Selbstregistrierung per Einladungscode erlauben** (nur Superadmin): Personen legen sich mit einem Code selbst ein Konto an. Siehe [Einladungscodes](einladungscodes.md).
- **Speicher neuer Konten (MB, vorbelegt)**: der Wert, der beim Anlegen einer Einladung vorgeschlagen wird.
- **Infoseite statt Anmeldeseite zeigen** und **Seite für die Infoseite**: Besucher ohne Anmeldung sehen auf der Startseite eine deiner öffentlichen Seiten, darüber „Anmelden“. Zur Auswahl stehen deine öffentlichen Freigaben ohne Passwort. Wird die Seite privat oder gelöscht, erscheint wieder die Anmeldeseite.
- **Impressum** und **Datenschutz**: reiner Text, Absätze bleiben erhalten. Die Texte erscheinen unter `/impressum` und `/datenschutz` und als Link auf der Anmeldeseite und im Hilfe-Menü. Ein leeres Feld heißt: keine Seite und kein Link.

### Anmeldung über IServ

Lehrkräfte können sich zusätzlich über das IServ der Schule anmelden. Die Anmeldung mit E-Mail und Passwort bleibt daneben erhalten.

> **Mit Gruppen:** Sind [Gruppen](gruppen.md) eingeschaltet, hat jede Gruppe ihren eigenen IServ. Die Karte zeigt dann nur den Hinweis, dass IServ je Gruppe eingestellt wird: unter Admin → **Gruppen** → **IServ**. Die bisherigen Werte stehen dort an der Standardgruppe.

Ohne Gruppen gilt: Der Status oben in der Karte zeigt **aktiv**, **konfiguriert, ausgeschaltet** oder **nicht konfiguriert**.

**Einrichten (nur Superadmin):**

> **IServer im internen Netz:** Die App ruft eine IServ-Adresse nur ab, wenn sie ins öffentliche Internet zeigt und mit `https://` auf dem üblichen Port erreichbar ist. Das schützt davor, dass jemand über das Adressfeld Rechner im internen Netz abfragen lässt. Steht ein IServ nur intern, trag seinen Hostnamen (ohne `https://`, einen je Zeile) in dieser Karte unter **IServer im internen Netz (Ausnahmeliste)** ein und speichere mit **IServ-Einstellungen speichern**. Die Liste gilt für alle Gruppen und ist anfangs leer.

1. Lege in IServ unter *Verwaltung → System → Single-Sign-on → OAuth-Clients* einen Client an. Die nötigen Angaben stehen unten in der Karte unter „Was in IServ einzutragen ist“: **Weiterleitungs-URI** (mit **kopieren** übernehmen), **Scopes**, **Grant-Typ** (nur „Autorisierungs-Code“), **Vertrauenswürdig** (Ja) und **Gruppen / Rollen** (auf das Kollegium beschränken). Die Weiterleitungs-URI muss in IServ exakt so stehen. Client-ID und Client-Geheimnis zeigt IServ erst nach dem Speichern, auf der Seite des Clients. Alle Schritte im IServ mit Bildern und Video: [IServ für die eigene Gruppe einrichten](iserv-einrichten.md).
2. Trage in HTMLShare **IServ-Adresse** (mit `https://`, ohne Pfad), **Client-ID** und **Client-Secret** ein.
3. Klicke auf **IServ-Einstellungen speichern**, dann auf **Verbindung prüfen**. Die Prüfung meldet Probleme mit Adresse, Erreichbarkeit und Scopes im Klartext, ohne eine Anmeldung auszulösen.
4. Schalte erst danach **Anmeldung über IServ einschalten** ein und speichere erneut. Auf der Anmeldeseite erscheint dann der IServ-Knopf.

**Im Alltag (Admin):**

- **Zugelassene IServ-Rollen und -Gruppen**: Liste von Wörtern, Vorgabe `lehrer`, `teacher`, `kollegium`. Ein IServ-Konto ist zugelassen, wenn der Name einer seiner Rollen oder Gruppen eines dieser Wörter enthält („lehrer“ trifft also auch „Lehrerrat“). Mit **Hinzufügen** schaltest du weitere Rollen frei, zum Beispiel `mitarbeiter`; das Kreuz entfernt einen Eintrag. Mindestens ein Eintrag bleibt, höchstens 20 sind möglich. Gespeichert wird erst mit **IServ-Einstellungen speichern**.
- **Zugelassene Personen ohne Konto automatisch anlegen**: Wer eine zugelassene Rolle oder Gruppe mitbringt, bekommt beim ersten Anmelden ein Konto. Alle bekommen dieselbe Rolle: Lehrkraft. Admin-Rechte vergibt IServ nie.
- **Kontakt der Administration**: steht in einer eigenen Karte im Reiter **Allgemein**, siehe oben.

![Karte „Anmeldung über IServ“ mit der Liste „Zugelassene IServ-Rollen und -Gruppen“ (lehrer, teacher, kollegium) und dem Schalter „Zugelassene Personen ohne Konto automatisch anlegen“](../bilder/admin/konfiguration-4.png)

**Zwei Stellen entscheiden, wer hineinkommt.** Zuerst prüft IServ selbst: Ist der OAuth-Client dort auf bestimmte Rollen oder Gruppen beschränkt, weist IServ alle anderen ab, bevor sie HTMLShare erreichen. Danach prüft HTMLShare die Liste oben. Eine neue Rolle muss deshalb an beiden Stellen freigegeben sein.

Wer schon ein Konto hat, verknüpft es im eigenen Profil mit IServ (siehe [Profil](../lehrkraefte/profil.md)). Automatisch verknüpft wird nie.

### Zwei-Faktor-Anmeldung (Admin-Bereich, nur Superadmin)

Wer den Admin-Bereich betritt, bestätigt das mit einem Code aus einer Authenticator-App (einer App auf dem Handy, die alle 30 Sekunden einen neuen sechsstelligen Code anzeigt). Die Anmeldung selbst bleibt unverändert; Lehrkräfte sind nicht betroffen.

![Karte „Zwei-Faktor-Anmeldung (Admin-Bereich)“ im Reiter „Anmeldung und Konten“ mit den Richtlinien für Admins und Superadmins](../bilder/admin/konfiguration-2.png)

Richtlinie für Admins:

- **Aus**: keine Abfrage.
- **Freiwillig für Admins**: Wer die Zwei-Faktor-Anmeldung im Profil eingerichtet hat, wird gefragt. Einzelnen Konten kannst du sie in der Benutzerverwaltung zur Pflicht machen.
- **Pflicht für alle Admins**: Ohne Einrichtung kommt kein Admin mehr in den Admin-Bereich.

Darunter stellst du die **Richtlinie für Superadmins** getrennt ein (Aus, Freiwillig, Pflicht). Updates und das Ernennen von Superadmins verlangen den Code immer, unabhängig von der Richtlinie.

**Bestätigung gilt (Minuten, gleitend)**: Nach einer Bestätigung fragt die App so lange nicht erneut, wie du im Admin-Bereich arbeitest (5 bis 480 Minuten, Vorgabe 30).

So gehst du vor:

1. Richte zuerst selbst die Zwei-Faktor-Anmeldung ein: Konto-Menü → **Profil** → Karte „Zwei-Faktor-Anmeldung“ → **Einrichten**, QR-Code mit der App scannen, Code eintragen, **Bestätigen**. Solange das fehlt, zeigt die Karte den Hinweis „Richte zuerst selbst die Zwei-Faktor-Anmeldung im Profil ein.“
2. Speichere die **Wiederherstellungscodes** (**Herunterladen (.txt)**) getrennt vom Handy. Jeder Code gilt einmal, falls die App nicht zur Hand ist.
3. Wähle die Richtlinie und klicke auf **Speichern**.

Wie die Abfrage aussieht und wie du ein Konto zurücksetzt, steht unter [Benutzer verwalten](benutzer.md).

### Befristete Konten

Gilt für Konten mit Ablaufdatum (siehe [Einladungscodes](einladungscodes.md) und [Benutzer verwalten](benutzer.md)).

- **Hinweis Tage vorher (1–60)**: So lange vor dem Stichtag erscheinen das rote Banner und die Mail (Vorgabe 14).
- **Löschen nach der Sperre (Tage, 14–365)**: So lange nach der Sperre bleibt ein abgelaufenes Konto mit seinen Seiten und seiner Sicherung erhalten (Vorgabe 90).
- **Zusatztext**: Erscheint im Banner, auf der Seite „Konto abgelaufen“ und in den Mails, zum Beispiel ein Hinweis auf Alternativen oder einen Ansprechpartner. Nur Text, höchstens 1000 Zeichen.

![Karte „Befristete Konten“ mit den Feldern „Hinweis Tage vorher“, „Löschen nach der Sperre“ und „Zusatztext“](../bilder/admin/konfiguration-3.png)

Die Mails zu befristeten Konten gehen unabhängig von der Karte „Ablauf-Erinnerungen“ raus, sobald der Mailversand eingerichtet ist, und lassen sich im Profil nicht abschalten. Ohne Mailversand gibt es nur das Banner und die Seite „Konto abgelaufen“.

### Ablauf-Erinnerungen

Jeden Morgen um 6:30 Uhr bekommt jede Lehrkraft eine Sammelmail, wenn ihre öffentlichen Freigaben oder API-Tokens bald ablaufen.

- **Erinnerungsmails verschicken**
- **Tage vorher (1–60)**

Die Karte ist erst bedienbar, wenn der Mailversand eingerichtet ist („Erst den SMTP-Mailversand einrichten.“). Lehrkräfte können die Mail im Profil abschalten.

## Reiter „Funktionen“

### Versand an Kolleg:innen (Postkorb)

Lehrkräfte schicken Seiten und Ordner an andere Konten; die Empfänger:innen nehmen eine eigene Kopie an oder lehnen ab (siehe [Postkorb](../lehrkraefte/postkorb.md)).

- **Senden an Kolleg:innen erlauben** (nur Superadmin)
- **Abholfrist (Tage)**, **Max. offene Sendungen pro Person**, **Max. Empfänger:innen pro Sendung**

### Eingaben speichern (Beta)

Lehrkräfte können je Freigabe einschalten, dass Eingaben der Schüler:innen auf dem Server gespeichert werden (siehe [Eingaben speichern](../lehrkraefte/eingaben-speichern.md)).

- **Speichern von Eingaben erlauben** (nur Superadmin). Ausschalten stoppt das Speichern sofort; vorhandene Stände bleiben bis zum Ablauf der Frist liegen.
- **Aufbewahrung nach letzter Änderung (Tage)**: Vorgabe 90.
- **Max. Stände je Freigabe** und **Max. Größe eines Stands (KB)** (nur Superadmin).

> **Achtung:** Mit dieser Funktion entstehen Daten von Schüler:innen. Kläre das Einschalten vorher mit der oder dem Datenschutzbeauftragten. Mehr dazu unter [Datenschutz](datenschutz.md).

### SCORM-Pakete (Beta, nur Superadmin)

- **SCORM-Pakete erlauben**: Lehrkräfte laden Lernmodule als SCORM-Paket hoch (siehe [SCORM](../lehrkraefte/scorm.md)). Ausschalten verhindert neue Pakete; vorhandene bleiben abspielbar.
- **Max. Größe eines Pakets (MB)**: Vorgabe 50. Der Reverse Proxy muss Uploads dieser Größe durchlassen (`client_max_body_size`).

### Linksammlung (nur Superadmin)

Lehrkräfte sammeln Adressen beliebiger Webseiten in einem eigenen Bereich des Dashboards, mit Ordnern und Vorschaubildern (siehe [Linksammlung](../lehrkraefte/linksammlung.md)). Die Sammlung ist privat: Sie wird nicht freigegeben und ist für andere Konten nicht sichtbar.

- **Linksammlung erlauben**: Vorgabe aus, auf Instanzen von vor Version 0.38 an. Für die Vorschaubilder ruft der Server jede gespeicherte Adresse ab; die fremde Seite sieht dabei die Adresse des Servers, nicht die der Lehrkraft. Ergänze vor dem Einschalten die Datenschutzerklärung. Ausschalten blendet den Bereich aus; vorhandene Links bleiben gespeichert und sind nach dem Einschalten wieder da.
- **Links je Konto (höchstens)**: Vorgabe 500, möglich sind 10 bis 5000. Links im Papierkorb zählen nicht mit.
- Wie viele Links ein Konto pro Stunde anlegen darf, steht im Reiter **Speicher und Grenzen** bei den Zugriffsgrenzen unter „Budget je Konto“ (**Neue Links je Konto pro Stunde**, Vorgabe 60). Auch „Vorschaubild neu erzeugen“ und eine geänderte Adresse zählen dazu.

![Karte „Linksammlung“ im Reiter „Funktionen“, rot umrahmt, mit dem Schalter „Linksammlung erlauben“, dem Feld „Links je Konto (höchstens)“ und dem Knopf „Speichern“](../bilder/admin/konfiguration-9.png)

Für das Vorschaubild ruft der Vorschau-Renderer jede Adresse einmal ab. Er erreicht nur Adressen im öffentlichen Internet; Ziele im eigenen Netz, Weiterleitungen dorthin und andere Protokolle als http und https weist er ab. Ohne Renderer zeigen die Kacheln Domain und Symbol. Einzelnen Konten oder Rollen nimmst du die Funktion unter **Berechtigungen** mit dem Recht „Linksammlung“.

### Videos (Beta, nur Superadmin)

- **Videos erlauben**: Lehrkräfte laden kurze Videos als `.mp4` hoch und bauen sie per Einbettcode in ihre Seiten ein (siehe [Videos](../lehrkraefte/videos.md)). Nach dem Update aus. Ausschalten verhindert neue Videos; vorhandene laufen weiter.
- **Max. Größe eines Videos (MB)**: Vorgabe 20, höchstens 100. Der Reverse Proxy muss Uploads dieser Größe durchlassen (`client_max_body_size`). Mit Umwandlung ist das die Grenze für das fertige Video.
- Videos zählen ins Speicherkontingent des Kontos. Konten aus der Selbstregistrierung haben in der Vorgabe 25 MB; das reicht für ein Video. Heb das Kontingent an, wenn diese Konten Videos nutzen sollen.
- Von einem Video bleibt nur die aktuelle Version auf dem Server. Der Server prüft nicht, was im Video zu sehen ist.
- Ein eingebettetes Video lädt nur aus einer öffentlichen Freigabe ohne Passwort. Wer den Link kennt, kann das Video abrufen. Abrufe von Videos stehen nicht in der Statistik.
- Das Recht **Videos hochladen** lässt sich unter Admin → **Berechtigungen** je Rolle und je Konto entziehen.
- Spielen viele Geräte gleichzeitig ein Video ab, belastet das die Leitung eurer Instanz: 30 Geräte laden bei einem Video von 20 MB bis zu 600 MB.

#### Umwandlung auf dem Server (Beta)

Mit **Videos umwandeln lassen** laden Lehrkräfte auch `.mov` und `.m4v` hoch, etwa vom iPad. Der Server wandelt jedes Video in eine H.264-MP4 um. Vorher wählt die Lehrkraft die Größe, danach wird das Original gelöscht (siehe [Videos](../lehrkraefte/videos.md)). Die Umwandlung läuft im Hintergrund weiter, auch wenn sich die Lehrkraft abmeldet; auf Wunsch kommt eine Mail.

Voraussetzungen:

- **Videos erlauben** ist an.
- Der Dienst `transcoder` läuft, und in der `.env` steht ein `TRANSCODER_TOKEN` (`openssl rand -hex 32`). Fehlt er, zeigt die Karte „Dienst nicht eingerichtet (TRANSCODER_TOKEN)“, und der Schalter bleibt wirkungslos.
- Der Reverse Proxy lässt auf `/api/v1/video-jobs/upload` Originale bis zur eingestellten Größe durch, mit einer Zeitgrenze von 600 s. Für andere Adressen bleibt die bisherige Grenze. Beispiele für Nginx und Nginx Proxy Manager stehen in der Selbsthosting-Anleitung (`docs/selfhosting/02-tls-und-proxy.md`); Caddy braucht nichts.

Einstellungen (nur Superadmins, gelten für die ganze Instanz):

| Feld | Vorgabe | Bereich | Wofür |
|---|---|---|---|
| Max. Größe eines Originals (MB) | 500 | 10–2000 | größtes Video, das hochgeladen werden darf |
| Max. Länge eines Videos (Minuten) | 20 | 1–60 | längere Videos lehnt der Server nach dem Prüfen ab |
| Gleichzeitige Umwandlungen | 1 | 1–4 | weitere Aufträge warten in der Schlange |
| Threads je Umwandlung | 1 | 1–8 | mehr geht schneller, belegt aber mehr Kerne |
| Platz für Originale (MB) | 2000 | 500–20000 | ist er voll, nimmt der Server neue Originale erst wieder an, wenn Platz frei ist |

Die Zeile unter den Feldern zeigt, ob der Dienst erreichbar ist, wie viele Umwandlungen laufen und warten und wie viel Platz die Originale gerade belegen.

Gut zu wissen:

- Eine Umwandlung belegt so viele Kerne, wie **Threads je Umwandlung** sagt, und der Dienst höchstens `TRANSCODER_CPUS` aus der `.env` (Vorgabe 1). Auf einem Server mit 2 Kernen lass beides bei 1, sonst wird die Oberfläche träge. Ein Video von 4 Minuten braucht mit einem Kern grob 4 bis 8 Minuten.
- Je Konto ist höchstens ein Auftrag offen. Wählt eine Lehrkraft binnen 24 Stunden keine Größe, verwirft der Server das Original. Nach einem Fehler bleibt es 24 Stunden für einen neuen Versuch, sonst wird es sofort nach der Umwandlung oder dem Abbrechen gelöscht. Die Auftragszeilen löscht der nächtliche Aufräumlauf 30 Tage nach dem Ende.
- Das Ergebnis zählt ins Speicherkontingent und darf **Max. Größe eines Videos** um bis zu 10 % überschreiten, weil sich die Größe beim Umwandeln nicht aufs Byte treffen lässt.
- Ist der Dienst nicht erreichbar, warten die Aufträge, und die Lehrkräfte sehen „Umwandlung zurzeit gestört“. Läuft er wieder, geht es von selbst weiter. Startet der Dienst während einer Umwandlung neu, beginnt sie von vorn (höchstens dreimal).
- Je Gruppe lässt sich die Umwandlung unter Admin → **Gruppen** → Einstellungen → **Videos** abschalten. Einzelnen Konten oder Rollen nimmst du sie unter **Berechtigungen** mit dem Recht „Videos umwandeln lassen“.
- Die Mails „Video fertig“ und „Video gescheitert“ zählen zu den Mail-Grenzen der Instanz.

### YouTube-Videos (Beta, nur Superadmin)

- **YouTube-Videos teilen erlauben**: Lehrkräfte machen aus einer YouTube-Adresse eine eigene Seite (siehe [YouTube-Videos teilen](../lehrkraefte/youtube.md)). Vorgabe aus. Ausschalten verhindert neue YouTube-Seiten; vorhandene laufen weiter.
- Schüler:innen sehen zuerst Titel und Startbild von eurem Server. YouTube (Google) lädt erst nach dem Klick auf **Abspielen** oder wenn es auf dem Gerät dauerhaft erlaubt ist. Werbung kann YouTube danach trotzdem zeigen.
- Titel und Startbild holt der Server einmal beim Anlegen von YouTube. Ergänze vor dem Einschalten die Datenschutzerklärung; eine Vorlage steht unter [Datenschutz](datenschutz.md).
- Je Gruppe lässt sich die Funktion abschalten. Das Recht **YouTube-Videos teilen** lässt sich unter Admin → **Berechtigungen** je Rolle und je Konto entziehen.

**Offline vorhalten** (Beta): Lehrkräfte lassen ein Video einmal vom Server herunterladen. Schüler:innen sehen es danach von eurer Instanz, ohne YouTube (siehe [Offline vorhalten](../lehrkraefte/youtube.md#offline-vorhalten)).

- Nötig sind die Video-Umwandlung (Abschnitt **Videos** oben) und der Abrufdienst `ytfetch`. Den richtet der Betreiber des Servers ein (Compose-Profil `youtube-offline`, Kennwort `YTFETCH_TOKEN`). Die Karte zeigt, ob er erreichbar ist und welche Version von `yt-dlp` läuft.
- **Offline vorhalten erlauben**: Vorgabe aus, je Gruppe abschaltbar. Das Recht **YouTube-Videos offline vorhalten** lässt sich unter Admin → **Berechtigungen** je Rolle und je Konto entziehen.
- **Max. Länge eines YouTube-Videos** (Vorgabe 60 Minuten) und **Max. Größe eines Downloads** (Vorgabe 1500 MB) begrenzen, was der Server holt. Länger als die Grenze der Umwandlung darf auch ein Ausschnitt nicht sein.
- Vor jedem Auftrag bestätigt die Lehrkraft, dass sie das Video so nutzen darf (eigenes Video, Erlaubnis, freie Lizenz). Das steht im [Audit-Protokoll](audit-log.md) als `youtube.offline_confirmed`.
- **Rechtlich verantwortlich ist, wer den Schalter einschaltet.** Die Nutzungsbedingungen von YouTube verbieten das Herunterladen ohne Erlaubnis der Rechteinhaber. Ergänzt die Datenschutzerklärung (Vorlage unter [Datenschutz](datenschutz.md)).
- YouTube verlangt von Servern in Rechenzentren öfter eine Bestätigung. HTMLShare umgeht das nicht; der Auftrag scheitert dann, und die Seite bleibt verlinkt.

### Mein Wissen (Wissensspeicher)

Lehrkräfte legen Hausregeln, Wissen zu Seitenarten und Vorlagen ab, die jede KI liest, die sie mit ihrem Konto verbinden (siehe [Mein Wissen](../lehrkraefte/mein-wissen.md)). Das Wissen bleibt auf eurer Instanz, nicht beim Anbieter der KI.

Die Karte **Mein Wissen (Wissensspeicher)** steht im Reiter **Funktionen**. Ändern kann sie nur ein Superadmin.

- **Mein Wissen erlauben**: Vorgabe aus. Je Gruppe lässt es sich ein- oder ausschalten; eine Gruppe kann es auch einschalten, wenn die Instanz aus ist. Jede Lehrkraft kann es im Profil für sich abschalten. Das Recht **Mein Wissen** lässt sich unter Admin → **Berechtigungen** je Rolle und je Konto entziehen.
- **Einträge je Konto (höchstens)** (Vorgabe 500) und **Größe eines Textes (KB)** (Vorgabe 32) begrenzen, was ein Konto ablegt. Vorlagen sind Seiten und zählen zum Speicher-Kontingent.
- **Versionen je Eintrag** (Vorgabe 20) begrenzt die Geschichte; ältere Versionen fallen weg, die gültige und ein offener Vorschlag nie.
- Hausregeln, die eine KI schreibt, und Texte mit Adressen oder Skripten werden ein **Vorschlag**, den die Lehrkraft bestätigt. Bis dahin liest ihn keine KI.
- Admins sehen das Wissen anderer Konten nicht. Im [Audit-Protokoll](audit-log.md) stehen Bestätigen, Verwerfen, Zurückholen, Löschen, Einfügen und der Schalter am Konto, immer ohne Text.
- **Bereits verbundene KI-Assistenten** bekommen die neuen Rechte `knowledge:read` und `knowledge:write` erst, wenn die Lehrkraft sie neu verbindet. Sagt das euren Lehrkräften beim Einschalten.
- Ergänze vor dem Einschalten die Datenschutzerklärung; eine Vorlage steht unter [Datenschutz](datenschutz.md).

![Karte „Mein Wissen (Wissensspeicher)“ im Reiter „Funktionen“, rot umrahmt, mit dem Schalter „Mein Wissen erlauben“, den Feldern für Einträge je Konto, Größe eines Textes und Versionen je Eintrag und dem Knopf „Speichern“](../bilder/admin/konfiguration-12.png)

### Datenschutz-Check

Nach jedem Upload prüft die App, welche fremden Anbieter eine Seite beim Öffnen lädt und ob Dateien fehlen. Die Lehrkraft sieht einen kurzen Bericht. Der Check blockiert keinen Upload.

Der Check achtet außerdem auf den Inhalt: vermutetes Material für Lehrkräfte (zum Beispiel „Erwartungshorizont“ oder „Lehrkraft“ im Titel), selbstgebaute Abgabe-Codes und Namensfelder. Eine neue Seite mit vermutetem Material für Lehrkräfte bekommt eine private statt einer öffentlichen Freigabe; die Lehrkraft kann sie danach selbst öffentlich stellen und wird dabei einmal gefragt. Im Audit-Log steht dann bei „page.created“ der Vermerk `held_private`. Ist der Check ausgeschaltet, entfällt das alles.

Nach einem Update zeigt dir ein Skript, wie viele bestehende Seiten betroffen sind. Es zählt nur, gibt keine Inhalte und keine Titel aus und ändert nichts. Auf dem Server im Ordner der Instanz:

```sh
docker compose exec -T -e PYTHONPATH=/app app python - < scripts/inhalts_auswertung.py
```

Die Ausgabe nennt je Signal die Zahl der Seiten und je Konto die Zahl der Seiten mit vermutetem Material für Lehrkräfte oder eigenem Abgabe-Code. So weißt du, wen du ansprechen solltest. Bestehende Freigaben ändert das Update nicht.

- **Datenschutz-Check anzeigen**
- **Weitere eigene Hosts (einer pro Zeile)**: Adressen, die wie die eigenen behandelt und nicht gemeldet werden, zum Beispiel das IServ der Schule. Nur Namen, ohne `https://` und Pfad.

### Feedback (nur Superadmin)

Lehrkräfte schicken über den Knopf **Feedback** Text, Screenshots und Sprachnachrichten (siehe [Feedback](../lehrkraefte/feedback.md)). Die App schickt alles als **eine Mail** mit Anhängen an die eingetragene Adresse. Auf der Instanz wird nichts gespeichert, im Audit-Log stehen nur Zahlen (Anzahl Bilder, Sprachnachricht ja/nein, Größe).

- **Feedback-Knopf einschalten**: Vorgabe aus. Eingeschaltet erscheint der Knopf bei allen Lehrkräften, auch im **Standardmodus**. Soll er nur im Expertenmodus erscheinen, nimmst du ihn unter Berechtigungen im Reiter **Standardmodus** heraus, für einzelne Rollen oder Konten in der Rechte-Matrix (Recht „Feedback“).
- **Empfänger-Adresse**: ohne Vorgabe. Ohne Adresse geht kein Feedback hinaus; trag die Adresse ein, bevor du den Knopf einschaltest.
- Grenzen: höchstens 5 Bilder, eine Sprachnachricht bis 3 Minuten, alles zusammen höchstens 10 MB. Je Konto gehen höchstens 5 Rückmeldungen pro Stunde und 20 pro Tag. Feedback zählt gegen die Tagesgrenze für Mails der Instanz.
- Voraussetzung ist der Mailversand. Ohne ihn meldet das Fenster, dass Feedback gerade nicht verschickt werden kann.
- Ergänze vor dem Einschalten die Datenschutzerklärung der Instanz (siehe [Datenschutz](datenschutz.md)).

## Reiter „Speicher und Grenzen“

### Speicher je Konto

**Vorgabe (MB)** ist das Speicherkontingent aller Konten ohne eigenen Wert; sie wirkt sofort. Neben dem Feld siehst du, wie viele Konten der Vorgabe folgen und wie viele mit dem neuen Wert über ihrem Kontingent lägen. Deren Seiten bleiben erhalten, nur neue Uploads werden abgelehnt. Einzelnen Konten gibst du einen eigenen Wert unter [Benutzer verwalten](benutzer.md). Konten aus Einladungscodes behalten den Wert ihrer Einladung.

### Zugriffsgrenzen (nur Superadmin)

Die App bremst, wer zu oft rät oder zu viel auf einmal schickt. Eine ganze Schule kommt meist von **einer** Adresse ins Internet. Knapp gezählt werden deshalb nur Fehlversuche, und zwar je Konto, je Freigabe oder je Code. Die Zahlen je Adresse sind großzügig. Wer eine Grenze erreicht, bekommt für den Rest des Zeitfensters die Meldung „Zu viele Versuche. Bitte einen Moment warten und erneut probieren.“

| Grenze | Vorgabe | Gezählt wird |
|---|---|---|
| Anmeldungen je Adresse | 300 in 5 Minuten | jede Anmeldung, auch die richtige |
| Falsche Passwörter je Konto und Adresse | 10 in 5 Minuten | nur Fehlversuche; je Konto zusätzlich 50 über alle Adressen |
| IServ-Anmeldungen je Adresse | 120 in 5 Minuten | jede Rückkehr vom IServ |
| Eingelöste Einladungen je Adresse | 100 in 10 Minuten | jede abgeschickte Registrierung |
| Passwort-Eingaben für Freigaben je Adresse | 600 in 5 Minuten | jede Eingabe, auch die richtige |
| Falsche Passwörter je Freigabe und Adresse | 20 in 5 Minuten | nur Fehlversuche |
| Eingaben: neue Codes je Freigabe und Adresse | 300 pro Stunde | jeder neue Code |
| Eingaben: Lesezugriffe je Code | 300 in 5 Minuten | jedes Laden eines Stands |
| Eingaben: falsche Codes je Freigabe und Adresse | 20 in 5 Minuten | nur Fehlversuche |

Zu jeder Grenze „je … und Adresse“ gehört eine zweite je Adresse mit dem Fünffachen. So lässt sich die enge Grenze nicht umgehen, indem jemand die Freigabe oder das Konto wechselt. Die Zeitfenster sind fest, die Zahlen stellst du ein. Die Zwei-Faktor-Abfrage zählt je Konto und hat feste Grenzen.

**Schulnetz:** Trage unter **Adressen oder Netze** die Ausgangsadresse der Schule ein, also die Adresse, unter der das Schulnetz im Internet erscheint (zum Beispiel `203.0.113.7` oder `203.0.113.0/24`, eine je Zeile, höchstens 20). Für diese Adressen gelten alle Grenzen je Adresse mit dem **Faktor** (Vorgabe 10). Die engen Grenzen je Konto, Freigabe oder Code wachsen nicht mit. Bei eingeschalteten Gruppen trägst du das Netz besser bei der Gruppe ein ([Gruppen](gruppen.md), Dialog **Einstellungen**, Abschnitt „Zugriffsgrenzen“); alle Einträge gelten zusammen.

Die Ausgangsadresse erfährst du von der Person, die das Schulnetz betreut, oder indem du in der Schule eine Seite wie „Wie ist meine IP“ aufrufst. Trage nur feste Adressen ein. Wechselt die Adresse der Schule regelmäßig, lass das Feld leer und erhöhe lieber die Zahlen.

#### Sehen, wo Grenzen erreicht werden

Unter der Karte steht **Erreichte Zugriffsgrenzen**. Die App schreibt jede erreichte Grenze mit und zeigt:

- ein **Diagramm** über 24 Stunden oder 7 Tage, gestapelt nach Grenze. Der graue Balken daneben zählt, wie oft eine Grenze je Adresse zu 80 % verbraucht war. Daran siehst du, dass es eng wird, bevor jemand ausgesperrt ist.
- die **Adressen** mit den meisten Treffern, jeweils mit einer Einordnung in Worten,
- die **betroffenen Konten und Freigaben**.

![Karte „Erreichte Zugriffsgrenzen“ mit Balkendiagramm über 24 Stunden, darunter die Tabelle „Adressen“ mit dem hervorgehobenen Knopf „Als Schulnetz eintragen“ und die Tabelle der betroffenen Konten](../bilder/admin/konfiguration-5.png)

Die Einordnung sagt dir, was vermutlich los ist und was du tun kannst:

| Einordnung | Was du tust |
|---|---|
| Viele verschiedene Vorgänge von einer Adresse, vermutlich eine Schule | **Als Schulnetz eintragen** klicken, bei Gruppen die Gruppe wählen, **Eintragen**. Ab sofort gilt für die Adresse der Faktor. |
| Die Adresse gehört schon zu einem Schulnetz und erreicht trotzdem Grenzen | Faktor oder die Zahl dieser Grenze erhöhen. |
| Falsche Passwörter für viele Konten von einer Adresse | Das sieht nach einem Angriff aus. Nichts eintragen; die Grenze tut, was sie soll. |
| Falsche Passwörter von mehreren Adressen für ein Konto | Die Person bitten, ein neues Passwort zu setzen. Die beteiligten Adressen nicht als Schulnetz eintragen. |
| Mehrfach das falsche Passwort von einer Adresse | Meist vergessen oder vertippt. **Sperre aufheben** hilft sofort. |

**Sperre aufheben** setzt die Zähler der Adresse, des Kontos oder der Freigabe sofort zurück, etwa wenn eine Lehrkraft vor der Klasse steht und nicht hineinkommt. Die Zahlen im Verlauf bleiben stehen.

Am Menüpunkt **Einstellungen** steht für Superadmins die Zahl der Treffer der letzten 24 Stunden, solange es welche gab; der Menüpunkt führt dann direkt zu dieser Karte. Auch die Kachel **Aufsicht** auf der Übersicht nennt die Zahl.

#### Budget je Konto

Die Grenzen oben schützen vor Fremden. Das Budget schützt vor einem angemeldeten Konto, das entgleist, zum Beispiel einem Skript mit API-Token in einer Schleife. Gezählt werden **ändernde** Zugriffe je Konto, gleich ob im Browser, per API-Token, über den KI-Assistenten oder eine Partner-App. Mehrere Tokens eines Kontos teilen sich ein Budget. Lesen zählt nicht, Superadmins sind ausgenommen.

| Feld | Vorgabe | Zählt |
|---|---|---|
| **Änderungen je Konto in 5 Minuten** | 1500 | jede ändernde Anfrage |
| **Uploads je Konto pro Stunde** | 300 | neue Seite, neue Version, Import, Paket, Sicherung einspielen |
| **Sendungen im Postkorb je Konto pro Stunde** | 30 | jedes Senden an Kolleg:innen |
| **Faktor für alle Konten einer Gruppe zusammen** | 20 | Bei eingeschalteten Gruppen gilt für die ganze Gruppe die Zahl je Konto mal diesem Faktor. |

![Karte „Zugriffsgrenzen“: die vier Felder zum Budget je Konto, der hervorgehobene Schalter „Budgets und Mail-Grenze nur beobachten“ und darunter die Tagesgrenze für Mails mit den Feldern für Instanz und Gruppe](../bilder/admin/konfiguration-6.png)

Die Zahl für Änderungen ist bewusst hoch: Wer im Dashboard 300 Seiten markiert und verschiebt, schickt 300 Änderungen auf einmal. Das soll gehen.

**Budgets und Mail-Grenze nur beobachten** ist in der Vorgabe **an**. Die App schreibt dann nur mit, wer ein Budget erreicht hätte, und bremst niemanden. So gehst du vor:

1. Lass den Schalter ein bis zwei Wochen an.
2. Sieh in der Karte „Erreichte Zugriffsgrenzen“ nach, ob ein Konto ein Budget mit normaler Arbeit erreicht hat. Dort steht dann „Dieses Konto ändert ungewöhnlich viel in kurzer Zeit“.
3. Erhöhe bei Bedarf die Zahl und schalte den Schalter aus.

Ist ein Budget scharf und erreicht, sieht das Konto „Du hast in kurzer Zeit sehr viel geändert. Bitte warte ein paar Minuten.“ Greift der Zähler der ganzen Gruppe, steht dort „An deiner Schule wird gerade sehr viel geändert.“ Mit **Sperre aufheben** in der Karte „Erreichte Zugriffsgrenzen“ gibst du einem Konto oder einer Gruppe sofort ein frisches Budget.

Die drei Zahlen je Konto lassen sich für eine Gruppe überschreiben: Admin → **Gruppen** → **Einstellungen** → „Zugriffsgrenzen“. Faktor und Schalter gelten für die ganze Instanz.

> **Hinweis:** Gezählt werden Anfragen, nicht Megabyte. Die Menge begrenzen das Speicherkontingent je Konto und die Speichergrenze je Gruppe. Den ausgelieferten Traffic begrenzt die Traffic-Grenze je Monat (unten).

#### Tagesgrenze für Mails

Die App verschickt Mails im Namen aller Schulen. Verschickt ein übernommenes Konto in kurzer Zeit sehr viele, landet der Absender auf Sperrlisten, und dann kommen auch die Einladungen der anderen Schulen nicht mehr an. Die Tagesgrenze deckelt das. Gezählt werden **Empfänger je Kalendertag**.

| Feld | Vorgabe | Gilt für |
|---|---|---|
| **Mails je Tag, ganze Instanz** | 5000 | alle Mails der App zusammen, auch ohne Gruppen |
| **Mails je Tag, je Gruppe** | 1000 | Mails an Konten einer Gruppe; je Gruppe überschreibbar |

`0` heißt: keine Grenze. Über den Feldern steht, wie viele Mails heute schon verschickt wurden. Liegt die Tagesgrenze deines Mail-Anbieters niedriger als 5000, trag sie hier ein.

Was an der Grenze passiert, hängt von der Mail ab:

| Mail | An der Grenze |
|---|---|
| Einladung, Passwort zurücksetzen | Die Mail geht nicht raus. Über der Benutzerliste erscheint der Link mit dem Hinweis „Die Tagesgrenze für Mails ist erreicht“; du gibst ihn selbst weiter. |
| Mail des Postkorbs | Entfällt. Die Sendung liegt trotzdem im Postkorb. |
| Erinnerung vor dem Ablauf, „Sicherung bereit“ | Wird am nächsten Tag nachgeholt. |
| Rundmail (Wartungs-Mail, Update-Info) | Wird ganz abgelehnt, nicht halb verschickt. Die Vorschau zeigt vorher, wie viele Mails heute noch gehen. |
| Mails zum Ablauf eines Kontos, Mails an Superadmins, Testmail | Gehen immer raus und werden nur gezählt. |

Superadmins sind von der Grenze je Gruppe ausgenommen, nicht von der der Instanz. Lädt ein Superadmin jemanden in eine volle Gruppe ein, geht die Mail raus.

Die Mail-Grenze hängt am Schalter **Budgets und Mail-Grenze nur beobachten**. Solange er an ist (Vorgabe), wird gezählt und mitgeschrieben, aber keine Mail zurückgehalten. Eine erreichte Grenze steht in der Karte „Erreichte Zugriffsgrenzen“ unter „Mails je Tag“.

> **Hinweis:** Die Grenze kennt nur die Mails dieser App. Nutzt du dasselbe Postfach für andere Dienste, zählen deren Mails nicht mit.

#### Traffic je Monat

Gezählt werden die MB, die freigegebene Seiten über die Seiten-Adresse ausliefern, je Kalendermonat. Die Zahlen stehen unter Admin → **Statistik**.

| Feld | Vorgabe | Gilt für |
|---|---|---|
| **Traffic je Konto und Monat (MB)** | 0 | jedes Konto; je Gruppe überschreibbar |
| **Traffic je Gruppe und Monat (MB)** | 0 | alle Konten einer Gruppe zusammen; je Gruppe überschreibbar |
| **An der Grenze bremsen** | aus | aus: nur warnen; an: Seiten über der Grenze zeigen bis Monatsende einen Hinweis |

`0` heißt: keine Grenze. Bei 80 % und 100 % geht einmal im Monat eine Mail an die Admins der Gruppe und an die Superadmins. Mehr unter [Statistik](statistik.md).

#### Nur beobachten und Tagesmail

- **Nur beobachten:** Die einstellbaren Grenzen und die Budgets schreiben Treffer mit, sperren aber niemanden. So findest du die passenden Zahlen: eine Woche beobachten, im Verlauf nachsehen, Zahlen anpassen, Schalter wieder ausschalten. Solange er an ist, schützen diese Grenzen nicht. Die Zwei-Faktor-Abfrage und die Schreibgrenze je Code sperren immer.
- **Meldungen „Seite melden“ je Adresse pro Stunde** (bei den Zugriffsgrenzen, Vorgabe 5) begrenzt das öffentliche Meldeformular. Siehe [Meldungen bearbeiten](meldungen.md).
- **Tagesmail an die Superadmins:** Jeden Morgen um 07:05 geht eine Zusammenfassung an alle aktiven Superadmins, aber nur, wenn es in den 24 Stunden davor Treffer gab. Braucht den SMTP-Mailversand. Sie nennt außerdem Gruppen, deren Speichergrenze zu 80 % oder mehr belegt ist; dafür kommt sie auch an Tagen ohne Treffer. Warten gemeldete Freigaben auf eine Entscheidung, nennt sie deren Zahl.

Im Verlauf steht die Adresse **im Klartext**, denn sonst könntest du sie nicht als Schulnetz eintragen. Dafür löscht die App alle Einträge nach 7 Tagen. Siehe [Datenschutz](datenschutz.md).

Geänderte Werte wirken nach höchstens 30 Sekunden. Gezählt wird im Arbeitsspeicher; nach einem Neustart der App beginnen alle Zähler bei null. Gegen eine überlastete Leitung helfen diese Grenzen nicht, das gehört in den Reverse Proxy.

## Reiter „Mail“

### SMTP-Mailversand (nur Superadmin)

Ohne Mailversand zeigt die Benutzerverwaltung Einladungs- und Reset-Links zum Kopieren an. Mit Mailversand gehen sie direkt an die Person.

1. Trage **SMTP-Host** und **Port** ein.
2. Wähle die **Verschlüsselung**: „STARTTLS (Standard, meist Port 587)“, „SSL/TLS (meist Port 465)“ oder „keine (nur Relay im eigenen Netz, meist Port 25)“.
3. Schalte **Anmeldung mit Benutzer und Passwort** ein und trage **Benutzer** und **Passwort / API-Key** ein, oder lass den Schalter aus, wenn dein Mailserver Mails dieser Instanz ohne Anmeldung annimmt. Ein leeres Passwortfeld heißt „unverändert“.
4. Trage die **Absenderadresse** ein und klicke auf **Mail-Einstellungen speichern**. Der Status zeigt dann **konfiguriert**.
5. Prüfe unter **Live-Test**: Adresse bei **Test-Empfänger** eintragen, **Test senden**. Der Test nutzt die gespeicherten Werte, speichere also vorher.

## Reiter „Sicherung und Fristen“

### Sicherungen (nur Superadmin)

Lehrkräfte können ihr ganzes Konto als ZIP sichern (siehe [Sicherung](../lehrkraefte/sicherung.md)). Die Karte zeigt, wie viel Platz die Sicherungen belegen und wie viele Aufträge offen sind.

| Einstellung | Bedeutung |
|---|---|
| **Sicherungen erlauben** | schaltet die Funktion ein |
| **Aufbewahren (Tage, 1–30)** | danach wird die Sicherung auf dem Server gelöscht (Vorgabe 7) |
| **Höchstgröße (MB, 0 = Kontingent)** | bei 0 gilt das Kontingent der Person zuzüglich 10 % und 50 MB |
| **Sicherungen je Person in 24 h (1–20)** | Tageslimit (Vorgabe 3) |
| **Gespeicherte Sicherungen zählen gegen das Kontingent** | ein: Sicherungen belegen das Kontingent der Person; aus: nur Platz auf dem Server |
| **Automatische Sicherung erlauben** und **Häufigkeit (Tage, 1–365)** | Lehrkräfte schalten die Automatik im Profil selbst ein; morgens um 06:35 entsteht eine neue Sicherung, sobald die letzte älter ist als die eingestellte Zahl an Tagen |
| **E-Mail, wenn eine automatische Sicherung fertig ist** | braucht den Mailversand; die Mail enthält einen Link ins Profil |
| **Download-Link ohne Anmeldung in der Mail** | der Link gilt 24 Stunden ab Versand und für einen Download |
| **Eingaben in Sicherungen erlauben** | wer das Recht „Eingaben der Schüler:innen speichern“ hat, kann die gespeicherten Eingaben mitsichern |

> **Achtung:** Mit dem Download-Link ohne Anmeldung lädt jede Person, die die Mail liest oder weitergeleitet bekommt, die ganze Sicherung herunter. Schaltest du die Option aus, gelten auch bereits verschickte Links nicht mehr.

### Papierkorb

**Papierkorb-Frist (Seiten, Ordner, Konten) in Tagen**: So lange lassen sich gelöschte Seiten, Ordner, Tags und Konten wiederherstellen (1 bis 365, Vorgabe 30). Danach löscht der nächtliche Aufräumlauf sie endgültig, bei Konten samt allen Dateien.

### Audit-Log (nur Superadmin)

**Einträge löschen nach (Tage)**: Einträge, die älter sind, löscht der nächtliche Aufräumlauf. **0 = nie löschen** (Vorgabe). Siehe [Audit-Log](audit-log.md) und [Datenschutz](datenschutz.md).

## Reiter „API und KI“

### Token-Gültigkeitsdauer

**Einladungs-Link gültig (Stunden)** und **Passwort-Reset-Link gültig (Stunden)** gelten für neu erstellte Links (1 bis 720 Stunden, Vorgabe 168 Stunden = 7 Tage).

### API-Tokens (nur Superadmin)

Mit API-Tokens arbeiten Werkzeuge im Namen eines Kontos mit der App (siehe [API-Tokens](../lehrkraefte/api-tokens.md)).

- **API-Tokens erlauben**: Ausschalten verhindert neue Tokens und weist vorhandene ab, löscht sie aber nicht. Nach dem Wiedereinschalten gelten sie wieder.
- **MCP-Endpunkt für KI-Assistenten erlauben**: KI-Assistenten arbeiten mit dem Token einer Lehrkraft an deren eigenen Seiten (siehe [KI](../lehrkraefte/ki.md)). Seiteninhalte gehen dabei an den KI-Anbieter, nur auf Wunsch der Lehrkraft. Wirkt nur, solange API-Tokens erlaubt sind. Die Adresse für Lehrkräfte ist `https://<eure Share-Adresse>/api/v1/mcp`. Tragen sie stattdessen die Domain, `/mcp`, `/dashboard` oder `/einstellungen` ein, nimmt HTMLShare die Verbindung trotzdem an; das Audit-Log vermerkt das als `mcp.alias_used`.
- **Skills und Aufräum-Werkzeuge für KI-Assistenten**: Der Assistent bekommt die Anleitungen von HTMLShare (Seite bauen, prüfen, veröffentlichen, sortieren, aufräumen) und darf im Konto der Lehrkraft Ordner anlegen, Seiten verschieben, umbenennen und in den Papierkorb legen sowie ältere Versionen endgültig löschen. Ordner löschen, Papierkorb leeren und Freigaben ändern kann er nicht. Bestehende Verbindungen über claude.ai oder ChatGPT müssen für die Ordner-Rechte einmal getrennt und neu verbunden werden. Wirkt nur, solange der MCP-Endpunkt erlaubt ist.
- **Partner-Apps erlauben (z. B. Scormit)**: siehe [Partner-Apps](partner-apps.md). Wirkt nur, solange API-Tokens erlaubt sind.

![Karte „API-Tokens“ im Reiter „API und KI“ mit den Schaltern „API-Tokens erlauben“, „MCP-Endpunkt für KI-Assistenten erlauben“ und, rot umrahmt, „Skills und Aufräum-Werkzeuge für KI-Assistenten“](../bilder/admin/konfiguration-8.png)

So schaltest du Skills und Aufräum-Werkzeuge ein:

1. Öffne Admin → **Einstellungen**, Reiter **API und KI**, und geh zur Karte **API-Tokens**.
2. Schalte **API-Tokens erlauben** und **MCP-Endpunkt für KI-Assistenten erlauben** ein, falls sie noch aus sind.
3. Schalte **Skills und Aufräum-Werkzeuge für KI-Assistenten** ein und klicke auf **Speichern**.
4. Sag deinem Kollegium, dass schon verbundene Assistenten einmal getrennt und neu verbunden werden müssen. Erst dann stehen im Dialog „App verbinden“ die beiden Rechte für Ordner.

Der Schalter gilt für die ganze Instanz, auch bei eingeschalteten Gruppen. Ausschalten nimmt dem Assistenten die Anleitungen und die Werkzeuge zum Sortieren und Aufräumen sofort wieder weg; Seiten bauen und ändern kann er weiter.

- **Default-Gültigkeitsdauer neuer Tokens (Tage)**: der vorbelegte Wert beim Anlegen eines Tokens (1 bis 3650).

Unter **Verwaltung per API**:

- **Tokens mit Verwaltungsrechten erlauben**: Konten mit den passenden Rechten können Tokens anlegen, die auch verwalten dürfen (zum Beispiel Konten oder Berechtigungen). Das geht nur im Browser, mit frischem Code aus der Authenticator-App und mit Ablaufdatum. Für Admins gibst du diese Rechte unter [Rollen und Rechte](rollen-und-rechte.md) frei. Ausschalten macht alle solchen Tokens sofort wirkungslos.
- **Höchstlaufzeit solcher Tokens (Tage, 1–90)**

Die Höchstlaufzeit und Höchstzahl gewöhnlicher Tokens je Rolle stellst du unter Admin → Berechtigungen im Reiter **API-Tokens** ein.

## Updates aus dem Admin-Bereich

Den Schalter **Updates im Admin-Bereich anzeigen** findest du nicht mehr hier, sondern unter Admin → **Updates und Wartung** (nur Superadmin). Siehe [Updates und Wartung](wartung.md).

## Schalter und Rechte gehören zusammen

Eine Funktion ist für ein Konto nur nutzbar, wenn **beides** zutrifft: Der Schalter der Funktion ist an, und das Konto hat das Recht dafür. Ist der Schalter aus, gilt die Funktion für niemanden. Die Rechte stellst du unter [Rollen und Rechte](rollen-und-rechte.md) ein.

| Funktion | Schalter | Reiter |
|---|---|---|
| Postkorb | Senden an Kolleg:innen erlauben | Funktionen |
| Eingaben speichern | Speichern von Eingaben erlauben | Funktionen |
| Selbstregistrierung | Selbstregistrierung per Einladungscode erlauben | Anmeldung und Konten |
| IServ-Anmeldung | Anmeldung über IServ einschalten | Anmeldung und Konten |
| SCORM | SCORM-Pakete erlauben | Funktionen |
| Videos | Videos erlauben | Funktionen |
| Video-Umwandlung | Videos umwandeln lassen | Funktionen |
| YouTube-Videos | YouTube-Videos teilen erlauben | Funktionen |
| YouTube offline | Offline vorhalten erlauben | Funktionen |
| Sicherung des Kontos | Sicherungen erlauben | Sicherung und Fristen |
| Automatische Sicherung | Automatische Sicherung erlauben | Sicherung und Fristen |
| API-Tokens | API-Tokens erlauben | API und KI |
| KI-Assistent (MCP) | MCP-Endpunkt für KI-Assistenten erlauben | API und KI |
| Skills und Aufräumen über KI | Skills und Aufräum-Werkzeuge für KI-Assistenten | API und KI |
| Partner-Apps | Partner-Apps erlauben | API und KI |
| Verwaltung per API | Tokens mit Verwaltungsrechten erlauben | API und KI |
| Updates in der Oberfläche | Updates im Admin-Bereich anzeigen | – (Seite „Updates und Wartung“) |
| Hilfe ohne Anmeldung | Hilfe für Lehrkräfte öffentlich zeigen (kein Recht je Konto; gilt für alle Besucher) | Allgemein |
