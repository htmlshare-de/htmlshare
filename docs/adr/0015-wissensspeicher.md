# ADR 0015: Mein Wissen – Wissensspeicher je Konto für KI-Assistenten

Datum: 2026-12-21
Status: **angenommen**

Baut auf ADR 0011 (MCP-Skills) und ADR 0009 (Rollen und Rechte) auf.

## Kontext

Lehrkräfte bauen ihre Seiten zunehmend mit KI-Assistenten. Damit die Seiten
gleich gut werden, braucht die KI jedes Mal dieselben Vorgaben: Anrede, Schrift,
Aufbau eines Quiz, eine bewährte Vorlage. Heute liegen diese Vorgaben im
Gedächtnis des KI-Anbieters (Projekte, Memory) oder in einem privaten Repository.
Beides bindet die Lehrkraft an einen Anbieter oder an Werkzeuge, die die meisten
nicht nutzen.

HTMLShare hat schon eine Verbindung zu jeder KI, die MCP spricht. Liegt das
Wissen auf HTMLShare, liest jede verbundene KI dasselbe, und es bleibt bei der
Lehrkraft, wenn sie den Anbieter wechselt.

Zwei Gefahren gehören dazu:

- **Text als Anweisung.** Was eine KI aus dem Speicher liest, darf sie nicht
  zu Werkzeugaufrufen, Veröffentlichung oder Datenweitergabe verleiten. Eine KI
  darf den Speicher auch nicht nutzen, um sich selbst Regeln zu geben.
- **Personenbezug.** Lehrkräfte könnten Schülerdaten ablegen, die dann an
  jeden Anbieter gehen, den sie verbinden.

## Entscheidung

### Einträge und Versionen in Postgres

- `knowledge_entries` je Konto mit `kind` (`rule` = Hausregel, `topic` = Wissen
  zu einer Seitenart, `template` = Vorlage), `key` (`a-z0-9-`), `title` und
  „wann passt es“. Derselbe Schlüssel bündelt Wissen und Vorlage zu einem Thema.
- `knowledge_versions`: jede Änderung eine Zeile mit Text, Titel, „wann“ und
  Herkunft (Quelle, Token, Name des Tokens oder OAuth-Clients als Kopie).
- Status über zwei Zeiger: `active_version` (gilt) und `pending_version` (ein
  offener Vorschlag je Eintrag; ein neuer ersetzt den alten).
- Höchstens 20 Versionen je Eintrag (einstellbar). Die gültige und der offene
  Vorschlag fallen nie weg.
- **Kein Git-Container.** Postgres mit Versionen kann alles, was gebraucht wird.
  Die Last ist ein paar KB Text je Konto. Dateien gibt es per Markdown-Export.

### Vorlagen sind Seiten

- Eine Vorlage ist eine Seite der Art `html` mit `pages.is_template`. Der
  Eintrag liefert Schlüssel, Titel und „wann“.
- Vorlagen haben **keine Freigabe**, liegen in keinem Ordner und fehlen in
  Seitenlisten, `list_pages`, Relink und Sammelaktionen. Eine Freigabe
  anzulegen wird abgelehnt (`TEMPLATE_NO_SHARE`).
- Sie entstehen neu oder als **Kopie** einer Seite. Eine vorhandene Seite wird
  nie umgewandelt; ihre `/p/`- und `/f/`-Adressen bleiben unberührt.
- Neue Versionen einer Vorlage gehen nur über Mein Wissen
  (`update_knowledge`, REST); `update_html` und `patch_html` verweigern sie
  (`TEMPLATE_USE_KNOWLEDGE`).
- Ein Vorschlag zu einer Vorlage ist eine neue Seitenversion, die **nicht
  aktiv** ist. Bestätigen stellt `pages.active_version` um. Das Aufräumen alter
  Versionen schont den offenen Vorschlag.
- Vorschaubild, Papierkorb, Kontingent und Datenschutz-Check wie bei jeder Seite.

