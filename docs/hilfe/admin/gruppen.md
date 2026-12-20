---
titel: Gruppen
rolle: admin
routen: ["/admin/gruppen"]
nur_superadmin: false
stand: 2026-12-20
---

Mit Gruppen nutzen mehrere Schulen, Kollegien oder Fortbildungskurse dieselbe HTMLShare-Instanz, ohne sich gegenseitig zu sehen. Jedes Konto gehört zu genau einer Gruppe. Die Funktion ist in der Vorgabe ausgeschaltet; eine Instanz ohne Gruppen verhält sich wie bisher.

Den Menüpunkt Admin → **Gruppen** sehen nur Superadmins. Admins sehen stattdessen Admin → **Meine Gruppe**. Dort stellen sie die Anmeldung über den IServ ihrer Gruppe ein und sehen, welche Einstellungen für ihre Gruppe gelten. Was Gruppen sonst für Admins bedeuten, steht im Abschnitt „Was sich für Admins ändert“.

## Wofür Gruppen gedacht sind

- **Fortbildungen:** Jeder Kurs bekommt eine Gruppe. Die Teilnehmenden kommen von verschiedenen Schulen, registrieren sich per QR-Code und können sich untereinander Seiten in den Postkorb senden.
- **Mehrere Schulen:** Jede Schule bekommt eine Gruppe und einen eigenen Admin, der nur die Konten seiner Schule verwaltet.

Eine Gruppe ist ein Verwaltungsbereich. An der Gruppe hängen:

| Hängt an der Gruppe | Gilt für die ganze Instanz |
|---|---|
| Konten und Einladungscodes | Adressen und Mailversand |
| was ein Admin sieht: Benutzer, Audit-Log, Kennzahlen | Name, Farbe, Texte, Nutzungsbedingungen, Banner |
| die Empfängerliste im Postkorb | die Berechtigungen der Rollen |
| Rundmails eines Admins | Papierkorb-Frist und Löschfrist des Audit-Logs |
| Regeln, die du für die Gruppe festlegst | Updates und die Regeln für Superadmins |
| eigene Einstellungen: Schalter für Funktionen, Grenzen und Fristen | alle Einstellungen, für die eine Gruppe keinen eigenen Wert hat |

## Gruppen einschalten (nur Superadmin)

1. Öffne Admin → **Gruppen**.
2. Trage in der Karte „Gruppen einschalten“ bei **Name der ersten Gruppe** einen neutralen Namen ein, zum Beispiel „Allgemein“.
3. Klicke auf **Einschalten** und bestätige.

**Wichtig:** Die erste Gruppe bleibt die Standardgruppe. In ihr landet jedes neue Konto, das keine Gruppe mitbringt, also nicht über eine Einladung, einen QR-Code oder die Anmeldeadresse einer Gruppe kommt. Das lässt sich später nicht auf eine andere Gruppe umstellen. Nimm deshalb nicht den Namen einer einzelnen Schule, wenn mehrere Schulen die Instanz nutzen sollen; lege für jede Schule danach eine eigene Gruppe an. Den Namen der ersten Gruppe kannst du jederzeit über **Bearbeiten** ändern.

Danach gilt:

- **Alle vorhandenen Konten und Einladungen** gehören zu dieser ersten Gruppe. Sie trägt in der Liste das Kennzeichen **Standard**: Konten, die ohne Gruppenbezug entstehen, kommen dorthin. Der IServ der Instanz gehört ab jetzt zu dieser Gruppe (siehe „Anmeldung über IServ je Gruppe“).
- Admins sehen ab sofort nur noch ihre Gruppe.
- Einträge im Audit-Log aus der Zeit davor gehören zu keiner Gruppe und sind nur noch für Superadmins sichtbar.

![Seite „Gruppen“ mit drei Gruppen, der Zahl der Konten und Einladungen, den Kennzeichen „Standard“ und „meine Gruppe“ und dem hervorgehobenen Knopf „Regeln“](../bilder/admin/gruppen-1.png)

## Eine Gruppe anlegen, umbenennen, löschen

**Anlegen:**

1. Klicke auf **Neue Gruppe**.
2. Trage einen **Namen** ein. Jeder Name darf nur einmal vorkommen.
3. Das **Kürzel** darfst du leer lassen; die App bildet es aus dem Namen (aus „Fortbildung KI — März“ wird `fortbildung-ki-maerz`). Es besteht aus 3 bis 40 Zeichen: Kleinbuchstaben, Ziffern und Bindestrich.
4. Klicke auf **Speichern**.

