# API-Scopes (HTMLShare)

Jeder API-Token trägt eine **Liste von Scopes**. Ein Scope hat das Format
`<resource>:<action>` (z. B. `pages:read`) und beschreibt eine konkrete
Berechtigung. Unter **Admin → Berechtigungen** (`/admin/permissions`) wird
festgelegt, welche Rolle (Admin / Lehrkraft) welche Scopes nutzen darf;
Superadmins haben immer alle. Einzelne Konten können abweichen
(Admin → Benutzer → Rechte). Ein Token kann nur Scopes verwenden, die seinem
Konto zustehen ("Bounded by Role").

Rollen, Rechte-Katalog und Zuständigkeiten: `docs/adr/0009-rollen-und-rechte.md`.

## Verfügbare Scopes

| Scope | Was du damit darfst | |
|---|---|---|
| `pages:read` | Eigene Pages auflisten, Meta lesen, Versions-Historie sehen, QR/Cover/Embed-Infos abrufen. | – |
| `pages:write` | Pages anlegen, Eigenschaften ändern, in Papierkorb verschieben, Rollback auf alte Version. | – |
| `pages:upload` | **Nur** Datei-Uploads als neue Version auf bestehende Pages (kein Anlegen, kein Meta-Edit). Ideal für GitHub-Actions-Workflows, die nur den Content aktualisieren. | – |
| `folders:read` | Ordner-Tree und Ordner-Index lesen. | – |
| `folders:write` | Ordner anlegen, umbenennen, verschieben, löschen. | – |
| `tags:read` | Eigene Tags auflisten. | – |
| `tags:write` | Tags anlegen, ändern, löschen. | – |
| `stats:read` | Page-Statistik abrufen (Aufrufzahlen pro Tag). | – |
| `links:read` | Linksammlung lesen: Link-Ordner, Links, Vorschaubilder (`/api/v1/link-folders`, `/api/v1/links`). | – |
| `links:write` | Links und Link-Ordner anlegen, ändern, verschieben, in den Papierkorb legen und endgültig löschen; Vorschaubild neu erzeugen, eigenes Bild hochladen. | – |
| `knowledge:read` | Mein Wissen lesen: Hausregeln, Themen, Vorlagen und ihre Versionen (`/api/v1/knowledge`), Inhaltsverzeichnis und Einträge über MCP (`list_knowledge`, `get_knowledge`). Offene Vorschläge nur als Zahl. Nur wenn Mein Wissen für das Konto an ist (ADR 0015). | – |
| `knowledge:write` | Einträge anlegen und ändern, Vorlage aus einer eigenen Seite (`POST /api/v1/pages/{id}/as-template`), MCP `save_knowledge` und `update_knowledge`. Hausregeln und Texte mit Adressen oder Skripten werden ein Vorschlag. **Bestätigen, Verwerfen, Löschen, Wissensblock einfügen und Export nur in der Browser-Anmeldung.** | – |
| `transfers:read` | Postkorb und gesendete Elemente einsehen. **Nur in der Browser-Anmeldung** — API-Tokens bekommen 403 `SESSION_REQUIRED`. | – |
| `transfers:write` | Elemente an Kolleg:innen senden, annehmen, ablehnen, zurückziehen. **Nur in der Browser-Anmeldung.** | – |

Seit Version 0.8 gibt es dazu **Admin-Scopes** für die Verwaltung per API
(siehe unten).

## Wahl der richtigen Scopes — typische Beispiele

| Anwendung | Empfohlene Scopes |
|---|---|
| **GitHub-Actions, das `index.html` auf eine bestehende Page pusht** | `pages:upload` |
| **Claude Code / KI-Tool, das Pages erzeugt und Versionen pflegt** (auch über MCP, siehe unten) | `pages:read`, `pages:write`, `pages:upload` |
| **Read-only-Dashboard, das nur deinen Bestand spiegelt** | `pages:read`, `folders:read`, `tags:read`, `stats:read` |
| **Backup-Skript für Audit-Log** | `audit:read` (Admin-Scope, siehe unten) |
| **Konten aus einem Schulverwaltungs-Export abgleichen** | `users:admin` (Admin-Scope) |

## Rechte eines Tokens abfragen: `GET /api/v1/me`

`GET /api/v1/me` funktioniert mit jedem gültigen Token, auch ohne passenden
Scope. Bei Bearer-Auth enthält die Antwort zusätzlich zum Profil den Block
`data.token`:

```json
{
  "data": {
    "id": 7, "email": "lehrkraft@schule.example.org", "role": "teacher", "…": "…",
    "token": {
      "id": 12,
      "name": "SchulAssistent",
      "prefix": "Ab3dE9xZ",
      "scopes": ["pages:read", "pages:write"],
      "granted_scopes": ["pages:read", "pages:write", "audit:read"],
      "expires_at": "2027-01-04T10:00:00Z"
    }
  },
  "meta": { "version": "v1", "timestamp": "…" }
}
```

