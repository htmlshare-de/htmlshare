"""Speicherkontingent: app-weite Vorgabe, einzelne Konten weichen ab.

"""
from __future__ import annotations

import io

from sqlalchemy import text


def _upload(client, title="T"):
    return client.post(
        "/api/v1/pages",
        files={"file": ("x.html", io.BytesIO(b"<h1>x</h1>"), "text/html")},
        data={"title": title, "is_public": "true"},
    )


def _admin_row(client, email="admin@example.com"):
    users = client.get("/api/v1/admin/users").json()["data"]
    return next(u for u in users if u["email"] == email)


def test_new_accounts_follow_default(client, completed_setup, make_teacher):
    make_teacher()
    for email in ("admin@example.com", "anne@example.com"):
        row = _admin_row(client, email)
        assert row["storage_mb"] is None
        assert row["storage_effective_mb"] == 500
        assert row["storage_used_bytes"] == 0


def test_default_change_applies_immediately(client, completed_setup):
    assert client.put("/api/v1/admin/settings", json={"default_storage_mb": 0}).status_code == 204
    r = _upload(client)
    assert r.status_code == 413 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert _admin_row(client)["storage_effective_mb"] == 0

    assert client.put("/api/v1/admin/settings", json={"default_storage_mb": 500}).status_code == 204
    assert _upload(client).status_code == 201
    assert client.get("/api/v1/admin/settings").json()["data"]["default_storage_mb"] == 500


def test_default_out_of_range_rejected(client, completed_setup):
    r = client.put("/api/v1/admin/settings", json={"default_storage_mb": 20000})
    assert r.status_code == 422


def test_custom_value_wins_and_reset_to_default(client, completed_setup, db):
    from app.models import AuditLog

    uid = _admin_row(client)["id"]
    r = client.put(f"/api/v1/admin/users/{uid}", json={"storage_mb": 0})
    assert r.status_code == 200, r.text
    body = r.json()["data"]
    assert body["storage_mb"] == 0 and body["storage_effective_mb"] == 0
    assert _upload(client).status_code == 413

    # Vorgabe ändern berührt den eigenen Wert nicht.
    client.put("/api/v1/admin/settings", json={"default_storage_mb": 900})
    assert _admin_row(client)["storage_effective_mb"] == 0

    r = client.put(f"/api/v1/admin/users/{uid}", json={"storage_default": True})
    assert r.status_code == 200
    assert r.json()["data"]["storage_mb"] is None
    assert r.json()["data"]["storage_effective_mb"] == 900
    assert _upload(client).status_code == 201

    entries = db.query(AuditLog).filter(AuditLog.action == "user.storage_changed").all()
    payloads = [(e.payload["old_mb"], e.payload["new_mb"]) for e in entries]
    assert len(payloads) == 2 and set(payloads) == {(None, 0), (0, None)}


def test_unchanged_quota_writes_no_audit(client, completed_setup, db):
    from app.models import AuditLog

    uid = _admin_row(client)["id"]
    client.put(f"/api/v1/admin/users/{uid}", json={"storage_default": True})
    client.put(f"/api/v1/admin/users/{uid}", json={"first_name": "Ada"})
    assert db.query(AuditLog).filter(AuditLog.action == "user.storage_changed").count() == 0


def test_default_and_custom_together_rejected(client, completed_setup):
    uid = _admin_row(client)["id"]
    r = client.put(
        f"/api/v1/admin/users/{uid}", json={"storage_mb": 50, "storage_default": True}
    )
    assert r.status_code == 422


def test_below_usage_allowed_pages_kept(client, completed_setup):
    assert _upload(client).status_code == 201
    uid = _admin_row(client)["id"]
    r = client.put(f"/api/v1/admin/users/{uid}", json={"storage_mb": 0})
    assert r.status_code == 200
    row = _admin_row(client)
    assert row["storage_used_bytes"] > 0
    assert len(client.get("/api/v1/pages").json()["data"]) == 1
    assert _upload(client, "Zwei").status_code == 413


def test_preview_counts(client, completed_setup, make_teacher):
    make_teacher()
    assert _upload(client).status_code == 201  # Admin belegt jetzt etwas
    anne = _admin_row(client, "anne@example.com")
    client.put(f"/api/v1/admin/users/{anne['id']}", json={"storage_mb": 50})

    data = client.get("/api/v1/admin/storage-default-preview?mb=0").json()["data"]
    assert data == {
        "default_storage_mb": 0, "following_count": 1, "over_count": 1, "custom_count": 1,
    }
    data = client.get("/api/v1/admin/storage-default-preview").json()["data"]
    assert data["default_storage_mb"] == 500 and data["over_count"] == 0


