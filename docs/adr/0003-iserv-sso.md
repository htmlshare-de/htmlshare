# ADR 0003 — Anmeldung über IServ (OpenID Connect)

Datum: 2026-09-08
Status: **angenommen** (Ebene 1 + 2 freigegeben)

## Kontext

Alle Lehrkräfte der Schule haben bereits ein IServ-Konto. Ein zweiter Satz
Zugangsdaten für HTMLShare ist zusätzliche Pflege, zusätzliches Risiko und für
niemanden ein Gewinn: Passwörter werden vergessen, Einladungslinks laufen ab,
und jeder Personalwechsel muss doppelt nachgezogen werden.

Zwei Schwesteranwendungen derselben Schule (Lernapp, Quiz-Tool) binden IServ
bereits per OIDC an. Deren Lösung ist erprobt — inklusive der Eigenheiten, die
sich aus der IServ-Dokumentation nicht ergeben.

Gleichzeitig darf die Plattform nicht davon abhängen, dass IServ erreichbar und
richtig konfiguriert ist. Sonst wäre sie bei einer Störung für niemanden mehr
administrierbar.

## Entscheidung

### Vier Wege ins Konto

1. **Lokal anlegen** (unverändert) — der Admin lädt ein, die Lehrkraft setzt
   ein Passwort. Bleibt der Weg für alle, die kein IServ nutzen, und ist der
   Break-Glass-Zugang, wenn IServ ausfällt.
2. **Verknüpfen** — die angemeldete Person bindet ihr IServ-Konto im Profil an
   ihr bestehendes Konto. Doppelt autorisiert: aktive Sitzung **und**
   erfolgreiche IServ-Anmeldung.
3. **Anmelden** — Knopf auf der Startseite; das Konto wird über die
   IServ-Kennung gefunden.
4. **Selbstanlage** — wer eine Lehrkraft-Kennung mitbringt und hier noch kein
   Konto hat, bekommt eines mit der Rolle `teacher`. Schaltbar durch den Admin.

### Kein automatisches Zuordnen über die E-Mail-Adresse

Trifft die E-Mail aus IServ ein bestehendes, noch unverknüpftes Konto, fragt die
App **einmalig** nach dem bisherigen Passwort. Ohne diese Bestätigung könnte
jemand mit einem beliebigen IServ-Konto ein fremdes HTMLShare-Konto übernehmen,
indem er dessen Adresse behauptet. Der Preis ist ein zusätzlicher Schritt beim
Umstieg des Bestands — einmal pro Person.

Der E-Mail-Treffer schlägt außerdem die Selbstanlage. Andernfalls entstünde
neben dem vorhandenen Konto ein zweites, und der Unique-Index auf `email` würde
die Anmeldung mit einem Datenbankfehler statt einer Erklärung beenden.

### Rollen und Rechte

Die Rolle kommt **nie** aus IServ. Selbst angelegte Konten sind immer
`teacher`; `admin` vergibt ausschließlich ein Mensch im Admin-Bereich. Die
IServ-Rollen und -Gruppen beantworten genau eine Frage: „ist das eine
Lehrkraft?" — geprüft gegen eine konfigurierbare Liste von Kennzeichen
(Standard: `lehrer,teacher,kollegium`). Welche Bezeichnung eine Schule führt,
ist von außen nicht zu erraten; eine fest verdrahtete Liste wäre anderswo
schlicht falsch.

**Nachtrag 2026-11-19 — weitere Rollen, zwei Türen.** Die Liste heißt im
Admin-Bereich jetzt „Zugelassene IServ-Rollen und -Gruppen“ und darf mehr
als Lehrkräfte enthalten (z. B. Mitarbeitende). Der Schlüssel
`iserv_teacher_markers` behält seinen Namen, damit bestehende Instanzen
ihren Wert ohne Umzug behalten. Auch weitere Rollen werden `teacher` — eine
Zuordnung IServ-Rolle → App-Rolle gibt es bewusst nicht. Geprüft wird
weiterhin per Teilwort und nur bei der Selbstanlage; ein von Hand
eingeladenes, verknüpftes Konto bleibt unabhängig von seiner IServ-Rolle
nutzbar.

Vor dieser Prüfung steht eine zweite Tür, die HTMLShare nicht öffnen kann:
Der OAuth-Client in IServ lässt sich dort auf Rollen/Gruppen beschränken.
Wer nicht dazugehört, kommt mit `error=invalid_request` und dem Text „The
usage of this client is denied by your administrator.“ zurück — ohne
Kennung. Die App erkennt das am Text (`iserv.is_client_denial`), zeigt eine
eigene Meldung (`client_denied`) und schreibt `login.failed` mit dem Grund
`iserv_client_denied` ins Audit-Log. Beide Ablehnungstexte nennen den
Kontakt der Administration (`admin_contact_name`, `admin_contact_email`);
weil die Meldung ohne Anmeldung erreichbar ist, sind diese Angaben
öffentlich.

### Aussperr-Schutz

