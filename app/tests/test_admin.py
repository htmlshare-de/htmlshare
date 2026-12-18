"""Admin-Endpunkte + Garantien (Last-Admin, Self-Action).

Login-Identifier ist die Email (siehe docs/adr/0002-email-as-username.md).
"""
from __future__ import annotations


def _invite_anne(client) -> dict:
    """Helper: Admin laedt 'Anne Beispiel' ein."""
    r = client.post(
        "/api/v1/admin/users",
        json={
            "first_name": "Anne",
            "last_name": "Beispiel",
            "email": "anne@example.com",
            "role": "teacher",
            "mode": "invite",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def test_invite_user_creates_pending(client, completed_setup, db):
    """Admin laedt einen User ein; password_hash bleibt NULL bis Einlösung."""
    from app.models import User

    data = _invite_anne(client)
    assert data["user"]["first_name"] == "Anne"
    assert data["user"]["last_name"] == "Beispiel"
    assert data["user"]["display_name"] == "Anne Beispiel"
    assert data["user"]["email"] == "anne@example.com"
    # SMTP nicht konfiguriert → Fallback-Link ist im Response
    assert data["mail_sent"] is False
    assert data["invite_link"] and "/auth/invite/" in data["invite_link"]

    user = db.query(User).filter(User.email == "anne@example.com").first()
    assert user is not None
    assert user.password_hash is None


def test_invite_redeem_activates_user(client, completed_setup, db):
    """Eingelöster Invite-Token setzt Passwort und loggt User direkt ein."""
    from app.models import User

    data = _invite_anne(client)
    token = data["invite_link"].rsplit("/", 1)[-1]

    # Logout vom Admin, damit der Auto-Login nach Redeem testbar ist
    client.post("/api/v1/auth/logout")

    r = client.post(
        f"/auth/invite/{token}",
        data={"password": "annes-fresh-pw-12345"},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert r.headers["location"] == "/dashboard"

    # Anne ist jetzt aktiv und kann sich einloggen
    anne = db.query(User).filter(User.email == "anne@example.com").first()
    assert anne.password_hash is not None

    # Auto-Login: die Redirect-Antwort trägt das Session-Cookie, und die
    # Sitzung gehört Anne (nicht mehr dem ausgeloggten Admin).
    assert "session=" in r.headers.get("set-cookie", "")
    me = client.get("/api/v1/me")
    assert me.status_code == 200, me.text
    assert me.json()["data"]["email"] == "anne@example.com"


def test_last_admin_cannot_be_demoted(client, completed_setup, db):
    """Mindestens 1 aktiver Superadmin bleibt erhalten."""
    from app.models import User

    admin = db.query(User).filter(User.email == completed_setup["email"]).first()
    r = client.put(
        f"/api/v1/admin/users/{admin.id}",
        json={"role": "teacher"},
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "LAST_SUPERADMIN"


def test_admin_cannot_delete_self(client, completed_setup, db):
    """Self-Aktion-Schutz."""
    from app.models import User

    admin = db.query(User).filter(User.email == completed_setup["email"]).first()
    r = client.delete(f"/api/v1/admin/users/{admin.id}")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "SELF_ACTION_BLOCKED"


def test_list_users_returns_regular_users(client, completed_setup):
    """Normale User (Admin + invited Teacher) erscheinen in der Liste."""
    r = client.get("/api/v1/admin/users?status=all")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    emails = {u["email"] for u in data}
    assert completed_setup["email"] in emails

    _invite_anne(client)
    r = client.get("/api/v1/admin/users?status=all")
    emails = {u["email"] for u in r.json()["data"]}
    assert {completed_setup["email"], "anne@example.com"} <= emails

    stats = client.get("/api/v1/admin/stats").json()["data"]
    assert stats["user_count"] == 2


def test_list_users_hides_system_user(client, completed_setup, db):
    """System-User (is_system=True) sind in Admin-Listen unsichtbar."""
    from app.models import User
    from app.services.crypto import hash_password

    db.add(
        User(
            email="system@example.com",
            first_name="System",
            last_name="Daemon",
            is_system=True,
            password_hash=hash_password("does-not-matter-12345"),
            role="admin",
            is_active=True,
            storage_mb=0,
        )
    )
    db.commit()

    r = client.get("/api/v1/admin/users?status=all")
    emails = {u["email"] for u in r.json()["data"]}
    assert "system@example.com" not in emails
    assert completed_setup["email"] in emails


def test_user_out_exposes_is_pending(client, completed_setup):
    """`is_pending` muss im API-Output stehen und korrekt sein.

    Frontend braucht das, weil `password_hash` nicht ausgeliefert wird.
    """
    _invite_anne(client)
    data = client.get("/api/v1/admin/users?status=all").json()["data"]
    by_email = {u["email"]: u for u in data}

    assert by_email[completed_setup["email"]]["is_pending"] is False
    assert by_email[completed_setup["email"]]["is_active"] is True
    assert by_email["anne@example.com"]["is_pending"] is True
    assert by_email["anne@example.com"]["is_active"] is True


def test_user_out_is_pending_flips_after_redeem(client, completed_setup, db):
    """Nach Invite-Einlösung muss `is_pending` auf False springen."""
    data = _invite_anne(client)
    token = data["invite_link"].rsplit("/", 1)[-1]

    client.post("/api/v1/auth/logout")
    client.post(f"/auth/invite/{token}", data={"password": "annes-fresh-pw-12345"})

    # Wieder als Admin einloggen
    client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"], "password": completed_setup["password"]},
    )
    data = client.get("/api/v1/admin/users?status=all").json()["data"]
    anne = next(u for u in data if u["email"] == "anne@example.com")
    assert anne["is_pending"] is False


def test_audit_log_records_login(client, completed_setup):
    """Login-Success-Events landen im Audit-Log."""
    # Wizard-Auto-Login zählt nicht als login.success — wir loggen explizit ein.
    client.cookies.delete("session")
    client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"], "password": completed_setup["password"]},
    )
    audit = client.get("/api/v1/admin/audit-log?action=login.success").json()["data"]
    assert any(e["action"] == "login.success" for e in audit)


def test_non_admin_blocked(client, completed_setup, db):
    """Teacher-Account darf nicht auf Admin-API."""
    from app.models import User
    from app.services.crypto import hash_password

    teacher = User(
        email="teach@example.com",
        first_name="Tobias",
        last_name="Teacher",
        password_hash=hash_password("teacher-pw-12345"),
        role="teacher",
        is_active=True,
    )
    db.add(teacher)
    db.commit()

    client.cookies.delete("session")
    client.post(
        "/api/v1/auth/login",
        json={"email": "teach@example.com", "password": "teacher-pw-12345"},
    )
    r = client.get("/api/v1/admin/users")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"


def test_api_token_lifecycle(client, completed_setup):
    """sk_-Token erstellen, für Bearer-Auth nutzen, widerrufen."""
    r = client.post(
        "/api/v1/api-tokens",
        json={
            "name": "Test-Token",
            "scopes": ["pages:read"],
            "expires_in_days": 30,
        },
    )
    assert r.status_code == 201, r.text
    token_value = r.json()["data"]["token"]
    assert token_value.startswith("sk_")
    token_id = r.json()["data"]["id"]

    # Mit Bearer ohne Cookie sollte /me funktionieren
    client.cookies.delete("session")
    me = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token_value}"})
    assert me.status_code == 200

    # pages:read-Token darf keinen weiteren Token anlegen — /api-tokens ist
    # ohnehin cookie_only, also 403 unabhängig vom Scope.
    create_attempt = client.post(
        "/api/v1/api-tokens",
        json={"name": "Another", "scopes": ["pages:read"], "expires_in_days": 30},
        headers={"Authorization": f"Bearer {token_value}"},
    )
    assert create_attempt.status_code == 403

    # Widerruf nur via Cookie-Session
    client.post(
        "/api/v1/auth/login",
        json={"email": completed_setup["email"], "password": completed_setup["password"]},
    )
    revoke = client.post(f"/api/v1/api-tokens/{token_id}/revoke")
    assert revoke.status_code == 204

    # Widerrufener Token darf nicht mehr authentifizieren
    client.cookies.delete("session")
    me2 = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token_value}"})
    assert me2.status_code == 401


