"""OAuth 2.1 für den MCP-Endpunkt (ADR 0007, Phase 2; ``services/oauth.py``).

Hinweis: ``from __future__ import annotations`` ist hier — wie in
``routers/auth.py`` — NICHT aktiv, weil slowapi's ``@limiter.limit``-Wrapper
sonst die Auflösung der Annotationen bricht.

Endpunkte (alle 404, solange ``api_tokens_enabled`` und ``mcp_enabled``
nicht beide an sind):

- ``GET /.well-known/oauth-protected-resource[/api/v1/mcp]`` — RFC 9728
- ``GET /.well-known/oauth-authorization-server`` — RFC 8414
- ``POST /oauth/register`` — RFC 7591 (Maschinen-Endpunkt, ohne CSRF)
- ``GET /oauth/authorize`` — Anmeldung + Einwilligungsseite
- ``POST /oauth/authorize`` — Entscheidung (Browser, **mit** CSRF)
- ``POST /oauth/token`` — ``authorization_code`` und ``refresh_token``
  (Maschinen-Endpunkt, ohne CSRF)
- ``POST /oauth/revoke`` — RFC 7009 (Maschinen-Endpunkt, ohne CSRF)
- ``GET /api/v1/oauth/connections`` und
  ``POST /api/v1/oauth/connections/{id}/revoke`` — Übersicht und „Trennen“
  auf ``/einstellungen`` (nur Browser-Sitzung, mit CSRF)
"""
import json
from typing import Annotated, Any, Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import CurrentUser, get_optional_user, require_browser_session
from ..exceptions import AppError, NotFound, ValidationError
from ..models import ApiToken, OAuthClient
from ..rate_limit import limiter
from ..schemas import envelope
from ..services import audit
from ..services import oauth as svc
from ..services import scopes as scopes_catalog
from ..services import settings as settings_repo

router = APIRouter(tags=["oauth"], include_in_schema=False)
api_router = APIRouter(prefix="/api/v1/oauth", tags=["oauth"])
templates = Jinja2Templates(directory="app/templates")

_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}


def _disabled_json() -> JSONResponse:
    return JSONResponse(
        {"error": {"code": "NOT_FOUND", "message": "Nicht gefunden.", "field": None}},
        status_code=404,
    )


def _oauth_error(exc: svc.OAuthError, *, basic: bool = False) -> JSONResponse:
    headers = dict(_NO_STORE)
    if exc.status == 401 and basic:
        headers["WWW-Authenticate"] = 'Basic realm="htmlshare-oauth"'
    return JSONResponse(exc.body(), status_code=exc.status, headers=headers)


async def _form(request: Request) -> dict[str, str]:
    """Formular-Body (``application/x-www-form-urlencoded``) als Text-Dict."""
    try:
        form = await request.form()
    except Exception:  # noqa: BLE001 — kaputter Body
        raise svc.OAuthError("invalid_request", "Formular-Body erwartet.")
    out: dict[str, str] = {}
    for key, value in form.multi_items():
        if not isinstance(value, str):
            raise svc.OAuthError("invalid_request", f"{key}: Text erwartet.")
        if key in out:
            # RFC 6749 §3.1: Parameter dürfen nicht doppelt vorkommen.
            raise svc.OAuthError("invalid_request", f"{key} ist doppelt angegeben.")
        out[key] = value
    return out


# --- Metadaten -------------------------------------------------------------------

@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/api/v1/mcp")
def protected_resource_metadata(db: Annotated[Session, Depends(get_db)]):
    """RFC 9728 — wo der Authorization Server sitzt und welche Scopes es gibt."""
    if not svc.is_enabled(db):
        return _disabled_json()
    return JSONResponse(svc.protected_resource_metadata(db))


@router.get("/.well-known/oauth-authorization-server")
def authorization_server_metadata(db: Annotated[Session, Depends(get_db)]):
    """RFC 8414 — Endpunkte, PKCE S256, Registrierung, ``iss`` in der Antwort."""
    if not svc.is_enabled(db):
        return _disabled_json()
    return JSONResponse(svc.authorization_server_metadata(db))


# --- Registrierung (RFC 7591) ----------------------------------------------------

@router.post("/oauth/register")
@limiter.limit("20/hour")
async def register(request: Request, db: Annotated[Session, Depends(get_db)]):
    if not svc.is_enabled(db):
        return _disabled_json()
    body = await request.body()
    if len(body) > 16 * 1024:
        return _oauth_error(svc.OAuthError("invalid_client_metadata", "Anfrage zu groß."))
    try:
        payload = json.loads(body or b"null")
    except ValueError:
        return _oauth_error(svc.OAuthError("invalid_client_metadata", "Kein gültiges JSON."))
    try:
        client, secret = svc.register_client(db, payload, request)
    except svc.OAuthError as exc:
        db.rollback()
        return _oauth_error(exc)
    db.commit()
    db.refresh(client)
    return JSONResponse(
        svc.registration_response(client, secret), status_code=201, headers=_NO_STORE
    )


# --- Autorisierung ---------------------------------------------------------------