- `scopes`: die **wirksamen** Rechte, sortiert. Dieselbe Rechnung wie bei
  jeder Prüfung (`token.scopes ∩ Rolle`, Wildcard `*` → alle Scopes der
  Rolle). Nimmt der Admin der Rolle einen Scope weg, verschwindet er hier
  sofort.
- `granted_scopes`: die Liste, wie sie am Token gespeichert ist (Legacy:
  `["*"]`).
- `prefix`: die Anzeige-Kennung aus der Token-Liste, nicht das Geheimnis.
  Klartext und Hash gibt die API nie aus.
- Bei Browser-Login ist `token` `null`.

Zwei Einschränkungen gelten unabhängig von `scopes`: `transfers:*` antwortet
auf Tokens immer mit 403 `SESSION_REQUIRED`, und Verwaltung geht per Token nur
mit Admin-Scopes (unten).

Zusätzlich liefert `GET /api/v1/me` bei jeder Anmeldeart `permissions` (alle
wirksamen Rechte des Kontos, auch Funktionen wie `feature.github`) und
`token_limits` (Höchstlaufzeit und Höchstzahl aktiver Tokens der Rolle,
0 = keine Grenze).

## Grenzen je Rolle

Unter **Berechtigungen → API-Tokens** stehen je Rolle eine Höchstlaufzeit
(Tage) und eine Höchstzahl aktiver Tokens je Konto; 0 heißt keine Grenze.
Beim Anlegen gilt: Laufzeit leer oder zu lang → 422 `TOKEN_TTL_TOO_LONG`,
Höchstzahl erreicht → 409 `TOKEN_LIMIT_REACHED`. Bestehende Tokens bleiben
unangetastet. Neuinstallationen starten mit 365 Tagen und 10 Tokens,
bestehende Instanzen seit dem Update mit 0 (wie vorher).

Ohne das Recht „API-Tokens anlegen“ (`tokens.create`) antwortet
`POST /api/v1/api-tokens` mit 403 `PERMISSION_DENIED`.

## Verwaltung per API (Admin-Scopes)

Ist unter **Admin → Einstellungen → API und KI → API-Tokens** „Tokens mit Verwaltungsrechten
erlauben“ an (`admin_api_enabled`, Standard aus; wirkt nur zusammen mit
`api_tokens_enabled`), nehmen die Verwaltungs-Endpunkte auch Tokens an — mit
denselben Prüfungen wie die Oberfläche.

| Scope | Was du damit darfst | Konto braucht | vergebbar an |
|---|---|---|---|
| `users:admin` | Konten anlegen, bearbeiten, sperren, löschen; Rolle Lehrkraft ↔ Admin (`/api/v1/admin/users…`) | Recht „Konten verwalten“ | Admin, Superadmin |
| `permissions:admin` | Matrix, Grenzen, Standardmodus und Rechte je Konto (`/api/v1/permissions/*`, `/api/v1/admin/users/{id}/permissions`) | „Berechtigungen“ (Spalte Lehrkraft), Superadmin auch Spalte Admin | Admin, Superadmin |
| `settings:admin` | Instanz-Einstellungen (`/api/v1/admin/settings`, nur die Instanz-Felder) | „Instanz-Einstellungen“ | Admin, Superadmin |
| `audit:read` | Audit-Log lesen | „Audit-Log lesen“ | Admin, Superadmin |
| `signups:admin` | Einladungscodes | „Einladungscodes verwalten“ | Admin, Superadmin |
| `notices:admin` | Nutzungsbedingungen, Banner, Info-Mail | „Nutzungsbedingungen, Banner, Info-Mail“ | Admin, Superadmin |
| `system:admin` | System-Einstellungen (Hosts, Mail, IServ, Schalter, 2FA), Wartung | „System-Einstellungen“ | nur Superadmin |

Regeln:

- Für die Rolle Admin sind die Admin-Scopes **standardmäßig aus**; ein
  Superadmin gibt sie unter Berechtigungen frei.
- Ein Token mit Admin-Scope entsteht **nur im Browser**, mit **frischem Code**
  aus der Authenticator-App (`mfa_code` im Body, sonst 403 `MFA_REQUIRED` bzw.
  `MFA_ENROLMENT_REQUIRED`) und **mit Ablauf**, höchstens
  `admin_token_max_days` Tage (1–90, Standard 90).
- Die Wildcard `*` alter Tokens umfasst **keine** Admin-Scopes. Bei der
  Umstellung (Migration 0032) wurden `audit:read`, `users:admin` und
  `settings:admin` aus allen bestehenden Tokens gestrichen — sie hatten nie
  gewirkt.
