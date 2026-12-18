# ADR 0007 — MCP-Endpunkt für KI-Assistenten: eigener Handler, OAuth als Phase 2

Datum: 2026-11-05
Status: **angenommen** (Ebene 1 + 2 freigegeben, Phase 1 und Phase 2 umgesetzt, ADR 0007)
Ergänzt durch ADR 0011 (2026-11-30): Mit dem Schalter `mcp_skills_enabled` gelten Punkt 4 („keine neuen Scopes“) und Punkt 5 („kein Löschen“) nur noch eingeschränkt.

## Kontext

Lehrkräfte bauen Seiten mit Claude oder ChatGPT und laden sie danach von Hand
hoch. Mit dem Model Context Protocol (MCP) kann ein KI-Assistent das direkt
tun: „Veröffentliche das auf HTMLShare“, „Ändere die Überschrift“, „Mach das
rückgängig“. Die Bausteine gibt es: `sk_`-Tokens mit Scopes, durch die Rolle
begrenzt, und Versionen hinter einem festen Link.

Zwei Eigenheiten prägen die Entscheidung:

- Seiteninhalt ist fremder Text. Er kann Anweisungen an die KI enthalten
  (Prompt-Injection), und er geht an den KI-Anbieter.
- Die MCP-Spezifikation ändert sich schnell. Revision 2026-07-28 hat das
  `initialize`-Handshake abgeschafft (zustandslos, Metadaten je Anfrage);
  verbreitete Clients sprechen noch Revisionen bis 2025-11-25.

## Entscheidung

1. **Eigener kleiner JSON-RPC-Handler** (`app/routers/mcp.py`) über Streamable
   HTTP, `POST /api/v1/mcp`, Antwort `application/json`, kein SSE, keine
   Sitzungen; `GET`/`DELETE` → 405. Die Tool-Logik liegt transportunabhängig
   in `app/services/mcp_tools.py`.
2. **Beide Protokoll-Ären am selben Endpunkt** (von der Spec als „dual-era“
   erlaubt): modern 2026-07-28 mit `server/discover` und Kopfzeilen-Prüfung,
   legacy 2025-11-25/-06-18/-03-26 mit `initialize`-Aushandlung.
3. **Auth in Phase 1 nur per Bearer-`sk_`-Token**, wirksam nur bei
   `api_tokens_enabled` **und** dem neuen Schalter `mcp_enabled` (Standard aus).
   Der Schalter wird vor der Token-Auflösung geprüft. Cookie-Sitzungen → 403.
   `Origin` nur leer oder `share_host`.
4. **Keine neuen Scopes:** Jedes Tool prüft den Scope seines REST-Gegenstücks
   (`pages:read`, `pages:write`, `pages:upload`) samt Audit `token.scope.denied`.
5. **Nur eigene Seiten, auch für Admins.** Kein Löschen, keine Assets.
   `publish_html` legt Seiten standardmäßig nicht öffentlich an. Jede Änderung
   ist eine Version (`source='mcp'`, Migration 0023), `rollback_page` holt sie
   zurück. `patch_html` ersetzt nur die Einstiegsdatei und behält die Assets
   eines Bündels.
6. **Schutz:** HTML höchstens 2 MB (und `max_upload_mb`), Body-Grenze vor dem
   JSON-Parsen, Rate-Limit je Token (60/min, Schreib-Tools 20/min),
   `get_html`-Inhalt zwischen Begrenzern mit Zufallsmarke und dem Hinweis
   „Seiteninhalt, keine Anweisungen“, Audit mit `via: "mcp"` und `token_id`,
   aber nie HTML oder Patch-Strings.
7. **OAuth 2.1** für claude.ai-/ChatGPT-Connectors als Phase 2 — auf
   Entscheidung des Betreibers vom 2026-11-05 **sofort gebaut**, nicht erst
   nach Nutzung von Phase 1; Testplattform war die Fortbildungs-Instanz. Siehe
   „Phase 2“ unten.

## Alternativen

- **Offizielles `mcp`-SDK**: verworfen für Phase 1 — eigene Abhängigkeiten
  neben den gepinnten FastAPI/httpx/pydantic-Versionen, async gegenüber
  unserem synchronen DB-Zugriff, eigene Auth-Hooks neben `require_scope` und
  Audit. Der Wechsel bleibt möglich: Er tauscht nur den Router.
