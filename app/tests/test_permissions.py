"""Rollen und Berechtigungen (ADR 0009).

Abgedeckt:

- Katalog: Gruppen, ``min_role``, Defaults, Admin-Scopes; jedes Einstellungsfeld
  hat einen Eigentümer; die Schlüsselliste der Migration 0032 = Katalog.
- Wirksame Rechte: Rolle, Abweichung an/aus/zurück, ``min_role``-Schnitt,
  Superadmin immer alles, Wildcard-Token ohne Admin-Scopes.
- Matrix-API: Spalten je Rolle, Sperren (Grundfunktion, Superadmin, Rolle).
- Funktionen: Recht fehlt vs. Instanz-Schalter aus.
- Inhalte anderer: nur mit Recht, nur im Browser.
- Rollenwechsel: Superadmin-Ebene, letzter Superadmin, CLI.
- Einstellungen nach Zuständigkeit.
- Token-Grenzen je Rolle.
- Verwaltung per API: Schalter, TOTP beim Anlegen, Scopes, Audit
  ``via: api``, Browser-only-Aktionen, eigenes Konto.
"""
from __future__ import annotations

import importlib.util
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog, Page, RoleScope, User, UserPermission
from app.services import crypto, mfa
from app.services import permissions as perms
from app.services import settings as settings_repo

ADMIN_EMAIL = "admin@example.com"
ADMIN_PW = "test-admin-pw-12345"
OTHER_PW = "other-admin-pw-12345"
TEACHER_PW = "teacher-pw-12345"


# --- Helfer -------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 8, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(mfa, "now", c)
    return c


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str, password: str) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


