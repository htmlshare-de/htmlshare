---
titel: Hilfe für die Administration
rolle: admin
routen: []
nur_superadmin: false
stand: 2026-11-25
---

Diese Hilfe richtet sich an alle, die eine HTMLShare-Instanz verwalten oder betreiben. Sie erklärt Schritt für Schritt, was du im Menü **Admin** findest und was auf dem Server zu tun ist. Wie Lehrkräfte Seiten hochladen und freigeben, steht in der [Hilfe für Lehrkräfte](../lehrkraefte/index.md).

## Admin oder Superadmin?

HTMLShare kennt drei Rollen: **Lehrkraft**, **Admin** und **Superadmin**.

- **Admin** verwaltet die Instanz im Alltag: Konten einladen und sperren, Einladungscodes ausgeben, Rechte der Lehrkräfte festlegen, Nutzungsbedingungen und Banner pflegen, das Audit-Log lesen.
- **Superadmin** betreibt die Installation. Ein Superadmin hat immer alle Rechte und stellt zusätzlich alles ein, was Betrieb und Sicherheit betrifft: Adressen (Subdomains), Mailversand, IServ-Zugangsdaten, die Schalter für ganze Funktionen, die Zwei-Faktor-Richtlinien, Updates und Partner-Apps. Das erste Konto aus dem Einrichtungsassistenten ist Superadmin.

Welche Punkte du im Menü **Admin** siehst, hängt von deinen Rechten ab. Sind [Gruppen](gruppen.md) eingeschaltet, verwaltet ein Admin nur seine eigene Gruppe; was für alle Gruppen gilt, ändern dann nur Superadmins. Fehlt dir ein Menüpunkt, hat dir ein Superadmin das Recht dafür nicht gegeben. Abschnitte, die nur Superadmins betreffen, sind in dieser Hilfe mit „(nur Superadmin)“ gekennzeichnet.

## Das Menü „Admin“

| Menüpunkt | Wofür | Hilfe |
|---|---|---|
| **Benutzer** | Konten einladen, bearbeiten, sperren, löschen | [Benutzer verwalten](benutzer.md) |
| **Gruppen** (nur Superadmin) | Mehrere Schulen oder Kurse auf einer Instanz, Regeln je Gruppe | [Gruppen](gruppen.md) |
| **Einladungscodes** | Codes, mit denen sich Personen selbst ein Konto anlegen | [Einladungscodes](einladungscodes.md) |
| **Berechtigungen** | Was Admins und Lehrkräfte dürfen, Standardmodus | [Rollen und Rechte](rollen-und-rechte.md) |
| **Statistik** | Aufrufe, Traffic, Uploads und Last je Gruppe und Konto | [Statistik](statistik.md) |
| **Audit-Log** | Wer hat wann was getan | [Audit-Log](audit-log.md) |
| **Einstellungen** | Name, Icon, Speicher, Fristen, Registrierung, Impressum | [Konfiguration](konfiguration.md) |
| **System** (nur Superadmin) | Mail, Zwei-Faktor, Schalter der Funktionen, API-Tokens | [Konfiguration](konfiguration.md) |
| **Partner-Apps** | Fremde Apps, die SCORM-Pakete in Konten senden | [Partner-Apps](partner-apps.md) |
| **Nutzungsbedingungen** | Text, dem alle zustimmen müssen | [Nutzungsbedingungen](nutzungsbedingungen.md) |
| **Wartung & Banner** | Hinweis-Banner, Mails an alle, Version und Updates | [Wartung und Banner](wartung.md) |

## Alle Themen

**Einrichten und betreiben (Superadmin)**

- [Installation](installation.md): Voraussetzungen, Docker Compose, `.env`, Reverse Proxy, Einrichtungsassistent
- [Backup und Update](backup-und-update.md): Datenbank sichern und wiederherstellen, Versionen einspielen, Rücknahme
- [Konfiguration](konfiguration.md): die Seiten „Einstellungen“ und „System“

**Konten und Rechte**

- [Rollen und Rechte](rollen-und-rechte.md)
- [Benutzer verwalten](benutzer.md)
- [Einladungscodes](einladungscodes.md)
- [Gruppen](gruppen.md): mehrere Schulen oder Kurse auf einer Instanz

**Kommunikation und Kontrolle**

- [Nutzungsbedingungen](nutzungsbedingungen.md)
- [Wartung und Banner](wartung.md)
- [Meldungen bearbeiten](meldungen.md): gemeldete Freigaben ansehen, abweisen oder sperren
- [Statistik](statistik.md): Last und Traffic sehen, Traffic-Grenze setzen
- [Audit-Log](audit-log.md)
- [Partner-Apps](partner-apps.md)

**Nachschlagen**

- [Datenschutz](datenschutz.md): welche Daten wo liegen und wann sie gelöscht werden
- [Fehlersuche](fehlersuche.md): „Wenn X passiert, prüfe Y“
- [Häufige Fragen](haeufige-fragen.md)
