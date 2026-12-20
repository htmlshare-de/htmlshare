# Datenschutz und Verarbeitungsverzeichnis

> **Hinweis:** Dieses Dokument ist eine **Vorlage** auf Basis der tatsächlich
> in HTMLShare verarbeiteten Datenarten. Die Felder mit `<PLATZHALTER>` muss
> der Verantwortliche (Schule bzw. Schulträger) konkret ausfüllen. Es
> ersetzt **nicht** die Prüfung durch die Schuldatenschutzbeauftragte.

## 1. Verantwortlicher

| Feld | Wert |
|---|---|
| Name der Schule / Einrichtung | `<PLATZHALTER>` |
| Anschrift | `<PLATZHALTER>` |
| Vertretungsberechtigte:r | `<PLATZHALTER>` |
| Datenschutzbeauftragte:r | `<PLATZHALTER>` |
| E-Mail | `<PLATZHALTER>` |

## 2. Zweck der Verarbeitung

- Bereitstellen von Unterrichtsmaterialien (HTML-Seiten, PDFs, Bildern)
  durch Lehrkräfte für Schüler:innen über einen Klick-Link.
- Versionierung und nachvollziehbare Veröffentlichung dieser Inhalte
  (Welche Seite war wann mit welchem Inhalt sichtbar?).
- Optionale Anbindung an GitHub-Repositories der Lehrkräfte für
  automatisierte Veröffentlichung.
- **Optional, standardmäßig aus (Beta):** Speichern der Eingaben, die
  Schüler:innen in einer Seite machen, damit sie auf einem anderen Gerät
  weiterarbeiten können (Abschnitt 5.7).

## 3. Rechtsgrundlage

- **Lehrkräfte-Accounts:** Art. 6 Abs. 1 lit. b DSGVO (Vertrag mit
  Dienstherrn / Schule) bzw. Art. 6 Abs. 1 lit. e DSGVO (öffentliche
  Aufgabe — Schulunterricht).
- **Schüler:innen-Zugriffe** auf veröffentlichte Seiten: keine
  personenbezogenen Konten; lediglich anonymisierte Zugriffszählung
  (siehe Abschnitt 5 Punkt 5).
- **Gespeicherte Eingaben von Schüler:innen** (nur wenn eingeschaltet,
  Abschnitt 5.7): Art. 6 Abs. 1 lit. e DSGVO in Verbindung mit dem
  Schulgesetz des Landes — `<PLATZHALTER: von der Schule zu prüfen>`.
  Die Funktion darf erst eingeschaltet werden, wenn die
  Datenschutzbeauftragte zugestimmt hat.
- **Bei externer SMTP-Anbindung (z.&nbsp;B. Mailjet):** Auftragsverarbeitung
  nach Art. 28 DSGVO, AV-Vertrag mit dem Anbieter erforderlich.

## 4. Betroffene Personengruppen

- Lehrkräfte (eigene Accounts)
- Administrator:innen (untermenge Lehrkräfte)
- Schüler:innen (anonym, über Page-Links)
- Externe Empfänger:innen geteilter Links (z.&nbsp;B. Eltern)

## 5. Datenarten

### 5.1 Account-Daten (Tabelle `users`)

| Feld | Inhalt | Speicherdauer |
|---|---|---|
| `username` | freie Benutzerkennung | bis Account-Löschung + Papierkorb-Frist (Standard 30 Tage) |
| `email` | dienstliche E-Mail | bis Account-Löschung + Papierkorb-Frist |
| `password_hash` | Argon2id-Hash (kein Klartext) | bis Account-Löschung + Papierkorb-Frist |
| `role` | `admin` / `teacher` | bis Account-Löschung + Papierkorb-Frist |
| `is_active`, `must_change_pw` | Status-Flags | bis Account-Löschung + Papierkorb-Frist |
| `theme_pref` | UI-Einstellung (light/dark) | bis Account-Löschung + Papierkorb-Frist |
| `notify_transfers`, `notify_expiry` | Mail-Benachrichtigungen an/aus (Postkorb, Ablauf-Erinnerung); im Profil schaltbar | bis Account-Löschung + Papierkorb-Frist |
| `invited_by` | wer hat eingeladen | bis Account-Löschung + Papierkorb-Frist |
| `created_at`, `updated_at`, `deleted_at` | Zeitstempel | bis Account-Löschung + Papierkorb-Frist |
| `valid_until`, `expired_at` | Ablaufdatum befristeter Konten und Zeitpunkt der Sperre durch Ablauf | bis Account-Löschung |
| `expiry_warned_for`, `expiry_reminded_at` | Merker, ob und wann die Mails zum Konto-Ablauf verschickt wurden | bis Account-Löschung |

Nach Ablauf der Papierkorb-Frist (`users.deleted_at` + 30 Tage, einstellbar) werden Account und abhängige Daten per
automatischem Cron-Job endgültig entfernt (siehe Abschnitt 8).

### 5.2 Tokens (Tabellen `user_tokens`, `api_tokens`, `sessions`)

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| Invite-/Reset-Token | SHA-256-Hash, niemals Klartext | bis Einlösung oder Ablauf (7 Tage Default) |
| API-Bearer-Token (`sk_`) | SHA-256-Hash + 8-Zeichen-Prefix | bis manueller Widerruf, dann unbegrenzte Audit-Spur über `revoked_at` |
| Cookie-Session | Zufalls-Token + User-ID + Ablauf | 72 Stunden ohne Aktivität |

### 5.2a Verbundene Apps über OAuth (Tabellen `oauth_clients`, `oauth_authorization_codes`, `oauth_refresh_tokens`, `api_tokens`)