Schneller geht es beim Einladen: Im Dialog „Neue Einladung“ wählst du bei **Gruppe** den Eintrag **Neue Gruppe …** und trägst den Namen ein (siehe [Einladungscodes](einladungscodes.md)).

**Umbenennen:** Klicke in der Zeile auf den Stift, ändere Name oder Kürzel und speichere. Der neue Name steht sofort überall. Das Kürzel ist Teil der Anmeldeadresse der Gruppe; änderst du es, gilt die alte Adresse nicht mehr.

**Löschen:** Der Papierkorb ist nur bei leeren Gruppen aktiv. Hänge die Konten vorher in eine andere Gruppe und ziehe die Einladungen zurück. Die Standardgruppe lässt sich nicht löschen.

## Konten einer Gruppe zuordnen

- **Neue Konten per Einladungscode** landen in der Gruppe der Einladung.
- **Neue Konten per Einladung von Hand** landen in der Gruppe der Person, die einlädt. Als Superadmin wählst du die Gruppe im Dialog „Konto einladen“.
- **Bestehende Konten** hängst du unter Admin → **Benutzer** → drei Punkte → **Bearbeiten** im Feld **Gruppe** um.

Beim Umhängen bleiben Seiten, Freigaben und bereits zugestellte Sendungen erhalten. Im Postkorb sieht das Konto danach nur noch die neue Gruppe. Eine IServ-Verknüpfung des Kontos wird dabei gelöst.

So machst du als Superadmin jemanden zum Admin einer Gruppe: Hänge das Konto in die Gruppe und gib ihm unter **Bearbeiten** die Rolle **Admin**. Admins können das nicht selbst: Admins ernennt und entlässt nur ein Superadmin ([Rollen und Rechte](rollen-und-rechte.md)).

## Regeln für eine Gruppe (nur Superadmin)

Regeln sind Grenzen, die du für eine Gruppe festlegst. Der Admin der Gruppe kann sie nicht ändern und auch für einzelne Konten nicht aufheben. Für Superadmins gelten sie nicht.

1. Öffne Admin → **Gruppen** und klicke in der Zeile der Gruppe auf **Regeln**.
2. Lege die **Grenzen** fest:
   - **Speicher je Konto (MB):** gilt für alle Konten der Gruppe ohne eigenen Wert. Leer heißt: Es gilt die Vorgabe der Instanz.
   - **Höchstzahl der Konten:** Ist sie erreicht, lässt sich in dieser Gruppe kein Konto mehr anlegen, auch nicht per Einladungscode. Leer heißt: unbegrenzt. Die Höchstzahl gilt auch für Konten, die beim ersten Anmelden über den IServ der Gruppe entstehen würden.
   - **Speicher der ganzen Gruppe (MB):** So viel dürfen alle Konten der Gruppe zusammen belegen. Leer heißt: keine Grenze. Darunter steht, wie viel zurzeit belegt ist. Ist die Grenze erreicht, scheitert das Hochladen in dieser Gruppe mit der Meldung „Der Speicher deiner Schule ist voll.“ Gelöscht wird nichts, auch nicht, wenn du die Grenze unter den Bestand senkst. Gezählt wird wie beim Kontingent je Konto: Seiten im Papierkorb und ältere Versionen zählen nicht.
3. Schalte darunter ab, was es in dieser Gruppe nicht geben soll. Die Liste hat drei Teile:
   - **Funktionen**, zum Beispiel „GitHub-Anbindung“ oder „Eingaben der Schüler:innen speichern“,
   - **API-Tokens**, zum Beispiel „API-Tokens anlegen“,
   - **Was Admins dieser Gruppe verwalten dürfen**, zum Beispiel „Einladungscodes verwalten“.
4. Klicke auf **Regeln speichern**.

![Dialog „Regeln für Fortbildung KI-Seiten“ mit den Feldern „Speicher je Konto (MB)“ und „Höchstzahl der Konten“ und der Liste der Funktionen; drei Schalter stehen auf „gesperrt“](../bilder/admin/gruppen-2.png)

Ein gesperrtes Recht verschwindet für alle Konten der Gruppe aus der Oberfläche, und die App lehnt es auch dann ab, wenn jemand die Adresse direkt aufruft. Im Dialog **Rechte …** eines Kontos steht dann „(für die Gruppe gesperrt)“, und „an“ lässt sich nicht wählen.

In der Liste der Gruppen zeigt die Spalte **Regeln**, wie viele Rechte gesperrt sind und welche Grenzen gelten. Hat die Gruppe eine Speichergrenze, steht dort ein Balken mit dem belegten Speicher; ab 80 % wird er gelb, bei 100 % rot. Den Balken sieht auch der Admin der Gruppe.

