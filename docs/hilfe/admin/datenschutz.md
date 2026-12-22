---
titel: Datenschutz
rolle: admin
routen: []
nur_superadmin: false
stand: 2026-12-20
---

Diese Seite gibt dir einen Überblick, welche personenbezogenen Daten HTMLShare speichert, wo sie liegen und wann sie gelöscht werden. Sie hilft dir beim Ausfüllen des Verarbeitungsverzeichnisses und beim Beantworten von Auskunfts- und Löschanfragen. Sie ersetzt nicht die Prüfung durch die Datenschutzbeauftragte bzw. den Datenschutzbeauftragten deiner Schule.

## Wo Daten liegen

Alle Daten liegen auf deinem Server, an drei Stellen:

| Ort | Inhalt |
|---|---|
| Datenbank | Konten, Verzeichnis der Seiten und Ordner, Freigaben, Einstellungen, Protokolle, gespeicherte Eingaben |
| Dateiablage (`uploads`) | hochgeladene Dateien der Seiten, Vorschaubilder, Sicherungen der Konten |
| Arbeitsplatz der Video-Umwandlung (`video-in`, `video-out`) | Originale und halbfertige Videos, nur solange eine Umwandlung läuft oder auf eine Entscheidung wartet |
| Sicherungen der Datenbank | tägliche Kopien der Datenbank und Kopien vor jedem Update |

An Dritte gibt HTMLShare von sich aus nichts weiter. Ausnahmen entstehen nur durch das, was du einschaltest oder was Lehrkräfte selbst verbinden; sie stehen im Abschnitt „Wer Daten von außen erhält“.

## Welche Daten gespeichert werden

### Konten (Lehrkräfte, Admins, Superadmins)

| Daten | Bemerkung |
|---|---|
| Vorname, Nachname, E-Mail-Adresse | E-Mail ist zugleich der Anmeldename; Konten aus Einladungscodes können ohne E-Mail bestehen |
| Passwort | nur als Prüfwert, nie im Klartext |
| Rolle, Status (aktiv, gesperrt, gelöscht), eigene Rechte | |
| Speicherkontingent, Einstellungen im Profil (Darstellung, Benachrichtigungen, Modus) | |
| wer das Konto eingeladen hat, Zeitpunkte von Anlage, Änderung, Löschung | |
| Zustimmung zu den Nutzungsbedingungen | Version und Zeitpunkt |
| Verknüpfung mit IServ | nur wenn die Anmeldung über IServ genutzt wird |
| Zwei-Faktor-Anmeldung | Geheimnis verschlüsselt, Wiederherstellungscodes nur als Prüfwert |

### Anmeldung und Zugänge

| Daten | Bemerkung |
|---|---|
| Sitzungen | zufällige Kennung im Cookie, endet nach längerer Inaktivität |
| Gemerkte Schule (nur mit Gruppen und IServ) | Cookie `hs_group` mit dem Kürzel der Gruppe, ein Jahr; enthält keine Angaben zur Person |
| Einladungs- und Reset-Links | nur als Prüfwert gespeichert; gültig laut „Token-Gültigkeitsdauer“ (Vorgabe 7 Tage) |
| API-Tokens | nur als Prüfwert plus die ersten Zeichen; dazu Name, Rechte, Ablauf, letzte Nutzung |
| Verbundene Apps (KI-Assistenten) | welche App, welche Rechte, letzte Nutzung |
| Zuordnungen zu Partner-Apps | Konto, Partner-App, wer wann bestätigt hat; die vorgeschlagene E-Mail-Adresse wird bei der Entscheidung gelöscht |

### Inhalte der Lehrkräfte

Titel, Ordner, Tags, hochgeladene Dateien mit ihren Versionen, Freigaben mit Passwort-Prüfwert und Ablaufdatum, der Bericht des Datenschutz-Checks je Version, Vorschaubilder, Zugangsdaten einer GitHub-Anbindung (verschlüsselt), Sendungen im Postkorb.

Ob in den hochgeladenen Seiten selbst personenbezogene Daten stehen, liegt in der Verantwortung der Lehrkraft.