- **Nie per Token:** Superadmins ernennen oder entlassen, Superadmin-Konten
  bearbeiten/sperren/löschen (403 `SESSION_REQUIRED`), Updates starten, Tokens
  anlegen, Inhalte anderer Konten sehen. Ein Token ändert nie Rolle, Sperre
  oder Rechte des **eigenen** Kontos und nie die Matrix-Spalte der eigenen
  Rolle (409 `SELF_FORBIDDEN`).
- Fehler: Schalter aus → 403 `ADMIN_API_DISABLED`; Scope fehlt → 403
  `SCOPE_DENIED` (Audit `token.scope.denied`); Konto-Recht fehlt → 403
  `PERMISSION_DENIED`; ein Einstellungsfeld außerhalb der Zuständigkeit → 403
  `SETTING_FORBIDDEN` (nichts wird gespeichert).
- Jede Änderung per Token steht im Audit-Log mit `"via": "api"` und `token_id`.
- Ausschalten von `admin_api_enabled` macht alle solchen Tokens sofort
  wirkungslos, ohne sie zu löschen.
- MCP und OAuth bieten Admin-Scopes nie an (`invalid_scope`).

## Partner-Apps (z. B. Scormit)

Partner-Apps sind Fremd-Apps, die SCORM-Pakete in die Konten von Lehrkräften
senden (ADR 0008). Sie bekommen **keinen** `sk_`-Token einer Person, sondern
einen eigenen Schlüssel `sk_partner_…`, den ein Superadmin unter
`/admin/partner` anlegt. Schalter: „Partner-Apps erlauben“ (Einstellungen →
API und KI, Standard aus), wirkt nur zusammen mit „API-Tokens erlauben“.

Ein Partner-Schlüssel gilt **nur** unter `/api/v1/partner/*`; auf allen
anderen Routen ist er ungültig (401). Für alles, was eine Person betrifft,
schickt die Partner-App zusätzlich `X-Partner-User: <ref>` — die Kennung
einer Zuordnung, die die Verwaltung bestätigt hat.

| Methode, Pfad | Kopf `X-Partner-User` | Zweck |
|---|---|---|
| `GET /api/v1/partner/whoami` | – | Name, Schlüssel-Präfix, Ablauf, Aktionen, `scorm_enabled` |
| `GET /api/v1/partner/limits` | ✓ | `scorm_enabled`, `scorm_max_upload_mb`, `max_upload_mb`, `quota_mb`, `used_mb`, `free_mb`, wirksame `actions` |
| `POST /api/v1/partner/links` | – | `{email}` → 202 `{ref, status: "pending"}` — immer, auch ohne passendes Konto |
| `GET /api/v1/partner/links/{ref}` | – | `pending` / `confirmed` / `rejected` / `disconnected` |
| `DELETE /api/v1/partner/links/{ref}` | – | Zuordnung von Partner-Seite trennen |
| `POST /api/v1/partner/pages` | ✓ | multipart `file`, `title` → neue, **nicht öffentliche** SCORM-Seite; `{page_id, version, …}` |
| `POST /api/v1/partner/pages/{page_id}/versions` | ✓ | multipart `file`, `note` → neue Version, nur auf Seiten, die dieser Partner angelegt hat |

Wirksame Rechte beim Senden: Aktion der Partner-App (`scorm:create` bzw.
`scorm:update`) ∩ Rechte des Kontos — `tokens.partner` („Partner-Apps dürfen
SCORM-Pakete in dieses Konto senden“), `feature.scorm` und `pages:write`
(neue Seite) bzw. `pages:upload` (neue Version). Die drei Kontorechte lassen
sich unter „Berechtigungen“ je Rolle und je Konto abschalten.

Fehlercodes: `PARTNER_APPS_DISABLED`, `PARTNER_KEY_INVALID`,
`PARTNER_KEY_EXPIRED`, `PARTNER_USER_MISSING`, `PARTNER_LINK_INVALID`,
`PARTNER_LINK_PENDING`, `PARTNER_LINK_DISCONNECTED`, `PARTNER_ACTION_DENIED`,
`PERMISSION_DENIED`, `SCOPE_DENIED`, `RATE_LIMITED` (60 Anfragen/min, davon 10
ändernde, mit `Retry-After`), `EMAIL_INVALID`, `NOT_FOUND`, dazu wie beim
normalen Upload `SCORM_DISABLED`, `SCORM_INVALID`, `SCORM_TOO_LARGE`,
`FILE_TOO_LARGE`, `FILE_EMPTY`, `QUOTA_EXCEEDED`.

