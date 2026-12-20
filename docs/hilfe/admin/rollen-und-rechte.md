---
titel: Rollen und Rechte
rolle: admin
routen: ["/admin/permissions"]
nur_superadmin: false
stand: 2026-12-20
---

HTMLShare hat drei feste Rollen. Was die Rollen Admin und Lehrkraft dürfen, legst du auf der Seite Admin → **Berechtigungen** fest. Einzelne Konten können davon abweichen. Diese Seite erklärt die Rollen, die Rechte-Tabelle, den Standardmodus und wie ein Konto Superadmin wird.

## Die drei Rollen

| Rolle | Aufgabe | Rechte |
|---|---|---|
| **Superadmin** | betreibt die Installation | hat immer alle Rechte; lässt sich nicht einschränken |
| **Admin** | verwaltet die Instanz | Verwaltungsrechte laut Tabelle, dazu alles, was Lehrkräfte dürfen |
| **Lehrkraft** | lädt Seiten hoch und gibt sie frei | die freigegebenen Funktionen laut Tabelle |

Schüler:innen haben kein Konto und keine Rolle. Sie öffnen nur freigegebene Links.

Ein Recht wirkt erst, wenn auch die Funktion auf der Instanz eingeschaltet ist. Ist ein Schalter aus, gilt die Funktion für niemanden, auch nicht für Superadmins. Die Schalter stehen unter [Konfiguration](konfiguration.md).

## Seite „Berechtigungen“

Öffne Admin → **Berechtigungen**. Die Seite hat fünf Reiter: **Funktionen**, **API-Tokens**, **Verwaltung**, **System** und **Standardmodus**.

![Seite „Berechtigungen“ mit dem Reiter „Funktionen“ und den Spalten Recht, Superadmin, Admin und Lehrkraft](../bilder/admin/rollen-und-rechte-1.png)

In den ersten vier Reitern steht je Zeile ein Recht, dahinter je ein Kästchen für **Superadmin**, **Admin** und **Lehrkraft**.

- Die Spalte **Superadmin** ist immer angehakt und nicht änderbar.
- Die Spalte **Lehrkraft** ändern Admins und Superadmins.
- Die Spalte **Admin** ändert nur ein Superadmin.
- Ein Strich (—) heißt: An diese Rolle lässt sich das Recht nicht vergeben.
- **Grundfunktion** kennzeichnet ein Recht, das sich nicht abschalten lässt (Seiten hochladen).
- „Auf dieser Instanz ausgeschaltet“ unter einem Recht heißt: Der Schalter der Funktion ist aus. Das Häkchen bleibt gespeichert, wirkt aber erst, wenn ein Superadmin die Funktion einschaltet.

### Ein Recht geben oder entziehen

1. Wähle den Reiter, zum Beispiel **Funktionen**.
2. Setze oder entferne das Häkchen in der Spalte der Rolle.
3. Die Änderung wird sofort gespeichert. Entziehst du im Reiter **API-Tokens** einen „Scope“, fragt die App vorher nach, weil bestehende Tokens ihn dann sofort verlieren. Bestätige die Rückfrage.

Die Änderung wirkt sofort für alle Konten der Rolle, auch für bereits ausgegebene API-Tokens. Jede Änderung steht im [Audit-Log](audit-log.md).

### Was in den Reitern steht

**Funktionen** – was Lehrkräfte in der Oberfläche nutzen:

- Seiten hochladen, HTML einfügen, Versionen (Grundfunktion)
- Ordner und Tags
- Freigaben (öffentlich, mit Passwort, mit Ablauf)
- Eigene Freigabe-Adresse
- Statistik der Aufrufe
- Export, Import und Pakete
- GitHub-Anbindung
- Postkorb (an Kolleg:innen senden)
- Eingaben der Schüler:innen speichern
- SCORM-Pakete
- Videos hochladen
- Linksammlung
- Sicherung des eigenen Kontos
- Automatische Sicherung
- KI-Prompt für Seiten
- Vorschaubilder im Dashboard

**API-Tokens** – ob ein Konto Tokens anlegen und einen KI-Assistenten verbinden darf, ob Partner-Apps in das Konto senden dürfen, und was ein Token höchstens darf (Zeilen, die mit „Scope:“ beginnen, etwa „Scope: Seiten auflisten und lesen“). Zeilen mit dem Kennzeichen **Verwaltung per API** sind Rechte für Tokens, die verwalten dürfen. Sie sind standardmäßig aus und nur für Admins vergebbar.

Unter der Tabelle steht die Karte **Grenzen für API-Tokens**. Je Rolle stellst du **Höchstlaufzeit (Tage)** und **Höchstzahl aktiver Tokens je Konto** ein und klickst jeweils auf **Speichern**. 0 heißt: keine Grenze. Die Grenzen gelten beim Anlegen neuer Tokens; bestehende bleiben unangetastet.