> **Achtung:** Regeln können nur sperren, nicht zusätzlich erlauben. Was die Berechtigungen der Rolle nicht hergeben, gibt es auch in der Gruppe nicht. Eine Funktion, die für die Instanz ausgeschaltet ist, schaltest du für eine Gruppe unter **Einstellungen** ein (nächster Abschnitt). Mehr dazu unter [Rollen und Rechte](rollen-und-rechte.md).

## Eigene Einstellungen für eine Gruppe (nur Superadmin)

Jede Gruppe kann bei einer festen Liste von Einstellungen von der Instanz abweichen. Das geht in beide Richtungen: Eine Gruppe kann eine Funktion haben, die für die Instanz ausgeschaltet ist, und umgekehrt. Ohne eigenen Wert folgt die Gruppe der Instanz, auch wenn du deren Wert später änderst.

1. Öffne Admin → **Gruppen** und klicke in der Zeile der Gruppe auf **Einstellungen**.
2. Stelle ein, was für diese Gruppe anders sein soll:
   - **Auswahlfelder** stehen auf „wie Instanz (…)“; in der Klammer steht der Wert der Instanz. Wähle „ein“, „aus“ oder einen der angebotenen Werte.
   - **Zahlen- und Textfelder** sind leer und zeigen den Wert der Instanz in grauer Schrift. Trage einen eigenen Wert ein.
3. Klicke auf **Speichern**. Zeilen mit eigenem Wert sind farbig hinterlegt; unten steht ihre Zahl.

Um eine Abweichung zurückzunehmen, wähle wieder „wie Instanz“ oder leere das Feld.

![Dialog „Einstellungen für Partnerschule Musterstadt“ mit den Abschnitten „Postkorb“ und „Eingaben der Schüler:innen“; drei Zeilen mit eigenem Wert sind farbig hinterlegt](../bilder/admin/gruppen-4.png)

Einstellbar sind:

| Bereich | Schalter | Grenzen und Fristen |
|---|---|---|
| Postkorb | Senden an Kolleg:innen | Abholfrist, offene Sendungen pro Person, Empfänger:innen pro Sendung |
| Eingaben der Schüler:innen | Eingaben speichern | Aufbewahrung, Stände je Freigabe, Größe eines Stands |
| Einladungscodes | Einladungscodes | Speicher für Selbstregistrierte |
| API-Tokens, KI-Assistent, Partner-Apps | je ein Schalter | Höchstlaufzeit und Zahl aktiver Tokens für Lehrkräfte und Admins |
| SCORM-Pakete | SCORM-Pakete | Größe eines Pakets, Lerneinheiten je Paket |
| Datenschutz-Prüfung | Prüfung nach dem Hochladen | eigene Hosts, zum Beispiel der IServ der Schule |
| Erinnerung vor Ablauf | Erinnerungsmail | Vorlauf |
| Befristete Konten | – | Vorlauf, Löschfrist nach der Sperre, Zusatztext |
| Sicherung | Sicherung, automatische Sicherung, Mail „Sicherung bereit“, Download-Link in der Mail, Anrechnung auf den Speicher, Eingaben in Sicherungen | Aufbewahrung, Größe, Sicherungen in 24 Stunden, Abstand der automatischen Sicherung |
| Zwei-Faktor für Admins | – | Richtlinie und Gültigkeit der Bestätigung |
| Oberfläche | – | Modus neuer Konten (Standard oder Experte) |
| Zugriffsgrenzen | – | Schulnetz: Ausgangsadressen der Schule |

Was die einzelnen Werte bedeuten, steht unter [Konfiguration](konfiguration.md).

Dabei gilt:

- **Wessen Gruppe zählt:** die Gruppe des Kontos, um das es geht. Ob eine öffentliche Seite Eingaben speichert, richtet sich nach der Gruppe der Lehrkraft, der die Seite gehört. Bei einem Einladungscode zählt die Gruppe der Einladung.
- **Abhängigkeiten:** Der KI-Assistent und Partner-Apps wirken nur, wenn in derselben Gruppe auch API-Tokens eingeschaltet sind; die automatische Sicherung nur zusammen mit der Sicherung.
- **Sperren gehen vor:** Eine eingeschaltete Funktion nützt einem Konto nur, wenn das Recht dazu unter **Regeln** nicht gesperrt ist und die Berechtigungen der Rolle es hergeben.
- **Zwei-Faktor:** Mit einem eigenen Wert kann eine Gruppe eine strengere oder eine schwächere Regel haben als die Instanz. Die Regel für Superadmins bleibt eine der Instanz.
- **Löschfristen:** Die Fristen für Eingaben, Sicherungen und befristete Konten rechnet die App je Gruppe. Die Papierkorb-Frist und die Löschfrist des Audit-Logs gelten weiter für die ganze Instanz.
- **Schulnetz:** Anders als die übrigen Werte ersetzt es nichts. Die Adressen der Gruppe kommen zu denen der Instanz hinzu. Für sie gelten die Zugriffsgrenzen je Adresse mit dem Faktor der Instanz; die Zahlen selbst gelten für alle Gruppen gleich ([Konfiguration](konfiguration.md), „Zugriffsgrenzen“).
- **Die Seite „Einstellungen“** zeigt immer die Werte der Instanz. Ein Hinweis oben erinnert daran, dass Gruppen abweichen können.

