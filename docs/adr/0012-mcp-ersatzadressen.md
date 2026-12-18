# ADR 0012: Ersatzadressen für den MCP-Endpunkt

Datum: 2026-12-15
Status: **angenommen** (Ebene 2 freigegeben am 2026-12-15, ADR 0012); **Probe bestanden** (2026-12-15, claude.ai auf einer Schul-Instanz, v0.36.0)

## Kontext

ADR 0007 legt den MCP-Endpunkt auf `POST /api/v1/mcp` fest. OAuth-Tokens sind an diese Adresse
gebunden (RFC 8707, Spalte `api_tokens.resource`, geprüft in `deps.py` über `resource_matches`).

Am 2026-12-15 hat eine Lehrkraft `https://share.example.org/dashboard` als
Konnektor-URL eingetragen. Was dabei geschah:

- Die Anmeldung über OAuth klappte. claude.ai hat den Anmeldedienst über die Domain gefunden und ein
  Token für `/api/v1/mcp` bekommen, denn `check_resource` hätte eine fremde Ressource abgelehnt.
- Die MCP-Anfragen an `/dashboard` scheiterten mit 403 (CSRF). claude.ai meldete „Server antwortet
  nicht“.

claude.ai prüft also nicht streng, ob die eingetragene URL und die Ressource im Token
übereinstimmen. Auf die Adresse in der Browserzeile oder nur auf die Domain verfallen Lehrkräfte
leicht.

## Entscheidung

1. Auf dem **Share-Host** gelten vier Ersatzadressen: `/`, `/mcp`, `/dashboard` und `/einstellungen`.
   Auf dem Pages-Host gibt es keine.
2. Eine Anfrage an eine Ersatzadresse geht nur dann an den MCP-Endpunkt, wenn **alle** Bedingungen
   zutreffen: die Methode ist `POST`, der Medientyp ist `application/json`, und die Adresse ist eine
   der vier. Alle anderen Anfragen an diese Pfade, also `GET`, Formulare und Anfragen von htmx,
   laufen unverändert weiter.
3. Eine ASGI-Middleware leitet solche Anfragen **intern** auf `/api/v1/mcp` um, vor der
   CSRF-Prüfung. Es gibt keine HTTP-Weiterleitung, weil Clients einen `POST` mit Token nicht
   verlässlich weiterleiten. Der ursprüngliche Pfad steht in `scope["state"]["mcp_alias"]`.
4. Danach gilt alles aus ADR 0007 unverändert: Origin-Prüfung, Schalter, Recht `tokens.mcp`,
   Drosselung, Größengrenze, Ablehnung von Cookie-Sitzungen, 401 mit `WWW-Authenticate`. Die
   Ressource bleibt **eine einzige**, nämlich `/api/v1/mcp`. Weil der Pfad umgeschrieben ist, passt
   ein daran gebundenes Token auch zu den Ersatzadressen.
5. `check_resource`, der Code-Tausch und der Refresh nehmen (über `canonical_resource`) auch die vier Ersatzadressen als `resource` an und speichert
   sie als die kanonische Ressource. Das deckt Clients ab, die die eingetragene URL als `resource`
   mitschicken.
6. Bei einer Anfrage über eine Ersatzadresse hängt der Server an `instructions` den Satz:
   „Die richtige Adresse ist https://<share_host>/api/v1/mcp.“ Dazu schreibt er einen Eintrag ins
   Protokoll (`mcp.alias_used`, ohne Inhalt), damit die Administration sieht, wie oft das vorkommt.
7. Keine Ersatzadresse berührt `/p/…` oder `/f/…`.

## Folgen

- Lehrkräfte, die die Adresse aus der Browserzeile oder nur die Domain eintragen, werden trotzdem
  verbunden.
- Clients, die streng nach RFC 9728 prüfen, ob die eingetragene URL zur `resource` passt, lehnen die
  Ersatzadresse weiterhin ab. Für sie bleibt nur die richtige Adresse.
- Mehr Pfade nehmen Bearer-Tokens an. Das Risiko ist klein, denn die Weiche greift nur bei JSON-POST,
  und danach gelten alle Prüfungen von `/api/v1/mcp`.
- Neue Routen auf `/`, `/mcp`, `/dashboard` oder `/einstellungen`, die JSON per `POST` erwarten,
  sind damit ausgeschlossen. Ein Test hält das fest.

## Verworfen

- **HTTP-Weiterleitung (307/308):** Ob claude.ai einem `POST` mit `Authorization` über eine
  Weiterleitung folgt, ist offen. Viele Clients lassen den Kopf beim Weiterleiten weg.
- **Je Ersatzadresse eine eigene Ressource mit eigenen Metadaten:** Das ist sauberer nach RFC 9728,
  braucht aber vier Ressourcen, mehr Code und mehr Tests. claude.ai braucht das nach dem Vorfall
  nicht. Der Weg bleibt offen, falls die Probe etwas anderes zeigt.
- **Nur ein Fehlertext:** Ob claude.ai die Meldung anzeigt, ist offen. Die Lehrkraft hätte nichts
  davon.

## Probe vor dem Release

Auf der Test-Instanz wird mit claude.ai jede Ersatzadresse einmal eingetragen: verbinden, Seiten
auflisten, trennen. Danach wird dasselbe mit `/api/v1/mcp` geprüft, damit klar ist, dass sich am
normalen Weg nichts geändert hat. Scheitert eine Ersatzadresse, fällt sie vor dem Release weg.

**Abweichung (2026-12-15):** Die Test-Instanz ist nur über Tailscale erreichbar, claude.ai
kommt dort nicht hin. `deploy.sh` nimmt nur Tags auf `main`, ein Zweig-Stand ließe sich auf einer
öffentlichen Instanz nur an Sicherung und Rücknahme vorbei einspielen. Deshalb erscheint 0.36.0
regulär, kommt zuerst **nur auf eine öffentliche Schul-Instanz**, und die Probe läuft dort. Scheitert eine
Ersatzadresse, fällt sie in 0.36.1 weg; die übrigen Instanzen folgen erst nach der Probe. Das Risiko
ist klein: Die Ersatzadressen greifen nur bei JSON-POSTs, die vorher mit 403 abgewiesen wurden.

**Ergebnis (2026-12-15):** Der Maintainer hat dort mit v0.36.0 jede Ersatzadresse und
`/api/v1/mcp` in claude.ai geprüft: verbinden, Seiten auflisten, trennen. Alles klappte, keine
Ersatzadresse fällt weg. Danach kam 0.36.0 am selben Tag auch auf die übrigen Instanzen.
