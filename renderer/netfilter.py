"""Netzfilter des Renderers: externe Abrufe ja, interne Ziele nein.

Chromium hat selbst keinen Netzweg (toter Proxy, siehe ``main.py``). Jede
Anfrage einer Seite landet hier und wird vom Renderer-Prozess beantwortet:

1. nur ``http``/``https``, nur ``GET``/``HEAD``;
2. der Hostname wird **hier** aufgelöst, alle Adressen müssen öffentlich
   sein (``ipaddress.is_global`` — schließt private Netze, Loopback,
   Link-Local, 100.64/10 und die IPv6-Gegenstücke aus);
3. verbunden wird genau zu der geprüften Adresse (TLS mit dem echten
   Hostnamen) — zwischen Prüfung und Abruf greift kein DNS-Trick;
4. Weiterleitungen folgt der Filter selbst, jede Station wird neu geprüft.

"""
from __future__ import annotations

import asyncio
import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

import httpx

MAX_REDIRECTS = 5
MAX_BODY_BYTES = 5 * 1024 * 1024
FETCH_TIMEOUT = 5.0

# Vom Browser übernommene Kopfzeilen. Bewusst ohne Cookie, Authorization
# und Referer — nach außen geht nichts, was die Seite oder den Server verrät.
_FORWARD_REQUEST_HEADERS = ("accept", "accept-language", "user-agent", "origin")
# Antwort-Kopfzeilen, die nach dem Entpacken durch httpx nicht mehr stimmen
# oder im Browser nichts zu suchen haben.
_DROP_RESPONSE_HEADERS = {
    "content-encoding", "content-length", "transfer-encoding", "connection",
    "keep-alive", "set-cookie", "set-cookie2", "alt-svc",
}


class Blocked(Exception):
    """Anfrage wird nicht ausgeführt (Ziel, Schema, Methode oder Grenze)."""


@dataclass
class Fetched:
    status: int
    headers: dict[str, str]
    body: bytes


def ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Nur öffentlich erreichbare Adressen."""
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None:
        ip = mapped
    return ip.is_global and not ip.is_multicast


async def _lookup(host: str, port: int) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [info[4][0] for info in infos]


async def resolve_checked(host: str, port: int) -> str:
    """Löst ``host`` auf und liefert eine geprüfte Adresse (IPv4 bevorzugt)."""
    try:
        addresses = [str(ipaddress.ip_address(host.strip("[]")))]
    except ValueError:
        try:
            addresses = await _lookup(host, port)
        except OSError as exc:
            raise Blocked(f"Name nicht auflösbar: {host}") from exc
    if not addresses:
        raise Blocked(f"Name nicht auflösbar: {host}")
    parsed = [ipaddress.ip_address(a.split("%", 1)[0]) for a in addresses]
    # Alle Adressen müssen öffentlich sein — sonst könnte ein Name mit
    # gemischten Einträgen je nach Reihenfolge nach innen zeigen.
    if not all(ip_allowed(ip) for ip in parsed):
        raise Blocked(f"Internes Ziel gesperrt: {host}")
    parsed.sort(key=lambda ip: ip.version)
    return str(parsed[0])


def _split(url: str) -> tuple[str, str, int, str]:
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    if scheme not in ("http", "https"):
        raise Blocked(f"Schema nicht erlaubt: {scheme or '?'}")
    if not parts.hostname:
        raise Blocked("Adresse ohne Host.")
    if parts.username or parts.password:
        raise Blocked("Adresse mit Zugangsdaten.")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:
        raise Blocked("Ungültiger Port.") from exc
    target = parts.path or "/"
    if parts.query:
        target += f"?{parts.query}"
    return scheme, parts.hostname, port, target


async def fetch_external(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    headers: dict[str, str],
    *,
    follow: bool = True,
    max_bytes: int = MAX_BODY_BYTES,
) -> Fetched:
    """Holt ``url`` über geprüfte Adressen. Wirft ``Blocked`` bei jeder Sperre.

    ``follow=False`` liefert eine Weiterleitung unverändert zurück (Status 3xx
    mit ``location``) — für ``resolve_final``, das jede Station selbst prüft
    und die Zieladresse braucht.
    """
    method = method.upper()
    if method not in ("GET", "HEAD"):
        raise Blocked(f"Methode nicht erlaubt: {method}")
    forward = {k: v for k, v in headers.items() if k.lower() in _FORWARD_REQUEST_HEADERS}

    for _hop in range(MAX_REDIRECTS + 1):
        scheme, host, port, target = _split(url)
        address = await resolve_checked(host, port)
        literal = f"[{address}]" if ":" in address else address
        default_port = 443 if scheme == "https" else 80
        host_header = host if port == default_port else f"{host}:{port}"
        request = client.build_request(
            method,
            f"{scheme}://{literal}:{port}{target}",
            headers={**forward, "host": host_header},
            extensions={"sni_hostname": host},
        )
        try:
            response = await client.send(request, stream=True)
        except httpx.HTTPError as exc:
            raise Blocked(f"Abruf fehlgeschlagen: {host}") from exc
        # httpx merkt sich Set-Cookie im Client — sofort verwerfen, damit kein
        # Cookie zu einem späteren Abruf mitgeht.
        client.cookies.clear()
        try:
            if follow and response.status_code in (301, 302, 303, 307, 308):
                location = response.headers.get("location")
                if not location:
                    raise Blocked("Weiterleitung ohne Ziel.")
                url = urljoin(url, location)
                continue
            body = bytearray()
            try:
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > max_bytes:
                        raise Blocked(f"Antwort zu groß: {host}")
            except httpx.HTTPError as exc:
                raise Blocked(f"Abruf abgebrochen: {host}") from exc
            out_headers = {
                k: v for k, v in response.headers.items()
                if k.lower() not in _DROP_RESPONSE_HEADERS
            }
            return Fetched(response.status_code, out_headers, bytes(body))
        finally:
            await response.aclose()
    raise Blocked("Zu viele Weiterleitungen.")


async def resolve_final(
    client: httpx.AsyncClient, url: str, headers: dict[str, str]
) -> tuple[str, Fetched]:
    """Folgt den Weiterleitungen von ``url`` → ``(Zieladresse, Antwort)``.

    Für Aufträge, bei denen der Browser die Seite selbst als Startadresse
    lädt: Er muss die Zieladresse kennen, sonst lösen sich relative Pfade
    gegen die falsche Adresse auf. Jede Station läuft durch dieselbe Prüfung
    wie in ``fetch_external``.
    """
    for _hop in range(MAX_REDIRECTS + 1):
        fetched = await fetch_external(client, "GET", url, headers, follow=False)
        if fetched.status not in (301, 302, 303, 307, 308):
            return url, fetched
        location = next(
            (v for k, v in fetched.headers.items() if k.lower() == "location"), None
        )
        if not location:
            raise Blocked("Weiterleitung ohne Ziel.")
        url = urljoin(url, location)
    raise Blocked("Zu viele Weiterleitungen.")


def new_client() -> httpx.AsyncClient:
    """Client ohne Umgebungs-Proxy, ohne Cookies, ohne eigene Weiterleitungen."""
    return httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(FETCH_TIMEOUT),
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=0),
    )