def test_preview_requires_admin(client, completed_setup, make_teacher):
    anne_client, _ = make_teacher()
    assert anne_client.get("/api/v1/admin/storage-default-preview").status_code == 403


def test_profile_shows_effective_quota(client, completed_setup):
    html = client.get("/profil").text
    assert "von 500 MB belegt" in html and "(Vorgabe)" in html


def test_migration_classifies_existing_accounts(db):
    """0029 → 0030: nur Nicht-Einladungskonten mit Vorgabewert folgen der Vorgabe."""
    from alembic import command
    from alembic.config import Config

    from app.tests.conftest import TEST_DB_URL

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.downgrade(cfg, "0029")
    try:
        db.execute(text(
            "INSERT INTO app_settings (key, value) VALUES "
            "('iserv_default_quota_mb', '{\"v\": 800}'), "
            "('default_storage_mb', '{\"v\": 300}'), "
            "('iserv_enabled', '{\"v\": true}') "
            # Der Rückweg der Migration legt den Schlüssel selbst wieder an.
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ))
        db.execute(text(
            "INSERT INTO signup_invites (id, kind, label, storage_mb) "
            "VALUES (1, 'batch', 'F', 800)"
        ))
        db.execute(text(
            "INSERT INTO signup_codes (id, invite_id, token_hash, token_enc, prefix, max_uses) "
            "VALUES (1, 1, 'h', 'e', 'p', 1)"
        ))
        cols = ("first_name, last_name, is_system, role, is_active, must_change_pw, "
                "sidebar_collapsed, show_previews")
        vals = "'X', 'Y', false, 'teacher', true, false, false, true"
        for email, mb, code in (
            ("iserv@x.example.org", 800, "NULL"),    # Vorgabe → folgt künftig
            ("custom@x.example.org", 2000, "NULL"),  # eigener Wert bleibt
            ("invite@x.example.org", 800, "1"),      # Einladung bleibt eigener Wert
        ):
            db.execute(text(
                f"INSERT INTO users (email, {cols}, storage_mb, signup_code_id) "
                f"VALUES ('{email}', {vals}, {mb}, {code})"
            ))
        db.commit()

        command.upgrade(cfg, "head")
        rows = dict(db.execute(text("SELECT email, storage_mb FROM users")).all())
        assert rows == {"iserv@x.example.org": None, "custom@x.example.org": 2000, "invite@x.example.org": 800}
        settings = dict(db.execute(text("SELECT key, value FROM app_settings")).all())
        assert settings["default_storage_mb"] == {"v": 800}
        assert "iserv_default_quota_mb" not in settings

        db.commit()  # Lesesperren freigeben, sonst wartet ALTER TABLE
        command.downgrade(cfg, "0029")
        rows = dict(db.execute(text("SELECT email, storage_mb FROM users")).all())
        assert rows == {"iserv@x.example.org": 800, "custom@x.example.org": 2000, "invite@x.example.org": 800}
        db.commit()
    finally:
        db.rollback()
        command.upgrade(cfg, "head")



def test_migration_without_iserv_takes_admin_default(db):
    """Ohne IServ wird der Admin-Standard aus 0.6.0 zur Vorgabe, nicht die IServ-Zahl."""
    from alembic import command
    from alembic.config import Config

    from app.tests.conftest import TEST_DB_URL

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.downgrade(cfg, "0029")
    try:
        db.execute(text(
            "INSERT INTO app_settings (key, value) VALUES "
            "('iserv_default_quota_mb', '{\"v\": 800}'), "
            "('default_storage_mb', '{\"v\": 300}'), "
            "('iserv_enabled', '{\"v\": false}') "
            "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value"
        ))
        cols = ("first_name, last_name, is_system, role, is_active, must_change_pw, "
                "sidebar_collapsed, show_previews")
        vals = "'X', 'Y', false, 'teacher', true, false, false, true"
        for email, mb in (("admin@x.example.org", 300), ("alt@x.example.org", 800)):
            db.execute(text(
                f"INSERT INTO users (email, {cols}, storage_mb) VALUES ('{email}', {vals}, {mb})"
            ))
        db.commit()

        command.upgrade(cfg, "head")
        rows = dict(db.execute(text("SELECT email, storage_mb FROM users")).all())
        assert rows == {"admin@x.example.org": None, "alt@x.example.org": 800}
        settings = dict(db.execute(text("SELECT key, value FROM app_settings")).all())
        assert settings["default_storage_mb"] == {"v": 300}
        db.commit()
    finally:
        db.rollback()
        command.upgrade(cfg, "head")