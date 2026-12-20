---
titel: Audit-Log
rolle: admin
routen: ["/admin/audit"]
nur_superadmin: false
stand: 2026-12-20
---

Das Audit-Log ist das Protokoll der Instanz. Es hält fest, wer wann was getan hat: Anmeldungen, Änderungen an Konten und Rechten, Freigaben, Sicherungen, Einstellungen. Du findest es unter Admin → **Audit-Log**. Einträge lassen sich dort nur lesen, nicht ändern oder einzeln löschen.

## Die Tabelle lesen

![Seite „Audit-Log“ mit den Filtern Action, Actor und Ziel-Typ, dem Knopf „Zugänge“ und der Tabelle der Einträge mit Namen in den Spalten Actor und Ziel](../bilder/admin/audit-log-1.png)

Die Liste beginnt mit den neuesten Einträgen und zeigt 100 je Seite.

| Spalte | Inhalt |
|---|---|
| **Zeit** | Zeitpunkt des Ereignisses |
| **Action** | was passiert ist, als kurze Kennung, zum Beispiel `login.success` |
| **Actor** | die Nummer (User-ID) des Kontos, das gehandelt hat; ein Strich bei Ereignissen ohne Konto, zum Beispiel vom Server |
| **Ziel** | worauf sich das Ereignis bezieht, zum Beispiel `user 12` oder `page 87` |
| **Payload** | Zusatzangaben in technischer Schreibweise, zum Beispiel alte und neue Rolle; nie Passwörter oder Schlüssel |
| **IP-Hash** | Anfang eines Prüfwerts der IP-Adresse; die Adresse selbst steht nicht im Klartext im Log |

Auf schmalen Bildschirmen zeigt die Tabelle nur **Zeit** und **Action**.

Unter der Tabelle blätterst du mit **Neuer** und **Älter** seitenweise durch die Liste; die neuesten Einträge stehen oben. Sie erscheinen, sobald es mehr als 100 Einträge gibt.

## Filtern

- **Action:** Trage die Kennung ein, zum Beispiel `login.failed`, und drücke die Eingabetaste.
- **Actor (User-ID):** Trage die Nummer eines Kontos ein, um nur dessen Handlungen zu sehen.
- **Ziel-Typ:** Wähle **Alle**, `user`, `page`, `api_token` oder `app`.
- **Filtern** wendet die Eingaben an, **Filter zurücksetzen** zeigt wieder alles.

## Zugänge: Wer hat wem ein Konto gegeben?

Der Knopf **Zugänge** über der Tabelle zeigt nur die Einträge, die mit dem Zugang zu tun haben: Konto angelegt, Einladungscode erstellt oder eingelöst, Konto über IServ entstanden, Rolle geändert, Gruppe gewechselt, Konto gesperrt oder wiederhergestellt. In der Spalte **Actor** steht der Name des handelnden Kontos, in **Ziel** der Name des betroffenen Kontos.

![Seite „Audit-Log“ mit eingeschaltetem Knopf „Zugänge“: Die Tabelle zeigt nur Einträge wie „Konto angelegt“ und „Rolle geändert“, in den Spalten Actor und Ziel stehen Namen statt Nummern](../bilder/admin/audit-log-2.png)

- Willst du sehen, wem ein bestimmter Admin Zugang gegeben hat, trag zusätzlich seine Konto-Nummer bei **Actor (User-ID)** ein. Die Nummer steht hinter dem Namen (`#12`).
- Superadmins laden die Liste mit **Zugänge als CSV** herunter (höchstens 5000 Einträge, zum Öffnen in einer Tabellenkalkulation).
- Konten, die über IServ entstanden sind, haben keinen handelnden Admin.

## Audit-Log bei eingeschalteten Gruppen

Hat ein Superadmin die [Gruppen](gruppen.md) eingeschaltet, gehört jeder neue Eintrag zu einer Gruppe: zu der des betroffenen Kontos, sonst zu der der handelnden Person.

- **Als Admin** siehst du nur die Einträge deiner Gruppe. Unter den Filtern steht „Einträge der Gruppe …“.
- **Als Superadmin** siehst du in der Vorgabe die Einträge deiner eigenen Gruppe. Mit **Alle Gruppen und Einträge ohne Gruppe anzeigen** kommt alles dazu.

Ohne Gruppe bleiben Einträge, die die ganze Instanz betreffen: was ein Superadmin an Einstellungen, Berechtigungen oder Gruppen ändert, automatische Läufe, fehlgeschlagene Anmeldungen ohne Konto und alles aus der Zeit vor dem Einschalten. Diese Einträge sehen nur Superadmins.

