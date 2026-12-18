"""OpenID-Connect-Client für die IServ-Anmeldung (ADR 0003).

Portiert aus der bereits laufenden Anbindung der Lernapp; drei Dinge daran
sind nicht offensichtlich und haben je einen eigenen Grund:

1. **Discovery statt fester Pfade.** Die Endpunkte kommen aus
   ``/.well-known/openid-configuration``. Fest verdrahtete Pfade wie
   ``{issuer}/authorize`` treffen bei IServ nicht zu.

2. **UserInfo abfragen, nicht nur das id_token lesen.** Rollen und Gruppen
   liefert IServ in der Regel *nicht* im Token, sondern erst auf Nachfrage.
   Wer nur das Token auswertet, sieht nie eine Lehrkraft — jede Anmeldung
   scheitert an der Marker-Prüfung, und der Fehler sieht aus wie ein
   fehlender Scope.

3. **Claim-Namen in mehreren Schreibweisen akzeptieren.** IServ dokumentiert
   die Scopes, aber nicht die Claim-Namen der Antwort. Ob Gruppen als
   ``groups`` oder ``iserv:groups`` ankommen, ist von außen nicht zu erkennen.

Dieses Modul kennt **kein** HTMLShare-Datenmodell: Es holt Claims und
beantwortet Fragen über Claims. Was daraus an Konten und Sitzungen wird,
entscheidet ``services/iserv.py``.

Bewusst ohne Authlib (nennt es als Auth-Option) — Begründung in
``docs/adr/0003-iserv-sso.md``.
"""
from __future__ import annotations

import base64
import hashlib
import logging
import secrets
import time
from typing import Any

import httpx
import jwt

from . import safe_fetch

logger = logging.getLogger(__name__)

# Genau diese Scopes müssen in IServ unter "Beschränkungen → Auf Scopes
# einschränken" freigegeben sein.
#
# Der Scope für die Gruppen hängt vom Alter des Clients ab: IServ hat
# ``iserv:groups`` abgekündigt und bietet neu angelegten Clients nur noch
# ``iserv:auth:groups:v1`` an. Ältere Clients behalten den alten Scope.
# Welcher gilt, steht je IServ-Anbindung in ``iserv_groups_scope``.
GROUPS_SCOPE = "iserv:groups"
GROUPS_SCOPE_V1 = "iserv:auth:groups:v1"
GROUPS_SCOPES = (GROUPS_SCOPE, GROUPS_SCOPE_V1)


def scopes(groups_scope: str = GROUPS_SCOPE) -> list[str]:
    """Die anzufordernden Scopes; ein unbekannter Wert fällt auf die Vorgabe."""
    groups = groups_scope if groups_scope in GROUPS_SCOPES else GROUPS_SCOPE
    return ["openid", "profile", "email", "iserv:uuid", groups, "iserv:roles"]


def scope_string(groups_scope: str = GROUPS_SCOPE) -> str:
    return " ".join(scopes(groups_scope))


SCOPES = scopes()
SCOPE_STRING = scope_string()

# Ohne diesen Scope fällt die App auf den Claim ``sub`` zurück. Das
# funktioniert — aber wird der Scope später nachgetragen, ändert sich die
# Kennung und alle bekommen neue, leere Konten.
CRITICAL_SCOPE = "iserv:uuid"

# Schreibweisen, unter denen ein Claim ankommen kann.
CLAIM_ALIASES: dict[str, list[str]] = {
    "uuid": ["uuid", "iserv:uuid", "iserv_uuid"],
    "roles": ["roles", "iserv:roles", "iserv_roles"],
    "groups": ["groups", "iserv:groups", "iserv_groups", GROUPS_SCOPE_V1],
}

_DISCOVERY_TTL = 600.0
_discovery_cache: dict[str, tuple[float, dict[str, Any]]] = {}


class OidcError(Exception):
    """Fachlicher Fehler der IServ-Anbindung (Meldung ist UI-tauglich)."""


def reset_cache() -> None:
    """Discovery-Cache leeren — nach Änderung der Einstellungen und in Tests."""
    _discovery_cache.clear()
    safe_fetch.reset()


