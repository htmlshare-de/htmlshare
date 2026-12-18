"""Partner-Apps und Kontenzuordnung (ADR 0008)."""
from __future__ import annotations

import io
import os
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import (
    AuditLog,
    Page,
    PageShare,
    PageVersion,
    PartnerApp,
    PartnerLink,
    RoleScope,
    User,
    UserPermission,
)
from app.services import permissions

TEACHER_EMAIL = "anne@example.com"

MANIFEST = b"""<?xml version="1.0" encoding="UTF-8"?>
<manifest identifier="M1" version="1"
  xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2"
  xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">
  <metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>
  <organizations default="ORG1">
    <organization identifier="ORG1">
      <title>Kurs</title>
      <item identifier="I1" identifierref="R1"><title>Teil 1</title></item>
    </organization>
  </organizations>
  <resources>
    <resource identifier="R1" type="webcontent" adlcp:scormtype="sco" href="sco/index.html">
      <file href="sco/index.html"/>
    </resource>
  </resources>
</manifest>
"""


def _scorm_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("imsmanifest.xml", MANIFEST)
        zf.writestr("sco/index.html", b"<!doctype html><title>SCO</title><h1>SCO</h1>")
    return buf.getvalue()


# --- Helfer ----------------------------------------------------------------------


@pytest.fixture
def anon():
    """Client ohne Cookie — so kommt eine Partner-App an."""
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as c:
        yield c


def _settings(client, **values):
    r = client.put("/api/v1/admin/settings", json=values)
    assert r.status_code == 204, r.text


@pytest.fixture
def partner_on(client, completed_setup):
    _settings(client, scorm_enabled=True, partner_apps_enabled=True)
    return client


def _create_partner(client, name="Scormit", actions=None, days=365) -> tuple[int, str]:
    body = {"name": name, "expires_in_days": days}
    if actions is not None:
        body["actions"] = actions
    r = client.post("/api/v1/admin/partner-apps", json=body)
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["key"].startswith("sk_partner_")
    return data["id"], data["key"]


def _h(key, ref=None) -> dict:
    headers = {"Authorization": f"Bearer {key}"}
    if ref:
        headers["X-Partner-User"] = ref
    return headers


def _propose(anon, key, email=TEACHER_EMAIL) -> str:
    r = anon.post("/api/v1/partner/links", json={"email": email}, headers=_h(key))
    assert r.status_code == 202, r.text
    assert r.json()["data"]["status"] == "pending"
    return r.json()["data"]["ref"]


def _confirm(client, ref) -> None:
    r = client.get("/api/v1/admin/partner-links?status=pending")
    assert r.status_code == 200, r.text
    rows = r.json()["data"]["links"]
    # Die ref sieht die Verwaltung nicht; je Test gibt es nur passende Anfragen.
    for item in rows:
        if item["match"]:
            rc = client.post(f"/api/v1/admin/partner-links/{item['id']}/confirm")
            assert rc.status_code == 200, rc.text
            return
    raise AssertionError("keine bestätigbare Anfrage")


def _send(anon, key, ref, title="Bruchrechnen", content=None):
    return anon.post(
        "/api/v1/partner/pages",
        headers=_h(key, ref),
        data={"title": title},
        files={"file": ("kurs.zip", content or _scorm_zip(), "application/zip")},
    )


def _send_version(anon, key, ref, page_id, content=None):
    return anon.post(
        f"/api/v1/partner/pages/{page_id}/versions",
        headers=_h(key, ref),
        data={"note": "aus Scormit"},
        files={"file": ("kurs.zip", content or _scorm_zip(), "application/zip")},
    )


@pytest.fixture
def linked(partner_on, make_teacher, anon):
    """Partner-App, Lehrkraft, bestätigte Zuordnung."""
    teacher, teacher_id = make_teacher()
    app_id, key = _create_partner(partner_on)
    ref = _propose(anon, key)
    _confirm(partner_on, ref)
    return {"client": partner_on, "teacher": teacher, "teacher_id": teacher_id,
            "app_id": app_id, "key": key, "ref": ref, "anon": anon}


def _code(r) -> str:
    return r.json()["error"]["code"]