In der Liste der Gruppen zeigt die Spalte **Regeln**, wie viele eigene Einstellungen eine Gruppe hat. Jede Änderung steht im [Audit-Log](audit-log.md) unter `group.settings_updated`.

Im Abschnitt „Zugriffsgrenzen“ der Einstellungen stehen neben dem Schulnetz die drei Budgets je Konto (Änderungen, Uploads, Sendungen), die Tagesgrenze für Mails der Gruppe und die Traffic-Grenze je Monat (siehe [Statistik](statistik.md)). Die Liste der Gruppen zeigt in der Spalte **Regeln**, wie viele Mails heute an die Konten der Gruppe gingen. Mit einem eigenen Wert bekommt eine Gruppe mehr oder weniger Spielraum als die Instanz. Was die Budgets zählen, steht unter [Konfiguration](konfiguration.md).

## Anmeldung über IServ je Gruppe

Hinter jeder Gruppe kann ein eigener IServ stehen. Lehrkräfte melden sich dann über den IServ ihrer Schule an, und Konten, die dabei entstehen, gehören zu dieser Gruppe. Eine Gruppe ohne IServ, zum Beispiel ein Fortbildungskurs, nutzt E-Mail und Passwort oder [Einladungscodes](einladungscodes.md).

Die Schritte im IServ zeigt die Seite [IServ für die eigene Gruppe einrichten](iserv-einrichten.md) mit Bildern und einem Video.

**Einrichten (Superadmin, oder der Admin der Gruppe mit Freigabe):**

1. Öffne Admin → **Gruppen** und klicke in der Zeile der Gruppe auf **IServ**.
2. Lege im IServ der Schule unter *Verwaltung → System → Single-Sign-On* einen Client an. Die **Weiterleitungs-URI** und die **Scopes** stehen im Dialog zum Kopieren. Die Weiterleitungs-URI ist für alle Gruppen dieselbe.
3. Trage **IServ-Adresse** (mit `https://`, ohne Pfad), **Client-ID** und **Client-Secret** ein und klicke auf **Speichern**. Die Adresse muss aus dem Internet erreichbar sein; für einen IServ, der nur im internen Netz steht, siehe [Konfiguration](konfiguration.md), „IServer im internen Netz“.
4. Öffne den Dialog erneut und klicke auf **Verbindung prüfen**.
5. Schalte erst danach **Anmeldung über diesen IServ einschalten** ein und speichere. In der Liste trägt die Gruppe dann das Kennzeichen **IServ**.

Das Client-Secret zeigt die App nie wieder an. Ein leeres Feld beim Speichern heißt: Der hinterlegte Wert bleibt.

**Was der Admin der Gruppe einstellt:** Admins sehen im Menü Admin → **Meine Gruppe** und öffnen dort denselben Dialog für ihre eigene Gruppe. Sie ändern:

- **Zugelassene IServ-Rollen und -Gruppen:** Wörter, mit Komma getrennt. Wer in IServ eine Rolle oder Gruppe hat, deren Name eines davon enthält, gilt als Lehrkraft.
- **Zugelassene Personen ohne Konto automatisch anlegen:** Sie bekommen beim ersten Anmelden ein Konto mit der Rolle Lehrkraft in dieser Gruppe.
- **Ansprechperson:** Name und E-Mail-Adresse für die Meldung, wenn eine Anmeldung abgelehnt wird. Leer heißt: Es gilt der Kontakt der Instanz.

Adresse, Zugangsdaten und das Einschalten ändert ein Superadmin, oder der Admin der Gruppe, wenn du es für seine Gruppe freigegeben hast (nächster Abschnitt). Die Sichtbarkeit in der Auswahl „Schule wählen“ ändert immer nur ein Superadmin. Soll der Admin einer Gruppe auch das Übrige nicht ändern, sperrst du unter **Regeln** das Recht „IServ der eigenen Gruppe: Selbstanlage, zugelassene Rollen, Ansprechperson“.

