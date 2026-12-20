---
titel: Einladungscodes
rolle: admin
routen: ["/admin/einladungen", "/admin/einladungen/{invite_id}/druck"]
nur_superadmin: false
stand: 2026-12-20
---

Mit einem Einladungscode legt sich eine Person selbst ein Konto an, ohne dass du sie einzeln einlädst. Das ist für Fortbildungen oder eine Instanz zum Ausprobieren gedacht. Für eine Schulinstanz, in der du das Kollegium kennst, bleibt die Selbstregistrierung in der Regel aus; dort lädst du über [Benutzer verwalten](benutzer.md) ein.

## Voraussetzung: Selbstregistrierung einschalten

Die Funktion ist in der Vorgabe ausgeschaltet. Dann ist der Knopf **Neue Einladung** ausgegraut, und auf der Seite steht „Die Selbstregistrierung ist ausgeschaltet.“

So schaltet ein Superadmin sie ein:

1. Öffne Admin → **Einstellungen** und wähle den Reiter **Anmeldung und Konten**.
2. Schalte in der Karte „Registrierung & Startseite“ **Selbstregistrierung per Einladungscode erlauben** ein.
3. Trage bei **Speicher neuer Konten (MB, vorbelegt)** den Wert ein, der bei neuen Einladungen vorgeschlagen wird (Vorgabe 25 MB).
4. Klicke auf **Speichern**.

Den Menüpunkt Admin → **Einladungscodes** sehen Konten mit dem Recht „Einladungscodes verwalten“, sobald der Schalter an ist.

## Zwei Arten von Einladungen

| Art | Wie sie funktioniert | Wofür |
|---|---|---|
| **Stapel** | mehrere Codes, jeder legt genau ein Konto an | Druckbogen zum Ausschneiden und Verteilen |
| **Kontingent-Code** | ein Code für mehrere Personen, gilt nur bis zum Ablaufdatum | Beamerbild in einer Fortbildung |

![Seite „Einladungscodes“ mit der Liste der Einladungen (eine davon mit „Konten bis 19.04.2027“) und dem Knopf „Neue Einladung“](../bilder/admin/einladungscodes-1.png)

## Eine Einladung anlegen

1. Öffne Admin → **Einladungscodes** und klicke auf **Neue Einladung**.
2. Wähle oben **Stapel** oder **Kontingent-Code**.
3. Trage eine **Bezeichnung** ein, zum Beispiel „Fortbildung KI-Seiten 12.11.“. Sie steht später auf dem Druckbogen und im Formular der Registrierung.
4. Trage die Zahl ein:
   - beim Stapel **Anzahl Codes** (1 bis 100),
   - beim Kontingent-Code **Max. Registrierungen** (1 bis 200).
5. Trage **Speicher je Konto (MB)** ein. Konten aus dieser Einladung behalten diesen Wert, auch wenn du später die Vorgabe änderst.
6. Trage **Code gültig bis** ein. Beim Stapel darf das Feld leer bleiben (unbegrenzt). Beim Kontingent-Code ist es Pflicht und liegt höchstens 30 Tage in der Zukunft.
7. Trage bei Bedarf **Konten gültig bis** ein (siehe nächster Abschnitt). Leer heißt: Die Konten sind unbefristet.
8. Klicke auf **Anlegen**.

Die App öffnet danach in einem neuen Tab die Seite mit den QR-Codes.

![Dialog „Neue Einladung“ mit der Auswahl Stapel oder Kontingent-Code und den Feldern Bezeichnung, Anzahl, Speicher, „Code gültig bis“ und dem hervorgehobenen Feld „Konten gültig bis“](../bilder/admin/einladungscodes-2.png)

## Einladungen und Gruppen

Dieser Abschnitt gilt nur, wenn ein Superadmin die [Gruppen](gruppen.md) eingeschaltet hat. Dann gehört jede Einladung zu einer Gruppe, und wer einen Code einlöst, landet in dieser Gruppe. Das Formular der Registrierung nennt sie: „Du trittst der Gruppe … bei.“

- **Als Admin** legst du Einladungen immer für deine eigene Gruppe an. Im Dialog steht „Gruppe: …“, eine Auswahl gibt es nicht. Die Liste zeigt nur die Einladungen deiner Gruppe.
- **Als Superadmin** wählst du im Dialog „Neue Einladung“ bei **Gruppe, in der die Konten landen** eine vorhandene Gruppe. Mit dem Eintrag **Neue Gruppe …** legst du die Gruppe gleich mit an: Trage darunter den **Namen der neuen Gruppe** ein. So entsteht für eine Fortbildung in einem Schritt die Gruppe und der QR-Code dazu.

![Dialog „Neue Einladung“ eines Superadmins: im hervorgehobenen Feld „Gruppe, in der die Konten landen“ ist „Neue Gruppe …“ gewählt, darunter steht der Name der neuen Gruppe](../bilder/admin/einladungscodes-3.png)

Mit **Alle Gruppen anzeigen** sieht ein Superadmin die Einladungen aller Gruppen; die Spalte **Gruppe** nennt die Zugehörigkeit.

Hat eine Gruppe ihre Höchstzahl an Konten erreicht, sieht die Person beim Einlösen die Meldung „Diese Gruppe hat ihre Höchstzahl an Konten erreicht.“ Der Code zählt dann nicht als verbraucht.