def _user(db, email: str, role: str, password: str) -> User:
    u = User(
        email=email,
        first_name=email.split("@")[0].title(),
        last_name="Test",
        password_hash=crypto.hash_password(password),
        role=role,
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _set(db, key: str, value) -> None:
    settings_repo.set_value(db, key, value)
    db.commit()


def _err(r) -> str:
    return r.json()["error"]["code"]


def _code(secret: str, clock: Clock) -> str:
    return crypto.hotp_code(secret, crypto.totp_counter(clock().timestamp()))


def _enrol(c: TestClient, clock: Clock, password: str = ADMIN_PW) -> str:
    r = c.post("/api/v1/me/2fa/setup", json={"password": password})
    assert r.status_code == 200, r.text
    secret = r.json()["data"]["secret"].replace(" ", "")
    r = c.post("/api/v1/me/2fa/confirm", json={"code": _code(secret, clock)})
    assert r.status_code == 200, r.text
    clock.advance(seconds=30)
    return secret


def _me(db) -> User:
    return db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()


def _page(db, owner: User) -> Page:
    import uuid

    p = Page(user_id=owner.id, title="Fremd", uuid=uuid.uuid4())
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


# --- Katalog ------------------------------------------------------------------


def test_catalog_is_consistent():
    for key, p in perms.CATALOG.items():
        assert p.key == key
        assert p.group in perms.GROUPS
        assert p.min_role in perms.ROLES
        for role in p.defaults:
            assert perms.grantable_to(key, role), key
        if p.admin_scope:
            assert p.group == "api" and ":" in key
            assert p.requires and all(r in perms.CATALOG for r in p.requires)
            assert p.setting == "admin_api_enabled"
            assert not p.defaults  # Standard aus
        if p.group == "system":
            assert p.min_role == "superadmin" and not p.defaults
    assert perms.CATALOG["system:admin"].min_role == "superadmin"
    assert "admin.content_others" not in perms.default_keys_for_role("admin")


def test_every_settings_field_has_an_owner():
    from app.schemas.admin import AppSettingsOut, AppSettingsUpdate

    for name in AppSettingsUpdate.model_fields:
        assert name in perms.SETTING_OWNER, name
    for name in AppSettingsOut.model_fields:
        if name in ("features", "editable"):
            continue
        assert name in perms.SETTING_OWNER or name in perms.SETTING_OUT_OWNER, name
    assert perms.SETTING_OWNER["mail_host"] == "system.settings"
    assert perms.SETTING_OWNER["app_name"] == "admin.settings"


def test_migration_key_list_matches_catalog():
    path = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0032_roles_permissions.py"
    spec = importlib.util.spec_from_file_location("mig0032", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    # Spätere Rechte kommen über den Abgleich beim Start dazu; was 0032
    # kennt, muss es im Katalog weiter geben.
    assert set(mod.KNOWN_KEYS) <= perms.all_keys()
    assert set(mod.ADMIN_SCOPES) <= perms.admin_scope_keys()
    assert set(mod.FEATURE_KEYS) | set(mod.ADMIN_KEYS) <= perms.all_keys()


# --- Wirksame Rechte ------------------------------------------------------------


def test_seed_defaults_and_superadmin_has_all(client, completed_setup, db):
    me = _me(db)
    assert me.role == "superadmin"
    assert perms.effective(db, me) == perms.all_keys()
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    eff = perms.effective(db, teacher)
    assert "feature.github" in eff and "pages:write" in eff
    assert "admin.users" not in eff and "users:admin" not in eff
    admin = _user(db, "a@example.com", "admin", OTHER_PW)
    eff = perms.effective(db, admin)
    assert "admin.users" in eff and "admin.settings" in eff
    assert "admin.content_others" not in eff and "system.settings" not in eff
    assert "users:admin" not in eff  # Admin-Scopes Standard aus


def test_override_grant_deny_and_reset(client, completed_setup, db):
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    perms.set_override(db, target=teacher, key="feature.github", granted=False, actor_user_id=None)
    db.commit()
    assert "feature.github" not in perms.effective(db, teacher)
    perms.set_override(db, target=teacher, key="feature.github", granted=None, actor_user_id=None)
    db.commit()
    assert "feature.github" in perms.effective(db, teacher)
    from app.exceptions import AppError

    with pytest.raises(AppError) as exc:
        perms.set_override(db, target=teacher, key="admin.users", granted=True, actor_user_id=None)
    assert exc.value.detail["code"] == "PERMISSION_ROLE_FORBIDDEN"


def test_wildcard_token_has_no_admin_scopes(client, completed_setup, db):
    me = _me(db)
    scopes = perms.token_scopes(db, me, ["*"])
    assert "pages:write" in scopes
    assert not scopes & perms.admin_scope_keys()
    assert perms.token_scopes(db, me, ["users:admin"]) == {"users:admin"}


def test_sync_adds_new_key_with_defaults(client, completed_setup, db, monkeypatch):
    new = perms.Permission("feature.neu", "feature", "Neu", defaults=frozenset({"teacher"}))
    monkeypatch.setitem(perms.CATALOG, "feature.neu", new)
    report = perms.sync_code_to_db(db)
    db.commit()
    assert report.added == ["feature.neu"]
    assert "feature.neu" in perms.load_for_role(db, "teacher")
    assert "feature.neu" not in perms.load_for_role(db, "admin")
    assert perms.recently_added(db) == ["feature.neu"]
    # Zweiter Lauf schlägt nichts mehr vor.
    assert perms.sync_code_to_db(db).added == []


# --- Matrix-API -----------------------------------------------------------------


def test_matrix_superadmin_edits_both_columns(client, completed_setup, db):
    r = client.get("/api/v1/permissions/matrix")
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["roles"] == ["admin", "teacher"]
    assert d["editable_roles"] == ["admin", "teacher"]
    assert "feature.github" in d["grants"]["teacher"]
    r = client.put("/api/v1/permissions/matrix", json={"role": "teacher", "key": "feature.github", "granted": False})
    assert r.status_code == 200, r.text
    assert "feature.github" not in perms.load_for_role(db, "teacher")
    r = client.put("/api/v1/permissions/matrix", json={"role": "admin", "key": "admin.content_others", "granted": True})
    assert r.status_code == 200
    entry = db.execute(select(AuditLog).where(AuditLog.action == "permission.changed")).scalars().all()
    assert len(entry) == 2


def test_matrix_guards(client, completed_setup):
    def put(**kw):
        return client.put("/api/v1/permissions/matrix", json=kw)

    assert _err(put(role="superadmin", key="feature.github", granted=False)) == "SUPERADMIN_LOCKED"
    assert _err(put(role="teacher", key="feature.pages", granted=False)) == "PERMISSION_LOCKED"
    assert _err(put(role="teacher", key="admin.users", granted=True)) == "PERMISSION_ROLE_FORBIDDEN"
    assert _err(put(role="admin", key="system.settings", granted=True)) == "PERMISSION_ROLE_FORBIDDEN"
    assert _err(put(role="teacher", key="gibt:esnicht", granted=True)) == "PERMISSION_UNKNOWN"


def test_admin_edits_only_teacher_column(client, completed_setup, db, login):
    _user(db, "a@example.com", "admin", OTHER_PW)
    c = login("a@example.com", OTHER_PW)
    assert c.get("/api/v1/permissions/matrix").json()["data"]["editable_roles"] == ["teacher"]
    r = c.put("/api/v1/permissions/matrix", json={"role": "admin", "key": "feature.github", "granted": False})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    r = c.put("/api/v1/permissions/matrix", json={"role": "teacher", "key": "feature.github", "granted": False})
    assert r.status_code == 200
    r = c.delete("/api/v1/permissions/orphans/irgendwas")
    assert r.status_code == 403


def test_teacher_cannot_open_matrix(client, completed_setup, db, login):
    _user(db, "t@example.com", "teacher", TEACHER_PW)
    c = login("t@example.com", TEACHER_PW)
    assert c.get("/api/v1/permissions/matrix").status_code == 403
    assert c.get("/admin/permissions", follow_redirects=False).status_code in (303, 403)


# --- Funktionen -----------------------------------------------------------------


def test_feature_denied_vs_switch_off(client, completed_setup, db, login):
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    c = login("t@example.com", TEACHER_PW)
    assert c.get("/api/v1/transfers/inbox").status_code == 200
    perms.set_override(db, target=teacher, key="feature.transfers", granted=False, actor_user_id=None)
    db.commit()
    r = c.get("/api/v1/transfers/inbox")
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    # Schalter aus: die bisherige Meldung der Funktion, nicht PERMISSION_DENIED.
    _set(db, "transfers_enabled", False)
    r = c.get("/api/v1/transfers/inbox")
    assert r.json().get("error", {}).get("code") != "PERMISSION_DENIED"


def test_feature_hidden_in_navigation(client, completed_setup, db, login):
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    c = login("t@example.com", TEACHER_PW)
    assert 'href="/postkorb"' in c.get("/dashboard").text
    perms.set_override(db, target=teacher, key="feature.transfers", granted=False, actor_user_id=None)
    db.commit()
    assert 'href="/postkorb"' not in c.get("/dashboard").text


def test_token_creation_needs_right(client, completed_setup, db, login):
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    perms.set_override(db, target=teacher, key="tokens.create", granted=False, actor_user_id=None)
    db.commit()
    c = login("t@example.com", TEACHER_PW)
    r = c.post("/api/v1/api-tokens", json={"name": "x", "scopes": ["pages:read"], "expires_in_days": 30})
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"


# --- Inhalte anderer --------------------------------------------------------------


def test_content_of_others_needs_right_and_browser(client, completed_setup, db, login):
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    page = _page(db, teacher)
    admin = _user(db, "a@example.com", "admin", OTHER_PW)
    c = login("a@example.com", OTHER_PW)
    assert c.get(f"/api/v1/pages/{page.id}").status_code == 404
    assert c.get("/api/v1/admin/pages").status_code == 403
    perms.set_override(db, target=admin, key="admin.content_others", granted=True, actor_user_id=None)
    db.commit()
    assert c.get(f"/api/v1/pages/{page.id}").status_code == 200
    # Superadmin per Token: nie fremde Inhalte.
    tok = client.post("/api/v1/api-tokens", json={"name": "x", "scopes": ["pages:read"], "expires_in_days": 30})
    plain = tok.json()["data"]["token"]
    r = client.get(f"/api/v1/pages/{page.id}", headers={"Authorization": f"Bearer {plain}"})
    assert r.status_code == 404


# --- Abweichung je Konto (API) -----------------------------------------------------


def test_user_permissions_api(client, completed_setup, db, login):
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    admin = _user(db, "a@example.com", "admin", OTHER_PW)
    c = login("a@example.com", OTHER_PW)
    r = c.put(f"/api/v1/admin/users/{teacher.id}/permissions", json={"key": "feature.scorm", "granted": False})
    assert r.status_code == 200, r.text
    item = next(i for i in r.json()["data"]["items"] if i["key"] == "feature.scorm")
    assert item["override"] is False and item["effective"] is False and item["role_default"] is True
    users = c.get("/api/v1/admin/users").json()["data"]
    assert next(u for u in users if u["id"] == teacher.id)["has_own_permissions"] is True
    r = c.put(f"/api/v1/admin/users/{teacher.id}/permissions", json={"key": "feature.scorm", "granted": None})
    assert r.json()["data"]["items"]
    assert db.execute(select(UserPermission)).scalars().all() == []
    # Admin-Konten nur durch Superadmin, eigenes Konto nie.
    other = _user(db, "b@example.com", "admin", OTHER_PW)
    r = c.put(f"/api/v1/admin/users/{other.id}/permissions", json={"key": "feature.scorm", "granted": False})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    r = client.put(f"/api/v1/admin/users/{admin.id}/permissions", json={"key": "admin.content_others", "granted": True})
    assert r.status_code == 200
    me = _me(db)
    r = client.put(f"/api/v1/admin/users/{me.id}/permissions", json={"key": "feature.scorm", "granted": False})
    assert _err(r) == "SUPERADMIN_LOCKED"
    audit = db.execute(select(AuditLog).where(AuditLog.action == "permission.user_changed")).scalars().all()
    assert len(audit) == 3


# --- Rollen ------------------------------------------------------------------------


def test_first_account_is_superadmin(client, completed_setup, db):
    assert _me(db).role == "superadmin"
    assert client.get("/api/v1/me").json()["data"]["role"] == "superadmin"


def test_admin_cannot_touch_superadmins(client, completed_setup, db, login):
    _user(db, "a@example.com", "admin", OTHER_PW)
    me = _me(db)
    c = login("a@example.com", OTHER_PW)
    r = c.put(f"/api/v1/admin/users/{me.id}", json={"first_name": "X"})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    assert c.delete(f"/api/v1/admin/users/{me.id}").status_code == 403
    r = c.post(
        "/api/v1/admin/users",
        json={"first_name": "S", "last_name": "A", "email": "s@example.com", "role": "superadmin", "mode": "invite"},
    )
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    # Auch Admins ernennt nur ein Superadmin.
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    r = c.put(f"/api/v1/admin/users/{teacher.id}", json={"role": "admin"})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    r = c.post(
        "/api/v1/admin/users",
        json={"first_name": "N", "last_name": "A", "email": "n@example.com", "role": "admin", "mode": "invite"},
    )
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    db.expire_all()
    assert db.get(type(teacher), teacher.id).role == "teacher"
    # Der Superadmin darf es.
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"role": "admin"})
    assert r.status_code == 200 and r.json()["data"]["role"] == "admin"


