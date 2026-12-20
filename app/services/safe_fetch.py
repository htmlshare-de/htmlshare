"""Abrufe an fremde, frei eintragbare Adressen — nur ins öffentliche Netz.

Hintergrund: Die IServ-Adresse
einer Gruppe trägt künftig auch der Admin der Gruppe ein. Der Server ruft sie
ab, folgt Weiterleitungen und ruft danach die Endpunkte auf, die in der
Antwort stehen. Ohne Prüfung ließe sich der Server so dazu bringen, Adressen
im internen Netz abzufragen (SSRF).

Regeln für jeden einzelnen Abruf, auch für jedes Ziel einer Weiterleitung:

- nur ``https`` auf Port 443,
- der Hostname löst **nur** auf öffentliche Adressen auf (keine privaten
  Netze, kein Loopback, kein Link-Local, kein Carrier-NAT wie Tailscale,
  nichts Reserviertes),
- die Verbindung geht an genau die geprüfte Adresse — kein zweites Auflösen
  zwischen Prüfung und Abruf,
- höchstens ``MAX_REDIRECTS`` Weiterleitungen, Antwort höchstens ``MAX_BYTES``.

Ausnahme: Hosts aus der Einstellung ``iserv_internal_hosts`` (ein Host je
Zeile, nur Superadmin). Für sie entfällt die Adressprüfung und die
Port-Vorgabe; ``http`` ist nur für sie erlaubt.
"""
from __future__ import annotations

import ipaddress
import logging
import socket
import time
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

log = logging.getLogger(__name__)

MAX_REDIRECTS = 3
MAX_BYTES = 1024 * 1024
INTERNAL_HOSTS_SETTING = "iserv_internal_hosts"
_HOSTS_TTL = 30.0
_hosts_cache: tuple[float, frozenset[str]] | None = None


class UnsafeTarget(Exception):
    """Die Adresse ist für einen Abruf nicht zugelassen (Meldung ist UI-tauglich)."""


INTERNAL_HINT = (
    "Diese IServ-Adresse zeigt in ein internes Netz. Wenn euer IServ nur "
    "intern erreichbar ist, muss ein Superadmin ihn unter Admin → Einstellungen "
    "freigeben."
)


# --- Ausnahmeliste ------------------------------------------------------------------


def parse_hosts(raw: Any) -> frozenset[str]:
    """Ein Host je Zeile; Kommentare (``#``) und Leerzeilen fallen weg."""
    out = set()
    for line in str(raw or "").splitlines():
        host = line.split("#", 1)[0].strip().lower().rstrip(".")
        if host:
            out.add(host)
    return frozenset(out)


def clean_hosts(raw: Any) -> str:
    """Eingabe aus dem Formular prüfen und normalisiert ablegen."""
    hosts = sorted(parse_hosts(raw))
    for host in hosts:
        if len(host) > 253 or (not _is_ip(host) and any(c in host for c in "/:@ \t")):
            raise ValueError(
                f"„{host}“ ist kein Hostname. Bitte nur den Namen eintragen, "
                "ohne https:// und ohne Pfad."
            )
    if len(hosts) > 50:
        raise ValueError("Höchstens 50 interne IServer.")
    return "\n".join(hosts)


def _is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def internal_hosts() -> frozenset[str]:
    """Ausnahmeliste aus den Einstellungen, kurz zwischengespeichert."""
    global _hosts_cache
    now = time.monotonic()
    if _hosts_cache is not None and now - _hosts_cache[0] < _HOSTS_TTL:
        return _hosts_cache[1]
    hosts: frozenset[str] = frozenset()
    try:
        from ..db import SessionLocal
        from . import settings as settings_repo

        with SessionLocal() as db:
            hosts = parse_hosts(settings_repo.get_scalar(db, INTERNAL_HOSTS_SETTING, ""))
    except Exception:  # noqa: BLE001 — ohne Liste gilt die strenge Regel
        log.exception("Ausnahmeliste interner IServer nicht lesbar")
    _hosts_cache = (now, hosts)
    return hosts


def reset() -> None:
    global _hosts_cache
    _hosts_cache = None


# --- Prüfen -------------------------------------------------------------------------