**Verwaltung** – was Admins dürfen. In der Vorgabe haben Admins alle Rechte dieses Reiters außer dem letzten:

- Lehrkräfte einladen, bearbeiten, sperren
- Rechte einzelner Lehrkräfte abweichen lassen
- Einladungscodes verwalten
- Berechtigungen der Lehrkräfte (Matrix, Grenzen)
- Audit-Log lesen
- Instanz-Einstellungen
- Nutzungsbedingungen, Banner, Info-Mail
- Zuordnungen von Partner-Apps zu Konten bestätigen, ablehnen, trennen
- Inhalte anderer Konten einsehen und bearbeiten (nie per Token) – in der Vorgabe aus

**System** – Rechte, die nur Superadmins haben und die sich an keine andere Rolle vergeben lassen: System-Einstellungen, Berechtigungen der Admins, Superadmins ernennen, Updates starten, Wartung, Partner-Apps anlegen.

### Hinweise oben auf der Seite

- **Neu — bitte prüfen:** Diese Rechte kamen mit dem letzten Update dazu und haben ihre Standardwerte. Sieh nach, ob die Vorgabe zu deiner Instanz passt.
- **Verwaiste Einträge:** Diese Rechte gibt es nicht mehr. Ein Superadmin entfernt sie mit **entfernen**.

## Rechte je Konto

Ein einzelnes Konto kann mehr oder weniger dürfen als seine Rolle. Beispiel: Eine Lehrkraft soll als Einzige SCORM-Pakete hochladen dürfen.

1. Öffne Admin → **Benutzer**.
2. Klicke in der Zeile des Kontos auf den Knopf mit den drei Punkten und wähle **Rechte …**.
3. Im Dialog „Rechte von …“ steht je Recht eine Dreier-Auswahl:
   - **wie Rolle (an)** bzw. **wie Rolle (aus)**: Das Konto folgt der Tabelle unter Berechtigungen.
   - **an**: Das Konto hat das Recht, auch wenn die Rolle es nicht hat.
   - **aus**: Das Konto hat das Recht nicht, auch wenn die Rolle es hat.
4. Jeder Klick speichert sofort. Schließe den Dialog mit **Schließen**.

In der Benutzerliste trägt das Konto danach das Kennzeichen **eigene Rechte**.

Dabei gilt:

- Admins ändern die Rechte von Lehrkräften. Die Rechte von Admin-Konten ändert nur ein Superadmin.
- Die eigenen Rechte und die von Superadmins lassen sich nicht ändern.
- Ein Recht, das an die Rolle des Kontos nicht vergebbar ist, lässt sich auch je Konto nicht geben.
- Wird ein Konto herabgestuft, verfallen Abweichungen, die die neue Rolle nicht haben darf.

## Berechtigungen bei eingeschalteten Gruppen

Hat ein Superadmin die [Gruppen](gruppen.md) eingeschaltet, kommen zwei Dinge dazu.

**Die Seite „Berechtigungen“ gehört dann den Superadmins.** Die Tabelle gilt für alle Gruppen. Deshalb ändern nur noch Superadmins, was Admins und Lehrkräfte dürfen; für Admins verschwinden die Menüpunkte **Berechtigungen** und **Einstellungen**. Die Rechte einzelner Konten der eigenen Gruppe kann ein Admin weiter über **Rechte …** ändern.

**Regeln je Gruppe sind eine zusätzliche Grenze.** Unter Admin → Gruppen → **Regeln** sperrt ein Superadmin einzelne Rechte für eine ganze Gruppe. Ein Recht wirkt für ein Konto also nur, wenn alle vier Bedingungen erfüllt sind:

1. Die Funktion ist auf der Instanz eingeschaltet (Admin → **Einstellungen**).
2. Die Rolle des Kontos hat das Recht (Seite „Berechtigungen“).
3. Das Recht ist für die Gruppe des Kontos nicht gesperrt (Regeln der Gruppe).
4. Für das Konto steht es nicht auf „aus“ (**Rechte …**).

Im Dialog **Rechte …** steht bei einem gesperrten Recht „(für die Gruppe gesperrt)“, und „an“ lässt sich nicht wählen. Superadmins haben weiterhin immer alle Rechte.

## Standardmodus und Expertenmodus

Der Standardmodus ist eine aufgeräumte Ansicht für den Einstieg: Lehrkräfte sehen nur die Funktionen, die du dafür auswählst. Mit dem Schalter **Expertenmodus** im Konto-Menü blendet jede Person den Rest selbst ein (siehe [Standard- und Expertenmodus](../lehrkraefte/modus.md)).