Ist „YouTube-Videos teilen“ an, speichert eine YouTube-Seite die Video-ID, den Ausschnitt, Titel und Kanal des Videos und das Startbild. Diese Angaben holt der Server beim Anlegen einmal bei YouTube; YouTube sieht dabei die IP-Adresse des Servers, keine Daten der Lehrkraft oder der Schüler:innen.

Ergänze vor dem Einschalten die Datenschutzerklärung der Instanz. Eine Vorlage, die du an eure Instanz anpasst:

> **YouTube-Videos.** Lehrkräfte können YouTube-Videos über eine eigene Seite dieser Instanz teilen. Beim Öffnen einer solchen Seite werden nur Titel und Startbild von unserem Server geladen; es werden keine Daten an YouTube übertragen. Erst wenn du auf „Abspielen“ klickst oder auf deinem Gerät „Immer erlauben“ gewählt hast, lädt dein Browser das Video von YouTube (Google Ireland Limited, Gordon House, Barrow Street, Dublin 4, Irland) über die Adresse youtube-nocookie.com. Dabei erhält Google deine IP-Adresse, Angaben zu deinem Gerät und Browser und die Adresse unserer Instanz; Google kann Daten auch in die USA übermitteln und Werbung zeigen. Rechtsgrundlage ist deine Einwilligung durch den Klick (Art. 6 Abs. 1 lit. a DSGVO, § 25 Abs. 1 TDDDG). Die Wahl „Immer erlauben“ speichert nur dein Browser; du kannst sie unter dem Video mit „Erlaubnis zurücknehmen“ widerrufen. Informationen von Google: https://policies.google.com/privacy

Ist zusätzlich „Offline vorhalten“ an, lädt der **Server** ein Video einmal von YouTube herunter, wenn eine Lehrkraft das beauftragt und bestätigt, dass sie es so nutzen darf. YouTube sieht dabei nur die IP-Adresse des Servers und die Video-ID. Danach liefert eure Instanz das Video selbst aus; beim Abspielen geht nichts an YouTube. Gespeichert werden je Auftrag die Angaben der Video-Umwandlung (unten), dazu Video-ID, Ausschnitt und die gewählte Grundlage (eigenes Video, Erlaubnis, freie Lizenz); die Bestätigung steht mit Zeitpunkt und Konto im Audit-Log. Ergänzt die Vorlage oben in dem Fall um diesen Satz:

> Manche Videos halten wir mit Erlaubnis der Rechteinhaber oder unter einer freien Lizenz auf unserem eigenen Server vor. Diese Videos spielen ohne Verbindung zu YouTube ab; dabei werden keine Daten an Google übertragen.

Ist die Video-Umwandlung an, kommt je Auftrag eine Zeile mit Dateiname und Größe des Originals, Titel, Ziel-Ordner, technischen Angaben (Länge, Auflösung, Format), Fortschritt und Fehlertext dazu. Die Umwandlung geschieht auf eurem Server und entfernt eingebettete Angaben wie Aufnahmeort und Gerät. Das Original wird danach gelöscht.

### Aufrufe freigegebener Seiten

Für die Statistik speichert die App je Aufruf, welche Seite wann geöffnet wurde, und einen **Prüfwert der IP-Adresse**. Die IP-Adresse selbst wird nicht im Klartext gespeichert und lässt sich aus dem Prüfwert nicht zurückrechnen. Gleiche Adressen ergeben aber gleiche Prüfwerte, sodass Wiederbesuche grob unterscheidbar sind. Beim Öffnen freigegebener Seiten setzt die App nur ein technisch notwendiges Cookie gegen gefälschte Anfragen (`csrftoken`): einen Zufallswert ohne Bezug zur Person, der beim Schließen des Browsers verfällt. Anmelde-, Sitzungs- oder Tracking-Cookies gibt es dort nicht.

Schüler:innen haben kein Konto. Über einen Aufruf allein sind sie nicht identifizierbar.

Die einzelnen Aufrufe löscht die App nach 90 Tagen.

### Statistik der Last

