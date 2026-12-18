"""Geprüfte Abrufe an frei eintragbare Adressen (Plan

Ohne Netz: Namensauflösung und der eigentliche Abruf sind ersetzt. Geprüft
wird, **welche** Ziele überhaupt abgerufen würden.
"""
from __future__ import annotations

import httpx
import pytest

from app.services import oidc, safe_fetch

PUBLIC = "93.184.216.34"


@pytest.fixture
def net(monkeypatch):
    """DNS-Tabelle und Antworten je URL; merkt sich, was abgerufen wurde."""
    state = {"dns": {}, "responses": {}, "calls": []}

    def resolve(host, port):
        if host not in state["dns"]:
            raise safe_fetch.UnsafeTarget(f"Der Name {host} lässt sich nicht auflösen.")
        return list(state["dns"][host])

    def send(method, url, host, ip, timeout, **kwargs):
        state["calls"].append((method, url, ip))
        status, headers, body = state["responses"].get(url, (404, {}, b""))
        return httpx.Response(status, headers=headers, content=body,
                              request=httpx.Request(method, url))

    monkeypatch.setattr(safe_fetch, "_resolve", resolve)
    monkeypatch.setattr(safe_fetch, "_send", send)
    monkeypatch.setattr(safe_fetch, "internal_hosts", lambda: frozenset())
    return state


# --- Adressen -----------------------------------------------------------------------


@pytest.mark.parametrize("ip", [
    "127.0.0.1", "10.0.0.5", "172.16.3.4", "192.168.100.20", "169.254.169.254",
    "100.64.34.3", "0.0.0.0", "224.0.0.1", "::1", "fe80::1", "fc00::1",
    "::ffff:192.168.100.20", "192.0.2.1",
])
def test_internal_addresses_are_not_public(ip):
    assert not safe_fetch.is_public_ip(ip)


@pytest.mark.parametrize("ip", [PUBLIC, "8.8.8.8", "2606:4700:4700::1111"])
def test_public_addresses(ip):
    assert safe_fetch.is_public_ip(ip)


def test_public_host_passes_and_pins_address(net):
    net["dns"]["iserv.schule.example"] = [PUBLIC]
    assert safe_fetch.check("https://iserv.schule.example/x") == ("iserv.schule.example", 443, PUBLIC)


@pytest.mark.parametrize("url", [
    "https://127.0.0.1/", "https://192.168.100.20/", "https://[::1]/",
    "https://169.254.169.254/latest/meta-data", "https://100.64.34.3/",
])
def test_ip_literals_into_internal_net_rejected(net, url):
    with pytest.raises(safe_fetch.UnsafeTarget):
        safe_fetch.check(url)


def test_hostname_resolving_to_internal_rejected(net):
    net["dns"]["intern.example"] = ["10.1.2.3"]
    with pytest.raises(safe_fetch.UnsafeTarget) as exc:
        safe_fetch.check("https://intern.example/")
    assert "internes Netz" in str(exc.value)


def test_any_internal_address_among_several_rejects(net):
    net["dns"]["gemischt.example"] = [PUBLIC, "192.168.0.9"]
    with pytest.raises(safe_fetch.UnsafeTarget):
        safe_fetch.check("https://gemischt.example/")


@pytest.mark.parametrize("url", [
    "http://iserv.schule.example/", "ftp://iserv.schule.example/",
    "https://iserv.schule.example:8443/", "https://user:pw@iserv.schule.example/",
    "http://localhost/", "https:///pfad",
])
def test_scheme_port_and_userinfo_rejected(net, url):
    net["dns"]["iserv.schule.example"] = [PUBLIC]
    net["dns"]["localhost"] = ["127.0.0.1"]
    with pytest.raises(safe_fetch.UnsafeTarget):
        safe_fetch.check(url)


# --- Ausnahmeliste ------------------------------------------------------------------


def test_exempt_host_skips_address_check_only_for_that_host(net):
    allowed = frozenset({"iserv.intern.example"})
    assert safe_fetch.check("https://iserv.intern.example/", allowed) == ("iserv.intern.example", 443, None)
    assert safe_fetch.check("http://iserv.intern.example:8080/", allowed)[1] == 8080
    net["dns"]["anderer.intern.example"] = ["10.0.0.9"]
    with pytest.raises(safe_fetch.UnsafeTarget):
        safe_fetch.check("https://anderer.intern.example/", allowed)


