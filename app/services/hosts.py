"""Prüfungen für ``share_host``/``pages_host``.

Nach ``setup_complete`` vergleicht ``HostDispatchMiddleware`` den
``Host``-Header jeder Anfrage mit ``share_host``. Passt er nicht, gilt die
Anfrage als fremder Host, und ``/static/*`` wird mit 421 beantwortet — die
Oberfläche lädt dann ohne JavaScript, und die Instanz ist praktisch
ausgesperrt. Genau das passierte bei der Einrichtung einer zweiten Instanz,
weil der Wizard die Adressen einer anderen Instanz vorbelegt hatte.

Die Prüfung hier nutzt deshalb **dieselbe Quelle wie die Middleware**: den
``Host``-Header ohne Port. ``X-Forwarded-Host`` wird bewusst nicht
ausgewertet. Uvicorn übernimmt mit ``--proxy-headers`` nur
``X-Forwarded-For``/``-Proto``, und die Middleware sieht den Host-Header so,
wie der Proxy ihn weiterreicht (NPM: ``proxy_set_header Host $http_host``).
Würde die Prüfung einen anderen Header glauben als die Middleware, könnte
sie eine Adresse durchwinken, unter der die Middleware danach sperrt.
"""
from __future__ import annotations

import ipaddress
import re

from starlette.requests import Request

from ..exceptions import AppError, ValidationError

# Hostname oder IP ohne Schema, Pfad, Port und Leerzeichen.
_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?$")

HOST_MISMATCH = "HOST_MISMATCH"


def request_host(request: Request) -> str:
    """Hostname der Anfrage wie in ``HostDispatchMiddleware``: ohne Port, klein."""
    return request.headers.get("host", "").split(":", 1)[0].strip().lower()


def is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def suggested_share_host(request: Request) -> str:
    """Vorbelegung für die App-Subdomain im Wizard.

    Der Host, unter dem der Wizard gerade läuft — außer es ist eine IP.
    Eine IP als ``share_host`` wäre fast nie gewollt (Zertifikat, Links in
    Mails); dann bleibt das Feld leer und muss ausgefüllt werden.
    """
    host = request_host(request)
    if not host or is_ip_literal(host):
        return ""
    return host


def normalize_host(value: str, field: str) -> str:
    """Eingabe säubern und auf einen nackten Hostnamen prüfen."""
    host = value.strip().lower().rstrip(".")
    if not host:
        raise ValidationError("Bitte eine Adresse eintragen.", field=field)
    if not _HOST_RE.match(host) or ".." in host:
        raise ValidationError(
            "Bitte nur den Hostnamen eintragen, ohne https://, Pfad oder Port "
            "(z. B. share.example.org).",
            field=field,
        )
    return host


def ensure_matches_request(
    request: Request, share_host: str, *, confirmed: bool
) -> None:
    """Sperrt das Speichern eines ``share_host``, der nicht der aufrufende Host ist.

    Ohne Bestätigung → 409 ``HOST_MISMATCH``. Mit Bestätigung geht es durch:
    Wer den Wizard per IP oder vor dem DNS-Eintrag aufruft, trägt zu Recht
    eine andere Adresse ein — muss die App danach aber unter genau dieser
    Adresse aufrufen.
    """
    current = request_host(request)
    if confirmed or not current or share_host == current:
        return
    raise AppError(
        409,
        HOST_MISMATCH,
        (
            f"Du rufst die App gerade unter „{current}“ auf, als App-Subdomain "
            f"ist aber „{share_host}“ eingetragen. Nach dem Speichern liefert "
            f"die App ihre Oberfläche nur noch unter „{share_host}“ vollständig "
            f"aus; unter „{current}“ fehlen dann Skripte und Styles. Bitte "
            "prüfen, ob der Name stimmt und per DNS und Proxy erreichbar ist."
        ),
        field="share_host",
    )
