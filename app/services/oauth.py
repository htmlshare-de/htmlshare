"""OAuth 2.1 für den MCP-Endpunkt (ADR 0007, Phase 2).

Die App ist zugleich Resource Server (``/api/v1/mcp``) und Authorization
Server. Geprüft gegen modelcontextprotocol.io, Revision 2026-07-28
(Authorization), und die Connector-Doku von Claude und OpenAI am
2026-11-05 (ADR 0007).

Bausteine:

- **Metadaten:** Protected Resource Metadata (RFC 9728) und Authorization
  Server Metadata (RFC 8414). Alle URLs werden aus ``share_host`` mit
  ``https`` gebaut — hinter dem Proxy sieht die App selbst nur ``http`` auf
  Port 8000.
- **Client-Registrierung:** Dynamic Client Registration (RFC 7591). Client
  ID Metadata Documents bieten wir (noch) nicht an; claude.ai und ChatGPT
  fallen dann laut ihrer Doku auf DCR zurück.
- **Autorisierungscode mit PKCE S256 (Pflicht)**, Code 2 Minuten gültig,
  einmalig; ein zweites Einlösen widerruft die daraus entstandene Verbindung.
- **Zugriffstoken = ``sk_``-Token** in ``api_tokens`` (eine Zeile je
  Verbindung, ``oauth_client_id`` gesetzt), 1 Stunde gültig, an die
  MCP-Ressource gebunden (RFC 8707, ``api_tokens.resource``).
- **Refresh-Token** 30 Tage, bei jeder Nutzung rotiert; eine erneute
  Nutzung eines rotierten Tokens widerruft die Verbindung.

Codes, Refresh-Tokens und Client-Secrets liegen nur als SHA-256-Hex vor.
"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import re
import json
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote, urlencode, urlsplit

from fastapi import Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..models import (
    ApiToken,
    OAuthAuthorizationCode,
    OAuthClient,
    OAuthRefreshToken,
    User,
)
from . import audit, crypto, group_settings
from . import mcp_tools
from . import permissions as role_scopes_service
from . import settings as settings_repo

MCP_PATH = "/api/v1/mcp"
# Ersatzadressen (ADR 0012): ``middleware.McpAliasMiddleware`` leitet JSON-POSTs
# dorthin intern auf ``MCP_PATH``; als ``resource`` gelten sie als ``MCP_PATH``.
MCP_ALIAS_PATHS = frozenset({"/", "/mcp", "/dashboard", "/einstellungen"})
PRM_PATH = "/.well-known/oauth-protected-resource"
ASM_PATH = "/.well-known/oauth-authorization-server"
AUTHORIZE_PATH = "/oauth/authorize"
TOKEN_PATH = "/oauth/token"
REGISTER_PATH = "/oauth/register"
REVOKE_PATH = "/oauth/revoke"

# Scopes, die eine Verbindung bekommen kann: genau die der MCP-Werkzeuge.
MCP_SCOPES: tuple[str, ...] = ("pages:read", "pages:write", "pages:upload")
# Für die Werkzeuge zum Sortieren (ADR 0011) — nur mit ``mcp_skills_enabled``.
MCP_FOLDER_SCOPES: tuple[str, ...] = ("folders:read", "folders:write")
# Mein Wissen (ADR 0015) — wenn der Schalter auf der Instanz oder in
# irgendeiner Gruppe an ist; ob er für das Konto gilt, prüfen die Werkzeuge.
MCP_KNOWLEDGE_SCOPES: tuple[str, ...] = ("knowledge:read", "knowledge:write")


def mcp_scopes(db: Session) -> tuple[str, ...]:
    """Scopes, die OAuth anbietet. Admin-Scopes sind nie dabei."""
    from . import knowledge as knowledge_service

    scopes = MCP_SCOPES
    if mcp_tools.skills_on(db):
        scopes += MCP_FOLDER_SCOPES
    if group_settings.scoped_or_any(db, knowledge_service.setting_on):
        scopes += MCP_KNOWLEDGE_SCOPES
    return scopes

ACCESS_TOKEN_TTL = timedelta(hours=1)
REFRESH_TOKEN_TTL = timedelta(days=30)
CODE_TTL = timedelta(minutes=2)

AUTH_METHODS = ("none", "client_secret_post", "client_secret_basic")
CLIENT_NAME_MAX = 100
REDIRECT_URIS_MAX = 10
URI_MAX = 2000
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}

# RFC 7636: 43–128 Zeichen aus [A-Z a-z 0-9 - . _ ~]
_PKCE_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")


class OAuthError(Exception):
    """Fehler im OAuth-Format (``error``, ``error_description``)."""

    def __init__(self, error: str, description: str, status: int = 400) -> None:
        super().__init__(description)
        self.error = error
        self.description = description
        self.status = status

    def body(self) -> dict:
        return {"error": self.error, "error_description": self.description}


# ---------------------------------------------------------------------------
# Schalter und Adressen
# ---------------------------------------------------------------------------

def share_host(db: Session) -> str:
    return str(settings_repo.get_scalar(db, "share_host", "") or "").strip().lower()


def is_enabled(db: Session) -> bool:
    """Aktiv nur mit ``api_tokens_enabled`` UND ``mcp_enabled`` und gesetztem Host."""
    # Ohne angemeldetes Konto (Discovery, Registrierung, Token-Tausch) genügt
    # eine Gruppe mit eingeschaltetem MCP (ADR 0010).
    return group_settings.scoped_or_any(db, mcp_tools.is_enabled) and bool(share_host(db))


def issuer(db: Session) -> str:
    """``https://<share_host>`` — nie die interne Adresse hinter dem Proxy."""
    return f"https://{share_host(db)}"


