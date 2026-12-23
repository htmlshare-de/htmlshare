---
titel: Häufige Fragen
rolle: admin
routen: []
nur_superadmin: false
stand: 2026-12-20
---

Kurze Antworten auf Fragen, die in der Verwaltung immer wieder auftauchen. Jede Antwort verweist auf die Seite mit den Einzelheiten.

## Rollen und Rechte

**Was ist der Unterschied zwischen Admin und Superadmin?**
Admins verwalten Konten, Rechte der Lehrkräfte und die Einstellungen des Alltags. Superadmins betreiben die Installation: Sie haben immer alle Rechte und stellen Adressen, Mail, Sicherheit, Updates und die Schalter ganzer Funktionen ein. Siehe [Rollen und Rechte](rollen-und-rechte.md).

**Warum sehe ich einen Menüpunkt nicht, den meine Kollegin sieht?**
Die Punkte im Menü **Admin** richten sich nach den Rechten des Kontos. Einzelne Konten können von ihrer Rolle abweichen. Ein Superadmin kann das unter Admin → Benutzer → **Rechte …** ansehen.

**Kann ich einer einzelnen Lehrkraft eine Funktion geben oder nehmen?**
Ja, über Admin → Benutzer → drei Punkte → **Rechte …**. Das Konto trägt danach das Kennzeichen „eigene Rechte“. Siehe [Rollen und Rechte](rollen-und-rechte.md).

**Ich habe ein Recht vergeben, aber die Funktion erscheint nicht. Warum?**
Ein Recht wirkt nur, wenn die Funktion auf der Instanz eingeschaltet ist. Unter dem Recht steht dann „Auf dieser Instanz ausgeschaltet“. Außerdem kann das Konto im Standardmodus sein, der manche Funktionen nur ausblendet. Siehe [Konfiguration](konfiguration.md).

**Sperrt der Standardmodus Funktionen?**
Nein. Er blendet nur Einstiege aus. Jede Person kann im Konto-Menü den Expertenmodus einschalten. Zum Sperren entziehst du das Recht.

**Können Admins die Seiten anderer Lehrkräfte sehen?**
In der Vorgabe nicht. Dafür gibt es das Recht „Inhalte anderer Konten einsehen und bearbeiten“, das ein Superadmin der Rolle Admin oder einzelnen Admin-Konten geben kann. Jede Änderung daran steht im Audit-Log.

**Wie viele Superadmins sollte es geben?**
Mindestens zwei. Der letzte aktive Superadmin lässt sich nicht entfernen, aber wenn er ausfällt, hilft nur noch die Kommandozeile des Servers.

## Konten

**Was ist der Unterschied zwischen Deaktivieren und Löschen?**
Deaktivieren sperrt das Konto auf unbestimmte Zeit; alles bleibt erhalten. Löschen legt das Konto in den Papierkorb; nach der Papierkorb-Frist wird es mit allen Daten endgültig gelöscht. In beiden Fällen sind die Freigaben sofort nicht mehr erreichbar. Siehe [Benutzer verwalten](benutzer.md).

**Eine Lehrkraft verlässt die Schule. Was tue ich?**
Bitte sie, Material, das bleiben soll, vorher über den Postkorb an Kolleg:innen zu senden oder zu exportieren. Lösche dann das Konto. Angenommene Sendungen bleiben bei den Kolleg:innen.

**Kann ich ein gelöschtes Konto zurückholen?**
Ja, innerhalb der Papierkorb-Frist: Filter **Gelöscht** → **Wiederherstellen**. API-Tokens bleiben beendet. Nach „Endgültig löschen“ geht es nicht mehr.

**Wie lade ich viele Personen auf einmal ein?**
Mit [Einladungscodes](einladungscodes.md): ein Druckbogen mit einem Code je Person oder ein Code für die ganze Gruppe. Oder über die Anmeldung mit IServ, die Konten beim ersten Anmelden automatisch anlegt.

**Es ist kein Mailversand eingerichtet. Kann ich trotzdem einladen?**
Ja. Die App zeigt den Einladungs-Link an, und du gibst ihn selbst weiter.

**Was bedeutet „ohne Zugangsdaten“?**
Die Person hat sich über einen Einladungscode registriert und weder E-Mail noch Passwort hinterlegt. Sie kommt nur über den noch angemeldeten Browser hinein. Mit **Anmelde-Link erzeugen** gibst du ihr einen neuen Zugang.