# --- Schalter --------------------------------------------------------------------


def test_disabled_by_default(client, completed_setup, anon):
    _settings(client, scorm_enabled=True)
    _, key = _create_partner(client)
    r = anon.get("/api/v1/partner/whoami", headers=_h(key))
    assert r.status_code == 403 and _code(r) == "PARTNER_APPS_DISABLED"


def test_api_tokens_off_disables_partner(partner_on, anon):
    _, key = _create_partner(partner_on)
    assert anon.get("/api/v1/partner/whoami", headers=_h(key)).status_code == 200
    _settings(partner_on, api_tokens_enabled=False)
    r = anon.get("/api/v1/partner/whoami", headers=_h(key))
    assert r.status_code == 403 and _code(r) == "PARTNER_APPS_DISABLED"


def test_switch_owned_by_system(partner_on):
    assert permissions.setting_owner("partner_apps_enabled") == "system.settings"
    view = partner_on.get("/api/v1/admin/settings").json()["data"]
    assert view["partner_apps_enabled"] is True


# --- Schlüssel -------------------------------------------------------------------


def test_whoami_and_bad_keys(partner_on, anon):
    _, key = _create_partner(partner_on, actions=["scorm:create"])
    r = anon.get("/api/v1/partner/whoami", headers=_h(key))
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["name"] == "Scormit" and data["actions"] == ["scorm:create"]
    assert data["scorm_enabled"] is True and key.startswith(data["key_prefix"])

    assert anon.get("/api/v1/partner/whoami").status_code == 401
    r = anon.get("/api/v1/partner/whoami", headers=_h("sk_partner_falsch"))
    assert r.status_code == 401 and _code(r) == "PARTNER_KEY_INVALID"
    r = anon.get("/api/v1/partner/whoami", headers=_h("sk_normalertoken"))
    assert r.status_code == 401