> **Achtung:** Der Modus ist nur Anzeige. Er sperrt nichts; per API bleibt alles erreichbar, was die Rechte erlauben. Wer eine Funktion wirklich sperren will, entzieht das Recht in den Reitern **Funktionen** oder **API-Tokens**.

![Reiter „Standardmodus“ mit der Auswahl „Modus neuer Konten“ und der Liste der im Standardmodus sichtbaren Funktionen](../bilder/admin/rollen-und-rechte-2.png)

So stellst du die Vorgabe ein:

1. Öffne Admin → **Berechtigungen** und wähle den Reiter **Standardmodus**.
2. Wähle bei **Modus neuer Konten** „Standardmodus“ oder „Expertenmodus“. Das gilt für Konten, die ab jetzt entstehen (durch Einladung, Einladungscode oder IServ). Bestehende Konten behalten ihren Modus.
3. Hake in der Spalte **im Standardmodus sichtbar** die Funktionen an, die auch im Standardmodus erscheinen sollen. Die Spalte **Blendet ein und aus** zeigt, welche Stellen der Oberfläche betroffen sind.
4. Klicke auf **Speichern**. Es erscheint „Standardmodus gespeichert. Die Änderung wirkt sofort.“

**Vorgabe wiederherstellen** setzt die Liste auf die mitgelieferte Auswahl zurück: Ordner, Freigaben, Sicherung, KI-Prompt und Vorschaubilder.

Ohne Recht oder bei ausgeschaltetem Schalter fehlt ein Punkt in beiden Modi. Der Admin-Bereich ist vom Modus nicht betroffen.

## Rolle eines Kontos ändern

**Lehrkraft ↔ Admin (nur Superadmin):** Admins ernennt und entlässt nur ein Superadmin. Öffne Admin → **Benutzer**, klicke beim Konto auf die drei Punkte und wähle **Zum Admin machen** bzw. **Zur Lehrkraft machen**. Bestätige die Rückfrage. Alternativ wählst du unter **Bearbeiten** die **Rolle** aus.

Bist du Admin und soll jemand in deiner Gruppe ebenfalls Admin werden, wende dich an den Superadmin. Die Kontaktadresse steht im Einladen-Dialog unter der Rollenauswahl. Als Admin lädst du Lehrkräfte ein und verwaltest sie; andere Admin-Konten kannst du weder bearbeiten noch sperren, löschen oder ihr Passwort zurücksetzen. Dein eigenes Konto bearbeitest du weiter selbst.

## Superadmin ernennen (nur Superadmin)

Superadmins dürfen alles. Deshalb gelten strengere Regeln:

- Nur ein Superadmin ernennt oder entlässt Superadmins.
- Du brauchst dafür selbst eine eingerichtete Zwei-Faktor-Anmeldung und jedes Mal einen frischen Code aus der Authenticator-App. Sonst erscheint „Dafür ist die Zwei-Faktor-Anmeldung Pflicht. Bitte richte sie im Profil ein.“
- Mindestens ein aktiver Superadmin muss erhalten bleiben. Der letzte lässt sich weder herabstufen noch sperren oder löschen.

### In der Oberfläche

**Bestehendes Konto:**

1. Öffne Admin → **Benutzer**, klicke beim Konto auf die drei Punkte und wähle **Bearbeiten**.
2. Wähle bei **Rolle** „Superadmin“.
3. Trage bei **Code aus deiner Authenticator-App** den aktuellen Code ein.
4. Klicke auf **Speichern**.

**Neues Konto:** Klicke auf **Einladen**, wähle bei **Rolle** „Superadmin“, trage den Code ein und klicke auf **Einladung senden**.

Zum Entlassen wählst du unter **Bearbeiten** wieder „Admin“ oder „Lehrkraft“ und gibst erneut einen Code ein.

### Auf dem Server (Kommandozeile)

Das geht auch ohne Oberfläche, etwa wenn es noch keinen Superadmin mit Zwei-Faktor-Anmeldung gibt. Führe die Befehle im Verzeichnis der Installation aus (zum Beispiel `/opt/htmlshare`).

Dieser Befehl macht das Konto mit der angegebenen E-Mail-Adresse zum Superadmin:

```sh
docker compose exec app python -m app.cli grant-superadmin person@example.org
```

Die Ausgabe lautet „person@example.org ist jetzt Superadmin.“

Dieser Befehl stuft einen Superadmin zum Admin herab:

```sh
docker compose exec app python -m app.cli revoke-superadmin person@example.org
```

Ist das Konto der letzte aktive Superadmin, lehnt der Befehl ab. Beide Befehle stehen danach im Audit-Log.

> **Achtung:** Lege mindestens zwei Superadmin-Konten an. Fällt das einzige aus, hilft nur noch die Kommandozeile.
