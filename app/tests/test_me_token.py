"""``GET /api/v1/me`` nennt bei Bearer-Auth den Token und seine wirksamen Scopes.

Externe Werkzeuge (z. B. der Apps-Konnektor im SchulAssistent) lesen
``data.token.scopes``, um vorab zu prüfen, ob sie schreiben dürfen.
„Bounded by Role“: wirksam = ``token.scopes ∩ ROLE_SCOPES[role]``.
"""
from __future__ import annotations


TEACHER_PW = "teacher-pw-12345"


# --- Helpers ------------------------------------------------------------------

def _make_teacher(db, *, email: str = "t@example.com"):
    from app.models import User
    from app.services.crypto import hash_password

    teacher = User(
        email=email,
        first_name="Teo",
        last_name="Teacher",
        password_hash=hash_password(TEACHER_PW),
        role="teacher",
        is_active=True,
        storage_mb=100,
    )
    db.add(teacher)
    db.commit()
    db.refresh(teacher)
    return teacher


def _login_as_teacher(client, db):
    teacher = _make_teacher(db)
    client.cookies.delete("session")
    r = client.post(
        "/api/v1/auth/login",
        json={"email": teacher.email, "password": TEACHER_PW},
    )
    assert r.status_code == 200, r.text
    return teacher


def _issue_token(client, *, scopes: list[str], days: int | None = 30) -> dict:
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "konnektor", "scopes": scopes, "expires_in_days": days},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _me_with_bearer(client, plaintext: str):
    client.cookies.delete("session")
    r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {plaintext}"})
    assert r.status_code == 200, r.text
    return r


def _teacher_role_scopes(db) -> list[str]:
    from app.services import role_scopes

    from app.services import permissions

    role_scopes.invalidate_cache()
    # Nur API-Scopes — die Matrix trägt seit 0032 auch Funktions-Rechte.
    return sorted(role_scopes.load_for_role(db, "teacher") & permissions.api_scope_keys())


# --- Bearer -------------------------------------------------------------------

def test_me_bearer_lists_token_and_effective_scopes(client, completed_setup, db):
    """Token mit konkreten Scopes → ``token.scopes`` = Schnittmenge mit der Rolle."""
    _login_as_teacher(client, db)
    issued = _issue_token(client, scopes=["pages:write", "pages:read"], days=30)

    data = _me_with_bearer(client, issued["token"]).json()["data"]

    # Profil bleibt wie bisher
    assert data["email"] == "t@example.com"
    assert data["role"] == "teacher"

    token = data["token"]
    assert token["id"] == issued["id"]
    assert token["name"] == "konnektor"
    assert token["prefix"] == issued["prefix"]
    assert token["scopes"] == ["pages:read", "pages:write"]
    assert sorted(token["granted_scopes"]) == ["pages:read", "pages:write"]
    assert token["expires_at"] is not None


def test_me_bearer_drops_scope_the_role_lacks(client, completed_setup, db):
    """Scope außerhalb der Rolle steht in ``granted_scopes``, nicht in ``scopes``."""
    from app.services import api_tokens as svc

    teacher = _make_teacher(db)
    # Die UI lehnt admin_only-Scopes für Lehrkräfte ab — so ein Token kann
    # aber übrig bleiben, wenn der Admin die Matrix nachträglich einschränkt.
    _, plaintext = svc.create(
        db, user_id=teacher.id, name="alt", scopes=["pages:read", "audit:read"]
    )
    db.commit()

    token = _me_with_bearer(client, plaintext).json()["data"]["token"]

    assert token["scopes"] == ["pages:read"]
    assert "audit:read" in token["granted_scopes"]
    assert token["expires_at"] is None


def test_me_bearer_follows_role_matrix(client, completed_setup, db):
    """Nimmt der Admin der Rolle einen Scope weg, fällt er aus ``scopes`` heraus."""
    from app.models import User
    from app.services import role_scopes

    _login_as_teacher(client, db)
    issued = _issue_token(client, scopes=["pages:read", "pages:write"])
    admin = db.query(User).filter(User.role == "superadmin").one()
    from app.services import permissions

    permissions.set_grant(
        db, role="teacher", key="pages:write", granted=False, actor_user_id=admin.id
    )
    db.commit()

    token = _me_with_bearer(client, issued["token"]).json()["data"]["token"]

    assert token["scopes"] == ["pages:read"]
    assert sorted(token["granted_scopes"]) == ["pages:read", "pages:write"]


def test_me_bearer_wildcard_gets_all_role_scopes(client, completed_setup, db):
    """Legacy-Wildcard ``["*"]`` → alle Scopes der Rolle, roh bleibt ``["*"]``."""
    from app.services import api_tokens as svc

    teacher = _make_teacher(db)
    _, plaintext = svc.create(db, user_id=teacher.id, name="legacy", scopes=["*"])
    db.commit()

    token = _me_with_bearer(client, plaintext).json()["data"]["token"]

    assert token["scopes"] == _teacher_role_scopes(db)
    assert "audit:read" not in token["scopes"]
    assert token["granted_scopes"] == ["*"]


def test_me_bearer_never_leaks_hash_or_plaintext(client, completed_setup, db):
    """Weder Klartext noch Hash des Tokens tauchen in der Antwort auf."""
    from app.models import ApiToken

    _login_as_teacher(client, db)
    issued = _issue_token(client, scopes=["pages:read"])
    token_hash = db.query(ApiToken).filter(ApiToken.id == issued["id"]).one().token_hash

    r = _me_with_bearer(client, issued["token"])

    assert issued["token"] not in r.text
    assert token_hash not in r.text
    assert "token_hash" not in r.text
    assert set(r.json()["data"]["token"]) == {
        "id", "name", "prefix", "scopes", "granted_scopes", "expires_at",
    }


# --- Cookie-Session -----------------------------------------------------------

def test_me_cookie_session_has_no_token_block(client, completed_setup):
    """Browser-Login: Profil unverändert, ``token`` ist null."""
    r = client.get("/api/v1/me")
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["email"] == completed_setup["email"]
    assert data["role"] == "superadmin"
    assert data["token"] is None