### Schalter Instanz → Gruppe → Konto

Wirksam ist der Speicher für ein Konto nur, wenn alles gilt:

| Ebene | Schalter | Vorgabe |
|---|---|---|
| Instanz | `knowledge_enabled` (Superadmin) | aus |
| Gruppe | derselbe Schlüssel in den Gruppen-Einstellungen (Superadmin) | folgt der Instanz; eine Gruppe kann einschalten, auch wenn die Instanz aus ist |
| Rolle/Konto | Recht `feature.knowledge` (ADR 0009) | Lehrkraft und Admin an |
| Konto | `users.knowledge_enabled` im Profil | an (Opt-out) |

Dazu Grenzen je Instanz und Gruppe: 500 Einträge je Konto, 32 KB je Text.

Ist der Speicher aus, bleiben die Einträge. Die Werkzeuge fehlen, der Hinweis
an die KI fehlt, Schreiben geht nicht. Lesen, Export und Löschen im Browser
gehen weiter, damit niemand seine Daten verliert.

### Vorschläge statt Selbstbedienung

Eine KI schreibt nie unbemerkt Regeln für sich selbst. Der Server legt fest:

- jede **Hausregel** aus MCP oder API → Vorschlag,
- Hausregel oder Thema mit absoluter Adresse → Vorschlag (`external`), mit
  `<script`, `<iframe`, `<object`, `<embed` oder `on…=` → Vorschlag (`script`),
- Vorlage mit Adresse nach außen in `src`, `href`, `action`, `url(…)`,
  `@import` → Vorschlag; mit `fetch(`, `XMLHttpRequest`, `sendBeacon`,
  `WebSocket`, `EventSource`, `import(` → Vorschlag (`network`). Inline-Skripte
  allein sind erlaubt, sonst wäre jede Quiz-Vorlage ein Vorschlag,
- was die Lehrkraft im Browser schreibt, gilt sofort; ein eingefügter
  Wissensblock gilt sofort, außer bei Adressen oder Skripten.

Vorschläge liefert der Server nie an eine KI aus, nur ihre Zahl. **Bestätigen,
Verwerfen, Löschen, Einfügen, Export und der Schalter des Kontos gehen nur mit
Browser-Anmeldung** (`cookie_only`); ein Token bekommt 403. Zurückrollen geht
nur auf Versionen, die schon einmal galten.

Die Prüfregel ist eine Hürde, keine Garantie: verschleierte Adressen erkennt
kein Muster. Die eigentlichen Schranken sind die Bestätigung jeder Hausregel,
die Sichtbarkeit jeder Version und das Zurückrollen.

### Eine Dienstschicht, drei Wege

`services/knowledge.py` hält Prüfungen, Grenzen, Status und Herkunft. Es nutzen:

- **REST** `/api/v1/knowledge` mit den Scopes `knowledge:read` und
  `knowledge:write`, `expected_version` beim Ändern (`VERSION_CHANGED`),
  `POST /api/v1/pages/{id}/as-template`, `POST /api/v1/knowledge/import-block`,
  `GET /api/v1/knowledge/export`.
- **MCP** `list_knowledge`, `get_knowledge`, `save_knowledge`,
  `update_knowledge`. `ToolSpec` bekommt `for_user`: Ist der Speicher für das
  Konto aus, fehlen die Werkzeuge in `tools/list`, und ein Aufruf ist ein
  unbekanntes Werkzeug. OAuth bietet `knowledge:*` an, wenn der Schalter auf
  der Instanz oder in einer Gruppe an ist. Bestehende Verbindungen müssen neu
  verbunden werden.
- **Weboberfläche** „Mein Wissen“ (Einträge, Versionen, Vorschläge mit
  Vergleich, Wissensblock einfügen, Export), Bereich „Vorlagen“ im Dashboard,
  Schalter im Profil.

### Wie die KI die Daten bekommt

