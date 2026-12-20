---
titel: Fehlersuche
rolle: admin
routen: []
nur_superadmin: false
stand: 2026-12-20
---

Diese Seite ist nach dem Muster „Wenn X passiert, prüfe Y“ aufgebaut. Der erste Teil betrifft die Oberfläche und hilft allen Admins. Der zweite Teil braucht Zugriff auf die Kommandozeile des Servers und richtet sich an Superadmins. Befehle führst du im Verzeichnis der Installation aus, zum Beispiel `/opt/htmlshare`.

## Zuerst: Angaben sammeln

Notiere für jede Fehlermeldung an den Betreiber:

- **Version**, **Commit** und **Datenbank-Revision** von der Seite Admin → **Updates und Wartung** (nur Superadmin; als Admin fragst du einen Superadmin),
- was du getan hast und welche Meldung erschien,
- Datum und Uhrzeit.

## In der Oberfläche

### Menü und Rechte

| Wenn … | prüfe … |
|---|---|
| ein Punkt im Menü **Admin** fehlt | Dir fehlt das Recht dafür, oder die Funktion ist ausgeschaltet (zum Beispiel „Einladungscodes“ und „Partner-Apps“). Ein Superadmin sieht unter Admin → Berechtigungen im Reiter **Verwaltung** nach. |
| ein Feld in den Einstellungen ausgegraut ist | Es gehört zu den Angaben, die nur ein Superadmin ändert. Siehe [Konfiguration](konfiguration.md). |
| die Seite **System** fehlt | Es gibt sie seit Version 0.42 nicht mehr. Ihre Karten stehen unter Admin → **Einstellungen** mit dem Abzeichen **nur Superadmin**; Admins sehen sie nicht. Siehe [Konfiguration](konfiguration.md). |
| die Seite **Wartung & Banner** fehlt | Sie ist geteilt: Banner und Rundmails stehen unter Admin → **Banner und Mails**, Version und Updates unter Admin → **Updates und Wartung** (nur Superadmin). |
| eine Lehrkraft eine Funktion nicht sieht | 1. Ist ihr Konto im Standardmodus? Dann blendet der Schalter **Expertenmodus** im Konto-Menü den Rest ein. 2. Hat die Rolle oder das Konto das Recht (Admin → Berechtigungen, Admin → Benutzer → **Rechte …**)? 3. Ist die Funktion auf der Instanz eingeschaltet? |
| unter einem Recht „Auf dieser Instanz ausgeschaltet“ steht | Der Schalter der Funktion ist aus. Ein Superadmin schaltet ihn unter Admin → **Einstellungen** ein, meist im Reiter **Funktionen** oder **API und KI**. |
| „Mindestens ein aktiver Superadmin muss erhalten bleiben.“ erscheint | Du versuchst, den letzten Superadmin herabzustufen, zu sperren oder zu löschen. Ernenne zuerst ein anderes Konto. |

### Konten und Anmeldung