Verwaltung (nur im Browser): Partner-Apps anlegen, ändern, Schlüssel erneuern,
widerrufen mit dem Recht `system.partner_apps` (nur Superadmin); Zuordnungen
bestätigen, ablehnen, trennen mit `admin.partner_links` (Admin).

## Videos hochladen und einbetten

Seit 0.29 (Schalter `video_enabled`, Recht `feature.video`) nimmt
`POST /api/v1/pages` auch eine `.mp4` an. Es entsteht eine Seite der Art
`video`; neue Scopes gibt es dafür nicht.

```bash
# 1. Video ablegen, öffentlich, damit es sich einbetten lässt (pages:write)
curl -H "Authorization: Bearer $TOKEN"   -F "file=@erklaerung.mp4" -F "title=Erklärung Bruchrechnen" -F "is_public=true"   https://share.example.org/api/v1/pages
# Antwort: data.kind = "video", data.embed_state = "ok",
#          data.embed_url = "https://pages.example.org/p/abc123"

# 2. In die eigene HTML-Seite einsetzen und diese wie gewohnt hochladen:
#    <video src="https://pages.example.org/p/abc123" controls preload="metadata"
#           style="max-width:100%"></video>
```

- `embed_state` ist `ok`, `private` (keine öffentliche Freigabe) oder
  `password`. Nur bei `ok` ist `embed_url` gesetzt: Ein eingebettetes Video
  lädt der Browser nur aus einer öffentlichen Freigabe ohne Passwort.
- `GET /api/v1/pages?kind=video` listet die eigenen Videos.
- `POST /api/v1/pages/{id}/upload` (`pages:upload`) ersetzt das Video; die
  Adresse bleibt, das alte Video wird gelöscht. Eine Video-Seite nimmt nur
  `.mp4` an, eine andere Seite kein Video (`KIND_MISMATCH`).
- `POST /api/v1/pages/embedded-videos` (`pages:read`) mit
  `{"page_ids": [...], "folder_ids": [...]}` nennt die eigenen Videos, die
  diese Auswahl einbettet und die nicht in der Auswahl sind (`id`, `title`,
  `size_bytes`). Damit lässt sich vor Export oder Senden „Mitsenden?“ fragen.
- Beim Import eines Pakets und beim Annehmen einer Sendung werden
  Einbettungen von Videos aus demselben Paket sofort auf die eigene Kopie
  umgestellt; die Antwort nennt die Zahl in `videos_linked`.
- Fehlercodes: `VIDEO_DISABLED`, `PERMISSION_DENIED`, `VIDEO_TOO_LARGE`,
  `VIDEO_INVALID`, `VIDEO_NO_ROLLBACK`, `KIND_MISMATCH`, `QUOTA_EXCEEDED`.

## YouTube-Videos teilen

Mit „YouTube-Videos teilen“ (`youtube_enabled`, Recht `feature.youtube`, je
Gruppe abschaltbar) wird aus einer YouTube-Adresse eine Seite der Art
`youtube`. Die Abspielseite unter `/p/<slug>` zeigt Titel und Startbild vom
eigenen Server; `youtube-nocookie.com` lädt erst nach dem Klick. Scope
`pages:write`.

```bash
# Titel, Kanal und Startzeit nachsehen (legt nichts an)
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"url":"https://youtu.be/dQw4w9WgXcQ?t=42"}' \
  https://share.example.org/api/v1/youtube/preview

# Seite anlegen, nur 0:42 bis 2:00
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"url":"https://youtu.be/dQw4w9WgXcQ","start":"0:42","end":"2:00","is_public":true}' \
  https://share.example.org/api/v1/youtube
```

| Methode | Pfad | Was |
|---|---|---|
| POST | `/api/v1/youtube/preview` | `url` → `video_id`, `title`, `channel`, `start_s` |
| POST | `/api/v1/youtube` | neue Seite: `url` (Pflicht), `title`, `start`, `end`, `folder_id`, `is_public` |
| PUT | `/api/v1/youtube/{page_id}` | neuer Ausschnitt (`start`, `end`); die Adresse bleibt gleich |
| POST | `/api/v1/youtube/{page_id}/offline` | Offline vorhalten: `preset` (`klein`/`mittel`/`gross`), `rights_basis` (`own`/`permission`/`license`, Pflicht), `confirm: true` (Pflicht), `notify_mail` → 202 mit dem Auftrag |
| DELETE | `/api/v1/youtube/{page_id}/offline` | Offline-Kopie löschen; die Seite verweist wieder auf YouTube |

- Zeiten als Sekunden (`90`), `1:30`, `1:02:03` oder `1m30s`; leer = Anfang bzw. Ende.
- Die Seite hat genau eine Version (`youtube.json`, `poster.webp`);
  `PageOut.youtube` nennt `video_id`, `title`, `channel`, `start_s`, `end_s`, `mode`.
