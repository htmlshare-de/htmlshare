---
titel: Neuigkeiten
stand: 2026-12-21
---

Hier steht, was sich in der Hilfe und in der App geändert hat. Das Neueste steht oben.

## 21. Dezember 2026

### Lehrkräfte

- **Mein Wissen.** Unter deinem Namen oben → **Mein Wissen** legst du Hausregeln, Wissen zu Seitenarten wie Quiz oder Vokabelabfrage und Vorlagen ab. Jede KI, die du verbindest, liest dort nach und baut deine Seiten so, wie du sie haben willst. Das Wissen bleibt bei dir auf HTMLShare, nicht beim Anbieter der KI ([Mein Wissen](lehrkraefte/mein-wissen.md)).
- **Vorlagen.** An jeder HTML-Seite machst du mit ⋮ → **Als Vorlage verwenden …** eine Kopie zur Vorlage. Deine Vorlagen stehen im Dashboard links unter **Vorlagen**. Sie haben keine Freigabe; die Seite selbst bleibt, wie sie ist.
- **Vorschläge bestätigen.** Hausregeln, die eine KI schreibt, und Texte mit Adressen oder Skripten gelten erst, wenn du sie unter **Vorschläge** übernimmst.
- **KI-Prompt mit deinem Wissen.** Unter **Hilfe → KI-Prompt** kreuzt du **Mein Wissen einbeziehen** an. Neues Wissen aus dem Chat übernimmst du mit **Wissensblock einfügen**.
- **Neu verbinden.** Hast du einen KI-Assistenten schon früher verbunden, verbinde ihn einmal neu, damit er Mein Wissen lesen darf ([KI](lehrkraefte/ki.md)).

### Administration

- **Neuer Schalter „Mein Wissen erlauben“** unter Admin → **Einstellungen**, Reiter **Funktionen** (nur Superadmin), Vorgabe aus, je Gruppe ein- und ausschaltbar. Dazu Grenzen für Einträge je Konto und Größe je Text. Ergänzt vor dem Einschalten die Datenschutzerklärung; eine Vorlage steht unter [Datenschutz](admin/datenschutz.md) ([Konfiguration](admin/konfiguration.md)).

## 20. Dezember 2026

### Lehrkräfte

