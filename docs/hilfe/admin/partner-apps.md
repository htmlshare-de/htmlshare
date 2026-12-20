---
titel: Partner-Apps
rolle: admin
routen: ["/admin/partner"]
nur_superadmin: false
stand: 2026-12-20
---

Eine Partner-App ist eine fremde Anwendung, zum Beispiel das Autorentool Scormit, die SCORM-Pakete direkt in das Konto einer Lehrkraft sendet. Das Paket landet dort als neue, **nicht öffentliche** Seite oder als neue Version einer Seite, die die Partner-App selbst angelegt hat. Lesen, löschen oder freigeben kann eine Partner-App nichts. Die Verwaltung findest du unter Admin → **Partner-Apps**: als Superadmin im Abschnitt **Instanz**, als Admin mit dem Recht für Zuordnungen im Abschnitt **Personen**.

Die Aufgaben sind geteilt:

- **Superadmins** legen Partner-Apps an, erneuern ihre Schlüssel und widerrufen sie (Karte „Partner-Apps“).
- **Admins** mit dem Recht „Zuordnungen von Partner-Apps zu Konten bestätigen, ablehnen, trennen“ entscheiden, für welche Konten eine Partner-App senden darf (Karte „Zuordnungen“).

![Seite „Partner-Apps“ mit der Liste der Partner-Apps und der Karte „Zuordnungen“](../bilder/admin/partner-apps-1.png)

## Voraussetzung: Partner-Apps einschalten (nur Superadmin)

Die Funktion ist in der Vorgabe ausgeschaltet. Dann steht auf der Seite „Partner-Apps sind auf dieser Instanz ausgeschaltet.“

1. Öffne Admin → **Einstellungen** und wähle den Reiter **API und KI**.
2. Schalte in der Karte „API-Tokens“ **API-Tokens erlauben** ein, falls es aus ist.
3. Schalte **Partner-Apps erlauben (z. B. Scormit)** ein.
4. Klicke auf **Speichern**.

Damit Pakete ankommen, muss außerdem **SCORM-Pakete erlauben** eingeschaltet sein (siehe [Konfiguration](konfiguration.md)). Schaltest du Partner-Apps wieder aus, bleiben Partner-Apps und Zuordnungen gespeichert, senden können sie aber nicht mehr.

## Eine Partner-App anlegen (nur Superadmin)

1. Klicke in der Karte „Partner-Apps“ auf **Neue Partner-App**.
2. Trage den **Namen** ein, zum Beispiel „Scormit“.
3. Wähle unter **Darf**:
   - **Neue SCORM-Seite anlegen**
   - **Neue Version einer Seite hochladen, die sie selbst angelegt hat**
4. Trage bei **Gültig für (Tage)** die Laufzeit ein. Die Höchstdauer steht unter dem Feld.
5. Klicke auf **Speichern**.

Oben erscheint ein grüner Kasten mit dem **Schlüssel** der Partner-App. Klicke auf **Kopieren** und trage ihn in der Partner-App ein.

> **Achtung:** Der Schlüssel wird nur dieses eine Mal angezeigt. Ist er verloren, hilft nur **Schlüssel erneuern**.

Die Liste zeigt je Partner-App **Name** (mit dem Zeitpunkt der letzten Nutzung), **Schlüssel** (nur die ersten Zeichen), **Darf**, **Gültig bis**, **Status** und **Zuordnungen** (zum Beispiel „3 bestätigt, 1 offen“).

## Verlängern, Schlüssel erneuern, widerrufen (nur Superadmin)

Die drei Knöpfe am Ende der Zeile:

- **Stift – Bearbeiten / verlängern:** Name und Rechte ändern. Bei **Neu gültig für (Tage ab heute, leer = unverändert)** verlängerst du die Laufzeit. Vor dem Ablauf kommt eine Erinnerung per Mail, wenn die Ablauf-Erinnerungen eingeschaltet sind.
- **Kreispfeile – Schlüssel erneuern:** bei Verdacht, dass der Schlüssel in falsche Hände geraten ist. Der alte Schlüssel gilt sofort nicht mehr; Zuordnungen und Seiten bleiben. Der neue Schlüssel wird einmal angezeigt und muss in der Partner-App eingetragen werden.
- **Kreuz – Widerrufen:** endgültig. Alle Zuordnungen werden getrennt. Bereits gesendete Seiten bleiben bei den Lehrkräften.

## Zuordnungen bestätigen

Eine Partner-App darf für eine Person erst senden, wenn ihre Zuordnung bestätigt ist. Die Partner-App schlägt dazu vor, ihr eigenes Konto mit einem Konto hier zu verbinden, und nennt dafür eine E-Mail-Adresse.

1. Öffne Admin → **Partner-Apps**. In der Karte „Zuordnungen“ ist **Offen** ausgewählt.
2. Je Anfrage siehst du **Partner-App**, **Vorgeschlagene Adresse**, **Konto hier** und **Seit**.
3. Prüfe, ob die Anfrage plausibel ist: Gehört die Adresse zu der Person, und will sie die Partner-App wirklich nutzen? Frag im Zweifel nach.
4. Klicke auf **Bestätigen** oder **Ablehnen**.

Steht bei **Konto hier** „kein Konto mit dieser Adresse“, ist **Bestätigen** ausgegraut. Lege das Konto zuerst an (siehe [Benutzer verwalten](benutzer.md)) oder lehne ab.

Die Partner-App erfährt nur den Status ihrer Anfrage. Ob es zu einer Adresse ein Konto gibt, erfährt sie nicht.

## Bestehende Zuordnungen trennen

1. Klicke in der Karte „Zuordnungen“ auf **Bestehend**.
2. Die Liste zeigt **Partner-App**, **Konto**, **Verbunden seit** und **Zuletzt gesendet**.
3. Klicke auf **Trennen** und bestätige.

Danach kann die Partner-App für dieses Konto nichts mehr senden. Bereits gesendete Seiten bleiben erhalten. Lehrkräfte sehen ihre Verbindungen auch selbst und können sie trennen.

## Das Recht der Lehrkräfte

Ob Partner-Apps überhaupt in Konten einer Rolle senden dürfen, steuert das Recht „Partner-Apps (z. B. Scormit) dürfen SCORM-Pakete in dieses Konto senden“ unter Admin → Berechtigungen im Reiter **API-Tokens** (siehe [Rollen und Rechte](rollen-und-rechte.md)).

## Was die Partner-App erfährt

Die Partner-App erhält den Status ihrer Anfragen, für bestätigte Personen die Grenzen für Uploads (Höchstgröße, Kontingent, freier Speicher) und die Kennung der Seiten, die sie selbst angelegt hat. Sie erhält keine Namen, keine Seiteninhalte, keine Freigabe-Links und keine Daten von Schüler:innen. Jeder Schritt steht im [Audit-Log](audit-log.md) (Einträge, die mit `partner.` beginnen).