def test_partner_key_is_no_user_elsewhere(partner_on, anon, db):
    _settings(partner_on, mcp_enabled=True)
    _, key = _create_partner(partner_on)
    for method, path in (
        ("get", "/api/v1/pages"),
        ("get", "/api/v1/me"),
        ("get", "/api/v1/admin/settings"),
        ("get", "/api/v1/admin/partner-apps"),
        ("get", "/api/v1/me/partner-links"),
    ):
        r = getattr(anon, method)(path, headers=_h(key))
        assert r.status_code == 401, (path, r.status_code, r.text)
    r = anon.post("/api/v1/mcp", headers=_h(key), json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401
    r = anon.get("/dashboard", headers=_h(key), follow_redirects=False)
    assert r.status_code != 200 or "Dashboard" not in r.text
    # Kein Audit ``token.*`` für Partner-Schlüssel auf fremden Routen.
    actions = db.execute(select(AuditLog.action)).scalars().all()
    assert not [a for a in actions if a.startswith("token.")]


def test_expired_key(partner_on, anon, db):
    app_id, key = _create_partner(partner_on)
    row = db.get(PartnerApp, app_id)
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    r = anon.get("/api/v1/partner/whoami", headers=_h(key))
    assert r.status_code == 401 and _code(r) == "PARTNER_KEY_EXPIRED"
    db.expire_all()
    denied = db.execute(select(AuditLog).where(AuditLog.action == "partner.denied")).scalar_one()
    assert denied.payload["reason"] == "expired"
    assert key not in str(denied.payload)


def test_create_validation(partner_on):
    r = partner_on.post("/api/v1/admin/partner-apps", json={"name": "X", "expires_in_days": 400})
    assert r.status_code == 400 and _code(r) == "PARTNER_EXPIRY_INVALID"
    r = partner_on.post("/api/v1/admin/partner-apps", json={"name": "X", "actions": ["pages:write"]})
    assert r.status_code == 400 and _code(r) == "PARTNER_ACTIONS_INVALID"
    _create_partner(partner_on, name="Scormit")
    r = partner_on.post("/api/v1/admin/partner-apps", json={"name": "scormit"})
    assert r.status_code == 409 and _code(r) == "PARTNER_NAME_TAKEN"


# --- Zuordnung ---------------------------------------------------------------------


def test_proposal_reveals_nothing(partner_on, anon, db):
    _, key = _create_partner(partner_on)
    r1 = anon.post("/api/v1/partner/links", json={"email": "niemand@example.com"}, headers=_h(key))
    r2 = anon.post("/api/v1/partner/links", json={"email": "Niemand@Example.com"}, headers=_h(key))
    assert r1.status_code == r2.status_code == 202
    assert r1.json()["data"]["ref"] == r2.json()["data"]["ref"]
    assert set(r1.json()["data"]) == {"ref", "status"}
    r = anon.post("/api/v1/partner/links", json={"email": "kaputt"}, headers=_h(key))
    assert r.status_code == 400 and _code(r) == "EMAIL_INVALID"

    links = partner_on.get("/api/v1/admin/partner-links").json()["data"]["links"]
    assert len(links) == 1 and links[0]["match"] is None
    r = partner_on.post(f"/api/v1/admin/partner-links/{links[0]['id']}/confirm")
    assert r.status_code == 409 and _code(r) == "PARTNER_LINK_NO_ACCOUNT"
    r = partner_on.post(f"/api/v1/admin/partner-links/{links[0]['id']}/reject")
    assert r.status_code == 204
    db.expire_all()
    row = db.execute(select(PartnerLink)).scalar_one()
    assert row.status == "rejected" and row.proposed_email is None
    st = anon.get(f"/api/v1/partner/links/{r1.json()['data']['ref']}", headers=_h(key))
    assert st.json()["data"]["status"] == "rejected"
    # Audit enthält keine E-Mail.
    payloads = db.execute(select(AuditLog.payload)).scalars().all()
    assert "niemand@example.com" not in str(payloads)


def test_pending_link_cannot_send(partner_on, make_teacher, anon):
    make_teacher()
    _, key = _create_partner(partner_on)
    ref = _propose(anon, key)
    r = anon.get("/api/v1/partner/limits", headers=_h(key, ref))
    assert r.status_code == 403 and _code(r) == "PARTNER_LINK_PENDING"
    r = _send(anon, key, ref)
    assert r.status_code == 403 and _code(r) == "PARTNER_LINK_PENDING"
    r = anon.get("/api/v1/partner/limits", headers=_h(key))
    assert r.status_code == 400 and _code(r) == "PARTNER_USER_MISSING"


def test_foreign_and_unknown_ref(linked):
    anon, client = linked["anon"], linked["client"]
    _, other_key = _create_partner(client, name="Andere App")
    for key, ref in ((other_key, linked["ref"]), (linked["key"], "pl_gibtsnicht")):
        r = anon.get("/api/v1/partner/limits", headers=_h(key, ref))
        assert r.status_code == 403 and _code(r) == "PARTNER_LINK_INVALID"
    r = anon.get(f"/api/v1/partner/links/{linked['ref']}", headers=_h(other_key))
    assert r.status_code == 404 and _code(r) == "NOT_FOUND"


# --- Senden ------------------------------------------------------------------------


def test_full_flow(linked, db):
    anon, key, ref = linked["anon"], linked["key"], linked["ref"]
    r = anon.get("/api/v1/partner/limits", headers=_h(key, ref))
    assert r.status_code == 200, r.text
    lim = r.json()["data"]
    assert lim["scorm_enabled"] is True and lim["scorm_max_upload_mb"] == 50
    assert lim["actions"] == ["scorm:create", "scorm:update"] and lim["free_mb"] > 0

    r = _send(anon, key, ref)
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["kind"] == "scorm" and data["version"] == 1 and data["sco_count"] == 1
    assert data["manage_url"] == "https://share.example.org/dashboard"
    page_id = data["page_id"]

    db.expire_all()
    page = db.get(Page, page_id)
    assert page.user_id == linked["teacher_id"] and page.partner_app_id == linked["app_id"]
    shares = db.execute(select(PageShare).where(PageShare.page_id == page_id)).scalars().all()
    assert shares and not any(s.is_public for s in shares)
    version = db.execute(select(PageVersion).where(PageVersion.page_id == page_id)).scalar_one()
    assert version.source == "partner"
    audit = db.execute(select(AuditLog).where(AuditLog.action == "page.created")).scalar_one()
    assert audit.actor_user_id == linked["teacher_id"]
    assert audit.payload["partner_id"] == linked["app_id"]

    r = _send_version(anon, key, ref, page_id)
    assert r.status_code == 201, r.text
    assert r.json()["data"]["version"] == 2

    # Lehrkraft sieht das Kennzeichen im Dashboard (G4) und die Verbindung.
    pages = linked["teacher"].get("/api/v1/pages").json()["data"]
    assert pages[0]["partner_app_name"] == "Scormit"
    mine = linked["teacher"].get("/api/v1/me/partner-links").json()["data"]
    assert [c["partner_name"] for c in mine["links"]] == ["Scormit"]
    assert mine["links"][0]["last_used_at"]


def test_version_only_on_own_partner_pages(linked, db):
    anon, key, ref, client = linked["anon"], linked["key"], linked["ref"], linked["client"]
    teacher = linked["teacher"]
    # Eigene SCORM-Seite der Lehrkraft, normal hochgeladen.
    r = teacher.post(
        "/api/v1/pages", data={"title": "Eigen", "kind": "scorm"},
        files={"file": ("k.zip", _scorm_zip(), "application/zip")},
    )
    assert r.status_code == 201, r.text
    own_id = r.json()["data"]["id"]
    # Seite einer anderen Partner-App für dieselbe Person.
    other_id, other_key = _create_partner(client, name="Andere App")
    other_ref = _propose(anon, other_key)
    _confirm(client, other_ref)
    r = _send(anon, other_key, other_ref)
    assert r.status_code == 201, r.text
    foreign_id = r.json()["data"]["page_id"]
    # Eigene Partner-Seite im Papierkorb.
    r = _send(anon, key, ref)
    trashed_id = r.json()["data"]["page_id"]
    assert teacher.delete(f"/api/v1/pages/{trashed_id}").status_code == 204

    for page_id in (own_id, foreign_id, trashed_id, 999999):
        r = _send_version(anon, key, ref, page_id)
        assert r.status_code == 404 and _code(r) == "NOT_FOUND", (page_id, r.text)


def test_new_page_never_public_and_no_extra_fields(linked, db):
    anon = linked["anon"]
    r = anon.post(
        "/api/v1/partner/pages",
        headers=_h(linked["key"], linked["ref"]),
        data={"title": "Kurs", "is_public": "true", "password": "x"},
        files={"file": ("kurs.zip", _scorm_zip(), "application/zip")},
    )
    assert r.status_code == 201
    shares = db.execute(select(PageShare)).scalars().all()
    assert shares and not any(s.is_public for s in shares)


def test_scorm_disabled_and_invalid_package(linked):
    anon, key, ref, client = linked["anon"], linked["key"], linked["ref"], linked["client"]
    r = _send(anon, key, ref, content=b"<html>kein Paket</html>")
    assert r.status_code in (400, 409, 422) and _code(r).startswith("SCORM")
    _settings(client, scorm_enabled=False)
    r = _send(anon, key, ref)
    assert r.status_code == 403 and _code(r) == "SCORM_DISABLED"


def test_quota(linked, db):
    user = db.get(User, linked["teacher_id"])
    user.storage_mb = 0
    db.commit()
    r = _send(linked["anon"], linked["key"], linked["ref"])
    assert r.status_code == 413 and _code(r) == "QUOTA_EXCEEDED"


# --- Rechte ------------------------------------------------------------------------


def test_partner_action_limits(partner_on, make_teacher, anon):
    make_teacher()
    _, key = _create_partner(partner_on, actions=["scorm:update"])
    ref = _propose(anon, key)
    _confirm(partner_on, ref)
    r = _send(anon, key, ref)
    assert r.status_code == 403 and _code(r) == "PARTNER_ACTION_DENIED"


def test_account_override_blocks_partner(linked, db):
    db.add(UserPermission(user_id=linked["teacher_id"], key="tokens.partner", granted=False))
    db.commit()
    permissions.invalidate_cache()
    r = _send(linked["anon"], linked["key"], linked["ref"])
    assert r.status_code == 403 and _code(r) == "PERMISSION_DENIED"
    lim = linked["anon"].get("/api/v1/partner/limits", headers=_h(linked["key"], linked["ref"]))
    assert lim.json()["data"]["actions"] == []


def test_role_without_pages_write(linked, db):
    db.query(RoleScope).filter(
        RoleScope.role == "teacher", RoleScope.scope == "pages:write"
    ).delete()
    db.commit()
    permissions.invalidate_cache()
    r = _send(linked["anon"], linked["key"], linked["ref"])
    assert r.status_code == 403 and _code(r) == "SCOPE_DENIED"


def test_inactive_account(linked, db):
    user = db.get(User, linked["teacher_id"])
    user.is_active = False
    db.commit()
    r = _send(linked["anon"], linked["key"], linked["ref"])
    assert r.status_code == 403 and _code(r) == "PARTNER_LINK_INVALID"


def test_teacher_cannot_manage(linked):
    teacher = linked["teacher"]
    assert teacher.get("/api/v1/admin/partner-apps").status_code == 403
    assert teacher.get("/api/v1/admin/partner-links").status_code == 403
    assert teacher.get("/admin/partner", follow_redirects=False).status_code in (303, 403)


def test_catalog_entries():
    assert permissions.get("system.partner_apps").min_role == "superadmin"
    assert permissions.get("admin.partner_links").defaults == frozenset({"admin"})
    assert permissions.get("tokens.partner").defaults == frozenset({"teacher", "admin"})


# --- Trennen, Erneuern, Widerrufen -------------------------------------------------


@pytest.mark.parametrize("by", ["user", "admin", "partner"])
def test_disconnect(linked, db, by):
    anon, key, ref = linked["anon"], linked["key"], linked["ref"]
    link_id = db.execute(select(PartnerLink.id)).scalar_one()
    if by == "user":
        r = linked["teacher"].post(f"/api/v1/me/partner-links/{link_id}/disconnect")
    elif by == "admin":
        r = linked["client"].post(f"/api/v1/admin/partner-links/{link_id}/disconnect")
    else:
        r = anon.delete(f"/api/v1/partner/links/{ref}", headers=_h(key))
    assert r.status_code == 204, r.text
    r = _send(anon, key, ref)
    assert r.status_code == 403 and _code(r) == "PARTNER_LINK_DISCONNECTED"
    db.expire_all()
    row = db.get(PartnerLink, link_id)
    assert row.status == "disconnected" and row.disconnected_by == by
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "partner.link.disconnected")
    ).scalar_one()
    assert entry.payload["by"] == by