Für die [Statistik](statistik.md) zählt die App je Tag, Konto und Seite Summen: Aufrufe, ausgelieferte und hochgeladene MB, Läufe des Renderers, Minuten der Video-Umwandlung, Anfragen mit Token und den Speicherstand. Dazu kommen je Stunde Summen je Gruppe, ohne Konto und Seite. Es gibt keine IP-Adresse, keinen Prüfwert und keine Uhrzeit einzelner Aufrufe. Die Summen je Stunde werden nach 8 Tagen gelöscht, die Summen je Tag nach 13 Monaten. Sehen können sie Superadmins und die Admins der eigenen Gruppe.

### Hilfe ohne Anmeldung

Schaltet ein Superadmin **Hilfe für Lehrkräfte öffentlich zeigen** ein (siehe [Konfiguration](konfiguration.md)), sind die Hilfeseiten für Lehrkräfte mit ihren Bildern für alle lesbar, auch für Suchmaschinen. Die Vorgabe ist aus.

- **Was dabei anfällt:** Die App setzt beim Lesen der öffentlichen Hilfe kein Cookie und speichert keinen Aufruf, auch keinen Prüfwert der IP-Adresse. Es gibt keine Statistik der Besucher. Wie bei jedem Abruf sieht der Server die IP-Adresse des Geräts; ob ein vorgeschalteter Proxy sie protokolliert, regelt euer Betrieb.
- **Was gezeigt wird:** nur Hilfetexte, Bilder und Videos, die zur Software gehören. Die Bilder und Videos stammen aus einer Demo-Instanz mit erfundenen Namen und Seiten. Inhalte, Konten oder Freigaben eurer Lehrkräfte erscheinen dort nicht.
- **Kontaktadresse:** Steht unter „Kontakt der Administration“ eine E-Mail-Adresse, erscheint sie mit dem Namen auf jeder öffentlichen Hilfeseite. Trag dort eine Adresse ein, die öffentlich stehen darf, am besten ein Funktionspostfach.
- **Voraussetzung:** Impressum und Datenschutz müssen gefüllt sein. Fehlt einer der Texte, zeigt die App die öffentliche Hilfe nicht.

Ergänze vor dem Einschalten die Datenschutzerklärung der Instanz um einen Absatz zur öffentlichen Hilfe.

### Audit-Log

Je Ereignis: handelndes Konto, Art des Ereignisses, betroffenes Objekt, Zusatzangaben (nie Passwörter oder Schlüssel), Prüfwert der IP-Adresse, Browser-Kennung, Zeitpunkt. Siehe [Audit-Log](audit-log.md).

### Protokoll der Zugriffsgrenzen

Erreicht jemand eine Zugriffsgrenze oder verbraucht eine Adresse sie zu 80 %, speichert die App: die Grenze, das Zeitfenster von 5 Minuten, die Zahl der Treffer, die **IP-Adresse im Klartext** und, wo es eine gibt, die betroffene Sache (die eingegebene E-Mail-Adresse bei der Anmeldung, die Freigabe oder das Konto). Codes und Passwörter werden nicht gespeichert. Der Klartext ist nötig, damit ein Superadmin die Adresse einer Schule als Schulnetz eintragen kann. Alle Einträge werden nach 7 Tagen gelöscht. Adressen sehen nur Superadmins; der Admin einer Gruppe sieht die betroffenen Konten und Freigaben seiner Gruppe ohne Adressen. Die Tagesmail an die Superadmins enthält die fünf Adressen mit den meisten Treffern. Siehe [Konfiguration](konfiguration.md), „Zugriffsgrenzen“.

### Meldungen („Seite melden“)

Meldet jemand eine Freigabe, speichert die App: die Freigabe, den gewählten Grund, den Text der Meldung, die freiwillig angegebene E-Mail-Adresse, den Zeitpunkt und einen Prüfwert der IP-Adresse der meldenden Person (nicht die Adresse selbst). Ein Konto braucht die meldende Person nicht. Die Angaben sehen Superadmins und, bei Gruppen, die Admins der Gruppe, zu der die Freigabe gehört. Im Audit-Log stehen nur die Freigabe und der Grund, nicht der Text und nicht die Kontakt-Adresse.

### Feedback