Nur wenn der Admin den MCP-Endpunkt eingeschaltet hat und eine Lehrkraft
selbst eine App (z.&nbsp;B. claude.ai) verbindet (ADR 0007, Phase 2).

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| Registrierte App (`oauth_clients`) | Client-ID, von der App selbst angegebener Name, Rücksprung-Adressen, Art der Client-Authentifizierung, ggf. SHA-256-Hash eines Client-Secrets, Zeitpunkt der letzten Nutzung — **kein Personenbezug** | ohne Verbindung 30 Tage nach der letzten Nutzung gelöscht |
| Autorisierungscode | SHA-256-Hash, User-ID, App, Rücksprung-Adresse, gewählte Scopes, PKCE-Challenge, Ressource | 2 Minuten gültig, einmalig; nach einem Tag gelöscht |
| Verbindung (Zeile in `api_tokens` mit `oauth_client_id`) | User-ID, App, Scopes, Ressource, SHA-256-Hash + Prefix des aktuellen Zugriffstokens (1 Stunde gültig), Nutzungszähler, letzte Nutzung | bis „Trennen“ bzw. Ablauf des Refresh-Tokens; 30 Tage danach gelöscht |
| Refresh-Token | SHA-256-Hash, Ablauf, Zeitpunkt der Rotation | 30 Tage, bei jeder Nutzung ersetzt; mit der Verbindung gelöscht |
| Anmelde-Rücksprung (Cookie `oauth_resume`) | verschlüsselt: die Parameter der Verbindungsanfrage | 10 Minuten, nur im Browser |

Klartext von Codes, Tokens und Secrets steht nirgends — weder in der
Datenbank noch im Audit-Log. Das Audit-Log vermerkt Registrierung,
Einwilligung (App, Scopes, Rücksprung-Host), Ausgabe, Erneuerung und
Widerruf mit User-ID und Token-ID.

### 5.2b Partner-Apps (Tabellen `partner_apps`, `partner_links`, Spalte `pages.partner_app_id`)

Nur wenn ein Superadmin „Partner-Apps erlauben“ eingeschaltet hat (Standard
aus) und eine Partner-App wie Scormit angelegt ist (ADR 0008).

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| Partner-App (`partner_apps`) | Name, SHA-256-Hash + Präfix des Schlüssels, erlaubte Aktionen, Ablauf, Widerruf, Nutzungszähler, letzte Nutzung, anlegendes Konto | unbegrenzt als Audit-Spur; nie hart gelöscht |
| Offene Anfrage (`partner_links`, Status `pending`) | von der Partner-App vorgeschlagene E-Mail-Adresse, Zufalls-Kennung (`ref`), Zeitpunkt | bis die Verwaltung bestätigt oder ablehnt; die Adresse wird dabei gelöscht |
| Zuordnung (`partner_links`, Status `confirmed` / `rejected` / `disconnected`) | Konto, Partner-App, `ref`, wer und wann bestätigt bzw. getrennt hat, zuletzt gesendet | solange das Konto besteht; mit dem Konto gelöscht |
| Herkunft einer Seite (`pages.partner_app_id`) | welche Partner-App die Seite angelegt hat | mit der Seite |

Die Partner-App erhält von HTMLShare: den Status ihrer Anfragen, für eine
bestätigte Person deren Grenzen (`scorm_max_upload_mb`, Kontingent und freien
Speicher) und die ID der Seiten, die sie selbst angelegt hat. Sie erhält
**keine** Namen, keine Seiteninhalte, keine Freigabe-Links und **keine Daten
von Schüler:innen** (Lernstände, Ergebnisse). Ob es zu einer Adresse ein Konto
gibt, erfährt sie nicht. Das Audit-Log vermerkt Anlegen, Erneuern, Widerrufen,
jeden Schritt der Zuordnung und jeden Upload mit Partner-ID — ohne Schlüssel,
ohne E-Mail, ohne Inhalt. Die Lehrkraft sieht ihre Verbindungen unter
„Einstellungen → Verbundene Partner-Apps“ und kann sie selbst trennen.

### 5.3 Inhalte (Tabellen `pages`, `folders`, `page_versions`)

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| Titel, Slug, Folder-Zuordnung | von Lehrkraft erfasst | bis Löschung + Papierkorb-Frist |
| Datei-Inhalte (HTML, PDF, Bilder) | unter `uploads/<page_uuid>/v<n>/` | bis Löschung + Papierkorb-Frist, Files werden danach unwiederbringlich entfernt |
| `is_public`, `password_hash`, `expires_at` | Sichtbarkeitsregeln | bis Löschung + Papierkorb-Frist |
| `reminder_sent_for` (auch in `api_tokens`) | Ablaufdatum, zu dem die Erinnerungsmail verschickt wurde | wie die Freigabe bzw. das Token |
| Datenschutz-Check (`page_versions.privacy_report`) | Bericht je Version: fremde Hosts, die die Seite beim Öffnen abruft, fehlende Dateien, große eingebettete Daten. Wird **lokal** aus den hochgeladenen Dateien berechnet; der Check ruft nichts ab und enthält keine personenbezogenen Daten. Abschaltbar in den Einstellungen (`privacy_check_enabled`) | wie die Version; verschwindet mit ihr |
| Vorschaubild (`uploads/<page_uuid>/_preview.webp`) | automatisch erzeugte, verkleinerte Abbildung des Seitenanfangs; abgeleitete Kopie des Inhalts. Wird nur der Besitzerin im Dashboard angezeigt, nie öffentlich ausgeliefert | wie die Datei-Inhalte; wird mit der Seite gelöscht |
| Linksammlung (Tabellen `links`, `link_folders`; Bilder unter `uploads/_links/<uuid>/`) | von der Lehrkraft gespeicherte Adressen fremder Webseiten mit Titel, Notiz, Ordner und Reihenfolge; dazu vom Server geholter Titel, Bildschirmfoto, Bild und Symbol der Webseite sowie ein eigenes Bild. Nur für das eigene Konto sichtbar, nie öffentlich ausgeliefert. Das Audit-Log nennt nur die Domain, nicht die Adresse | bis Löschung + Papierkorb-Frist; mit dem Konto gelöscht |
| `pdf_enabled` | Schalter der Lehrkraft: zeigt den Schüler:innen auf der Seite „Als PDF speichern“. Die PDF wird **im Gerät** des Kindes aus der angezeigten Seite gebaut (`static/js/htmlshare-print.js`, SnapDOM und jsPDF, beide selbst gehostet). Nichts davon wird übertragen, verarbeitet oder gespeichert; es entsteht keine Verarbeitung auf dem Server | bis Löschung + Papierkorb-Frist |