def test_parse_and_clean_hosts():
    raw = "IServ.Intern.Example\n\n# Kommentar\n10.0.0.5  # alter Server\n"
    assert safe_fetch.parse_hosts(raw) == {"iserv.intern.example", "10.0.0.5"}
    assert safe_fetch.clean_hosts(raw) == "10.0.0.5\niserv.intern.example"
    with pytest.raises(ValueError):
        safe_fetch.clean_hosts("https://iserv.intern.example/")


# --- Weiterleitungen ----------------------------------------------------------------


def test_redirect_to_internal_address_is_not_followed(net):
    net["dns"]["iserv.schule.example"] = [PUBLIC]
    net["responses"]["https://iserv.schule.example/a"] = (302, {"location": "https://192.168.100.20/admin"}, b"")
    with pytest.raises(safe_fetch.UnsafeTarget):
        safe_fetch.get("https://iserv.schule.example/a")
    assert [c[1] for c in net["calls"]] == ["https://iserv.schule.example/a"]


def test_redirect_to_public_address_is_followed(net):
    net["dns"]["iserv.schule.example"] = [PUBLIC]
    net["dns"]["sso.schule.example"] = ["8.8.8.8"]
    net["responses"]["https://iserv.schule.example/a"] = (301, {"location": "https://sso.schule.example/b"}, b"")
    net["responses"]["https://sso.schule.example/b"] = (200, {}, b"ok")
    assert safe_fetch.get("https://iserv.schule.example/a").text == "ok"
    assert net["calls"][-1] == ("GET", "https://sso.schule.example/b", "8.8.8.8")


def test_too_many_redirects(net):
    net["dns"]["iserv.schule.example"] = [PUBLIC]
    net["responses"]["https://iserv.schule.example/a"] = (302, {"location": "/a"}, b"")
    with pytest.raises(safe_fetch.UnsafeTarget):
        safe_fetch.get("https://iserv.schule.example/a")
    assert len(net["calls"]) == safe_fetch.MAX_REDIRECTS + 1


def test_post_is_never_redirected(net):
    net["dns"]["iserv.schule.example"] = [PUBLIC]
    net["responses"]["https://iserv.schule.example/token"] = (307, {"location": "https://192.168.100.20/"}, b"")
    assert safe_fetch.post("https://iserv.schule.example/token").status_code == 307
    assert len(net["calls"]) == 1


# --- OIDC nutzt die Prüfung für alle Abrufe -----------------------------------------


def test_discovery_rejects_internal_issuer(net):
    oidc.reset_cache()
    with pytest.raises(oidc.OidcError) as exc:
        oidc.discovery("https://192.168.100.20")
    assert "internes Netz" in str(exc.value)
    assert net["calls"] == []


def test_exchange_rejects_internal_token_endpoint(net, monkeypatch):
    """Die Endpunkte aus der Discovery-Antwort werden genauso geprüft."""
    monkeypatch.setattr(oidc, "discovery", lambda issuer, force=False: {
        "authorization_endpoint": "https://iserv.schule.example/auth",
        "token_endpoint": "https://10.0.0.5/token",
    })
    with pytest.raises(oidc.OidcError):
        oidc.exchange_code(issuer="https://iserv.schule.example", client_id="c",
                           client_secret="s", redirect_uri="https://x/cb", code="c", verifier="v")
    assert net["calls"] == []


def test_jwks_is_fetched_through_safe_fetch(net):
    with pytest.raises(oidc.OidcError):
        oidc._signing_key("https://10.0.0.5/jwks", "a.b.c")
    assert net["calls"] == []


def test_no_unchecked_http_calls_left_in_oidc():
    import inspect

    src = inspect.getsource(oidc)
    assert "httpx.get(" not in src and "httpx.post(" not in src
    assert "PyJWKClient(" not in src


def test_decoded_body_drops_encoding_headers(monkeypatch):
    """Der echte Abruf entpackt schon — die Kopfzeile darf nicht stehen bleiben."""
    import gzip

    def handler(request):
        assert request.headers["host"] == "iserv.schule.example"
        return httpx.Response(200, headers={"content-encoding": "gzip"},
                              content=gzip.compress(b'{"ok": true}'))

    real_client = httpx.Client
    monkeypatch.setattr(
        safe_fetch.httpx, "Client",
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw),
    )
    monkeypatch.setattr(safe_fetch, "_resolve", lambda host, port: [PUBLIC])
    monkeypatch.setattr(safe_fetch, "internal_hosts", lambda: frozenset())
    resp = safe_fetch.get("https://iserv.schule.example/.well-known/openid-configuration")
    assert resp.json() == {"ok": True}
    assert "content-encoding" not in resp.headers
