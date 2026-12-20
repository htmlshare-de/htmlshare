"""Host-Dispatch, CSRF und Terms-Enforcement-Middleware.

**Host-Dispatch:**
Eine FastAPI-Instanz bedient zwei Subdomains:
- ``share_host`` (z. B. ``share.example.org``) bedient App-UI, API, Admin,
  Setup und Webhooks. Cookies leben hier.
- ``pages_host`` (z. B. ``pages.example.org``) bedient ausschließlich
  ``/p/...``, ``/f/...``, ``/pv/...`` (signierte Vorschau), ``/static/...`` und ``/healthz``. Cookies sind
  dort nicht erreichbar (Cross-Origin), damit Schüler-HTML keine
  Session-Cookies leaken kann. ``/static`` ist freigegeben, damit die
  Schüler-Templates (Unlock, Folder-Index, Expired) Bootstrap/Icons/CSS
  laden können — es sind nur GET-only, öffentliche Build-Artefakte.

Solange ``setup_complete=false`` ist, sind die Hosts noch nicht gesetzt
und der Dispatch lässt alles durch — sonst könnte man den Wizard nicht
ausführen.

**CSRF:**
``starlette-csrf`` schützt POST/PUT/PATCH/DELETE auf Cookie-Sessions.
Bearer-Auth-Routen werden ausgenommen — ein gestohlener
``sk_``-Token-User ist nicht über einen Cookie-CSRF-Vektor erreichbar.

**Terms-Enforcement:**
Blockt schreibende Requests von Cookie-eingeloggten Usern, die den
Nutzungsbedingungen noch nicht (oder nicht aktuell) zugestimmt haben.
Bearer-Tokens sind ausgenommen — Acceptance ist an die Browser-Sitzung
gebunden, nicht an M2M-Tokens.
"""
from __future__ import annotations

import os
import re
import secrets
from datetime import datetime, timezone

from fastapi.responses import JSONResponse
from sqlalchemy import select
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from .db import SessionLocal
from .models import User, UserSession
from .services import legal as legal_svc
from .services import settings as settings_repo
from .services.oauth import MCP_ALIAS_PATHS, MCP_PATH

# Pfade, die immer beide Hosts erreichen dürfen.
ALWAYS_ALLOWED_PATHS = {"/healthz", "/readyz"}

# Pfade, die auf pages.X durchgelassen werden:
# /p/       – einzelne Seite (inkl. Asset-Subpfade und /unlock)
# /f/       – Ordner-Index (inkl. /unlock)
# /pv/      – signierte Vorschau privater Seiten (Token statt Cookie)
# /rv/      – Ansicht eines gespeicherten Stands für die Lehrkraft (Token)
# /static/  – Bootstrap, Icons, eigenes CSS/JS für die Schüler-Templates.
#             Statische, öffentliche Build-Artefakte — keine Cookies, nur GET.
PAGES_HOST_PREFIXES = ("/p/", "/f/", "/pv/", "/rv/", "/static/")


def _hostname(request: Request) -> str:
    """Hostname ohne Port, lowercase."""
    host = request.headers.get("host", "").split(":", 1)[0].lower()
    return host


def _is_pages_path(path: str) -> bool:
    return any(path.startswith(p) for p in PAGES_HOST_PREFIXES)