def test_superadmin_promotion_needs_fresh_totp(client, completed_setup, db, clock):
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"role": "superadmin"})
    assert r.status_code == 403 and _err(r) == "MFA_ENROLMENT_REQUIRED"
    secret = _enrol(client, clock)
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"role": "superadmin"})
    assert r.status_code == 422
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"role": "superadmin", "mfa_code": "000000"})
    assert r.status_code in (400, 401, 403, 422)
    clock.advance(seconds=30)
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"role": "superadmin", "mfa_code": _code(secret, clock)})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["role"] == "superadmin"


def test_last_superadmin_cannot_step_down(client, completed_setup, db, clock):
    secret = _enrol(client, clock)
    me = _me(db)
    r = client.put(f"/api/v1/admin/users/{me.id}", json={"role": "admin", "mfa_code": _code(secret, clock)})
    assert r.status_code == 409 and _err(r) == "LAST_SUPERADMIN"


def test_demotion_drops_overrides_above_role(client, completed_setup, db, clock):
    secret = _enrol(client, clock)
    admin = _user(db, "a@example.com", "admin", OTHER_PW)
    perms.set_override(db, target=admin, key="admin.content_others", granted=True, actor_user_id=None)
    perms.set_override(db, target=admin, key="feature.scorm", granted=False, actor_user_id=None)
    db.commit()
    r = client.put(f"/api/v1/admin/users/{admin.id}", json={"role": "teacher"})
    assert r.status_code == 200, r.text
    keys = {row.key for row in db.execute(select(UserPermission)).scalars()}
    assert keys == {"feature.scorm"}
    entry = db.execute(select(AuditLog).where(AuditLog.action == "user.role_changed")).scalar_one()
    assert entry.payload["dropped_permissions"] == ["admin.content_others"]
    del secret