| Wenn … | prüfe … |
|---|---|
| nach dem Einladen oder Zurücksetzen „Die Tagesgrenze für Mails ist erreicht.“ erscheint | Deine Gruppe oder die Instanz hat heute ihre Zahl an Mails verbraucht. Gib den angezeigten Link selbst weiter. Ein Superadmin sieht unter Admin → **Einstellungen**, Reiter **Speicher und Grenzen**, bei „Erreichte Zugriffsgrenzen“, wer so viel verschickt hat. Siehe [Konfiguration](konfiguration.md). |
| eine Rundmail mit „Die Tagesgrenze für Mails ist erreicht“ abgelehnt wird | Die Rundmail hätte mehr Empfänger, als heute noch gehen. Es wurde nichts verschickt. Versuch es morgen oder bitte einen Superadmin, die Grenze anzuheben. |
| nach dem Einladen ein gelber Kasten „Mail konnte nicht verschickt werden.“ erscheint | Der Mailversand ist nicht eingerichtet oder gestört. Gib den angezeigten Link von Hand weiter und prüfe den Mailversand (nächster Abschnitt). |
| eine Person sagt, ihr Einladungs-Link gehe nicht | Der Link ist abgelaufen oder schon benutzt. Wähle in der Benutzerliste **Einladung erneut**. |
| eine Person ihr Passwort vergessen hat | Sie nutzt „Passwort vergessen“ auf der Anmeldeseite, oder du wählst **Passwort-Reset**. |
| ein Konto „ohne Zugangsdaten“ nicht mehr hineinkommt | Wähle **Anmelde-Link erzeugen** und gib Link oder QR-Code weiter. |
| eine Lehrkraft nichts mehr hochladen kann | Ihr Speicher ist voll. Die Spalte **Speicher** der Benutzerliste zeigt es. Erhöhe das Kontingent unter **Bearbeiten** oder bitte sie, alte Seiten und Versionen zu löschen. |
| „Du hast in kurzer Zeit sehr viel geändert. Bitte warte ein paar Minuten.“ erscheint | Das Budget je Konto ist erreicht. Meist steckt ein Skript mit API-Token dahinter. Sieh unter Admin → **Einstellungen**, Reiter **Speicher und Grenzen**, bei „Erreichte Zugriffsgrenzen“ nach; dort hebst du die Sperre auf oder erhöhst die Zahl. Siehe [Konfiguration](konfiguration.md). |
| „An deiner Schule wird gerade sehr viel geändert.“ erscheint | Der Zähler der ganzen Gruppe ist erreicht. Ein Superadmin sieht im Verlauf, welche Konten es sind, und erhöht bei Bedarf den Faktor. |
| eine ganze Schule nichts mehr ändern kann und oben ein rotes Band steht | Die Gruppe ist gesperrt („Nur lesen“ oder „Offline“). Ein Superadmin hebt die Sperre unter Admin → **Gruppen** auf. Siehe [Gruppen](gruppen.md). |
| die Meldung „Der Speicher deiner Schule ist voll.“ erscheint | Die Speichergrenze der Gruppe ist erreicht. Ein Superadmin erhöht sie unter Admin → **Gruppen** → **Regeln**. |
| alle Freigaben einer Schule „Vorübergehend nicht erreichbar“ zeigen | Die Gruppe ist auf der Stufe „Offline“ gesperrt. Siehe [Gruppen](gruppen.md). |
| eine einzelne Freigabe „Diese Seite wurde gesperrt“ zeigt | Ein Admin hat sie unter Admin → **Meldungen** gesperrt. Dort steht der Grund, und dort hebst du die Sperre auf. Siehe [Meldungen bearbeiten](meldungen.md). |
| eine Lehrkraft für eine Seite keine neue Freigabe anlegen kann („… wurde von der Administration gesperrt“) | Eine Freigabe dieser Seite ist gesperrt, auch wenn die Lehrkraft sie gelöscht hat. Hebe die Sperre unter **Meldungen** → **Erledigt** auf. |
| die Freigaben einer Lehrkraft plötzlich nicht mehr erreichbar sind | Ist ihr Konto **inaktiv** oder **gelöscht**? Dann liefert die App ihre Freigaben nicht mehr aus. |
| **Neue Einladung** ausgegraut ist | Die Selbstregistrierung ist ausgeschaltet. Siehe [Einladungscodes](einladungscodes.md). |
| „Zu viele Versuche. Bitte einen Moment warten und erneut probieren.“ erscheint | Eine Zugriffsgrenze ist erreicht. Nach falschen Passwörtern ist nur dieses Konto oder diese Freigabe für einige Minuten gesperrt. Unter Admin → **Einstellungen**, Reiter **Speicher und Grenzen**, bei „Erreichte Zugriffsgrenzen“ (für Admins einer Gruppe: Admin → Meine Gruppe) steht, wen es getroffen hat; **Sperre aufheben** hilft sofort. Trifft es viele in der Schule zugleich, trägt ein Superadmin dort die Adresse als Schulnetz ein oder erhöht die Zahlen. Siehe [Konfiguration](konfiguration.md). |
| die Anmeldung über IServ scheitert | Ein Superadmin klickt unter Einstellungen → „Anmeldung über IServ“ auf **Verbindung prüfen** (mit Gruppen: Admin → Gruppen → IServ). Stimmt die Weiterleitungs-URI in IServ exakt? Sind die Scopes dort freigegeben? |
| eine Person über IServ kein Konto bekommt | Ist **Zugelassene Personen ohne Konto automatisch anlegen** an? Enthält eine ihrer IServ-Rollen oder -Gruppen einen Eintrag aus **Zugelassene IServ-Rollen und -Gruppen**? |
| die Meldung „IServ hat den Zugriff für dein Konto nicht freigegeben“ erscheint | IServ selbst hat die Person abgewiesen: Der OAuth-Client ist dort auf Rollen oder Gruppen beschränkt, zu denen sie nicht gehört. Die Freigabe geschieht in IServ, nicht in HTMLShare. Im Audit-Log steht dazu `login.failed` mit dem Grund `iserv_client_denied` (ohne Namen, IServ nennt ihn nicht). |