### 5.4 GitHub-Anbindung (Tabelle `github_links`)

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| Repo, Branch, File-Path | von Lehrkraft erfasst | bis Trennung der Verknüpfung |
| GitHub-Personal-Access-Token | AES-256-GCM verschlüsselt mit `ENCRYPTION_KEY` aus `.env` | bis Trennung der Verknüpfung |
| Webhook-Secret | Klartext, nur für HMAC-Verifikation | bis Trennung |

### 5.5 Zugriffe auf veröffentlichte Seiten (Tabelle `access_log`)

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| `page_id`, `accessed_at` | welche Seite, wann | 90 Tage, dann löscht der nächtliche Aufräumlauf |
| `ip_hash` | **SHA-256-Hash** der Client-IP mit Salt aus `APP_SECRET` | 90 Tage — der **Klartext der IP wird nicht gespeichert** |

Aus dem Hash lässt sich die IP nicht zurückrechnen (Pre-Image-resistance);
gleiche IPs erzeugen aber gleiche Hashes, sodass Wiederbesuche grob
unterscheidbar sind — vergleichbar mit einem anonymisierten Statistik-
Eintrag. Bei anonymen Besuchen auf `pages.X` setzt die App nur das technisch
notwendige Cookie `csrftoken` (Schutz vor gefälschten Anfragen): ein
Zufallswert ohne Bezug zu Person, Konto oder Aufruf, der nicht auf dem Server
gespeichert wird und beim Schließen des Browsers verfällt. Anmelde-,
Sitzungs- oder Tracking-Cookies gibt es dort nicht.

### 5.5a Statistik der Last (Tabellen `usage_daily`, `usage_hourly`, `usage_alerts`)

| Tabelle | Inhalt | Speicherdauer |
|---|---|---|
| `usage_daily` | Summe je Tag (Ortszeit), Kennzahl, Gruppe, Konto und Seite: Aufrufe, ausgelieferte und hochgeladene Bytes, Renderer-Läufe, Sekunden der Video-Umwandlung, Anfragen mit Token, Speicherstand | 400 Tage (13 Monate) |
| `usage_hourly` | Summe je Stunde (UTC), Kennzahl und Gruppe — ohne Konto und Seite | 8 Tage |
| `usage_alerts` | welche Warnung der Traffic-Grenze (80 % / 100 %) in einem Monat für ein Konto oder eine Gruppe schon verschickt wurde | 13 Monate |

Keine IP-Adresse, kein Prüfwert, keine Uhrzeit einzelner Aufrufe. Wird ein
Konto oder eine Seite gelöscht, bleiben die Summen ohne Bezug stehen
(Fremdschlüssel `ON DELETE SET NULL`). Lesen dürfen Superadmins (ganze
Instanz) und Admins mit dem Recht `admin.statistics` (nur die eigene Gruppe).
Die Statistik einer Seite für die Lehrkraft liest Aufrufe vor dem ältesten
Tag in `access_log` aus `usage_daily`.

### 5.6 Audit-Log (Tabelle `audit_log`)

Sicherheitsrelevante Ereignisse (Login, Token-Vergabe, Rolle-Änderung,
User-Löschung, Setup-Abschluss). Enthält:

- `actor_user_id` (wer)
- `action` (was, dotted-string)
- `target_type`, `target_id` (an wem)
- `payload` (Kontext-Metadaten, **niemals Secrets**)
- `ip` (gehashte Client-IP), `user_agent`
- `occurred_at`

Speicherdauer: in der Voreinstellung unbegrenzt (nachweisbare Audit-Spur für
sicherheits- und disziplinarrechtliche Vorgänge). Ein Superadmin kann unter
Admin → Einstellungen → Sicherung und Fristen → „Audit-Log“ eine Frist in Tagen setzen
(`app_settings.audit_retention_days`, 0 = nie löschen); ältere Einträge löscht
dann der nächtliche Aufräumlauf.

### 5.7 Gespeicherte Eingaben von Schüler:innen (Tabelle `share_responses`)

Nur vorhanden, wenn der Admin die Funktion eingeschaltet **und** eine
Lehrkraft sie an einer Freigabe aktiviert hat. Standard: aus.

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| `code` | zufälliger 8-stelliger Code, vom Server vergeben; kein Name, kein Konto | bis zur Löschung des Stands |
| `state` | was das Kind in die Seite eingegeben hat (Formularfelder, Spielstand) — **Freitext kann beliebige Inhalte enthalten** | 90 Tage nach der letzten Änderung (einstellbar), außerdem mit der Freigabe oder auf Knopfdruck der Lehrkraft |
| `page_version`, `created_at`, `updated_at` | Version der Seite, Zeitstempel | wie der Stand |
| `submitted_at`, `score`, `score_max` | optional: „abgegeben“ und Ergebnis, falls die Seite das meldet | wie der Stand |

Es werden **keine** IP-Adressen, Namen oder Gerätekennungen am Stand
gespeichert. Der Code liegt zusätzlich im Browser-Speicher
(`localStorage`) des Geräts, nicht in einem Cookie.

Personenbezug: Der Code allein identifiziert niemanden. Ein Bezug entsteht,
wenn ein Kind seinen Namen in ein Feld schreibt oder — in der Stufe
„Einsammeln“ — die Lehrkraft Codes Kindern zuordnet. In der Stufe
„Weitermachen“ kann die Lehrkraft die Eingaben nicht einsehen; die Seite
zeigt dem Kind an, ob die Lehrkraft mitlesen kann.

**Restrisiko gemeinsamer Browser-Speicher.** Alle Seiten einer Instanz
laufen unter demselben `pages_host` und teilen sich im Browser
`localStorage`, `sessionStorage`, IndexedDB und Cookies. Ein Skript in einer
anderen Seite derselben Instanz kann deshalb auf demselben Gerät den Code
eines Kindes lesen und damit dessen Stand abrufen oder ändern; ebenso
alles, was eine Seite selbst im Browser ablegt. Seiten anderer Instanzen
und die Anmeldung der Lehrkraft (share-Host) sind nicht betroffen. Das
Risiko ist bewusst in Kauf genommen (ADR 0005, Annahme: nur eingeladene
Lehrkräfte laden hoch). Gegenmaßnahmen: § 4 „Fremde Skripte“ der
Standard-Nutzungsbedingungen, Hinweis „Speichert Daten im Browser“ im
Datenschutz-Check, KI-Prompt ohne lokale Ergebnisse. Vollständig beheben
würde es nur eine eigene Subdomain je Freigabe.