**Wie gebe ich einem Konto mehr Speicher?**
Admin → Benutzer → **Bearbeiten** → **Eigener Wert**. Für alle Konten zugleich änderst du die Vorgabe unter Admin → Einstellungen → „Speicher je Konto“.

**Kann ich mehrere Schulen oder Kurse auf einer Instanz führen?**
Ja, mit [Gruppen](gruppen.md). Ein Superadmin schaltet sie unter Admin → Gruppen ein. Jedes Konto gehört dann zu genau einer Gruppe, Admins verwalten nur ihre Gruppe, und im Postkorb sieht man nur die eigene Gruppe.

**Ich bin Admin und finde ein Konto nicht. Woran liegt das?**
Bei eingeschalteten Gruppen siehst du nur die Konten deiner Gruppe. Das Konto gehört vermutlich zu einer anderen; ein Superadmin sieht es mit „Alle Benutzer anzeigen“ und kann es umhängen.

**Mir fehlen plötzlich die Menüpunkte „Berechtigungen“ und „Einstellungen“.**
Ein Superadmin hat die Gruppen eingeschaltet. Was für alle Gruppen gilt, ändern dann nur noch Superadmins. Deine Gruppe verwaltest du weiter unter Benutzer und Einladungscodes.

**Wie lege ich für eine Fortbildung eine eigene Gruppe an?**
Als Superadmin unter Admin → Einladungscodes → Neue Einladung: Wähle bei „Gruppe“ den Eintrag „Neue Gruppe …“ und trage den Namen ein. Wer den Code einlöst, landet in dieser Gruppe.

## Sicherheit

**Muss ich die Zwei-Faktor-Anmeldung einschalten?**
Sie ist in der Vorgabe aus. Für Konten mit Verwaltungsrechten ist sie sehr zu empfehlen. Für Updates aus dem Admin-Bereich und das Ernennen von Superadmins ist sie immer Pflicht. Siehe [Konfiguration](konfiguration.md).

**Betrifft die Zwei-Faktor-Anmeldung auch Lehrkräfte?**
Nein. Sie schützt nur den Admin-Bereich. Die Anmeldung selbst bleibt für alle unverändert.

**Ich habe mein Handy verloren. Wie komme ich in den Admin-Bereich?**
Mit einem Wiederherstellungscode. Hast du keinen, setzt ein anderer Admin deine Zwei-Faktor-Anmeldung zurück. Gibt es niemanden, hilft der Befehl `reset-2fa` auf dem Server. Siehe [Fehlersuche](fehlersuche.md).

**Warum zwei Adressen für eine App?**
Hochgeladene Seiten enthalten fremde Skripte. Unter einer eigenen Adresse können sie die Anmeldung der Lehrkräfte nicht auslesen. Siehe [Installation](installation.md).

**Was sind API-Tokens, und sollte ich sie erlauben?**
Ein API-Token ist ein Schlüssel, mit dem ein Programm im Namen eines Kontos arbeitet. Wer sie nicht braucht, schaltet sie unter Admin → **Einstellungen**, Reiter **API und KI**, aus oder entzieht den Lehrkräften das Recht. Laufzeit und Anzahl begrenzt du unter Admin → Berechtigungen im Reiter **API-Tokens**.

## Daten und Datenschutz

**Speichert HTMLShare Daten von Schüler:innen?**
In der Vorgabe nur einen Prüfwert der IP-Adresse je Aufruf für die Statistik, keine Namen und keine Konten. Eingaben werden nur gespeichert, wenn ein Superadmin die Funktion einschaltet und eine Lehrkraft sie an einer Freigabe aktiviert. Siehe [Datenschutz](datenschutz.md).

**Wie lange bleibt das Audit-Log erhalten?**
In der Vorgabe unbegrenzt. Ein Superadmin setzt unter Admin → **Einstellungen**, Reiter **Sicherung und Fristen**, Karte „Audit-Log“, eine Frist in Tagen.

**Wie lange bleiben gelöschte Seiten und Konten im Papierkorb?**
So lange, wie unter Admin → Einstellungen → „Papierkorb“ eingestellt ist. Die Vorgabe ist 30 Tage.