- Hochladen über `/pages/{id}/upload` und Zurückholen älterer Versionen gehen
  nicht (`KIND_MISMATCH`, `VIDEO_NO_ROLLBACK`).
- Fehlercodes: `YOUTUBE_DISABLED`, `PERMISSION_DENIED`, `YOUTUBE_URL_INVALID`,
  `YOUTUBE_TIME_INVALID`, `YOUTUBE_CLIP_INVALID`, `YOUTUBE_NOT_FOUND`,
  `YOUTUBE_UNREACHABLE`, `YOUTUBE_OFFLINE_CLIP`.

**Offline vorhalten** (`youtube_offline_enabled`, Recht
`feature.youtube_offline`, Dienst `ytfetch` mit `YTFETCH_TOKEN`, ADR 0014):
Der Server holt das Video einmal von YouTube und wandelt es um. Nur mit
`confirm: true`, wenn das Konto das Video so nutzen darf (eigenes Video,
Erlaubnis der Rechteinhaber, freie Lizenz); die Bestätigung steht im
Audit-Log. `preview` liefert dann zusätzlich `offline` (`allowed`, `reason`,
`duration_s`, `license`, `heights`, `clip_ok`, `confirm_text`; fehlt, wenn
es für das Konto aus ist). Den Fortschritt zeigt `/api/v1/video-jobs`
(`origin: "youtube"`, erster Schritt `fetching`). Ist die Kopie fertig, sagt
`PageOut.youtube.mode` `offline`; die Adresse `/p/` bleibt gleich.

```bash
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"preset": "mittel", "rights_basis": "license", "confirm": true}' \
  https://share.example.org/api/v1/youtube/42/offline
```

- Fehlercodes: `YOUTUBE_OFFLINE_DISABLED`, `YOUTUBE_OFFLINE_UNAVAILABLE`,
  `YOUTUBE_OFFLINE_NO_CLIP` (Ausschnitt, Transcoder ohne `start_s`),
  `YOUTUBE_CONFIRM_REQUIRED`, `YOUTUBE_ALREADY_OFFLINE`, `YOUTUBE_NOT_OFFLINE`,
  `YOUTUBE_OFFLINE_RUNNING`, `YOUTUBE_TOO_LONG`, `VIDEO_JOB_OPEN`, dazu die
  Codes des Abrufs: `BOT_CHECK`, `VIDEO_PRIVATE`, `AGE_RESTRICTED`,
  `LOGIN_REQUIRED`, `VIDEO_LIVE`, `NO_H264`, `VIDEO_TOO_LARGE`,
  `VIDEO_UNAVAILABLE`, `FETCH_FAILED`.

## Videos umwandeln

Mit „Videos umwandeln lassen“ (`video_convert_enabled`, Recht
`feature.video_convert`, Dienst `transcoder` mit `TRANSCODER_TOKEN`, ADR 0013)
wandelt der Server Videos in H.264-MP4 um. Das geht über Aufträge unter
`/api/v1/video-jobs`; Scopes `pages:write` (anlegen, starten, abbrechen) und
`pages:read` (lesen). Je Konto ist höchstens ein Auftrag offen.

```bash
# Original als Datenstrom hochladen und gleich einreihen (Größe „mittel“)
curl -H "Authorization: Bearer $TOKEN" -T iPad-Aufnahme.mov \
  "https://share.example.org/api/v1/video-jobs/upload?name=iPad-Aufnahme.mov&title=Experiment&is_public=true&start=1"
# Antwort 201: data.id = "<auftrag>", data.status = "queued" (oder "uploaded",
# solange der Dienst prüft)

# Stand abfragen, bis status "done" ist; dann nennt result_page_id die Seite
curl -H "Authorization: Bearer $TOKEN" https://share.example.org/api/v1/video-jobs/<auftrag>
```

| Methode | Pfad | Was |
|---|---|---|
| PUT | `/api/v1/video-jobs/upload` | Original als roher Datenstrom. Query: `name` (Pflicht, `.mov`, `.mp4` oder `.m4v`), `title`, `folder_id` oder `page_id` (neue Version eines Videos), `is_public`, `notify_mail`, `start`, `preset` (`klein`, `mittel`, `gross`) oder `target_mb`. Ohne `start` wartet der Auftrag nach dem Prüfen auf die Wahl der Größe; `suggestions` nennt die drei Stufen und die Grenzen. |
| GET | `/api/v1/video-jobs` | eigene offene Aufträge und die der letzten 7 Tage |
| GET | `/api/v1/video-jobs/{id}` | ein Auftrag mit `status`, `progress`, `eta_s`, `position`, `error`, `result_page_id` |
| POST | `/api/v1/video-jobs/{id}/start` | Größe wählen und einreihen (`preset` oder `target_mb`, optional Titel, Ordner, Mail) |
| POST | `/api/v1/video-jobs/{id}/cancel` | abbrechen; das Original wird gelöscht |
| POST | `/api/v1/video-jobs/{id}/retry` | nach einem Fehler mit anderer Größe neu, solange das Original noch da ist (24 Stunden) |
| POST | `/api/v1/video-jobs/{id}/seen` | Auftrag im Dashboard ausblenden |

