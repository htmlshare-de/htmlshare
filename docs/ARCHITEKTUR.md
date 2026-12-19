# Architektur auf einer Seite

Für alle, die am Code mitarbeiten wollen. Die ausführliche Beschreibung mit
Datenmodell und allen Endpunkten steht in [`architecture.md`](architecture.md),
die Gründe für wichtige Entscheidungen in den ADRs unter [`adr/`](adr/).

## Dienste

```text
Browser ──https──▶ Reverse Proxy ──http──▶ app ──▶ db (PostgreSQL 16)
                   (caddy oder eigener)     │        ▲
                                            │        └── db-backup (pg_dump täglich)
                                            ├──▶ renderer (Chromium, Vorschaubilder)
                                            └──▶ transcoder (ffmpeg, Videos in H.264)
```

| Dienst | Aufgabe | Netz |
|---|---|---|
| `app` | FastAPI: Oberfläche (Jinja2, Bootstrap, htmx, Alpine.js), REST-API unter `/api/v1`, Auslieferung der Seiten, MCP-Endpunkt; spielt beim Start die Migrationen ein (Alembic) | `internal`, `render`, `transcode`, bei A/C `edge` |
| `db` | PostgreSQL 16 | `internal` |
| `db-backup` | tägliches `pg_dump` ins Volume `db-backups` | `internal` |
| `renderer` | rendert Seiten zu Vorschaubildern; ohne Datenbank, ohne App-Geheimnisse, Uploads nur lesend, eigenes Seccomp-Profil ([ADR 0004](adr/0004-vorschau-renderer.md)) | `render` |
| `transcoder` | wandelt hochgeladene Videos (`.mov`, `.mp4`, `.m4v`) in H.264-MP4 um, nur wenn eingeschaltet; ohne Datenbank, ohne App-Geheimnisse, ohne Weg nach außen, sieht nur die Volumes `video-in` (lesend) und `video-out` ([ADR 0013](adr/0013-video-umwandlung.md)) | `transcode` |
| `caddy` | nur Variante A/C: HTTPS, Zertifikate | `edge` |

Dateien liegen im Volume `uploads`, Verzeichnisse je Seite mit ihren Versionen.
Die Datenbank kennt nur die Metadaten.

## Zwei Hostnamen

Eine App, zwei Hostnamen, entschieden am Host-Header (`app/services/hosts.py`,
`app/middleware.py`):

- **`share.…`**: Oberfläche, API, Admin-Bereich, Einrichtung. Hier gibt es
  Sitzungen.
- **`pages.…`**: nur `/p/…` (Seiten), `/f/…` (Ordner), dazu Vorschauen und
  statische Dateien, die diese Seiten brauchen. Keine Sitzung, kein Cookie
  außer dem CSRF-Cookie. Hochgeladene Seiten laufen zusätzlich in
  einer Sandbox mit strenger CSP.

So kommt ein Skript in einer hochgeladenen Seite nicht an die Anmeldung einer
Lehrkraft. Private Seiten liefert `share.…` an ihre Besitzer:innen aus.

Die Adressen `/p/…` und `/f/…` sind ein Versprechen: Sie ändern sich durch
keine Version und keine Migration.

## Rollen und Gruppen

- Drei feste Rollen: `superadmin`, `admin`, `teacher`, dazu ein Katalog
  einzelner Rechte mit Abweichungen je Konto ([ADR 0009](adr/0009-rollen-und-rechte.md)).
  Schüler:innen haben kein Konto.
- **Gruppen** teilen eine Instanz zwischen mehreren Schulen, ohne getrennte
  Datenbanken: Jedes Konto gehört zu einer Gruppe, Admins sehen nur ihre
  ([ADR 0010](adr/0010-gruppen.md)). Die Tests unter `app/tests/isolation/`
  prüfen diese Trennung.
- Anmeldung mit Mail und Passwort ([ADR 0002](adr/0002-email-as-username.md)),
  über IServ ([ADR 0003](adr/0003-iserv-sso.md)) oder für Konten ohne
  Zugangsdaten per Einladungscode ([ADR 0006](adr/0006-selbstregistrierung-einladungscode.md)).
- Programme greifen mit API-Tokens (`sk_…`) oder über OAuth zu; KI-Assistenten
  über den MCP-Endpunkt ([ADR 0007](adr/0007-mcp-endpunkt.md),
  [0011](adr/0011-mcp-skills.md), [0012](adr/0012-mcp-ersatzadressen.md)).

## Code

| Ort | Inhalt |
|---|---|
| `app/routers/` | Endpunkte, je Bereich eine Datei; Web-Seiten in `web.py` |
| `app/services/` | Fachlogik; Router bleiben dünn |
| `app/models/`, `app/schemas/` | SQLAlchemy-Modelle, Pydantic-Schemas |
| `app/alembic/versions/` | Migrationen, fortlaufend nummeriert |
| `app/templates/`, `app/static/` | Oberfläche; Bibliotheken holt `scripts/fetch-vendor.sh` |
| `app/tests/` | pytest gegen echtes PostgreSQL |
| `renderer/` | eigener Dienst mit eigenen Tests |
| `transcoder/` | Umwandlungsdienst mit selbst gebautem ffmpeg und eigenen Tests |
| `scripts/deploy.sh`, `deploy/` | Updates, Update-Dienst, Compose-Varianten |
| `docs/hilfe/` | Hilfe, die die App selbst anzeigt |

## Entscheidungen

| ADR | Thema |
|---|---|
| [0001](adr/0001-stack.md) | Stack |
| [0002](adr/0002-email-as-username.md) | Mail als Benutzername |
| [0003](adr/0003-iserv-sso.md) | Anmeldung über IServ |
| [0004](adr/0004-vorschau-renderer.md) | Renderer für Vorschaubilder |
| [0005](adr/0005-ergebnisse-speichern.md) | Eingaben speichern |
| [0006](adr/0006-selbstregistrierung-einladungscode.md) | Einladungscodes |
| [0007](adr/0007-mcp-endpunkt.md) | MCP-Endpunkt |
| [0008](adr/0008-partner-apps.md) | Partner-Apps |
| [0009](adr/0009-rollen-und-rechte.md) | Rollen und Rechte |
| [0010](adr/0010-gruppen.md) | Gruppen |
| [0011](adr/0011-mcp-skills.md) | Skills über MCP |
| [0012](adr/0012-mcp-ersatzadressen.md) | Ersatzadressen für MCP |
| [0013](adr/0013-video-umwandlung.md) | Videos in H.264 umwandeln |