def resource_url(db: Session) -> str:
    """Kanonische URI des MCP-Servers (RFC 8707, ohne Schrägstrich am Ende)."""
    return issuer(db) + MCP_PATH


def resource_metadata_url(db: Session) -> str:
    """PRM-Adresse mit eingefügtem Pfad (RFC 9728, Abschnitt 3.1)."""
    return issuer(db) + PRM_PATH + MCP_PATH


def protected_resource_metadata(db: Session) -> dict:
    return {
        "resource": resource_url(db),
        "authorization_servers": [issuer(db)],
        "scopes_supported": list(mcp_scopes(db)),
        "bearer_methods_supported": ["header"],
        "resource_name": str(settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"),
    }


def authorization_server_metadata(db: Session) -> dict:
    base = issuer(db)
    return {
        "issuer": base,
        "authorization_endpoint": base + AUTHORIZE_PATH,
        "token_endpoint": base + TOKEN_PATH,
        "registration_endpoint": base + REGISTER_PATH,
        "revocation_endpoint": base + REVOKE_PATH,
        "scopes_supported": list(mcp_scopes(db)),
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": list(AUTH_METHODS),
        "revocation_endpoint_auth_methods_supported": list(AUTH_METHODS),
        "authorization_response_iss_parameter_supported": True,
        "client_id_metadata_document_supported": False,
    }


def www_authenticate(db: Session, *, error: str | None = None) -> str:
    """Kopfzeile für 401 am MCP-Endpunkt (MCP Authorization, RFC 9728 §5.1)."""
    parts = [
        'Bearer realm="htmlshare-mcp"',
        f'resource_metadata="{resource_metadata_url(db)}"',
        f'scope="{" ".join(mcp_scopes(db))}"',
    ]
    if error:
        parts.append(f'error="{error}"')
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# Hilfen: Hashes, PKCE, URIs
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(value: str) -> str:
    return crypto.sha256_hex(value)


def verify_pkce(verifier: str, challenge: str) -> bool:
    """``BASE64URL(SHA256(verifier)) == challenge`` (RFC 7636, S256)."""
    if not verifier or not _PKCE_RE.match(verifier):
        return False
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return secrets.compare_digest(computed, challenge)


def valid_code_challenge(challenge: str | None) -> bool:
    return bool(challenge) and len(challenge) == 43 and bool(_PKCE_RE.match(challenge))


def _is_loopback(host: str) -> bool:
    host = host.strip("[]").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def redirect_uri_allowed(uri: Any) -> bool:
    """Für die Registrierung: ``https`` mit Host oder ``http`` auf Loopback.

    MCP Security Considerations: „All redirect URIs MUST be either
    localhost or use HTTPS.“ Kein Fragment, keine Zugangsdaten in der URL.
    """
    if not isinstance(uri, str) or not uri or len(uri) > URI_MAX:
        return False
    try:
        parts = urlsplit(uri)
        _ = parts.port  # wirft bei kaputtem Port
    except ValueError:
        return False
    if parts.fragment or "#" in uri or parts.username or parts.password:
        return False
    host = parts.hostname or ""
    if not host:
        return False
    if parts.scheme == "https":
        return True
    return parts.scheme == "http" and _is_loopback(host)


def redirect_uri_matches(registered: list[str], given: str) -> bool:
    """Exakter Vergleich; bei Loopback-URIs zählt der Port nicht (RFC 8252 §7.3).

    Claude Code meldet sich mit wechselndem Port auf ``localhost`` an
    (claude.com/docs/connectors/building/authentication).
    """
    if given in registered:
        return True
    try:
        g = urlsplit(given)
        _ = g.port  # wirft bei kaputtem Port
    except ValueError:
        return False
    if g.scheme != "http" or not _is_loopback(g.hostname or ""):
        return False
    for uri in registered:
        try:
            r = urlsplit(uri)
        except ValueError:
            continue
        if (
            r.scheme == "http"
            and (r.hostname or "").lower() == (g.hostname or "").lower()
            and r.path == g.path
            and r.query == g.query
            and _is_loopback(r.hostname or "")
        ):
            return True
    return False


def normalize_resource(value: str) -> str | None:
    """Ressourcen-URI vergleichbar machen (Schema/Host klein, ohne ``/`` am Ende)."""
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc or parts.fragment:
        return None
    path = parts.path.rstrip("/")
    query = f"?{parts.query}" if parts.query else ""
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}{path}{query}"