- Status: `uploaded` → `probed` (wartet auf die Größe) → `queued` → `running` →
  `done`, `failed` oder `cancelled`.
- Das Original wird nach der Umwandlung gelöscht. Das Ergebnis zählt ins
  Kontingent und darf `video_max_upload_mb` um bis zu 10 % überschreiten.
- `POST /api/v1/pages` und `/pages/{id}/upload` nehmen `.mp4` weiter direkt
  an. Mit `.mov` oder `.m4v` antworten sie bei eingeschalteter Umwandlung 422
  `VIDEO_USE_JOBS`, sonst wie bisher 415 `FILE_TYPE_NOT_ALLOWED`.
- Fehlercodes: `VIDEO_CONVERT_DISABLED`, `VIDEO_CONVERT_UNAVAILABLE`,
  `VIDEO_TYPE`, `VIDEO_NOT_MOV`, `VIDEO_JOB_OPEN`, `VIDEO_INPUT_TOO_LARGE`,
  `VIDEO_TOO_LONG`, `VIDEO_TARGET_TOO_SMALL`, `VIDEO_WORK_FULL`,
  `VIDEO_NO_DISK`, `VIDEO_JOB_STATE`, `QUOTA_EXCEEDED`.

## MCP (KI-Assistenten)

Ist der Admin-Schalter „MCP-Endpunkt für KI-Assistenten erlauben“ an
(`mcp_enabled`, Standard aus; wirkt nur zusammen mit „API-Tokens erlauben“),
arbeiten KI-Assistenten unter `POST /api/v1/mcp` — Claude Code mit einem
API-Token (`Authorization: Bearer sk_…`), claude.ai und ChatGPT über OAuth
(siehe unten). Es gibt **keinen eigenen Scope**:
Jedes Werkzeug prüft den Scope seines REST-Gegenstücks.

| Werkzeug | Scope | Was es tut |
|---|---|---|
| `list_pages` | `pages:read` | Eigene Seiten auflisten (Titel, Version, Link der Hauptfreigabe). |
| `get_html` | `pages:read` | HTML der aktiven Version lesen, gekürzt auf 20 000 Zeichen (bis 200 000). |
| `publish_html` | `pages:write` | Neue Seite aus einer HTML-Datei (bis 2 MB), standardmäßig **nicht öffentlich**. |
| `update_html` | `pages:upload` | HTML einer Einzeldatei-Seite als neue Version ersetzen (nicht bei ZIP-Bündeln). |
| `patch_html` | `pages:upload` | Textstellen ersetzen, neue Version; Assets eines Bündels bleiben. |
| `rollback_page` | `pages:write` | Ältere Version als neue aktive Version zurückholen. |

`list_pages` nennt je Seite `kind` (`html`, `scorm`, `video`) und für Videos
`embed_url` und `embed_state`; der Filter `kind` listet zum Beispiel nur Videos.

Ist „Videos erlauben“ an (`video_enabled`), gibt es zusätzlich:

| Werkzeug | Scope | Was es tut |
|---|---|---|
| `video_upload_link` | `pages:write` | Einmal-Adresse zum Ablegen **eines** Videos (braucht das Recht „Videos“). Eingabe `title`, optional `folder_id`, `is_public` (Vorgabe `false`); bei Umwandlung dazu `preset` oder `target_mb` und `notify_mail`. Ergebnis `upload_url`, `expires_at`, `max_mb`, `converts` und ein `curl`-Beispiel. |
| `video_job_status` | `pages:read` | Nur mit Umwandlung (Recht „Videos umwandeln lassen“): Stand der eigenen Aufträge, ohne Eingabe alle offenen und die der letzten 7 Tage, mit `job` einer. Bei `done` dazu `page_id`, `embed_url`, `embed_state`. `above_original` ist `true`, wenn das Video größer wird als das Original (sehr kleines Original); dazu `original_bytes`, `target_mb`, `result_bytes`. Abbrechen geht nur im Dashboard. |

Ein Video ist eine Binärdatei und passt nicht durch ein Werkzeug. Die Datei
geht deshalb an die Einmal-Adresse `https://<share_host>/vu/<token>`:

- `GET` zeigt eine kleine Seite mit Dateiauswahl, ohne Anmeldung.
- `POST` (multipart, Feld `file`) legt die Video-Seite an. Antwort als JSON
  (`page_id`, `share_url`, `embed_url`, `embed_state`), im Browser eine
  Bestätigungsseite.