Ein per Selbstanlage entstandenes Konto hat kein Passwort. Das Lösen der
Verknüpfung ist deshalb gesperrt, solange keines gesetzt ist — für die Person
selbst wie für den Admin. Umgekehrt bleibt der lokale Login unangetastet, wenn
IServ ausfällt.

### Konfiguration in der Datenbank

Adresse, Client-ID und Client-Secret stehen in `app_settings`, nicht in der
`.env`. Beim Einrichten wird erfahrungsgemäß mehrfach nachjustiert, und das
darf nicht jedes Mal Serverzugriff und Neustart kosten. Das Secret liegt
AES-GCM-verschlüsselt und wird nie ausgeliefert — das UI zeigt nur,
*ob* eines hinterlegt ist.

### Zustand über die Weiterleitung

`state` und PKCE-Verifier reisen in einem verschlüsselten, zehn Minuten
gültigen Cookie mit, nicht in einer Tabelle. Das spart Schema, Migration und
Cleanup-Lauf. Die Ablaufzeit steckt zusätzlich *im* Klartext des Cookies — auf
`Max-Age` allein ist kein Verlass, ein zurückgespieltes Cookie käme sonst
beliebig spät wieder an. `SameSite=Lax` ist Pflicht: Die Rückkehr von IServ ist
eine Top-Level-Navigation, `Strict` würde das Cookie verwerfen.

### Drei Eigenheiten aus der erprobten Anbindung

1. **Discovery statt fester Pfade.** Die Endpunkte kommen aus
   `/.well-known/openid-configuration`; fest verdrahtete Pfade treffen bei
   IServ nicht zu.
2. **UserInfo abfragen.** Rollen und Gruppen liefert IServ in der Regel nicht
   im `id_token`, sondern erst auf Nachfrage. Wer nur das Token auswertet,
   sieht nie eine Lehrkraft — und der Fehler sieht aus wie ein fehlender Scope.
3. **Claim-Namen in mehreren Schreibweisen akzeptieren** (`groups`,
   `iserv:groups`, `iserv_groups`). IServ dokumentiert die Scopes, nicht die
   Claim-Namen der Antwort.

Als stabile Kennung dient `iserv:uuid`, nicht `sub`: Sie bleibt gleich, auch
wenn sich der Anmeldename ändert. Die Signatur des `id_token` wird gegen den
JWKS-Endpunkt aus der Discovery geprüft; fehlt dieser, wird die Anmeldung
abgelehnt statt ungeprüft akzeptiert.

## Abweichungen von den Standards

| Standard | Vorgabe | HTMLShare (ab 2026-09-08) |
|---|---|---|
| 14.10 | „OIDC / SSO — Homelab-Apps sind self-hosted, externe Identity-Provider widersprechen Standard 1" | IServ ist der **schuleigene** Server im selben Netz, kein Cloud-Dienst. Der Grund der Regel — keine Abhängigkeit von fremder Infrastruktur — bleibt gewahrt; der lokale Login bleibt zusätzlich vollständig erhalten. |
| 5 (Bibliotheken) | Auth über `fastapi-users` oder **Authlib** | `pyjwt[crypto]` + `httpx`. Die Anbindung ist die Portierung einer bereits laufenden Lösung derselben Schule; Authlib müsste die IServ-Eigenheiten (UserInfo-Pflicht, Claim-Aliase) ebenfalls von Hand lösen, brächte aber eine weitere Abhängigkeit mit eigener Fehlersemantik. |
| 2 (API-first) | Frontend spricht ausschließlich die eigene API | Die drei Browser-Routen unter `/auth/iserv/` arbeiten mit Weiterleitungen. Ein OIDC-Rundgang ist eine Folge von Top-Level-Navigationen und lässt sich nicht per `fetch()` abbilden — dieselbe Ausnahme wie bei den Invite-/Reset-Links. Die Bestätigung per Passwort ist ein regulärer JSON-Endpunkt. |

## Konsequenzen

- `users.password_hash` ist bei selbst angelegten Konten `NULL`. Die Property
  `is_pending` musste deshalb um `iserv_uuid IS NULL` ergänzt werden — sonst
  stünde jede IServ-Lehrkraft dauerhaft als „Einladung offen" in der
  Admin-Liste.
- Eine IServ-Kennung gehört zu genau einem aktiven Konto
  (`uq_users_iserv_uuid_active`), wird nach einem Soft-Delete aber wieder frei.
- Ein Wechsel auf einen anderen OIDC-Anbieter (z. B. Authelia) braucht keine
  Codeänderung, nur andere Einstellungen — die Endpunkte kommen aus der
  Discovery.
- Kommt später ein **zweiter** Anbieter parallel dazu, wandern die drei
  `iserv_*`-Spalten in eine Tabelle `user_identities (provider, subject)`.
  Solange es einen gibt, wäre die eine 1:1-Tabelle Vorrat ohne Nutzen.
- IServ-Gruppen werden **nicht** gespeichert. HTMLShare kennt keine
  Schüler-Konten und keine Lerngruppen; die Gruppen beantworten nur die
  Lehrkraft-Frage und werden danach verworfen.