def canonical_resource(db: Session, value: str) -> str | None:
    """Vergleichbare Ressource; eine Ersatzadresse (ADR 0012) wird zum MCP-Endpunkt."""
    normalized = normalize_resource(value)
    aliases = {issuer(db) + (p if p != "/" else "") for p in MCP_ALIAS_PATHS}
    return resource_url(db) if normalized in aliases else normalized


def check_resource(db: Session, value: str | None) -> str:
    """``resource`` muss der MCP-Endpunkt sein; fehlt er, gilt der MCP-Endpunkt.

    Eine Ersatzadresse (ADR 0012) zählt als MCP-Endpunkt: Gespeichert wird
    immer die kanonische Ressource, das Token gilt so auch dort.
    """
    canonical = resource_url(db)
    if value is None or value == "":
        return canonical
    if canonical_resource(db, value) != canonical:
        raise OAuthError("invalid_target", "Unbekannte Ressource. Erlaubt ist nur der MCP-Endpunkt.")
    return canonical


def redirect_with(redirect_uri: str, params: dict[str, str]) -> str:
    """Parameter an die Redirect-URI hängen (bestehende Query bleibt)."""
    sep = "&" if urlsplit(redirect_uri).query else "?"
    return redirect_uri + sep + urlencode(params)


# ---------------------------------------------------------------------------
# Zustand zwischen Einwilligungsseite und Entscheidung
# ---------------------------------------------------------------------------

PENDING_TTL_SECONDS = 600
RESUME_COOKIE = "oauth_resume"