def _error_page(request: Request, db: Session, message: str, status: int = 400) -> HTMLResponse:
    return templates.TemplateResponse(
        "auth/oauth_error.html",
        {
            "request": request,
            "settings": get_settings(),
            "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare"),
            "theme_color": settings_repo.get_scalar(db, "theme_color", "#0d6efd"),
            "message": message,
        },
        status_code=status,
    )


def _no_frames(response: Response) -> Response:
    """Einwilligung nie in fremden Rahmen (Clickjacking)."""
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/oauth/authorize", response_class=HTMLResponse)
def authorize(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[Optional[CurrentUser], Depends(get_optional_user)] = None,
):
    if not svc.is_enabled(db):
        return _error_page(request, db, "Diese Funktion ist auf dieser Instanz nicht verfügbar.", 404)
    q = request.query_params
    for key in ("client_id", "redirect_uri", "response_type", "code_challenge",
                "code_challenge_method", "state", "scope", "resource"):
        if len(q.getlist(key)) > 1:
            return _error_page(request, db, f"Parameter {key} ist doppelt angegeben.")

    client = svc.get_client(db, q.get("client_id"))
    if client is None:
        return _error_page(request, db, "Unbekannte Anwendung (client_id). Bitte die Verbindung in der App neu einrichten.")
    redirect_uri = q.get("redirect_uri") or ""
    if not redirect_uri or not svc.redirect_uri_matches(client.redirect_uris, redirect_uri):
        # Nie an eine nicht registrierte Adresse weiterleiten.
        return _error_page(request, db, "Die Rücksprung-Adresse (redirect_uri) ist für diese Anwendung nicht registriert.")

    state = q.get("state")
    iss = svc.issuer(db)

    def fail(error: str, description: str) -> RedirectResponse:
        params = {"error": error, "error_description": description, "iss": iss}
        if state is not None:
            params["state"] = state
        return RedirectResponse(svc.redirect_with(redirect_uri, params), status_code=303)

    if q.get("response_type") != "code":
        return fail("unsupported_response_type", "Nur response_type=code wird unterstützt.")
    challenge = q.get("code_challenge")
    if q.get("code_challenge_method") != "S256" or not svc.valid_code_challenge(challenge):
        return fail("invalid_request", "PKCE mit code_challenge_method=S256 ist Pflicht.")
    try:
        resource = svc.check_resource(db, q.get("resource"))
        requested = svc.parse_scope(q.get("scope"))
        if requested is not None:
            unknown = [s for s in requested if s not in svc.mcp_scopes(db)]
            if unknown:
                raise svc.OAuthError("invalid_scope", "Nicht unterstützte Scopes: " + " ".join(unknown))
    except svc.OAuthError as exc:
        return fail(exc.error, exc.description)

    if user is None or user.auth_method != "session":
        # Erst anmelden (Passwort oder IServ); danach führt /dashboard hierher zurück.
        response = RedirectResponse("/anmelden?oauth=1", status_code=303)
        response.set_cookie(
            svc.RESUME_COOKIE,
            svc.pack({"q": str(request.url.query)}),
            httponly=True,
            samesite="lax",
            path="/",
            max_age=svc.PENDING_TTL_SECONDS,
        )
        return response

    try:
        scopes = svc.grantable_scopes(db, user.user, requested)
    except svc.OAuthError as exc:
        return fail(exc.error, exc.description)

    blob = svc.pack({
        "cid": client.id,
        "uid": user.id,
        "redirect_uri": redirect_uri,
        "scopes": scopes,
        "challenge": challenge,
        "state": state,
        "resource": resource,
    })
    host = urlsplit(redirect_uri).hostname or ""
    from .web import _ctx  # spät importieren: web importiert viele Services

    ctx = _ctx(request, db, user.user)
    response = templates.TemplateResponse(
        "auth/oauth_consent.html",
        {
            **ctx,
            "user": user.user,
            "client_name": client.client_name,
            "redirect_host": host,
            "is_loopback": svc._is_loopback(host),
            "consent_data": {
                "request": blob,
                "scopes": [
                    {"key": s, "label": scopes_catalog.label_of(s)} for s in scopes
                ],
            },
        },
    )
    response.delete_cookie(svc.RESUME_COOKIE, path="/")
    return _no_frames(response)