class HostDispatchMiddleware(BaseHTTPMiddleware):
    """Erlaubt nur Page-Auslieferung auf pages.X; redirected /p/* auf share.X."""

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if path in ALWAYS_ALLOWED_PATHS:
            return await call_next(request)

        # Vor dem Setup: keine Host-Prüfung — Wizard muss von überall laufen.
        with SessionLocal() as db:
            if not settings_repo.is_setup_complete(db):
                return await call_next(request)
            share_host = settings_repo.get_scalar(db, "share_host", "")
            pages_host = settings_repo.get_scalar(db, "pages_host", "")

        host = _hostname(request)
        is_share = host == share_host.lower() if share_host else False
        is_pages = host == pages_host.lower() if pages_host else False

        # Unbekannter Host (z. B. Direkt-IP) → wir lassen API durch, blocken Page-Pfade.
        if not is_share and not is_pages:
            if _is_pages_path(path):
                return JSONResponse(
                    {
                        "error": {
                            "code": "WRONG_HOST",
                            "message": (
                                "Seiten werden nur unter "
                                f"https://{pages_host} oder für private Seiten "
                                f"unter https://{share_host} ausgeliefert."
                            ),
                            "field": None,
                        }
                    },
                    status_code=421,
                )
            return await call_next(request)

        # pages.X: nur /p/* erlaubt, alles andere 404
        if is_pages and not _is_pages_path(path):
            return JSONResponse(
                {
                    "error": {
                        "code": "NOT_FOUND",
                        "message": "Auf dieser Subdomain werden nur geteilte Seiten ausgeliefert.",
                        "field": None,
                    }
                },
                status_code=404,
            )

        # share.X mit /p/* → für Public/Password-Pages auf pages.X umleiten.
        # (Private Pages werden im Page-Router selbst auf share.X bedient.)
        if is_share and _is_pages_path(path):
            # Wir entscheiden im Router, ob Redirect oder direkte Auslieferung;
            # die Middleware leitet hier nicht um, damit der Router den
            # ``is_public``-Check machen kann.
            return await call_next(request)

        return await call_next(request)


# Ersatzadressen für den MCP-Endpunkt (ADR 0012): Adressen, die Lehrkräfte
# aus Versehen als Konnektor-URL eintragen (Browserzeile oder nur die Domain).
# Die Liste (``MCP_ALIAS_PATHS``) steht in services/oauth.py, weil auch
# ``check_resource`` sie braucht.


def _normalized_path(path: str) -> str:
    return path.rstrip("/") or "/"


def _is_json_request(scope: Scope) -> bool:
    for name, value in scope.get("headers") or ():
        if name == b"content-type":
            media = value.decode("latin-1").split(";", 1)[0].strip().lower()
            return media == "application/json"
    return False