- `PUT` nimmt dasselbe als rohen Datenstrom (`curl -T video.mp4 "<adresse>"`,
  optional `?name=`).
- Mit Umwandlung nehmen `POST` und `PUT` auch `.mov` und `.m4v` an, bis zur
  Grenze für Originale. Statt der Seite entsteht ein Auftrag mit der Größe aus
  der Adresse (sonst „mittel“); Antwort 202 mit `job`, `status` und
  `status_url`. `GET /vu/<token>/status` zeigt einen Tag lang den Stand dieses
  einen Auftrags, ohne weitere Kontodaten.
- Der Token gilt 15 Minuten und für einen erfolgreichen Upload. Ein
  gescheiterter Versuch (`VIDEO_INVALID`, `VIDEO_TOO_LARGE`, `QUOTA_EXCEEDED`)
  verbraucht ihn nicht. Unbekannt, abgelaufen und verbraucht ergeben 410
  `UPLOAD_LINK_GONE`.
- Höchstens zehn offene Adressen je Konto (`UPLOAD_LINKS_LIMIT`). Gespeichert
  wird nur der SHA-256 des Tokens; im Audit steht er nie.
- Die Adresse legt nur an. Sie liest nichts und ändert nichts Bestehendes.

Empfohlen: `pages:read`, `pages:write`, `pages:upload`. Wer nur ändern, aber
nichts neu anlegen lassen will, gibt `pages:read` + `pages:upload`.

Mit dem Schalter „Skills und Aufräum-Werkzeuge für KI-Assistenten“
(`mcp_skills_enabled`, Standard aus, ADR 0011) kommen dazu:

| Werkzeug | Scope | Was es tut |
|---|---|---|
| `get_regeln` | keiner | Anleitungen (Skills) von HTMLShare als Text: Liste oder ein Skill. |
| `list_folders` | `folders:read` | Eigene Ordner mit Pfad und Seitenzahl. |
| `create_folder` | `folders:write` | Ordner anlegen (braucht das Recht „Ordner und Tags“). |
| `move_page` | `pages:write` | Seite in einen eigenen Ordner oder nach oben verschieben. |
| `rename_page` | `pages:write` | Titel ändern. |
| `trash_page` | `pages:write` | Seite in den **Papierkorb** legen, nie endgültig. |
| `versions_overview` | `pages:read` | Ältere Versionen zählen (mit und ohne „vorherige behalten“). |
| `purge_old_versions` | `pages:write` | Ältere Versionen **endgültig** löschen; verlangt die Zahl aus `versions_overview`, sonst `COUNT_CHANGED`. |

Für Sortieren und Aufräumen empfohlen: zusätzlich `folders:read` und
`folders:write`.

### Skills

Mit demselben Schalter liefert der Endpunkt eingebaute Anleitungen über die
MCP-Erweiterung `io.modelcontextprotocol/skills` (Stand Beta, nur Revision
2026-07-28): `skills/list`, `skills/get`, `resources/list` und
`resources/read` für `skill://<name>/SKILL.md`. Ein Token genügt, ein Scope
ist nicht nötig; die Texte enthalten keine Daten von Personen. Clients ohne
die Erweiterung lesen sie mit `get_regeln`.

| Skill | Wofür |
|---|---|
| `lernseite-bauen` | Regeln für Seiten, die auf HTMLShare laufen (wie der Kontextprompt) |
| `seite-veroeffentlichen` | Veröffentlichen, gezielt ändern, zurückholen |
| `seite-pruefen` | Bestehende Seite prüfen und Mängel beheben |
| `eingaben-speichern` | Seite für „Eingaben speichern“ umbauen (nur wenn die Funktion an ist) |
| `seite-differenzieren` | Fassungen für verschiedene Lernstände anlegen |
| `seiten-sortieren` | Ordner vorschlagen, anlegen, Seiten einsortieren |
| `versionen-aufraeumen` | Ältere Versionen zählen und löschen |
| `konto-aufraeumen` | Rundgang: Doppelte, Entwürfe, Papierkorb, Sortieren, Versionen |
| `video-einbetten` | Video ablegen und in eine Seite einbetten (nur wenn „Videos erlauben“ an ist) |

Grenzen, die unabhängig vom Scope gelten:

- Nur **eigene** Seiten und Ordner, auch mit dem Token eines Admins; fremde
  melden `NOT_FOUND`. Keine Assets. Endgültig gelöscht werden über MCP nur
  ältere Versionen (`purge_old_versions`); Seiten kommen höchstens in den
  Papierkorb. Ordner löschen, Papierkorb leeren und Freigaben ändern geht nicht.
