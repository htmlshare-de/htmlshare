"""``POST /render-url`` mit echtem Chromium (Linksammlung).

Fremde Adressen: Jeder Abruf läuft durch den Netzfilter — auch der erste und
jede Weiterleitung. Geprüft werden Sperren, Bildschirmfoto, Titel, Bild der
Seite, Favicon, Größen- und Zeitgrenze.
"""
from __future__ import annotations

import base64
import io
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from PIL import Image

import netfilter
from conftest import TOKEN

import main


def _png(color, size=(64, 64)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


OG = _png((200, 0, 0), (1200, 630))
ICON = _png((0, 0, 200), (32, 32))
FAVICON = _png((0, 200, 0), (16, 16))

_PAGE = """<!doctype html><html><head><title>  Meine
  Testseite </title>
<meta property="og:image" content="/og.png">
<link rel="shortcut icon" href="/icon.png">
<link rel="stylesheet" href="http://intern.example:{port}/geheim.css">
</head><body style="background:rgb(10,120,30)"><h1>Hallo</h1>
<img src="http://intern.example:{port}/geheim.png">
<script>fetch('/nachgeladen').catch(() => 0);</script>
</body></html>"""

_PLAIN = """<!doctype html><html><head><title>Ohne Extras</title>
<meta property="og:image" content="{image}"></head>
<body style="background:rgb(40,40,200)">x</body></html>"""


class _Site(BaseHTTPRequestHandler):
    seen: list[tuple[str, dict]] = []

    def _send(self, status, ctype, body: bytes, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Set-Cookie", "sid=geheim; Path=/")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass  # Renderer hat wegen der Größengrenze aufgelegt

    def do_GET(self):  # noqa: N802
        type(self).seen.append((self.path, {k.lower(): v for k, v in self.headers.items()}))
        port = self.server.server_address[1]
        html = "text/html; charset=utf-8"
        if self.path == "/":
            return self._send(200, html, _PAGE.format(port=port).encode())
        if self.path == "/og.png":
            return self._send(200, "image/png", OG)
        if self.path == "/icon.png":
            return self._send(200, "image/png", ICON)
        if self.path == "/favicon.ico":
            return self._send(200, "image/x-icon", FAVICON)
        if self.path == "/weiter":
            return self._send(302, html, b"", [("Location", "/unterseite/")])
        if self.path == "/unterseite/":
            return self._send(200, html, _PLAIN.format(image="bild.png").encode())
        if self.path == "/unterseite/bild.png":
            return self._send(200, "image/png", OG)
        if self.path == "/nach-innen":
            return self._send(302, html, b"", [("Location", "http://127.0.0.2:1/geheim")])
        if self.path == "/fehlt":
            return self._send(404, html, b"<title>Nicht gefunden</title>weg")
        if self.path == "/gross":
            return self._send(200, html, _PLAIN.format(image="/riesig.png").encode())
        if self.path == "/riesig.png":
            return self._send(200, "image/png", b"x" * (main.SITE_IMAGE_MAX_BYTES + 1024))
        if self.path == "/svg":
            return self._send(200, html, _PLAIN.format(image="/bild.svg").encode())
        if self.path == "/bild.svg":
            return self._send(200, "image/svg+xml", b"<svg xmlns='http://www.w3.org/2000/svg'/>")
        if self.path == "/direkt.png":
            return self._send(200, "image/png", OG)
        if self.path == "/datei.pdf":
            return self._send(200, "application/pdf", b"%PDF-1.4 leer")
        if self.path == "/langsam":
            time.sleep(netfilter.FETCH_TIMEOUT + 3)
            return self._send(200, html, b"zu spaet")
        return self._send(404, "text/plain", b"nichts")

    def log_message(self, *args):
        pass


@pytest.fixture
def site(monkeypatch):
    """Test-Seite unter ``http://seite.example:<port>``; liefert ``(basis, treffer)``.

    Nur 127.0.0.1 gilt als „öffentlich“; ``intern.example`` löst auf eine
    private Adresse auf und muss gesperrt bleiben.
    """
    _Site.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Site)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(netfilter, "ip_allowed", lambda ip: str(ip) == "127.0.0.1")

    async def fake_lookup(host, port):
        return ["127.0.0.1"] if host == "seite.example" else ["10.0.0.5"]

    monkeypatch.setattr(netfilter, "_lookup", fake_lookup)
    yield f"http://seite.example:{server.server_address[1]}", _Site.seen
    server.shutdown()


def _fetch(client, url: str):
    return client.post("/render-url", json={"url": url}, headers=TOKEN)


def _image(value: str) -> Image.Image:
    return Image.open(io.BytesIO(base64.b64decode(value))).convert("RGB")


def _paths(seen) -> list[str]:
    return [path for path, _ in seen]


# --- Sperren ------------------------------------------------------------------

def test_token_required(client):
    assert client.post("/render-url", json={"url": "https://example.org/"}).status_code == 401
    r = client.post("/render-url", json={"url": "https://example.org/"},
                    headers={"X-Renderer-Token": "falsch"})
    assert r.status_code == 401 and r.json()["error"]["code"] == "UNAUTHORIZED"


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/", "http://localhost/", "http://[::1]/", "http://10.0.0.1/x",
        "http://192.168.100.20/", "http://169.254.169.254/latest/meta-data/",
        "http://100.64.0.1/", "http://2130706433/", "http://user:pw@example.com/",
    ],
)
def test_internal_targets_rejected(client, url):
    r = _fetch(client, url)
    assert r.status_code == 422, (url, r.text)
    assert r.json()["error"]["code"] == "URL_BLOCKED"


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://example.com/x", "javascript:alert(1)", "about:blank"]
)
def test_other_schemes_rejected(client, url):
    assert _fetch(client, url).status_code == 422