Das gilt auch **über Gruppen hinweg**: Auf einer Instanz mit mehreren Schulen
teilen sich deren Seiten denselben `pages_host`. Eine Lehrkraft einer anderen
Schule ist keine eingeladene Kollegin; das Risiko bleibt trotzdem hingenommen
(17.12.2026, Befund B-02 im Isolationstest). Gründe: Der Angriff setzt ein
namentliches Konto voraus, das absichtlich ein Skript hochlädt (Verstoß gegen
§ 3 e und § 4 der Nutzungsbedingungen, Upload dem Konto zugeordnet, Seite
sperrbar), und dasselbe Gerät; erreichbar wäre der Stand eines Kindes zu einer
Freigabe, nicht die Anmeldung oder ein Konto. Schulen auf einer gemeinsamen
Instanz werden in der Vereinbarung zur Auftragsverarbeitung auf diesen Punkt
hingewiesen; wer ihn nicht tragen will, bekommt eine eigene Instanz. Neu
bewertet wird bei einem Vorfall, bei Konten ohne Einladung oder wenn Eingaben
für Noten oder Gesundheitsdaten genutzt werden.

Begründung der Entwurfsentscheidungen: `docs/adr/0005-ergebnisse-speichern.md`.

**Videos (Seiten der Art `video`).** Mit dem Schalter `video_enabled`
(standardmäßig aus) laden Lehrkräfte kurze Videos als `.mp4` hoch und binden
sie in ihre Seiten ein. Das Video liegt auf dieser Instanz und wird von ihr
ausgeliefert; beim Abspielen entsteht keine Verbindung zu Dritten. Der Server
wertet den Inhalt des Videos nicht aus. Abrufe eines Videos
werden nicht gezählt und stehen nicht im Zugriffsprotokoll. Eingebettet
werden kann nur ein Video mit öffentlicher Freigabe ohne Passwort: Wer die
Adresse kennt, kann es abrufen. Sind Personen zu sehen oder zu hören, ist
die Lehrkraft für die Einwilligung verantwortlich; die Hilfe weist darauf
hin. Von einem Video bleibt nur die aktuelle Version gespeichert.

**YouTube-Videos (Seiten der Art `youtube`, Spalte `page_versions.youtube`).**
Mit dem Schalter `youtube_enabled` (standardmäßig aus, auch je Gruppe
abschaltbar) legen Lehrkräfte aus einer YouTube-Adresse eine eigene Seite an.
Gespeichert werden Video-ID, Ausschnitt (Start, Ende), Titel und Kanal des
Videos, der Zeitpunkt des Abrufs und das Startbild (`poster.webp`). Titel,
Kanal und Startbild holt der **Server** beim Anlegen einmal über oEmbed
(`www.youtube.com`) und `i.ytimg.com`; Google sieht dabei die IP-Adresse des
Servers, keine Daten der Lehrkraft. Die Abspielseite unter `/p/` lädt bis zum
Klick auf „Abspielen“ nur Inhalte dieser Instanz (eigene CSP, `frame-src` nur
`www.youtube-nocookie.com`). Erst nach dem Klick lädt der Browser der
Schülerin bzw. des Schülers den Player von Google (USA); Google erhält dann
IP-Adresse, Gerätedaten und als Herkunft die Adresse der Instanz
(`strict-origin`, ohne Pfad). Ab diesem Punkt gelten die Bedingungen von
Google, Werbung ist möglich. Wählt jemand „Auf diesem Gerät immer erlauben“,
speichert nur der Browser des Geräts einen Eintrag (`localStorage`,
Schlüssel `hs-youtube-ok`); der Server speichert nichts. Die Datenschutzerklärung
der Instanz muss YouTube als Empfänger nennen.

**Offline-Kopie von YouTube (Schalter `youtube_offline_enabled`, ADR 0014).**
Standardmäßig aus und nur mit Compose-Profil `youtube-offline`. Auf Auftrag
der Lehrkraft holt der Dienst `ytfetch` das Video einmal von YouTube; er
bekommt nur die Video-ID und hat keinen Zugang zur Datenbank. YouTube sieht
die IP-Adresse des Servers, keine Daten der Lehrkraft. Danach läuft der Weg der
Video-Umwandlung (unten); die fertige Datei liegt als `video.mp4` in der
Version der Seite, die Abspielseite lädt dann nichts mehr von YouTube. Je
Auftrag kommen in `video_jobs` dazu: Video-ID, Ausschnitt, Herkunft
`youtube` und die gewählte Grundlage (`rights_basis`: eigenes Video,
Erlaubnis, freie Lizenz). Die Bestätigung der Lehrkraft steht mit festem
Text, Konto und Zeitpunkt im Audit-Log (`youtube.offline_confirmed`); sie
reist nicht mit der Seite (Export, Postkorb). Löscht die Lehrkraft die
Offline-Kopie, entsteht eine neue Version ohne `video.mp4`.

**Video-Umwandlung (Tabelle `video_jobs`, Volumes `video-in` und `video-out`).**
Mit dem zweiten Schalter `video_convert_enabled` (standardmäßig aus, auch je
Gruppe abschaltbar) laden Lehrkräfte auch `.mov` und `.m4v` hoch. Wird ein
Video umgewandelt, geschieht das auf diesem Server, im Container `transcoder`
ohne Netzzugang nach außen (ADR 0013). Dabei werden eingebettete Angaben wie
Aufnahmeort, Gerät und Aufnahmezeit entfernt. Das Original wird danach
gelöscht: sofort nach der Umwandlung oder dem Abbrechen, nach einem Fehler
spätestens nach 24 Stunden, ohne gewählte Größe ebenfalls nach 24 Stunden.
Je Auftrag speichert `video_jobs` Konto, Gruppe, Dateiname und Größe des
Originals, Titel, Ziel-Ordner, die technischen Angaben der Prüfung (Länge,
Auflösung, Codecs, Bildrate, Drehung, HDR), gewählte Größe, Fortschritt,
Fehlertext, ob eine Mail gewünscht war und gesendet wurde, und Zeitpunkte.
Die Zeile wird 30 Tage nach dem Ende gelöscht, spätestens mit dem Konto. Auf
Wunsch geht eine Mail an die Lehrkraft selbst; sie zählt zu den
Mail-Grenzen. Das Audit-Log vermerkt Anlegen, Start, Ende, Fehler, Abbruch
und Mail (`video_job.*`) ohne Dateinamen.