def test_teacher_can_disconnect_when_switch_off(linked, db):
    _settings(linked["client"], partner_apps_enabled=False)
    link_id = db.execute(select(PartnerLink.id)).scalar_one()
    r = linked["teacher"].post(f"/api/v1/me/partner-links/{link_id}/disconnect")
    assert r.status_code == 204


def test_rotate_keeps_links_and_revoke_disconnects(linked, db):
    anon, client, ref = linked["anon"], linked["client"], linked["ref"]
    r = client.post(f"/api/v1/admin/partner-apps/{linked['app_id']}/rotate")
    assert r.status_code == 200
    new_key = r.json()["data"]["key"]
    assert anon.get("/api/v1/partner/whoami", headers=_h(linked["key"])).status_code == 401
    assert _send(anon, new_key, ref).status_code == 201

    r = client.post(f"/api/v1/admin/partner-apps/{linked['app_id']}/revoke")
    assert r.status_code == 200 and r.json()["data"]["status"] == "revoked"
    r = anon.get("/api/v1/partner/whoami", headers=_h(new_key))
    assert r.status_code == 401 and _code(r) == "PARTNER_KEY_INVALID"
    db.expire_all()
    link = db.execute(select(PartnerLink)).scalar_one()
    assert link.status == "disconnected" and link.disconnected_by == "admin"
    # Name ist nach dem Widerruf wieder frei.
    _create_partner(client, name="Scormit")
    actions = set(db.execute(select(AuditLog.action)).scalars())
    assert {"partner.created", "partner.key_rotated", "partner.revoked",
            "partner.link.proposed", "partner.link.confirmed"} <= actions


