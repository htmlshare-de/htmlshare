---
titel: Hilfe für die Administration
rolle: admin
routen: []
nur_superadmin: false
stand: 2026-12-20
---

Diese Hilfe richtet sich an alle, die eine HTMLShare-Instanz verwalten oder betreiben. Sie erklärt Schritt für Schritt, was du im Menü **Admin** findest und was auf dem Server zu tun ist. Wie Lehrkräfte Seiten hochladen und freigeben, steht in der [Hilfe für Lehrkräfte](../lehrkraefte/index.md).

## Admin oder Superadmin?

HTMLShare kennt drei Rollen: **Lehrkraft**, **Admin** und **Superadmin**.

- **Admin** verwaltet die Instanz im Alltag: Konten einladen und sperren, Einladungscodes ausgeben, Rechte der Lehrkräfte festlegen, Nutzungsbedingungen und Banner pflegen, das Audit-Log lesen.
- **Superadmin** betreibt die Installation. Ein Superadmin hat immer alle Rechte und stellt zusätzlich alles ein, was Betrieb und Sicherheit betrifft: Adressen (Subdomains), Mailversand, IServ-Zugangsdaten, die Schalter für ganze Funktionen, die Zwei-Faktor-Richtlinien, Updates und Partner-Apps. Das erste Konto aus dem Einrichtungsassistenten ist Superadmin.

Welche Punkte du im Menü **Admin** siehst, hängt von deinen Rechten ab. Sind [Gruppen](gruppen.md) eingeschaltet, verwaltet ein Admin nur seine eigene Gruppe; was für alle Gruppen gilt, ändern dann nur Superadmins. Fehlt dir ein Menüpunkt, hat dir ein Superadmin das Recht dafür nicht gegeben. Abschnitte, die nur Superadmins betreffen, sind in dieser Hilfe mit „(nur Superadmin)“ gekennzeichnet.

## Das Menü „Admin“

Das Menü **Admin** ist ein einziges Aufklappmenü. Ganz oben steht **Übersicht**, darunter folgen die Menüpunkte in fünf Abschnitten: **Personen**, **Gruppe**, **Aufsicht**, **Mitteilungen** und **Instanz**. Ein Abschnitt, in dem du keinen Menüpunkt siehst, fehlt im Menü ganz.

### Übersicht

Admin → **Übersicht** ist die Startseite des Admin-Bereichs. Oben steht „Hier siehst du, was in HTMLShare gerade ansteht.“ Darunter gibt es eine Kachel je Abschnitt. Jede Kachel nennt ein paar Zahlen und hat Knöpfe zu den Seiten des Abschnitts. Was Aufmerksamkeit braucht, ist hervorgehoben, zum Beispiel offene Meldungen oder Konten, die bald ablaufen.

![Startseite „Übersicht“ mit den Kacheln Personen, Gruppe, Aufsicht, Mitteilungen und Instanz; hervorgehoben sind ein bald ablaufendes Konto und erreichte Zugriffsgrenzen](../bilder/admin/index-1.png)

| Kachel | Was sie zeigt |
|---|---|
| **Personen** | aktive Konten und befristete Konten, die bald ablaufen. Wie weit sie vorausschaut, bestimmt **Hinweis Tage vorher** in der Karte „Befristete Konten“ ([Konfiguration](konfiguration.md)). |
| **Gruppe** bzw. **Meine Gruppe** | als Superadmin die Zahl der Gruppen, als Admin einer Gruppe den belegten Speicher der Gruppe und ihre Grenze |
| **Aufsicht** | offene Meldungen, den Traffic im laufenden Monat (mit der Grenze der Gruppe, falls eine gesetzt ist) und erreichte Zugriffsgrenzen der letzten 24 Stunden |
| **Mitteilungen** | ob gerade ein Banner sichtbar ist, einer geplant ist oder keiner da ist |
| **Instanz** | die laufende Version, eine neue verfügbare Version oder ein geplantes Update und den Hinweis „Kein Mailversand eingerichtet“ |

Sind [Gruppen](gruppen.md) eingeschaltet und du bist Admin einer Gruppe, steht oben zusätzlich „Alle Zahlen gelten für deine Gruppe …“.

### Abschnitte und Menüpunkte