**SCORM-Pakete (Tabelle `scorm_attempts`).** Ist die Seite ein SCORM-Paket
(Schalter `scorm_enabled`, standardmäßig aus), liegt je Code und
Lerneinheit der SCORM-Datensatz (`cmi`) in `scorm_attempts`: Lernstand
(`suspend_data`, Position), Status, Punkte, Bearbeitungszeit und — falls das
Paket sie meldet — die **Einzelantworten** (`cmi.interactions`). Das sind
Leistungsdaten; es gelten dieselben Regeln wie oben (nur mit „Eingaben
speichern“, Einsicht nur bei „Einsammeln“, Löschung mit dem Stand, nach
90 Tagen oder auf Knopfdruck). Name und Kennung des Kindes, die ein Paket
abfragt (`student_name`/`learner_name`), bleiben leer bzw. sind der Code.
Ohne „Eingaben speichern“ merkt sich nur der Browser des Geräts den
Lernstand (`localStorage`), der Server speichert nichts — dieser Stand
unterliegt dem oben beschriebenen Restrisiko des gemeinsamen
Browser-Speichers.

### 5.8 Sicherungen je Konto (Tabelle `user_backups`, Verzeichnis `uploads/_backups`)

Nur vorhanden, wenn der Admin `backups_enabled` einschaltet (Standard: aus).
Eine Sicherung ist eine ZIP-Datei mit allen Seiten, Ordnern, Tags, Freigaben
(samt Passwort-Prüfwerten) und Profil-Einstellungen einer Lehrkraft; sie
liegt `backup_retention_days` Tage (Standard 7) auf dem Server und wird dann
gelöscht. Keine Eingaben von Schüler:innen, keine Statistik, keine Tokens.

**Automatische Sicherung und Mail.** Erlaubt der Admin die Automatik
(`autobackup_enabled`, Standard aus) und schaltet eine Lehrkraft sie im
Profil ein, entsteht in der eingestellten Häufigkeit eine neue Sicherung.
Ist `backup_reminders_enabled` an, geht danach eine Mail an die hinterlegte
Adresse; vermerkt wird nur der Zeitpunkt (`users.backup_last_notified_at`).
Die Mail enthält standardmäßig nur einen Link ins Profil — heruntergeladen
wird nach der Anmeldung.

**Option Download-Link (`backup_mail_download_link`, Standard aus).** Dann
enthält die Mail zusätzlich einen Link, der **ohne Anmeldung** die ganze
Sicherung liefert. Gespeichert wird nur ein Hash des Links; er gilt 24
Stunden ab Versand und für einen Download und wird außerdem durch einen
Download im Profil oder das Ausschalten der Option ungültig. Risiko: Wer die
Mail liest oder weitergeleitet bekommt, erhält alle Inhalte des Kontos und
die Passwort-Prüfwerte seiner Freigaben. Die Mail weist darauf hin. Jeder
Download wird im Audit-Log mit dem Weg (`profile`/`token`) vermerkt, ohne
Link oder Hash.

### 5.9 Zwei-Faktor-Anmeldung für den Admin-Bereich (Tabellen `user_totp`, `user_recovery_codes`, Spalten `sessions.mfa_valid_until`, `users.mfa_required`)

Nur in Gebrauch, wenn der Admin die Richtlinie `admin_2fa_policy` auf
`optional` oder `required` stellt (Standard: `off`), und nur für Admins.

| Datenart | Inhalt | Speicherdauer |
|---|---|---|
| TOTP-Secret (`user_totp.secret_enc`) | gemeinsames Geheimnis mit der Authenticator-App, nur AES-256-GCM-verschlüsselt | bis zum Abschalten, Zurücksetzen oder zur Löschung des Kontos |
| Zustand (`confirmed_at`, `last_counter`, `failed_count`, `locked_until`) | seit wann eingerichtet, letzter angenommener Zeitschritt, Fehlversuche, Sperre | wie das Secret |
| Wiederherstellungscodes (`user_recovery_codes`) | SHA-256-Hash, Zeitpunkt der Nutzung; Klartext nur einmal bei der Anzeige | bis zum Neuerzeugen, Abschalten, Zurücksetzen oder zur Löschung des Kontos |
| `sessions.mfa_valid_until` | bis wann die Sitzung den Admin-Bereich ohne neue Abfrage betritt | mit der Sitzung |
| `users.mfa_required` | Pflicht je Konto an/aus | bis Account-Löschung + Papierkorb-Frist |

Die Authenticator-App läuft auf dem Gerät der Person; HTMLShare überträgt
nichts an Dritte. Das Audit-Log vermerkt Einrichten, Bestätigen,
Fehlversuche, Sperre und Zurücksetzen — nie Codes oder das Secret.

## 6. Empfänger der Daten

- Innerhalb der App: nur eingeloggte Lehrkräfte (eigene Daten +
  veröffentlichte Pages) und Admin:innen.
- Externe Empfänger (mit Auftragsverarbeitungs-Vertrag):
  - SMTP-Anbieter (falls externer Anbieter wie Mailjet / Postmark
    konfiguriert ist) — bekommt Empfänger-E-Mails von Einladungen und
    Reset-Mails. Ist die **Ablauf-Erinnerung** eingeschaltet (Admin-Schalter,
    Standard aus), geht an die **eigene Adresse** der Lehrkraft eine
    Sammelmail mit Titel, Freigabe-Name und Ablaufdatum ihrer bald
    ablaufenden öffentlichen Freigaben und API-Token-Namen. Abschaltbar im
    Profil unter „Benachrichtigungen“ (`notify_expiry`).
  - GitHub (Microsoft Corp.) — wird kontaktiert beim manuellen Sync oder
    Webhook-Verifikation; Repo-Dateiinhalte werden über die offizielle
    REST-API geholt.