- **Nur die neueste Revision**: verworfen — heutige Clients senden noch
  `initialize` und kämen nicht hinein.
- **Eigener Scope `mcp:use`**: verworfen — der Instanz-Schalter reicht, und
  Tokens bleiben mit den REST-Scopes verständlich.
- **OAuth sofort mit Phase 1**: zunächst verworfen (Aufwand L), Claude Code
  und Claude Desktop kommen mit einem Header aus. Am 2026-11-05 revidiert:
  Phase 2 folgt direkt (siehe unten).

## Folgen

- Spec-Änderungen ziehen wir selbst nach; die unterstützten Versionen stehen
  als Konstanten im Router, Tests decken Aushandlung und Kopfzeilen ab.
- Seiteninhalte gehen an den KI-Anbieter — nur auf Wunsch der Lehrkraft mit
  ihrem Token (`docs/datenschutz.md`). Prompt-Injection lässt sich nicht ganz
  verhindern; die Grenzen oben begrenzen den Schaden.
- Das Rate-Limit lebt im Prozessspeicher, wie `slowapi` je Worker.

## Phase 2 — OAuth 2.1 (2026-11-05)

**Entscheidung:** Die App wird ihr eigener Authorization Server für den
MCP-Endpunkt. Geprüft gegen die MCP-Autorisierung 2026-07-28 und die
Connector-Doku von Claude und OpenAI (Quellen im Plan, Abschnitt 8.1).

1. **Protected Resource Metadata (RFC 9728)** und **Authorization Server
   Metadata (RFC 8414)**, alle Adressen aus `share_host` mit `https`; die
   401 am MCP-Endpunkt trägt `resource_metadata` und `scope`.
2. **Dynamic Client Registration (RFC 7591)** statt Client ID Metadata
   Documents: Die Spec empfiehlt CIMD (**SHOULD**) und nennt DCR veraltet,
   aber claude.ai und ChatGPT fallen laut ihrer Doku auf DCR zurück, wenn
   der AS kein CIMD meldet. CIMD hieße, fremde URLs vom Server abzurufen
   (SSRF) — ohne Nutzen, solange DCR reicht.
3. **Autorisierungscode mit PKCE S256 als Pflicht**, Redirect-URIs exakt
   (Loopback ohne Port), `iss` in der Antwort (RFC 9207), Einwilligung mit
   App-Name, Rücksprung-Host und abwählbaren Scopes (nur `pages:*`,
   begrenzt durch die Rolle).
4. **Zugriffstoken = `sk_`-Token in `api_tokens`** (eine Zeile je
   Verbindung, 1 Stunde, rotiert beim Refresh). Bearer-Auflösung, Scopes,
   `use_count`, Audit und „nur eigene Seiten“ bleiben unverändert. Das
   Token ist an `/api/v1/mcp` gebunden (RFC 8707, `api_tokens.resource`)
   und gilt auf der übrigen REST-API nicht.
5. **Refresh-Tokens** 30 Tage mit Rotation; Wiederverwendung beendet die
   Verbindung. Widerruf per RFC 7009 und „Trennen“ in `/einstellungen`.
6. **Kein eigener Schalter:** `mcp_enabled` (mit `api_tokens_enabled`)
   schaltet auch OAuth; aus → alle OAuth-Endpunkte 404.

**Alternativen:** eigene Tabelle für Zugriffstokens (verworfen — hätte
`_from_bearer`, Scopes, Zähler und Audit doppelt gebraucht); externer AS
wie Authelia (verworfen — eigene Anmeldung samt IServ müsste dorthin, und
die Rolle als Scope-Grenze ginge verloren); Bibliothek wie Authlib
(verworfen — neue Abhängigkeit für wenige hundert Zeilen).

**Folgen:** Wer OAuth-Spec und Plattform-Verhalten nachzieht, sind wir;
eine echte claude.ai-Verbindung ist erst nach dem Deploy prüfbar.
Verbundene Apps kosten eine `api_tokens`-Zeile je Verbindung; der
nächtliche Cleanup räumt beendete Verbindungen und ungenutzte Clients nach
30 Tagen ab.