def discovery(issuer: str, force: bool = False) -> dict[str, Any]:
    """Endpunkte von IServ holen; zehn Minuten zwischengespeichert."""
    base = issuer.rstrip("/")
    cached = _discovery_cache.get(base)
    if cached and not force and time.monotonic() - cached[0] < _DISCOVERY_TTL:
        return cached[1]

    url = f"{base}/.well-known/openid-configuration"
    try:
        response = safe_fetch.get(url, timeout=10.0)
    except safe_fetch.UnsafeTarget as exc:
        raise OidcError(str(exc)) from exc
    except httpx.HTTPError as exc:
        raise OidcError(f"Keine Verbindung zu {url}.") from exc

    if response.status_code != 200:
        raise OidcError(
            f"{url} antwortet mit HTTP {response.status_code}. "
            "Stimmt die IServ-Adresse?"
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise OidcError("Die Antwort ist keine gültige OpenID-Discovery.") from exc

    if not data.get("authorization_endpoint") or not data.get("token_endpoint"):
        raise OidcError("Die Antwort ist keine gültige OpenID-Discovery.")

    _discovery_cache[base] = (time.monotonic(), data)
    return data


def authorization_url(
    issuer: str, client_id: str, redirect_uri: str, groups_scope: str = GROUPS_SCOPE
) -> tuple[str, str, str]:
    """Weiterleitung zu IServ aufbauen (Authorization Code Flow mit PKCE).

    Returns:
        ``(url, state, code_verifier)`` — state und Verifier gehören in das
        kurzlebige Flow-Cookie, nicht in die URL.
    """
    endpoint = discovery(issuer)["authorization_endpoint"]

    state = secrets.token_urlsafe(24)
    verifier = secrets.token_urlsafe(48)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
        .decode()
        .rstrip("=")
    )
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope_string(groups_scope),
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    query = str(httpx.QueryParams(params))
    separator = "&" if "?" in endpoint else "?"
    return f"{endpoint}{separator}{query}", state, verifier


def _verify_id_token(
    id_token: str, issuer: str, client_id: str, jwks_uri: str | None
) -> dict[str, Any]:
    """Signatur des id_token gegen den JWKS von IServ prüfen.

    Ohne diese Prüfung wäre ein selbst gebautes Token nicht von einem echten
    zu unterscheiden. Fehlt der JWKS-Endpunkt in der Discovery, wird die
    Anmeldung abgelehnt statt ungeprüft akzeptiert.
    """
    if not jwks_uri:
        raise OidcError(
            "IServ nennt keinen JWKS-Endpunkt — die Echtheit der Anmeldung "
            "lässt sich nicht prüfen."
        )
    try:
        return jwt.decode(
            id_token,
            _signing_key(jwks_uri, id_token),
            algorithms=["RS256", "RS512", "ES256"],
            audience=client_id,
            issuer=issuer.rstrip("/"),
            options={"verify_aud": True},
        )
    except jwt.InvalidTokenError as exc:
        raise OidcError(f"Das Anmeldetoken von IServ ist ungültig: {exc}") from exc
    except OidcError:
        raise
    except Exception as exc:  # Netzwerkfehler beim JWKS-Abruf
        raise OidcError("Die Schlüssel von IServ ließen sich nicht laden.") from exc


def _signing_key(jwks_uri: str, id_token: str) -> Any:
    """Schlüssel selbst laden — über ``safe_fetch``, damit auch dieser Abruf
    nur ins öffentliche Netz geht (``PyJWKClient`` ruft ungeprüft ab)."""
    try:
        response = safe_fetch.get(jwks_uri, timeout=10.0)
    except safe_fetch.UnsafeTarget as exc:
        raise OidcError(str(exc)) from exc
    if response.status_code != 200:
        raise OidcError("Die Schlüssel von IServ ließen sich nicht laden.")
    keys = jwt.PyJWKSet.from_dict(response.json()).keys
    kid = jwt.get_unverified_header(id_token).get("kid")
    for key in keys:
        if kid is None or key.key_id == kid:
            return key.key
    raise OidcError("IServ hat das Anmeldetoken mit einem unbekannten Schlüssel signiert.")