### Zwei-Faktor-Anmeldung

| Wenn … | prüfe … |
|---|---|
| „Der Code stimmt nicht oder ist abgelaufen.“ erscheint | Stimmt die Uhrzeit auf dem Handy? Codes gelten nur kurz. Tritt es bei allen auf, geht die Uhr des Servers falsch (unten). |
| „Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen.“ erscheint | Nach fünf falschen Codes ist die Abfrage 15 Minuten gesperrt. Warte ab. |
| ein Admin Handy und Wiederherstellungscodes verloren hat | Ein anderer Admin wählt in der Benutzerliste **2FA zurücksetzen**. Bei Superadmin-Konten muss das ein Superadmin tun. Gibt es niemanden: Kommandozeile (unten). |
| „Pflicht für alle Admins“ sich nicht wählen lässt | Richte zuerst selbst die Zwei-Faktor-Anmeldung im Profil ein. |
| du nach dem Klick auf „Admin“ im Profil landest | Die Zwei-Faktor-Anmeldung ist für dich Pflicht, aber noch nicht eingerichtet. Richte sie in der Karte „Zwei-Faktor-Anmeldung“ ein. |

### Mail

| Wenn … | prüfe … |
|---|---|
| keine Mails ankommen | Admin → **Einstellungen**, Reiter **Mail**, Karte „SMTP-Mailversand“: Steht der Status auf **konfiguriert**? Schicke unter **Live-Test** eine Test-Mail; die Fehlermeldung nennt die Ursache. |
| der Test klappt, aber Lehrkräfte nichts bekommen | Sieh im Spam-Ordner nach. Nimmt der Mailserver der Schule Mails von der Absenderadresse an? |
| die Karte „Ablauf-Erinnerungen“ nicht bedienbar ist | „Erst den SMTP-Mailversand einrichten.“ |
| bei „An alle senden“ einige Mails fehlschlagen | **Letzter Versand** zeigt die Zahl. Die Ursache steht im Protokoll der App (unten). |

### Banner, Vorschaubilder, Updates

| Wenn … | prüfe … |
|---|---|
| der Banner nicht erscheint | Liegt die aktuelle Zeit zwischen **Start** und **Ende**? Der **Status** in der Karte zeigt **aktiv** oder **inaktiv**. |
| Kacheln im Dashboard kein Vorschaubild haben | Admin → **Updates und Wartung** → „Vorschaubilder“: Steht dort **Renderer nicht erreichbar** oder der Hinweis, dass Vorschaubilder ausgeschaltet sind? Dann muss der Server geprüft werden (unten). Steigt **fehlgeschlagen**, liegt es an einzelnen Seiten. |
| die Karte „Version und Updates“ fehlt | Ist unter Admin → **Updates und Wartung** „Updates im Admin-Bereich anzeigen“ eingeschaltet? Bist du Superadmin? Siehe [Updates und Wartung](wartung.md). |
| dort „Kein Update-Dienst eingerichtet.“ steht | Der Dienst auf dem Server fehlt. Siehe [Backup und Update](backup-und-update.md). |
| der Knopf **Auf … aktualisieren …** ausgegraut ist | Hast du die Zwei-Faktor-Anmeldung eingerichtet? Ist die Instanz festgesetzt? Läuft oder wartet schon ein Update? Trägt die Version das Kennzeichen „Zwischenstopp nötig“, „gesperrt“ oder „nicht erlaubt“? |
| „Stand der Liste“ sehr alt ist | Der Dienst auf dem Server läuft nicht (unten). |