def test_cli_grant_and_revoke_superadmin(client, completed_setup, db, capsys):
    from app import cli

    _user(db, "a@example.com", "admin", OTHER_PW)
    assert cli.main(["revoke-superadmin", ADMIN_EMAIL]) == 1  # letzter Superadmin
    assert cli.main(["grant-superadmin", "a@example.com"]) == 0
    assert cli.main(["revoke-superadmin", ADMIN_EMAIL]) == 0
    db.expire_all()
    assert _me(db).role == "admin"
    assert cli.main(["grant-updates", ADMIN_EMAIL]) == 2
    rows = db.execute(select(AuditLog).where(AuditLog.action == "user.role_changed")).scalars().all()
    assert all(r.payload["via"] == "cli" for r in rows) and len(rows) == 2


# --- Einstellungen nach Zuständigkeit ---------------------------------------------


def test_admin_sees_and_changes_only_instance_settings(client, completed_setup, db, login):
    _user(db, "a@example.com", "admin", OTHER_PW)
    c = login("a@example.com", OTHER_PW)
    data = c.get("/api/v1/admin/settings").json()["data"]
    assert "app_name" in data and "mail_host" not in data and "share_host" not in data
    assert "mail_host" not in data["editable"] and "app_name" in data["editable"]
    assert "transfers_enabled" in data["features"]
    r = c.put("/api/v1/admin/settings", json={"app_name": "Neu", "mail_host": "smtp.example.com"})
    assert r.status_code == 403 and _err(r) == "SETTING_FORBIDDEN"
    assert r.json()["error"]["field"] == "mail_host"
    assert settings_repo.get_scalar(db, "app_name") != "Neu"
    assert c.put("/api/v1/admin/settings", json={"app_name": "Neu"}).status_code == 204
    assert c.get("/admin/system").status_code == 403
    # Superadmin sieht alles.
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert "mail_host" in data and "share_host" in data


