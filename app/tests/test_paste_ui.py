"""HTML-Code einfügen (Paste statt Datei) im Dashboard.

Das Frontend macht aus dem eingefügten Code eine ``index.html`` und nutzt
die bestehenden Upload-Endpunkte — es gibt keinen eigenen Backend-Pfad.
Diese Tests sichern die Verdrahtung im Markup und dass der vom Frontend
erzeugte Request (inkl. eingebettetem Fragment mit Umlauten) sauber durchläuft.
"""
from __future__ import annotations

import io
import re

WRAPPED_FRAGMENT = (
    '<!DOCTYPE html>\n<html lang="de">\n<head>\n<meta charset="utf-8">\n'
    '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
    "<title>Grüße</title>\n</head>\n<body>\n<h1>Grüße aus Köln</h1>\n</body>\n</html>\n"
).encode("utf-8")


def test_dashboard_has_paste_entry_points(client, completed_setup):
    r = client.get("/dashboard")
    assert r.status_code == 200, r.text
    html = r.text
    # Globaler Strg+V-Listener
    assert '@paste.window="onGlobalPaste($event)"' in html
    # Button + Link in der Ablagezone öffnen das Modal
    assert html.count('openPaste()') >= 2
    # Kachel-Dropdown: neue Version aus Code
    assert 'openPaste(p)' in html
    # Vorschau-iframe ohne allow-same-origin
    sandboxes = re.findall(r'sandbox="([^"]*)"', html)
    assert "allow-scripts" in sandboxes
    assert not any("allow-same-origin" in s for s in sandboxes)
    # Upload-Limit für die Größenanzeige
    assert "window.MAX_UPLOAD_MB" in html


def test_pasted_code_creates_page(client, completed_setup):
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(WRAPPED_FRAGMENT), "text/html")},
        data={"title": "Grüße", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    assert page["title"] == "Grüße"
    assert page["active_version"] == 1


def test_pasted_code_as_new_version(client, completed_setup):
    pid = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>v1</h1>"), "text/html")},
        data={"title": "Demo", "is_public": "true"},
    ).json()["data"]["id"]
    r = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(WRAPPED_FRAGMENT), "text/html")},
    )
    assert r.status_code in (200, 201), r.text
    assert client.get(f"/api/v1/pages/{pid}").json()["data"]["active_version"] == 2
