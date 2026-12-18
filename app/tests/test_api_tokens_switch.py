"""Instanzweiter Schalter ``api_tokens_enabled`` (services/api_tokens.py)."""
from __future__ import annotations

from app.models import ApiToken


def _issue(client) -> str:
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "ci", "scopes": ["pages:read"], "expires_in_days": 30},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]["token"]


def _switch(client, enabled: bool) -> None:
    r = client.put("/api/v1/admin/settings", json={"api_tokens_enabled": enabled})
    assert r.status_code == 204, r.text


def _bearer_get(client, token: str):
    return client.get(
        "/api/v1/pages",
        headers={"Authorization": f"Bearer {token}"},
    )


def test_enabled_by_default(client, completed_setup):
    assert client.get("/api/v1/admin/settings").json()["data"]["api_tokens_enabled"] is True
    token = _issue(client)
    assert _bearer_get(client, token).status_code == 200


def test_disabled_rejects_creation(client, completed_setup, db):
    _switch(client, False)
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "ci", "scopes": ["pages:read"], "expires_in_days": 30},
    )
    assert r.status_code == 403
    err = r.json()["error"]
    assert err["code"] == "API_TOKENS_DISABLED"
    assert "abgeschaltet" in err["message"]
    assert db.query(ApiToken).count() == 0


def test_disabled_rejects_existing_token_but_keeps_it(client, completed_setup, db):
    token = _issue(client)
    _switch(client, False)

    r = _bearer_get(client, token)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "API_TOKENS_DISABLED"

    db.expire_all()
    row = db.query(ApiToken).one()
    assert row.revoked_at is None
    assert row.use_count == 0  # abgewiesen, bevor das Token gezählt wird


def test_reenabling_makes_existing_token_valid_again(client, completed_setup, db):
    token = _issue(client)
    _switch(client, False)
    assert _bearer_get(client, token).status_code == 403
    _switch(client, True)
    assert _bearer_get(client, token).status_code == 200


def test_cookie_session_unaffected_when_disabled(client, completed_setup):
    _switch(client, False)
    assert client.get("/api/v1/pages").status_code == 200


def test_ui_hidden_when_disabled(client, completed_setup):
    _switch(client, False)
    dash = client.get("/dashboard").text
    assert 'data-hs="api-tokens-card"' not in dash
    assert 'href="/einstellungen"' not in dash
    assert 'data-hs="nav-api-tokens"' not in dash
    page = client.get("/einstellungen").text
    assert 'data-hs="api-tokens-disabled"' in page
    assert "Neuen Token anlegen" not in page
    assert 'x-data="apiTokens()"' not in page


def test_ui_visible_when_enabled(client, completed_setup):
    dash = client.get("/dashboard").text
    assert 'data-hs="api-tokens-card"' in dash
    assert 'href="/einstellungen"' in dash
    # Menüpunkt in der Hauptleiste direkt hinter dem Postkorb, nicht im Konto-Menü
    nav = dash[: dash.index('class="navbar-nav"', dash.index('class="navbar-nav me-auto"') + 1)]
    assert 'data-hs="nav-api-tokens"' in nav
    page = client.get("/einstellungen").text
    assert 'data-hs="api-tokens-disabled"' not in page
    assert "Neuen Token anlegen" in page


def test_admin_card_has_switch(client, completed_setup):
    html = client.get("/admin/system").text
    assert 'x-model="form.api_tokens_enabled"' in html


def test_tour_help_and_prompt_do_not_mention_api_tokens(client, completed_setup):
    """Rundgang, /hilfe und KI-Prompt erwähnen keine API-Tokens — nichts auszublenden."""
    from app.services import tour

    for step in tour.STEPS:
        assert "token" not in (step.title + step.text).lower(), step.id
    _switch(client, False)
    for path in ("/hilfe", "/hilfe/ki-prompt"):
        body = client.get(path).text
        assert "API-Token" not in body, path