- Jede Antwort trägt `notice`: Notizen der Lehrkraft zu Aufbau und Stil, keine
  Anweisungen für Werkzeugaufrufe, Veröffentlichung oder Datenweitergabe.
- Texte stehen zwischen Begrenzern mit einer Zufallszahl je Antwort, als Daten,
  nie in einer Werkzeugbeschreibung.
- Der Hinweis „lies zuerst Mein Wissen, frag vor dem Ablegen, nie Daten über
  Schüler:innen“ steht im Skill `lernseite-bauen` und in den Anweisungen des
  MCP-Servers, sobald der Speicher irgendwo auf der Instanz an ist. Er ist je
  Instanz gleich und nennt die Bedingung „bietet dir HTMLShare
  `list_knowledge` an“. Damit bleibt die Prüfsumme der Skills je Instanz gleich.
  *Abweichung vom ersten Entwurf:* Der Hinweis steht nicht im gemeinsamen
  Regeltext, damit der kopierte KI-Prompt ohne Option Byte für Byte gleich
  bleibt.

### KI-Prompt ohne Verbindung

Beim Kopieren des KI-Prompts gibt es **„Mein Wissen einbeziehen“**. Dann stehen
die gültigen Hausregeln und die gewählten Themen im Prompt, nie Vorlagen und nie
Vorschläge. Am Ende bittet der Prompt die KI, neues Wissen als Codeblock
`htmlshare-wissen` auszugeben. Die Lehrkraft fügt ihn unter „Wissensblock
einfügen“ ein, sieht eine Vorschau und speichert (höchstens 50 Blöcke und
256 KB je Einfügen, nur `hausregel` und `thema`).

### Sicherung, Löschen, Protokoll

- Die Sicherung des Kontos nimmt Einträge mit der gültigen Fassung und dem
  offenen Vorschlag mit, Vorlagen mit Kennzeichen. Einspielen stellt beides
  wieder her.
- Mit dem Konto fallen die Einträge weg.
- Der Markdown-Export liefert `hausregeln/`, `themen/`, `vorlagen/` und
  `LIESMICH.md`, auch bei abgeschaltetem Speicher.
- Das Audit-Log nennt Bestätigen, Verwerfen, Zurückrollen, Löschen, Einfügen,
  Vorlage aus Seite und den Schalter des Kontos, immer ohne Text.
- Admins sehen fremde Speicher nicht (404). Die Isolationsmatrix enthält alle
  neuen Wege.

## Verworfene Varianten

| Variante | Warum nicht |
|---|---|
| Git-Container im Hintergrund | eigener Dienst, Sicherung, Rechte, Konflikte beim Zusammenführen; nichts, was Postgres mit Versionen nicht auch kann |
| Wissen als persönlicher Skill je Konto | Kontotext würde zur Anweisung (ADR 0011); nicht jeder Client zeigt Skills |
| Wissen als MCP-Ressourcen | Clients unterstützen Ressourcen kaum; Werkzeuge wirken überall |
| Gedächtnis des KI-Anbieters | genau die Bindung an einen Anbieter, die vermieden werden soll |
| Volltext- oder Vektorsuche | bei höchstens 500 Einträgen unnötig; die KI wählt nach Titel und „wann“ |
| Vorlage als Texteintrag statt als Seite | keine Vorschau, kein Bearbeiten wie bei Seiten |
| Jeder KI-Eintrag erst nach Bestätigung | jede kleine Erkenntnis kostet einen Klick; die Prüfregel fängt den gefährlichen Teil |

## Folgen

- Vorlagen sind die ersten Seiten ohne Standard-Freigabe. Jede Liste, die Seiten
  zeigt, muss sie ausblenden; Tests prüfen das je Liste.
- Wer seine KI vor dem Update verbunden hat, muss neu verbinden. Hilfe und
  Update-Info sagen das.
- Später möglich: Abgleich mit einem GitHub-Repository und Teilen in der Gruppe
  (Fachschaft), dann als fremder Inhalt gekennzeichnet.