# --- Token-Grenzen ------------------------------------------------------------------


def test_token_limits_per_role(client, completed_setup, db, login):
    _user(db, "t@example.com", "teacher", TEACHER_PW)
    r = client.put("/api/v1/permissions/limits", json={"role": "teacher", "key": "token_max_days", "value": 30})
    assert r.status_code == 200 and r.json()["data"]["token_max_days"] == 30
    client.put("/api/v1/permissions/limits", json={"role": "teacher", "key": "token_max_active", "value": 1})
    c = login("t@example.com", TEACHER_PW)
    d = c.get("/api/v1/api-tokens/defaults").json()["data"]
    assert d["max_days"] == 30 and d["default_ttl_days"] == 30
    r = c.post("/api/v1/api-tokens", json={"name": "a", "scopes": ["pages:read"], "expires_in_days": 60})
    assert r.status_code == 422 and _err(r) == "TOKEN_TTL_TOO_LONG"
    r = c.post("/api/v1/api-tokens", json={"name": "a", "scopes": ["pages:read"]})
    assert _err(r) == "TOKEN_TTL_TOO_LONG"
    assert c.post("/api/v1/api-tokens", json={"name": "a", "scopes": ["pages:read"], "expires_in_days": 30}).status_code == 201
    r = c.post("/api/v1/api-tokens", json={"name": "b", "scopes": ["pages:read"], "expires_in_days": 30})
    assert r.status_code == 409 and _err(r) == "TOKEN_LIMIT_REACHED"


