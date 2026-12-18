"""Einstellungen je Gruppe (ADR 0010).

Abgedeckt:

- API und Rechte: nur Superadmins ändern, der Admin liest die eigene Gruppe.
- Prüfung der Werte, ``null`` = wieder wie die Instanz, Audit, Zähler.
- Beide Richtungen: an, obwohl die Instanz aus ist — und umgekehrt.
- Wessen Gruppe gilt: angemeldetes Konto, Konto der Freigabe, Einladung,
  neues Konto, Bearer-Token.
- Jobs rechnen je Gruppe (Löschfrist der Eingaben, Kontoablauf).
- Gruppen aus: alle Abweichungen ruhen.
- Die Maske der Instanz zeigt die Werte der Instanz.
- Vollständigkeit: jeder Schlüssel ist „je Gruppe“ oder „instanzweit“.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import AuditLog, GroupSetting, Page, PageShare, ShareResponse, SignupCode, User
from app.services import account_expiry, backups, group_settings, mfa, reminders
from app.services import permissions as perms
from app.services import responses as responses_service
from app.services import settings as settings_repo
from app.services import signup as signup_service
from app.tests.test_groups import (  # noqa: F401 — Fixtures und Helfer
    PW,
    _err,
    _user,
    login,
    world,
)


def _put(c, gid, **values):
    return c.put(f"/api/v1/admin/groups/{gid}/settings", json={"values": values})


def _item(data, key):
    return next(i for i in data["items"] if i["key"] == key)


def _fresh(db, user):
    db.expire_all()
    return db.get(User, user.id)


# --- API und Rechte -------------------------------------------------------------


def test_api_rights_and_validation(world, db, login):
    root, admin_a, admin_b = world["root_client"], world["admin_a_client"], world["admin_b_client"]
    a, b = world["a"], world["b"]

    data = root.get(f"/api/v1/admin/groups/{b}/settings").json()["data"]
    assert data["can_edit"] is True and data["overridden_count"] == 0
    assert {i["key"] for i in data["items"]} == set(group_settings.SPECS)
    item = _item(data, "transfer_ttl_days")
    assert item["instance"] == 30 and item["value"] is None and item["effective"] == 30
    assert item["low"] == 1 and item["high"] == 365 and item["kind"] == "int"

    # Der Admin liest die eigene Gruppe, eine fremde gibt es für ihn nicht.
    own = admin_b.get(f"/api/v1/admin/groups/{b}/settings")
    assert own.status_code == 200 and own.json()["data"]["can_edit"] is False
    assert admin_b.get(f"/api/v1/admin/groups/{a}/settings").status_code == 404
    r = _put(admin_b, b, transfer_ttl_days=5)
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    teacher = login("lehrkraft-b@example.com")
    assert teacher.get(f"/api/v1/admin/groups/{b}/settings").status_code == 403

    # Prüfung wie in der Maske der Instanz.
    for bad in (
        {"transfer_ttl_days": 0},
        {"transfer_ttl_days": "viele"},
        {"transfers_enabled": "ja"},
        {"admin_2fa_policy": "manchmal"},
        {"app_name": "Schule B"},  # instanzweit
        {"privacy_check_extra_hosts": "https://kein.host/pfad"},
    ):
        r = _put(root, b, **bad)
        assert r.status_code == 422, (bad, r.text)
    assert db.execute(select(GroupSetting)).first() is None

    r = _put(
        root, b,
        transfer_ttl_days=5, responses_enabled=True, admin_2fa_policy="optional",
        privacy_check_extra_hosts="IServ.Musterstadt.example.org\n",
        account_expiry_note="  Bitte sichern.  ",
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["overridden_count"] == 5
    assert _item(data, "transfer_ttl_days")["effective"] == 5
    assert _item(data, "transfer_ttl_days")["instance"] == 30
    assert _item(data, "privacy_check_extra_hosts")["value"] == "iserv.musterstadt.example.org"
    assert _item(data, "account_expiry_note")["value"] == "Bitte sichern."
    assert _item(data, "responses_enabled")["overridden"] is True

    eintrag = db.execute(
        select(AuditLog).where(AuditLog.action == "group.settings_updated")
    ).scalars().one()
    assert eintrag.group_id == b
    assert eintrag.payload["changes"]["transfer_ttl_days"] == {"old": None, "new": 5}
    groups = {g["id"]: g for g in root.get("/api/v1/admin/groups").json()["data"]["groups"]}
    assert groups[b]["settings_count"] == 5 and groups[a]["settings_count"] == 0

    # ``null`` nimmt die Abweichung zurück; Unverändertes schreibt kein Audit.
    r = _put(root, b, transfer_ttl_days=None, responses_enabled=True)
    assert r.status_code == 200 and r.json()["data"]["overridden_count"] == 4
    assert _item(r.json()["data"], "transfer_ttl_days")["effective"] == 30
    changes = [
        e.payload["changes"]
        for e in db.execute(
            select(AuditLog).where(AuditLog.action == "group.settings_updated").order_by(AuditLog.id)
        ).scalars()
    ]
    assert changes[-1] == {"transfer_ttl_days": {"old": 5, "new": None}}


def test_settings_api_needs_groups(client, completed_setup):
    assert client.get("/api/v1/admin/groups/1/settings").status_code == 404
    assert _put(client, 1, transfer_ttl_days=5).status_code == 404


# --- Beide Richtungen -----------------------------------------------------------


def test_group_can_have_what_the_instance_lacks_and_vice_versa(world, db, login):
    root, b = world["root_client"], world["b"]
    teacher_a, teacher_b = world["teacher_a"], world["teacher_b"]
    assert settings_repo.get_scalar(db, "responses_enabled") is False
    assert settings_repo.get_scalar(db, "transfers_enabled") is True

    assert _put(root, b, responses_enabled=True, transfers_enabled=False).status_code == 200

    with group_settings.scope_user(db, _fresh(db, teacher_b)):
        assert responses_service.is_enabled(db) is True
        assert perms.feature_on(db, teacher_b, "feature.responses")
        assert not perms.feature_on(db, teacher_b, "feature.transfers")
    with group_settings.scope_user(db, _fresh(db, teacher_a)):
        assert responses_service.is_enabled(db) is False
        assert not perms.feature_on(db, teacher_a, "feature.responses")
        assert perms.feature_on(db, teacher_a, "feature.transfers")
    # Ohne Gruppe an der Sitzung gilt die Instanz.
    assert responses_service.is_enabled(db) is False

    # Im Request: Der Postkorb ist für B aus, für A an.
    cb, ca = login("lehrkraft-b@example.com"), login("lehrkraft-a@example.com")
    r = cb.get("/api/v1/users/directory")
    assert r.status_code == 403 and _err(r) == "TRANSFERS_DISABLED"
    assert ca.get("/api/v1/users/directory").status_code == 200

    # Die Sperre je Gruppe gewinnt über den Schalter.
    r = root.put(f"/api/v1/admin/groups/{b}/rules", json={"denied": ["feature.responses"]})
    assert r.status_code == 200, r.text
    with group_settings.scope_user(db, _fresh(db, teacher_b)):
        assert responses_service.is_enabled(db) is True
        assert not perms.feature_on(db, _fresh(db, teacher_b), "feature.responses")


def test_dependencies_use_the_values_of_the_group(world, db):
    root, a, b = world["root_client"], world["a"], world["b"]
    # Instanz: Tokens an, MCP aus. B: MCP an. A: Tokens aus.
    assert _put(root, b, mcp_enabled=True).status_code == 200
    assert _put(root, a, api_tokens_enabled=False).status_code == 200
    with group_settings.scope(db, b):
        assert perms.available(db, "tokens.mcp") and perms.available(db, "tokens.create")
    with group_settings.scope(db, a):
        assert not perms.available(db, "tokens.create")
        assert not perms.available(db, "tokens.mcp")
    assert not perms.available(db, "tokens.mcp")  # Instanz
    # MCP in B ohne Tokens in B: wirkt nicht.
    assert _put(root, b, api_tokens_enabled=False).status_code == 200
    with group_settings.scope(db, b):
        assert not perms.available(db, "tokens.mcp")


# --- Wessen Gruppe gilt ---------------------------------------------------------


def test_public_share_follows_the_group_of_its_owner(world, db):
    root, b = world["root_client"], world["b"]

    def share_of(owner: User) -> PageShare:
        page = Page(user_id=owner.id, title="Quiz", uuid=uuid.uuid4())
        db.add(page)
        db.flush()
        share = PageShare(
            page_id=page.id, user_id=owner.id, name="Standard",
            slug=uuid.uuid4().hex[:10], is_public=True, responses_mode="collect",
        )
        db.add(share)
        db.commit()
        return share

    in_a, in_b = share_of(world["teacher_a"]), share_of(world["teacher_b"])
    assert responses_service.active_mode(db, in_b) == "off"
    assert _put(root, b, responses_enabled=True).status_code == 200
    # Ohne angemeldetes Konto — wie beim Aufruf durch Schüler:innen.
    assert responses_service.active_mode(db, in_b) == "collect"
    assert responses_service.active_mode(db, in_a) == "off"
    # Auch wenn die Sitzung gerade mit einer anderen Gruppe liest.
    with group_settings.scope(db, world["a"]):
        assert responses_service.active_mode(db, in_b) == "collect"


def test_invites_and_new_accounts_use_the_target_group(world, db, login):
    root, admin_a, admin_b = world["root_client"], world["admin_a_client"], world["admin_b_client"]
    a, b = world["a"], world["b"]
    # Einladungscodes sind instanzweit aus — nur B bekommt sie.
    assert _put(root, b, signup_codes_enabled=True, signup_default_quota_mb=77,
                ui_mode_default="expert").status_code == 200

    body = {"kind": "pool", "label": "Kurs", "count": 5,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()}

    def code_of(c) -> tuple[str, int]:
        r = c.post("/api/v1/admin/signup-invites", json=body)
        assert r.status_code == 201, r.text
        row = db.execute(
            select(SignupCode).where(SignupCode.invite_id == r.json()["data"]["id"])
        ).scalars().first()
        return signup_service.plain_of(row), r.json()["data"]["storage_mb"]

    plain_a, mb_a = code_of(admin_a)
    plain, mb_b = code_of(admin_b)
    # Vorgabe für den Speicher: die der Gruppe, in die eingeladen wird.
    assert (mb_a, mb_b) == (25, 77)

    anon = login()
    assert anon.get("/auth/join").status_code == 200
    assert anon.get(f"/auth/join/{plain}").status_code == 200
    # Der Code aus A führt nirgends hin: Dort sind Einladungscodes aus.
    assert anon.get(f"/auth/join/{plain_a}").status_code == 404
    r = anon.post(
        f"/auth/join/{plain}",
        data={"first_name": "Neu", "last_name": "Hier", "email": "neu-b@example.com",
              "password": PW, "password_repeat": PW, "accept_terms": "1"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    neu = db.execute(select(User).where(User.email == "neu-b@example.com")).scalar_one()
    assert neu.group_id == b and neu.ui_mode == "expert"

    # Schaltet der Superadmin die Codes für B wieder aus, gibt es die Seite nicht mehr.
    assert _put(root, b, signup_codes_enabled=False).status_code == 200
    assert login().get("/auth/join").status_code == 404

    # Ein Konto, das der Superadmin in B anlegt, startet im Modus von B.
    r = root.post(
        "/api/v1/admin/users",
        json={"first_name": "Von", "last_name": "Oben", "email": "oben@example.com",
              "mode": "initial", "initial_password": PW, "group_id": b},
    )
    assert r.status_code == 201, r.text
    assert db.get(User, r.json()["data"]["user"]["id"]).ui_mode == "expert"
    r = root.post(
        "/api/v1/admin/users",
        json={"first_name": "In", "last_name": "A", "email": "in-a@example.com",
              "mode": "initial", "initial_password": PW, "group_id": a},
    )
    assert db.get(User, r.json()["data"]["user"]["id"]).ui_mode == "standard"


def test_bearer_token_follows_the_group_switch(world, db, login):
    root, a, b = world["root_client"], world["a"], world["b"]

    def issue(c) -> str:
        r = c.post(
            "/api/v1/api-tokens",
            json={"name": "ci", "scopes": ["pages:read"], "expires_in_days": 30},
        )
        assert r.status_code == 201, r.text
        return r.json()["data"]["token"]

    def call(token):
        return login().get("/api/v1/pages", headers={"Authorization": f"Bearer {token}"})

    token_a, token_b = issue(login("lehrkraft-a@example.com")), issue(login("lehrkraft-b@example.com"))
    assert call(token_a).status_code == 200 and call(token_b).status_code == 200

    assert _put(root, b, api_tokens_enabled=False).status_code == 200
    r = call(token_b)
    assert r.status_code == 403 and _err(r) == "API_TOKENS_DISABLED"
    assert call(token_a).status_code == 200
    r = login("lehrkraft-b@example.com").post(
        "/api/v1/api-tokens", json={"name": "x", "scopes": ["pages:read"], "expires_in_days": 30}
    )
    assert r.status_code == 403

    # Umgekehrt: instanzweit aus, nur A an.
    assert root.put("/api/v1/admin/settings", json={"api_tokens_enabled": False}).status_code == 204
    assert _put(root, b, api_tokens_enabled=None).status_code == 200
    assert _put(root, a, api_tokens_enabled=True).status_code == 200
    assert call(token_a).status_code == 200
    r = call(token_b)
    assert r.status_code == 403 and _err(r) == "API_TOKENS_DISABLED"


def test_limits_and_policies_per_group(world, db):
    root, a, b = world["root_client"], world["a"], world["b"]
    assert _put(
        root, b,
        api_token_max_days_teacher=7, api_token_max_active_teacher=2,
        admin_2fa_policy="required", admin_2fa_window_minutes=10,
        backup_retention_days=3, expiry_reminders_enabled=True, expiry_reminder_days=21,
        account_expiry_notice_days=30,
    ).status_code == 200
    with group_settings.scope(db, b):
        assert perms.token_limits(db, "teacher") == {"token_max_days": 7, "token_max_active": 2}
        assert mfa.policy(db, "admin") == "required" and mfa.window_minutes(db) == 10
        assert backups.retention_days(db) == 3
        assert reminders.is_enabled(db) and reminders.lead_days(db) == 21
        assert account_expiry.notice_days(db) == 30
    with group_settings.scope(db, a):
        assert mfa.policy(db, "admin") == "off" and backups.retention_days(db) == 7
        assert not reminders.is_enabled(db)
    # Die Regel für Superadmins bleibt eine der Instanz.
    assert _put(root, b, superadmin_2fa_policy="required").status_code == 422


# --- Jobs -----------------------------------------------------------------------


def test_jobs_calculate_per_group(world, db):
    root, b = world["root_client"], world["b"]
    now = datetime.now(timezone.utc)

    # Kontoablauf: beide Konten seit 20 Tagen gesperrt; Instanz 90 Tage, B 14.
    for key in ("teacher_a", "teacher_b"):
        u = db.get(User, world[key].id)
        u.valid_until = (now - timedelta(days=21)).date()
        u.expired_at = now - timedelta(days=20)
        u.is_active = False
    db.commit()
    assert account_expiry.due_purge_ids(db, now) == []
    assert _put(root, b, account_expiry_purge_days=14).status_code == 200
    assert account_expiry.due_purge_ids(db, now) == [world["teacher_b"].id]
    assert account_expiry.purge_at(db, _fresh(db, world["teacher_b"])) < now
    assert account_expiry.purge_at(db, _fresh(db, world["teacher_a"])) > now

    # Eingaben: Stände seit 10 Tagen unverändert; Instanz 90 Tage, B 5.
    def stand(owner: User) -> int:
        page = Page(user_id=owner.id, title="Quiz", uuid=uuid.uuid4())
        db.add(page)
        db.flush()
        share = PageShare(page_id=page.id, user_id=owner.id, name="S",
                          slug=uuid.uuid4().hex[:10], is_public=True, responses_mode="collect")
        db.add(share)
        db.flush()
        row = ShareResponse(share_id=share.id, code=uuid.uuid4().hex[:8], state={},
                            updated_at=now - timedelta(days=10))
        db.add(row)
        db.commit()
        return row.id

    in_a, in_b = stand(world["teacher_a"]), stand(world["teacher_b"])
    assert responses_service.cleanup(db) == {"expired_share_responses": 0}
    assert _put(root, b, responses_retention_days=5).status_code == 200
    assert responses_service.cleanup(db) == {"expired_share_responses": 1}
    db.commit()
    left = set(db.execute(select(ShareResponse.id)).scalars())
    assert in_a in left and in_b not in left
    # Danach liest die Sitzung wieder mit den Werten der Instanz.
    assert settings_repo.get_scalar(db, "responses_retention_days") == 90


# --- Ausschalten, Maske der Instanz ----------------------------------------------


def test_disabled_groups_put_all_overrides_to_rest(world, db):
    root, b = world["root_client"], world["b"]
    assert _put(root, b, responses_enabled=True, transfer_ttl_days=5).status_code == 200
    teacher_b = world["teacher_b"]
    with group_settings.scope_user(db, teacher_b):
        assert responses_service.is_enabled(db) is True

    assert root.post("/api/v1/admin/groups/disable").status_code == 204
    db.expire_all()
    with group_settings.scope_user(db, teacher_b):
        assert responses_service.is_enabled(db) is False
        assert settings_repo.get_scalar(db, "transfer_ttl_days") == 30
    assert group_settings.partitions(db, "transfer_ttl_days") == [(None, [])]
    # Nichts gelöscht: Nach dem Wiedereinschalten gilt alles wieder.
    assert db.execute(select(GroupSetting)).scalars().all()
    assert root.post("/api/v1/admin/groups/enable", json={}).status_code == 201
    db.expire_all()
    with group_settings.scope_user(db, teacher_b):
        assert responses_service.is_enabled(db) is True


def test_instance_mask_shows_instance_values(world, db):
    """Der Superadmin gehört zur Standardgruppe; deren Abweichungen dürfen
    die Maske der Instanz nicht färben."""
    root, a = world["root_client"], world["a"]
    assert _put(root, a, transfer_ttl_days=5, responses_enabled=True,
                api_token_max_days_teacher=7).status_code == 200
    data = root.get("/api/v1/admin/settings").json()["data"]
    assert data["transfer_ttl_days"] == 30 and data["responses_enabled"] is False
    matrix = root.get("/api/v1/permissions/matrix").json()["data"]
    assert matrix["limits"]["teacher"]["token_max_days"] != 7

    # Ändert der Superadmin die Instanz, bleibt die Abweichung der Gruppe stehen.
    assert root.put("/api/v1/admin/settings", json={"transfer_ttl_days": 60}).status_code == 204
    db.expire_all()
    assert settings_repo.get_scalar(db, "transfer_ttl_days") == 60
    with group_settings.scope(db, a):
        assert settings_repo.get_scalar(db, "transfer_ttl_days") == 5
    with group_settings.scope(db, world["b"]):
        assert settings_repo.get_scalar(db, "transfer_ttl_days") == 60


# --- Oberfläche -----------------------------------------------------------------


def test_pages_offer_the_settings_dialog(world):
    root, admin_b = world["root_client"], world["admin_b_client"]
    page = root.get("/admin/gruppen").text
    for mark in ("group-settings", "group-settings-modal", "group-settings-save", "group-settings-badge"):
        assert f'data-hs="{mark}"' in page, mark
    assert 'data-hs="group-settings-hint"' in root.get("/admin/settings").text
    # Der Admin der Gruppe bekommt denselben Dialog, lesend.
    page = admin_b.get("/admin/gruppen").text
    assert 'data-hs="group-settings"' in page and 'data-hs="group-settings-readonly"' in page
    # Ohne Gruppen kein Hinweis auf der Einstellungs-Seite.
    assert root.post("/api/v1/admin/groups/disable").status_code == 204
    assert 'data-hs="group-settings-hint"' not in root.get("/admin/settings").text


# --- Vollständigkeit --------------------------------------------------------------


def test_every_setting_is_classified():
    known = set(settings_repo.DEFAULTS)
    per_group, instance = set(group_settings.SPECS), set(group_settings.INSTANCE_ONLY)
    assert not per_group & instance
    assert per_group <= known, sorted(per_group - known)
    assert instance <= known, sorted(instance - known)
    assert known == per_group | instance, (
        "Neue Einstellung: in group_settings.SPECS (je Gruppe) oder INSTANCE_ONLY eintragen: "
        f"{sorted(known - per_group - instance)}"
    )
    sections = {key for key, _label in group_settings.SECTIONS}
    assert {s.section for s in group_settings.SPECS.values()} == sections


def test_ranges_match_the_instance_mask():
    from app.routers import admin as admin_router

    specs = group_settings.SPECS
    for table in (admin_router.TRANSFER_LIMITS, admin_router.RESPONSES_LIMITS, admin_router.BACKUP_LIMITS):
        for key, (low, high, _label) in table.items():
            assert (specs[key].low, specs[key].high) == (low, high), key
    assert specs["scorm_max_upload_mb"].high == admin_router.SCORM_MAX_UPLOAD_MB
    assert (specs["expiry_reminder_days"].low, specs["expiry_reminder_days"].high) == (
        reminders.LEAD_DAYS_MIN, reminders.LEAD_DAYS_MAX)
    assert (specs["account_expiry_notice_days"].low, specs["account_expiry_notice_days"].high) == (
        account_expiry.NOTICE_DAYS_MIN, account_expiry.NOTICE_DAYS_MAX)
    assert (specs["account_expiry_purge_days"].low, specs["account_expiry_purge_days"].high) == (
        account_expiry.PURGE_DAYS_MIN, account_expiry.PURGE_DAYS_MAX)
    assert specs["account_expiry_note"].max_chars == account_expiry.NOTE_MAX_CHARS
    assert (specs["admin_2fa_window_minutes"].low, specs["admin_2fa_window_minutes"].high) == (
        mfa.WINDOW_MIN, mfa.WINDOW_MAX)
    assert specs["api_token_max_days_teacher"].high == perms.LIMIT_MAX["token_max_days"]
    assert specs["api_token_max_active_admin"].high == perms.LIMIT_MAX["token_max_active"]
    assert group_settings.EXTRA_HOSTS_MAX == admin_router.PRIVACY_EXTRA_HOSTS_MAX
    assert specs["ui_mode_default"].choices == perms.UI_MODES
