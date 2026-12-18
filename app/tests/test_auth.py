"""Login + Logout + Password-Change.

Login per Email (siehe docs/adr/0002-email-as-username.md).
"""
from __future__ import annotations


def test_login_success_sets_cookie(client, completed_setup):
    client.cookies.delete("session")  # neuer Browser-Lauf
    r = client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"], "password": completed_setup["password"]},
    )
    assert r.status_code == 200
    assert "session" in r.cookies
    me = client.get("/api/v1/me")
    assert me.status_code == 200
    assert me.json()["data"]["email"] == completed_setup["email"]


def test_login_wrong_password_audited(client, completed_setup):
    client.cookies.delete("session")
    r = client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"], "password": "wrong"},
    )
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "AUTH_REQUIRED"


def test_logout_clears_session(client, completed_setup):
    # bereits eingeloggt durch Wizard
    assert client.get("/api/v1/me").status_code == 200
    r = client.post("/api/v1/auth/logout")
    assert r.status_code == 204
    assert client.get("/api/v1/me").status_code == 401


def test_password_change_requires_current(client, completed_setup):
    r = client.post(
        "/api/v1/auth/password-change",
        json={"current_password": "wrong", "new_password": "a-fresh-very-long-pw"},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "FIELD_INVALID"


def test_password_change_success(client, completed_setup):
    r = client.post(
        "/api/v1/auth/password-change",
        json={
            "current_password": completed_setup["password"],
            "new_password": "another-fresh-very-long-pw",
        },
    )
    assert r.status_code == 200
    # Alter Login muss jetzt scheitern, neuer klappt
    client.cookies.delete("session")
    bad = client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"], "password": completed_setup["password"]},
    )
    assert bad.status_code == 401
    good = client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"], "password": "another-fresh-very-long-pw"},
    )
    assert good.status_code == 200


def test_login_email_case_insensitive(client, completed_setup):
    """Email-Vergleich ist case-insensitive (Std/UX)."""
    client.cookies.delete("session")
    r = client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"].upper(), "password": completed_setup["password"]},
    )
    assert r.status_code == 200