**Wo trage ich Impressum und Datenschutzerklärung ein?**
Unter Admin → Einstellungen, Reiter **Anmeldung und Konten**, in der Karte „Registrierung & Startseite“. Siehe [Nutzungsbedingungen](nutzungsbedingungen.md).

**Müssen nach einer Änderung der Nutzungsbedingungen alle neu zustimmen?**
Ja, außer du setzt beim Speichern das Häkchen „Trivial-Korrektur“. Siehe [Nutzungsbedingungen](nutzungsbedingungen.md).

**Kann ich die Hilfe öffentlich zeigen?**
Ja, die Hilfe für Lehrkräfte. Ein Superadmin schaltet unter Admin → **Einstellungen**, Reiter **Allgemein**, Karte „Hilfe öffentlich zeigen“, den Schalter **Hilfe für Lehrkräfte öffentlich zeigen** ein. Voraussetzung sind Impressum und Datenschutz. Die Hilfe ist dann unter `/info/hilfe` ohne Anmeldung lesbar, auch für Suchmaschinen. Die Hilfe für die Administration bleibt immer hinter der Anmeldung. Siehe [Konfiguration](konfiguration.md).

**Warum fehlen in der öffentlichen Hilfe einzelne Seiten?**
Eine Hilfeseite erscheint dort nur, wenn ihre Funktion an der Instanz eingeschaltet ist, zum Beispiel die Seite „Videos“ nur mit „Videos erlauben“. Welche Seiten gerade fehlen, zeigt die Karte „Hilfe öffentlich zeigen“.

**Kann ich die Startseite für Besucher gestalten?**
Ja. Unter Admin → Einstellungen → „Registrierung & Startseite“ schaltest du **Infoseite statt Anmeldeseite zeigen** ein und wählst eine deiner öffentlichen Seiten ohne Passwort.

## Betrieb

**Ist HTMLShare Open Source? Wo finde ich den Code?**
Ja, unter der Lizenz AGPL-3.0. Das Originalprojekt liegt auf GitHub: <https://github.com/htmlshare-de/htmlshare>. Die Seite [Über HTMLShare](/ueber) zeigt Lizenz und Code dieser Instanz. Betreibst du eine veränderte Fassung, trag ihre Adresse unter Admin → Einstellungen in der Karte **Quellcode** ein (siehe [Konfiguration](konfiguration.md)).

**Wie sehe ich, welche Version läuft?**
Oben auf der Seite Admin → **Updates und Wartung** stehen Version, Commit und Datenbank-Revision (nur Superadmin). Die Version steht außerdem auf der Admin-Übersicht in der Kachel **Instanz**.

**Wie spiele ich ein Update ein?**
Auf dem Server mit `sh scripts/deploy.sh <version>` oder, wenn der Update-Dienst eingerichtet ist, über die Karte „Version und Updates“. Vor jedem Update wird die Datenbank gesichert. Siehe [Backup und Update](backup-und-update.md).

**Kann ich auf eine ältere Version zurück?**
Nicht mit dem normalen Update. Scheitert ein Update, bevor die Datenbank angepasst wurde, läuft automatisch wieder die alte Version. Sonst geht es nur über die Sicherung von vor dem Update.

**Wird alles automatisch gesichert?**
Nein. Automatisch gesichert wird nur die Datenbank, täglich, auf demselben Server. Die hochgeladenen Dateien und die Datei `.env` musst du selbst sichern. Siehe [Backup und Update](backup-und-update.md).

**Wie informiere ich alle über eine Wartung?**
Mit dem Banner in der App und der Wartungs-Mail unter Admin → **Banner und Mails**. Bei einem Update aus dem Admin-Bereich kannst du den Banner gleich mit setzen lassen. Siehe [Banner und Mails](mitteilungen.md) und [Updates und Wartung](wartung.md).

**Kann ich Name, Farbe und Icon der App ändern?**
Ja, unter Admin → Einstellungen in den Karten „App-Icon“ und „Branding & Subdomains“.

**Wie groß dürfen Uploads sein?**
Das bestimmt `MAX_UPLOAD_MB` in der Datei `.env` auf dem Server (Vorgabe 10 MB). Für SCORM-Pakete und für Videos gilt je eine eigene Grenze unter Admin → **Einstellungen**, Reiter **Funktionen** (Videos: Vorgabe 20 MB, höchstens 50 MB). Der Reverse Proxy muss Uploads dieser Größe durchlassen.