- **YouTube-Videos teilen.** Mit dem neuen roten YouTube-Knopf neben **Hochladen** machst du aus einer YouTube-Adresse eine eigene Seite. Deine Schüler:innen sehen zuerst Titel und Startbild von eurem Server; YouTube lädt erst, wenn sie auf **Abspielen** klicken. Eine kopierte Adresse fügst du einfach mit **Strg+V** ein ([YouTube-Videos teilen](lehrkraefte/youtube.md)).
- **Nur einen Ausschnitt zeigen.** Start und Ende gibst du beim Anlegen an oder später an der Kachel mit ⋮ → **Ausschnitt ändern**. Der Link bleibt gleich.
- **YouTube-Videos offline vorhalten (Beta).** Darfst du ein Video so nutzen (eigenes Video, Erlaubnis, freie Lizenz), holt der Server es auf Wunsch einmal herunter. Deine Schüler:innen sehen es dann ohne YouTube und ohne Werbung von eurem Server, auch wenn das Schulnetz YouTube sperrt. Der Link bleibt gleich ([Offline vorhalten](lehrkraefte/youtube.md#offline-vorhalten)).
- **Nutzungsbedingungen ergänzt.** In § 2 steht jetzt ausdrücklich: Du bist dafür verantwortlich, dass bei deinen Inhalten alle Rechte eingehalten werden, auch bei fremdem Material wie einem offline vorgehaltenen YouTube-Video. Beim nächsten Aufruf stimmst du einmal neu zu.
- **Speicher richtig gezählt.** Lädst du mehrere Dateien gleichzeitig hoch, zählt HTMLShare jede einzelne mit. Ist ein anderer Upload gerade sehr groß, kann es einen Moment dauern; in seltenen Fällen kommt der Hinweis, es gleich noch einmal zu versuchen.

### Administration

- **Neue Karte „Startprüfung“.** Bei jedem Start prüft HTMLShare die Einstellungen auf dem Server. Fällt dabei etwas auf, etwa ein Platzhalter aus der Beispiel-Datei, steht für Superadmins oben unter Admin → **Updates und Wartung** die Karte **Startprüfung** mit einem Vorschlag. Die App läuft trotzdem weiter ([Updates und Wartung](admin/wartung.md)).
- **Admin-Menü neu gegliedert.** Das Menü **Admin** ist jetzt ein Aufklappmenü mit fünf Abschnitten: **Personen**, **Gruppe**, **Aufsicht**, **Mitteilungen** und **Instanz**. Abschnitte, in denen du nichts siehst, fehlen ([Hilfe für die Administration](admin/index.md)).
- **Neue Startseite „Übersicht“.** Unter Admin → **Übersicht** zeigt je Abschnitt eine Kachel, was gerade ansteht: aktive und bald ablaufende Konten, offene Meldungen, Traffic, erreichte Zugriffsgrenzen, Banner, Version und neue Updates. Warnungen sind hervorgehoben. Admins einer Gruppe sehen die Zahlen ihrer Gruppe.
- **Einstellungen mit Reitern.** Die Seiten „Einstellungen“ und „System“ sind jetzt eine Seite mit sieben Reitern. Karten, die nur Superadmins ändern, tragen das Abzeichen **nur Superadmin**; Admins sehen sie nicht. Die Adresse merkt sich den Reiter ([Konfiguration](admin/konfiguration.md)).
- **„Wartung & Banner“ ist geteilt.** Banner, Wartungs-Mail und Update-Info stehen unter Admin → **Banner und Mails** ([Banner und Mails](admin/mitteilungen.md)). Version, Updates, automatische Updates und Vorschaubilder stehen unter Admin → **Updates und Wartung** (nur Superadmin), dort jetzt auch der Schalter **Updates im Admin-Bereich anzeigen** ([Updates und Wartung](admin/wartung.md)).
- **Alte Adressen leiten weiter.** Lesezeichen auf `/admin/system` führen zu den Einstellungen, `/admin/wartung` führt Superadmins zu „Updates und Wartung“ und alle anderen zu „Banner und Mails“.
- **Neuer Schalter „YouTube-Videos teilen erlauben“** unter Admin → **Einstellungen**, Reiter **Funktionen**, Vorgabe aus, je Gruppe abschaltbar. Ergänzt eure Datenschutzerklärung um einen Absatz zu YouTube; eine Vorlage steht in der Hilfe [Datenschutz](admin/datenschutz.md).
- **„Offline vorhalten erlauben“ (Beta)** auf derselben Karte, Vorgabe aus. Braucht die Video-Umwandlung und den Abrufdienst `ytfetch`, den der Betreiber des Servers einrichtet. Lehrkräfte bestätigen je Video, dass sie es so nutzen dürfen; das steht im Audit-Log. Rechtlich verantwortlich ist, wer den Schalter einschaltet ([Konfiguration](admin/konfiguration.md)).

## 15. Dezember 2026

### Lehrkräfte

- **Neuer Name: „KI & Verbindungen“.** Der Menüpunkt „API-Tokens“ heißt jetzt **KI & Verbindungen**. Ganz oben steht die Karte **Mit KI-Assistenten verbinden**, darunter deine verbundenen Apps. Die API-Tokens findest du weiter unten auf derselben Seite ([KI](lehrkraefte/ki.md)).
- **KI-Assistent verbinden in drei Schritten.** Adresse kopieren, in claude.ai einfügen, verbinden. Ein Knopf kopiert die richtige Adresse, ein Link öffnet die passende Seite von claude.ai. Die Karte erscheint jetzt auch im Standardmodus.
- **Kurzer Weg im Hilfe-Menü.** Unter dem Fragezeichen steht der neue Eintrag **KI-Assistent verbinden**.
- **Falsche Adresse? Klappt meist trotzdem.** Hast du nur die Domain oder die Adresse aus der Browserzeile eingetragen, verbindet sich claude.ai trotzdem.

### Administration

- **„Mit KI-Assistenten verbinden“ im Standardmodus.** Der Punkt gehört jetzt zur Vorgabe des Standardmodus. Hattet ihr die Liste schon angepasst, hat das Update ihn ergänzt. Abwählen kannst du ihn unter Admin → **Berechtigungen** im Reiter **Standardmodus** ([Rollen und Rechte](admin/rollen-und-rechte.md)).
- **Ersatzadressen für den MCP-Endpunkt.** Trägt eine Lehrkraft die Domain, `/mcp`, `/dashboard` oder `/einstellungen` als Adresse ein, leitet HTMLShare das intern an `/api/v1/mcp`. Das Audit-Log vermerkt es einmal am Tag je Verbindung als `mcp.alias_used` ([Konfiguration](admin/konfiguration.md)).
- **Update-Info mit Vorlage.** Unter Admin → **Wartung & Banner** wählst du bei der Update-Info jetzt eine gestaltete Vorlage zum Release, mit Bildern und einem Knopf zu eurer Instanz. Die erste stellt das Verbinden mit einem KI-Assistenten vor. Freitext geht weiter ([Wartung und Banner](admin/wartung.md)).

## 4. Dezember 2026

### Lehrkräfte

- **Video mit Sprecherstimme.** Das Video **Mit KI sortieren und aufräumen** wird jetzt gesprochen. Die Stimme ist KI-generiert; das steht auch unter dem Video. Die Untertitel zeigen den gesprochenen Text ([Ordner und Tags](lehrkraefte/ordner-und-tags.md)).
- **Hilfe zum Weitergeben.** Wenn eure Administration es eingeschaltet hat, ist diese Hilfe auch ohne Anmeldung lesbar. Die Adresse zum Weitergeben steht dann oben in den Hilfethemen ([Häufige Fragen](lehrkraefte/haeufige-fragen.md)).

### Administration

- **Neue Karte „Hilfe öffentlich zeigen“** unter Admin → **System** (nur Superadmin): Mit dem Schalter ist die Hilfe für Lehrkräfte unter `/info/hilfe` ohne Anmeldung lesbar, auch für Suchmaschinen. Er ist nach dem Update aus ([Konfiguration](admin/konfiguration.md)).
- **Voraussetzung:** Impressum und Datenschutz müssen gefüllt sein. Fehlt später einer der Texte, ruht die öffentliche Hilfe von selbst.
- **Nur was eingeschaltet ist.** Hilfeseiten zu ausgeschalteten Funktionen erscheinen dort nicht. Die Hilfe für die Administration bleibt immer hinter der Anmeldung.
- **Kontaktadresse wird öffentlich.** Die Angaben aus „Kontakt der Administration“ stehen auf jeder öffentlichen Hilfeseite. Ergänze vor dem Einschalten die Datenschutzerklärung der Instanz ([Datenschutz](admin/datenschutz.md)).
- **Öffentliche Videos:** Die Dateien der öffentlichen Videos dürfen jetzt von Browsern und Proxys einen Tag vorgehalten werden. Die Adressen bleiben gleich.

## 3. Dezember 2026

### Lehrkräfte

- **Ordnerpfad auf der Kachel.** Unter dem Titel jeder Kachel steht jetzt, in welchem Ordner die Seite liegt. Ein Klick darauf öffnet den Ordner ([Ordner und Tags](lehrkraefte/ordner-und-tags.md)).
- **Balken für den Speicher.** Im Profil und unten in der linken Leiste des Dashboards zeigt ein Balken, wie voll dein Kontingent ist. Ab 80 % wird er gelb, ab 95 % rot ([Profil](lehrkraefte/profil.md)).
- **Aufräumen kann mehr.** Im Dialog **Aufräumen** löschst du auf Wunsch auch gespeicherte Eingaben der Schüler:innen; der Schalter ist beim Öffnen aus. Über **Ausnahmen** begrenzt du das Löschen auf Älteres oder nimmst einzelne Seiten aus ([Versionen](lehrkraefte/versionen.md)).
- **Neu: Linksammlung.** Im Dashboard steht unter „Alle Seiten“ der Eintrag **Linksammlung**. Dort merkst du dir Adressen beliebiger Webseiten, sortierst sie in eigene Ordner und bekommst zu jedem Link eine Kachel mit Vorschaubild. Die Sammlung gehört nur dir ([Linksammlung](lehrkraefte/linksammlung.md)).
- **Schnell hinzufügen.** Kopier eine Adresse und drück in der Linksammlung Strg + V. Bis zu 20 Adressen gehen auf einmal.
- **In der Sicherung.** Die Sicherung deines Kontos enthält jetzt auch die Linksammlung.
- **Videos ablegen und in Seiten einbauen.** Du kannst kurze Videos als `.mp4` hochladen. An der Kachel kopierst du mit ⋮ → **Einbettcode kopieren** eine fertige Zeile für deine HTML-Seite. Das Video liegt auf dem Server eurer Instanz, nicht bei YouTube ([Videos](lehrkraefte/videos.md)).
- **Nur die aktuelle Version.** Tauschst du ein Video aus, wird das alte gelöscht. Der Link bleibt gleich.
- **Videos reisen mit.** Sendest oder exportierst du eine Seite mit eingebautem Video, fragt HTMLShare „Mitsenden?“. Bei der Kollegin zeigt die Seite dann sofort auf ihre eigene Kopie des Videos ([Postkorb](lehrkraefte/postkorb.md)).

- **Videos mit dem KI-Assistenten.** Ein verbundener Assistent baut deine Videos in Seiten ein. Für ein neues Video gibt er dir eine Hochlade-Adresse, die 15 Minuten und für ein Video gilt ([KI](lehrkraefte/ki.md)).

Videos gibt es nur, wenn eure Administration sie eingeschaltet hat.

- **Rundgang zu Neuem.** Unter dem Fragezeichen → **Was ist neu?** zeigt dir der Rundgang jetzt auch die Linksammlung und, wo eingeschaltet, die Videos.

### Administration

- **Neue Karte „Linksammlung“** unter Admin → **System** (nur Superadmin): Schalter (Vorgabe an) und Höchstzahl der Links je Konto (Vorgabe 500). Dazu ein eigenes Budget „Neue Links je Konto pro Stunde“ bei den Zugriffsgrenzen ([Konfiguration](admin/konfiguration.md)).
- **Neues Recht „Linksammlung“** unter Berechtigungen, in der Vorgabe für alle Rollen an. Der Eintrag ist auch im Standardmodus sichtbar.
- **Renderer neu bauen.** Die Vorschaubilder der Links erzeugt der Vorschau-Renderer. Er muss mit diesem Update neu gebaut werden; bis dahin zeigen die Kacheln Domain und Symbol.
- **Datenschutz.** Für Titel und Vorschaubild ruft der Server die gespeicherte Adresse einmal ab. Die fremde Seite sieht dabei nur die Adresse des Servers ([Datenschutz](admin/datenschutz.md)).
- **IServ: Scope für die Gruppen wählbar.** IServ gibt neu angelegten Clients den Scope `iserv:groups` nicht mehr, sondern `iserv:auth:groups:v1`. In der Karte „Anmeldung über IServ“ (mit Gruppen: Admin → Gruppen → IServ) wählst du bei „Scopes“ aus, welcher gilt. Bestehende Anbindungen bleiben, wie sie sind. Siehe [IServ einrichten](admin/iserv-einrichten.md).
- **Neuer Schalter: Videos erlauben.** Superadmins finden ihn unter Admin → **System** in der Karte „Videos“, zusammen mit der Größengrenze (Vorgabe 20 MB). Er ist nach dem Update aus ([Konfiguration](admin/konfiguration.md)).
- **Vor dem Einschalten prüfen:** Der Reverse Proxy muss Uploads dieser Größe durchlassen, und die Konten brauchen genug Speicherplatz.

## 1. Dezember 2026

### Lehrkräfte

- **KI-Assistent sortiert und räumt auf.** Ein verbundener Assistent kann jetzt Ordner vorschlagen und anlegen, Seiten einsortieren und umbenennen, Doppeltes in den Papierkorb legen und ältere Versionen löschen. Er schlägt immer erst vor und wartet auf dein Ja. Die Links deiner Seiten bleiben gleich ([KI](lehrkraefte/ki.md), [Ordner und Tags](lehrkraefte/ordner-und-tags.md)).
- **Der Assistent kennt die Regeln von HTMLShare.** Er bringt die Anleitungen zum Bauen, Prüfen und Veröffentlichen von Seiten jetzt selbst mit. Den KI-Prompt musst du für einen verbundenen Assistenten nicht mehr von Hand kopieren.
- **Neu verbinden für Ordner.** Hast du deinen Assistenten schon vorher verbunden, trenn ihn unter **API-Tokens** und verbinde ihn neu. Erst dann darf er mit Ordnern arbeiten.
- **Neues Video: Mit KI sortieren und aufräumen.** In knapp zwei Minuten siehst du den Ablauf vom Vorschlag bis zum Papierkorb. Du findest es in den Hilfethemen und oben auf der Seite [Ordner und Tags](lehrkraefte/ordner-und-tags.md). Der Chat im Video ist nachgestellt.

Das alles gibt es nur, wenn eure Administration es eingeschaltet hat.

### Administration

- **Neuer Schalter: Skills und Aufräum-Werkzeuge für KI-Assistenten.** Superadmins finden ihn unter Admin → **System** in der Karte „API-Tokens“. Er ist nach dem Update aus. Eingeschaltet bekommt ein verbundener Assistent die Anleitungen von HTMLShare und darf im Konto der Lehrkraft sortieren und aufräumen ([Konfiguration](admin/konfiguration.md)).
- **Was der Assistent nicht kann.** Seiten endgültig löschen, den Papierkorb leeren, Ordner löschen und Freigaben ändern bleibt der Lehrkraft vorbehalten. Ältere Versionen löscht er endgültig, aber nur nach Rückfrage.
- **Drittes Video für Lehrkräfte.** Der Schalter „Videos für Lehrkräfte öffentlich zeigen“ gilt auch für „Mit KI sortieren und aufräumen“ (`/info/video/lehrkraefte-ki-aufraeumen`).
- **Datenschutz.** Was ein verbundener Assistent liest, geht wie bisher an seinen Anbieter. Neu ist, dass er dafür auch Titel und Ordner aller Seiten des Kontos abruft ([Datenschutz](admin/datenschutz.md)).

## 27. November 2026

### Lehrkräfte

- **Hilfe-Menü aufgeräumt.** Unter dem Fragezeichen stehen jetzt vier Einträge: Hilfe zu dieser Seite, Alle Hilfethemen, Rundgang starten und Was ist neu?. Den Kurzüberblick als Text findest du in den Hilfethemen.
- **Feedback an den Entwickler.** Oben steht der Knopf **Feedback**, wenn eure Instanz ihn eingeschaltet hat, auch im Standardmodus. Du kannst Text schreiben, Screenshots anhängen und eine Sprachnachricht aufnehmen, auch auf dem iPad ([Feedback](lehrkraefte/feedback.md)).
- **Gesperrte Freigabe in der Übersicht.** Auch die Übersicht **Freigaben** zeigt jetzt das rote Etikett mit dem Grund. Die gesperrte Freigabe steht ganz oben, und der Link aus der Mail führt direkt zu ihr. An ihren Ablauf erinnert dich die App erst wieder, wenn die Sperre aufgehoben ist ([Freigaben](lehrkraefte/freigaben.md)).
- **Neues Video: Seite mit KI bauen.** In gut zwei Minuten siehst du, wie du den KI-Prompt kopierst, in einen KI-Chat einfügst, deinen Wunsch dazuschreibst und das Ergebnis im Dashboard einfügst. Du findest es in den Hilfethemen und oben auf der Seite [KI](lehrkraefte/ki.md). Der Chat im Video ist nachgestellt.

### Administration

- **Admins ernennt nur noch ein Superadmin.** Admins laden Lehrkräfte ein und verwalten sie. Die Rolle Admin vergibt und entzieht nur ein Superadmin, und andere Admin-Konten verwaltet ebenfalls nur er ([Rollen und Rechte](admin/rollen-und-rechte.md)).
- **Kontakt der Administration.** Name und E-Mail stehen unter Admin → Einstellungen jetzt in einer eigenen Karte, auch bei eingeschalteten Gruppen ([Konfiguration](admin/konfiguration.md)).
- **Feedback-Knopf auch im Standardmodus.** Ist Feedback eingeschaltet, sehen ihn alle Lehrkräfte. Unter Berechtigungen → Standardmodus nimmst du ihn wieder heraus.
- **Bilder und Videos neu.** Benutzerliste, Audit-Log und Einstellungen zeigen den aktuellen Stand, die vier Videos das neue Hilfe-Menü.
- **Zugang durch.** Die Benutzerliste zeigt je Konto, wer es angelegt hat. Im Audit-Log gibt es den Knopf **Zugänge** ([Benutzer](admin/benutzer.md), [Audit-Log](admin/audit-log.md)).
- **Neue Anleitung mit Video: IServ anbinden.** Schritt für Schritt, was du im IServ einträgst und wo du Client-ID und Geheimnis findest. Die Bilder aus dem IServ sind nachgestellt ([IServ für die eigene Gruppe einrichten](admin/iserv-einrichten.md)).
- **IServ selbst anbinden.** Superadmins können je Gruppe freigeben, dass der Admin der Gruppe den IServ seiner Schule selbst einrichtet und einschaltet. Die Superadmins bekommen bei jeder Änderung eine Mail ([Gruppen](admin/gruppen.md)).
- **IServ-Adressen nur noch ins Internet.** Die App ruft IServ-Adressen nur ab, wenn sie öffentlich erreichbar sind. Für IServer im internen Netz gibt es unter Admin → System eine Ausnahmeliste ([Konfiguration](admin/konfiguration.md)).
- **Feedback-Knopf.** Superadmins schalten unter Admin → **System** den Feedback-Knopf ein und legen die Empfänger-Adresse fest. Vorher bitte die Datenschutzerklärung ergänzen ([Konfiguration](admin/konfiguration.md), [Datenschutz](admin/datenschutz.md)).
- **Neue Bilder in der Hilfe.** Die Seiten zu Gruppen (Notschalter, Speichergrenze), Zugriffsgrenzen (Budget, Mail-Grenze) und Meldungen zeigen jetzt Bilder der neuen Oberflächen.
- **Zweites Video für Lehrkräfte.** Der Schalter unter Admin → Einstellungen → „Hilfe und Erklärvideo“ gilt jetzt für beide Lehrkräfte-Videos. Ist er an, ist auch „Seite mit KI bauen“ ohne Anmeldung erreichbar (`/info/video/lehrkraefte-ki`). Das Video für die Administration bleibt hinter der Anmeldung ([Konfiguration](admin/konfiguration.md)).

## 26. November 2026

### Lehrkräfte

- **Gesperrte Freigabe.** Sperrt die Administration eine deiner Freigaben, siehst du ein rotes Etikett mit dem Grund und bekommst eine Mail. Die Adresse bleibt dieselbe ([Freigaben](lehrkraefte/freigaben.md)).
- **Klare Meldung bei Mehrfachaktionen.** Klappt beim Verschieben, Löschen oder Verschlagworten vieler Seiten ein Teil nicht, sagt dir das Dashboard jetzt, wie viele Seiten betroffen sind.
- **Lesemodus.** Hält die Administration deine Schule kurz an, steht oben ein rotes Band. Du kannst dann alles ansehen, aber nichts ändern ([Häufige Fragen](lehrkraefte/haeufige-fragen.md)).
- **Weniger Sperren im Schulnetz.** Die Meldung „Zu viele Versuche“ trifft nur noch das Konto, die Freigabe oder den Code mit den Fehlversuchen und nicht mehr die ganze Schule.

### Administration

- **Seite melden.** Unter `/melden` kann jeder eine öffentliche Freigabe melden. Die Meldungen stehen unter Admin → **Meldungen**; von dort weist du sie ab oder sperrst die Freigabe. Eine gesperrte Freigabe behält ihre Adresse und zeigt eine Hinweisseite ([Meldungen bearbeiten](admin/meldungen.md)).
- **Tagesgrenze für Mails.** Die App zählt die verschickten Mails je Tag, für die ganze Instanz und je Gruppe. An der Grenze gehen Einladungen nicht mehr raus; du bekommst stattdessen den Link zum Weitergeben. Eine Rundmail über dem Rest wird ganz abgelehnt. Nach dem Update wird nur gezählt; scharf schaltest du mit demselben Schalter wie die Budgets ([Konfiguration](admin/konfiguration.md)).
- **Tagesmail mit Speicher-Hinweis.** Die Tagesmail an die Superadmins nennt Gruppen, deren Speichergrenze zu 80 % oder mehr belegt ist.
- **Budget je Konto.** Die App zählt, wie viel ein Konto in kurzer Zeit ändert, hochlädt und versendet, gleich ob im Browser oder per Token. Nach dem Update wird nur mitgeschrieben; scharf schaltest du unter Admin → System → „Zugriffsgrenzen“ ([Konfiguration](admin/konfiguration.md)).
- **Gruppe sperren (Notschalter).** Ein Superadmin hält eine ganze Gruppe mit einem Klick an: „Nur lesen“ (niemand aus der Gruppe ändert etwas, Freigaben laufen weiter) oder „Offline“ (auch die Freigaben zeigen eine Hinweisseite). Dabei geht nichts verloren, und alle Adressen bleiben gleich ([Gruppen](admin/gruppen.md)).
- **Speichergrenze je Gruppe.** Unter Admin → Gruppen → Regeln legst du fest, wie viel alle Konten einer Gruppe zusammen belegen dürfen. Die Liste zeigt den Stand als Balken.
- **Zugriffsgrenzen für ganze Schulen.** Die Grenzen gegen Raten und Fluten zählen Fehlversuche jetzt je Konto, je Freigabe und je Code statt nur je Adresse. Die Zahlen stellt ein Superadmin unter Admin → System → „Zugriffsgrenzen“ ein ([Konfiguration](admin/konfiguration.md)).
- **Schulnetz hinterlegen.** Für die Ausgangsadressen einer Schule gelten die Grenzen je Adresse mit einem Faktor. Das Netz steht in den System-Einstellungen oder, bei Gruppen, in den Einstellungen der Gruppe ([Gruppen](admin/gruppen.md)).
- **Sehen, wo Grenzen erreicht werden.** Unter Admin → System zeigt die Karte „Erreichte Zugriffsgrenzen“ ein Diagramm über 24 Stunden oder 7 Tage, die Adressen und die betroffenen Konten und Freigaben, jeweils mit einer Einordnung in Worten. Von dort trägst du eine Adresse mit einem Klick als Schulnetz ein oder hebst eine Sperre auf. Admins einer Gruppe sehen ihre Gruppe unter „Meine Gruppe“, ohne Adressen.
- **Nur beobachten und Tagesmail.** Die Grenzen lassen sich erst eine Weile nur mitschreiben, bevor sie sperren. Auf Wunsch bekommen die Superadmins morgens eine Mail, wenn es Treffer gab.
- **Standardgruppe.** Die Karte „Gruppen einschalten“ weist darauf hin, dass die erste Gruppe die Standardgruppe bleibt, und empfiehlt einen neutralen Namen.

## 25. November 2026

### Lehrkräfte

- **Gruppen.** Teilen sich mehrere Schulen oder Kurse eine Instanz, steht im [Profil](lehrkraefte/profil.md) deine Gruppe. Im [Postkorb](lehrkraefte/postkorb.md) siehst du dann nur Personen aus deiner Gruppe. Auf Instanzen ohne Gruppen ändert sich nichts.
- **IServ deiner Schule.** Auf Instanzen mit mehreren Schulen wählst du bei der Anmeldung über IServ einmal deine Schule; dein Browser merkt sie sich ([Profil](lehrkraefte/profil.md)).

### Administration

- **Gruppen: eine Instanz für mehrere Schulen und Kurse.** Ein Superadmin schaltet die Funktion unter Admin → Gruppen ein. Jedes Konto gehört dann zu genau einer Gruppe; Admins sehen und verwalten nur ihre Gruppe. Alles dazu unter [Gruppen](admin/gruppen.md).
- **Regeln je Gruppe.** Der Superadmin sperrt für eine Gruppe einzelne Funktionen und Verwaltungsrechte und legt Speicher je Konto und eine Höchstzahl der Konten fest. Der Admin der Gruppe kann das nicht aufheben.
- **Einladungscodes mit Gruppe.** Wer einen Code einlöst, landet in der Gruppe der Einladung. Superadmins legen beim Erstellen gleich eine neue Gruppe an ([Einladungscodes](admin/einladungscodes.md)).
- **Benutzerliste mit Gruppe.** Superadmins filtern nach Gruppe, sehen mit „Alle Benutzer anzeigen“ alle Konten und hängen Konten um ([Benutzer verwalten](admin/benutzer.md)).
- **Bei eingeschalteten Gruppen nur für Superadmins:** Berechtigungen der Rollen, Einstellungen, Nutzungsbedingungen und Banner ([Rollen und Rechte](admin/rollen-und-rechte.md)).
- **Gruppen lassen sich wieder ausschalten.** Zuordnungen und Regeln bleiben gespeichert.
- **Eigene Einstellungen je Gruppe.** Der Superadmin gibt einer Gruppe unter Admin → Gruppen → Einstellungen eigene Werte: Schalter für Funktionen (zum Beispiel Postkorb, Eingaben speichern, Einladungscodes, API-Tokens, Sicherung) und Grenzen und Fristen. Eine Gruppe kann etwas haben, das für die Instanz ausgeschaltet ist, und umgekehrt. Admins sehen die Werte ihrer Gruppe unter Admin → Meine Gruppe ([Gruppen](admin/gruppen.md)).
- **IServ je Gruppe.** Jede Gruppe kann ihren eigenen IServ haben, mit eigener Anmeldeadresse (`/g/kürzel`), QR-Code und der Auswahl „Schule wählen“. Der Superadmin trägt Adresse und Zugangsdaten ein; der Admin der Gruppe regelt unter Admin → Meine Gruppe Selbstanlage, zugelassene Rollen und Ansprechperson ([Gruppen](admin/gruppen.md)).

## 23. November 2026

### Lehrkräfte

- **Der Datenschutz-Check schaut auf den Inhalt.** Er meldet jetzt, wenn eine Seite vermutlich Material für Lehrkräfte enthält (zum Beispiel einen Erwartungshorizont), wenn sie Antworten in einen selbstgebauten Abgabe-Code verpackt oder nach dem Namen fragt. Was in einer Seite steht, kann jede:r lesen, der den Link hat, auch über den Quelltext. Mehr unter [KI](lehrkraefte/ki.md).
- **Material für Lehrkräfte wird nicht mehr automatisch öffentlich.** Hält der Check eine neu hochgeladene Seite dafür, bekommt sie eine private Freigabe. Willst du sie trotzdem öffentlich freigeben, fragt HTMLShare einmal nach. Bestehende Freigaben bleiben, wie sie sind.
- **Rotes Etikett heißt jetzt „Achtung“** statt „Tracker“, weil es zwei Gründe haben kann.
- **Neuer KI-Prompt (Version 4).** Er sagt der KI, dass in eine Seite für die Klasse kein Bereich für Lehrkräfte, kein „Lehrerpasswort“ und kein selbstgebauter Abgabe-Code gehört. Kopier ihn dir neu, wenn du eine ältere Fassung gespeichert hast.

### Administration

- **Inhalts-Hinweise im Datenschutz-Check.** Was der Check erkennt, was beim Hochladen passiert und wie du nach dem Update die betroffenen Konten findest, steht unter [Konfiguration](admin/konfiguration.md), Abschnitt „Datenschutz-Check“.

## 20. November 2026

### Lehrkräfte

- **Befristete Konten.** Manche Konten, zum Beispiel aus einer Fortbildung, gelten nur bis zu einem Stichtag. Du erkennst das am Datum im [Profil](lehrkraefte/profil.md) und kurz vorher an einem roten Hinweis oben auf jeder Seite. Nach dem Stichtag kannst du dich weiter anmelden und eine Sicherung deiner Seiten herunterladen. Die Anleitung mit Bildern steht unter [Befristetes Konto](lehrkraefte/befristetes-konto.md).

### Administration

- **Konten mit Ablaufdatum.** [Einladungscodes](admin/einladungscodes.md) haben das neue Feld „Konten gültig bis“; unter [Benutzer verwalten](admin/benutzer.md) setzt du das Datum je Konto. Abgelaufene Konten werden gesperrt, erinnern per Mail an die Sicherung und werden nach 90 Tagen gelöscht. Vorlauf, Löschfrist und Zusatztext stehen unter Einstellungen → „Befristete Konten“ ([Konfiguration](admin/konfiguration.md)).
- **IServ: weitere Rollen zulassen.** In der Karte „Anmeldung über IServ“ ist aus dem Textfeld die Liste „Zugelassene IServ-Rollen und -Gruppen“ geworden. Neu ist dort auch der „Kontakt der Administration“; er steht in der Meldung, wenn IServ oder HTMLShare eine Anmeldung ablehnt ([Konfiguration](admin/konfiguration.md)).
- **Updates ohne Signatur.** Der Server prüft Versionen seit 0.14.0 nicht mehr auf eine digitale Unterschrift ([Backup und Update](admin/backup-und-update.md)).
- **Neue Bilder** zu Benutzerliste, Einladungscodes und Einstellungen.

## 11. November 2026

### Lehrkräfte

- **Neue Hilfe mit Bildern.** Unter dem Fragezeichen oben rechts findest du jetzt „Alle Hilfethemen“: Anleitungen zu allen Funktionen, vom [Schnellstart](lehrkraefte/schnellstart.md) bis zu den [häufigen Fragen](lehrkraefte/haeufige-fragen.md).
- **Hilfe zu dieser Seite.** Derselbe Menüpunkt bringt dich direkt zur Anleitung für die Seite, auf der du gerade bist.
- **Video.** In den Hilfethemen zeigt ein kurzes Video die wichtigsten Schritte.
- Der Rundgang und die „Anleitung als Text“ bleiben, wie sie sind.

### Administration

- **Eigener Hilfebereich für die Administration.** Installation, Konfiguration, [Rollen und Rechte](admin/rollen-und-rechte.md), [Backup und Update](admin/backup-und-update.md), Datenschutz und Fehlersuche stehen jetzt in der App. Lehrkräfte sehen diesen Bereich nicht.
- **Video für Lehrkräfte ohne Anmeldung.** Unter Admin → Einstellungen → „Hilfe und Erklärvideo“ schaltest du eine öffentliche Seite mit dem Lehrkräfte-Video frei, zum Beispiel für eine Infomail. Der Schalter ist zunächst aus. Das Video für die Administration bleibt immer hinter der Anmeldung.
