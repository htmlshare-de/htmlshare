# ADR 0011 — Skills und Aufräum-Werkzeuge über den MCP-Endpunkt

Datum: 2026-11-30
Status: **angenommen** (Ebene 1 und 2 freigegeben am 2026-11-30, ADR 0011)

## Kontext

ADR 0007 gab KI-Assistenten sechs Werkzeuge für die eigenen Seiten einer
Lehrkraft und legte fest: kein Löschen, nur die Scopes `pages:*`. Die Regeln,
nach denen eine Seite auf HTMLShare laufen muss, kopieren Lehrkräfte bisher
von Hand aus dem Kontextprompt (`/hilfe/ki-prompt`) in den Chat.

Seit September 2026 gibt es die MCP-Erweiterung „Skills“
(`io.modelcontextprotocol/skills`, SEP-2640): Ein Server liefert Anleitungen
(`SKILL.md`), die der Assistent erst lädt, wenn die Aufgabe dazu passt. Das SEP
ist final, die Erweiterung steht auf **Beta**; sie setzt die Revision
2026-07-28 voraus. Am 2026-11-30 nennt die Client-Übersicht nur ChatGPT,
fast-agent und den MCP Inspector (jeweils teilweise).

Der Betreiber will neben „Seite bauen“ und „Seite veröffentlichen“ auch Skills
zum Sortieren und Aufräumen des eigenen Kontos. Dafür reichen die sechs
Werkzeuge nicht.

## Entscheidung

1. **Nur eingebaute Skills**, gerendert aus Vorlagen unter
   `app/templates/skills/` (`services/mcp_skills.py`). Kein Text von Konten:
   Er würde zur Anweisung für die KI jeder verbundenen Lehrkraft.
2. **Acht Skills:** `lernseite-bauen`, `seite-veroeffentlichen`,
   `seite-pruefen`, `eingaben-speichern` (nur wenn die Funktion an ist),
   `seite-differenzieren`, `seiten-sortieren`, `versionen-aufraeumen`,
   `konto-aufraeumen`. Namen nur `a-z`, `0-9`, `-` (Agent-Skills-Spec).
3. **Eine Quelle für die Regeln:** `prompts/_regeln.txt.j2` geht in den
   Kontextprompt und in `lernseite-bauen`.
4. **Protokoll nur in der modernen Ära:** `server/discover` meldet `resources`
   und die Erweiterung (ohne `directoryRead`); dazu `skills/list`,
   `skills/get`, `resources/list`, `resources/read` (nur
   `skill://<name>/SKILL.md`). Prüfsumme und Größe kommen aus den Bytes, die
   ausgeliefert werden. `ttlMs` 5 Minuten, `cacheScope: "private"` — der Text
   ist je Instanz gleich, aber nur mit Token lesbar.
5. **Ersatzweg `get_regeln`:** ein lesendes Werkzeug ohne Scope, das denselben
   Text liefert. Es wirkt in beiden Ären und in Clients ohne die Erweiterung.
6. **Neue Werkzeuge**, jeweils mit dem Scope des REST-Gegenstücks:
   `list_folders` (`folders:read`), `create_folder` (`folders:write`, Recht
   `feature.folders_tags`), `move_page`, `rename_page`, `trash_page`,
   `purge_old_versions` (`pages:write`), `versions_overview` (`pages:read`).
   `list_pages` nennt zusätzlich Ordner, Größe, Anlagedatum und „öffentlich“.
7. **„Kein Löschen“ aus ADR 0007 wird aufgeweicht, in zwei engen Grenzen:**
   - `trash_page` legt nur in den Papierkorb (wiederherstellbar im Browser).
   - `purge_old_versions` löscht ältere Versionen endgültig. Die aktive bleibt
     immer, die vorherige standardmäßig. Pflichtargument `expected_versions`
     = Zahl aus `versions_overview`; weicht sie ab, wird nichts gelöscht
     (`COUNT_CHANGED`).

   Weiter **nicht** über MCP: Seiten endgültig löschen, Papierkorb leeren,
   Ordner löschen oder umbenennen, Freigaben ändern, Tags.
8. **OAuth** bietet zusätzlich `folders:read` und `folders:write` an — nur
   mit eingeschaltetem Schalter. Bestehende Verbindungen haben sie nicht und
   müssen getrennt und neu verbunden werden.
9. **Ein Schalter** `mcp_skills_enabled` (System, Standard aus, wirksam nur
   mit `mcp_enabled`) für alles Neue: Skills, `get_regeln`, neue Werkzeuge,
   Ordner-Scopes. Aus → der Endpunkt verhält sich wie nach ADR 0007.
10. **Nachgezogen:** `ttlMs`/`cacheScope` auch auf `server/discover` und
    `tools/list` (Pflicht laut Caching der Revision 2026-07-28, fehlte bisher).
    `Mcp-Name` wird jetzt auch bei `resources/read` gegen `params.uri` geprüft.

## Alternativen

- **Skills, die Admins in der App hinterlegen:** verschoben. Neuer
  Angriffsweg (Punkt 1); höchstens für Superadmins, mit eigenem Plan.
- **Skills ohne neue Werkzeuge:** verworfen — Sortieren und Aufräumen wären
  nur Ratschläge, die die Lehrkraft dann doch von Hand ausführt.
- **Ordner-Scopes immer anbieten:** verworfen — Instanzen ohne den Schalter
  sollen sich nicht ändern, auch nicht in den OAuth-Metadaten.
- **Skills auch per `initialize` (alte Ära):** verworfen — die Erweiterung
  ist dort nicht festgelegt; `get_regeln` deckt diese Clients ab.
- **Einzelne Versionen oder einzelne Seiten aufräumen:** verworfen — es gibt
  dafür kein REST-Gegenstück; das Werkzeug tut genau das, was der Knopf im
  Profil tut.

## Folgen

- Eine Seite mit eingeschleustem Text kann den Assistenten zum Aufräumen
  verleiten. Der Schaden ist begrenzt: Seiten im Papierkorb (rückholbar),
  ältere Versionen weg (aktive bleibt), Seiten umbenannt oder verschoben.
  Links (`/p/…`) ändern sich durch kein Werkzeug; dazu gibt es Tests.
- Die Erweiterung ist Beta. Ändert sich das Format, ziehen wir nach; der
  geprüfte Stand steht im Kopf von `routers/mcp.py` und `mcp_skills.py`.
- Solange claude.ai die Erweiterung nicht zeigt, wirkt dort nur `get_regeln`.
- Die Ordner-Logik zum Anlegen liegt jetzt in `services/folders.py`, von
  REST und MCP gemeinsam genutzt.
- Ändert sich ein Werkzeug oder eine Regel, müssen die Skill-Vorlagen mit;
  ein Test prüft, dass Skills nur vorhandene Werkzeuge nennen.