class McpAliasMiddleware:
    """JSON-POST an eine Ersatzadresse → intern ``/api/v1/mcp`` (ADR 0012).

    Greift nur auf dem Share-Host, nach abgeschlossenem Setup, bei ``POST``
    mit ``Content-Type: application/json`` an einen Pfad aus
    ``MCP_ALIAS_PATHS``. Alles andere läuft unverändert weiter. Der Pfad
    wird vor der CSRF-Prüfung umgeschrieben, danach gelten alle Prüfungen
    des MCP-Endpunkts. Der ursprüngliche Pfad steht in
    ``request.state.mcp_alias``.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method") == "POST"
            and _normalized_path(scope.get("path", "")) in MCP_ALIAS_PATHS
            and _is_json_request(scope)
            and self._on_share_host(scope)
        ):
            alias = _normalized_path(scope["path"])
            scope = dict(scope)
            scope["path"] = MCP_PATH
            scope["raw_path"] = MCP_PATH.encode("ascii")
            state = dict(scope.get("state") or {})
            state["mcp_alias"] = alias
            scope["state"] = state
        await self.app(scope, receive, send)

    @staticmethod
    def _on_share_host(scope: Scope) -> bool:
        host = _hostname(Request(scope))
        with SessionLocal() as db:
            if not settings_repo.is_setup_complete(db):
                return False
            share_host = str(settings_repo.get_scalar(db, "share_host", "") or "")
        return bool(share_host) and host == share_host.lower()


class DoubleSubmitCSRFMiddleware:
    """Synchronizer-Token-Pattern mit Double-Submit-Cookie.

    Verhalten:
    - Sichere Methoden (GET/HEAD/OPTIONS): lässt durch, generiert das
      CSRF-Cookie, falls noch nicht vorhanden. Ausnahme: die öffentliche
      Hilfe und was sie nachlädt (``NO_COOKIE_PATHS``) — dort gibt es kein
      Formular, also auch kein Cookie.
    - Unsichere Methoden (POST/PUT/PATCH/DELETE):
        * Bearer-Auth-Request (``Authorization: Bearer …``) → CSRF-frei
          (kein Cookie, keine CSRF-Angriffsoberfläche).
        * Pfad in ``exempt_patterns`` (Regex) → durchlassen.
        * Sonst Cookie ``csrftoken`` und Header ``X-CSRF-Token`` müssen
          existieren UND übereinstimmen.
    """

    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
    COOKIE_NAME = "csrftoken"
    HEADER_NAME = "x-csrf-token"
    # Abrufe ohne Cookie: die
    # öffentliche Hilfe, die Sitemap und die Dateien, die eine solche Seite
    # nachlädt — auch Video, Vorschaubild und Untertitel der öffentlichen
    # Videos. Die Seite ``/info/video/<name>`` selbst bleibt, wie sie ist.
    # Die Prüfung beim Absenden bleibt unberührt: Jede Seite mit Formular
    # legt das Cookie bei ihrem eigenen Abruf an.
    NO_COOKIE_PATHS = re.compile(
        r"^(/info/hilfe(/.*)?|/info/video/[^/]+/datei/.*|/sitemap\.xml|/static/.*|/branding/.*)$"
    )

    def __init__(
        self,
        app: ASGIApp,
        exempt_patterns: list[str] | None = None,
    ) -> None:
        self.app = app
        self.exempt = [re.compile(p) for p in (exempt_patterns or [])]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request = Request(scope, receive)
        method = request.method.upper()
        path = request.url.path

        if method in self.SAFE_METHODS:
            if self.NO_COOKIE_PATHS.match(path):
                await self.app(scope, receive, send)
                return
            await self._ensure_cookie(scope, receive, send, request)
            return

        if any(p.match(path) for p in self.exempt):
            await self.app(scope, receive, send)
            return

        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            await self.app(scope, receive, send)
            return

        cookie_token = request.cookies.get(self.COOKIE_NAME)
        header_token = request.headers.get(self.HEADER_NAME)
        if not cookie_token or not header_token or not secrets.compare_digest(
            cookie_token, header_token
        ):
            response = JSONResponse(
                {
                    "error": {
                        "code": "CSRF_INVALID",
                        "message": "Sicherheits-Token fehlt oder ist falsch. Bitte Seite neu laden.",
                        "field": None,
                    }
                },
                status_code=403,
            )
            await response(scope, receive, send)
            return

        await self.app(scope, receive, send)

    async def _ensure_cookie(
        self, scope: Scope, receive: Receive, send: Send, request: Request
    ) -> None:
        """Bei GET ohne CSRF-Cookie: Cookie auf der Response setzen."""
        existing = request.cookies.get(self.COOKIE_NAME)
        new_token = existing or secrets.token_urlsafe(32)

        async def _send(message):
            if message["type"] == "http.response.start" and not existing:
                headers = list(message.get("headers", []))
                # Kein HttpOnly: JS (htmx/Alpine) muss das Cookie lesen,
                # um den X-CSRF-Token-Header zu setzen (Double-Submit).
                cookie = f"{self.COOKIE_NAME}={new_token}; Path=/; SameSite=Lax"
                headers.append((b"set-cookie", cookie.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, _send)


# Pfade, die in fremde Seiten eingebettet werden dürfen: Freigaben, Ordner,
# signierte Vorschau, gespeicherte Stände. Alles andere ist App-Oberfläche.
FRAMEABLE_PREFIXES = ("/p/", "/f/", "/pv/", "/rv/")

HSTS_VALUE = b"max-age=31536000"


def _cookie_has_secure(value: bytes) -> bool:
    return any(part.strip().lower() == b"secure" for part in value.split(b";")[1:])


class SecurityHeadersMiddleware:
    """Globale Security-Header und ``Secure`` an Cookies.

    Läuft als äußerste Schicht und sieht damit auch die Antworten der anderen
    Middlewares. Ein Header, den die Route selbst gesetzt hat, bleibt stehen
    (z. B. die CSP der Freigaben, ``DENY`` auf der OAuth-Einwilligung).

    - ``X-Content-Type-Options`` und ``Referrer-Policy``: immer.
    - Frame-Schutz (gleiche Herkunft): überall außer auf den
      Auslieferungspfaden, die absichtlich einbettbar sind.
    - Nur wenn die Anfrage über https kam (``--proxy-headers`` und
      ``TRUSTED_PROXIES``): HSTS, und jedes ``Set-Cookie`` bekommt ``Secure``.
      Über http (Setup-Wizard per IP, Tests) bleibt alles wie zuvor.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        https = scope.get("scheme") == "https"
        frameable = scope.get("path", "").startswith(FRAMEABLE_PREFIXES)

        async def _send(message):
            if message["type"] == "http.response.start":
                message["headers"] = self._harden(
                    list(message.get("headers", [])), https, frameable
                )
            await send(message)

        await self.app(scope, receive, _send)

    @staticmethod
    def _harden(
        headers: list[tuple[bytes, bytes]], https: bool, frameable: bool
    ) -> list[tuple[bytes, bytes]]:
        present = {name.lower() for name, _ in headers}

        def default(name: bytes, value: bytes) -> None:
            if name not in present:
                headers.append((name, value))

        default(b"x-content-type-options", b"nosniff")
        default(b"referrer-policy", b"same-origin")

        # ``frame-ancestors`` sticht ``X-Frame-Options``. Setzt die Route
        # eines von beiden selbst, bleibt ihre Vorgabe unangetastet.
        if not frameable and not present & {
            b"x-frame-options", b"content-security-policy"
        }:
            headers.append((b"x-frame-options", b"SAMEORIGIN"))
            headers.append((b"content-security-policy", b"frame-ancestors 'self'"))

        if https:
            default(b"strict-transport-security", HSTS_VALUE)
            headers = [
                (name, value + b"; Secure")
                if name.lower() == b"set-cookie" and not _cookie_has_secure(value)
                else (name, value)
                for name, value in headers
            ]
        return headers


