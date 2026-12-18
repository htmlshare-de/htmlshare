# ADR 0008 — Partner-Apps: Fremd-Apps senden SCORM-Pakete in bestätigte Konten

Datum: 2026-11-07
Status: **angenommen** — 2026-11-07: alle Fragen wie empfohlen entschieden.

Gegenstück im Scormit-Repo: ADR 0006 „HTML-Share als Abspielort“.

## Kontext

Scormit ist ein Autorentool für SCORM-Pakete; abgespielt, verteilt und ausgewertet werden sie nur in HTMLShare. Die Lehrkraft soll in Scormit „An HTMLShare senden“ drücken können, und das Paket soll in **ihrem** Konto landen. Die Verbindung sollen die Admins beider Apps einrichten.

In HTMLShare gehört ein API-Token immer genau einer Person, und nur sie legt es an. Die Scopes sind grob: `pages:write` umfasst auch Löschen, Rollback und Metadaten, `pages:upload` jede eigene Seite.

## Entscheidung

1. **Eigene Tabellen** `partner_apps` (Schlüssel `sk_partner_…` als SHA-256, erlaubte Aktionen `scorm:create`/`scorm:update`, Pflicht-Ablauf ≤ 365 Tage, Widerruf, Erneuern) und `partner_links` (Zuordnung je Person, zufällige `ref`, Status `pending → confirmed → disconnected`, oder `rejected`). `api_tokens` bleibt unverändert.
2. **Beidseitige Zustimmung**: Der Partner schlägt per E-Mail vor (Antwort immer gleich, egal ob es das Konto gibt); erst der HTMLShare-Admin bestätigt und verknüpft das Konto. Die Lehrkraft sieht die Verbindung unter „Verbundene Apps“ und kann sie trennen.
3. **Eigene Endpunkte** unter `/api/v1/partner/*` (whoami, limits, links, pages, versions). Der Partner-Schlüssel wird auf allen anderen Routen nie als Benutzer aufgelöst (401) — wie OAuth-Zugriffstokens außerhalb `/api/v1/mcp`.
4. **Wirksame Rechte** = Aktionen der Partner-App ∩ Rollen-Rechte der Person ∩ bestätigte Zuordnung. Senden nutzt dieselben Services wie der normale Upload (Quote, Größen, `scorm_enabled`), legt Seiten **nicht öffentlich** an (Quelle `partner`) und erlaubt neue Versionen nur auf Seiten, die dieser Partner für diese Person angelegt hat. Seiten werden über ihre ID angesprochen.
5. **Schalter** `partner_apps_enabled`, Standard aus, wirksam nur mit `api_tokens_enabled`. Rate-Limit je Partner, Ablauf-Erinnerung, Audit aller Schritte ohne Inhalte.

## Alternativen

| Alternative | Verworfen weil |
|---|---|
| Partner-Köpfe auf den bestehenden `/api/v1/pages`-Endpunkten | `pages:write` deckt Löschen, Rollback, Cover, Tags ab; jede Route müsste einzeln gegen Partner abgesichert werden, eine vergessene wäre ein Loch |
| Partner als weiterer Sondertyp in `api_tokens` | `user_id` ist dort Pflicht und heißt „gehört dieser Person“; jede Token-Liste, Erinnerung und Zählung müsste den Typ ausfiltern |
| Jede Lehrkraft gibt ein eigenes `sk_`-Token in Scormit ein | widerspricht „die Admins regeln es“, Tokens landen in Chats (Scormit F14) |
| OAuth-Einwilligung je Lehrkraft | Zustimmung durch jede Lehrkraft statt durch Admins; OAuth-Tokens sind an `/api/v1/mcp` gebunden |
| Ein Schlüssel, der in alle Konten schreibt | ein Leak gäbe Schreibzugriff auf jede Lehrkraft |

## Folgen

- Eine additive Migration (frühestens `0033`): zwei Tabellen, `pages.partner_app_id`, Versionsquelle `partner`.
- Nach dem Rollen-Umbau: Partner-Apps verwalten = nur Superadmin, Zuordnungen bestätigen = Admin.
- Scormit passt seine Schnittstelle an: eigene Partner-Pfade, Seiten-ID statt Slug, englische Status-Werte.
- Ein geleakter Partner-Schlüssel kann höchstens SCORM-Seiten in bereits bestätigten Konten anlegen bzw. eigene Partner-Seiten aktualisieren, nichts lesen, nichts löschen, nichts öffentlich machen.