## Auf dem Server (nur Superadmin)

### Protokolle ansehen

Dieser Befehl zeigt die letzten 100 Zeilen des Protokolls der App:

```sh
docker compose logs --tail 100 app
```

Entsprechend für die anderen Container: `db` (Datenbank), `renderer` (Vorschaubilder), `db-backup` (tägliche Sicherung). Dieser Befehl zeigt den Zustand aller Container:

```sh
docker compose ps
```

### Start und Erreichbarkeit

| Wenn … | prüfe … |
|---|---|
| der Container `app` als `unhealthy` gilt oder immer neu startet | Das Protokoll der App. Häufig fehlen `APP_SECRET` oder `ENCRYPTION_KEY` in der `.env`, oder die Datenbank ist nicht erreichbar. |
| die App nach einem Update nicht startet | Das Protokoll zeigt die Meldungen der Datenbank-Anpassung. Siehe „Rücknahme“ unter [Backup und Update](backup-und-update.md). |
| die Oberfläche ohne Gestaltung erscheint oder „421 WRONG_HOST“ kommt | Du rufst die App unter einer anderen Adresse auf, als eingetragen ist. Rufe sie unter der eingetragenen App-Subdomain auf. Prüfe, ob der Reverse Proxy die Zeile `proxy_set_header Host $http_host;` setzt. |
| der Einrichtungsassistent mit einer CSRF-Meldung hängt | Der Browser blockiert Cookies. Lade `/setup` neu und erlaube Cookies für die Adresse. |
| freigegebene Seiten nicht laden, die Oberfläche aber schon | Zeigt auch die Page-Subdomain per DNS auf den Reverse Proxy, und gibt es dort einen zweiten Eintrag für sie? |
| große Uploads mit einem Fehler des Proxys abbrechen | `client_max_body_size` im Reverse Proxy ist kleiner als `MAX_UPLOAD_MB` bzw. die Höchstgröße für SCORM-Pakete oder Videos. |
| eine `.mp4` beim Hochladen abgelehnt wird | Videos sind ausgeschaltet (Admin → **Einstellungen**, Reiter **Funktionen**, Karte „Videos“), dem Konto fehlt das Recht „Videos hochladen“, oder die Datei ist größer als die Höchstgröße für Videos. |
| ein eingebautes Video in einer Seite nicht abspielt | Das Video ist nicht öffentlich freigegeben, die Freigabe hat ein Passwort oder ist abgelaufen. Der Menüpunkt **Einbettcode kopieren** an der Kachel des Videos nennt den Grund. Siehe [Videos](../lehrkraefte/videos.md). |
| die Anmelde-Sperre alle gleichzeitig trifft oder im Protokoll immer dieselbe IP steht | `TRUSTED_PROXIES` in der `.env` enthält nicht die IP des Reverse Proxys, oder der Proxy setzt `X-Forwarded-For` nicht. Danach neu starten mit `sh scripts/deploy.sh --rebuild`. |

Dieser Befehl prüft die App direkt auf dem Server, am Reverse Proxy vorbei:

```sh
curl -fsS http://127.0.0.1:8000/healthz
```

Antwortet er mit `"status":"ok"`, läuft die App, und der Fehler liegt bei DNS oder Reverse Proxy.

