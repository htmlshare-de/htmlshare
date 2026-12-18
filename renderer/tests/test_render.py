"""Renderer mit echtem Chromium: Bild, Bündel, Pfade, Netzsperren, Zeitgrenze."""
from __future__ import annotations

import io
import time

from PIL import Image

import netfilter
from conftest import TOKEN


def _render(client, rel_dir: str, entry: str = "index.html"):
    return client.post("/render", json={"dir": rel_dir, "entry": entry}, headers=TOKEN)


def _pixel(png: bytes, xy=(900, 500)) -> tuple[int, int, int]:
    # Weit weg von Text und Rahmen oben links.
    return Image.open(io.BytesIO(png)).convert("RGB").getpixel(xy)


def test_simple_page(client, make_page):
    rel = make_page({"index.html": "<body style='background:rgb(0,128,0)'><h1>Hallo</h1>"})
    r = _render(client, rel)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/png"
    image = Image.open(io.BytesIO(r.content))
    assert image.size == (1280, 720)
    assert _pixel(r.content) == (0, 128, 0)


def test_bundle_relative_assets(client, make_page):
    rel = make_page({
        "index.html": "<link rel='stylesheet' href='assets/style.css'><p>Bündel</p>",
        "assets/style.css": "body { background: rgb(255, 0, 0); }",
    })
    r = _render(client, rel)
    assert r.status_code == 200, r.text
    assert _pixel(r.content) == (255, 0, 0)


def test_wrong_token(client, make_page):
    rel = make_page({"index.html": "x"})
    assert client.post("/render", json={"dir": rel, "entry": "index.html"}).status_code == 401
    r = client.post("/render", json={"dir": rel, "entry": "index.html"},
                    headers={"X-Renderer-Token": "falsch"})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


def test_invalid_paths(client, make_page):
    rel = make_page({"index.html": "x"})
    uuid_part = rel.split("/")[0]
    for bad_dir in ("../etc", "/etc", f"{uuid_part}/v1/..", f"{uuid_part}/../x/v1", "abc/v1", uuid_part):
        assert _render(client, bad_dir).status_code == 422, bad_dir
    for bad_entry in ("../../../etc/passwd", "/etc/passwd", "fehlt.html", "../v1/../../x"):
        assert _render(client, rel, bad_entry).status_code == 422, bad_entry


def test_page_cannot_read_outside_version_dir(client, make_page):
    # Nachbar-Datei eine Ebene höher; die Seite färbt sich grün, wenn sie drankommt.
    script = """
    <body style="background:rgb(255,255,255)"><script>
    Promise.all(['/..%2fgeheim.txt', '/%2e%2e/geheim.txt', '../geheim.txt'].map(
      u => fetch(u).then(r => r.ok).catch(() => false)
    )).then(ok => { if (ok.some(Boolean)) document.body.style.background = 'rgb(0,255,0)'; });
    </script>
    """
    rel = make_page({"index.html": script, "../geheim.txt": "geheim"})
    r = _render(client, rel)
    assert r.status_code == 200, r.text
    assert _pixel(r.content) == (255, 255, 255)


def _network_page(port: int) -> str:
    return f"""
    <body style="background:rgb(255,255,255)">
    <link rel="stylesheet" href="http://127.0.0.1:{port}/style.css">
    <img src="http://localhost:{port}/bild.png">
    <iframe src="http://127.0.0.1:{port}/rahmen"></iframe>
    <script>
      fetch('http://127.0.0.1:{port}/fetch').catch(() => 0);
      fetch('http://127.0.0.1:{port}/post', {{method: 'POST', body: 'x'}}).catch(() => 0);
      try {{ new WebSocket('ws://127.0.0.1:{port}/ws'); }} catch (e) {{}}
      navigator.sendBeacon && navigator.sendBeacon('http://127.0.0.1:{port}/beacon', 'x');
    </script>
    """


def test_internal_targets_blocked(client, make_page, recorder):
    port, hits = recorder
    r = _render(client, make_page({"index.html": _network_page(port)}))
    assert r.status_code == 200, r.text
    assert hits == []
    assert _pixel(r.content) == (255, 255, 255)


def test_external_targets_allowed(client, make_page, recorder, monkeypatch):
    # „Öffentlich“ ist hier der Test-Server: Adressprüfung für 127.0.0.1 öffnen.
    monkeypatch.setattr(netfilter, "ip_allowed", lambda ip: str(ip) == "127.0.0.1")
    port, hits = recorder
    r = _render(client, make_page({"index.html": _network_page(port)}))
    assert r.status_code == 200, r.text
    assert "/style.css" in hits and "/fetch" in hits
    # POST, WebSocket und Beacon erreichen den Server trotzdem nie.
    assert not {"/post", "/ws", "/beacon"} & set(hits)
    assert _pixel(r.content) == (0, 0, 255)


def test_dialogs_popups_downloads_do_not_hang(client, make_page):
    page = """
    <body style="background:rgb(10,20,30)">
    <a id="dl" href="data:application/octet-stream;base64,AAAA" download="x.bin">dl</a>
    <script>
      window.open('about:blank'); window.open('http://vorschau.invalid/index.html');
      document.getElementById('dl').click();
      alert('hallo'); confirm('wirklich?'); prompt('name?');
    </script>
    """
    started = time.monotonic()
    r = _render(client, make_page({"index.html": page}))
    assert r.status_code == 200, r.text
    assert time.monotonic() - started < 15
    assert _pixel(r.content) == (10, 20, 30)


def test_endless_loop_times_out_and_recovers(client, make_page):
    started = time.monotonic()
    r = _render(client, make_page({"index.html": "<script>while (true) {}</script>"}))
    assert r.status_code == 504, r.text
    assert r.json()["error"]["code"] == "RENDER_TIMEOUT"
    assert time.monotonic() - started < 30
    ok = _render(client, make_page({"index.html": "<body style='background:rgb(1,2,3)'>"}))
    assert ok.status_code == 200, ok.text
    assert _pixel(ok.content) == (1, 2, 3)


def test_svg_entry(client, make_page):
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' width='1280' height='720'>"
           "<rect width='100%' height='100%' fill='rgb(200,100,0)'/></svg>")
    r = _render(client, make_page({"bild.svg": svg}), "bild.svg")
    assert r.status_code == 200, r.text
    assert _pixel(r.content) == (200, 100, 0)


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}
