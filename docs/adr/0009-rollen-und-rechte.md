# ADR 0009 — Rollen und Rechte: drei feste Rollen, ein Rechte-Katalog, Abweichung je Konto

Datum: 2026-11-08
Status: **angenommen** (Ebene 1, Nachtrag „Verwaltung per API“ und Ebene 2 freigegeben, ADR 0009)

## Kontext

HTMLShare kannte zwei Rollen: `admin` durfte alles, `teacher` alles mit den
eigenen Inhalten. Funktionen ließen sich nur instanzweit ein- und
ausschalten; die Rollen-Scope-Matrix galt nur für API-Tokens. Für mehrere
Installationen — eine für die Schule, eine für Werbung und
Fortbildung, weitere Schulen später — braucht es eine Trennung zwischen dem
Betrieb der Installation und der Verwaltung der Instanz, und für Lehrkräfte
einstellbare Funktionen.

Dabei fiel auf: Admins kamen an jede fremde Seite, Freigabe und jeden Ordner
— auch per API-Token.

## Entscheidung

1. **Drei feste Rollen** `superadmin`, `admin`, `teacher` (`role` als
   Enum statt `is_admin`). Keine frei definierbaren Rollen; Ausnahmen regelt die
   Abweichung je Konto.
2. **Ein Rechte-Katalog im Code** (`app/services/permissions.py`) mit vier
   Gruppen: Funktionen (`feature.*`), API-Tokens (`tokens.*` und die Scopes
   `<resource>:<action>`), Verwaltung (`admin.*`), System (`system.*`). Jeder
   Eintrag nennt die niedrigste Rolle, an die er vergebbar ist (`min_role`),
   Defaults je Rolle und den Instanz-Schalter, der ihn nach außen begrenzt.
3. **Matrix in der DB** (`role_scopes`, jetzt für alle Rechte) nur für `admin`
   und `teacher`. **Superadmins haben immer alle Rechte.**
4. **Abweichung je Konto** (`user_permissions`): kein Eintrag = folgt der Rolle
   — dasselbe Muster wie beim Speicher je Konto.
5. **Zwei Ebenen der Zuständigkeit:** Der Superadmin entscheidet, was es auf der
   Installation gibt (Schalter, Mail, Hosts, IServ-Anbindung, 2FA, Updates,
   Sicherungen, API/MCP); der Admin, wer was davon nutzen darf, und alles
   Organisatorische (Konten, Codes, Nutzungsbedingungen, Banner). Jedes
   Einstellungsfeld hat einen Eigentümer (`SETTING_OWNER`), serverseitig
   geprüft.
6. **Multi-Instanz = getrennte Installationen**, je eigene Datenbank und eigener
   Superadmin. Kein Mandantenmodell.
7. **Inhalte anderer Konten** nur mit Recht `admin.content_others`, nur im
   Browser, nie per Token. Standard: nur Superadmins.
8. **Verwaltung per API** über dieselben Endpunkte mit Admin-Scopes
   (`users:admin`, `permissions:admin`, `settings:admin`, `audit:read`,
   `signups:admin`, `notices:admin`, `system:admin`), hinter dem System-Schalter
   `admin_api_enabled` (Standard aus). Solche Tokens entstehen nur im Browser,
   mit frischem TOTP-Code und höchstens 90 Tagen Laufzeit; die Wildcard `*`
   umfasst sie nie. Nie per Token: Superadmin-Ebene, Updates, Tokens anlegen,
   das eigene Konto. Audit-Einträge aus Token-Anfragen tragen `via: api`.
9. **Defaults kommen aus dem Katalog.** Neue Rechte werden beim Start mit ihren
   Defaults für jede Rolle eingetragen und eine Version lang als „Neu — bitte
   prüfen“ markiert (`permissions_known_keys`).
10. **Bestand ändert sich am ersten Tag nicht** (Migration 0032): alle heutigen
    Admins werden Superadmin, Lehrkräfte behalten alle heute erreichbaren
    Funktionen, Token-Grenzen 0 (unbefristet, keine Höchstzahl). Das frühere
    Einzelrecht `can_update` geht im Superadmin auf.

## Folgen

- `require_admin` heißt nur noch „Admin-Bereich betreten“; Endpunkte prüfen
  ihr Recht mit `require_permission(...)`, Lehrkraft-Funktionen mit
  `require_feature(...)`.
- Der erste Account im Setup-Assistenten ist Superadmin; Notzugang per
  `python -m app.cli grant-superadmin` / `revoke-superadmin`.
- Ein neues Recht = ein Katalogeintrag + Prüfung am Endpunkt + Template-Abfrage
  `can("…")`. Die Partner-Apps (ADR 0008) bringen ihre Rechte so mit.
- `/api/v1/role-scopes` entfällt zugunsten von `/api/v1/permissions/*`.

## Verworfene Alternativen

- **Frei definierbare Rollen** — mehr Oberfläche und Hierarchie-Fragen ohne
  einen Fall, den Abweichungen je Konto nicht abdecken.
- **Mandanten in einer Installation** — jede Tabelle, Hosts, Mail, IServ,
  Speicher und Audit je Mandant; getrennte Installationen leisten das schon.
- **Rechte-Bibliothek (Casbin, Oso)** — für drei feste Rollen überdimensioniert.
