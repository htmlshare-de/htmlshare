# Browser-Test „Eingaben speichern“

`responses_e2e.py` prüft das eingefügte Skript `app/static/js/htmlshare-data.js`
an echten Seiten in einem echten Browser: Klicks mitschreiben und abspielen,
Zufall je Kind, Vorspulen von Wartezeiten, Neu-starten-Knöpfe, Meldefenster,
Felder ohne Namen, Lehrkraft-Ansicht. pytest kann das nicht.

Die Beispielseiten liegen in `pages/`. `berta.html` ist die Seite, an der das
Problem im ersten Praxistest auffiel (ADR 0005).

## Voraussetzungen

- Ein **Test-Stack** (nie die Produktion) mit `share_host=localhost` und
  `pages_host=127.0.0.1`, erreichbar auf Port 8041 des Docker-Hosts.
- Das Image `htmlshare-renderer` (bringt Playwright und Chromium mit).

## Aufruf auf dem Docker-Host

```bash
cd /opt/docker/htmlshare-test
E2E=$(docker compose exec -T -e PYTHONPATH=/app app python - < scripts/e2e/prep.py | grep '^E2E ' | cut -c5-)
docker run --rm --network host --entrypoint python   -e E2E_JSON="$E2E" -v "$PWD/scripts/e2e:/e2e:ro"   htmlshare-renderer:latest /e2e/responses_e2e.py
```

`prep.py` läuft dabei im App-Container (über die Standardeingabe). Es setzt für
das Admin-Konto des Test-Stacks ein frisches Zufallspasswort und weigert sich,
wenn `share_host` nicht `localhost` ist.

Anderer Browser: `-e E2E_BROWSER=webkit` (Safari-Technik) oder `firefox`.

Einzelne Fälle: Stichwort anhängen, z. B. `… /e2e/responses_e2e.py Berta`.

Der Test legt bei jedem Lauf neue Seiten „E2E …“ im Test-Stack an.