### Den Admin der Gruppe selbst einrichten lassen

Soll eine Schule ihren IServ selbst anbinden, gibst du das je Gruppe frei:

1. Öffne Admin → **Gruppen** und klicke in der Zeile der Gruppe auf **IServ**.
2. Setze unter „Freigabe für den Admin der Gruppe“ den Haken **Admin der Gruppe darf den IServ selbst einrichten und einschalten** und speichere.

Der Admin der Gruppe öffnet danach Admin → **Meine Gruppe** → **IServ**. Dort stehen die **Weiterleitungs-URI** und die **Scopes** zum Kopieren. Er legt damit im IServ der Schule den Client an, trägt **IServ-Adresse**, **Client-ID** und **Client-Secret** ein, klickt auf **Verbindung prüfen** und schaltet die Anmeldung ein. Die Anmeldeadresse der Gruppe mit QR-Code gibt er an sein Kollegium weiter.

Was du dazu wissen solltest:

- **Wer die IServ-Adresse festlegt, bestimmt, wer sich als Konto dieser Gruppe anmelden kann.** Gib die Einrichtung deshalb nur Schulen frei, deren Admin du vertraust. Andere Gruppen sind davon nicht betroffen.
- **Du erfährst jede Änderung:** Ändert der Admin der Gruppe Adresse, Client-ID, Secret oder das Einschalten, bekommen alle Superadmins eine Mail mit der alten und der neuen Adresse. Im Audit-Log steht der Eintrag „IServ der Gruppe geändert“ mit dem Vermerk, dass der Admin der Gruppe gehandelt hat.
- **Neue Adresse, neue Verknüpfungen:** Ändert sich die IServ-Adresse, löst die App die IServ-Verknüpfung aller Konten der Gruppe. Sie entsteht neu, sobald sich die Person über den neuen IServ mit derselben E-Mail-Adresse anmeldet. Der Dialog nennt vor dem Speichern, wie viele Konten das betrifft und wie viele davon kein Passwort haben. Das gilt auch, wenn ein Superadmin die Adresse ändert.
- **Freigabe zurücknehmen:** Nimmst du den Haken weg, bleibt die Verbindung bestehen. Der Admin der Gruppe kann sie dann nicht mehr ändern oder ausschalten.
- **Standardgruppe:** Für sie gibt es keine Freigabe, denn ihr IServ ist der IServ der Instanz.
- **Bleibt bei dir:** der Haken für die Auswahl „Schule wählen“ auf der Anmeldeseite.

### Wie Lehrkräfte ihren IServ finden

- **Anmeldeadresse der Gruppe:** Im Dialog steht eine Adresse der Form `https://…/g/kürzel`, dazu ein QR-Code. Wer sie einmal öffnet, sieht danach auf der Anmeldeseite den Knopf **Mit IServ anmelden (Name der Gruppe)**. Der Browser merkt sich die Schule ein Jahr lang.
- **Auswahl „Schule wählen“:** Setzt du im Dialog den Haken **In der Auswahl „Schule wählen“ auf der Anmeldeseite zeigen**, erscheint die Gruppe in einer Liste hinter dem IServ-Knopf. Ohne Haken führt nur die Anmeldeadresse hin.

![Unterer Teil des Dialogs „IServ für Partnerschule Musterstadt“: Ansprechperson, die Haken zum Einschalten und für die Auswahl „Schule wählen“ und die hervorgehobene Anmeldeadresse der Gruppe mit QR-Code](../bilder/admin/gruppen-3.png)

Ist genau eine Gruppe in der Auswahl, führt der Knopf ohne Umweg zu deren IServ. Gruppen ohne eingeschalteten IServ erscheinen nie.

> **Achtung:** Änderst du das Kürzel einer Gruppe, ändert sich ihre Anmeldeadresse. Bereits verteilte Adressen und QR-Codes gelten dann nicht mehr.

### Was dabei gilt

