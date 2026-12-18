"""Netzfilter ohne Browser: Adressprüfung, Schema, Methode, Weiterleitungen."""
from __future__ import annotations

import asyncio
import ipaddress
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import netfilter


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "10.1.2.3", "172.16.5.5", "172.31.255.1", "192.168.100.10",
        "169.254.169.254", "100.64.34.3", "0.0.0.0", "224.0.0.1",
        "::1", "fe80::1", "fc00::1", "fd12:3456::1", "::ffff:127.0.0.1", "::ffff:10.0.0.1",
    ],
)
def test_internal_addresses_blocked(address):
    assert netfilter.ip_allowed(ipaddress.ip_address(address)) is False


@pytest.mark.parametrize("address", ["1.1.1.1", "93.184.216.34", "2606:4700:4700::1111"])
def test_public_addresses_allowed(address):
    assert netfilter.ip_allowed(ipaddress.ip_address(address)) is True


def _fetch(method: str, url: str):
    async def run():
        client = netfilter.new_client()
        try:
            return await netfilter.fetch_external(client, method, url, {})
        finally:
            await client.aclose()

    return asyncio.run(run())


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/", "http://localhost/", "http://[::1]/", "http://169.254.169.254/latest",
        "http://100.64.0.1/", "http://192.168.0.1:8080/x", "file:///etc/passwd",
        "ftp://example.com/x", "http://user:pw@example.com/", "http://2130706433/",
    ],
)
def test_blocked_urls(url):
    with pytest.raises(netfilter.Blocked):
        _fetch("GET", url)


def test_post_blocked():
    with pytest.raises(netfilter.Blocked):
        _fetch("POST", "http://example.com/")


def test_name_resolving_to_private_address_blocked(monkeypatch):
    async def fake_lookup(host, port):
        return ["93.184.216.34", "10.0.0.5"]  # ein interner Eintrag reicht

    monkeypatch.setattr(netfilter, "_lookup", fake_lookup)
    with pytest.raises(netfilter.Blocked):
        _fetch("GET", "http://gemischt.example/")


class _Handler(BaseHTTPRequestHandler):
    seen: list[tuple[str, dict]] = []

    def do_GET(self):  # noqa: N802
        type(self).seen.append((self.path, dict(self.headers)))
        if self.path == "/redirect-inside":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.2:1/geheim")
            self.end_headers()
            return
        if self.path == "/big":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"x" * (netfilter.MAX_BODY_BYTES + 1024))
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Set-Cookie", "sid=1")
        self.end_headers()
        self.wfile.write(b"hallo")

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server(monkeypatch):
    """Test-Server auf 127.0.0.1; nur genau diese Adresse gilt als „öffentlich“."""
    _Handler.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(
        netfilter, "ip_allowed", lambda ip: str(ip) == "127.0.0.1"
    )

    async def fake_lookup(host, port):
        return ["127.0.0.1"]

    monkeypatch.setattr(netfilter, "_lookup", fake_lookup)
    yield server.server_address[1]
    server.shutdown()


def test_allowed_fetch_strips_private_headers(local_server):
    async def run():
        client = netfilter.new_client()
        try:
            return await netfilter.fetch_external(
                client, "GET", f"http://oeffentlich.example:{local_server}/ok",
                {"cookie": "a=b", "authorization": "x", "referer": "http://vorschau.invalid/",
                 "accept": "text/plain"},
            )
        finally:
            await client.aclose()

    fetched = asyncio.run(run())
    assert fetched.status == 200 and fetched.body == b"hallo"
    assert "set-cookie" not in {k.lower() for k in fetched.headers}
    path, headers = _Handler.seen[-1]
    lowered = {k.lower(): v for k, v in headers.items()}
    assert path == "/ok"
    assert lowered["host"] == f"oeffentlich.example:{local_server}"
    assert lowered["accept"] == "text/plain"
    assert not {"cookie", "authorization", "referer"} & set(lowered)


def test_redirect_to_internal_target_blocked(local_server):
    with pytest.raises(netfilter.Blocked):
        _fetch("GET", f"http://oeffentlich.example:{local_server}/redirect-inside")
    assert [p for p, _ in _Handler.seen] == ["/redirect-inside"]


def test_oversized_response_blocked(local_server):
    with pytest.raises(netfilter.Blocked):
        _fetch("GET", f"http://oeffentlich.example:{local_server}/big")