Neue Kennungen: `groups.enabled`, `groups.disabled`, `group.created`, `group.updated`, `group.deleted`, `group.rules_changed`, `group.settings_updated` (eigene Einstellungen einer Gruppe geändert, mit altem und neuem Wert), `group.locked`, `group.lock_changed` und `group.unlocked` (Notschalter: Gruppe gesperrt, Stufe oder Grund geändert, Sperre aufgehoben; mit Stufe und Grund) und `user.group_changed` (Konto in eine andere Gruppe gehängt). Ändert ein Superadmin die Zugriffsgrenzen oder das Schulnetz der Instanz, steht das unter `settings.limits.updated`. Hebt jemand eine Sperre auf, steht das unter `limits.reset`. Zu „Seite melden“ gibt es `report.created` (eine Meldung ist eingegangen; ohne Text und ohne Kontakt-Adresse), `report.dismissed` (abgewiesen), `share.blocked` und `share.unblocked` (Freigabe von der Administration gesperrt bzw. Sperre aufgehoben, mit Grund und Kürzel). Die erreichten Grenzen selbst stehen nicht im Audit-Log, sondern unter Admin → **Einstellungen**, Reiter **Speicher und Grenzen**, bei „Erreichte Zugriffsgrenzen“ ([Konfiguration](konfiguration.md)).

## Wichtige Kennungen

Die Kennung besteht aus Bereich und Ereignis, getrennt durch einen Punkt.

| Kennung | Bedeutung |
|---|---|
| `login.success`, `login.failed` | Anmeldung gelungen oder gescheitert |
| `user.created`, `user.deleted`, `user.restored`, `user.purged` | Konto angelegt, in den Papierkorb gelegt, wiederhergestellt, endgültig gelöscht |
| `user.role_changed` | Rolle geändert; bei `via: cli` über die Kommandozeile des Servers |
| `user.storage_changed` | Speicherkontingent geändert |
| `user.password.changed`, `user.email_changed` | Passwort oder E-Mail geändert |
| `token.invite.issued`, `token.reset.issued` | Einladungs- oder Reset-Link ausgestellt |
| `token.created`, `token.revoked` | API-Token angelegt oder widerrufen |
| `user.2fa.enabled`, `user.2fa.failed`, `user.2fa.locked`, `user.2fa.reset` | Zwei-Faktor-Anmeldung eingerichtet, Fehlversuch, Sperre, zurückgesetzt |
| `permission.changed`, `permission.user_changed` | Recht einer Rolle bzw. eines einzelnen Kontos geändert |
| `permission.limit_changed`, `permission.ui_changed` | Token-Grenzen bzw. Standardmodus geändert |
| `signup.invite.created`, `signup.redeemed` | Einladung angelegt, Einladungscode eingelöst |
| `terms.updated`, `terms.accepted`, `terms.rejected` | Nutzungsbedingungen geändert, angenommen, abgelehnt |
| `maintenance.banner_updated` | Banner geändert |
| `page.created`, `page.deleted`, `page_share.create` | Seite angelegt oder gelöscht, Freigabe angelegt |
| `backup.created`, `backup.downloaded` | Sicherung eines Kontos erstellt oder heruntergeladen |
| `responses.view`, `responses.export`, `responses.delete_all` | Eingaben von Schüler:innen eingesehen, exportiert, gelöscht |
| `partner.created`, `partner.link.confirmed` | Partner-App angelegt, Zuordnung bestätigt |
| `setup.completed` | Einrichtungsassistent abgeschlossen |

Steht in der Spalte **Payload** `"via": "api"` mit einer `token_id`, kam die Änderung über ein API-Token und nicht aus der Oberfläche.

## Beispiele

**Wer hat die Rolle eines Kontos geändert?** Trage bei **Action** `user.role_changed` ein. In **Ziel** steht die Nummer des betroffenen Kontos, in **Actor** die des handelnden Kontos, in **Payload** alte und neue Rolle.

**Gab es viele gescheiterte Anmeldungen?** Filtere nach `login.failed`.

**Was hat ein bestimmtes Konto getan?** Trage seine Nummer bei **Actor (User-ID)** ein.

## Wie lange Einträge bleiben

In der Vorgabe bleiben Einträge unbegrenzt erhalten. Ein Superadmin kann unter Admin → **Einstellungen**, Reiter **Sicherung und Fristen**, in der Karte „Audit-Log“ bei **Einträge löschen nach (Tage)** eine Frist setzen. Ältere Einträge löscht dann der nächtliche Aufräumlauf. 0 bedeutet: nie löschen.

Wird ein Konto endgültig gelöscht, bleiben seine Einträge stehen, aber Name, E-Mail und Browser-Kennung werden daraus entfernt. Mehr dazu unter [Datenschutz](datenschutz.md).
