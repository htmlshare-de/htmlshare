# ADR 0001 — Stack-Entscheidungen für HTMLShare

Datum: 2026-05-16
Status: **angenommen** (Ebene 1 freigegeben)

## Kontext

HTMLShare wurde ursprünglich nach einem App-internen Brief gestartet, der SQLite + sqlite3 direkt + Vanilla JS + Open-Register vorgab. Beim Abgleich mit den (nicht öffentlichen) Standards des Maintainers für seine Homelab-Apps zeigten sich mehrere Pflicht-Verstöße:

- Postgres + SQLAlchemy 2 + Alembic als Default
- Bootstrap 5 + Bootstrap Icons + htmx + Alpine als UI-Stack
- admin-invite-only, audit_log, user_tokens-Tabelle, soft-delete
- Setup-Wizard ist Pflicht
- Mail-Integration durch Invite-Flow faktisch Pflicht

Außerdem wurde die Notwendigkeit einer **Page-Sandbox** identifiziert (R4): user-generated HTML auf derselben Origin wie die App-Cookies ist nicht akzeptabel im Schul-Kontext.

## Entscheidungen

### Stack

| Bereich | Entscheidung | Begründung |
|---|---|---|
| DB | PostgreSQL 16 + SQLAlchemy 2 + Alembic | Migration-safe, audit_log-fähig, rolling-update |
| Frontend | Jinja2 SSR + Bootstrap 5 + Bootstrap Icons + htmx + Alpine.js + zentrale `homelab.css` | konsistenter Look über die Apps des Maintainers |
| Passwort-Hash | Argon2id | aktueller Standard für Passwort-Hashes |
| Token-Prefix | `sk_` + 32 urlsafe-bytes, SHA-256-Hash | Leak-Scanner-kompatibel |
| API-Versionierung | `/api/v1/...` | Brüche nur mit neuer Version |
| Response-Envelope | `{data, meta}` / `{error: {code, message, field}}` | ein Format für alle Antworten |

### User-Management

- Rollen: **admin + teacher** (keine Schüler-Accounts) — Schüler:innen öffnen nur Page-Links
- Anmeldung: **nur Admin-Invite** mit Mail-Token-Link
- Soft-Delete via `deleted_at`, Partial-Unique-Indexes auf `username` / `lower(email)` where `deleted_at IS NULL`
- Erster Admin im Setup-Wizard Schritt 2

### Optionale Bausteine

- **Mail** aktiv: Pflicht durch Invite/Reset-Flow. Wizard fragt nach SMTP — externe Anbieter (Mailjet/Postmark/SendGrid) per generischer SMTP-Konfiguration erlaubt.
- **PWA + iOS-Touch** aktiv: Dashboard als Home-Bildschirm-App installierbar, Pull-to-Refresh, Swipe-Actions, Safe-Area-Insets.
- **Matrix-Benachrichtigungen** nicht aktiv.

### Subdomain-Split (R4)

Zwei Subdomains auf eine App-Instanz:
- `share.example.org` → App-UI, API, Admin, Setup, Webhooks → trägt Cookies
- `pages.example.org` → nur `/p/{slug}` → cookie-frei

Dispatch über Host-Header-Middleware. Privat-Pages (`is_public=false`) werden auf `share.example.org` ausgeliefert, damit Owner-Session-Cookie greift; Public/Password-Pages auf `pages.example.org`.

### Reverse Proxy

Die erste Instanz lief hinter einem **Nginx Proxy Manager auf separater VM**. Kein shared Docker-Network mit der App. Compose exposed Port 8000 zum Docker-Host; NPM proxied von der NPM-VM aus auf `docker-host:8000`. `TRUSTED_PROXIES` in `.env` whitelisten die NPM-VM-IP.

## Konsequenzen

- Bisheriger Brief-Code (SQLite, Vanilla JS, Open-Register) ist obsolet und wurde am 2026-05-16 verworfen.
- Container hat 3 Services: app + db + db-backup. Kein `reverse-proxy: external`-Network nötig.
- Mail-Integration ist Pflicht für den Setup-Wizard zu Ende.
- Schüler-Zugriff auf private Pages erfolgt **nicht** über Schüler-Accounts, sondern über Per-Seite-Passwort + `is_public=false`-Sharing-Link an die Lehrkraft.

## Alternativen

| Alternative | Verworfen weil |
|---|---|
| SQLite + sqlite3 direkt | kein Alembic-Migrationspfad |
| Vanilla JS + Eigen-CSS | kein gemeinsamer Look mit den anderen Apps des Maintainers |
| Tailwind + DaisyUI | nicht zwingend nötig; Bootstrap reicht für Wizard-Forms, weniger Build-Pflege |
| `admin/teacher/student` Rollen | gegen Schul-DSGVO-Aufwand für minderjährige Mail-Adressen; Schüler:innen brauchen keinen Account |
| ADMIN_EMAIL-Env auto-promote | der Einrichtungsassistent ist Pflicht |
| Open-Registration | Admin-Einladung ist Vorgabe |
| `hsh_live_`-Token-Prefix | Leak-Scanner-Konvention ist `sk_` |
| Cookie auf gleicher Origin wie Page-HTML | gegen R4 — XSS in Schüler-HTML würde Cookies anderer Lehrkräfte ernten |

## Referenzen

- Architektur-Plan: [../architecture.md](../architecture.md)
- Brief-Original: vom 2026-05-16 (im Chat, nicht im Repo persistiert)