Ist der Feedback-Knopf eingeschaltet, schickt eine Lehrkraft auf eigenen Wunsch Text, Screenshots und eine Sprachnachricht als Mail an die eingetragene Adresse. Mitgeschickt werden Name, E-Mail-Adresse, Rolle, Gruppe, die geöffnete Seite, die Version der App, der Browser und die Bildschirmgröße. Die Instanz speichert davon nichts. Im Audit-Log stehen nur Art und Zahlen, nicht der Inhalt. Das Fenster sagt, dass das Feedback beim Empfänger von einer KI zusammengefasst und ausgewertet wird, und bittet, keine Daten von Schüler:innen auf Screenshots zu zeigen. Nenne in der Datenschutzerklärung der Instanz den Empfänger und den KI-Dienst.

### Mein Wissen

Ist [Mein Wissen](../lehrkraefte/mein-wissen.md) an, speichert die App je Konto Hausregeln, Wissen zu Seitenarten und Vorlagen mit allen Versionen: Schlüssel, Titel, „Wann passt es?“, Text bzw. HTML, Zeitpunkt, Herkunft (Lehrkraft, Name der verbundenen KI, Wissensblock, Sicherung) und den Grund eines offenen Vorschlags. Admins sehen die Einträge anderer Konten nicht. Im Audit-Log stehen nur Art, Schlüssel und Version, nie der Text. Die Einträge gehören zum Konto, reisen mit der Sicherung und werden mit dem Konto gelöscht. Was eine Lehrkraft hier ablegt, liest jede KI, die sie verbindet; das Fenster und die Hilfe bitten, keine Daten über Schüler:innen abzulegen.

Vorlage für die Datenschutzerklärung:

> **Mein Wissen.** Lehrkräfte können auf dieser Instanz Hausregeln, Wissen zu Seitenarten und Vorlagen für ihre Seiten ablegen. Diese Einträge speichern wir auf unserem Server zusammen mit dem Konto, mit Versionen und der Angabe, wer sie geschrieben hat. Verbindet eine Lehrkraft selbst einen KI-Assistenten mit ihrem Konto, liest dieser die Einträge und kann neue vorschlagen; dabei gehen die Einträge an den Anbieter dieses Assistenten. Welcher Anbieter das ist, entscheidet die Lehrkraft. Rechtsgrundlage ist Art. 6 Abs. 1 lit. e DSGVO in Verbindung mit dem Schulrecht des Landes. Die Lehrkraft kann Mein Wissen im Profil abschalten, die Einträge herunterladen und löschen; mit dem Konto werden sie gelöscht. Daten über Schüler:innen gehören nicht in Mein Wissen.

### Gruppen

Sind [Gruppen](gruppen.md) eingeschaltet, speichert die App zu jedem Konto, zu jeder Einladung und zu jedem neuen Eintrag im Audit-Log die Gruppe. Admins sehen nur die Konten und Einträge ihrer Gruppe; Lehrkräfte sehen im Postkorb nur Namen aus ihrer Gruppe. Superadmins sehen weiterhin alles.

Gibt ein Superadmin dem Admin einer Gruppe die Einrichtung des IServ frei und ändert dieser die Verbindung, bekommen alle Superadmins eine Mail mit Name und E-Mail-Adresse des Admins, der Gruppe und der alten und neuen IServ-Adresse. Client-ID und Secret stehen nie in der Mail.

Nutzen mehrere Schulen dieselbe Instanz, verarbeitet der Betreiber Daten für mehrere Verantwortliche. Kläre vor dem Start mit jeder Schule die Auftragsverarbeitung.

## Eingaben der Schüler:innen

Diese Daten entstehen nur, wenn ein Superadmin „Speichern von Eingaben erlauben“ eingeschaltet hat **und** eine Lehrkraft die Funktion an einer Freigabe aktiviert (siehe [Eingaben speichern](../lehrkraefte/eingaben-speichern.md)). In der Vorgabe ist die Funktion aus.

| Daten | Bemerkung |
|---|---|
| Code | zufällig vom Server vergeben; kein Name, kein Konto |
| Stand | was das Kind in die Seite eingegeben hat; Freitext kann beliebige Inhalte enthalten |
| Version der Seite, Zeitpunkte, optional „abgegeben“ und Ergebnis | |
| bei SCORM-Paketen: Lernstand, Status, Punkte, Bearbeitungszeit und gegebenenfalls Einzelantworten | das sind Leistungsdaten |