def exchange_code(
    *,
    issuer: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code: str,
    verifier: str,
) -> dict[str, Any]:
    """Code gegen Claims tauschen.

    Liefert id_token-Claims und UserInfo zusammengeführt. UserInfo hat
    Vorrang: Was IServ nur auf Nachfrage herausgibt — Rollen und Gruppen —
    steht im Token oft gar nicht.
    """
    endpoints = discovery(issuer)

    try:
        response = safe_fetch.post(
            endpoints["token_endpoint"],
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
                "client_id": client_id,
                "client_secret": client_secret,
                "code_verifier": verifier,
            },
            timeout=15.0,
        )
    except safe_fetch.UnsafeTarget as exc:
        raise OidcError(str(exc)) from exc
    except httpx.HTTPError as exc:
        raise OidcError("Der Token-Endpunkt von IServ ist nicht erreichbar.") from exc

    if response.status_code != 200:
        raise OidcError(_token_error_message(response))

    payload = response.json()
    id_token = payload.get("id_token")
    if not id_token:
        raise OidcError("IServ hat kein id_token geliefert.")

    claims = _verify_id_token(id_token, issuer, client_id, endpoints.get("jwks_uri"))

    # UserInfo genau einmal nachladen. Jeder Aufruf ist eine eigene
    # HTTPS-Anfrage; bei einem ganzen Kollegium summiert sich das.
    userinfo_endpoint = endpoints.get("userinfo_endpoint")
    access_token = payload.get("access_token")
    if userinfo_endpoint and access_token:
        try:
            info = safe_fetch.get(
                userinfo_endpoint,
                headers={"Authorization": f"Bearer {access_token}"},
                timeout=15.0,
            )
            if info.status_code == 200:
                claims = {**claims, **info.json()}
            else:
                logger.warning(
                    "IServ-UserInfo antwortet mit HTTP %s — Rollen und Gruppen "
                    "fehlen dadurch in der Prüfung.",
                    info.status_code,
                )
        except (httpx.HTTPError, ValueError, safe_fetch.UnsafeTarget):
            # Die Anmeldung selbst ist gültig; ohne UserInfo fehlen nur
            # Rollen und Gruppen. Das führt zur Ablehnung — die
            # vorsichtigere Richtung.
            logger.warning(
                "IServ-UserInfo nicht abrufbar; Claims bleiben unvollständig."
            )

    return claims


def _token_error_message(response: httpx.Response) -> str:
    """Antwort von IServ in eine handlungsorientierte Meldung übersetzen.

    Ohne die Unterscheidung ist jede Fehlersuche ein Ratespiel:
    ``invalid_client`` (Zugangsdaten falsch) und ``invalid_grant`` (Code
    abgelaufen oder schon benutzt) verlangen völlig verschiedene Maßnahmen.
    """
    try:
        fehler = response.json()
        kennung = fehler.get("error", "")
        beschreibung = fehler.get("error_description", "")
    except ValueError:
        kennung, beschreibung = "", response.text[:200]

    erklaerung = {
        "invalid_client": (
            "Client-ID oder Client-Secret stimmen nicht. Bitte unter "
            "System-Einstellungen erneut eintragen — beim Einfügen darf kein "
            "Leerzeichen mitkommen."
        ),
        "invalid_grant": (
            "Der Anmeldecode war abgelaufen oder wurde bereits benutzt. "
            "Bitte die Anmeldung neu starten."
        ),
        "invalid_request": (
            "IServ hat die Anfrage abgelehnt. Stimmt die Weiterleitungs-URI "
            "genau mit der in IServ hinterlegten überein?"
        ),
    }.get(kennung)

    teile = [
        t for t in (erklaerung, beschreibung and f"IServ meldet: {beschreibung}") if t
    ]
    return " ".join(teile) or "IServ hat den Anmeldecode abgelehnt."


# --- Claim-Auswertung -------------------------------------------------------

def claim(claims: dict[str, Any], name: str, default: Any = None) -> Any:
    """Einen Claim unter allen bekannten Schreibweisen suchen."""
    for key in CLAIM_ALIASES.get(name, [name]):
        if key in claims:
            return claims[key]
    return default


def claim_keys(claims: dict[str, Any]) -> str:
    """Nur die Namen der gelieferten Claims — für die Fehlersuche im Log.

    Bewusst ohne Werte: Das beantwortet die Frage, ob der Scope angekommen
    ist, ohne personenbezogene Daten zu protokollieren.
    """
    return ", ".join(sorted(claims)) or "(keine)"