def test_fresh_install_limits_default(client, completed_setup, db):
    assert perms.token_limits(db, "teacher") == {"token_max_days": 365, "token_max_active": 10}
    assert perms.token_limits(db, "superadmin") == {"token_max_days": 0, "token_max_active": 0}


# --- Verwaltung per API -------------------------------------------------------


def _admin_token(client, clock, secret, scopes, days=30):
    return client.post(
        "/api/v1/api-tokens",
        json={"name": "admin", "scopes": scopes, "expires_in_days": days, "mfa_code": _code(secret, clock)},
    )


def test_admin_token_rules(client, completed_setup, db, clock):
    r = client.post("/api/v1/api-tokens", json={"name": "x", "scopes": ["users:admin"], "expires_in_days": 30})
    assert r.status_code == 409 and _err(r) == "ADMIN_API_DISABLED"
    _set(db, "admin_api_enabled", True)
    r = client.post("/api/v1/api-tokens", json={"name": "x", "scopes": ["users:admin"], "expires_in_days": 30})
    assert r.status_code == 403 and _err(r) == "MFA_ENROLMENT_REQUIRED"
    secret = _enrol(client, clock)
    r = client.post("/api/v1/api-tokens", json={"name": "x", "scopes": ["users:admin"], "expires_in_days": 30})
    assert r.status_code == 403 and _err(r) == "MFA_REQUIRED"
    r = _admin_token(client, clock, secret, ["users:admin"], days=120)
    assert r.status_code == 422 and _err(r) == "TOKEN_TTL_TOO_LONG"
    clock.advance(seconds=30)
    r = _admin_token(client, clock, secret, ["users:admin"], days=90)
    assert r.status_code == 201, r.text


def test_admin_api_end_to_end(client, completed_setup, db, clock):
    _set(db, "admin_api_enabled", True)
    secret = _enrol(client, clock)
    plain = _admin_token(client, clock, secret, ["users:admin", "permissions:admin"]).json()["data"]["token"]
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    me = _me(db)
    bearer = TestClient(client.app, base_url="http://share.example.org")
    h = {"Authorization": f"Bearer {plain}"}
    assert bearer.get("/api/v1/admin/users", headers=h).status_code == 200
    r = bearer.put(f"/api/v1/admin/users/{teacher.id}", headers=h, json={"first_name": "Per API"})
    assert r.status_code == 200, r.text
    r = bearer.put(f"/api/v1/admin/users/{teacher.id}/permissions", headers=h, json={"key": "feature.github", "granted": False})
    assert r.status_code == 200, r.text
    r = bearer.put("/api/v1/permissions/matrix", headers=h, json={"role": "teacher", "key": "feature.stats", "granted": False})
    assert r.status_code == 200
    # Ohne Scope: Audit-Log nicht.
    r = bearer.get("/api/v1/admin/audit-log", headers=h)
    assert r.status_code == 403 and _err(r) == "SCOPE_DENIED"
    # Eigenes Konto und Superadmin-Ebene nie per Token.
    r = bearer.put(f"/api/v1/admin/users/{me.id}", headers=h, json={"first_name": "X"})
    assert r.status_code == 403 and _err(r) == "SESSION_REQUIRED"
    r = bearer.put(f"/api/v1/admin/users/{teacher.id}", headers=h, json={"role": "superadmin"})
    assert r.status_code == 403 and _err(r) == "SESSION_REQUIRED"
    assert bearer.post("/api/v1/api-tokens", headers=h, json={"name": "y", "scopes": ["pages:read"]}).status_code == 403
    # Audit: via api + token_id
    entry = db.execute(select(AuditLog).where(AuditLog.action == "permission.user_changed")).scalar_one()
    assert entry.payload["via"] == "api" and entry.payload["token_id"]
    # Schalter aus: alles zu, Tokens bleiben.
    _set(db, "admin_api_enabled", False)
    r = bearer.get("/api/v1/admin/users", headers=h)
    assert r.status_code == 403 and _err(r) == "ADMIN_API_DISABLED"
    bearer.close()