CSRF_EXEMPT_PATTERNS = [
    r"^/healthz$",
    r"^/webhooks/.*",                # GitHub-Webhooks: HMAC-Signatur statt CSRF
    r"^/auth/invite/[^/]+$",         # Token-basierte Auth (kein Cookie)
    r"^/auth/reset/[^/]+$",
    r"^/auth/join/[^/]+$",           # Einladungscode (ADR 0006), kein Cookie
    # Eingaben der Schüler:innen (routers/responses_public.py): kein Cookie,
    # Berechtigung allein über den Code im Kopf X-HS-Code.
    r"^/p/[^/]+/_hs/",
    # Passwortabfrage einer Freigabe (routers/public_pages.py): ein schlichtes
    # HTML-Formular ohne Skript, das den Kopf X-CSRF-Token nicht mitschicken
    # kann. Der Nachweis ist das Passwort im Formular, keine Sitzung; ein
    # fremder Aufruf könnte höchstens mit dem richtigen Passwort ein
    # Unlock-Cookie für genau diese Freigabe setzen.
    r"^/[pf]/[^/]+/unlock$",
    # „Seite melden“ (routers/reports_public.py): schlichtes HTML-Formular
    # ohne Skript und ohne Sitzung. Es legt höchstens eine Meldung an, die
    # ein Mensch prüft; an einem Konto ändert es nichts.
    r"^/melden$",
    # MCP-Endpunkt (routers/mcp.py): nimmt nur Bearer-Tokens an und weist
    # Cookie-Sitzungen selbst mit 403 ab — kein CSRF-Vektor. Ohne die
    # Ausnahme bekäme ein Aufruf ganz ohne Token 403 statt 401.
    r"^/api/v1/mcp$",
    # Einmal-Adresse fürs Ablegen eines Videos (routers/video_upload.py):
    # Der Nachweis ist der Token in der Adresse, keine Sitzung. Ein fremder
    # Aufruf ohne Token legt nichts an. ``/status`` liest nur (GET).
    r"^/vu/[^/]+$",
    # OAuth-Maschinen-Endpunkte (routers/oauth.py, ADR 0007 Phase 2): Aufrufer
    # sind Server von claude.ai/ChatGPT ohne Cookie; sie authentisieren sich
    # mit Code + PKCE-Verifier, Refresh-Token oder Client-Secret. Die
    # Einwilligung (POST /oauth/authorize) bleibt CSRF-geschützt.
    r"^/oauth/token$",
    r"^/oauth/register$",
    r"^/oauth/revoke$",
]


