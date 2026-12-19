# HTMLShare — Architektur (Ebene 2)

Stand: 2026-05-16 · Status: **wartet auf Freigabe**

Ebene 1 (Architektur-Entscheidungen) wurde am 2026-05-16 freigegeben — siehe [adr/0001-stack.md](adr/0001-stack.md).

---

## 1. Ziele

HTMLShare ist eine self-hosted Plattform für Lehrkräfte zum Hochladen und Teilen kleiner HTML-Projekte:
- HTML/PDF/Bild-Dateien oder ZIP-Bündel (mit `index.html` im Root) per Drag & Drop hochladen
- Per öffentlichem Link, Custom-Slug oder QR-Code teilen
- Versionen behalten, jederzeit zurückrollen
- Optional GitHub-Repo verknüpfen (Push-Webhook + manueller Pull)
- API-first: GitHub Actions oder andere Tools können direkt deployen (`sk_…`-Bearer)

Schüler:innen brauchen **keinen Account** — sie öffnen nur Page-Links.

---

## 2. Stack (Entscheidungen Ebene 1)

| Bereich | Wahl | Begründung |
|---|---|---|
| API-Framework | FastAPI (Python 3.12) | — |
| DB | PostgreSQL 16 | — |
| ORM | SQLAlchemy 2.x | — |
| Migrationen | Alembic, naming convention | — |
| Auth | Eigene Cookie-Session + `sk_`-Bearer | — |
| Passwort-Hashing | Argon2id (`argon2-cffi`) | — |
| Templates | Jinja2 SSR | — |
| UI | Bootstrap 5.3 + Bootstrap Icons | — |
| Theme | zentrale `homelab.css` + Branding-Override | — |
| Interaktion | htmx + Alpine.js, kein SPA-Framework | — |
| Tabellen | DataTables (Bootstrap 5 Theme) | — |
| Charts | Chart.js (für Page-Stats) | — |
| Mail | fastapi-mail | — |
| HTTP-Client | httpx (für GitHub-API) | — |
| Crypto | `cryptography` (AES-GCM für GitHub-Token, `hmac` stdlib für Webhook) | — |
| Rate-Limit | `services/throttle.py` (Anmeldung, Freigaben, Eingaben, einstellbar), slowapi für OAuth, Backup-Link und Updates | — |
| QR | `qrcode[pil]` | — |
| Tests | pytest + httpx.AsyncClient | — |
| Containerisierung | Docker + docker-compose (5 Services: app, db, db-backup, renderer, transcoder) | — |
| Vorschaubilder | Playwright + Chromium im Container `renderer`; Pillow, pypdfium2 in der App | ADR 0004 |
| Reverse Proxy | externer Reverse Proxy (z. B. Nginx Proxy Manager auf separater VM) oder der eingebaute Caddy, siehe `docs/selfhosting/02-tls-und-proxy.md` | Betreiber |

**Optionale Standards aktiviert:** 11 Mail (Pflicht durch Invite-Flow), 13 PWA + iOS-Touch. Matrix nicht aktiviert.

---

## 3. Subdomain-Split (R4 / Cookie-Isolation)

Zwei NPM-Vhosts, eine App-Instanz, Dispatch via Host-Header.

| Subdomain | Default | Zweck | Cookies? |
|---|---|---|---|
| `share.example.org` | konfigurierbar im Wizard | App-UI, `/api/v1/*`, `/admin/*`, `/setup`, `/webhooks/github` | ja |
| `pages.example.org` | konfigurierbar im Wizard | nur `/p/{slug}` und Asset-Subpfade | nein (Page-Unlock-Cookies sind pages-domain-spezifisch und seitenscoped) |

**Dispatch-Middleware** in `app/middleware.py`:
- Wenn `request.url.hostname == settings.pages_host` → nur `/p/*` und `/healthz` durchlassen, sonst 404
- Wenn auf `share_host` und Pfad `/p/{slug}`: für `is_public=false` direkt servern (mit Session-Cookie-Check), sonst 301-Redirect zu `https://{pages_host}/p/{slug}`

**Private-Page-Logik:**

| Konfiguration | Auslieferung auf | Wer darf sehen |
|---|---|---|
| `is_public=true`, ohne Passwort | `pages.X` | jede:r |
| `is_public=true`, mit Passwort | `pages.X` | jede:r mit Passwort (Unlock-Cookie auf pages.X, seitenscoped) |
| `is_public=false` | `share.X` | nur eingeloggter Owner (Session-Cookie auf share.X) |
| `is_public=false`, mit Passwort | `share.X` | nur Owner + Passwort (zweistufig) |

**Trailing-Slash für ZIP-Bündel:**

Bündel referenzieren ihre Assets relativ (`<link href="assets/style.css">`).
Der Browser löst das gegen die Basis-URL des Dokuments auf — bei `/p/{slug}`
ist das `/p/`, nicht der Slug. Deshalb antwortet die Auslieferung für Bündel
mit `301` auf `/p/{slug}/`; erst dort zeigen relative Pfade auf den eigenen
Slug. Die Regel gilt für alle vier Auslieferungswege (public auf `pages.X`,
privat auf `share.X`, Owner-Vorschau `/preview/p/{id}`, Ordner-Index) und
greift **nur** für Bündel — `storage.is_bundle()` prüft, ob die aktive
Version mehr als die `entry_file` enthält. Einzeldatei-Uploads bleiben ohne
Redirect. Beim `share.X` → `pages.X`-Redirect wird der Schrägstrich gleich
mitgegeben, damit kein zweiter Hop entsteht.