def test_name_resolving_inward_rejected(client, site):
    base, seen = site
    r = _fetch(client, base.replace("seite.example", "intern.example") + "/")
    assert r.status_code == 422 and r.json()["error"]["code"] == "URL_BLOCKED"
    assert seen == []


def test_redirect_inward_rejected(client, site):
    base, seen = site
    r = _fetch(client, f"{base}/nach-innen")
    assert r.status_code == 422 and r.json()["error"]["code"] == "URL_BLOCKED"
    assert _paths(seen) == ["/nach-innen"]


# --- Abbilden -----------------------------------------------------------------

def test_page_with_title_image_and_icon(client, site):
    base, seen = site
    r = _fetch(client, f"{base}/")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == 200 and data["final_url"] == f"{base}/"
    assert data["title"] == "Meine Testseite"

    shot = _image(data["screenshot"])
    assert shot.size == (1280, 720)
    assert shot.getpixel((900, 500)) == (10, 120, 30)
    assert _image(data["site_image"]).size == (1200, 630)
    assert _image(data["icon"]).getpixel((5, 5)) == (0, 0, 200)  # das Icon der Seite, nicht /favicon.ico

    paths = _paths(seen)
    assert {"/", "/og.png", "/icon.png", "/nachgeladen"} <= set(paths)
    # Ziele im internen Netz erreicht weder die Seite noch der Renderer.
    assert not [p for p in paths if "geheim" in p]
    # Keine Cookies, kein Referer — auch nicht nach ``Set-Cookie`` der ersten Antwort.
    for path, headers in seen:
        assert "cookie" not in headers and "referer" not in headers, path
        assert headers["host"] == base.removeprefix("http://")


def test_redirect_is_followed_and_relative_paths_fit(client, site):
    base, seen = site
    r = _fetch(client, f"{base}/weiter")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["final_url"] == f"{base}/unterseite/" and data["title"] == "Ohne Extras"
    assert _image(data["screenshot"]).getpixel((900, 500)) == (40, 40, 200)
    # ``bild.png`` löst sich gegen die Zieladresse auf, nicht gegen ``/weiter``.
    assert "/unterseite/bild.png" in _paths(seen)
    assert _image(data["site_image"]).size == (1200, 630)
    assert _image(data["icon"]).getpixel((5, 5)) == (0, 200, 0)  # Rückfall auf /favicon.ico


def test_not_found_gives_no_screenshot(client, site):
    base, _ = site
    r = _fetch(client, f"{base}/fehlt")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["status"] == 404
    assert (data["screenshot"], data["site_image"], data["icon"], data["title"]) == (None,) * 4


def test_oversized_and_svg_images_are_dropped(client, site):
    base, _ = site
    for path in ("/gross", "/svg"):
        r = _fetch(client, f"{base}{path}")
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["site_image"] is None, path
        assert data["screenshot"] is not None and data["icon"] is not None, path


def test_direct_image_and_download(client, site):
    base, _ = site
    data = _fetch(client, f"{base}/direkt.png").json()
    assert data["screenshot"] is None and _image(data["site_image"]).size == (1200, 630)
    data = _fetch(client, f"{base}/datei.pdf").json()
    assert (data["screenshot"], data["site_image"]) == (None, None)
    assert _image(data["icon"]).getpixel((5, 5)) == (0, 200, 0)


def test_slow_target_gives_up_and_recovers(client, site):
    base, _ = site
    started = time.monotonic()
    r = _fetch(client, f"{base}/langsam")
    # Der einzelne Abruf hat seine eigene Zeitgrenze: Das Ziel gilt als nicht abrufbar.
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "URL_BLOCKED"
    assert time.monotonic() - started < main.TOTAL_TIMEOUT_S
    ok = _fetch(client, f"{base}/")
    assert ok.status_code == 200 and ok.json()["screenshot"]