def pack(payload: dict) -> str:
    """Verschlüsselter Zustand mit eigener Ablaufzeit (wie ``iserv.pack``)."""
    data = {**payload, "exp": int(time.time()) + PENDING_TTL_SECONDS}
    return crypto.encrypt(json.dumps(data, separators=(",", ":")))


def unpack(blob: Any) -> dict | None:
    if not isinstance(blob, str) or not blob or len(blob) > 8192:
        return None
    try:
        data = json.loads(crypto.decrypt(blob))
    except Exception:  # noqa: BLE001 — manipuliert/falscher Schlüssel: wertlos
        return None
    if not isinstance(data, dict) or int(data.get("exp", 0)) < int(time.time()):
        return None
    return data


# ---------------------------------------------------------------------------
# Scopes
# ---------------------------------------------------------------------------

def parse_scope(raw: str | None) -> list[str] | None:
    """Leerzeichen-getrennte Scopes; ``None`` = nicht angegeben.

    ``offline_access`` wird ignoriert: Refresh-Tokens gibt es ohnehin.
    """
    if raw is None or not raw.strip():
        return None
    return [s for s in dict.fromkeys(raw.split()) if s != "offline_access"]


def grantable_scopes(db: Session, user: User, requested: list[str] | None) -> list[str]:
    """Angefragte Scopes ∩ MCP-Scopes ∩ Scopes der Rolle.

    Unbekannte Scopes → ``invalid_scope``. Was die Rolle nicht hat, fällt
    weg; bleibt nichts übrig, ebenfalls ``invalid_scope``.
    """
    offered = mcp_scopes(db)
    wanted = list(offered) if requested is None else requested
    unknown = [s for s in wanted if s not in offered]
    if unknown:
        raise OAuthError("invalid_scope", "Nicht unterstützte Scopes: " + " ".join(unknown))
    # Rechte des Kontos (Rolle + Abweichung); ohne „KI-Assistent verbinden“
    # gibt es keine Verbindung (ADR 0009).
    role = role_scopes_service.effective(db, user)
    if "tokens.mcp" not in role:
        raise OAuthError(
            "access_denied", "KI-Assistenten sind für dein Konto nicht freigegeben."
        )
    granted = [s for s in offered if s in wanted and s in role]
    if not granted:
        raise OAuthError(
            "invalid_scope", "Deine Rolle hat keinen der angefragten Scopes."
        )
    return granted


# ---------------------------------------------------------------------------
# Clients (RFC 7591)
# ---------------------------------------------------------------------------

def get_client(db: Session, client_id: str | None) -> OAuthClient | None:
    if not client_id or len(client_id) > 200:
        return None
    return db.execute(
        select(OAuthClient).where(OAuthClient.client_id == client_id)
    ).scalar_one_or_none()