- **Getrennte Konten:** Die Anmeldung über den IServ einer Gruppe findet und erzeugt nur Konten dieser Gruppe.
- **Adresse schon vergeben:** Gehört die E-Mail-Adresse aus IServ zu einem Konto einer anderen Gruppe, lehnt die App die Anmeldung ab. Sie verknüpft nichts und legt kein zweites Konto an. Die Person meldet sich mit E-Mail und Passwort an, oder du hängst das Konto um.
- **Höchstzahl der Konten:** Sie gilt auch für die Anmeldung über IServ. Ist sie erreicht, entsteht beim ersten Anmelden kein neues Konto; die Person sieht den Hinweis, dass die Höchstzahl erreicht ist. Wer schon ein Konto in der Gruppe hat, meldet sich weiter über IServ an.
- **Standardgruppe:** Ihr IServ ist der IServ der Instanz. Es sind dieselben Werte, die ohne Gruppen unter „Einstellungen“ stehen; er gilt auch, wenn Gruppen ausgeschaltet sind.
- **Umhängen:** Hängst du ein Konto in eine andere Gruppe, löst die App seine IServ-Verknüpfung, denn sie gehört zum IServ der alten Gruppe. Hat das Konto kein Passwort, verweigert die App das Umhängen; setze zuerst über **Passwort zurücksetzen** ein Passwort.

## Was sich für Admins ändert

Sind Gruppen eingeschaltet, verwaltet ein Admin seine Gruppe und nichts darüber hinaus:

- **Benutzer:** Die Liste zeigt nur Konten der eigenen Gruppe, oben steht „Gruppe: …“. Konten anderer Gruppen sind auch über eine direkte Adresse nicht erreichbar.
- **Einladungscodes:** Neue Einladungen gelten immer für die eigene Gruppe.
- **Audit-Log, Kennzahlen, Partner-Zuordnungen:** nur die eigene Gruppe.
- **Rundmails** unter Admin → **Banner und Mails** gehen an die Konten der eigenen Gruppe ([Banner und Mails](mitteilungen.md)).
- **Nicht mehr für Admins:** die Berechtigungen der Rollen, die Seite „Einstellungen“, die Nutzungsbedingungen und der Banner. Sie gelten für alle Gruppen und sind deshalb Superadmins vorbehalten. Die Menüpunkte verschwinden.
- **Weiter möglich:** die Rechte einzelner Konten der eigenen Gruppe über **Rechte …**, soweit die Regeln der Gruppe es zulassen.
- **Neu:** Admin → **Meine Gruppe** → **IServ** für Selbstanlage, zugelassene Rollen und Ansprechperson der eigenen Gruppe. Hat ein Superadmin es freigegeben, richtest du dort auch die Verbindung zum IServ deiner Schule ein und schaltest die Anmeldung ein.
- **Neu:** Admin → **Meine Gruppe** → **Einstellungen** zeigt, welche Werte für die eigene Gruppe gelten. Ändern kann sie nur ein Superadmin.
- **Neu:** Unter Admin → **Meine Gruppe** steht die Karte **Erreichte Zugriffsgrenzen**. Sie zeigt, bei welchen Konten und Freigaben der eigenen Gruppe eine Grenze erreicht wurde, mit einer Einordnung in Worten und dem Knopf **Sperre aufheben**. Adressen sieht nur ein Superadmin ([Konfiguration](konfiguration.md), „Zugriffsgrenzen“).

Für Lehrkräfte ändert sich wenig: Im Profil steht die Gruppe, und im Postkorb erscheinen nur Personen der eigenen Gruppe.

## Was Superadmins sehen

Superadmins gehören selbst zu einer Gruppe, sehen aber auf Wunsch alles:

- **Benutzer:** In der Vorgabe steht die eigene Gruppe. Über die Auswahl daneben wechselst du die Gruppe, mit **Alle Benutzer anzeigen** siehst du alle Konten mit der Spalte **Gruppe**.
- **Einladungscodes:** **Alle Gruppen anzeigen** zeigt die Einladungen aller Gruppen.
- **Audit-Log:** **Alle Gruppen und Einträge ohne Gruppe anzeigen**.
- **Rundmails:** Im Feld **Empfänger** wählst du **Alle Gruppen** oder eine einzelne Gruppe.

Im Postkorb gilt auch für Superadmins die eigene Gruppe.

## Eine Gruppe sperren (Notschalter, nur Superadmin)

Der Notschalter hält eine ganze Gruppe an, zum Beispiel wenn ein Skript mit einem API-Token außer Kontrolle läuft, ein Konto übernommen wurde oder eine Freigabe sofort vom Netz muss. Er wirkt sofort.

Es gibt zwei Stufen:

| Stufe | Konten der Gruppe | Öffentliche Freigaben der Gruppe |
|---|---|---|
| **Nur lesen** | Anmelden und alles ansehen: ja. Ändern, hochladen, freigeben, senden: nein. Das gilt auch für API-Tokens, den KI-Assistenten und Partner-Apps. | Laufen weiter, auch „Eingaben speichern“. |
| **Offline** | Wie „Nur lesen“. | Zeigen die Seite „Vorübergehend nicht erreichbar“. „Eingaben speichern“ ist angehalten. |