def test_privacy_check_settings_defaults_and_save(client, completed_setup):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["privacy_check_enabled"] is True
    assert data["privacy_check_extra_hosts"] == ""

    r = client.put(
        "/api/v1/admin/settings",
        json={
            "privacy_check_enabled": False,
            "privacy_check_extra_hosts": " Schule.Example.org \n\nportal.example.org.\n",
        },
    )
    assert r.status_code == 204, r.text
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["privacy_check_enabled"] is False
    assert data["privacy_check_extra_hosts"] == "schule.example.org\nportal.example.org"

    # Leeren ist erlaubt
    assert client.put(
        "/api/v1/admin/settings", json={"privacy_check_extra_hosts": ""}
    ).status_code == 204
    assert client.get("/api/v1/admin/settings").json()["data"]["privacy_check_extra_hosts"] == ""


def test_privacy_check_extra_hosts_invalid_rejected(client, completed_setup):
    r = client.put(
        "/api/v1/admin/settings",
        json={"privacy_check_extra_hosts": "ok.example.org\nhttps://schule.example.org/pfad"},
    )
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["field"] == "privacy_check_extra_hosts"
    assert "https://schule.example.org/pfad" in err["message"]
    # Nichts gespeichert
    assert client.get("/api/v1/admin/settings").json()["data"]["privacy_check_extra_hosts"] == ""