Am Stand werden keine IP-Adressen, Namen oder Gerätekennungen gespeichert. Der Code liegt zusätzlich im Browser des Geräts, nicht in einem Cookie.

**Personenbezug:** Der Code allein identifiziert niemanden. Ein Bezug entsteht, wenn ein Kind seinen Namen in ein Feld schreibt oder wenn die Lehrkraft Codes Kindern zuordnet.

**Wer die Eingaben sehen kann:** wer den Code kennt, und – je nach gewählter Stufe der Freigabe – die Lehrkraft, der die Freigabe gehört. Andere Lehrkräfte und Admins sehen sie in der Oberfläche nicht.

> **Achtung:** Alle freigegebenen Seiten einer Instanz laufen unter derselben Adresse (`pages.example.org`) und teilen sich im Browser eines Geräts denselben Speicher. Ein Skript in einer anderen Seite derselben Instanz kann deshalb auf demselben Gerät den Code eines Kindes lesen und dessen Stand abrufen oder ändern. Die Anmeldung der Lehrkräfte ist davon nicht betroffen. Lade deshalb nur Personen ein, denen du vertraust, und kläre das Einschalten der Funktion vorher mit der oder dem Datenschutzbeauftragten.

## Löschfristen

| Was | Wann es gelöscht wird | Wo einstellbar |
|---|---|---|
| Gelöschte Seiten, Ordner, Tags | nach der Papierkorb-Frist (Vorgabe 30 Tage) endgültig | Einstellungen → „Papierkorb“ |
| Gelöschte Konten | nach der Papierkorb-Frist endgültig, mit allen Seiten, Dateien, Freigaben, Eingaben, Sicherungen, Tokens und Zwei-Faktor-Daten; auf Wunsch sofort | Einstellungen → „Papierkorb“; sofort über [Benutzer verwalten](benutzer.md) |
| Abgelaufene Konten (befristete Konten nach dem Stichtag) | 90 Tage nach der Sperre endgültig, mit allen Seiten, Dateien, Freigaben, Eingaben, Sicherungen und Tokens (Frist 14 bis 365 Tage); vorher jederzeit durch ein neues Datum zurückholbar | Einstellungen → „Befristete Konten“ |
| Eingaben der Schüler:innen | nach der Aufbewahrungsfrist ab der letzten Änderung (Vorgabe 90 Tage); sofort mit der Freigabe; jederzeit durch die Lehrkraft | Einstellungen → „Eingaben speichern“ |
| Audit-Log | in der Vorgabe nie; mit Frist durch den nächtlichen Aufräumlauf | Einstellungen, Reiter „Sicherung und Fristen“ → „Audit-Log“ |
| Sicherungen der Konten | nach der Aufbewahrungsfrist (Vorgabe 7 Tage, höchstens 30); bei abgelaufenen Konten erst mit dem Konto | Einstellungen, Reiter „Sicherung und Fristen“ → „Sicherungen“ |
| Protokoll der Zugriffsgrenzen (mit IP-Adressen im Klartext) | nach 7 Tagen | – |
| Zähler der verschickten Mails (je Tag, Gruppe und Art; ohne Adressen und Betreffs) | nach 90 Tagen | – |
| Meldungen zu Freigaben | 90 Tage nach der Erledigung; offene bleiben bis zur Bearbeitung | – |
| Offene Sendungen im Postkorb | nach der Abholfrist (Vorgabe 30 Tage) | Einstellungen → „Versand an Kolleg:innen (Postkorb)“ |
| Originale der Video-Umwandlung | sofort nach der Umwandlung oder dem Abbrechen; nach einem Fehler oder ohne gewählte Größe nach 24 Stunden | – |
| Aufträge der Video-Umwandlung (ohne das Video) | 30 Tage nach dem Ende | – |
| Einladungs- und Reset-Links | mit Einlösung oder Ablauf ungültig | Einstellungen → „Token-Gültigkeitsdauer“ |
| Verbundene Apps | sofort unwirksam durch „Trennen“; beendete Verbindungen werden 30 Tage später gelöscht | – |
| Einzelne Aufrufe freigegebener Seiten (mit Prüfwert der IP-Adresse) | nach 90 Tagen | – |
| Statistik der Last je Stunde und Gruppe | nach 8 Tagen | – |
| Statistik der Last je Tag, Konto und Seite (Summen, ohne IP) | nach 13 Monaten | – |
| Tägliche Sicherungen der Datenbank | nach 30 Tagen | – |
| Sicherungen vor Updates | die letzten 10 bleiben | Datei der Instanz auf dem Server, siehe [Backup und Update](backup-und-update.md) |