def test_admin_token_needs_account_right(client, completed_setup, db, clock, login):
    """Admin mit freigegebenem Scope, aber ohne Konto-Recht: PERMISSION_DENIED."""
    _set(db, "admin_api_enabled", True)
    _set(db, "admin_2fa_policy", "optional")
    admin = _user(db, "a@example.com", "admin", OTHER_PW)
    client.put("/api/v1/permissions/matrix", json={"role": "admin", "key": "audit:read", "granted": True})
    c = login("a@example.com", OTHER_PW)
    secret = _enrol(c, clock, password=OTHER_PW)
    plain = c.post(
        "/api/v1/api-tokens",
        json={"name": "a", "scopes": ["audit:read"], "expires_in_days": 30, "mfa_code": _code(secret, clock)},
    ).json()["data"]["token"]
    h = {"Authorization": f"Bearer {plain}"}
    bearer = TestClient(client.app, base_url="http://share.example.org")
    assert bearer.get("/api/v1/admin/audit-log", headers=h).status_code == 200
    perms.set_override(db, target=admin, key="admin.audit", granted=False, actor_user_id=None)
    db.commit()
    r = bearer.get("/api/v1/admin/audit-log", headers=h)
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    bearer.close()


def test_wildcard_token_reaches_no_admin_endpoint(client, completed_setup, db):
    from app.models import ApiToken
    from app.services import api_tokens as api_tokens_service

    _set(db, "admin_api_enabled", True)
    me = _me(db)
    row, plain = api_tokens_service.create(db, user_id=me.id, name="alt", scopes=["*"], expires_at=None)
    db.commit()
    bearer = TestClient(client.app, base_url="http://share.example.org")
    r = bearer.get("/api/v1/admin/users", headers={"Authorization": f"Bearer {plain}"})
    assert r.status_code == 403 and _err(r) == "SCOPE_DENIED"
    bearer.close()
    del row, ApiToken


def test_scopes_list_hides_admin_scopes_while_off(client, completed_setup, db):
    keys = {s["key"] for s in client.get("/api/v1/scopes").json()["data"]}
    assert "pages:read" in keys and "users:admin" not in keys
    _set(db, "admin_api_enabled", True)
    items = client.get("/api/v1/scopes").json()["data"]
    assert any(s["key"] == "users:admin" and s["admin_scope"] for s in items)


# --- Migration 0032 ------------------------------------------------------------------


