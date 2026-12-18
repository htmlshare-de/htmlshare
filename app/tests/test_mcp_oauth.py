"""OAuth 2.1 für den MCP-Endpunkt (routers/oauth.py, services/oauth.py, ADR 0007 Phase 2)."""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.models import ApiToken, AuditLog, OAuthAuthorizationCode, OAuthRefreshToken

HOST = "share.example.org"
ISSUER = f"https://{HOST}"
RESOURCE = f"{ISSUER}/api/v1/mcp"
PRM = f"{ISSUER}/.well-known/oauth-protected-resource/api/v1/mcp"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
MCP = "/api/v1/mcp"


# --- Helfer --------------------------------------------------------------------


def _settings(client, **values) -> None:
    r = client.put("/api/v1/admin/settings", json=values)
    assert r.status_code == 204, r.text


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode()).digest()
    ).rstrip(b"=").decode()
    return verifier, challenge


def _register(c, **overrides) -> dict:
    body = {
        "client_name": "Claude",
        "redirect_uris": [CALLBACK],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    body.update(overrides)
    r = c.post("/oauth/register", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _authorize_params(client_id, challenge, **overrides) -> dict:
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": CALLBACK,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": "st-123",
        "scope": "pages:read pages:write pages:upload",
        "resource": RESOURCE,
    }
    params.update(overrides)
    return {k: v for k, v in params.items() if v is not None}


def _consent_data(html: str) -> dict:
    m = re.search(r'<script type="application/json" id="oauth-consent-data">(.*?)</script>',
                  html, re.S)
    assert m, html[:500]
    return json.loads(m.group(1))


def _consent(browser, client_id, challenge, *, approve=True, scopes=None, **overrides):
    r = browser.get("/oauth/authorize?" + urlencode(_authorize_params(client_id, challenge, **overrides)),
                    follow_redirects=False)
    assert r.status_code == 200, r.text
    data = _consent_data(r.text)
    body = {"request": data["request"], "approve": approve}
    if scopes is not None:
        body["scopes"] = scopes
    r = browser.post("/oauth/authorize", json=body)
    assert r.status_code == 200, r.text
    url = r.json()["data"]["redirect_url"]
    assert url.startswith(CALLBACK + "?")
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


def _token(anon, **form):
    return anon.post("/oauth/token", data=form)


def _code_flow(browser, anon, *, scopes=None) -> tuple[dict, dict, str]:
    """Registrieren, einwilligen, Code einlösen → (client, token-Antwort, verifier)."""
    client = _register(anon)
    verifier, challenge = _pkce()
    params = _consent(browser, client["client_id"], challenge, scopes=scopes)
    r = _token(anon, grant_type="authorization_code", code=params["code"],
               code_verifier=verifier, client_id=client["client_id"],
               redirect_uri=CALLBACK, resource=RESOURCE)
    assert r.status_code == 200, r.text
    return client, r.json(), verifier


def _mcp(anon, access, method="tools/list", params=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    return anon.post(MCP, json=body, headers={
        "Authorization": f"Bearer {access}",
        "MCP-Protocol-Version": "2025-11-25",
        "Accept": "application/json, text/event-stream",
    })


@pytest.fixture
def oauth_on(client, completed_setup):
    _settings(client, mcp_enabled=True)
    return client


@pytest.fixture
def anon():
    from app.main import app

    with TestClient(app, base_url=f"http://{HOST}") as c:
        yield c


# --- Metadaten -------------------------------------------------------------------


def test_metadata_uses_https_share_host(oauth_on, anon):
    # Hinter NPM: http auf Port 8000, Host wird durchgereicht.
    headers = {"Host": f"{HOST}:8000", "X-Forwarded-Proto": "http"}
    for path in ("/.well-known/oauth-protected-resource/api/v1/mcp",
                 "/.well-known/oauth-protected-resource"):
        prm = anon.get(path, headers=headers).json()
        assert prm["resource"] == RESOURCE
        assert prm["authorization_servers"] == [ISSUER]
        assert prm["scopes_supported"] == ["pages:read", "pages:write", "pages:upload"]
    asm = anon.get("/.well-known/oauth-authorization-server", headers=headers).json()
    assert asm["issuer"] == ISSUER
    for key in ("authorization_endpoint", "token_endpoint", "registration_endpoint",
                "revocation_endpoint"):
        assert asm[key].startswith(ISSUER + "/oauth/"), asm[key]
    assert asm["code_challenge_methods_supported"] == ["S256"]
    assert "none" in asm["token_endpoint_auth_methods_supported"]
    assert asm["authorization_response_iss_parameter_supported"] is True
    assert "8000" not in json.dumps(asm) and "http://" not in json.dumps(asm)


def test_mcp_401_points_to_resource_metadata(oauth_on, anon):
    r = anon.post(MCP, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    header = r.headers["WWW-Authenticate"]
    assert header.startswith("Bearer ")
    assert f'resource_metadata="{PRM}"' in header
    assert 'scope="pages:read pages:write pages:upload"' in header
    r = _mcp(anon, "sk_unbekannt")
    assert 'error="invalid_token"' in r.headers["WWW-Authenticate"]
    assert f'resource_metadata="{PRM}"' in r.headers["WWW-Authenticate"]


@pytest.mark.parametrize("switch", ["mcp_off", "tokens_off"])
def test_switch_off_disables_all_endpoints(client, completed_setup, anon, switch):
    if switch == "tokens_off":
        _settings(client, mcp_enabled=True, api_tokens_enabled=False)
    for path in ("/.well-known/oauth-protected-resource",
                 "/.well-known/oauth-protected-resource/api/v1/mcp",
                 "/.well-known/oauth-authorization-server"):
        assert anon.get(path).status_code == 404, path
    assert anon.post("/oauth/register", json={"redirect_uris": [CALLBACK]}).status_code == 404
    assert anon.post("/oauth/token", data={"grant_type": "refresh_token"}).status_code == 404
    assert anon.post("/oauth/revoke", data={"token": "x"}).status_code == 404
    r = client.get("/oauth/authorize?client_id=x", follow_redirects=False)
    assert r.status_code == 404
    assert client.get("/api/v1/oauth/connections").status_code == 404


# --- Glücklicher Pfad ------------------------------------------------------------


def test_full_flow_with_login_consent_refresh_and_revoke(oauth_on, anon, completed_setup, db):
    from app.main import app

    client = _register(anon)
    assert client["token_endpoint_auth_method"] == "none"
    assert "client_secret" not in client
    verifier, challenge = _pkce()
    query = urlencode(_authorize_params(client["client_id"], challenge))

    # Browser ohne Sitzung → Anmeldung → zurück zur Einwilligung
    with TestClient(app, base_url=f"http://{HOST}") as browser:
        r = browser.get("/oauth/authorize?" + query, follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == "/anmelden?oauth=1"
        assert 'data-hs="oauth-pending"' in browser.get("/anmelden?oauth=1").text
        browser.get("/healthz")
        browser.headers["X-CSRF-Token"] = browser.cookies.get("csrftoken")
        r = browser.post("/api/v1/auth/login", json={
            "email": completed_setup["email"], "password": completed_setup["password"]})
        assert r.status_code == 200, r.text
        r = browser.get("/dashboard", follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == "/oauth/authorize?" + query
        r = browser.get(r.headers["location"], follow_redirects=False)
        assert r.status_code == 200
        assert r.headers["X-Frame-Options"] == "DENY"
        assert 'data-hs="oauth-client-name">Claude<' in r.text
        assert 'data-hs="oauth-redirect-host">claude.ai<' in r.text
        data = _consent_data(r.text)
        assert [s["key"] for s in data["scopes"]] == ["pages:read", "pages:write", "pages:upload"]
        # Nach der Einwilligungsseite führt /dashboard nicht mehr zurück.
        assert browser.get("/dashboard", follow_redirects=False).status_code == 200
        r = browser.post("/oauth/authorize", json={"request": data["request"], "approve": True})
        assert r.status_code == 200, r.text
        params = {k: v[0] for k, v in
                  parse_qs(urlsplit(r.json()["data"]["redirect_url"]).query).items()}
    assert params["state"] == "st-123"
    assert params["iss"] == ISSUER

    r = _token(anon, grant_type="authorization_code", code=params["code"],
               code_verifier=verifier, client_id=client["client_id"],
               redirect_uri=CALLBACK, resource=RESOURCE)
    assert r.status_code == 200, r.text
    assert r.headers["Cache-Control"] == "no-store"
    tok = r.json()
    assert tok["token_type"] == "Bearer"
    assert tok["expires_in"] == 3600
    assert tok["access_token"].startswith("sk_")
    assert tok["refresh_token"].startswith("rt_")
    assert tok["scope"] == "pages:read pages:write pages:upload"

    # MCP-Werkzeug mit dem Zugriffstoken
    r = _mcp(anon, tok["access_token"])
    assert r.status_code == 200, r.text
    assert len(r.json()["result"]["tools"]) == 6
    r = _mcp(anon, tok["access_token"], "tools/call",
             {"name": "publish_html", "arguments": {"title": "Per OAuth", "html": "<p>x</p>"}})
    assert r.json()["result"]["isError"] is False, r.text
    db.expire_all()
    grant = db.execute(select(ApiToken).where(ApiToken.oauth_client_id.is_not(None))).scalar_one()
    assert grant.use_count == 2
    assert grant.resource == RESOURCE
    # Erscheint nicht in der Token-Liste, sondern unter „Verbundene Apps“
    assert oauth_on.get("/api/v1/api-tokens").json()["data"] == []
    conns = oauth_on.get("/api/v1/oauth/connections").json()["data"]
    assert [c["client_name"] for c in conns] == ["Claude"]
    assert 'data-hs="oauth-connections"' in oauth_on.get("/einstellungen").text

    # Refresh: neues Paar, altes Zugriffstoken gilt nicht mehr
    r = _token(anon, grant_type="refresh_token", refresh_token=tok["refresh_token"],
               client_id=client["client_id"], resource=RESOURCE)
    assert r.status_code == 200, r.text
    tok2 = r.json()
    assert tok2["access_token"] != tok["access_token"]
    assert tok2["refresh_token"] != tok["refresh_token"]
    assert _mcp(anon, tok["access_token"]).status_code == 401
    assert _mcp(anon, tok2["access_token"]).status_code == 200

    # Altes Refresh-Token erneut → abgelehnt, Verbindung beendet (Diebstahlschutz)
    r = _token(anon, grant_type="refresh_token", refresh_token=tok["refresh_token"],
               client_id=client["client_id"])
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_grant"
    assert _mcp(anon, tok2["access_token"]).status_code == 401
    r = _token(anon, grant_type="refresh_token", refresh_token=tok2["refresh_token"],
               client_id=client["client_id"])
    assert r.json()["error"] == "invalid_grant"

    # Audit: alle Schritte, ohne Geheimnisse
    db.expire_all()
    actions = [a.action for a in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars()]
    for action in ("oauth.client.registered", "oauth.consent.granted", "oauth.token.issued",
                   "oauth.token.refreshed", "oauth.refresh.reused", "oauth.token.revoked"):
        assert action in actions, actions
    dump = json.dumps([a.payload for a in db.execute(select(AuditLog)).scalars()])
    for secret in (tok["access_token"], tok["refresh_token"], tok2["access_token"],
                   tok2["refresh_token"], params["code"], verifier):
        assert secret not in dump


def test_revoke_endpoint_and_disconnect_in_ui(oauth_on, anon, db):
    client, tok, _ = _code_flow(oauth_on, anon)
    # RFC 7009: Refresh-Token widerrufen → ganze Verbindung weg
    r = anon.post("/oauth/revoke", data={"token": tok["refresh_token"],
                                         "client_id": client["client_id"]})
    assert r.status_code == 200
    assert _mcp(anon, tok["access_token"]).status_code == 401
    # Unbekanntes Token: trotzdem 200
    assert anon.post("/oauth/revoke", data={"token": "rt_gibtsnicht",
                                            "client_id": client["client_id"]}).status_code == 200

    # „Trennen“ auf /einstellungen
    client2, tok2, _ = _code_flow(oauth_on, anon)
    conns = oauth_on.get("/api/v1/oauth/connections").json()["data"]
    assert len(conns) == 1
    r = oauth_on.post(f"/api/v1/oauth/connections/{conns[0]['id']}/revoke")
    assert r.status_code == 204
    assert _mcp(anon, tok2["access_token"]).status_code == 401
    assert oauth_on.get("/api/v1/oauth/connections").json()["data"] == []
    r = _token(anon, grant_type="refresh_token", refresh_token=tok2["refresh_token"],
               client_id=client2["client_id"])
    assert r.json()["error"] == "invalid_grant"


def test_deny_redirects_with_access_denied(oauth_on, anon, db):
    client = _register(anon)
    _, challenge = _pkce()
    params = _consent(oauth_on, client["client_id"], challenge, approve=False)
    assert params["error"] == "access_denied"
    assert params["state"] == "st-123"
    assert params["iss"] == ISSUER
    assert "code" not in params
    db.expire_all()
    assert db.query(OAuthAuthorizationCode).count() == 0


def test_consent_can_narrow_scopes(oauth_on, anon):
    client, tok, _ = _code_flow(oauth_on, anon, scopes=["pages:read"])
    assert tok["scope"] == "pages:read"
    r = _mcp(anon, tok["access_token"], "tools/call",
             {"name": "publish_html", "arguments": {"title": "X", "html": "<p>x</p>"}})
    assert r.json()["result"]["isError"] is True
    # Mehr als eingewilligt per Refresh: nein
    r = _token(anon, grant_type="refresh_token", refresh_token=tok["refresh_token"],
               client_id=client["client_id"], scope="pages:read pages:write")
    assert r.json()["error"] == "invalid_scope"


# --- Fehlerfälle beim Token ------------------------------------------------------


def _code(oauth_on, anon) -> tuple[dict, str, str]:
    client = _register(anon)
    verifier, challenge = _pkce()
    params = _consent(oauth_on, client["client_id"], challenge)
    return client, params["code"], verifier


def test_wrong_pkce_verifier(oauth_on, anon):
    client, code, _ = _code(oauth_on, anon)
    other, _ = _pkce()
    r = _token(anon, grant_type="authorization_code", code=code, code_verifier=other,
               client_id=client["client_id"], redirect_uri=CALLBACK)
    assert r.status_code == 400
    assert r.json()["error"] == "invalid_grant"


def test_reused_code_is_rejected_and_revokes_grant(oauth_on, anon):
    client, code, verifier = _code(oauth_on, anon)
    form = dict(grant_type="authorization_code", code=code, code_verifier=verifier,
                client_id=client["client_id"], redirect_uri=CALLBACK)
    first = _token(anon, **form)
    assert first.status_code == 200
    second = _token(anon, **form)
    assert second.status_code == 400
    assert second.json()["error"] == "invalid_grant"
    assert _mcp(anon, first.json()["access_token"]).status_code == 401


def test_expired_code(oauth_on, anon, db):
    client, code, verifier = _code(oauth_on, anon)
    db.execute(text("UPDATE oauth_authorization_codes SET expires_at = now() - interval '1 second'"))
    db.commit()
    r = _token(anon, grant_type="authorization_code", code=code, code_verifier=verifier,
               client_id=client["client_id"], redirect_uri=CALLBACK)
    assert r.json()["error"] == "invalid_grant"


def test_mismatched_redirect_uri(oauth_on, anon):
    client = _register(anon)
    _, challenge = _pkce()
    # Nicht registriert: Fehlerseite statt Weiterleitung
    r = oauth_on.get("/oauth/authorize?" + urlencode(_authorize_params(
        client["client_id"], challenge, redirect_uri="https://evil.example/cb")),
        follow_redirects=False)
    assert r.status_code == 400
    assert "location" not in r.headers
    assert 'data-hs="oauth-error"' in r.text
    # Beim Einlösen eine andere redirect_uri
    client, code, verifier = _code(oauth_on, anon)
    r = _token(anon, grant_type="authorization_code", code=code, code_verifier=verifier,
               client_id=client["client_id"], redirect_uri="https://claude.ai/anders")
    assert r.json()["error"] == "invalid_grant"


def test_unknown_client(oauth_on, anon):
    _, challenge = _pkce()
    r = oauth_on.get("/oauth/authorize?" + urlencode(_authorize_params("hsc_gibtsnicht", challenge)),
                     follow_redirects=False)
    assert r.status_code == 400
    assert "location" not in r.headers
    r = _token(anon, grant_type="authorization_code", code="x", code_verifier="y",
               client_id="hsc_gibtsnicht")
    assert r.status_code == 401
    assert r.json()["error"] == "invalid_client"


def test_code_bound_to_client(oauth_on, anon):
    _client, code, verifier = _code(oauth_on, anon)
    other = _register(anon)
    r = _token(anon, grant_type="authorization_code", code=code, code_verifier=verifier,
               client_id=other["client_id"], redirect_uri=CALLBACK)
    assert r.json()["error"] == "invalid_grant"


def test_unsupported_grant_type(oauth_on, anon):
    client = _register(anon)
    r = _token(anon, grant_type="client_credentials", client_id=client["client_id"])
    assert r.json()["error"] == "unsupported_grant_type"


# --- Fehlerfälle bei der Autorisierung -------------------------------------------


def _authorize_error(browser, client_id, **overrides) -> dict:
    _, challenge = _pkce()
    r = browser.get("/oauth/authorize?" + urlencode(_authorize_params(client_id, challenge, **overrides)),
                    follow_redirects=False)
    assert r.status_code == 303, r.text
    assert r.headers["location"].startswith(CALLBACK + "?")
    return {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}


def test_pkce_is_mandatory(oauth_on, anon):
    client = _register(anon)
    for overrides in ({"code_challenge_method": None}, {"code_challenge_method": "plain"},
                      {"code_challenge": None}):
        params = _authorize_error(oauth_on, client["client_id"], **overrides)
        assert params["error"] == "invalid_request", overrides
        assert params["state"] == "st-123"
        assert params["iss"] == ISSUER


def test_wrong_resource_and_response_type(oauth_on, anon):
    client = _register(anon)
    params = _authorize_error(oauth_on, client["client_id"], resource="https://evil.example/mcp")
    assert params["error"] == "invalid_target"
    params = _authorize_error(oauth_on, client["client_id"], response_type="token")
    assert params["error"] == "unsupported_response_type"
    # Groß geschriebener Host und Schrägstrich am Ende sind dieselbe Ressource.
    _, challenge = _pkce()
    r = oauth_on.get("/oauth/authorize?" + urlencode(_authorize_params(
        client["client_id"], challenge, resource=f"HTTPS://SHARE.EXAMPLE.ORG/api/v1/mcp/")),
        follow_redirects=False)
    assert r.status_code == 200


@pytest.mark.parametrize("alias", ["", "/", "/mcp", "/dashboard", "/einstellungen/"])
def test_alias_resource_is_accepted_and_stored_canonical(oauth_on, anon, db, alias):
    """ADR 0012: Eine Ersatzadresse als ``resource`` gilt als MCP-Endpunkt."""
    from app.models import ApiToken

    client = _register(anon)
    verifier, challenge = _pkce()
    params = _consent(oauth_on, client["client_id"], challenge, resource=ISSUER + alias)
    r = _token(anon, grant_type="authorization_code", code=params["code"],
               code_verifier=verifier, client_id=client["client_id"],
               redirect_uri=CALLBACK, resource=ISSUER + alias)
    assert r.status_code == 200, r.text
    access = r.json()["access_token"]
    db.expire_all()
    resources = {t.resource for t in db.query(ApiToken).all() if t.resource}
    assert resources == {RESOURCE}
    # Das Token gilt am Endpunkt und an der Ersatzadresse.
    assert _mcp(anon, access).status_code == 200
    r = anon.post("/dashboard", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                  headers={"Authorization": f"Bearer {access}", "MCP-Protocol-Version": "2025-11-25"})
    assert r.status_code == 200, r.text
    # Eine andere Seite der App bleibt eine fremde Ressource.
    other = _authorize_error(oauth_on, client["client_id"], resource=ISSUER + "/profil")
    assert other["error"] == "invalid_target"


def test_unknown_scope_and_scope_beyond_role(oauth_on, make_teacher, anon):
    client = _register(anon)
    params = _authorize_error(oauth_on, client["client_id"], scope="pages:read users:admin")
    assert params["error"] == "invalid_scope"

    teacher, _uid = make_teacher()
    r = oauth_on.put("/api/v1/permissions/matrix",
                     json={"role": "teacher", "key": "pages:write", "granted": False})
    assert r.status_code == 200, r.text
    try:
        params = _authorize_error(teacher, client["client_id"], scope="pages:write")
        assert params["error"] == "invalid_scope"
        _, challenge = _pkce()
        r = teacher.get("/oauth/authorize?" + urlencode(_authorize_params(
            client["client_id"], challenge)), follow_redirects=False)
        assert r.status_code == 200
        data = _consent_data(r.text)
        assert [s["key"] for s in data["scopes"]] == ["pages:read", "pages:upload"]
        # Mehr wählen als angeboten: abgelehnt
        r = teacher.post("/oauth/authorize", json={
            "request": data["request"], "approve": True, "scopes": ["pages:write"]})
        assert r.status_code == 422
    finally:
        oauth_on.put("/api/v1/permissions/matrix",
                     json={"role": "teacher", "key": "pages:write", "granted": True})


def test_consent_request_bound_to_user(oauth_on, make_teacher, anon):
    client = _register(anon)
    _, challenge = _pkce()
    r = oauth_on.get("/oauth/authorize?" + urlencode(_authorize_params(client["client_id"], challenge)))
    data = _consent_data(r.text)
    teacher, _uid = make_teacher()
    r = teacher.post("/oauth/authorize", json={"request": data["request"], "approve": True})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "OAUTH_REQUEST_EXPIRED"


def test_consent_post_requires_csrf(oauth_on, anon):
    client = _register(anon)
    _, challenge = _pkce()
    r = oauth_on.get("/oauth/authorize?" + urlencode(_authorize_params(client["client_id"], challenge)))
    data = _consent_data(r.text)
    csrf = oauth_on.headers.pop("X-CSRF-Token")
    try:
        r = oauth_on.post("/oauth/authorize", json={"request": data["request"], "approve": True})
        assert r.status_code == 403
        assert r.json()["error"]["code"] == "CSRF_INVALID"
    finally:
        oauth_on.headers["X-CSRF-Token"] = csrf


# --- Registrierung -------------------------------------------------------------


def test_registration_validates_redirect_uris(oauth_on, anon):
    for uris in (["http://claude.ai/cb"], ["https://claude.ai/cb#frag"], ["claude://cb"],
                 [], "https://claude.ai/cb", ["https://user:pw@claude.ai/cb"]):
        r = anon.post("/oauth/register", json={"redirect_uris": uris,
                                               "token_endpoint_auth_method": "none"})
        assert r.status_code == 400, uris
        assert r.json()["error"] == "invalid_redirect_uri"
    r = anon.post("/oauth/register", json={"redirect_uris": [CALLBACK],
                                           "token_endpoint_auth_method": "private_key_jwt"})
    assert r.json()["error"] == "invalid_client_metadata"
    r = anon.post("/oauth/register", content=b"kein json",
                  headers={"Content-Type": "application/json"})
    assert r.json()["error"] == "invalid_client_metadata"


def test_loopback_redirect_ignores_port(oauth_on, anon):
    """Claude Code: http://localhost mit wechselndem Port (RFC 8252 §7.3)."""
    client = _register(anon, redirect_uris=["http://localhost:3118/callback"])
    verifier, challenge = _pkce()
    url = "http://localhost:51234/callback"
    r = oauth_on.get("/oauth/authorize?" + urlencode(_authorize_params(
        client["client_id"], challenge, redirect_uri=url)), follow_redirects=False)
    assert r.status_code == 200
    assert "eigenen Rechner" in r.text
    data = _consent_data(r.text)
    redirect = oauth_on.post("/oauth/authorize", json={"request": data["request"],
                                                       "approve": True}).json()["data"]["redirect_url"]
    assert redirect.startswith(url + "?")
    code = parse_qs(urlsplit(redirect).query)["code"][0]
    r = _token(anon, grant_type="authorization_code", code=code, code_verifier=verifier,
               client_id=client["client_id"], redirect_uri=url)
    assert r.status_code == 200, r.text
    # Anderer Pfad auf localhost: nicht registriert
    r = oauth_on.get("/oauth/authorize?" + urlencode(_authorize_params(
        client["client_id"], challenge, redirect_uri="http://localhost:3118/anders")),
        follow_redirects=False)
    assert r.status_code == 400


def test_confidential_client_needs_secret(oauth_on, anon):
    # RFC 7591 §2: ohne Angabe gilt client_secret_basic.
    reg = anon.post("/oauth/register", json={"redirect_uris": [CALLBACK]}).json()
    assert reg["token_endpoint_auth_method"] == "client_secret_basic"
    assert reg["client_secret"].startswith("cs_")
    verifier, challenge = _pkce()
    code = _consent(oauth_on, reg["client_id"], challenge)["code"]
    form = dict(grant_type="authorization_code", code=code, code_verifier=verifier,
                redirect_uri=CALLBACK)
    r = _token(anon, client_id=reg["client_id"], **form)
    assert r.status_code == 401
    assert r.json()["error"] == "invalid_client"
    r = anon.post("/oauth/token", data=form, auth=(reg["client_id"], "cs_falsch"))
    assert r.status_code == 401
    assert r.headers["WWW-Authenticate"].startswith("Basic")
    # Fehlgeschlagene Client-Prüfung verbraucht den Code nicht.
    r = anon.post("/oauth/token", data=form, auth=(reg["client_id"], reg["client_secret"]))
    assert r.status_code == 200, r.text
    # Secret auch im Formular (client_secret_post) akzeptiert
    r = anon.post("/oauth/token", data=dict(
        grant_type="refresh_token", refresh_token=r.json()["refresh_token"],
        client_id=reg["client_id"], client_secret=reg["client_secret"]))
    assert r.status_code == 200, r.text


# --- Ressourcenbindung ---------------------------------------------------------


def test_oauth_token_only_valid_for_mcp(oauth_on, anon, db):
    _client, tok, _ = _code_flow(oauth_on, anon)
    h = {"Authorization": f"Bearer {tok['access_token']}"}
    for path in ("/api/v1/pages", "/api/v1/me", "/api/v1/folders"):
        assert anon.get(path, headers=h).status_code == 401, path
    db.expire_all()
    grant = db.execute(select(ApiToken).where(ApiToken.oauth_client_id.is_not(None))).scalar_one()
    assert grant.use_count == 0
    assert _mcp(anon, tok["access_token"]).status_code == 200
    # Manuelle sk_-Tokens bleiben überall gültig
    r = oauth_on.post("/api/v1/api-tokens", json={"name": "rest", "scopes": ["pages:read"],
                                                  "expires_in_days": 30})
    manual = r.json()["data"]["token"]
    assert anon.get("/api/v1/pages", headers={"Authorization": f"Bearer {manual}"}).status_code == 200


def test_expired_access_token_is_401_without_audit(oauth_on, anon, db):
    _client, tok, _ = _code_flow(oauth_on, anon)
    db.execute(text("UPDATE api_tokens SET expires_at = now() - interval '1 second' "
                    "WHERE oauth_client_id IS NOT NULL"))
    db.commit()
    r = _mcp(anon, tok["access_token"])
    assert r.status_code == 401
    assert 'error="invalid_token"' in r.headers["WWW-Authenticate"]
    db.expire_all()
    assert db.query(AuditLog).filter(AuditLog.action == "token.expired").count() == 0


def test_cleanup_removes_dead_oauth_rows(oauth_on, anon, db):
    from app.services import oauth as oauth_service

    _client, tok, _ = _code_flow(oauth_on, anon)
    _register(anon)  # nie benutzter Client
    db.execute(text("UPDATE oauth_clients SET created_at = now() - interval '40 days', "
                    "last_used_at = NULL"))
    db.execute(text("UPDATE oauth_authorization_codes SET created_at = now() - interval '2 days'"))
    db.execute(text("UPDATE api_tokens SET created_at = now() - interval '40 days', "
                    "revoked_at = now() - interval '31 days' WHERE oauth_client_id IS NOT NULL"))
    db.commit()
    counts = oauth_service.cleanup(db)
    db.commit()
    assert counts == {"oauth_codes": 1, "oauth_grants": 1, "oauth_clients": 2}
    assert db.query(OAuthRefreshToken).count() == 0


# --- Migration -------------------------------------------------------------------


def test_migration_0024_up_and_down(oauth_on, anon, db):
    from alembic import command
    from alembic.config import Config

    from app.db import engine

    _code_flow(oauth_on, anon)

    def tables() -> set[str]:
        with engine.connect() as conn:
            return set(conn.execute(text(
                "SELECT tablename FROM pg_tables WHERE tablename LIKE 'oauth_%'"
            )).scalars())

    def columns() -> set[str]:
        with engine.connect() as conn:
            return set(conn.execute(text(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_name = 'api_tokens'"
            )).scalars())

    assert tables() == {"oauth_clients", "oauth_authorization_codes", "oauth_refresh_tokens"}
    db.close()
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    command.downgrade(cfg, "0023")
    try:
        assert tables() == set()
        assert not {"oauth_client_id", "resource"} & columns()
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM api_tokens")).scalar_one() == 0
    finally:
        command.upgrade(cfg, "head")
    assert {"oauth_client_id", "resource"} <= columns()
    assert len(tables()) == 3