So sperrst du:

1. Öffne Admin → **Gruppen** und klicke in der Zeile der Gruppe auf den roten Knopf mit dem Pause-Symbol.
2. Wähle die Stufe und trage einen **Grund** ein. Den Grund sehen nur Admins.
3. Klicke auf **Jetzt sperren** und bestätige.

![Dialog „Gruppe sperren: Partnerschule Musterstadt“ mit den Stufen „Nur lesen“ und „Offline“, dem Feld für den internen Grund und dem hervorgehobenen Knopf „Jetzt sperren“](../bilder/admin/gruppen-5.png)

Die Gruppe trägt danach ein rotes Etikett „Nur lesen“ oder „Offline“. Die Konten der Gruppe sehen oben ein rotes Band „Deine Schule ist vorübergehend im Lesemodus.“ Den Grund sehen sie nicht.

![Seite „Gruppen“: „Partnerschule Musterstadt“ trägt das hervorgehobene rote Etikett „Nur lesen“; bei „Kollegium St. Beispiel“ steht in der Spalte „Regeln“ der Balken „0 MB von 5 MB“](../bilder/admin/gruppen-6.png)

Zum Aufheben klickst du auf denselben Knopf und dann auf **Sperre aufheben**. Im selben Dialog wechselst du auch die Stufe.

Das solltest du wissen:

- **Es geht nichts verloren.** Die Sperre löscht nichts, widerruft keine Tokens und meldet niemanden ab. Die Adressen aller Freigaben bleiben dieselben; nach dem Aufheben ist alles wie vorher.
- **Superadmins sind ausgenommen.** Du kannst auch in einer gesperrten Gruppe weiterarbeiten.
- **Die Standardgruppe** lässt sich sperren, aber nur mit einem zusätzlichen Haken.
- **Fristen laufen weiter.** Eine befristete Freigabe, die während der Sperre abläuft, ist danach abgelaufen. Verlängere sie nach dem Aufheben von Hand.
- **Mails pausieren teilweise.** Erinnerungen vor dem Ablauf von Freigaben und Tokens, die Mail „Sicherung bereit“ und die Mails des Postkorbs gehen nicht an Konten einer gesperrten Gruppe; automatische Sicherungen werden nicht angelegt. Nach dem Aufheben holt die App die Erinnerungen nach. Mails zum Ablauf eines Kontos gehen weiter raus, weil sie eine Löschung ankündigen.
- **Merker der Oberfläche** (Farbschema, Seitenleiste, Sortierung) und das An- und Abmelden gehen auch im Lesemodus.
- Eine **private** Freigabe sieht das Konto selbst auch bei „Offline“ weiter.
- Sperren und Aufheben stehen im [Audit-Log](audit-log.md).

> **Achtung:** „Offline“ trifft den laufenden Unterricht: Alle Links der Schule zeigen die Hinweisseite. Nimm „Nur lesen“, wenn das reicht.

## Gruppen wieder ausschalten (nur Superadmin)

1. Öffne Admin → **Gruppen**.
2. Klicke unten in der Karte „Gruppen ausschalten“ auf **Gruppen ausschalten** und bestätige.

Die Instanz verhält sich danach wieder wie ohne Gruppen: Admins sehen alle Konten, im Postkorb sehen sich alle, die Regeln und die eigenen Einstellungen der Gruppen wirken nicht mehr, eine Sperre und die Speichergrenze einer Gruppe ruhen, und Admins dürfen wieder ändern, was ihre Rolle erlaubt. Für alle gelten dann die Einstellungen der Instanz.

**IServ:** Ohne Gruppen gilt nur noch der IServ der Standardgruppe. Die Anmeldung über den IServ der übrigen Gruppen ruht. Die Karte nennt vorher, welche Gruppen das betrifft und wie viele Konten darin kein Passwort haben; diese Konten kommen im ausgeschalteten Zustand nicht hinein.

Dabei wird nichts gelöscht. Gruppen, Zuordnungen, Regeln, eigene Einstellungen und die IServ-Werte der Gruppen bleiben gespeichert. Schaltest du Gruppen später mit **Wieder einschalten** erneut ein, gilt der alte Stand wieder; Konten, die in der Zwischenzeit entstanden sind, kommen in die Standardgruppe.

## Wenn etwas nicht klappt