def test_admin_settings_page_has_privacy_card(client, completed_setup):
    html = client.get("/admin/settings").text
    assert "Datenschutz-Check" in html
    assert "form.privacy_check_extra_hosts" in html


def test_default_storage_setting_is_editable_and_used(client, completed_setup):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["default_storage_mb"] == 500
    r = client.put("/api/v1/admin/settings", json={"default_storage_mb": 1234})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["default_storage_mb"] == 1234
    for bad in (-1, 10241):
        r = client.put("/api/v1/admin/settings", json={"default_storage_mb": bad})
        assert r.status_code == 422, (bad, r.text)
    r = client.post(
        "/api/v1/admin/users",
        json={"first_name": "Neu", "last_name": "Konto", "email": "neu@example.com",
              "role": "teacher", "mode": "invite"},
    )
    assert r.status_code in (200, 201), r.text
    users = client.get("/api/v1/admin/users").json()["data"]
    users = users["items"] if isinstance(users, dict) else users
    new = next(u for u in users if u["email"] == "neu@example.com")
    # Neue Konten folgen der Vorgabe (NULL) statt sie zu kopieren.
    assert new["storage_mb"] is None
    assert new["storage_effective_mb"] == 1234
    html = client.get("/admin/settings").text
    assert 'data-hs="storage-defaults"' in html


def test_admin_page_list_names_owner_and_first_share(client, completed_setup, db):
    """``GET /admin/pages`` las ``Page.slug``, das es seit Migration 0011 nicht mehr gibt."""
    import io
    import uuid as uuid_pkg

    from app.models import Page, User

    r = client.post(
        "/api/v1/pages",
        data={"title": "Mit Freigabe"},
        files={"file": ("index.html", io.BytesIO(b"<h1>Hallo</h1>"), "text/html")},
    )
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    nomail = User(email=None, first_name="Ohne", last_name="Adresse", role="teacher", is_active=True)
    db.add(nomail)
    db.commit()
    bare = Page(user_id=nomail.id, title="Ohne Freigabe", uuid=uuid_pkg.uuid4())
    db.add(bare)
    db.commit()

    r = client.get("/api/v1/admin/pages")
    assert r.status_code == 200, r.text
    rows = {p["id"]: p for p in r.json()["data"]}
    assert rows[page["id"]]["primary_share_slug"] == page["primary_share_slug"]
    assert rows[page["id"]]["share_count"] == page["share_count"]
    assert rows[page["id"]]["owner_email"] == "admin@example.com"
    assert rows[bare.id]["primary_share_slug"] is None and rows[bare.id]["share_count"] == 0
    assert rows[bare.id]["owner_email"] is None and rows[bare.id]["owner_display_name"] == "Ohne Adresse"