## Zwei Daten: Code und Konto

Eine Einladung kennt zwei verschiedene Fristen:

| Feld | Was abläuft |
|---|---|
| **Code gültig bis** | Bis dahin lässt sich der Code einlösen. Bereits angelegte Konten betrifft das nicht. |
| **Konten gültig bis** | Bis einschließlich diesem Tag sind die Konten nutzbar, die mit der Einladung entstehen. |

Mit **Konten gültig bis** legst du zum Beispiel fest, dass die Konten einer Fortbildung nur bis zum 30.04. gelten. Die Person sieht das Datum schon im Formular der Registrierung. Was danach passiert:

1. Ab 14 Tagen vorher zeigt die App ein rotes Banner und schickt eine Mail (wenn eine Adresse hinterlegt ist).
2. In der Nacht nach dem Stichtag wird das Konto gesperrt. Die Freigaben sind dann nicht mehr erreichbar.
3. Die Person kann sich weiter anmelden, sieht aber nur noch die Seite „Konto abgelaufen“. Dort lädt sie eine Sicherung aller Seiten herunter.
4. Solange sie das nicht getan hat, erinnert alle 30 Tage eine Mail.
5. 90 Tage nach der Sperre wird das Konto mit allen Seiten endgültig gelöscht.

Das Datum darf nicht vor dem Ablauf des Codes liegen. Nach dem Anlegen lässt es sich an der Einladung nicht mehr ändern; für einzelne Konten änderst du es unter [Benutzer verwalten](benutzer.md). Vorlauf, Löschfrist und einen Zusatztext stellst du unter Einstellungen → „Befristete Konten“ ein (siehe [Konfiguration](konfiguration.md)).

> **Achtung:** Konten ohne E-Mail und Passwort bekommen keine Mails. Endet ihre Sitzung nach der Sperre, kommen sie nur noch über einen Anmelde-Link von dir an ihre Sicherung.

## Druckbogen und Beamerbild

In der Liste steht bei jeder aktiven Einladung ein Knopf mit Drucker-Symbol: **Druckbogen** beim Stapel, **Beamerbild** beim Kontingent-Code.

- **Druckbogen:** Die Seite zeigt je Code ein Kärtchen mit QR-Code, der Adresse zum Eintippen, dem Code, der Bezeichnung und dem Ablaufdatum. Klicke auf **Drucken** und schneide die Kärtchen entlang der gestrichelten Linien aus. Gedruckt werden nur noch gültige Codes.
- **Beamerbild:** Die Seite zeigt einen großen QR-Code, die Adresse, den Code und darunter, wie viele Registrierungen noch frei sind und bis wann der Code gilt. Zeige sie im Vollbild.

Mit **Zurück** kommst du zur Liste.

## So registriert sich eine Person

1. Sie scannt den QR-Code oder öffnet die aufgedruckte Adresse (`share.example.org/auth/join`) und tippt den Code ein.
2. Auf der Seite „Konto anlegen“ trägt sie **Vorname** und **Nachname** ein.
3. Sie entscheidet, ob sie **E-Mail und Passwort hinterlegen** will (freiwillig). Es wird keine Bestätigungsmail verschickt.
4. Sie stimmt den Nutzungsbedingungen zu und klickt auf **Konto anlegen und loslegen**.

Das Konto hat die Rolle Lehrkraft, das Speicherkontingent der Einladung und, falls gesetzt, deren Ablaufdatum.

> **Achtung:** Wer keine E-Mail und kein Passwort hinterlegt, kann sich später nicht wieder anmelden. Das Konto bleibt nur so lange erreichbar, wie der Browser angemeldet bleibt. Die Zugangsdaten lassen sich im Profil nachtragen. Solche Konten tragen in der Benutzerliste das Kennzeichen **ohne Zugangsdaten**; du hilfst ihnen dort mit **Anmelde-Link erzeugen** (siehe [Benutzer verwalten](benutzer.md)).

## Einladungen im Blick behalten

Die Liste zeigt je Einladung **Bezeichnung**, **Art**, **Genutzt** (zum Beispiel „7 / 20“), **Gültig bis** und **Status**.

Ein Klick auf die Bezeichnung öffnet die Details:

- **Codes**: jeder Code mit Nutzung und Status. Mit dem Zwischenablage-Symbol kopierst du den Link eines Codes, mit dem Kreuz ziehst du einen einzelnen Code zurück.
- **Registrierte Konten**: wer sich mit dieser Einladung angemeldet hat, mit den Kennzeichen **ohne Zugangsdaten**, **inaktiv** und **abgelaufen** sowie dem Ablaufdatum.
- **QR-Codes** öffnet Druckbogen bzw. Beamerbild.

## Eine Einladung zurückziehen

Klicke in der Liste auf den roten Knopf mit dem Kreuz und bestätige. Alle Codes der Einladung werden ungültig. Bereits angelegte Konten bleiben bestehen; die verwaltest du unter [Benutzer verwalten](benutzer.md).

## Selbstregistrierung wieder ausschalten

Schaltet ein Superadmin **Selbstregistrierung per Einladungscode erlauben** wieder aus, lassen sich keine Codes mehr einlösen und keine neuen Einladungen anlegen. Bestehende Konten sind davon nicht betroffen.