def test_migration_0032_down_and_up(client, completed_setup, db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine
    from app.models import ApiToken
    from app.services import api_tokens as api_tokens_service

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])
    admin = _user(db, "a@example.com", "admin", OTHER_PW)
    teacher = _user(db, "t@example.com", "teacher", TEACHER_PW)
    db.close()

    command.downgrade(cfg, "0031")
    try:
        assert "user_permissions" not in set(inspect(engine).get_table_names())
        with engine.begin() as conn:
            from sqlalchemy import text

            roles = dict(conn.execute(text("SELECT email, role FROM users")).all())
            assert roles[ADMIN_EMAIL] == "admin" and roles["a@example.com"] == "admin"
            # Stand vor 0032: Admin-Scopes an einem Token, Matrix ohne neue Rechte.
            conn.execute(text("DELETE FROM role_scopes WHERE scope LIKE 'feature.%' OR scope LIKE 'admin.%' OR scope LIKE 'tokens.%'"))
            conn.execute(
                text(
                    "INSERT INTO api_tokens (user_id, name, token_hash, prefix, scopes) "
                    "VALUES (:u, 'alt', 'h' || :u, 'abcdefgh', CAST(:s AS jsonb))"
                ),
                {"u": teacher.id, "s": '["pages:read", "users:admin"]'},
            )
            conn.execute(text("UPDATE app_settings SET value = '{\"v\": \"optional\"}' WHERE key = 'admin_2fa_policy'"))
            conn.execute(
                text(
                    "INSERT INTO app_settings (key, value) VALUES ('admin_2fa_policy', '{\"v\": \"optional\"}') "
                    "ON CONFLICT (key) DO NOTHING"
                )
            )
            conn.execute(text("DELETE FROM app_settings WHERE key LIKE 'api_token_max_%' OR key LIKE 'permissions_%'"))
    finally:
        command.upgrade(cfg, "head")
    perms.invalidate_cache()
    with engine.begin() as conn:
        from sqlalchemy import text

        roles = dict(conn.execute(text("SELECT email, role FROM users")).all())
        assert roles[ADMIN_EMAIL] == "superadmin" and roles["a@example.com"] == "superadmin"
        assert roles["t@example.com"] == "teacher"
        scopes = conn.execute(text("SELECT scopes FROM api_tokens WHERE name = 'alt'")).scalar_one()
        assert scopes == ["pages:read"]
        assert conn.execute(text("SELECT count(*) FROM audit_log WHERE action = 'token.scopes_migrated'")).scalar_one() == 1
    from app.db import SessionLocal

    with SessionLocal() as s2:
        assert perms.token_limits(s2, "teacher") == {"token_max_days": 0, "token_max_active": 0}
        assert mfa.policy(s2, "superadmin") == "optional"
        assert "feature.github" in perms.load_for_role(s2, "teacher")
        assert "admin.users" in perms.load_for_role(s2, "admin")
        assert "admin.users" not in perms.load_for_role(s2, "teacher")
    del admin


# --- Seiten rendern ---------------------------------------------------------------


def test_admin_pages_render_per_role(client, completed_setup, db, login):
    for path in ("/admin", "/admin/users", "/admin/permissions", "/admin/settings", "/admin/system",
                 "/admin/wartung", "/admin/updates", "/admin/mitteilungen", "/admin/audit",
                 "/einstellungen", "/profil"):
        r = client.get(path)
        assert r.status_code == 200, (path, r.status_code)
    # Menü: „Updates und Wartung“ steht nur beim Superadmin (Abschnitt Instanz).
    assert 'href="/admin/updates"' in client.get("/dashboard").text
    _user(db, "a@example.com", "admin", OTHER_PW)
    c = login("a@example.com", OTHER_PW)
    text = c.get("/dashboard").text
    assert 'href="/admin/users"' in text and 'href="/admin/updates"' not in text
    for path in ("/admin", "/admin/users", "/admin/permissions", "/admin/settings",
                 "/admin/wartung", "/admin/mitteilungen"):
        assert c.get(path).status_code == 200, path
    page = c.get("/admin/wartung").text
    assert 'data-hs="updates-card"' not in page and 'data-hs="wartung-messages"' in page
    assert c.get("/admin/updates").status_code == 403


def test_new_keys_hint_keeps_label_context(client, completed_setup):
    """``newInCode.map(labelOf)`` verlor ``this`` — der Hinweis blieb nach Updates leer."""
    html = client.get("/admin/permissions").text
    assert "newInCode.map(labelOf)" not in html
    assert "newInCode.map(k => labelOf(k))" in html
