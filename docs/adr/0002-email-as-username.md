# ADR 0002 — Email ersetzt Username, Display-Name aus Vor-/Nachname

Datum: 2026-05-20
Status: **angenommen** (Ebene 1 freigegeben)

## Kontext

Die (nicht öffentlichen) Standards des Maintainers für die Benutzerverwaltung verlangen im Datenmodell **zwei**
Identifikator-Spalten:

- `username` — Pflicht, partial-unique, technischer Login-Identifier
- `email` — Pflicht, partial-unique (case-insensitive), Versand-Adresse

Im praktischen Einsatz bei HTMLShare (Lehrkräfte an Schule, kein Tech-
Hintergrund) zeigte sich:

- Lehrkräfte können sich **keine** Usernames merken, nur ihre Email
- Doppelte Identifier-Pflege beim Anlegen (Admin tippt `mmuster` *und*
  `m.muster@schule.example.org`) ist redundant und fehleranfällig
- Im UI wird der Username angezeigt (Sidebar-Avatar, Audit-Trail) — das ist
  technisch und liest sich nicht wie eine Person („mmuster" vs.
  „Maria Muster")

## Entscheidung

**Wir weichen bewusst von diesem Standard ab.**

| Aspekt | Standard | HTMLShare (ab 2026-05-20) |
|---|---|---|
| Login-Identifier | `username` | `email` (case-insensitive) |
| Anzeige-Name | `username` | `display_name = f"{first_name} {last_name}".strip() or email` |
| User-Spalten | `username`, `email`, `password_hash`, `role`, … | `email`, `first_name`, `last_name`, `is_system`, `password_hash`, `role`, … |
| System-User-Filter | `username.startswith("_")` | `is_system = TRUE` |

**Konsequenzen:**

- Migration `0007_email_as_login.py`: `first_name`/`last_name`/`is_system`
  additiv anlegen, bestehende `username`-Werte werden auf `first_name`
  gespiegelt (Setup-Admin: `first_name='admin'`), System-User per
  `username LIKE '\_%'`-Heuristik auf `is_system=TRUE` gesetzt, dann
  `username`-Spalte gedroppt.
- Schemas `LoginIn`, `UserOut`, `AdminUserCreate`, `SetupAdminIn` werden
  umgestellt.
- Admin-Invite-Form fragt: Vorname, Nachname, Email, Rolle.
- Setup-Wizard Schritt 2 fragt: Vorname, Nachname, Email, Passwort.
- Audit-Payloads tragen `{"email": email}` statt `{"username": username}`.
- Mail-Anrede: „Hallo {first_name}," (persoenlicher als der alte Username).

## Warum kein Self-Service-„Passwort vergessen"?

Der Standard verzichtet ausdrücklich auf den Self-Service-Reset-Flow,
weil er Email-Enumeration ermöglicht. Diese Entscheidung bleibt bestehen
— Reset wird weiterhin **admin-initiiert**, der User schreibt an den
Admin, der Admin löst den Reset im UI aus.

## Risiken

- **Standard-Konformität:** wir weichen messbar vom üblichen Benutzernamen-Muster ab. Wenn
  später eine zweite App den gleichen UX-Druck spürt, sollte das in
  einem Update der Standards aufgenommen werden (App-Wahl zwischen
  „klassisch zweispaltig" und „email-only"). Bis dahin ist HTMLShare die
  einzige App mit dieser Variante.
- **Mail-Verlust = Konto-Verlust:** der einzige Identifier ist die Email.
  Bei Adresswechsel muss der Admin sie ändern (Admin-UI in Etappe 3 der
  User-Migration). Falls die Admin-Email selbst verloren geht, ist der
  Login-Reset über DB-Konsole nötig — selbiges Risiko wie vorher mit
  `username` (man konnte sich Usernames auch nicht merken).

## Nicht enthalten

- Self-Service-„Passwort vergessen" (bleibt admin-initiiert)
- Pflicht-Modal nach Login zum Vervollständigen des Namens (bewusste
  Wahl: bestehende User ändern es selbst im Profil, kein Zwang)
- Email-Adressänderung durch den User selbst (bleibt Admin-Recht)