| Abschnitt | Menüpunkt | Wofür | Hilfe |
|---|---|---|---|
| **Personen** | **Benutzer** | Konten einladen, bearbeiten, sperren, löschen | [Benutzer verwalten](benutzer.md) |
| | **Einladungscodes** | Codes, mit denen sich Personen selbst ein Konto anlegen | [Einladungscodes](einladungscodes.md) |
| | **Berechtigungen** | Was Admins und Lehrkräfte dürfen, Standardmodus | [Rollen und Rechte](rollen-und-rechte.md) |
| | **Partner-Apps** | Verknüpfungen von Partner-Apps bestätigen (nur für Admins mit diesem Recht; Superadmins finden die Seite unter **Instanz**) | [Partner-Apps](partner-apps.md) |
| **Gruppe** | **Gruppen** (nur Superadmin) | Mehrere Schulen oder Kurse auf einer Instanz, Regeln je Gruppe | [Gruppen](gruppen.md) |
| | **Meine Gruppe** | Als Admin einer Gruppe bei eingeschalteten Gruppen: IServ und Einstellungen der eigenen Gruppe | [Gruppen](gruppen.md) |
| **Aufsicht** | **Meldungen** | Gemeldete Freigaben prüfen; die Zahl am Menüpunkt zeigt offene Meldungen | [Meldungen bearbeiten](meldungen.md) |
| | **Statistik** | Aufrufe, Traffic, Uploads und Last je Gruppe und Konto | [Statistik](statistik.md) |
| | **Audit-Log** | Wer hat wann was getan | [Audit-Log](audit-log.md) |
| **Mitteilungen** | **Banner und Mails** | Hinweis-Banner in der App, Wartungs-Mail, Update-Info | [Banner und Mails](mitteilungen.md) |
| | **Nutzungsbedingungen** | Text, dem alle zustimmen müssen; gilt für die ganze Instanz, bei eingeschalteten Gruppen deshalb nur für Superadmins | [Nutzungsbedingungen](nutzungsbedingungen.md) |
| **Instanz** | **Einstellungen** | Alle Einstellungen der Instanz in sieben Reitern | [Konfiguration](konfiguration.md) |
| | **Updates und Wartung** (nur Superadmin) | Version, Updates, automatische Updates, Vorschaubilder | [Updates und Wartung](wartung.md) |
| | **Partner-Apps** (nur Superadmin) | Fremde Apps, die SCORM-Pakete in Konten senden | [Partner-Apps](partner-apps.md) |

Die frühere Seite **System** gibt es nicht mehr; ihre Karten stehen jetzt unter **Einstellungen** mit dem Abzeichen **nur Superadmin**. Die frühere Seite **Wartung & Banner** ist auf **Banner und Mails** und **Updates und Wartung** aufgeteilt. Alte Lesezeichen leiten auf die neuen Seiten weiter.

## Alle Themen

**Einrichten und betreiben (Superadmin)**

- [Installation](installation.md): Voraussetzungen, Docker Compose, `.env`, Reverse Proxy, Einrichtungsassistent
- [Backup und Update](backup-und-update.md): Datenbank sichern und wiederherstellen, Versionen einspielen, Rücknahme
- [Konfiguration](konfiguration.md): die Seite „Einstellungen“ mit ihren Reitern
- [Updates und Wartung](wartung.md): Version, Updates aus dem Admin-Bereich, Vorschaubilder

**Konten und Rechte**

- [Rollen und Rechte](rollen-und-rechte.md)
- [Benutzer verwalten](benutzer.md)
- [Einladungscodes](einladungscodes.md)
- [Gruppen](gruppen.md): mehrere Schulen oder Kurse auf einer Instanz

**Kommunikation und Kontrolle**

- [Nutzungsbedingungen](nutzungsbedingungen.md)
- [Banner und Mails](mitteilungen.md): Hinweis-Banner, Wartungs-Mail, Update-Info
- [Meldungen bearbeiten](meldungen.md): gemeldete Freigaben ansehen, abweisen oder sperren
- [Statistik](statistik.md): Last und Traffic sehen, Traffic-Grenze setzen
- [Audit-Log](audit-log.md)
- [Partner-Apps](partner-apps.md)

**Nachschlagen**

- [Datenschutz](datenschutz.md): welche Daten wo liegen und wann sie gelöscht werden
- [Fehlersuche](fehlersuche.md): „Wenn X passiert, prüfe Y“
- [Häufige Fragen](haeufige-fragen.md)