Die drei Schalter (`is_public`, `password`, `expires_at`) sind orthogonal. Lehrkraft entscheidet pro Page.

---

## 4. Datenmodell

Vollständige SQL-Schemas in [diesem Dokument unten](#41-pflicht-tabellen-aus-std-6--14). Übersicht:

| Tabelle | Std | Zweck |
|---|---|---|
| `users` | 14 | superadmin/admin/teacher mit Soft-Delete (Rechte: `role_scopes`, `user_permissions`) |
| `user_tokens` | 14 | invite + password_reset (SHA-256-Hash) |
| `api_tokens` | 2.4 | M2M-Tokens mit Scope und revoked_at |
| `sessions` | App | Cookie-Session-Storage |
| `app_settings` | App | Wizard-Werte, SMTP, TTLs, Branding |
| `audit_log` | 6.4 | sicherheitsrelevante Events |
| `folders` | App | Ordnerbaum pro User |
| `pages` | App | Page-Metadaten |
| `page_versions` | App | Versionshistorie |
| `tags` | App | User-skalierte Tags |
| `page_tags` | App | n:m |
| `github_links` | App | GitHub-Konfiguration mit AES-GCM-Token |
| `access_log` | App | für Page-Stats |
| `share_responses` | App | gespeicherte Eingaben der Schüler:innen je Freigabe und Code (ADR 0005) |

### 4.1 Pflicht-Tabellen

```sql
-- naming convention
-- ix_<col>, uq_<table>_<col>, fk_<table>_<col>_<ref>, pk_<table>, ck_<table>_<name>

-- users
CREATE TABLE users (
    id              BIGSERIAL PRIMARY KEY,
    username        TEXT NOT NULL,
    email           TEXT NOT NULL,
    password_hash   TEXT NULL,                              -- NULL = pending invite
    role            TEXT NOT NULL DEFAULT 'teacher'
                    CHECK (role IN ('superadmin','admin','teacher')),
    is_active       BOOLEAN NOT NULL DEFAULT TRUE,
    must_change_pw  BOOLEAN NOT NULL DEFAULT FALSE,
    storage_mb      INT NULL,  -- NULL = Vorgabe default_storage_mb (Migration 0030)
    theme_pref      TEXT NULL CHECK (theme_pref IN ('light','dark')),
    ui_mode         VARCHAR(10) NOT NULL DEFAULT 'expert' CHECK (ui_mode IN ('standard','expert')),  -- Migration 0035
    invited_by      BIGINT NULL REFERENCES users(id) ON DELETE SET NULL,
    deleted_at      TIMESTAMPTZ NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_users_username_active ON users(username)        WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX uq_users_email_active    ON users(lower(email))     WHERE deleted_at IS NULL;

-- user_tokens (invite + password reset)
CREATE TABLE user_tokens (
    id           BIGSERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash   TEXT NOT NULL UNIQUE,                       -- SHA-256-Hex
    kind         TEXT NOT NULL CHECK (kind IN ('invite','password_reset')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at   TIMESTAMPTZ NOT NULL,
    used_at      TIMESTAMPTZ NULL,
    created_by   BIGINT NULL REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX ix_user_tokens_user_kind ON user_tokens(user_id, kind) WHERE used_at IS NULL;

-- api_tokens (M2M)
CREATE TABLE api_tokens (
    id           BIGSERIAL PRIMARY KEY,
    user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name         TEXT NOT NULL CHECK (length(name) > 0),
    token_hash   TEXT NOT NULL UNIQUE,                       -- SHA-256-Hex
    prefix       TEXT NOT NULL,
    scope        TEXT NOT NULL DEFAULT 'full'
                 CHECK (scope IN ('full','read','upload')),
    expires_at   TIMESTAMPTZ NULL,
    last_used_at TIMESTAMPTZ NULL,
    revoked_at   TIMESTAMPTZ NULL,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_api_tokens_user ON api_tokens(user_id) WHERE revoked_at IS NULL;

-- sessions (DB-backed; alternativ Starlette SignedCookieSession — Entscheidung in Ebene 3)
CREATE TABLE sessions (
    token        TEXT PRIMARY KEY,                           -- 48-Byte urlsafe random
    user_id      BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at   TIMESTAMPTZ NOT NULL,
    ip_hash      TEXT NULL,
    user_agent   TEXT NULL
);
CREATE INDEX ix_sessions_user ON sessions(user_id);

-- app_settings (Setup-Wizard, Token-TTLs, SMTP, Branding)
CREATE TABLE app_settings (
    key          TEXT PRIMARY KEY,
    value        JSONB NOT NULL,
    updated_at   TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_by   BIGINT NULL REFERENCES users(id)
);

-- audit_log
CREATE TABLE audit_log (
    id              BIGSERIAL PRIMARY KEY,
    occurred_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor_user_id   BIGINT NULL REFERENCES users(id) ON DELETE SET NULL,
    action          TEXT NOT NULL,
    target_type     TEXT NULL,
    target_id       BIGINT NULL,
    payload         JSONB NULL,
    ip              TEXT NULL,
    user_agent      TEXT NULL
);
CREATE INDEX ix_audit_actor_time  ON audit_log(actor_user_id, occurred_at DESC);
CREATE INDEX ix_audit_action_time ON audit_log(action, occurred_at DESC);
```

### 4.2 App-Tabellen

```sql
-- folders
CREATE TABLE folders (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    parent_id   BIGINT NULL REFERENCES folders(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    deleted_at  TIMESTAMPTZ NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX ix_folders_user_parent ON folders(user_id, parent_id) WHERE deleted_at IS NULL;

-- pages
CREATE TABLE pages (
    id             BIGSERIAL PRIMARY KEY,
    user_id        BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    folder_id      BIGINT NULL REFERENCES folders(id) ON DELETE SET NULL,
    uuid           UUID NOT NULL DEFAULT gen_random_uuid(),  -- intern
    slug           TEXT NOT NULL,
    custom_slug    TEXT NULL,
    title          TEXT NOT NULL,
    active_version INT NOT NULL DEFAULT 1,
    entry_file     TEXT NOT NULL DEFAULT 'index.html',
    is_public      BOOLEAN NOT NULL DEFAULT TRUE,
    password_hash  TEXT NULL,
    expires_at     TIMESTAMPTZ NULL,
    downloads      INT NOT NULL DEFAULT 0,
    storage_bytes  BIGINT NOT NULL DEFAULT 0,
    deleted_at     TIMESTAMPTZ NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_pages_slug         ON pages(slug)        WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX uq_pages_custom_slug  ON pages(custom_slug) WHERE custom_slug IS NOT NULL AND deleted_at IS NULL;
CREATE INDEX ix_pages_user_folder         ON pages(user_id, folder_id) WHERE deleted_at IS NULL;

-- page_versions
CREATE TABLE page_versions (
    id           BIGSERIAL PRIMARY KEY,
    page_id      BIGINT NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    version      INT NOT NULL,
    entry_file   TEXT NOT NULL,
    size_bytes   BIGINT NOT NULL,
    note         TEXT NULL,
    source       TEXT NULL CHECK (source IN ('upload','rollback','github')),
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_page_versions_page_ver ON page_versions(page_id, version);

-- tags
CREATE TABLE tags (
    id          BIGSERIAL PRIMARY KEY,
    user_id     BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    color       TEXT NOT NULL DEFAULT '#0d6efd' CHECK (color ~ '^#[0-9a-fA-F]{6}$'),
    deleted_at  TIMESTAMPTZ NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE UNIQUE INDEX uq_tags_user_name ON tags(user_id, lower(name)) WHERE deleted_at IS NULL;

-- page_tags
CREATE TABLE page_tags (
    page_id BIGINT NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    tag_id  BIGINT NOT NULL REFERENCES tags(id)  ON DELETE CASCADE,
    PRIMARY KEY (page_id, tag_id)
);

-- github_links
CREATE TABLE github_links (
    id              BIGSERIAL PRIMARY KEY,
    page_id         BIGINT NOT NULL UNIQUE REFERENCES pages(id) ON DELETE CASCADE,
    repo            TEXT NOT NULL,
    branch          TEXT NOT NULL DEFAULT 'main',
    file_path       TEXT NOT NULL DEFAULT 'index.html',
    gh_token_enc    TEXT NULL,                              -- AES-GCM
    webhook_secret  TEXT NOT NULL,
    auto_sync       BOOLEAN NOT NULL DEFAULT FALSE,
    last_synced_at  TIMESTAMPTZ NULL,
    last_event_id   TEXT NULL,                              -- X-GitHub-Delivery, Idempotenz
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- access_log
CREATE TABLE access_log (
    id           BIGSERIAL PRIMARY KEY,
    page_id      BIGINT NOT NULL REFERENCES pages(id) ON DELETE CASCADE,
    accessed_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    ip_hash      TEXT NULL
);
CREATE INDEX ix_access_page_time ON access_log(page_id, accessed_at DESC);
```

---

## 5. API-Endpunkte

Alle unter `/api/v1/...`. Auth: Cookie ODER `Authorization: Bearer sk_…`. HTML-Routen Cookie-only.

### 5.1 Setup-Wizard (offen bis `setup_complete=true`)

| Methode | Pfad | Body | Effekt |
|---|---|---|---|
| GET  | `/setup` | — | Wizard-HTML mit aktuellem Schritt |
| POST | `/api/v1/setup/welcome` | `{}` | Step 1 abgeschlossen |
| POST | `/api/v1/setup/admin` | `{username, email, password}` | Erst-Admin anlegen (Step 2) |
| POST | `/api/v1/setup/mail` | `{host, port, user, password, from_addr, starttls, test_to}` | SMTP konfigurieren + Test-Mail |
| POST | `/api/v1/setup/mail/skip` | `{}` | SMTP übersprungen |
| POST | `/api/v1/setup/branding` | `{share_host, pages_host, app_name, theme_color}` | Step 5 |
| POST | `/api/v1/setup/finish` | `{}` | `setup_complete=true` |

### 5.2 Auth

| Methode | Pfad | Body | Effekt |
|---|---|---|---|
| POST | `/api/v1/auth/login` | `{username, password}` | Session-Cookie |
| POST | `/api/v1/auth/logout` | — | Cookie löschen + Session-Row löschen |
| POST | `/api/v1/auth/password-change` | `{current_password, new_password}` | Argon2-Update, `must_change_pw=false` |
| GET  | `/auth/invite/{token}` | — | Passwort-Setzen-Form |
| POST | `/auth/invite/{token}` | Form: `{password}` | Account aktivieren, Auto-Login |
| GET  | `/auth/reset/{token}` | — | Reset-Form |
| POST | `/auth/reset/{token}` | Form: `{password}` | Passwort setzen, Redirect zu /login (kein Auto-Login) |
| GET  | `/auth/iserv/start?flow=` | — | Rundgang zu IServ starten (`login` oder `link`), PKCE im Flow-Cookie |
| GET  | `/auth/iserv/callback` | — | Rückkehr: anmelden, verknüpfen oder Konto anlegen (ADR 0003) |
| GET  | `/auth/iserv/verknuepfen` | — | Bestätigungsseite bei E-Mail-Treffer |
| POST | `/api/v1/auth/iserv/link-confirm` | `{password}` | Verknüpfung bestätigen + anmelden |

### 5.3 Profil

| | | | |
|---|---|---|---|
| GET  | `/api/v1/me` | — | User-Stammdaten; bei Bearer-Auth zusätzlich `token` mit wirksamen Scopes (siehe `docs/api-scopes.md`) |
| POST | `/api/v1/me/theme` | Form `pref=dark` | Theme-Persistenz |
| POST | `/api/v1/me/ui-mode` | `{mode: 'standard'|'expert'}` | Standard- oder Expertenmodus am Konto (nur Browser, Audit `user.ui_mode_changed`); `GET /api/v1/me` liefert dazu `ui_mode` und `ui_visible` |
| POST | `/api/v1/me/iserv/unlink` | — | IServ-Verknüpfung lösen (gesperrt ohne Passwort) |

### 5.4 Pages

| | | | |
|---|---|---|---|
| GET    | `/api/v1/pages` | Query: `folder_id`, `tag_id`, `search`, `limit`, `offset`, `sort` | Liste |
| POST   | `/api/v1/pages` | multipart: `file, title, folder_id?, custom_slug?, is_public, password?, expires_at?` | Neue Page (Version 1) |
| GET    | `/api/v1/pages/{slug}` | — | Metadaten |
| PUT    | `/api/v1/pages/{slug}` | JSON | Update |
| DELETE | `/api/v1/pages/{slug}` | — | Soft-Delete |
| POST   | `/api/v1/pages/{slug}/upload` | multipart: `file, note?` | Neue Version |
| GET    | `/api/v1/pages/{slug}/versions` | — | Versionsliste |
| POST   | `/api/v1/pages/{slug}/rollback` | `{version}` | Active-Version setzen |
| GET    | `/api/v1/pages/{slug}/qr` | — | PNG QR-Code |
| GET    | `/api/v1/pages/{slug}/embed` | — | iframe-Snippet |
| GET    | `/api/v1/pages/{slug}/stats` | Query: `days` | Zeitreihe |
| PUT    | `/api/v1/pages/{slug}/tags` | `{tag_ids:[...]}` | Tags setzen |
| GET    | `/api/v1/pages/{id}/preview` | — | Automatisches Vorschaubild (WebP), nur Besitzer:in |
| GET    | `/api/v1/pages/preview-status` | Query: `ids` (max. 100) | Zustand der Vorschaubilder |

Vorschaubilder: `pages.preview_state` (`pending`/`ready`/`failed`),
`preview_version`, `preview_attempts`, `preview_updated_at` (Migration 0017);
Datei `uploads/<uuid>/_preview.webp`. Ablauf und Abschottung des Renderers:
[ADR 0004](adr/0004-vorschau-renderer.md).

### 5.4a Eingaben speichern (Beta)

Je Freigabe einschaltbar (`page_shares.responses_mode`: `off` / `resume` /
`collect`), im System standardmäßig aus (`responses_enabled`). Die App setzt
beim Ausliefern ein Skript in den `<head>`; es spricht eine anonyme
Schnittstelle auf `pages.X` an. Berechtigung: der Code im Kopf `X-HS-Code`.
Begründung und Grenzen: [ADR 0005](adr/0005-ergebnisse-speichern.md).

| | | | |
|---|---|---|---|
| POST | `/p/{slug}/_hs/join` | `{}` | Code anlegen → `{code}` |
| GET  | `/p/{slug}/_hs/state` | — | Stand lesen |
| PUT  | `/p/{slug}/_hs/state` | `{state}` | Stand schreiben (max. `responses_max_kb`) |
| POST | `/p/{slug}/_hs/submit` | `{score?, max?}` | „abgegeben“ melden |
| GET | `/api/v1/page-shares/{id}/responses` | — | Liste der Stände ohne Inhalt (nur Stufe `collect`) |
| GET | `/api/v1/page-shares/{id}/responses/{rid}` | — | ein Stand mit Inhalt |
| GET | `/api/v1/page-shares/{id}/responses/export` | Query: `format=csv\|json` | Export |
| POST | `/api/v1/page-shares/{id}/responses/{rid}/view` | — | signierter Link `pages.X/rv/{token}/` (1 h, nur lesend) |
| DELETE | `/api/v1/page-shares/{id}/responses/{rid}` | — | einen Stand löschen |
| DELETE | `/api/v1/page-shares/{id}/responses` | — | alle Stände löschen |

Die `/api/v1/…/responses`-Routen gelten nur für die Besitzerin der Freigabe und
nur mit Browser-Anmeldung (Admins 404, API-Tokens 403 `SESSION_REQUIRED`).

`PageShareOut` nennt `responses_mode` und `responses_count`;
`PageShareCreate/Update` nehmen `responses_mode` an. Migration 0018.

### 5.4b SCORM-Pakete

Schalter `scorm_enabled`
(Standard aus), Grenze `scorm_max_upload_mb` (50). `pages.kind` = `html` |
`scorm`; je Version das ausgewertete Manifest in `page_versions.scorm`
(`services/scorm.py`, `defusedxml`). Upload: `POST /api/v1/pages` mit
`kind=auto` (Dropzone erkennt `imsmanifest.xml`) oder `kind=scorm` (Knopf).
`/p/{slug}/` liefert bei SCORM-Seiten die Abspielseite
(`templates/pages/scorm_player.html`, `static/js/scorm-player.js`,
scorm-again 3.5.0): Inhaltsverzeichnis, eine API-Instanz je Lerneinheit.

| | | | |
|---|---|---|---|
| GET | `/p/{slug}/_hs/scorm` | — | Status je Einheit (Code im Kopf) |
| GET | `/p/{slug}/_hs/scorm/{sco}` | — | `cmi` einer Einheit; `reset: true` nach neuer Version |
| PUT | `/p/{slug}/_hs/scorm/{sco}` | `{cmi}` | `cmi` speichern (max. 256 KB) → `scorm_attempts` |
| GET | `/api/v1/page-shares/{id}/responses/export` | `part=units\|interactions` | SCORM-CSV je Einheit bzw. je Antwort |

Liste und Detail der Ergebnisse tragen bei SCORM `scorm` (Fortschritt) bzw.
`scorm_units` (je Einheit mit Antworten). Migration 0025; „Speicher je
Konto“ folgt als 0030.

### 5.4b2 Videos als eigene Seiten

Schalter
`video_enabled` (Standard aus), Grenze `video_max_upload_mb` (20, höchstens
50), Recht `feature.video`. `pages.kind` = `html` | `scorm` | `video`
(Migration 0047). Eine Video-Seite hält genau eine `video.mp4`
(`services/video.py`, Prüfung des `ftyp`-Kopfs); ein neuer Upload ersetzt die
alte Datei. `PageOut` liefert `embed_url` und `embed_state`; eingebettet wird
nur aus einer öffentlichen Freigabe ohne Passwort. Freigabe-Adressen `/p/`
bleiben unverändert.

| | | | |
|---|---|---|---|
| POST | `/api/v1/pages/embedded-videos` | `{page_ids}` | eigene Videos, die die Auswahl einbettet („Mitsenden?“ in Postkorb und Export) |
| GET/POST/PUT | `/vu/{token}` | Datei | Einmal-Adresse zum Ablegen eines Videos (15 Minuten, einmal gültig; Tabelle `video_upload_links`, Migration 0048). Mit Umwandlung auch `.mov`/`.m4v` als Auftrag (Migration 0054) |
| GET | `/vu/{token}/status` | – | Stand des Auftrags, den die Adresse angelegt hat (ein Tag) |
| PUT/GET/POST | `/api/v1/video-jobs…` | Datenstrom, JSON | Aufträge der Video-Umwandlung, siehe `docs/api-scopes.md` und ADR 0013 |

MCP: Werkzeuge `video_upload_link` (Scope `pages:write`) und, mit Umwandlung,
`video_job_status` (Scope `pages:read`), `list_pages` mit
`kind`, `embed_url`, `embed_state`; Skill `video-einbetten`. Beim Annehmen
und Importieren biegt `services/relink.py` die Einbettung auf die Kopie um.

### 5.4b3 „Als PDF speichern“

Je **Seite**
einschaltbar (`pages.pdf_enabled`, Migration 0050, Vorgabe aus), kein
Systemschalter. Die App setzt beim Ausliefern `static/js/htmlshare-print.js`
in jede HTML-Datei der Freigabe (`services/page_pdf.py`), unabhängig von
`responses_mode`; nicht bei SCORM- und Video-Seiten und nicht im
Vorschau-Renderer.

Keine Schnittstelle, keine Datenbank: Die PDF entsteht im Browser des Kindes
aus dem angezeigten Zustand (SnapDOM → A4-Teilbilder → jsPDF), danach teilen
oder herunterladen. Die Seite kann ihre Druckfassung über `[data-hs-print]`
oder `window.HTMLSharePrint()` liefern; reines `@media print` wirkt nicht.
`PageOut`/`PageUpdate` nennen `pdf_enabled`, das MCP-Werkzeug `publish_html`
kennt `pdf_button`, Pakete tragen `pdf` am Seiten-Eintrag.

### 5.4c Partner-Apps (ADR 0008)

Fremd-Apps (z. B. Scormit) senden SCORM-Pakete über `/api/v1/partner/*` mit
`Authorization: Bearer sk_partner_…` und `X-Partner-User: <ref>` in bestätigte
Konten. Eigene Tabellen `partner_apps`, `partner_links`, Spalte
`pages.partner_app_id`, Versionsquelle `partner` (Migration 0033). Ein
Partner-Schlüssel ist außerhalb dieses Routers nie ein Benutzer
(`deps._from_bearer` → `None`). Verwaltung `/admin/partner`
(`system.partner_apps`, `admin.partner_links`), Lehrkraft-Sicht
`/api/v1/me/partner-links`. Details: `docs/api-scopes.md`, Plan

### 5.4d Links reparieren (Paket-Links)

Pakete
tragen `source: {pages_host, share_host}` und je Seite `origin: {slugs}`
(`packages._attach_origin`). Paket-Import und Postkorb speichern das an der
neuen Seite (`pages.origin_slugs`, `pages.origin_hosts`, Migration 0034;
geprüft in `services/relink.clean_*`) und schreiben nichts um.
`services/relink.py` zählt die Links aller eigenen Seiten mit Herkunft
(`pages.relink_pending`) — nach Import, Reparatur, jeder neuen Version
(`storage._refresh_relink`), Löschen/Wiederherstellen und Freigabe-Änderungen.
Sicherungen, MCP- und Partner-Seiten haben keine Herkunft; SCORM-Seiten sind
nur Ziel.

| | | | |
|---|---|---|---|
| POST | `/api/v1/pages/relink` | `{page_ids}` oder `{folder_id}` | neue Version (`source='relink'`) je Seite mit reparierbaren Links → `RelinkResult` |

Nur Browser (403 `SESSION_REQUIRED`), Scope `pages:write`, Funktionsrecht
`feature.transfers` oder `feature.export_import`. `ImportSummary.links`
(`LinkReport`) ist `null`, wenn das Paket keine Herkunft hatte.

### 5.5 Folders / Tags

| | | | |
|---|---|---|---|
| GET    | `/api/v1/folders` | — | Tree |
| POST   | `/api/v1/folders` | `{name, parent_id?}` | Neu |
| PUT    | `/api/v1/folders/{id}` | `{name?, parent_id?}` | Update |
| DELETE | `/api/v1/folders/{id}?move_pages_to_root=true` | — | Soft-Delete |
| GET    | `/api/v1/tags` | — | Liste |
| POST   | `/api/v1/tags` | `{name, color}` | Neu |
| DELETE | `/api/v1/tags/{id}` | — | Soft-Delete |

### 5.6 API-Tokens

| | | | |
|---|---|---|---|
| GET  | `/api/v1/api-tokens` | — | Liste (kein Klartext) |
| POST | `/api/v1/api-tokens` | `{name, scope, expires_at?}` | Klartext einmalig |
| POST | `/api/v1/api-tokens/{id}/revoke` | — | `revoked_at=now()` |

### 5.7 GitHub

| | | | |
|---|---|---|---|
| GET    | `/api/v1/pages/{slug}/github` | — | aktuelle Konfig (ohne Token) |
| POST   | `/api/v1/pages/{slug}/github` | `{repo, branch, file_path, gh_token?, auto_sync}` | Konfig + Webhook-URL |
| DELETE | `/api/v1/pages/{slug}/github` | — | Verknüpfung lösen |
| POST   | `/api/v1/pages/{slug}/github/sync` | — | Pull → neue Version |
| POST   | `/webhooks/github?token={webhook_secret}` | GitHub-Payload | HMAC-Verify + Pull |

### 5.8 Admin

| | | | |
|---|---|---|---|
| GET    | `/api/v1/admin/users` | Filter | Liste (System-User `_` ausgeblendet) |
| POST   | `/api/v1/admin/users` | `{username, email, role, mode:'invite'|'initial', initial_password?}` | Anlegen |
| PUT    | `/api/v1/admin/users/{id}` | partial | Update |
| POST   | `/api/v1/admin/users/{id}/reset` | — | Reset-Token erzeugen + Mail oder Fallback-Link |
| POST   | `/api/v1/admin/users/{id}/invite/resend` | — | Invite erneut |
| DELETE | `/api/v1/admin/users/{id}` | — | Soft-Delete |
| GET    | `/api/v1/admin/users/{id}/audit` | — | letzte Events |
| GET    | `/api/v1/admin/audit-log` | Filter | global |
| GET    | `/api/v1/admin/stats` | — | Kennzahlen |
| GET    | `/api/v1/admin/pages` | — | Alle Pages aller User |
| GET    | `/api/v1/admin/settings` | — | Wizard-Werte + TTLs |
| PUT    | `/api/v1/admin/settings` | partial JSON | nachträglich änderbar |

### 5.9 Browser-Routen

| Pfad | Host | Auth |
|---|---|---|
| `/` (Login) | share.X | offen |
| `/setup` (Wizard) | share.X | offen solange nicht `setup_complete` |
| `/dashboard` | share.X | Cookie |
| `/profil` | share.X | Cookie |
| `/einstellungen` (Token, ggf. Mail/Branding) | share.X | Cookie |
| `/admin/...` | share.X | Cookie + role=admin |
| `/p/{slug}`, `/p/{slug}/{subpath}`, `/p/{slug}/unlock` | pages.X (public/password) ODER share.X (private) | s. Tabelle 3 |
| `/p/{slug}/_hs/…` | pages.X | Code im Kopf `X-HS-Code` (5.4a) |
| `/rv/{token}/…` | pages.X | signierter Link, Ansicht eines Stands (5.4a) |
| `/ergebnisse/{share_id}` | share.X | Cookie, nur Besitzerin |

### 5.10 Response-Envelope

Erfolg:
```json
{ "data": { ... }, "meta": { "version": "v1", "timestamp": "2026-05-16T12:34:56Z" } }
```

Fehler:
```json
{ "error": { "code": "PAGE_NOT_FOUND", "message": "Diese Seite existiert nicht.", "field": null } }
```

---

## 6. Docker-Struktur

Siehe `docker-compose.yml` im Repo-Root (wird in Ebene 3 erstellt). Skelett:

- `app`: FastAPI + Uvicorn, Port 8000 → Docker-Host, depends_on db
- `db`: postgres:16-alpine, internes Volume `db-data`
- `db-backup`: postgres:16-alpine, täglicher `pg_dump.gz` auf `db-backups`, 30 Tage Retention
- `renderer`: Playwright/Chromium für die Vorschaubilder. Eigenes Netz `render`
  (nur mit `app`), Uploads nur lesend, kein Port nach außen, keine
  App-Geheimnisse — siehe [ADR 0004](adr/0004-vorschau-renderer.md)
- `transcoder`: selbst gebautes ffmpeg für die Video-Umwandlung. Eigenes Netz
  `transcode` mit `internal: true` (nur mit `app`), Volumes `video-in` (lesend)
  und `video-out`, kein Upload-Volume, keine App-Geheimnisse, CPU- und
  Speichergrenze — siehe [ADR 0013](adr/0013-video-umwandlung.md)

**Container-Start (Entrypoint):**
1. `alembic upgrade head`
2. `uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips ${TRUSTED_PROXIES}`

**Pflicht-Files:** docker-compose.yml, Dockerfile, .env.example, .gitignore, README.md, CHANGELOG.md.

---

## 7. NPM-Konfiguration (separate VM)

Zwei Vhosts auf dieselbe Upstream `http://<docker-host-ip>:8000`:

| Vhost | Custom Nginx Configuration |
|---|---|
| share.example.org | `proxy_set_header Host $http_host; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for; proxy_set_header X-Forwarded-Proto $scheme; client_max_body_size 25m;` |
| pages.example.org | dasselbe |

**TRUSTED_PROXIES**-ENV in `.env` muss die IP der NPM-VM enthalten, sonst werden `X-Forwarded-*`-Header ignoriert.

---

## 8. Backup-Strategie

| Datentyp | Wo | Backup | Restore |
|---|---|---|---|
| DB | Volume `db-data` | `db-backup`-Container, tägl. `pg_dump.gz`, 30-Tage-Retention | `gunzip … | pg_restore` |
| Uploads | Volume `uploads` | Proxmox-VM-Backup | VM-Snapshot |
| `.env` | nicht im Repo | Password-Manager | manuell ablegen |
| `app_settings` | DB | mit DB-Backup | mit DB-Restore |

README dokumentiert mindestens eine Restore-Übung.

---

## 9. Rechtekonzept

Seit 0.8 drei feste Rollen mit einstellbaren Einzelrechten — Details in
`docs/adr/0009-rollen-und-rechte.md`, Katalog in `app/services/permissions.py`,
Matrix unter `/admin/permissions`, Abweichung je Konto unter `/admin/users`.

| Rolle | Eigene Inhalte | Inhalte anderer | Konten | Instanz-Einstellungen | System (Hosts, Mail, 2FA, Updates …) | Audit-Log |
|---|---|---|---|---|---|---|
| **superadmin** | alle Funktionen | ja (nur Browser) | alle, auch Superadmins | ja | ja | lesen |
| **admin** | laut Matrix | nur mit Recht | Lehrkräfte und Admins | laut Matrix | nein | laut Matrix |
| **teacher** | laut Matrix | nein | nur eigenes Profil | nein | nein | nein |
| **anonym** auf pages.X | nur öffentliche Freigaben (+ Passwort, Ablauf) | — | — | — | — | — |
| **anonym** auf share.X | nichts | — | — | — | — | — |

Wirksam ist immer: Instanz-Schalter an **und** Recht (Rolle, Abweichung je
Konto vor Rolle); bei Tokens zusätzlich `token.scopes ∩ Konto`.

### 9.1 Standard- und Expertenmodus (nur Anzeige)

Seit Migration 0035 hat jedes Konto `users.ui_mode` (`standard` | `expert`),
Der Modus ist
**kein Recht**: Er blendet Einstiege in der Oberfläche aus, Server-Prüfungen
(`require_feature`, Scopes) fragen nie danach.

- **Katalog:** `permissions.UI_ITEMS` — Anzeige-Punkte `ui.*`, feiner als die
  Rechte (z. B. `ui.folders` und `ui.tags` hängen beide an
  `feature.folders_tags`). Jeder Punkt nennt sein Recht und die Vorgabe
  „im Standardmodus sichtbar“.
- **Eine Quelle:** `permissions.visible_items(db, user)` = Punkte mit Recht
  **und** Instanz-Schalter, im Standardmodus geschnitten mit
  `ui_standard_items`. Ohne Recht fehlt ein Punkt auch im Expertenmodus.
  `routers/web.py` hängt `show("ui.…")` neben `can("…")` in den
  Template-Kontext, das Dashboard bekommt `window.UI`, die API
  `GET /api/v1/me` → `ui_visible`.
- **Vorhandenes bleibt sichtbar:** wartender Postkorb-Eingang, Freigaben mit
  Eingaben, SCORM-Seiten, vorhandene Tokens und Partner-Verbindungen,
  eine laufende automatische Sicherung, eine gesetzte eigene Adresse.
- **Instanz:** `app_settings.ui_mode_default` (Modus neuer Konten, Standard
  `standard`) und `ui_standard_items` (`null` = Vorgabe aus dem Code),
  `GET`/`PUT /api/v1/permissions/ui` (Recht `admin.permissions`, Scope
  `permissions:admin`, Audit `permission.ui_changed`), Reiter
  „Standardmodus“ unter `/admin/permissions`.
- **Startmodus:** Bestandskonten `expert` (Migration), Setup-Konto `expert`,
  alle anderen neuen Konten (Admin, Einladungscode, IServ) `ui_mode_default`.
- Der Admin-Bereich ist vom Modus nicht betroffen. Rundgang-Schritte tragen
  ein optionales `ui`-Feld und fallen weg, wenn der Punkt ausgeblendet ist.

**M2M-Scopes:** `full` = User-Rechte; `upload` = POST `/pages` + `/pages/*/upload`; `read` = alle GET.

**Audit-Actions (Pflicht):** `login.success`, `login.failed`, `user.created`, `user.invited`, `user.activated`, `user.deactivated`, `user.role_changed`, `user.deleted`, `user.password.changed`, `token.invite.issued/redeemed`, `token.reset.issued/redeemed`. **HTMLShare-spezifisch:** `page.created/updated/deleted`, `page.version.uploaded/rollback`, `github.linked/sync`, `apitoken.issued/revoked`, `setup.completed`.

---

## 10. Risiken & Gegenmaßnahmen

| # | Risiko | Maßnahme |
|---|---|---|
| R1 | Schema-Evolution | Alembic von Tag 1, Initial-Schema als `0001_initial.py` |
| R2 | Subdomain-Vergessen Cookie-Trennung | Pflicht-Test: `Host: pages.X` + Login-Versuch → kein Cookie gesetzt |
| R3 | ZIP-Slip / Symlinks | `Path.resolve()`-Check, Symlinks rejecten, Entpack-Größenobergrenze 4× `MAX_UPLOAD_MB` |
| R4 | CORS-Missbrauch von pages.X auf share.X | Default Same-Origin, strikte CORS-Origin-Liste, niemals `*` |
| R5 | GitHub-Webhook-Replay | `last_event_id` in `github_links`, Vergleich mit `X-GitHub-Delivery` |
| R6 | gh_token im Klartext bei DB-Leak | AES-GCM mit `ENCRYPTION_KEY` aus `.env` |
| R7 | SMTP-Fehler im Invite-Flow | UI-Fallback: Klartext-Link zum Kopieren im Admin-UI |
| R8 | Letzter Superadmin demote/deactivate | Service-Layer-Garantie + 409 `LAST_SUPERADMIN`, Notzugang per CLI `grant-superadmin` |
| R9 | Page-Quota gefüllt durch viele Versionen | `MAX_VERSIONS` + User-Quota; 413-Fehlschlag vor Dateischreib-Operation |
| R10 | Falsche `X-Forwarded-For`-Quelle | `TRUSTED_PROXIES`-Whitelist; FastAPI Proxy-Headers nur für diese IPs |
| R11 | CSRF auf Form-Posts | `starlette-csrf`-Middleware, Token in jedem `<form>` |
| R12 | Audit-Log unbegrenzt wachsend | jährliche Partitionierung optional, ansonsten Index ausreichend für >1 Mio Zeilen |

---

## 11. Repo-Struktur (final, wird in Ebene 3 erzeugt)

```
htmlshare/
├── docker-compose.yml
├── Dockerfile
├── .env.example
├── .gitignore
├── README.md
├── CHANGELOG.md
├── docs/
│   ├── architecture.md          ← dieses Dokument
│   └── adr/0001-stack.md
└── app/
    ├── main.py                  ← FastAPI-App, Router-Einbindung
    ├── config.py                ← Pydantic BaseSettings
    ├── middleware.py            ← Host-Dispatch, Proxy-Headers, CSRF
    ├── deps.py                  ← FastAPI dependencies (auth, require_admin, scopes)
    ├── db.py                    ← Engine, Session, naming convention
    ├── models/                  ← SQLAlchemy 2 models
    ├── schemas/                 ← Pydantic v2 schemas
    ├── alembic/
    │   ├── env.py
    │   └── versions/0001_initial.py
    ├── routers/
    │   ├── setup.py, auth.py, me.py, pages.py, folders.py,
    │   ├── tags.py, api_tokens.py, github.py, admin.py, web.py
    ├── services/
    │   ├── storage.py, github.py, mail.py, audit.py, tokens.py, settings.py
    ├── templates/
    │   ├── base.html.jinja, dashboard.html, settings.html,
    │   ├── admin/*.html, setup/{step1..6}.html,
    │   ├── auth/{login,invite,reset,invalid_token}.html,
    │   └── pages/unlock.html
    ├── static/
    │   ├── vendor/             ← Bootstrap, htmx, alpine, bootstrap-icons, datatables, chart.js
    │   ├── css/homelab.css     ← Theming-Variablen + Branding-Overrides
    │   ├── js/{app.js, dashboard.js, setup.js, homelab-touch.js}
    │   └── pwa/{manifest.webmanifest, icons/}
    └── tests/
        ├── conftest.py
        └── test_setup.py, test_auth.py, test_pages.py, test_subdomain_split.py, ...
```

---

## 12. Was als nächstes (Ebene 3)

Erst nach expliziter Freigabe des Maintainers:
1. `docker-compose.yml`, `Dockerfile`, `.env.example`, `.gitignore`, `README.md`, `CHANGELOG.md`
2. Alembic-Initial-Migration `0001_initial.py` mit allen 13 Tabellen + Indexes
3. SQLAlchemy-Models in `app/models/`, Pydantic-Schemas in `app/schemas/`
4. Service-Layer in der Reihenfolge des Briefs: settings → audit → tokens → mail → storage → github
5. Router in der Reihenfolge: setup → auth → me → pages → folders → tags → api_tokens → github → admin → web
6. Templates: base + setup-Wizard + dashboard-Skelett + auth + admin
7. Static-Vendor-Bundle pinned auf feste Versionen (kein CDN)
8. Tests für kritische Flows: Setup-Wizard-Durchlauf, Subdomain-Split, Page-Versionierung, GitHub-Webhook-HMAC

Implementierung in kleinen, testbaren Schritten, jeweils kurz im Chat angekündigt.