- **KI-Assistenten über MCP** (`/api/v1/mcp`, Admin-Schalter, Standard aus):
  Liest oder ändert ein KI-Assistent (z.&nbsp;B. Claude Code) eine Seite, geht
  der Seiteninhalt an den Anbieter dieses Assistenten — **nur auf Wunsch der
  Lehrkraft** und nur mit ihrem eigenen API-Token. HTMLShare selbst schickt
  nichts an KI-Anbieter; der Assistent holt die Daten. Erreichbar sind nur die
  eigenen Seiten der Lehrkraft, nie die anderer. Ob der Anbieter die Daten in
  einem Drittstaat verarbeitet, hängt vom gewählten Assistenten ab und liegt
  in der Verantwortung der Lehrkraft bzw. der Schule. Das Audit-Log vermerkt
  jede Änderung mit `via: mcp` und Token-ID, aber ohne Seiteninhalt.
  Videos gehen nie durch den Assistenten: Für ein neues Video stellt
  HTMLShare eine Einmal-Adresse aus (`/vu/<token>`, 15 Minuten, ein Upload),
  an die die Lehrkraft oder ihr Rechner die Datei direkt schickt. Die Adresse
  läuft durch das Gespräch mit dem Assistenten; wer sie hat, kann genau ein
  Video ins Konto legen, aber nichts lesen oder ändern. Gespeichert wird nur
  ein Prüfwert des Tokens, das Audit-Log vermerkt Ausstellen und Einlösen.
  Ist die Video-Umwandlung an, legt die Adresse statt der Seite einen Auftrag
  an (5.7). Dann zeigt `/vu/<token>/status` einen Tag lang Stand, Titel und
  Fehlertext dieses einen Auftrags, und das Werkzeug `video_job_status` gibt
  dem Assistenten Stand und Titel der eigenen Aufträge, keine Inhalte.
  Mit dem zweiten Schalter „Skills und Aufräum-Werkzeuge“ (Standard aus,
  ADR 0011) sieht der Assistent zusätzlich Namen und Aufbau der eigenen
  Ordner und darf im Konto der Lehrkraft Ordner anlegen, Seiten verschieben,
  umbenennen und in den Papierkorb legen sowie ältere Versionen endgültig
  löschen. Die Anleitungen (Skills), die HTMLShare dabei ausliefert, sind
  fester Text der Software ohne Daten von Personen.
  Verbindet die Lehrkraft eine App per OAuth (z.&nbsp;B. claude.ai), gibt
  HTMLShare keine Profildaten (Name, E-Mail) an die App heraus — nur das,
  was die Werkzeuge liefern. Die Verbindung lässt sich unter
  „Einstellungen → Verbundene Apps“ jederzeit trennen (5.2a).
- **Partner-Apps** (z.&nbsp;B. Scormit, Schalter „Partner-Apps erlauben“,
  Standard aus): HTMLShare **empfängt** Pakete; an die Partner-App geht nur,
  was in 5.2b steht. Senden darf sie erst, wenn die Verwaltung die Zuordnung
  bestätigt hat. Ablauf-Erinnerungen zu Partner-Apps gehen an die anlegende
  Person bzw. an die Superadmins.
- **Feedback** (Schalter „Feedback-Knopf einschalten“,
  Standard aus): Schickt eine Lehrkraft **selbst** Feedback, geht eine Mail
  an die Adresse, die die Instanz eingetragen hat (keine Vorgabe). Inhalt: der
  Text, Screenshots, eine Sprachnachricht (Stimme der Lehrkraft) und als
  Kontext Name, E-Mail-Adresse, Rolle, Gruppe, geöffnete Seite, Version,
  Browser und Bildschirmgröße. Die Instanz speichert davon nichts; Dateien
  liegen nur während der Anfrage im Speicher bzw. in einer temporären Datei.
  Das Audit-Log vermerkt `feedback.sent` mit Art und Zahlen, ohne Inhalt.
  Der Empfänger lässt das Feedback **mit einem KI-Werkzeug** zusammenfassen
  und auswerten; das Fenster weist darauf hin und bittet, keine Daten von
  Schüler:innen auf Screenshots zu zeigen. Den KI-Dienst nennt die
  Datenschutzerklärung der jeweiligen Instanz (siehe 7).
- **IServ je Gruppe, Einrichtung durch den Admin der Gruppe** (Freigabe je
  Gruppe, Standard aus): Ändert der Admin einer Gruppe die Verbindung zum
  IServ, geht eine Mail an alle Superadmins mit seinem Namen, seiner
  E-Mail-Adresse, der Gruppe und der alten und neuen IServ-Adresse — ohne
  Client-ID und Secret. Mit einer neuen Adresse löscht die App die
  IServ-Kennung (`iserv_uuid`) der Konten der Gruppe; sie entsteht beim
  nächsten Anmelden neu.
- **Hilfe ohne Anmeldung** (`/info/hilfe`, Schalter „Hilfe für Lehrkräfte
  öffentlich zeigen“, Standard aus, nur Superadmin): Die Hilfetexte für
  Lehrkräfte samt Bildern sind dann für alle abrufbar und für Suchmaschinen
  auffindbar; mit dem zweiten Schalter „Videos für Lehrkräfte öffentlich
  zeigen“ auch die Erklärvideos. Gezeigt werden nur Inhalte der Software
  (Bilder und Videos aus einer Demo-Instanz mit erfundenen Daten), keine
  Inhalte, Konten oder Freigaben der Instanz. Die App setzt bei diesen
  Abrufen **kein Cookie** und speichert **keinen Aufruf** (kein Eintrag in
  `access_log`, keine Statistik). Ist unter „Kontakt der Administration“
  eine E-Mail-Adresse eingetragen, steht sie mit dem Namen auf jeder
  öffentlichen Hilfeseite. Wirksam ist der Schalter nur, solange Impressum
  und Datenschutz gefüllt sind; die Hilfe für die Administration bleibt
  immer hinter der Anmeldung. Jede Änderung des Schalters steht im Audit-Log
  (`settings.help_public.updated`).
- Kein Versand an Dritte ohne explizite Konfiguration durch den Admin.
- **Gespeicherte Eingaben (5.7):** bleiben auf dem Server. Einsehen kann sie
  nur, wer den Code kennt; in der Stufe „Einsammeln“ zusätzlich die
  Lehrkraft, der die Freigabe gehört — nicht andere Lehrkräfte, nicht
  Admins über die Oberfläche. Seiten anderer Lehrkräfte laufen technisch im
  selben Browser-Bereich und könnten einen dort liegenden Code auslesen
  (ADR 0005).