### Zwei-Faktor-Anmeldung: Notzugang

Hat der einzige Admin Handy **und** Wiederherstellungscodes verloren, setzt dieser Befehl die Zwei-Faktor-Anmeldung des Kontos zurück:

```sh
docker compose exec app python -m app.cli reset-2fa person@example.org
```

Die Ausgabe lautet „Zwei-Faktor-Anmeldung für person@example.org zurückgesetzt. Das Konto kann sie im Profil neu einrichten.“ Der Vorgang steht im Audit-Log.

| Wenn … | prüfe … |
|---|---|
| Codes bei allen Konten abgelehnt werden | Die Uhr des Servers. Dieser Befehl zeigt Zeit und Abgleich: `timedatectl`. Die Uhr muss per Zeitabgleich (NTP) stimmen. |
| nach einem Wechsel des `ENCRYPTION_KEY` keine Zwei-Faktor-Anmeldung mehr geht | Die hinterlegten Geheimnisse sind unlesbar. Setze die betroffenen Konten mit `reset-2fa` zurück und trage auch das Mail-Passwort neu ein. |

### Kein Superadmin mehr handlungsfähig

Dieser Befehl macht ein bestehendes Konto zum Superadmin, ohne Oberfläche und ohne Code:

```sh
docker compose exec app python -m app.cli grant-superadmin person@example.org
```

### Vorschaubilder

| Wenn … | prüfe … |
|---|---|
| „Renderer nicht erreichbar“ steht | `docker compose ps` – läuft der Container `renderer`? Sein Protokoll: `docker compose logs --tail 50 renderer`. |
| Vorschaubilder als ausgeschaltet gemeldet werden | In der `.env`: `PREVIEWS_ENABLED=true` und ein Wert bei `RENDERER_TOKEN`. Danach `sh scripts/deploy.sh --rebuild`. |

### Sicherung

| Wenn … | prüfe … |
|---|---|
| keine aktuellen täglichen Sicherungen da sind | `docker compose logs --tail 50 db-backup` und ob der Container läuft. |
| der Speicher des Servers voll läuft | Dieser Befehl zeigt, was Docker belegt: `docker system df -v`. Große Posten sind meist das Volume `uploads` und alte Images. |

### Updates

Lehnt `scripts/deploy.sh` ein Update ab, steht der Grund in der Ausgabe hinter „Abgelehnt:“.

| Meldung | Bedeutung und Abhilfe |
|---|---|
| „Tag … gibt es nicht“ | Die Versionsnummer ist falsch geschrieben oder noch nicht veröffentlicht. |
| „keine Liste erlaubter Schlüssel“ oder „… ist nicht von einem erlaubten Schlüssel signiert“ | Diese Meldungen stammen von einem Stand vor 0.14.0, der Versionen noch auf eine Unterschrift prüfte. Siehe [Backup und Update](backup-und-update.md). |
| „… läuft schon (neu bauen mit --rebuild)“ | Die Version ist bereits eingespielt. |
| „… ist älter als der laufende Stand …“ oder „… ist nicht neuer als …“ | Ein Zurück auf ältere Versionen ist gesperrt. |
| „… ist eine Vorabversion …“ | Die Instanz steht im Kanal `stable`. |
| „Instanz … ist auf … festgesetzt“ | In der Datei der Instanz steht `PINNED`. Dort aufheben. |
| „Zwischenstopp nötig: erst …, dann …“ | Spiele zuerst die genannte Version ein. |
| „Sicherung der Datenbank gescheitert, nichts geändert“ | Ist auf dem Server noch Platz? Läuft der Container `db`? |
| „Keine .env im …“ | Du bist im falschen Verzeichnis. |

Hängt ein Update aus dem Admin-Bereich oder ist die Liste alt, zeigen diese Befehle Zeitsteuerung und Protokoll des Update-Dienstes:

```sh
systemctl list-timers 'htmlshare-updater*'
journalctl -u 'htmlshare-updater*' --since today
```