class TermsEnforcementMiddleware(BaseHTTPMiddleware):
    """Blockiert schreibende Cookie-Requests ohne aktuelle Nutzungsbedingungs-
    Zustimmung.

    Verhalten:
    - GET/HEAD/OPTIONS laufen immer durch (Modal selbst muss ladbar bleiben).
    - Bearer-Tokens sind ausgenommen — Acceptance ist Browser-gebunden.
    - Carve-outs: Auth-, Setup-, Self-Service-Terms-, Legal-Admin-,
      Health-, Static-, Branding-, Webhook- und Docs-Pfade.
    - Sonst: User per Session-Cookie auflösen, Acceptance-Check, bei
      fehlender Zustimmung 403 ``TERMS_NOT_ACCEPTED``.

    Eigene DB-Session, weil Middleware vor der Route-DB-Dep läuft. Bei
    Lazy-Seed wird die Session committet.
    """

    SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

    EXEMPT_PATTERNS = [
        re.compile(r"^/healthz$"),
        re.compile(r"^/readyz$"),
        re.compile(r"^/auth/.*"),                          # Token-Redeem
        re.compile(r"^/setup(?:/.*)?$"),
        re.compile(r"^/api/v1/auth/.*"),
        re.compile(r"^/api/v1/setup/.*"),
        re.compile(r"^/api/v1/me/terms$"),
        re.compile(r"^/api/v1/me/accept-terms$"),
        re.compile(r"^/api/v1/me/reject-terms$"),
        re.compile(r"^/api/v1/admin/legal/.*"),            # Admin editiert eigene ToS
        re.compile(r"^/static/.*"),
        re.compile(r"^/branding/.*"),
        re.compile(r"^/manifest\.webmanifest$"),
        re.compile(r"^/docs.*"),
        re.compile(r"^/redoc.*"),
        re.compile(r"^/openapi\.json$"),
        re.compile(r"^/webhooks/.*"),
        re.compile(r"^/vu/[^/]+$"),                        # Token in der Adresse, keine Sitzung
    ]

    async def dispatch(self, request: Request, call_next):
        # Test-Bypass analog zu DISABLE_RATE_LIMIT / DISABLE_SCHEDULER.
        # Bestands-Tests legen User per API an und erwarten direkte
        # Mutationen ohne separate ToS-Acceptance — ohne diesen Schalter
        # wären 87 Bestandstests anzupassen. Produktion setzt die Var
        # nicht.
        if os.environ.get("DISABLE_TERMS_ENFORCEMENT", "").lower() in (
            "1",
            "true",
            "yes",
        ):
            return await call_next(request)

        if request.method.upper() in self.SAFE_METHODS:
            return await call_next(request)

        path = request.url.path
        if any(p.match(path) for p in self.EXEMPT_PATTERNS):
            return await call_next(request)

        auth = request.headers.get("authorization", "")
        if auth.lower().startswith("bearer "):
            return await call_next(request)

        session_token = request.cookies.get("session")
        if not session_token:
            return await call_next(request)

        with SessionLocal() as db:
            # Vor Setup-Abschluss greifen die Bedingungen noch nicht — der
            # Wizard schließt den Admin gerade erst an.
            if not settings_repo.is_setup_complete(db):
                return await call_next(request)
            sess = db.execute(
                select(UserSession).where(UserSession.token == session_token)
            ).scalar_one_or_none()
            now = datetime.now(timezone.utc)
            if sess is None or sess.expires_at <= now:
                return await call_next(request)
            user = db.get(User, sess.user_id)
            if user is None or not user.is_active or user.deleted_at is not None:
                return await call_next(request)
            state = legal_svc.get_current_terms(db)
            db.commit()  # Lazy-Seed-Persistenz
            if legal_svc.needs_acceptance(user, state):
                return JSONResponse(
                    {
                        "error": {
                            "code": "TERMS_NOT_ACCEPTED",
                            "message": (
                                "Bitte stimme zuerst den aktuellen "
                                "Nutzungsbedingungen zu, bevor du Änderungen "
                                "vornimmst."
                            ),
                            "field": None,
                        }
                    },
                    status_code=403,
                )

        return await call_next(request)
