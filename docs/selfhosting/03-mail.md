# Mailversand

HTMLShare schickt Mails für Einladungen, „Passwort vergessen“, Erinnerungen
vor dem Ablauf von Freigaben und Tokens und Hinweise an die Administration. Es
braucht dafür ein Postfach oder einen Dienst, der SMTP annimmt. Mail ist
freiwillig: Ohne sie zeigt die Benutzerverwaltung Einladungs- und Reset-Links
zum Kopieren, und die Ablauf-Erinnerungen bleiben aus.

## Wo man es einstellt

- beim ersten Start im Einrichtungsassistenten, Schritt 4 „SMTP — Mailversand“,
- später als Superadmin unter Admin → **Einstellungen**, Reiter „Mail“, Karte „SMTP-Mailversand“.

Die Werte stehen in der Datenbank, nicht in der `.env`. Das Passwort wird mit
`ENCRYPTION_KEY` verschlüsselt abgelegt.

| Feld | Bedeutung |
|---|---|
| SMTP-Host | Server deines Mailanbieters, etwa `smtp.example.org` |
| Port | meist `587` (STARTTLS) oder `465` (SSL/TLS) |
| Verschlüsselung | **STARTTLS**, **SSL/TLS** oder **keine** (nur für ein Relay im eigenen Netz) |
| Benutzer, Passwort / API-Key | Zugangsdaten des Postfachs; bei einem Relay ohne Anmeldung leer (im Admin-Bereich: Schalter **Anmeldung mit Benutzer und Passwort** aus) |
| Absenderadresse | erscheint als Absender, etwa `htmlshare@example.org` |
| Test-Mail-Empfänger | bekommt eine Testmail |

Im Assistenten schickt **Testen & speichern** sofort eine Testmail. Klappt das,
steht dort „Test-Mail erfolgreich verschickt.“, sonst die Meldung des
Mailservers. Im Admin-Bereich speicherst du zuerst mit
**Mail-Einstellungen speichern** und prüfst dann unter **Live-Test** mit
**Test senden**. Die Schritte mit Bildern stehen in der Hilfe
[`../hilfe/admin/konfiguration.md`](../hilfe/admin/konfiguration.md),
Abschnitt „SMTP-Mailversand“.

## Beispiele

**Postfach mit STARTTLS** (die meisten Anbieter):

| Feld | Wert |
|---|---|
| SMTP-Host | `smtp.example.org` |
| Port | `587` |
| Verschlüsselung | STARTTLS |
| Benutzer | `htmlshare@example.org` |
| Passwort / API-Key | Passwort des Postfachs oder ein App-Passwort |
| Absenderadresse | `htmlshare@example.org` |

**Postfach mit SSL/TLS ab der ersten Verbindung:** wie oben, Port `465`,
Verschlüsselung SSL/TLS.

**Versanddienst mit API-Key** (etwa ein Transaktionsmail-Dienst): Host und
Port nach dessen Anleitung, als Benutzer oft ein fester Name wie `apikey`, als
Passwort der Schlüssel. Die Absenderadresse muss beim Dienst bestätigt sein.

**Relay im Schulnetz ohne Anmeldung:** Host des Relays, Port `25`,
Verschlüsselung keine, Benutzer und Passwort leer. Nur, wenn der Weg zwischen
Server und Relay nicht durch fremde Netze führt.

## Damit Mails ankommen

- Die Absenderadresse gehört zur Domain des Postfachs. Fremde Absender lehnen
  viele Server ab oder sortieren sie aus.
- Für die Domain des Absenders sollten SPF und DKIM eingerichtet sein. Das
  macht meist der Mailanbieter; prüfe es in seiner Verwaltung.
- Viele Anbieter von Servern sperren ausgehend Port 25. Nimm dann 587 oder 465.
- Mails von einer neuen Adresse landen anfangs gern im Spam. Lass die erste
  Einladung an dich selbst gehen und prüfe den Spam-Ordner.

Prüfen, ob der Server den Mailserver überhaupt erreicht:

```sh
docker compose exec app python -c "import socket; socket.create_connection(('smtp.example.org', 587), 5); print('ok')"
```

Erwartet: `ok`. Sonst blockiert eine Firewall den Weg, oder der Hostname ist falsch.

Weitere Fehler und ihre Meldungen: [`07-fehlersuche.md`](07-fehlersuche.md)
und die Hilfe [`../hilfe/admin/fehlersuche.md`](../hilfe/admin/fehlersuche.md),
Abschnitt „Mail“.