| Was du siehst | Woran es liegt |
|---|---|
| „Du kannst nur deine eigene Gruppe verwalten.“ | Du bist Admin und hast eine andere Gruppe gewählt. Das darf nur ein Superadmin. |
| „In dieser Gruppe gibt es noch Konten oder Einladungen.“ | Die Gruppe ist nicht leer. Hänge die Konten um und ziehe die Einladungen zurück. |
| „Die Gruppe … hat ihre Höchstzahl von … Konten erreicht.“ | Die Regel **Höchstzahl der Konten** greift. Erhöhe sie unter **Regeln** oder lösche nicht mehr gebrauchte Konten. |
| Beim Einlösen eines Codes: „Diese Gruppe hat ihre Höchstzahl an Konten erreicht.“ | Wie oben. Der Code gilt weiter und zählt nicht als verbraucht. |
| Nach der Anmeldung über IServ: „Für deine Schule lassen sich hier gerade keine weiteren Konten anlegen: Die Höchstzahl ist erreicht.“ | Wie oben. Nach dem Erhöhen meldet sich die Person einfach noch einmal über IServ an. |
| „Das gilt für alle Gruppen und ist deshalb Superadmins vorbehalten.“ | Ein Admin wollte Nutzungsbedingungen oder Banner ändern. |
| Auf der Anmeldeseite fehlt der IServ-Knopf | Der Browser kennt die Schule noch nicht und keine Gruppe steht in der Auswahl. Gib die Anmeldeadresse der Gruppe weiter oder setze den Haken für die Auswahl. |
| „Zu deiner E-Mail-Adresse gibt es hier schon ein Konto, das nicht zu dieser Schule gehört.“ | Die Adresse aus IServ gehört zu einem Konto einer anderen Gruppe. Hänge das Konto um oder lass die Person sich mit Passwort anmelden. |
| „Dieses Konto meldet sich nur über IServ an. …“ beim Umhängen | Das Konto hat kein Passwort. Setze zuerst eines über **Passwort zurücksetzen**. |
| „Adresse, Zugangsdaten und Sichtbarkeit des IServ ändert nur ein Superadmin. Er kann die Einrichtung für deine Gruppe freigeben.“ | Ein Admin wollte die Verbindung zum IServ ändern, ohne dass es für seine Gruppe freigegeben ist. Setze im IServ-Dialog der Gruppe den Haken für die Freigabe. |
| „Diese IServ-Adresse zeigt in ein internes Netz. …“ bei **Verbindung prüfen** oder beim Anmelden | Die App ruft IServ-Adressen nur ab, wenn sie ins öffentliche Internet zeigen. Steht der IServ nur intern, trägt ein Superadmin seinen Hostnamen unter Admin → **Einstellungen**, Reiter **Anmeldung und Konten**, Karte „Anmeldung über IServ“, in die Ausnahmeliste ein. |
| „Die IServ-Adresse darf keinen eigenen Port nennen.“ | Die Adresse enthält einen Port wie `:8443`. Trag die Adresse ohne Port ein oder nimm den Host in die Ausnahmeliste auf. |
| Oben steht ein rotes Band „Deine Schule ist vorübergehend im Lesemodus.“ | Ein Superadmin hat die Gruppe gesperrt. Ändern geht erst wieder, wenn er die Sperre aufhebt. |
| „Der Speicher deiner Schule ist voll.“ | Die Regel **Speicher der ganzen Gruppe** greift. Ein Superadmin erhöht sie unter **Regeln**, oder die Lehrkräfte löschen nicht mehr gebrauchte Seiten. |
| „Das ist die Standardgruppe. Bitte bestätige ausdrücklich …“ | Setze im Dialog den Haken „Ich will sie trotzdem sperren“. |
| Eine Funktion ist für die Instanz eingeschaltet, fehlt aber in einer Gruppe | Die Gruppe hat unter **Einstellungen** einen eigenen Wert „aus“, oder das Recht ist unter **Regeln** gesperrt. |
| Du änderst einen Wert unter „Einstellungen“ der Instanz, und in einer Gruppe ändert sich nichts | Die Gruppe hat dafür einen eigenen Wert. Nimm ihn unter Admin → Gruppen → **Einstellungen** zurück. |
| Im Dialog „Einstellungen“ fehlt der Knopf „Speichern“ | Du bist Admin der Gruppe. Die Werte ändert nur ein Superadmin. |
| „Die IServ-Anmeldung lässt sich erst einschalten, wenn die Zugangsdaten vollständig sind.“ | Adresse, Client-ID oder Client-Secret fehlen noch. |
| „Dieses Recht ist für die Gruppe des Kontos gesperrt.“ | Eine Regel der Gruppe sperrt das Recht. Nur ein Superadmin hebt sie auf. |
| Ein Admin findet ein Konto nicht. | Das Konto gehört zu einer anderen Gruppe. Ein Superadmin sieht es mit **Alle Benutzer anzeigen**. |