def register_client(
    db: Session, payload: Any, request: Request | None
) -> tuple[OAuthClient, str | None]:
    """Client anlegen. Fehler als ``invalid_redirect_uri`` / ``invalid_client_metadata``."""
    if not isinstance(payload, dict):
        raise OAuthError("invalid_client_metadata", "JSON-Objekt erwartet.")
    uris = payload.get("redirect_uris")
    if not isinstance(uris, list) or not uris or len(uris) > REDIRECT_URIS_MAX:
        raise OAuthError(
            "invalid_redirect_uri",
            f"redirect_uris muss 1 bis {REDIRECT_URIS_MAX} URIs enthalten.",
        )
    for uri in uris:
        if not redirect_uri_allowed(uri):
            raise OAuthError(
                "invalid_redirect_uri",
                "Redirect-URIs müssen https verwenden oder auf localhost zeigen.",
            )
    grant_types = payload.get("grant_types", ["authorization_code"])
    if not isinstance(grant_types, list) or not set(grant_types) <= {
        "authorization_code", "refresh_token"
    }:
        raise OAuthError(
            "invalid_client_metadata",
            "Unterstützt werden nur authorization_code und refresh_token.",
        )
    response_types = payload.get("response_types", ["code"])
    if not isinstance(response_types, list) or not set(response_types) <= {"code"}:
        raise OAuthError("invalid_client_metadata", "Unterstützt wird nur response_type code.")
    # RFC 7591 §2: ohne Angabe gilt client_secret_basic.
    method = payload.get("token_endpoint_auth_method", "client_secret_basic")
    if method not in AUTH_METHODS:
        raise OAuthError(
            "invalid_client_metadata",
            "token_endpoint_auth_method: erlaubt sind " + ", ".join(AUTH_METHODS) + ".",
        )
    name = payload.get("client_name")
    if not isinstance(name, str) or not name.strip():
        name = "Unbenannte Anwendung"
    name = " ".join(name.split())[:CLIENT_NAME_MAX]

    secret: str | None = None
    if method != "none":
        secret = "cs_" + secrets.token_urlsafe(32)
    client = OAuthClient(
        client_id="hsc_" + secrets.token_urlsafe(24),
        client_name=name,
        redirect_uris=list(dict.fromkeys(uris)),
        token_endpoint_auth_method=method,
        client_secret_hash=_hash(secret) if secret else None,
    )
    db.add(client)
    db.flush()
    audit.write(
        db,
        action="oauth.client.registered",
        target_type="oauth_client",
        target_id=client.id,
        payload={
            "client_id": client.client_id,
            "client_name": client.client_name,
            "redirect_hosts": sorted({urlsplit(u).hostname or "" for u in client.redirect_uris}),
            "auth_method": method,
        },
        request=request,
    )
    return client, secret


def registration_response(client: OAuthClient, secret: str | None) -> dict:
    body: dict[str, Any] = {
        "client_id": client.client_id,
        "client_id_issued_at": int(client.created_at.timestamp())
        if client.created_at else int(_now().timestamp()),
        "client_name": client.client_name,
        "redirect_uris": client.redirect_uris,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": client.token_endpoint_auth_method,
    }
    if secret:
        body["client_secret"] = secret
        body["client_secret_expires_at"] = 0
    return body


def authenticate_client(
    db: Session,
    *,
    form_client_id: str | None,
    form_client_secret: str | None,
    authorization: str | None,
) -> OAuthClient:
    """Client am Token-/Widerrufs-Endpunkt bestimmen und ggf. prüfen."""
    basic_id = basic_secret = None
    if authorization and authorization.lower().startswith("basic "):
        try:
            raw = base64.b64decode(authorization.split(" ", 1)[1].strip(), validate=True)
            basic_id, _, basic_secret = raw.decode("utf-8").partition(":")
            basic_id, basic_secret = unquote(basic_id), unquote(basic_secret)
        except (ValueError, UnicodeDecodeError):
            raise OAuthError("invalid_client", "Client-Authentifizierung ungültig.", 401)
    client_id = basic_id or form_client_id
    client = get_client(db, client_id)
    if client is None or (basic_id and form_client_id and basic_id != form_client_id):
        raise OAuthError("invalid_client", "Unbekannter Client.", 401)
    method = client.token_endpoint_auth_method
    if method == "none":
        return client
    secret = basic_secret if method == "client_secret_basic" else form_client_secret
    # Ein Client, der die andere Secret-Variante nutzt, wird toleriert.
    secret = secret or basic_secret or form_client_secret
    if not secret or not client.client_secret_hash or not crypto.constant_time_equals(
        _hash(secret), client.client_secret_hash
    ):
        raise OAuthError("invalid_client", "Client-Authentifizierung fehlgeschlagen.", 401)
    return client


# ---------------------------------------------------------------------------
# Autorisierungscode
# ---------------------------------------------------------------------------

def create_code(
    db: Session,
    *,
    client: OAuthClient,
    user: User,
    redirect_uri: str,
    scopes: list[str],
    code_challenge: str,
    resource: str,
) -> str:
    plaintext = secrets.token_urlsafe(32)
    db.add(
        OAuthAuthorizationCode(
            code_hash=_hash(plaintext),
            client_id=client.id,
            user_id=user.id,
            redirect_uri=redirect_uri,
            scopes=scopes,
            code_challenge=code_challenge,
            resource=resource,
            expires_at=_now() + CODE_TTL,
        )
    )
    client.last_used_at = _now()
    return plaintext