Der nächtliche Aufräumlauf erledigt das endgültige Löschen von selbst.

## Die Frist für das Audit-Log

Das Audit-Log enthält Angaben zu Lehrkräften (wer hat wann was getan). In der Vorgabe wird es nie gelöscht. Lege mit der oder dem Datenschutzbeauftragten eine Frist fest, die zu eurem Zweck passt, und trage sie ein:

1. Öffne als Superadmin Admin → **Einstellungen** und wähle den Reiter **Sicherung und Fristen**.
2. Trage in der Karte „Audit-Log“ bei **Einträge löschen nach (Tage)** die Frist ein (0 bis 3650; 0 = nie löschen).
3. Klicke auf **Speichern**.

Ältere Einträge verschwinden beim nächsten nächtlichen Aufräumlauf. Wird ein Konto endgültig gelöscht, bleiben seine Einträge erhalten, aber Name, E-Mail und Browser-Kennung werden daraus entfernt.

## Sicherungen

Sicherungen enthalten personenbezogene Daten und brauchen denselben Schutz wie die Instanz selbst.

**Sicherungen der Datenbank (Server):** Sie enthalten alles aus der Datenbank, also auch Konten, Protokolle und gespeicherte Eingaben. Ein endgültig gelöschtes Konto steht noch so lange in älteren Sicherungen, bis diese ablaufen (tägliche Sicherungen nach 30 Tagen). Spielst du eine alte Sicherung zurück, kommen inzwischen gelöschte Daten zurück; lösche sie danach erneut. Sichere den Server nur an Orte, die für diese Daten zulässig sind.

**Sicherungen der Konten (Lehrkräfte):** Eine Lehrkraft kann ihr Konto als ZIP sichern (siehe [Sicherung](../lehrkraefte/sicherung.md)). Enthalten sind Seiten, Ordner, Tags, Freigaben samt Passwort-Prüfwerten und Profil-Einstellungen. Nicht enthalten sind Statistik und API-Tokens. Eingaben der Schüler:innen sind nur dabei, wenn ein Superadmin „Eingaben in Sicherungen erlauben“ eingeschaltet hat und die Lehrkraft sie beim Anfordern ausdrücklich mitnimmt; automatische Sicherungen enthalten nie Eingaben.

> **Achtung:** Die Option „Download-Link ohne Anmeldung in der Mail“ gibt die ganze Sicherung an jede Person, die die Mail liest. Lass sie aus, wenn Postfächer geteilt oder Mails weitergeleitet werden. Eine heruntergeladene Sicherung liegt danach auf dem Gerät der Lehrkraft und damit außerhalb deiner Kontrolle.

## Wer Daten von außen erhält