- **Vorschaubilder:** Zum Erzeugen des Bildes lädt der Server die Seite in
  einem abgeschotteten Browser (Container `renderer`). Bindet eine Seite
  externe Inhalte ein (z.&nbsp;B. Schriften oder Stile von einem CDN), ruft
  der **Server** diese Adressen ab — so, wie es sonst der Browser jeder
  Besucherin täte. Dabei werden keine personenbezogenen Daten, Cookies oder
  Zugangsdaten übertragen; sichtbar ist für den Anbieter nur die IP-Adresse
  des Servers. Abschaltbar über `PREVIEWS_ENABLED=false`.
- **Linksammlung:** Speichert eine Lehrkraft die Adresse einer fremden
  Webseite, ruft der Server (Container `renderer`) diese Adresse einmal ab,
  um Titel und Vorschaubild zu holen — und erneut, wenn die Lehrkraft
  „Vorschaubild neu erzeugen“ wählt. Der Betreiber der Webseite sieht die
  IP-Adresse des Servers, nicht die der Lehrkraft; Cookies, Referer und
  Angaben zum Konto werden nicht übertragen. Der Renderer erreicht nur
  Adressen im öffentlichen Internet. Schalter `links_enabled` (Admin →
  System), Vorgabe aus; Instanzen von vor 0.38 behalten „an“ (Migration 0053).

## 7. Drittstaatentransfers

- **YouTube (Google)** ist ein US-Anbieter. Daten gehen nur dorthin, wenn
  jemand auf einer YouTube-Seite auf „Abspielen“ klickt oder es auf dem Gerät
  dauerhaft erlaubt hat (EU-US Data Privacy Framework).

- **GitHub** ist ein US-Anbieter. Falls Lehrkräfte private GitHub-Repos
  anbinden, findet Datentransfer in die USA statt (Standardvertrags-
  klauseln, EU-US Data Privacy Framework).
- **Feedback (6):** Wertet der Empfänger Feedback mit einem KI-Dienst
  eines US-Anbieters aus, gehen Inhalt und Kontext dorthin. Die
  Datenschutzerklärung der Instanz muss den Dienst nennen.
- SMTP-Provider abhängig von Auswahl. Bei deutschen Hostern (z.&nbsp;B.
  Mailbox.org, IONOS) kein Drittstaaten-Transfer.

## 8. Löschkonzept

- **Lehrkräfte-Accounts** können vom Admin-Panel aus soft-deletet werden
  (`users.deleted_at` wird gesetzt). Nach der Papierkorb-Frist (Standard
  30 Tage) werden Account und
  alle abhängigen Daten (Pages, Folders, Tags, Tokens, Sessions) per
  automatischem Cron-Job (`app.services.cleanup.run_cleanup`) endgültig
  aus DB und Filesystem entfernt.
- **Befristete Konten** (`users.valid_until`, Migration 0037): Der
  nächtliche Aufräumlauf sperrt sie am Tag nach dem Stichtag
  (`users.expired_at`). Freigaben werden nicht mehr ausgeliefert, API-Tokens
  widerrufen. Die Person erreicht nur noch die Seite „Konto abgelaufen“ und
  kann dort eine Sicherung ihrer Seiten herunterladen. 90 Tage nach der
  Sperre (`app_settings.account_expiry_purge_days`, 14 bis 365) werden
  Account, Seiten, Dateien und Sicherungen endgültig entfernt. Vor dem
  Stichtag und nach der Sperre geht je eine Mail an die hinterlegte Adresse,
  nach der Sperre alle 30 Tage, bis eine Sicherung heruntergeladen wurde.
  Diese Mails lassen sich nicht abschalten, weil sie eine Löschung ankündigen.
- **Einzelne Seiten** können vom Owner soft-deletet werden, gleiche
  Papierkorb-Frist.
- **Audit-Log** bleibt erhalten, solange keine Frist gesetzt ist (siehe 5.6).
- **Access-Log-Hashes** bleiben erhalten (siehe 5.5).
- **Protokolle der Container** (Ausgabe von App, Renderer, Umwandlungsdienst,
  Datenbank und Sicherung, bei Uvicorn mit IP-Adresse je Zugriff) werden
  nach Größe rotiert: höchstens fünf Dateien zu 10 MB je Dienst, die älteste
  wird überschrieben. Wie lange das reicht, hängt vom Verkehr ab.
- **Gespeicherte Eingaben (5.7):** automatisch 90 Tage nach der letzten
  Änderung (`app_settings.responses_retention_days`), sofort beim Löschen
  der Freigabe, jederzeit durch die Lehrkraft („Alle löschen“).
- **Video-Umwandlung (5.7):** Originale sofort nach der Umwandlung oder dem
  Abbrechen, nach einem Fehler oder ohne gewählte Größe nach 24 Stunden;
  Auftragszeilen 30 Tage nach dem Ende (nächtlicher Aufräumlauf).
- **OAuth-Verbindungen (5.2a):** sofort unwirksam durch „Trennen“;
  Codes nach einem Tag, beendete Verbindungen und ungenutzte Apps nach
  30 Tagen gelöscht (nächtlicher Aufräumlauf).
- Die Papierkorb-Frist (Standard 30 Tage) ist in
  `app_settings.cleanup_soft_delete_days` konfigurierbar (Admin →
  Einstellungen → „Papierkorb“).

## 9. Sicherheitsmaßnahmen (Stand 2026-05)