- Fachfehler (fehlender Scope, `VERSION_CONFLICT`, `PATCH_NOT_FOUND`,
  `QUOTA_EXCEEDED`, …) kommen als Werkzeug-Ergebnis mit `isError: true`;
  ein abgelehnter Scope steht wie bei REST als `token.scope.denied` im Audit-Log.
- 60 Anfragen je Minute und Token, davon höchstens 20 ändernde.
- Jede Änderung ist eine Version mit Quelle `mcp` und lässt sich zurückholen.

Einrichten in Claude Code:

```bash
claude mcp add --transport http htmlshare https://<share-host>/api/v1/mcp \
  --header "Authorization: Bearer sk_…"
```

### Verbinden per OAuth (claude.ai, ChatGPT)

Für Connectors in claude.ai oder ChatGPT braucht es **kein** Token von
Hand: Die Adresse `https://<share-host>/api/v1/mcp` genügt. Der Client
findet über die 401-Antwort (`WWW-Authenticate: Bearer resource_metadata=…`)
die Metadaten, registriert sich selbst und schickt die Lehrkraft zur
Anmeldung und Einwilligung nach HTMLShare.

- **Scopes:** angeboten werden nur `pages:read`, `pages:write`,
  `pages:upload` — mit `mcp_skills_enabled` zusätzlich `folders:read` und
  `folders:write` —, begrenzt durch die Rechte des Kontos. Verbindungen von
  vor dem Einschalten haben die Ordner-Rechte nicht: trennen und neu verbinden. Ohne das Recht
  „KI-Assistent verbinden“ (`tokens.mcp`) endet die Einwilligung mit
  `access_denied`, und `POST /api/v1/mcp` antwortet 403 `PERMISSION_DENIED`. Auf der Einwilligungsseite
  lassen sich einzelne abwählen. Andere Scopes → `invalid_scope`.
- **Zugriffstokens** sind `sk_`-Tokens mit 1 Stunde Laufzeit und gelten
  **nur für `/api/v1/mcp`** (RFC 8707). Auf der übrigen REST-API werden sie
  mit 401 abgewiesen — eine verbundene KI kann also nichts löschen und keine
  Ordner, Tags, Freigaben oder Statistiken sehen. Sie erscheinen nicht in
  der Token-Liste, sondern unter „Verbundene Apps“.
- **Refresh-Tokens** gelten 30 Tage und werden bei jeder Nutzung ersetzt;
  wird ein ersetztes erneut vorgelegt, endet die Verbindung.
- **Trennen** auf `/einstellungen` (oder RFC 7009 über `/oauth/revoke`)
  macht Zugriffs- und Refresh-Token sofort ungültig.

| Endpunkt | Zweck |
|---|---|
| `GET /.well-known/oauth-protected-resource/api/v1/mcp` (auch ohne Pfad) | Protected Resource Metadata (RFC 9728) |
| `GET /.well-known/oauth-authorization-server` | Authorization Server Metadata (RFC 8414) |
| `POST /oauth/register` | Dynamic Client Registration (RFC 7591), 20/Stunde je IP |
| `GET /oauth/authorize` | Anmeldung + Einwilligung (Code mit PKCE S256, Pflicht) |
| `POST /oauth/token` | `authorization_code`, `refresh_token`; 60/Minute je IP |
| `POST /oauth/revoke` | Widerruf (RFC 7009) |
| `GET /api/v1/oauth/connections`, `POST …/{id}/revoke` | Verbundene Apps (nur Browser-Login) |

`/oauth/token`, `/oauth/register` und `/oauth/revoke` sind
Maschinen-Endpunkte ohne Cookie und deshalb vom CSRF-Schutz ausgenommen;
die Einwilligung (`POST /oauth/authorize`) ist CSRF-geschützt. Alle
Adressen in den Metadaten werden aus `share_host` mit `https://` gebaut.
Sind `api_tokens_enabled` und `mcp_enabled` nicht beide an, antworten
alle OAuth-Endpunkte mit 404.

Hintergrund und Protokollstand: `docs/adr/0007-mcp-endpunkt.md`,
Skills und Aufräum-Werkzeuge: `docs/adr/0011-mcp-skills.md`.

## Legacy-Tokens

Tokens, die vor der Standard-2.4-v0.2.0-Migration angelegt wurden, tragen
einen Wildcard-Scope (`*`) und kein Ablaufdatum. Sie funktionieren
weiterhin und bekommen automatisch alle Scopes, die ihrer User-Rolle
laut Matrix zustehen — der Admin kann sie also nicht überschreiten.
Im UI sind sie mit einem gelben **„Legacy"**-Badge markiert; wir
empfehlen, sie bei Gelegenheit durch neue Tokens mit konkreten Scopes
und einem Ablaufdatum zu ersetzen.