| Empfänger | Was | Wann |
|---|---|---|
| Mailserver bzw. Mailanbieter | E-Mail-Adressen der Empfänger:innen und der Inhalt der Mails (Einladung, Reset, Erinnerungen, Wartung) | sobald der Mailversand eingerichtet ist; bei einem externen Anbieter ist ein Vertrag zur Auftragsverarbeitung nötig |
| IServ der Schule | Anmeldung der Lehrkraft | nur wenn die Anmeldung über IServ eingeschaltet ist |
| GitHub | Abruf von Dateien aus dem Repository der Lehrkraft | nur wenn eine Lehrkraft die GitHub-Anbindung nutzt |
| Anbieter eines KI-Assistenten | Inhalte der eigenen Seiten der Lehrkraft; mit „Skills und Aufräum-Werkzeuge“ auch Titel, Ordner und Größe aller ihrer Seiten; mit „Mein Wissen“ auch ihre Hausregeln, Themen und Vorlagen | nur wenn „MCP-Endpunkt für KI-Assistenten erlauben“ an ist und die Lehrkraft selbst einen Assistenten verbindet |
| Empfänger des Feedbacks (die eingetragene Adresse) | Text, Screenshots, Sprachnachricht, Name, E-Mail-Adresse, Gruppe, Seite, Version und Browser der Lehrkraft | nur wenn der Feedback-Knopf eingeschaltet ist und eine Lehrkraft selbst Feedback schickt; der Entwickler wertet es mit Hilfe eines KI-Dienstes aus |
| Partner-App | Status der Zuordnung und Grenzen für Uploads; keine Namen, Inhalte oder Daten von Schüler:innen | nur wenn Partner-Apps erlaubt sind und die Zuordnung bestätigt ist |
| Anbieter, die eine hochgeladene Seite einbindet (Schriften, Videos, Skripte) | IP-Adresse des Geräts, das die Seite öffnet | abhängig von der Seite; der Datenschutz-Check weist die Lehrkraft nach dem Upload darauf hin |
| YouTube (Google, USA) | IP-Adresse und Gerätedaten der Schülerin oder des Schülers, Adresse eurer Instanz als Herkunft | nur bei YouTube-Seiten, die nicht offline vorgehalten sind, und erst, wenn jemand auf **Abspielen** klickt oder es auf dem Gerät dauerhaft erlaubt hat. Beim Offline vorhalten sieht YouTube nur die IP-Adresse des Servers und die Video-ID |

Für die Vorschaubilder öffnet der Server jede Seite einmal selbst. Bindet die Seite fremde Inhalte ein, sieht deren Anbieter dabei die IP-Adresse des Servers, keine personenbezogenen Daten.

Dasselbe gilt für die Linksammlung: Speichert eine Lehrkraft die Adresse einer fremden Webseite, ruft der Server diese Seite einmal ab, um Titel und Vorschaubild zu holen. Die fremde Seite sieht die IP-Adresse des Servers, nicht die der Lehrkraft, und bekommt weder Cookies noch Angaben zum Konto. Gespeichert werden Adresse, Titel, Notiz und die Bilder der Kachel; sie gehören zum Konto der Lehrkraft und werden mit ihm gelöscht.

## Auskunft und Löschung

**Lehrkräfte**

- Auskunft: Die Stammdaten sieht jede Person im eigenen Profil. Die Einträge im Audit-Log zu einem Konto findest du über den Filter **Actor (User-ID)**.
- Berichtigung: Name und E-Mail änderst du unter [Benutzer verwalten](benutzer.md).
- Löschung: Konto löschen und, wenn es sofort sein soll, im Filter „Gelöscht“ **Endgültig löschen …** wählen.

**Schüler:innen**

- Ohne gespeicherte Eingaben gibt es zu Schüler:innen keine personenbezogenen Daten.
- Mit gespeicherten Eingaben läuft Auskunft und Löschung über den Code: Das Kind oder die Erziehungsberechtigten nennen der Lehrkraft den Code; die Lehrkraft löscht die Stände der Freigabe. Ohne Code lässt sich ein Stand keiner Person zuordnen.

## Was du vor dem Start klären solltest

1. Verarbeitungsverzeichnis mit der oder dem Datenschutzbeauftragten ausfüllen.
2. Texte für **Impressum** und **Datenschutz** eintragen (siehe [Nutzungsbedingungen](nutzungsbedingungen.md)).
3. Nutzungsbedingungen gegenlesen lassen.
4. Frist für das Audit-Log und den Papierkorb festlegen.
5. Entscheiden, ob „Eingaben speichern“, „Sicherungen“, der MCP-Endpunkt und Partner-Apps eingeschaltet werden.
6. Entscheiden, ob die Hilfe und die Videos für Lehrkräfte ohne Anmeldung lesbar sein sollen, und welche Kontaktadresse dann öffentlich steht.
7. Bei einem externen Mailanbieter den Vertrag zur Auftragsverarbeitung abschließen.
8. Klären, wohin die Sicherungen des Servers gehen und wer darauf zugreifen darf.