def _labels(value: Any) -> list[str]:
    """Bezeichnungen aus einem Rollen- oder Gruppeneintrag ziehen.

    IServ liefert diese Angaben mal als Liste von Zeichenketten, mal als
    Zuordnung Kennung → Bezeichnung, mal als Objekte mit ``name``/``act``.
    """
    out: list[str] = []
    if isinstance(value, str):
        out.append(value)
    elif isinstance(value, dict):
        for key, item in value.items():
            out.append(str(key))
            out.extend(_labels(item))
    elif isinstance(value, list):
        for item in value:
            out.extend(_labels(item))
    return out


def looks_like_teacher(claims: dict[str, Any], markers: list[str]) -> bool:
    """Ist dieses Konto eine Lehrkraft?

    Geprüft werden Rollen *und* Gruppen, weil je nach IServ-Einrichtung mal
    das eine, mal das andere aussagekräftig ist: Manche Schulen führen eine
    Rolle "Lehrer/in", andere nur eine Gruppe "Kollegium".
    """
    if not markers:
        return False
    haystack = [
        label.lower()
        for source in ("roles", "groups")
        for label in _labels(claim(claims, source, []))
    ]
    return any(marker in label for label in haystack for marker in markers)


def subject_of(claims: dict[str, Any]) -> str | None:
    """Stabile Kennung des Kontos.

    Bevorzugt die IServ-UUID: Sie bleibt gleich, auch wenn sich der
    Anmeldename ändert.
    """
    value = claim(claims, "uuid")
    if isinstance(value, str) and value:
        return value
    sub = claims.get("sub")
    return str(sub) if sub else None


def name_parts(claims: dict[str, Any]) -> tuple[str, str]:
    """Vor- und Nachname aus den Claims, mit Rückfallebenen.

    Reihenfolge: ``given_name``/``family_name`` (Standard-OIDC), sonst
    ``name`` am ersten Leerzeichen geteilt, sonst ein neutraler Platzhalter —
    ein Konto ohne anzeigbaren Namen wäre in jeder Liste ein Rätsel.
    """
    given = str(claims.get("given_name") or "").strip()
    family = str(claims.get("family_name") or "").strip()
    if given or family:
        return given or "IServ", family or "Konto"

    full = str(claims.get("name") or "").strip()
    if full:
        teile = full.split(" ", 1)
        return teile[0], (teile[1].strip() if len(teile) > 1 else "Konto")
    return "IServ", "Lehrkraft"


def email_of(claims: dict[str, Any]) -> str:
    """E-Mail-Adresse aus den Claims (leer, wenn der Scope fehlt)."""
    return str(claims.get("email") or "").strip().lower()


def test_connection(issuer: str | None, missing: list[str]) -> tuple[bool, str, dict]:
    """Erreichbarkeit prüfen, ohne eine Anmeldung auszulösen.

    Holt nur die Discovery — für einen echten Token-Austausch bräuchte es
    einen Browser-Login, und den kann eine Prüfschaltfläche nicht leisten.

    Returns:
        ``(ok, meldung, details)`` mit den Endpunkten und einer Warnung,
        falls IServ den kritischen Scope ``iserv:uuid`` nicht anbietet.
    """
    if not issuer:
        return False, "Es ist keine IServ-Adresse hinterlegt.", {}
    if not issuer.startswith(("https://", "http://")):
        return False, "Die IServ-Adresse muss mit https:// beginnen.", {}

    try:
        data = discovery(issuer, force=True)
    except OidcError as exc:
        return False, str(exc), {}

    supported = data.get("scopes_supported")
    scope_warning = None
    if isinstance(supported, list) and CRITICAL_SCOPE not in supported:
        scope_warning = (
            f"IServ bietet den Scope {CRITICAL_SCOPE} nicht an. Die App weicht "
            "dann auf sub aus — wird der Scope später nachgetragen, ändert "
            "sich die Kennung und alle Verknüpfungen brechen."
        )

    details = {
        "authorization_endpoint": data.get("authorization_endpoint"),
        "userinfo_endpoint": data.get("userinfo_endpoint"),
        "jwks_ok": bool(data.get("jwks_uri")),
        "scope_warning": scope_warning,
    }

    if missing:
        return (
            False,
            "IServ ist erreichbar, aber es fehlt noch: " + ", ".join(missing) + ".",
            details,
        )
    if not details["jwks_ok"]:
        return (
            False,
            "IServ nennt keinen JWKS-Endpunkt — ohne ihn lehnt die App jede "
            "Anmeldung ab.",
            details,
        )
    return True, "IServ ist erreichbar und vollständig konfiguriert.", details