def test_update_app(linked, db):
    client = linked["client"]
    r = client.patch(f"/api/v1/admin/partner-apps/{linked['app_id']}",
                     json={"actions": ["scorm:create"], "expires_in_days": 30})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["actions"] == ["scorm:create"]
    entry = db.execute(select(AuditLog).where(AuditLog.action == "partner.updated")).scalar_one()
    assert set(entry.payload["changes"]) == {"actions", "expires_at"}


def test_user_purge_removes_link(linked, db):
    user = db.get(User, linked["teacher_id"])
    db.delete(user)
    db.commit()
    assert db.execute(select(PartnerLink)).scalars().all() == []
    assert db.get(PartnerApp, linked["app_id"]) is not None


def test_teacher_sees_pending(partner_on, make_teacher, anon):
    teacher, _ = make_teacher()
    _, key = _create_partner(partner_on)
    _propose(anon, key)
    data = teacher.get("/api/v1/me/partner-links").json()["data"]
    assert data["links"] == [] and [p["partner_name"] for p in data["pending"]] == ["Scormit"]


# --- Rate-Limit, Erinnerung, Migration -----------------------------------------


def test_rate_limit(partner_on, anon, monkeypatch):
    from app.routers import partner as partner_router
    from app.services.sliding_window import SlidingWindow

    _, key = _create_partner(partner_on)
    monkeypatch.setattr(partner_router, "RATE_LIMIT_ENABLED", True)
    monkeypatch.setattr(partner_router, "write_limiter", SlidingWindow(1))
    monkeypatch.setattr(partner_router, "request_limiter", SlidingWindow(100))
    assert anon.post("/api/v1/partner/links", json={"email": "a@example.com"},
                     headers=_h(key)).status_code == 202
    r = anon.post("/api/v1/partner/links", json={"email": "b@example.com"}, headers=_h(key))
    assert r.status_code == 429 and _code(r) == "RATE_LIMITED"
    assert int(r.headers["Retry-After"]) >= 1


