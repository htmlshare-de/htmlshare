# ADR 0006 — Selbstregistrierung per Einladungscode, Konten ohne Zugangsdaten

Datum: 2026-11-04
Status: **angenommen** (Ebene 1 + 2 freigegeben, ADR 0006)

## Kontext

HTMLShare läuft künftig auf zwei Instanzen derselben Codebasis:
einer Schul-Instanz (IServ, Konten nur per Admin-Einladung) und einer
Instanz für Fortbildungen (ohne IServ). Auf der zweiten
Instanz sollen Personen ohne Zutun des Admins ein Konto anlegen — aber nur mit
einem Code vom Admin, damit die Instanz nicht offen für jedermann ist.

In Fortbildungen zählt jede Minute: Teilnehmende sollen ohne Bestätigungsmail
und ohne Passwort-Regeln sofort loslegen können. Gleichzeitig darf niemand
überrascht werden, wenn sein Konto später nicht mehr erreichbar ist.

Bisher galt: jedes Konto hat eine E-Mail (Login-Name, ADR 0002); Konten ohne
Passwort und ohne IServ sind „Einladung offen“ und gesperrt.

## Entscheidung

1. **Einladungen** (`signup_invites`) in zwei Arten:
   - *Stapel*: N Codes à eine Nutzung — Druckbogen mit QR-Codes.
   - *Kontingent-Code*: ein Code für bis zu N Registrierungen, mit
     Pflicht-Ablauf (höchstens 30 Tage) — fürs Beamerbild.
   Codes (`signup_codes`) liegen als SHA-256-Hex; zusätzlich AES-GCM-
   verschlüsselt (`token_enc`), damit der Admin Druckbogen und Beamerbild
   später erneut öffnen kann. Einlösen zählt atomar per
   `UPDATE … WHERE used_count < max_uses` hoch.
2. **E-Mail und Passwort sind bei der Selbstregistrierung freiwillig**, aber
   nur gemeinsam. Das Formular warnt deutlich, dass ein späterer Login davon
   abhängt. `users.email` wird dafür nullable; der Eindeutigkeits-Index auf
   `lower(email)` bleibt (mehrere `NULL` sind erlaubt).
3. Neuer Zustand **„ohne Zugangsdaten“** (`is_credentialless`: kein Passwort,
   kein IServ, `signup_code_id` gesetzt) — getrennt von „Einladung offen“
   (`is_pending`, jetzt nur noch ohne `signup_code_id`).
4. Solche Konten bekommen eine **Sitzung von 30 Tagen, gleitend verlängert**
   (höchstens ein Schreibzugriff pro Tag); alle anderen behalten 72 h.
5. **Auswege**: Zugangsdaten jederzeit im Profil nachtragen
   (`POST /api/v1/me/credentials`); der Admin erzeugt einen einmaligen
   Anmelde-Link mit QR (vorhandener `password_reset`-Token), dessen Formular
   die E-Mail mit abfragt und danach direkt anmeldet.
6. Alles hängt an Schaltern in den System-Einstellungen
   (`signup_codes_enabled`, Standard aus). Auf einer Instanz ohne Schalter
   ändert sich nichts; `/auth/join` antwortet dort 404.

Verwaiste Konten ohne Zugangsdaten werden **nicht** automatisch gelöscht; der
Admin sieht sie im Filter „Ohne Zugangsdaten“ der Benutzerverwaltung.

## Alternativen

- **Bestätigungsmail (Double-Opt-in)**: verworfen — Fortbildungen sollen nicht
  auf Mails warten; der Code ist der Vertrauensanker.
- **Pflicht-E-Mail mit Platzhalter-Adressen** für Konten ohne Zugangsdaten:
  verworfen — Platzhalter würden in Mail-Versand, Postkorb-Suche und Exporten
  wie echte Adressen behandelt.
- **Nur Hash ohne `token_enc`**: verworfen — der Referent soll den
  Beamer-QR während der Fortbildung erneut öffnen können.

## Folgen

- Downgrade der Migration 0019 scheitert, solange Konten ohne E-Mail
  existieren (bewusst, mit klarer Meldung).
- Mail-Versand an Konten prüft auf vorhandene E-Mail (Postkorb tat das schon,
  Info-Mail filtert auf Zugangsdaten, Passwort-Reset liefert dann nur Link + QR).
- `UserOut.email` ist optional; Clients der API müssen `null` vertragen.
