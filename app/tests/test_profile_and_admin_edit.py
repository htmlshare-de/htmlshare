"""Tests für die drei Folge-Blöcke (Etappen A/B/C):

1. Default-Deny: require_admin lehnt Bearer ab
2. Self-Service-Profil-Edit (PUT /api/v1/me)
3. Admin-Edit für first_name/last_name/email (PUT /api/v1/admin/users/{uid})
"""
from __future__ import annotations


def _make_teacher(db, *, email: str = "t@example.com", password: str = "teacher-pw-12345"):
    from app.models import User
    from app.services.crypto import hash_password

    teacher = User(
        email=email,
        first_name="Teo",
        last_name="Teacher",
        password_hash=hash_password(password),
        role="teacher",
        is_active=True,
        storage_mb=100,
    )
    db.add(teacher)
    db.commit()
    db.refresh(teacher)
    return teacher


# --- Block 1: Default-Deny ---------------------------------------------------

def test_admin_api_rejects_bearer_with_wildcard(client, completed_setup):
    """Admin-Endpoints lehnen Bearer-Tokens ab — auch Wildcard."""
    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "wild", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    client.cookies.delete("session")

    r = client.get(
        "/api/v1/admin/users",
        headers={"Authorization": f"Bearer {issued['token']}"},
    )
    assert r.status_code == 403


def test_me_endpoint_still_accepts_bearer(client, completed_setup):
    """/api/v1/me bleibt bewusste Ausnahme — Identitäts-Probe."""
    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "probe", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    client.cookies.delete("session")

    r = client.get("/api/v1/me", headers={"Authorization": f"Bearer {issued['token']}"})
    assert r.status_code == 200
    assert r.json()["data"]["email"] == completed_setup["email"]


def test_theme_endpoint_rejects_bearer(client, completed_setup):
    """/api/v1/me/theme ist Cookie-only (UI-Präferenz, kein M2M)."""
    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "wild", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    client.cookies.delete("session")

    r = client.post(
        "/api/v1/me/theme",
        data={"pref": "dark"},
        headers={"Authorization": f"Bearer {issued['token']}"},
    )
    assert r.status_code == 403


# --- Block 2: Profil-Edit ----------------------------------------------------

def test_profile_update_changes_name(client, completed_setup, db):
    """PUT /me aktualisiert first_name/last_name."""
    from app.models import User

    r = client.put(
        "/api/v1/me",
        json={"first_name": "Anna-Maria", "last_name": "Schmidt-Mueller"},
    )
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["first_name"] == "Anna-Maria"
    assert d["last_name"] == "Schmidt-Mueller"
    assert d["display_name"] == "Anna-Maria Schmidt-Mueller"

    user = db.query(User).filter(User.email == completed_setup["email"]).first()
    assert user.first_name == "Anna-Maria"


def test_profile_update_audits_only_when_changed(client, completed_setup, db):
    """Wenn nichts geändert wird, kein Audit-Event."""
    from app.models import AuditLog, User

    user = db.query(User).filter(User.email == completed_setup["email"]).first()
    r = client.put(
        "/api/v1/me",
        json={"first_name": user.first_name, "last_name": user.last_name},
    )
    assert r.status_code == 200
    rows = db.query(AuditLog).filter(AuditLog.action == "user.profile_updated").all()
    assert rows == []


def test_profile_update_audit_payload(client, completed_setup, db):
    """Audit user.profile_updated mit self_service=True + changes-Liste."""
    from app.models import AuditLog

    client.put("/api/v1/me", json={"first_name": "X", "last_name": "Y"})
    rows = db.query(AuditLog).filter(AuditLog.action == "user.profile_updated").all()
    assert len(rows) == 1
    p = rows[0].payload
    assert p["self_service"] is True
    assert set(p["changes"]) == {"first_name", "last_name"}


def test_profile_update_rejects_bearer(client, completed_setup):
    """PUT /me ist Cookie-only."""
    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "wild", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    client.cookies.delete("session")

    r = client.put(
        "/api/v1/me",
        headers={"Authorization": f"Bearer {issued['token']}"},
        json={"first_name": "X", "last_name": "Y"},
    )
    assert r.status_code == 403


