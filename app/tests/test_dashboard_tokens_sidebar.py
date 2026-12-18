"""Sidebar-Kachel "API-Tokens" im Dashboard — demnächst ablaufende Tokens."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


def _issue_token(client, *, name: str, days: int | None) -> dict:
    """Token via /api/v1/api-tokens anlegen; gibt das Envelope-`data`-Objekt."""
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": name, "scopes": ["pages:read"], "expires_in_days": days},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def test_dashboard_token_sidebar_empty_state(client, completed_setup):
    """Ohne demnächst ablaufende Tokens zeigt die Kachel den Hinweistext."""
    r = client.get("/dashboard")
    assert r.status_code == 200
    assert "API-Tokens" in r.text
    assert "Keine API-Tokens laufen in den nächsten 14 Tagen ab" in r.text


def test_dashboard_token_sidebar_lists_expiring(client, completed_setup):
    """Token mit Ablauf in 5 Tagen erscheint mit Name + Tage-Badge."""
    _issue_token(client, name="CI-Pipeline", days=5)

    r = client.get("/dashboard")
    assert r.status_code == 200
    body = r.text
    # Kachel-Header + Eintrag
    assert "API-Tokens" in body
    assert "CI-Pipeline" in body
    # Restdauer wird als Badge angezeigt; tolerant zu Spacing-Variationen
    assert "5&nbsp;d" in body or "5 d" in body
    # Empty-State darf NICHT mehr erscheinen
    assert "Keine API-Tokens laufen" not in body


def test_dashboard_token_sidebar_excludes_unlimited_and_far_future(
    client, completed_setup
):
    """Tokens ohne Ablauf und Tokens mit Ablauf > 14d tauchen nicht auf."""
    _issue_token(client, name="UnbegrenztToken", days=None)
    _issue_token(client, name="FernToken", days=30)

    r = client.get("/dashboard")
    body = r.text
    assert "UnbegrenztToken" not in body
    assert "FernToken" not in body
    assert "Keine API-Tokens laufen in den nächsten 14 Tagen ab" in body


def test_dashboard_token_sidebar_excludes_revoked(client, completed_setup, db):
    """Widerrufene Tokens (revoked_at gesetzt) erscheinen nicht in der Kachel."""
    issued = _issue_token(client, name="GleichWiderrufen", days=3)
    token_id = issued["id"]
    r_rev = client.post(f"/api/v1/api-tokens/{token_id}/revoke")
    assert r_rev.status_code == 204

    r = client.get("/dashboard")
    body = r.text
    assert "GleichWiderrufen" not in body
    assert "Keine API-Tokens laufen in den nächsten 14 Tagen ab" in body


def test_dashboard_token_sidebar_excludes_expired(client, completed_setup, db):
    """Bereits abgelaufene Tokens gehören nicht in die "demnächst"-Erinnerung."""
    from app.models import ApiToken

    issued = _issue_token(client, name="LaengstAb", days=3)
    row = db.query(ApiToken).filter(ApiToken.id == issued["id"]).first()
    row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()

    r = client.get("/dashboard")
    body = r.text
    assert "LaengstAb" not in body
    assert "Keine API-Tokens laufen in den nächsten 14 Tagen ab" in body


def test_dashboard_token_sidebar_isolates_users(client, completed_setup, db):
    """Tokens eines anderen Users tauchen in der eigenen Kachel nicht auf."""
    from app.models import ApiToken, User
    from app.services.crypto import hash_password

    other = User(
        email="other@example.com",
        first_name="Otto",
        last_name="Other",
        password_hash=hash_password("other-pw-12345"),
        role="teacher",
        is_active=True,
        invited_by=1,
    )
    db.add(other)
    db.commit()
    db.refresh(other)

    foreign = ApiToken(
        user_id=other.id,
        name="FremdToken",
        token_hash="x" * 64,
        prefix="sk_fxxx",
        scopes=["pages:read"],
        expires_at=datetime.now(timezone.utc) + timedelta(days=2),
    )
    db.add(foreign)
    db.commit()

    r = client.get("/dashboard")
    body = r.text
    assert "FremdToken" not in body
    assert "Keine API-Tokens laufen in den nächsten 14 Tagen ab" in body
