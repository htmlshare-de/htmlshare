"""share und pages liegen unter derselben Domain: der CSRF-Schutz trägt trotzdem.

``SameSite=Lax`` trennt ``share.X`` und ``pages.X`` nicht, weil beide zur
selben registrierbaren Domain gehören. Der Schutz hängt deshalb am Kopf
``X-CSRF-Token``, den eine Seite auf ``pages.X`` nicht an ``share.X``
schicken kann (keine CORS-Freigabe, Sandbox ohne ``allow-same-origin``).
"""
from __future__ import annotations

import pytest

BODY = {"name": "Von außen"}


def _without_header(client):
    headers = dict(client.headers)
    headers.pop("X-CSRF-Token", None)
    headers.pop("x-csrf-token", None)
    return headers


@pytest.mark.parametrize(
    "origin", [None, "https://pages.example.org", "http://pages.example.org", "null"]
)
def test_post_with_session_but_without_header_is_refused(client, completed_setup, origin):
    headers = _without_header(client)
    if origin:
        headers["Origin"] = origin
    client.headers.clear()
    client.headers.update(headers)
    r = client.post("/api/v1/folders", json=BODY)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "CSRF_INVALID"


def test_wrong_header_is_refused(client, completed_setup):
    client.headers.update({"X-CSRF-Token": "falsch", "Origin": "https://pages.example.org"})
    r = client.post("/api/v1/folders", json=BODY)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "CSRF_INVALID"


def test_same_post_with_header_goes_through(client, completed_setup):
    r = client.post("/api/v1/folders", json=BODY)
    assert r.status_code == 201, r.text


def test_no_cors_permission_for_the_pages_host(client, completed_setup):
    """Eine Vorab-Anfrage von pages.X bekommt keine Erlaubnis für eigene Köpfe."""
    r = client.options(
        "/api/v1/folders",
        headers={
            "Origin": "https://pages.example.org",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-csrf-token, content-type",
        },
    )
    assert "access-control-allow-origin" not in {k.lower() for k in r.headers}