def test_profile_update_validates_nonempty(client, completed_setup):
    """Leere Strings werden abgelehnt."""
    r = client.put("/api/v1/me", json={"first_name": "", "last_name": "Y"})
    assert r.status_code == 422


# --- Block 3: Admin-Edit -----------------------------------------------------

def test_admin_can_edit_user_name_and_email(client, completed_setup, db):
    """Admin ändert first_name/last_name/email eines Teachers."""
    from app.models import User

    teacher = _make_teacher(db)
    r = client.put(
        f"/api/v1/admin/users/{teacher.id}",
        json={
            "first_name": "Theresa",
            "last_name": "Lehrer",
            "email": "theresa@example.com",
        },
    )
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["first_name"] == "Theresa"
    assert d["last_name"] == "Lehrer"
    assert d["email"] == "theresa@example.com"

    db.expire_all()
    fresh = db.get(User, teacher.id)
    assert fresh.email == "theresa@example.com"


def test_admin_edit_email_duplicate_blocked(client, completed_setup, db):
    """Admin kann keine bereits vergebene Email setzen."""
    teacher = _make_teacher(db, email="claim@example.com")
    other = _make_teacher(db, email="other@example.com")

    r = client.put(
        f"/api/v1/admin/users/{other.id}",
        json={"email": "claim@example.com"},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "EMAIL_TAKEN"


def test_admin_edit_audits_email_change(client, completed_setup, db):
    """Audit user.email_changed mit old/new (lowercase)."""
    from app.models import AuditLog

    teacher = _make_teacher(db, email="vorher@example.com")
    client.put(
        f"/api/v1/admin/users/{teacher.id}",
        json={"email": "Nachher@Example.com"},
    )
    rows = db.query(AuditLog).filter(AuditLog.action == "user.email_changed").all()
    assert len(rows) == 1
    p = rows[0].payload
    assert p["old"] == "vorher@example.com"
    assert p["new"] == "nachher@example.com"


def test_admin_edit_audits_profile_only_when_name_changed(client, completed_setup, db):
    """Audit user.profile_updated nur wenn first_name/last_name wirklich anders."""
    from app.models import AuditLog

    teacher = _make_teacher(db)
    client.put(
        f"/api/v1/admin/users/{teacher.id}",
        json={"first_name": "Teo", "last_name": "Teacher", "role": "admin"},
    )
    # Name unverändert -> kein profile_updated
    assert db.query(AuditLog).filter(AuditLog.action == "user.profile_updated").all() == []
    # Aber role_changed
    assert (
        db.query(AuditLog).filter(AuditLog.action == "user.role_changed").count() == 1
    )


def test_admin_edit_email_can_reclaim_own_lowercase(client, completed_setup, db):
    """Eigene Email mit anderer Schreibweise ist kein Konflikt mit sich selbst."""
    teacher = _make_teacher(db, email="self@example.com")
    r = client.put(
        f"/api/v1/admin/users/{teacher.id}",
        json={"email": "SELF@example.com"},
    )
    assert r.status_code == 200


# --- Speicherplatz je Konto (Admin → Benutzer → Bearbeiten) -------------------

def test_admin_can_override_storage_per_user(client, completed_setup, db):
    from app.models import User

    teacher = _make_teacher(db)
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"storage_mb": 750})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["storage_mb"] == 750
    db.expire_all()
    assert db.get(User, teacher.id).storage_mb == 750


def test_admin_storage_override_bounds(client, completed_setup, db):
    teacher = _make_teacher(db)
    assert client.put(f"/api/v1/admin/users/{teacher.id}", json={"storage_mb": 10241}).status_code == 422
    assert client.put(f"/api/v1/admin/users/{teacher.id}", json={"storage_mb": -1}).status_code == 422
    assert client.put(f"/api/v1/admin/users/{teacher.id}", json={"storage_mb": 0}).status_code == 200


def test_admin_users_page_has_storage_field(client, completed_setup, db):
    from app.services import settings as settings_repo

    settings_repo.set_value(db, "default_storage_mb", 321)
    db.commit()
    html = client.get("/admin/users").text
    assert 'data-hs="edit-storage"' in html
    assert 'x-model.number="edit.storage_mb"' in html
    assert 'x-model="edit.storage_mode"' in html