def _issue(
    db: Session,
    *,
    client: OAuthClient,
    grant: ApiToken,
) -> dict:
    """Neues Zugriffs- und Refresh-Token für eine Verbindung (rotiert beide)."""
    access, prefix, access_hash = crypto.generate_api_token()
    grant.token_hash = access_hash
    grant.prefix = prefix
    grant.expires_at = _now() + ACCESS_TOKEN_TTL
    refresh = "rt_" + secrets.token_urlsafe(32)
    db.add(
        OAuthRefreshToken(
            token_hash=_hash(refresh),
            api_token_id=grant.id,
            expires_at=_now() + REFRESH_TOKEN_TTL,
        )
    )
    client.last_used_at = _now()
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()),
        "refresh_token": refresh,
        "scope": " ".join(grant.scopes),
    }


def exchange_code(
    db: Session,
    *,
    client: OAuthClient,
    code: str | None,
    code_verifier: str | None,
    redirect_uri: str | None,
    resource: str | None,
    request: Request | None,
) -> dict:
    if not code:
        raise OAuthError("invalid_request", "code fehlt.")
    row = db.execute(
        select(OAuthAuthorizationCode).where(OAuthAuthorizationCode.code_hash == _hash(code))
    ).scalar_one_or_none()
    if row is None or row.client_id != client.id:
        raise OAuthError("invalid_grant", "Code ungültig.")
    # Einmalig: atomar als benutzt markieren.
    claimed = db.execute(
        update(OAuthAuthorizationCode)
        .where(OAuthAuthorizationCode.id == row.id, OAuthAuthorizationCode.used_at.is_(None))
        .values(used_at=_now())
    ).rowcount
    if not claimed:
        # Zweites Einlösen: daraus entstandene Verbindung widerrufen (OAuth 2.1 §4.1.3).
        db.refresh(row)
        if row.api_token_id is not None:
            grant = db.get(ApiToken, row.api_token_id)
            if grant is not None:
                revoke_grant(db, grant, by="code_reuse", request=request)
        audit.write(
            db,
            action="oauth.code.reused",
            actor_user_id=row.user_id,
            target_type="oauth_client",
            target_id=client.id,
            payload={"client_id": client.client_id, "token_id": row.api_token_id},
            request=request,
        )
        db.commit()
        raise OAuthError("invalid_grant", "Code wurde bereits eingelöst.")
    if row.expires_at <= _now():
        db.commit()
        raise OAuthError("invalid_grant", "Code ist abgelaufen.")
    if redirect_uri is not None and redirect_uri != row.redirect_uri:
        db.commit()
        raise OAuthError("invalid_grant", "redirect_uri passt nicht zur Autorisierung.")
    if not code_verifier or not verify_pkce(code_verifier, row.code_challenge):
        db.commit()
        raise OAuthError("invalid_grant", "PKCE-Prüfung fehlgeschlagen (code_verifier).")
    if resource and canonical_resource(db, resource) != row.resource:
        db.commit()
        raise OAuthError("invalid_target", "resource passt nicht zur Autorisierung.")
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        db.commit()
        raise OAuthError("invalid_grant", "Das Konto ist nicht mehr verfügbar.")

    grant = ApiToken(
        user_id=user.id,
        name=client.client_name[:80],
        token_hash="pending-" + secrets.token_hex(16),
        prefix="",
        scopes=list(row.scopes),
        oauth_client_id=client.id,
        resource=row.resource,
    )
    db.add(grant)
    db.flush()
    body = _issue(db, client=client, grant=grant)
    row.api_token_id = grant.id
    audit.write(
        db,
        action="oauth.token.issued",
        actor_user_id=user.id,
        target_type="api_token",
        target_id=grant.id,
        payload={
            "token_id": grant.id,
            "client_id": client.client_id,
            "scopes": grant.scopes,
            "prefix": grant.prefix,
        },
        request=request,
    )
    db.commit()
    return body