- Passwoerter: Argon2id
- GitHub-Tokens + SMTP-Passwoerter: AES-256-GCM in DB
- IP-Adressen: SHA-256-Hash mit Salt, niemals Klartext
- HTTPS-Pflicht über Reverse Proxy (NPM, Let's Encrypt)
- Subdomain-Trennung `share.X` (Anmelde-Cookies) / `pages.X` (ohne Anmelde- und Sitzungs-Cookie; nur das CSRF-Cookie `csrftoken`) — Anwendung
  gegen Cross-Site-Script-Vektoren in Lehrer-HTML
- Rate-Limit auf Login (5 Versuche / 5 min pro Client-IP)
- Optionale Zwei-Faktor-Anmeldung (TOTP) für den Admin-Bereich, Sperre
  nach 5 Fehlversuchen für 15 Minuten (5.9)
- CSRF-Schutz auf allen schreibenden Cookie-Routen
- Automatische tägliche DB-Backups mit 30-Tage-Retention
- Audit-Log für sicherheitsrelevante Vorgänge
- Trennung der Gruppen (Schulen) auf einer gemeinsamen Instanz (ADR 0010):
  Eingrenzung zentral in `services/groups.py`; jede Route und jede Tabelle ist
  eingestuft, eine neue ohne Einstufung lässt den Test rot werden. Geprüft am
  17.12.2026 (Stand v0.37.0 mit Fix B-01) mit dem Isolationstest
  `app/tests/isolation/`: Lehrkraft und Admin einer anderen Gruppe, je mit
  Sitzung und API-Token, sowie Konten ohne Gruppe erreichen über keine
  geprüfte Route (alle mit ID, alle Listen, alle instanzweiten Schreibrouten),
  kein MCP-Werkzeug, keine Partner-App, keinen Import und keinen Dateipfad
  Daten der Gruppe; fremde IDs sind nicht von fehlenden zu unterscheiden
  (Status und Fehlercode). Die Tests dazu stehen unter `app/tests/isolation/`.
  Restrisiko (hingenommen): Die **Antwortzeit** für eine vorhandene fremde ID
  ist bei einigen Routen um etwa 10 ms länger als für eine fehlende (T-01).
  Mit vielen Messungen lässt sich so erkennen, dass eine ID existiert — kein
  Inhalt, kein Besitzer, keine Gruppe. Restrisiko (hingenommen): Die Seiten
  aller Gruppen teilen sich im Browser **einen Ursprung** (`pages_host`); ein
  absichtlich hochgeladenes Skript einer anderen Schule kann auf demselben
  Gerät gespeicherte Eingaben eines Kindes erreichen (B-02, Begründung in §
  „Restrisiko gemeinsamer Browser-Speicher“). Die Stichprobe gegen die
  laufende Test-Instanz über den Reverse-Proxy (17.12.2026) zeigte keine
  Abweichung zum Test. Gemeinsam bleiben bewusst: Datenbank,
  Upload-Verzeichnis, Kürzel-Namensraum, Vorschau-Warteschlange, Seiten-Host
  und die Mail-Grenze der Instanz.

## 10. Betroffenenrechte

Schüler:innen sind über `pages.X` **nicht identifizierbar** (kein Account,
nur gehashte Statistik). Damit greifen DSGVO-Auskunfts- und Löschrechte
für diesen Personenkreis nur eingeschraenkt (keine personenbezogenen
Daten vorhanden).

Ist „Eingaben speichern“ (5.7) eingeschaltet, gilt: Auskunft und Löschung
sind über den Code möglich. Das Kind (bzw. die Erziehungsberechtigten)
nennt der Lehrkraft den Code; die Lehrkraft löscht alle Stände der
Freigabe, der Admin kann einen einzelnen Stand in der Datenbank einsehen
oder löschen. Ohne Code lässt sich ein Stand keiner Person zuordnen.

Lehrkräfte haben:

- Auskunft: über `/profil` einsehbare Stammdaten; auf Anfrage
  vollständiger Audit-Log-Export durch den Admin.
- Löschung: durch Admin im Admin-Panel; greift nach der Papierkorb-Frist
  (Standard 30 Tage) endgültig (siehe 8).
- Berichtigung: über `/profil` (Passwort-Wechsel), über Admin
  (Stammdaten).
- Widerspruch: über Abmeldung beim Admin (Account-Löschung).

Auskunfts- und Löschanfragen werden vom Verantwortlichen aus Abschnitt 1
entgegengenommen.

## 11. Änderungshistorie

| Datum | Änderung |
|---|---|
| 2026-05-17 | Erstellung (Block 8 / Iteration 0.2.x) |
| 2026-10-12 | Automatische Vorschaubilder (5.3, 6) |
| 2026-12-03 | Linksammlung (5.3, 6) |
| 2026-10-13 | Eingaben speichern, Beta (2, 3, 5.7, 6, 8, 10) |
| 2026-11-05 | Datenschutz-Check beim Hochladen (5.3) |
| 2026-11-05 | Ablauf-Erinnerung per Mail (5.1, 5.3, 6) |
| 2026-11-05 | MCP-Endpunkt für KI-Assistenten (6) |
| 2026-11-05 | OAuth für den MCP-Endpunkt: verbundene Apps (5.2a, 6, 8) |
| 2026-11-30 | Skills und Aufräum-Werkzeuge über MCP (6) |
| 2026-11-05 | SCORM-Pakete: Lernstand und Ergebnisse je Lerneinheit (5.7) |
| 2026-11-06 | Sicherungen je Konto: automatische Sicherung, Mail und Download-Link (5.8) |
| 2026-11-06 | Zwei-Faktor-Anmeldung für den Admin-Bereich (5.9, 9) |
| 2026-11-08 | Partner-Apps und Kontenzuordnung (5.2b, 6) |
| 2026-11-27 | Feedback an den Entwickler: Mail mit Anhängen, KI-Auswertung durch den Entwickler (6, 7) |
| 2026-11-27 | IServ je Gruppe: Einrichtung durch den Admin der Gruppe, Mail an Superadmins (6) |
| 2026-12-04 | Hilfe für Lehrkräfte ohne Anmeldung, öffentliche Kontaktadresse (6) |
| 2026-12-08 | „Als PDF speichern“ je Seite: PDF entsteht im Gerät der Schüler:innen, keine Verarbeitung auf dem Server (5.3) |
| 2026-12-17 | Trennung der Gruppen: Isolationstest und Restrisiko Antwortzeit (9) |
| 2026-12-17 | Gemeinsamer Browser-Speicher auch über Gruppen hinweg hingenommen (5, 9) |
| 2026-12-17 | Cookie `csrftoken` auf `pages.X` genannt statt „keine Cookies“ (5, 9) |
| 2026-12-19 | Video-Umwandlung auf dem Server: Aufträge, Löschung der Originale, Mail (5.7, 8) |
| 2026-12-20 | Rotation der Container-Protokolle (8) |