@router.post("/oauth/authorize")
async def authorize_decision(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_browser_session)],
):
    """Entscheidung auf der Einwilligungsseite (JSON, CSRF-geschützt)."""
    if not svc.is_enabled(db):
        return _disabled_json()
    try:
        body = await request.json()
    except ValueError:
        raise ValidationError("JSON erwartet.")
    if not isinstance(body, dict):
        raise ValidationError("JSON-Objekt erwartet.")
    data = svc.unpack(body.get("request"))
    if data is None or data.get("uid") != user.id:
        raise AppError(
            400, "OAUTH_REQUEST_EXPIRED",
            "Die Anfrage ist abgelaufen. Bitte die Verbindung in der App neu starten.",
        )
    client = db.get(OAuthClient, data.get("cid"))
    if client is None:
        raise AppError(400, "OAUTH_REQUEST_EXPIRED", "Die Anwendung ist nicht mehr registriert.")

    redirect_uri = data["redirect_uri"]
    params: dict[str, str] = {"iss": svc.issuer(db)}
    if data.get("state") is not None:
        params["state"] = data["state"]

    if body.get("approve") is not True:
        audit.write(
            db, action="oauth.consent.denied", actor_user_id=user.id,
            target_type="oauth_client", target_id=client.id,
            payload={"client_id": client.client_id}, request=request,
        )
        db.commit()
        params.update(error="access_denied", error_description="Die Person hat abgelehnt.")
        return JSONResponse({"data": {"redirect_url": svc.redirect_with(redirect_uri, params)}})

    offered = list(data.get("scopes") or [])
    chosen = body.get("scopes", offered)
    if not isinstance(chosen, list) or not chosen or not set(chosen) <= set(offered):
        raise ValidationError("Bitte mindestens einen der angebotenen Scopes wählen.", field="scopes")
    # Rolle erneut prüfen — sie kann sich seit dem Seitenaufruf geändert haben.
    try:
        scopes = svc.grantable_scopes(db, user.user, [s for s in offered if s in chosen])
    except svc.OAuthError as exc:
        raise ValidationError(exc.description, field="scopes")

    code = svc.create_code(
        db, client=client, user=user.user, redirect_uri=redirect_uri, scopes=scopes,
        code_challenge=data["challenge"], resource=data["resource"],
    )
    audit.write(
        db, action="oauth.consent.granted", actor_user_id=user.id,
        target_type="oauth_client", target_id=client.id,
        payload={
            "client_id": client.client_id,
            "client_name": client.client_name,
            "scopes": scopes,
            "redirect_host": urlsplit(redirect_uri).hostname or "",
        },
        request=request,
    )
    db.commit()
    params["code"] = code
    return JSONResponse(
        {"data": {"redirect_url": svc.redirect_with(redirect_uri, params)}},
        headers=_NO_STORE,
    )


# --- Token und Widerruf (Maschinen-Endpunkte) -----------------------------------

@router.post("/oauth/token")
@limiter.limit("60/minute")
async def token(request: Request, db: Annotated[Session, Depends(get_db)]):
    if not svc.is_enabled(db):
        return _disabled_json()
    authorization = request.headers.get("authorization")
    basic = bool(authorization and authorization.lower().startswith("basic "))
    try:
        form = await _form(request)
        client = svc.authenticate_client(
            db,
            form_client_id=form.get("client_id"),
            form_client_secret=form.get("client_secret"),
            authorization=authorization,
        )
        grant_type = form.get("grant_type")
        if grant_type == "authorization_code":
            body = svc.exchange_code(
                db, client=client, code=form.get("code"),
                code_verifier=form.get("code_verifier"),
                redirect_uri=form.get("redirect_uri"),
                resource=form.get("resource"), request=request,
            )
        elif grant_type == "refresh_token":
            body = svc.refresh(
                db, client=client, refresh_token=form.get("refresh_token"),
                scope=form.get("scope"), resource=form.get("resource"), request=request,
            )
        else:
            raise svc.OAuthError("unsupported_grant_type", "Unterstützt: authorization_code, refresh_token.")
    except svc.OAuthError as exc:
        db.rollback()
        return _oauth_error(exc, basic=basic)
    return JSONResponse(body, headers=_NO_STORE)


@router.post("/oauth/revoke")
@limiter.limit("60/minute")
async def revoke(request: Request, db: Annotated[Session, Depends(get_db)]):
    """RFC 7009 — antwortet auch bei unbekannten Tokens mit 200."""
    if not svc.is_enabled(db):
        return _disabled_json()
    authorization = request.headers.get("authorization")
    basic = bool(authorization and authorization.lower().startswith("basic "))
    try:
        form = await _form(request)
        client = svc.authenticate_client(
            db,
            form_client_id=form.get("client_id"),
            form_client_secret=form.get("client_secret"),
            authorization=authorization,
        )
        svc.revoke_by_token(db, client=client, token=form.get("token"), request=request)
    except svc.OAuthError as exc:
        db.rollback()
        return _oauth_error(exc, basic=basic)
    return Response(status_code=200, headers=_NO_STORE)


# --- Verbundene Apps (/einstellungen) -----------------------------------------

@api_router.get("/connections")
def list_connections(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_browser_session)],
) -> Any:
    if not svc.is_enabled(db):
        return _disabled_json()
    return envelope(svc.list_connections(db, user.id))


@api_router.post("/connections/{grant_id}/revoke", status_code=204)
def disconnect(
    grant_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_browser_session)],
):
    """„Trennen“: Verbindung sofort beenden (auch wenn der Schalter aus ist)."""
    grant = db.get(ApiToken, grant_id)
    if grant is None or grant.user_id != user.id or grant.oauth_client_id is None:
        raise NotFound("oauth_connection", "Verbindung nicht gefunden.")
    if grant.revoked_at is None:
        svc.revoke_grant(db, grant, by="self", request=request)
        db.commit()
    return Response(status_code=204)