def is_public_ip(value: str) -> bool:
    try:
        ip = ipaddress.ip_address(value)
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    # ``is_global`` schließt privat, Loopback, Link-Local, Carrier-NAT
    # (100.64.0.0/10), Dokumentations- und reservierte Netze aus.
    return bool(ip.is_global) and not ip.is_multicast


def _resolve(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise UnsafeTarget(f"Der Name {host} lässt sich nicht auflösen.") from exc
    seen: list[str] = []
    for info in infos:
        addr = info[4][0].split("%", 1)[0]
        if addr not in seen:
            seen.append(addr)
    if not seen:
        raise UnsafeTarget(f"Der Name {host} lässt sich nicht auflösen.")
    return seen


def check(url: str, allowed: frozenset[str] | None = None) -> tuple[str, int, str | None]:
    """URL prüfen. Liefert ``(host, port, ip)``; ``ip`` ist ``None`` für
    Hosts der Ausnahmeliste (dort löst httpx selbst auf).

    Wirft ``UnsafeTarget`` mit einer Meldung für die Oberfläche.
    """
    allowed = internal_hosts() if allowed is None else allowed
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if not host or parts.username or parts.password:
        raise UnsafeTarget("Die Adresse ist unvollständig.")
    exempt = host in allowed
    if parts.scheme != "https" and not (parts.scheme == "http" and exempt):
        raise UnsafeTarget("Die IServ-Adresse muss mit https:// beginnen.")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise UnsafeTarget("Die Adresse enthält einen ungültigen Port.") from exc
    if exempt:
        return host, port, None
    if port != 443:
        raise UnsafeTarget(
            "Die IServ-Adresse darf keinen eigenen Port nennen. " + INTERNAL_HINT
        )
    addrs = [host] if _is_ip(host) else _resolve(host, port)
    if not all(is_public_ip(a) for a in addrs):
        raise UnsafeTarget(INTERNAL_HINT)
    return host, port, addrs[0]


# --- Abrufen ------------------------------------------------------------------------


def _send(method: str, url: str, host: str, ip: str | None, timeout: float, **kwargs) -> httpx.Response:
    headers = dict(kwargs.pop("headers", None) or {})
    extensions: dict[str, Any] = {}
    target = url
    if ip is not None:
        # An die geprüfte Adresse verbinden, TLS und Host-Header bleiben beim Namen.
        parts = urlsplit(url)
        literal = f"[{ip}]" if ":" in ip else ip
        target = parts._replace(netloc=literal).geturl()
        headers["Host"] = host
        extensions["sni_hostname"] = host
    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        with client.stream(method, target, headers=headers, extensions=extensions, **kwargs) as resp:
            body = b""
            for chunk in resp.iter_bytes():
                body += chunk
                if len(body) > MAX_BYTES:
                    raise UnsafeTarget("Die Antwort des IServ ist zu groß.")
            # ``iter_bytes`` hat schon entpackt: Die Kopfzeilen zur Kodierung
            # und Länge gelten für ``body`` nicht mehr.
            headers_out = [
                (k, v)
                for k, v in resp.headers.items()
                if k.lower() not in ("content-encoding", "content-length", "transfer-encoding")
            ]
            return httpx.Response(
                status_code=resp.status_code,
                headers=headers_out,
                content=body,
                request=httpx.Request(method, url),
            )


def request(method: str, url: str, *, timeout: float = 10.0, **kwargs) -> httpx.Response:
    """Geprüfter Abruf. ``GET`` folgt Weiterleitungen (jedes Ziel geprüft),
    alle anderen Methoden nicht — ein Token-Austausch wird nie umgeleitet.

    Wirft ``UnsafeTarget`` oder ``httpx.HTTPError``.
    """
    allowed = internal_hosts()
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        host, _port, ip = check(current, allowed)
        resp = _send(method, current, host, ip, timeout, **kwargs)
        if resp.status_code in (301, 302, 303, 307, 308) and method.upper() == "GET":
            location = resp.headers.get("location")
            if not location:
                return resp
            current = urljoin(current, location)
            continue
        return resp
    raise UnsafeTarget("Der IServ leitet zu oft weiter.")


def get(url: str, **kwargs) -> httpx.Response:
    return request("GET", url, **kwargs)


def post(url: str, **kwargs) -> httpx.Response:
    return request("POST", url, **kwargs)