def test_reminder_includes_partner_app(partner_on, db):
    from app.services import reminders

    app_id, _ = _create_partner(partner_on)
    now = datetime.now(timezone.utc)
    row = db.get(PartnerApp, app_id)
    row.created_at = now - timedelta(days=300)
    row.expires_at = now + timedelta(days=3)
    db.commit()
    items = [d for d in reminders._due_items(db, now, timedelta(days=7)) if d.kind == "partner"]
    assert len(items) == 1
    admin_id = db.execute(select(User.id).where(User.email == "admin@example.com")).scalar_one()
    assert items[0].recipients == (admin_id,)
    _subject = reminders._subject(0, 0, "HTMLShare", 1)
    assert "1 Partner-App" in _subject


def test_migration_0033_down_and_up():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    command.downgrade(cfg, "0032")
    try:
        tables = set(inspect(engine).get_table_names())
        assert not {"partner_apps", "partner_links"} & tables
        assert "partner_app_id" not in columns("pages")
    finally:
        command.upgrade(cfg, "head")
    tables = set(inspect(engine).get_table_names())
    assert {"partner_apps", "partner_links"} <= tables
    assert "partner_app_id" in columns("pages")


# --- Oberflächen -------------------------------------------------------------------


def test_pages_render(linked):
    client, teacher = linked["client"], linked["teacher"]
    r = client.get("/admin/partner")
    assert r.status_code == 200 and 'data-hs="admin-partner"' in r.text
    assert 'data-hs="partner-links"' in r.text and "Neue Partner-App" in r.text
    assert 'href="/admin/partner"' in r.text  # Menüeintrag
    r = client.get("/admin/system")
    assert r.status_code == 200 and 'data-hs="partner-switch"' in r.text
    r = teacher.get("/einstellungen")
    assert r.status_code == 200 and 'data-hs="partner-connections"' in r.text
    assert 'href="/admin/partner"' not in r.text


def test_admin_page_hint_when_off(client, completed_setup):
    r = client.get("/admin/partner")
    assert r.status_code == 200 and 'data-hs="partner-disabled"' in r.text