def refresh(
    db: Session,
    *,
    client: OAuthClient,
    refresh_token: str | None,
    scope: str | None,
    resource: str | None,
    request: Request | None,
) -> dict:
    if not refresh_token:
        raise OAuthError("invalid_request", "refresh_token fehlt.")
    row = db.execute(
        select(OAuthRefreshToken).where(OAuthRefreshToken.token_hash == _hash(refresh_token))
    ).scalar_one_or_none()
    grant = db.get(ApiToken, row.api_token_id) if row is not None else None
    if row is None or grant is None or grant.oauth_client_id != client.id:
        raise OAuthError("invalid_grant", "Refresh-Token ungültig.")
    claimed = db.execute(
        update(OAuthRefreshToken)
        .where(OAuthRefreshToken.id == row.id, OAuthRefreshToken.used_at.is_(None))
        .values(used_at=_now())
    ).rowcount
    if not claimed:
        # Rotiertes Token erneut benutzt → vermutlich gestohlen: Verbindung beenden.
        if grant.revoked_at is None:
            revoke_grant(db, grant, by="refresh_reuse", request=request)
            audit.write(
                db,
                action="oauth.refresh.reused",
                actor_user_id=grant.user_id,
                target_type="api_token",
                target_id=grant.id,
                payload={"token_id": grant.id, "client_id": client.client_id},
                request=request,
            )
        db.commit()
        raise OAuthError("invalid_grant", "Refresh-Token wurde bereits verwendet.")
    if row.expires_at <= _now() or grant.revoked_at is not None:
        db.commit()
        raise OAuthError("invalid_grant", "Refresh-Token abgelaufen oder widerrufen.")
    user = db.get(User, grant.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        db.commit()
        raise OAuthError("invalid_grant", "Das Konto ist nicht mehr verfügbar.")
    if resource and canonical_resource(db, resource) != grant.resource:
        db.commit()
        raise OAuthError("invalid_target", "resource passt nicht zur Verbindung.")
    requested = parse_scope(scope)
    if requested is not None and not set(requested) <= set(grant.scopes):
        db.commit()
        raise OAuthError("invalid_scope", "Mehr Scopes als bei der Einwilligung sind nicht möglich.")

    body = _issue(db, client=client, grant=grant)
    audit.write(
        db,
        action="oauth.token.refreshed",
        actor_user_id=grant.user_id,
        target_type="api_token",
        target_id=grant.id,
        payload={"token_id": grant.id, "client_id": client.client_id, "prefix": grant.prefix},
        request=request,
    )
    db.commit()
    return body


# ---------------------------------------------------------------------------
# Widerruf und Übersicht
# ---------------------------------------------------------------------------

def revoke_grant(db: Session, grant: ApiToken, *, by: str, request: Request | None) -> None:
    """Verbindung beenden: Zugriffstoken widerrufen, Refresh-Tokens entwerten."""
    now = _now()
    if grant.revoked_at is None:
        grant.revoked_at = now
    db.execute(
        update(OAuthRefreshToken)
        .where(OAuthRefreshToken.api_token_id == grant.id, OAuthRefreshToken.used_at.is_(None))
        .values(used_at=now)
    )
    client = db.get(OAuthClient, grant.oauth_client_id) if grant.oauth_client_id else None
    audit.write(
        db,
        action="oauth.token.revoked",
        actor_user_id=grant.user_id,
        target_type="api_token",
        target_id=grant.id,
        payload={
            "token_id": grant.id,
            "client_id": client.client_id if client else None,
            "by": by,
        },
        request=request,
    )


def revoke_by_token(
    db: Session, *, client: OAuthClient, token: str | None, request: Request | None
) -> None:
    """RFC 7009: Zugriffs- oder Refresh-Token → ganze Verbindung widerrufen.

    Unbekannte Tokens sind kein Fehler (RFC 7009 §2.2).
    """
    if not token:
        raise OAuthError("invalid_request", "token fehlt.")
    grant: ApiToken | None = None
    if token.startswith(crypto.API_TOKEN_PREFIX):
        grant = db.execute(
            select(ApiToken).where(ApiToken.token_hash == _hash(token))
        ).scalar_one_or_none()
    else:
        row = db.execute(
            select(OAuthRefreshToken).where(OAuthRefreshToken.token_hash == _hash(token))
        ).scalar_one_or_none()
        if row is not None:
            grant = db.get(ApiToken, row.api_token_id)
    if grant is None or grant.oauth_client_id != client.id or grant.revoked_at is not None:
        return
    revoke_grant(db, grant, by="client", request=request)
    db.commit()


def list_connections(db: Session, user_id: int) -> list[dict]:
    """Aktive Verbindungen der Person für ``/einstellungen``.

    Aktiv = nicht widerrufen und mit einem gültigen, unbenutzten
    Refresh-Token.
    """
    now = _now()
    rows = db.execute(
        select(ApiToken, OAuthClient)
        .join(OAuthClient, OAuthClient.id == ApiToken.oauth_client_id)
        .where(ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
        .order_by(ApiToken.created_at.desc())
    ).all()
    out = []
    for grant, client in rows:
        valid_until = db.execute(
            select(OAuthRefreshToken.expires_at)
            .where(
                OAuthRefreshToken.api_token_id == grant.id,
                OAuthRefreshToken.used_at.is_(None),
                OAuthRefreshToken.expires_at > now,
            )
            .order_by(OAuthRefreshToken.expires_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        if valid_until is None:
            continue
        out.append({
            "id": grant.id,
            "client_name": client.client_name,
            "redirect_hosts": sorted({urlsplit(u).hostname or "" for u in client.redirect_uris}),
            "scopes": list(grant.scopes),
            "created_at": grant.created_at.isoformat() if grant.created_at else None,
            "last_used_at": grant.last_used_at.isoformat() if grant.last_used_at else None,
            "use_count": grant.use_count,
            "valid_until": valid_until.isoformat(),
        })
    return out


def cleanup(db: Session, now: datetime | None = None) -> dict:
    """Abgelaufenes aufräumen (täglicher Cleanup-Job).

    - Codes älter als einen Tag
    - Verbindungen, die seit 30 Tagen widerrufen oder ohne gültiges
      Refresh-Token sind (samt Refresh-Tokens per CASCADE)
    - Clients ohne Verbindung, 30 Tage nach der letzten Nutzung
    """
    now = now or _now()
    day_ago = now - timedelta(days=1)
    cutoff = now - timedelta(days=30)
    codes = db.execute(
        OAuthAuthorizationCode.__table__.delete().where(
            OAuthAuthorizationCode.created_at < day_ago
        )
    ).rowcount
    live = select(OAuthRefreshToken.api_token_id).where(
        OAuthRefreshToken.used_at.is_(None), OAuthRefreshToken.expires_at > cutoff
    )
    grants = db.execute(
        ApiToken.__table__.delete().where(
            ApiToken.oauth_client_id.is_not(None),
            ApiToken.created_at < cutoff,
            (ApiToken.revoked_at < cutoff)
            | (ApiToken.revoked_at.is_(None) & ApiToken.id.not_in(live)),
        )
    ).rowcount
    used = select(ApiToken.oauth_client_id).where(ApiToken.oauth_client_id.is_not(None))
    clients = db.execute(
        OAuthClient.__table__.delete().where(
            OAuthClient.id.not_in(used),
            OAuthClient.created_at < cutoff,
            (OAuthClient.last_used_at.is_(None)) | (OAuthClient.last_used_at < cutoff),
        )
    ).rowcount
    return {"oauth_codes": codes, "oauth_grants": grants, "oauth_clients": clients}
