"""Gruppen (ADR 0010).

Abgedeckt:

- Schalter aus: kein Filter, keine Gruppen-Endpunkte, leere ``group_id``.
- Einschalten ordnet alle Konten und Einladungen der ersten Gruppe zu.
- Eingrenzung: Der Admin aus A bekommt nichts aus B (Liste leer bzw. 404),
  der Superadmin mit ``group=all`` beides — für Konten, Rechte je Konto,
  Einladungen, Audit-Log, Kennzahlen, Inhalte anderer, Rundmails, Postkorb.
- Einladungen: Admin kann keine fremde Gruppe setzen; Einlösen übernimmt die
  Gruppe; ``new_group_name`` legt an.
- Regeln je Gruppe: gesperrte Rechte, instanzweite Verwaltung nur für
  Superadmins, Speicher-Vorgabe und Höchstzahl der Konten.
- Ausschalten: altes Verhalten, nichts gelöscht, Wiedereinschalten.
- Vollständigkeit: jede Route unter ``/api/v1/admin`` ist als „eingegrenzt“
  oder „bewusst global“ eingetragen.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog, Group, Page, SignupInvite, User
from app.services import crypto
from app.services import groups as groups_service
from app.services import permissions as perms
from app.services import settings as settings_repo

ADMIN_EMAIL = "admin@example.com"
PW = "gruppen-test-pw-12345"


# --- Helfer -------------------------------------------------------------------


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str | None = None, password: str = PW) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        if email is not None:
            r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
            assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


def _user(db, email: str, role: str = "teacher", group_id: int | None = None) -> User:
    u = User(
        email=email,
        first_name=email.split("@")[0].title(),
        last_name="Test",
        password_hash=crypto.hash_password(PW),
        role=role,
        is_active=True,
        group_id=group_id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _page(db, owner: User) -> Page:
    p = Page(user_id=owner.id, title=f"Seite von {owner.first_name}", uuid=uuid.uuid4())
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _err(r) -> str:
    return r.json()["error"]["code"]


def _ids(r) -> set[int]:
    assert r.status_code == 200, r.text
    return {u["id"] for u in r.json()["data"]}


@pytest.fixture
def world(client, completed_setup, db, login):
    """Zwei Gruppen mit je einem Admin und einer Lehrkraft.

    ``client`` ist der Superadmin (Gruppe A, zugleich Standardgruppe).
    """
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    a = r.json()["data"]["id"]
    r = client.post("/api/v1/admin/groups", json={"name": "Schule B"})
    assert r.status_code == 201, r.text
    b = r.json()["data"]["id"]
    users = {
        "admin_a": _user(db, "admin-a@example.com", "admin", a),
        "teacher_a": _user(db, "lehrkraft-a@example.com", "teacher", a),
        "admin_b": _user(db, "admin-b@example.com", "admin", b),
        "teacher_b": _user(db, "lehrkraft-b@example.com", "teacher", b),
    }
    root = db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()
    return {
        "a": a,
        "b": b,
        "root": root,
        "root_client": client,
        **users,
        "admin_a_client": login("admin-a@example.com"),
        "admin_b_client": login("admin-b@example.com"),
    }


# --- Schalter aus -------------------------------------------------------------


def test_disabled_by_default_changes_nothing(client, completed_setup, db):
    teacher = _user(db, "t@example.com")
    r = client.get("/api/v1/admin/groups")
    assert r.status_code == 200, r.text
    assert r.json()["data"] == {
        "enabled": False, "can_manage": False, "own_group_id": None, "groups": [],
        "previous_default_name": None,
    }
    r = client.post("/api/v1/admin/groups", json={"name": "Egal"})
    assert r.status_code == 404 and _err(r) == "FEATURE_DISABLED"
    # Kein Filter, auch nicht mit Angabe; group_id bleibt leer.
    for query in ("", "?group=all", "?group=17"):
        r = client.get("/api/v1/admin/users" + query)
        assert teacher.id in _ids(r)
    assert all(u["group_id"] is None for u in r.json()["data"])
    r = client.post(
        "/api/v1/admin/users",
        json={"first_name": "N", "last_name": "N", "email": "n@example.com",
              "mode": "initial", "initial_password": PW},
    )
    assert r.status_code == 201, r.text
    assert r.json()["data"]["user"]["group_id"] is None
    assert db.execute(select(AuditLog.id).where(AuditLog.group_id.is_not(None))).first() is None
    assert client.get("/api/v1/me").json()["data"]["group_name"] is None


def test_moving_needs_enabled_groups(client, completed_setup, db):
    teacher = _user(db, "t@example.com")
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"group_id": 5})
    assert r.status_code == 404 and _err(r) == "FEATURE_DISABLED"


# --- Einschalten --------------------------------------------------------------


def test_enable_assigns_all_accounts_and_invites(client, completed_setup, db):
    teacher = _user(db, "t@example.com")
    r = client.post(
        "/api/v1/admin/signup-invites",
        json={"kind": "batch", "label": "Alt", "count": 2, "storage_mb": 10},
    )
    assert r.status_code == 201, r.text
    invite_id = r.json()["data"]["id"]
    assert r.json()["data"]["group_id"] is None

    r = client.post("/api/v1/admin/groups/enable", json={"name": "  Allgemeine   Gruppe "})
    assert r.status_code == 201, r.text
    group = r.json()["data"]
    assert group["name"] == "Allgemeine Gruppe" and group["slug"] == "allgemeine-gruppe"
    assert group["is_default"] is True and group["user_count"] == 2

    db.expire_all()
    assert groups_service.enabled(db) and groups_service.default_id(db) == group["id"]
    assert {u.group_id for u in db.execute(select(User)).scalars()} == {group["id"]}
    assert db.get(SignupInvite, invite_id).group_id == group["id"]
    assert db.get(User, teacher.id).group_id == group["id"]
    entry = db.execute(select(AuditLog).where(AuditLog.action == "groups.enabled")).scalar_one()
    assert entry.target_id == group["id"]
    # Ein zweites Mal geht nicht.
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Nochmal"})
    assert r.status_code == 409 and _err(r) == "GROUPS_ALREADY_ENABLED"
    me = client.get("/api/v1/me").json()["data"]
    assert me["group_id"] == group["id"] and me["group_name"] == "Allgemeine Gruppe"


def test_enable_is_superadmin_only(client, completed_setup, db, login):
    _user(db, "a@example.com", "admin")
    admin = login("a@example.com")
    r = admin.post("/api/v1/admin/groups/enable", json={"name": "Meins"})
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    assert not groups_service.enabled(db)


# --- Gruppen verwalten --------------------------------------------------------


def test_group_crud_and_limits(world, db):
    root, admin_a = world["root_client"], world["admin_a_client"]
    r = root.get("/api/v1/admin/groups")
    data = r.json()["data"]
    assert data["enabled"] and data["can_manage"] and data["own_group_id"] == world["a"]
    assert [g["name"] for g in data["groups"]] == ["Schule A", "Schule B"]
    assert {g["id"]: g["user_count"] for g in data["groups"]} == {world["a"]: 3, world["b"]: 2}

    # Admins sehen nur ihre Gruppe und verwalten nichts.
    data = admin_a.get("/api/v1/admin/groups").json()["data"]
    assert not data["can_manage"] and [g["id"] for g in data["groups"]] == [world["a"]]
    r = admin_a.post("/api/v1/admin/groups", json={"name": "Schule C"})
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    r = admin_a.patch(f"/api/v1/admin/groups/{world['a']}", json={"name": "Umbenannt"})
    assert r.status_code == 403

    # Namen ohne Groß-/Kleinschreibung eindeutig, Kürzel eindeutig und geprüft.
    r = root.post("/api/v1/admin/groups", json={"name": "schule a"})
    assert r.status_code == 409 and _err(r) == "GROUP_NAME_TAKEN"
    r = root.post("/api/v1/admin/groups", json={"name": "Kurs", "slug": "schule-b"})
    assert r.status_code == 409 and _err(r) == "GROUP_SLUG_TAKEN"
    r = root.post("/api/v1/admin/groups", json={"name": "Kurs", "slug": "Nicht Gut!"})
    assert r.status_code == 422
    r = root.post("/api/v1/admin/groups", json={"name": "Fortbildung KI — März"})
    assert r.status_code == 201, r.text
    c = r.json()["data"]
    assert c["slug"] == "fortbildung-ki-maerz"

    r = root.patch(f"/api/v1/admin/groups/{c['id']}", json={"name": "Fortbildung KI", "slug": "fobi-ki"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["name"] == "Fortbildung KI" and r.json()["data"]["slug"] == "fobi-ki"

    # Löschen: nur leer, nie die Standardgruppe.
    r = root.delete(f"/api/v1/admin/groups/{world['b']}")
    assert r.status_code == 409 and _err(r) == "GROUP_NOT_EMPTY"
    r = root.delete(f"/api/v1/admin/groups/{world['a']}")
    assert r.status_code == 409 and _err(r) == "GROUP_IS_DEFAULT"
    r = root.delete(f"/api/v1/admin/groups/{c['id']}")
    assert r.status_code == 204, r.text
    assert db.get(Group, c["id"]) is None
    actions = set(db.execute(select(AuditLog.action).where(AuditLog.target_type == "group")).scalars())
    assert {"groups.enabled", "group.created", "group.updated", "group.deleted"} <= actions


def test_slugify():
    assert groups_service.slugify("Gymnasium Überlingen") == "gymnasium-ueberlingen"
    assert groups_service.slugify("  5a  ") == "5a-gruppe"
    assert groups_service.slugify("!!!") == "gruppe"
    assert len(groups_service.slugify("x" * 90)) == groups_service.SLUG_MAX


# --- Konten -------------------------------------------------------------------


def test_admin_sees_only_own_group(world):
    admin_a, root = world["admin_a_client"], world["root_client"]
    ids_a = {world["root"].id, world["admin_a"].id, world["teacher_a"].id}
    ids_b = {world["admin_b"].id, world["teacher_b"].id}

    assert _ids(admin_a.get("/api/v1/admin/users")) == ids_a
    assert _ids(admin_a.get(f"/api/v1/admin/users?group={world['a']}")) == ids_a
    for query in ("?group=all", f"?group={world['b']}"):
        r = admin_a.get("/api/v1/admin/users" + query)
        assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN", query
    r = admin_a.get("/api/v1/admin/users?group=quatsch")
    assert r.status_code == 422

    # Superadmin: ohne Angabe die eigene Gruppe, auf Wunsch alle oder eine.
    assert _ids(root.get("/api/v1/admin/users")) == ids_a
    assert _ids(root.get("/api/v1/admin/users?group=all")) == ids_a | ids_b
    r = root.get(f"/api/v1/admin/users?group={world['b']}")
    assert _ids(r) == ids_b
    assert {u["group_name"] for u in r.json()["data"]} == {"Schule B"}
    assert root.get("/api/v1/admin/users?group=99999").status_code == 404


def test_foreign_account_is_404_for_every_user_route(world, db):
    admin_a = world["admin_a_client"]
    uid = world["teacher_b"].id
    calls = [
        ("put", f"/api/v1/admin/users/{uid}", {"first_name": "Gekapert"}),
        ("delete", f"/api/v1/admin/users/{uid}", None),
        ("delete", f"/api/v1/admin/users/{uid}/2fa", None),
        ("delete", f"/api/v1/admin/users/{uid}/iserv", None),
        ("post", f"/api/v1/admin/users/{uid}/reset", None),
        ("post", f"/api/v1/admin/users/{uid}/invite/resend", None),
        ("post", f"/api/v1/admin/users/{uid}/restore", None),
        ("get", f"/api/v1/admin/users/{uid}/purge-preview", None),
        ("post", f"/api/v1/admin/users/{uid}/purge", {"confirm": "x"}),
        ("get", f"/api/v1/admin/users/{uid}/audit", None),
        ("get", f"/api/v1/admin/users/{uid}/permissions", None),
        ("put", f"/api/v1/admin/users/{uid}/permissions",
         {"key": "feature.github", "granted": False}),
    ]
    for method, url, body in calls:
        kwargs = {"json": body} if body is not None else {}
        r = getattr(admin_a, method)(url, **kwargs)
        assert r.status_code == 404, (method, url, r.status_code, r.text)
        assert _err(r) == "USER_NOT_FOUND", (method, url)
    db.expire_all()
    target = db.get(User, uid)
    assert target.first_name != "Gekapert" and target.deleted_at is None and target.is_active
    # Im eigenen Bereich geht dasselbe.
    r = admin_a.put(f"/api/v1/admin/users/{world['teacher_a'].id}", json={"first_name": "Neu"})
    assert r.status_code == 200, r.text
    # Der Superadmin erreicht das fremde Konto.
    r = world["root_client"].put(f"/api/v1/admin/users/{uid}", json={"first_name": "Bea"})
    assert r.status_code == 200, r.text


def test_new_accounts_get_the_group_of_the_admin(world):
    admin_a, root = world["admin_a_client"], world["root_client"]

    def create(c, email, **extra):
        return c.post(
            "/api/v1/admin/users",
            json={"first_name": "Neu", "last_name": "Konto", "email": email,
                  "mode": "initial", "initial_password": PW, **extra},
        )

    r = create(admin_a, "n1@example.com")
    assert r.status_code == 201, r.text
    assert r.json()["data"]["user"]["group_id"] == world["a"]
    r = create(admin_a, "n2@example.com", group_id=world["a"])
    assert r.status_code == 201, r.text
    r = create(admin_a, "n3@example.com", group_id=world["b"])
    assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN"

    r = create(root, "n4@example.com")
    assert r.json()["data"]["user"]["group_id"] == world["a"]
    r = create(root, "n5@example.com", group_id=world["b"])
    assert r.status_code == 201, r.text
    assert r.json()["data"]["user"]["group_id"] == world["b"]
    assert create(root, "n6@example.com", group_id=99999).status_code == 404


def test_only_superadmin_moves_accounts(world, db):
    admin_a, root = world["admin_a_client"], world["root_client"]
    uid = world["teacher_a"].id
    r = admin_a.put(f"/api/v1/admin/users/{uid}", json={"group_id": world["b"]})
    assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN"
    # Dieselbe Gruppe mitzuschicken ist keine Änderung.
    r = admin_a.put(f"/api/v1/admin/users/{uid}", json={"group_id": world["a"]})
    assert r.status_code == 200, r.text

    r = root.put(f"/api/v1/admin/users/{uid}", json={"group_id": world["b"]})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["group_id"] == world["b"]
    assert r.json()["data"]["group_name"] == "Schule B"
    entry = db.execute(select(AuditLog).where(AuditLog.action == "user.group_changed")).scalar_one()
    assert entry.payload["old"] == world["a"] and entry.payload["new"] == world["b"]
    assert entry.payload["new_name"] == "Schule B"
    # Danach ist das Konto für Admin A weg und für Admin B da.
    assert uid not in _ids(admin_a.get("/api/v1/admin/users"))
    assert uid in _ids(world["admin_b_client"].get("/api/v1/admin/users"))
    assert root.put(f"/api/v1/admin/users/{uid}", json={"group_id": 99999}).status_code == 404


# --- Einladungscodes ----------------------------------------------------------


def test_only_superadmin_appoints_group_admins(world, db, login):
    """Admins ernennt nur ein Superadmin; der neue Admin gilt nur in seiner Gruppe
    (kehrt die Regel aus 0.17.0 um)."""
    admin_a, root = world["admin_a_client"], world["root_client"]
    uid, foreign = world["teacher_a"].id, world["teacher_b"].id

    r = admin_a.put(f"/api/v1/admin/users/{uid}", json={"role": "admin"})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    assert "Superadmin" in r.json()["error"]["message"]
    # Fremde Gruppe: nicht sichtbar.
    assert admin_a.put(f"/api/v1/admin/users/{foreign}", json={"role": "admin"}).status_code == 404
    assert admin_a.put(f"/api/v1/admin/users/{uid}", json={"role": "superadmin"}).status_code == 403
    db.expire_all()
    assert db.get(User, uid).role == "teacher" and db.get(User, foreign).role == "teacher"

    # Der Superadmin ernennt; der neue Admin verwaltet genau die eigene Gruppe.
    r = root.put(f"/api/v1/admin/users/{uid}", json={"role": "admin"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["role"] == "admin" and r.json()["data"]["group_id"] == world["a"]
    second = login("lehrkraft-a@example.com")
    own = {world["root"].id, world["admin_a"].id, uid}
    assert _ids(second.get("/api/v1/admin/users")) == own
    r = second.get("/api/v1/admin/users?group=all")
    assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN"
    assert second.get(f"/api/v1/admin/users/{foreign}/permissions").status_code == 404
    # Die Höchstzahl der Gruppe setzt nur der Superadmin.
    assert _rules(second, world["a"], max_users=5).status_code == 403
    assert _rules(world["root_client"], world["a"], max_users=5).status_code == 200

    # Admins verwalten einander nicht und stufen einander nicht zurück.
    other = world["admin_a"].id
    r = second.put(f"/api/v1/admin/users/{other}", json={"role": "teacher"})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    assert second.put(f"/api/v1/admin/users/{other}", json={"first_name": "X"}).status_code == 403
    assert second.delete(f"/api/v1/admin/users/{other}").status_code == 403
    assert second.post(f"/api/v1/admin/users/{other}/reset").status_code == 403
    db.expire_all()
    assert db.get(User, other).role == "admin" and db.get(User, other).deleted_at is None
    # Der Superadmin stuft zurück.
    assert root.put(f"/api/v1/admin/users/{other}", json={"role": "teacher"}).status_code == 200


def _invite(c, **extra):
    return c.post(
        "/api/v1/admin/signup-invites",
        json={"kind": "batch", "label": "Kurs", "count": 2, "storage_mb": 10, **extra},
    )


def test_invites_carry_the_group(world, db, login):
    settings_repo.set_value(db, "signup_codes_enabled", True)
    db.commit()
    admin_a, admin_b, root = world["admin_a_client"], world["admin_b_client"], world["root_client"]

    r = _invite(admin_a)
    assert r.status_code == 201, r.text
    own = r.json()["data"]
    assert own["group_id"] == world["a"] and own["group_name"] == "Schule A"
    r = _invite(admin_a, group_id=world["b"])
    assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN"
    r = _invite(admin_a, new_group_name="Heimlich")
    assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN"
    assert db.execute(select(Group.id).where(Group.name == "Heimlich")).first() is None

    # Superadmin: vorhandene Gruppe wählen oder im selben Zug eine neue anlegen.
    r = _invite(root, group_id=world["b"])
    assert r.status_code == 201, r.text
    foreign = r.json()["data"]
    assert foreign["group_id"] == world["b"]
    r = _invite(root, new_group_name="Fortbildung Mai")
    assert r.status_code == 201, r.text
    fresh = r.json()["data"]
    assert fresh["group_name"] == "Fortbildung Mai"
    assert db.get(Group, fresh["group_id"]).slug == "fortbildung-mai"
    r = _invite(root, group_id=world["b"], new_group_name="Beides")
    assert r.status_code == 422

    # Einlösen übernimmt die Gruppe; das Formular nennt sie.
    code = fresh["codes"][0]["url"].rsplit("/", 1)[-1]
    guest = login()
    page = guest.get(f"/auth/join/{code}")
    assert page.status_code == 200 and "Fortbildung Mai" in page.text
    r = guest.post(
        f"/auth/join/{code}",
        data={"first_name": "Gast", "last_name": "Eins", "accept_terms": "1"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    db.expire_all()
    guest_user = db.execute(select(User).where(User.first_name == "Gast")).scalar_one()
    assert guest_user.group_id == fresh["group_id"]

    # Sicht: Admin A sieht nur die eigene Einladung.
    assert {i["id"] for i in admin_a.get("/api/v1/admin/signup-invites").json()["data"]} == {own["id"]}
    assert admin_a.get("/api/v1/admin/signup-invites?group=all").status_code == 403
    assert {i["id"] for i in admin_b.get("/api/v1/admin/signup-invites").json()["data"]} == {foreign["id"]}
    all_ids = {i["id"] for i in root.get("/api/v1/admin/signup-invites?group=all").json()["data"]}
    assert all_ids == {own["id"], foreign["id"], fresh["id"]}

    code_id = foreign["codes"][0]["id"]
    for method, url in (
        ("get", f"/api/v1/admin/signup-invites/{foreign['id']}"),
        ("post", f"/api/v1/admin/signup-invites/{foreign['id']}/revoke"),
        ("post", f"/api/v1/admin/signup-codes/{code_id}/revoke"),
        ("get", f"/api/v1/admin/signup-codes/{code_id}/qr.png"),
        ("get", f"/admin/einladungen/{foreign['id']}/druck"),
    ):
        r = getattr(admin_a, method)(url)
        assert r.status_code == 404, (method, url, r.status_code)
    db.expire_all()
    assert db.get(SignupInvite, foreign["id"]).revoked_at is None
    assert admin_b.get(f"/api/v1/admin/signup-invites/{foreign['id']}").status_code == 200


def test_old_invite_without_group_lands_in_default_group(world, db, login):
    """Einladungen ohne Gruppe (Zuordnung von Hand entfernt) → Standardgruppe."""
    settings_repo.set_value(db, "signup_codes_enabled", True)
    r = _invite(world["root_client"])
    invite = db.get(SignupInvite, r.json()["data"]["id"])
    invite.group_id = None
    db.commit()
    code = r.json()["data"]["codes"][0]["url"].rsplit("/", 1)[-1]
    r = login().post(
        f"/auth/join/{code}",
        data={"first_name": "Spät", "last_name": "Dran", "accept_terms": "1"},
        follow_redirects=False,
    )
    assert r.status_code == 303, r.text
    db.expire_all()
    user = db.execute(select(User).where(User.first_name == "Spät")).scalar_one()
    assert user.group_id == world["a"]


# --- Postkorb -----------------------------------------------------------------


def test_postbox_stays_inside_the_group(world, db, login):
    teacher_a = login("lehrkraft-a@example.com")
    names = {p["id"] for p in teacher_a.get("/api/v1/users/directory").json()["data"]}
    assert names == {world["root"].id, world["admin_a"].id}

    page = _page(db, world["teacher_a"])
    r = teacher_a.post(
        "/api/v1/transfers",
        json={"page_ids": [page.id], "folder_ids": [], "recipient_ids": [world["teacher_b"].id]},
    )
    assert r.status_code == 422 and _err(r) == "RECIPIENT_INVALID", r.text
    r = teacher_a.post(
        "/api/v1/transfers",
        json={"page_ids": [page.id], "folder_ids": [], "recipient_ids": [world["admin_a"].id]},
    )
    # In der eigenen Gruppe besteht die Empfängerprüfung. Die Testseite hat
    # keine Dateien, deshalb endet der Versand erst beim Paketbau.
    assert r.status_code == 409 and _err(r) == "PAGE_FILES_MISSING", r.text

    # Auch der Superadmin sendet nur in seine Gruppe.
    root_names = {p["id"] for p in world["root_client"].get("/api/v1/users/directory").json()["data"]}
    assert root_names == {world["admin_a"].id, world["teacher_a"].id}


# --- Audit-Log, Kennzahlen, Rundmail --------------------------------------------


def test_audit_log_is_scoped(world, db):
    admin_a, admin_b, root = world["admin_a_client"], world["admin_b_client"], world["root_client"]
    admin_a.put(f"/api/v1/admin/users/{world['teacher_a'].id}", json={"first_name": "Anders"})
    # Ein Superadmin aus Gruppe A handelt an einem Konto aus B: gehört zu B.
    root.put(f"/api/v1/admin/users/{world['teacher_b'].id}", json={"first_name": "Bea"})

    rows_a = admin_a.get("/api/v1/admin/audit-log?limit=500").json()["data"]
    assert rows_a and {e["group_id"] for e in rows_a} == {world["a"]}
    assert world["teacher_b"].id not in {e["target_id"] for e in rows_a if e["target_type"] == "user"}
    rows_b = admin_b.get("/api/v1/admin/audit-log?limit=500").json()["data"]
    assert {e["group_id"] for e in rows_b} == {world["b"]}
    assert any(e["target_id"] == world["teacher_b"].id for e in rows_b)
    assert admin_a.get("/api/v1/admin/audit-log?group=all").status_code == 403

    # Was der Superadmin an der Instanz tut, bleibt ohne Gruppe.
    everything = root.get("/api/v1/admin/audit-log?group=all&limit=500").json()["data"]
    assert {e["group_id"] for e in everything} >= {None, world["a"], world["b"]}
    created = [e for e in everything if e["action"] == "group.created"]
    assert created and all(e["group_id"] is None for e in created)
    assert "group.created" not in {e["action"] for e in rows_a}


def test_stats_and_broadcast_are_scoped(world, db):
    admin_a, root = world["admin_a_client"], world["root_client"]
    _page(db, world["teacher_a"])
    _page(db, world["teacher_b"])
    _page(db, world["teacher_b"])

    stats = admin_a.get("/api/v1/admin/stats").json()["data"]
    assert stats["user_count"] == 3 and stats["page_count"] == 1
    assert admin_a.get("/api/v1/admin/stats?group=all").status_code == 403
    stats = root.get("/api/v1/admin/stats?group=all").json()["data"]
    assert stats["user_count"] == 5 and stats["page_count"] == 3
    stats = root.get(f"/api/v1/admin/stats?group={world['b']}").json()["data"]
    assert stats["user_count"] == 2 and stats["page_count"] == 2

    body = {"subject": "Neu im Mai", "body": "Eine Zeile"}
    r = admin_a.post("/api/v1/admin/maintenance/changelog/preview", json=body)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["recipient_count"] == 3
    r = admin_a.post("/api/v1/admin/maintenance/changelog/preview", json={**body, "group": "all"})
    assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN"
    r = root.post("/api/v1/admin/maintenance/changelog/preview", json={**body, "group": "all"})
    assert r.json()["data"]["recipient_count"] == 5
    r = root.post(
        "/api/v1/admin/maintenance/changelog/preview", json={**body, "group": str(world["b"])}
    )
    assert r.json()["data"]["recipient_count"] == 2

    # Vorlagen: dieselbe Eingrenzung.
    tpl = "/api/v1/admin/maintenance/changelog/templates"
    assert admin_a.get(tpl).status_code == 200
    r = admin_a.get(f"{tpl}?group={world['b']}")
    assert r.status_code == 403 and _err(r) == "GROUP_FORBIDDEN"
    assert root.get(f"{tpl}?group=all").status_code == 200


# --- Inhalte anderer ------------------------------------------------------------


def test_content_of_others_stays_inside_the_group(world, db):
    perms.set_override(
        db, target=world["admin_a"], key="admin.content_others", granted=True, actor_user_id=None
    )
    db.commit()
    admin_a, root = world["admin_a_client"], world["root_client"]
    own = _page(db, world["teacher_a"])
    foreign = _page(db, world["teacher_b"])

    assert admin_a.get(f"/api/v1/pages/{own.id}").status_code == 200
    assert admin_a.get(f"/api/v1/pages/{foreign.id}").status_code == 404
    r = admin_a.get("/api/v1/admin/pages")
    assert r.status_code == 200, r.text
    assert {p["id"] for p in r.json()["data"]} == {own.id}
    assert admin_a.get("/api/v1/admin/pages?group=all").status_code == 403

    assert root.get(f"/api/v1/pages/{foreign.id}").status_code == 200
    listed = {p["id"] for p in root.get("/api/v1/admin/pages?group=all").json()["data"]}
    assert listed == {own.id, foreign.id}


def test_same_group_fails_closed_without_owner(world, db):
    assert groups_service.same_group(db, world["root"], None) is True  # sieht alle
    assert groups_service.same_group(db, world["admin_a"], None) is False
    assert groups_service.same_group(db, world["admin_a"], world["teacher_a"].id) is True
    assert groups_service.same_group(db, world["admin_a"], world["teacher_b"].id) is False


# --- Regeln je Gruppe -------------------------------------------------


def _rules(c, gid, **body):
    return c.put(f"/api/v1/admin/groups/{gid}/rules", json=body)


def test_group_rules_deny_rights_for_the_whole_group(world, db, login):
    root, admin_a, admin_b = world["root_client"], world["admin_a_client"], world["admin_b_client"]
    b = world["b"]

    data = root.get(f"/api/v1/admin/groups/{b}/rules").json()["data"]
    keys = {i["key"] for i in data["items"]}
    assert {"feature.github", "tokens.create", "admin.signup_codes", "pages:write"} <= keys
    # Grundfunktionen, System-Rechte und die instanzweite Verwaltung stehen nicht zur Wahl.
    assert not keys & {"feature.pages", "system.settings", "admin.settings", "admin.permissions"}
    assert data["denied"] == [] and all(i["allowed"] for i in data["items"])

    r = _rules(root, b, denied=["feature.github", "admin.signup_codes"])
    assert r.status_code == 200, r.text
    assert r.json()["data"]["denied"] == ["admin.signup_codes", "feature.github"]

    db.expire_all()
    teacher_b, admin_b_user = db.get(User, world["teacher_b"].id), db.get(User, world["admin_b"].id)
    assert "feature.github" not in perms.effective(db, teacher_b)
    assert "feature.github" not in perms.effective(db, admin_b_user)
    assert "admin.signup_codes" not in perms.effective(db, admin_b_user)
    assert "feature.shares" in perms.effective(db, teacher_b)
    # Gruppe A und Superadmins bleiben unberührt.
    assert "feature.github" in perms.effective(db, db.get(User, world["teacher_a"].id))
    assert "feature.github" in perms.effective(db, db.get(User, world["root"].id))

    # Der Admin der Gruppe kommt nicht mehr an Einladungscodes …
    r = _invite(admin_b)
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    assert _invite(admin_a).status_code == 201
    # … und kann das gesperrte Recht auch keinem einzelnen Konto geben.
    uid = world["teacher_b"].id
    items = {i["key"]: i for i in admin_b.get(f"/api/v1/admin/users/{uid}/permissions").json()["data"]["items"]}
    assert items["feature.github"]["group_denied"] and not items["feature.github"]["effective"]
    assert not items["feature.shares"]["group_denied"]
    r = admin_b.put(f"/api/v1/admin/users/{uid}/permissions",
                    json={"key": "feature.github", "granted": True})
    assert r.status_code == 409 and _err(r) == "PERMISSION_GROUP_DENIED"
    # Eine alte Abweichung „an“ wirkt nicht gegen die Sperre.
    perms.set_override(db, target=teacher_b, key="feature.github", granted=True, actor_user_id=None)
    db.commit()
    assert "feature.github" not in perms.effective(db, teacher_b)

    # Regeln sieht und ändert nur der Superadmin.
    assert admin_b.get(f"/api/v1/admin/groups/{b}/rules").status_code == 403
    assert _rules(admin_b, b, denied=[]).status_code == 403
    for key in ("feature.pages", "system.settings", "admin.settings", "gibt.es.nicht"):
        r = _rules(root, b, denied=[key])
        assert r.status_code == 422 and _err(r) == "PERMISSION_NOT_DENIABLE", key

    # Aufheben gibt die Rechte zurück; andere Felder bleiben, wenn sie fehlen.
    r = _rules(root, b, denied=[])
    assert r.status_code == 200 and r.json()["data"]["denied"] == []
    db.expire_all()
    assert "admin.signup_codes" in perms.effective(db, db.get(User, world["admin_b"].id))
    entries = db.execute(
        select(AuditLog).where(AuditLog.action == "group.rules_changed").order_by(AuditLog.id)
    ).scalars().all()
    assert entries[0].payload["denied"]["added"] == ["admin.signup_codes", "feature.github"]
    assert entries[-1].payload["denied"]["removed"] == ["admin.signup_codes", "feature.github"]
    listed = {g["id"]: g for g in root.get("/api/v1/admin/groups").json()["data"]["groups"]}
    assert listed[b]["denied_count"] == 0


def test_instance_wide_admin_is_superadmin_only_with_groups(client, completed_setup, db, login):
    """Matrix, Instanz-Einstellungen, Nutzungsbedingungen, Banner (R2)."""
    _user(db, "a@example.com", "admin")
    admin = login("a@example.com")
    terms = client.get("/api/v1/admin/legal/terms").json()["data"]
    terms_body = {"text": terms["text"], "interval_days": terms["interval_days"]}
    matrix_body = {"role": "teacher", "key": "feature.github", "granted": False}

    # Ohne Gruppen wie bisher: der Admin darf das alles.
    assert admin.put("/api/v1/permissions/matrix", json=matrix_body).status_code == 200
    assert admin.put("/api/v1/admin/settings", json={"app_name": "Vorher"}).status_code == 204
    assert admin.put("/api/v1/admin/legal/terms", json=terms_body).status_code == 204
    assert admin.put("/api/v1/admin/maintenance/banner", json={"text": ""}).status_code == 204
    assert admin.get("/admin/nutzungsbedingungen").status_code == 200

    client.post("/api/v1/admin/groups/enable", json={"name": "Alle"})
    me = db.execute(select(User).where(User.email == "a@example.com")).scalar_one()
    eff = perms.effective(db, me)
    assert not eff & perms.INSTANCE_WIDE_KEYS
    assert {"admin.users", "admin.signup_codes", "admin.communication"} <= eff

    r = admin.put("/api/v1/permissions/matrix", json={**matrix_body, "granted": True})
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    r = admin.put("/api/v1/admin/settings", json={"app_name": "Gekapert"})
    assert r.status_code == 403
    r = admin.put("/api/v1/admin/legal/terms", json=terms_body)
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    r = admin.put("/api/v1/admin/maintenance/banner", json={"text": ""})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    assert admin.get("/admin/nutzungsbedingungen").status_code == 403
    assert admin.get("/admin/settings").status_code == 403
    assert admin.get("/admin/permissions").status_code == 403
    page = admin.get("/admin/mitteilungen")
    assert page.status_code == 200 and "In-App-Banner" not in page.text
    # Die alte Adresse führt den Gruppen-Admin dorthin (ohne Updates-Rechte).
    r = admin.get("/admin/wartung", follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == "/admin/mitteilungen"
    assert "/admin/nutzungsbedingungen" not in admin.get("/admin/users").text
    assert settings_repo.get_scalar(db, "app_name") == "Vorher"

    # Der Superadmin darf weiter alles; die Rundmail an die eigene Gruppe bleibt dem Admin.
    assert client.put("/api/v1/permissions/matrix", json={**matrix_body, "granted": True}).status_code == 200
    assert client.put("/api/v1/admin/settings", json={"app_name": "Nachher"}).status_code == 204
    assert client.put("/api/v1/admin/maintenance/banner", json={"text": ""}).status_code == 204
    assert "In-App-Banner" in client.get("/admin/mitteilungen").text
    r = admin.post("/api/v1/admin/maintenance/changelog/preview",
                   json={"subject": "Neu im Mai", "body": "Eine Zeile"})
    assert r.status_code == 200, r.text


def test_group_storage_default_and_account_limit(world, db, login):
    settings_repo.set_value(db, "signup_codes_enabled", True)
    db.commit()
    root, admin_b = world["root_client"], world["admin_b_client"]
    a, b = world["a"], world["b"]
    own_value = db.get(User, world["teacher_b"].id)
    own_value.storage_mb = 77
    db.commit()
    instance_default = root.get(f"/api/v1/admin/groups/{b}/rules").json()["data"]["instance_default_storage_mb"]

    r = _rules(root, b, default_storage_mb=42, max_users=3)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["default_storage_mb"] == 42 and r.json()["data"]["user_count"] == 2

    users = {u["id"]: u for u in admin_b.get("/api/v1/admin/users").json()["data"]}
    assert users[world["admin_b"].id]["storage_effective_mb"] == 42
    assert users[world["admin_b"].id]["storage_default_mb"] == 42
    assert users[world["teacher_b"].id]["storage_effective_mb"] == 77  # eigener Wert bleibt
    users_a = {u["id"]: u for u in root.get(f"/api/v1/admin/users?group={a}").json()["data"]}
    assert users_a[world["teacher_a"].id]["storage_effective_mb"] == instance_default

    # Höchstzahl: das dritte Konto geht noch, das vierte nicht — egal auf welchem Weg.
    def create(email):
        return admin_b.post(
            "/api/v1/admin/users",
            json={"first_name": "Neu", "last_name": "Konto", "email": email,
                  "mode": "initial", "initial_password": PW},
        )

    invite = _invite(admin_b).json()["data"]
    code = invite["codes"][0]["url"].rsplit("/", 1)[-1]
    assert create("b3@example.com").status_code == 201
    r = create("b4@example.com")
    assert r.status_code == 409 and _err(r) == "GROUP_FULL"
    r = login().post(
        f"/auth/join/{code}",
        data={"first_name": "Zu", "last_name": "Viel", "accept_terms": "1"},
        follow_redirects=False,
    )
    assert r.status_code == 410 and "Höchstzahl" in r.text
    detail = admin_b.get(f"/api/v1/admin/signup-invites/{invite['id']}").json()["data"]
    assert detail["used"] == 0  # der Code zählt nicht als verbraucht
    r = root.put(f"/api/v1/admin/users/{world['teacher_a'].id}", json={"group_id": b})
    assert r.status_code == 409 and _err(r) == "GROUP_FULL"

    # Grenzen prüfen und wieder entfernen.
    assert _rules(root, b, max_users=0).status_code == 422
    assert _rules(root, b, default_storage_mb=20000).status_code == 422
    r = _rules(root, b, max_users=None, default_storage_mb=None)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["max_users"] is None and r.json()["data"]["default_storage_mb"] is None
    assert create("b4@example.com").status_code == 201
    users = {u["id"]: u for u in admin_b.get("/api/v1/admin/users").json()["data"]}
    assert users[world["admin_b"].id]["storage_effective_mb"] == instance_default


# --- Ausschalten ------------------------------------------------------


def test_disable_restores_old_behaviour_and_keeps_everything(world, db, login):
    root, admin_a, admin_b = world["root_client"], world["admin_a_client"], world["admin_b_client"]
    a, b = world["a"], world["b"]
    assert _rules(root, b, denied=["feature.github"], default_storage_mb=42, max_users=2).status_code == 200
    everyone = {world[k].id for k in ("root", "admin_a", "teacher_a", "admin_b", "teacher_b")}

    # Nur der Superadmin, nur einmal.
    r = admin_a.post("/api/v1/admin/groups/disable")
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"
    assert root.post("/api/v1/admin/groups/disable").status_code == 204
    r = root.post("/api/v1/admin/groups/disable")
    assert r.status_code == 409 and _err(r) == "GROUPS_NOT_ENABLED"
    db.expire_all()
    assert not groups_service.enabled(db) and groups_service.default_id(db) is None

    # Wie ohne Gruppen: kein Filter, keine Sperren, keine Regeln, alte Admin-Rechte.
    assert _ids(admin_a.get("/api/v1/admin/users")) == everyone
    assert _ids(admin_a.get("/api/v1/admin/users?group=all")) == everyone
    teacher_b = db.get(User, world["teacher_b"].id)
    assert "feature.github" in perms.effective(db, teacher_b)
    assert perms.INSTANCE_WIDE_KEYS <= perms.effective(db, db.get(User, world["admin_a"].id))
    users = {u["id"]: u for u in admin_b.get("/api/v1/admin/users").json()["data"]}
    assert users[world["admin_b"].id]["storage_effective_mb"] != 42
    names = {p["id"] for p in login("lehrkraft-a@example.com").get("/api/v1/users/directory").json()["data"]}
    assert world["teacher_b"].id in names
    r = admin_b.post(
        "/api/v1/admin/users",
        json={"first_name": "Zwischen", "last_name": "Zeit", "email": "z@example.com",
              "mode": "initial", "initial_password": PW},
    )
    assert r.status_code == 201, r.text  # Höchstzahl 2 gilt nicht mehr
    newcomer = r.json()["data"]["user"]["id"]
    assert r.json()["data"]["user"]["group_id"] is None
    assert root.post("/api/v1/admin/groups", json={"name": "Neu"}).status_code == 404
    assert root.put(f"/api/v1/admin/users/{world['teacher_a'].id}", json={"group_id": b}).status_code == 404

    # Nichts gelöscht: Gruppen, Zuordnungen und Regeln stehen noch in der Datenbank.
    assert db.get(User, world["teacher_b"].id).group_id == b
    assert db.get(Group, b).max_users == 2
    data = root.get("/api/v1/admin/groups").json()["data"]
    assert data == {"enabled": False, "can_manage": False, "own_group_id": None, "groups": [],
                    "previous_default_name": "Schule A"}
    assert admin_a.get("/api/v1/admin/groups").json()["data"]["previous_default_name"] is None
    page = root.get("/admin/gruppen")
    assert page.status_code == 200 and 'data-hs="groups-reenable"' in page.text

    # Wieder einschalten: ohne Namen, alter Stand lebt auf, Neue in die Standardgruppe.
    r = root.post("/api/v1/admin/groups/enable", json={})
    assert r.status_code == 201, r.text
    assert r.json()["data"]["id"] == a and r.json()["data"]["name"] == "Schule A"
    db.expire_all()
    assert db.get(User, newcomer).group_id == a
    assert db.get(User, world["teacher_b"].id).group_id == b
    assert "feature.github" not in perms.effective(db, db.get(User, world["teacher_b"].id))
    assert not perms.INSTANCE_WIDE_KEYS & perms.effective(db, db.get(User, world["admin_a"].id))
    assert _ids(admin_b.get("/api/v1/admin/users")) == {world["admin_b"].id, world["teacher_b"].id}
    actions = set(db.execute(select(AuditLog.action)).scalars())
    assert {"groups.enabled", "groups.disabled"} <= actions


def test_first_enable_needs_a_name(client, completed_setup):
    r = client.post("/api/v1/admin/groups/enable", json={})
    assert r.status_code == 422 and _err(r) == "FIELD_INVALID"
    r = client.post("/api/v1/admin/groups/enable", json={"name": "   "})
    assert r.status_code == 422


# --- Oberfläche -----------------------------------------------------------------


def test_pages_render_with_and_without_groups(client, completed_setup, db, login):
    urls = ["/admin/users", "/admin/gruppen", "/admin/einladungen", "/admin/audit",
            "/admin/wartung", "/admin/mitteilungen", "/admin/updates", "/admin", "/profil"]
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code)
    assert "Gruppen einschalten" in client.get("/admin/gruppen").text
    assert 'data-hs="show-all-users"' not in client.get("/admin/users").text

    client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    b = client.post("/api/v1/admin/groups", json={"name": "Schule B"}).json()["data"]["id"]
    _user(db, "admin-b@example.com", "admin", b)
    for url in urls:
        r = client.get(url)
        assert r.status_code == 200, (url, r.status_code)
    page = client.get("/admin/users").text
    assert 'data-hs="show-all-users"' in page and "Alle Benutzer anzeigen" in page
    assert "Schule B" in page
    assert 'data-hs="profile-group"' in client.get("/profil").text

    admin_b = login("admin-b@example.com")
    page = admin_b.get("/admin/users").text
    assert 'data-hs="show-all-users"' not in page and "Gruppe: Schule B" in page
    assert "Schule A" not in page
    assert 'data-hs="invite-own-group"' in admin_b.get("/admin/einladungen").text
    # Etappe B: Der Admin sieht hier nur die eigene Gruppe (IServ einstellen).
    page = admin_b.get("/admin/gruppen")
    assert page.status_code == 200 and "Meine Gruppe" in page.text
    assert 'data-hs="group-new"' not in page.text
    # Nimmt der Superadmin der Gruppe das Recht, bleibt die Seite zu.
    r = client.put(f"/api/v1/admin/groups/{b}/rules", json={"denied": ["admin.group_settings"]})
    assert r.status_code == 200, r.text
    assert admin_b.get("/admin/gruppen").status_code == 403


# --- Vollständigkeit --------------------------------------------------------------

# Routen, deren Daten an der Gruppe hängen — jede hat oben einen Test.
SCOPED = {
    # „Seite melden“: Meldungen und Sperren nur für Konten der eigenen Gruppe
    "/api/v1/admin/reports",
    "/api/v1/admin/reports/summary",
    "/api/v1/admin/reports/{report_id}/dismiss",
    "/api/v1/admin/reports/{report_id}/block",
    "/api/v1/admin/shares/{kind}/{share_id}/block",
    "/api/v1/admin/shares/{kind}/{share_id}/unblock",
    "/api/v1/admin/users",
    "/api/v1/admin/users/{uid}",
    "/api/v1/admin/users/{uid}/2fa",
    "/api/v1/admin/users/{uid}/reset",
    "/api/v1/admin/users/{uid}/invite/resend",
    "/api/v1/admin/users/{uid}/restore",
    "/api/v1/admin/users/{uid}/purge-preview",
    "/api/v1/admin/users/{uid}/purge",
    "/api/v1/admin/users/{uid}/iserv",
    "/api/v1/admin/users/{uid}/audit",
    "/api/v1/admin/users/{uid}/permissions",
    "/api/v1/admin/audit-log",
    "/api/v1/admin/stats",
    "/api/v1/admin/pages",
    "/api/v1/admin/partner-links",
    "/api/v1/admin/partner-links/{link_id}/confirm",
    "/api/v1/admin/partner-links/{link_id}/reject",
    "/api/v1/admin/partner-links/{link_id}/disconnect",
    "/api/v1/admin/signup-invites",
    "/api/v1/admin/signup-invites/{invite_id}",
    "/api/v1/admin/signup-invites/{invite_id}/revoke",
    "/api/v1/admin/signup-codes/{code_id}/revoke",
    "/api/v1/admin/signup-codes/{code_id}/qr.png",
    "/api/v1/admin/maintenance/broadcast/preview",
    "/api/v1/admin/maintenance/broadcast/send",
    "/api/v1/admin/maintenance/changelog/preview",
    "/api/v1/admin/maintenance/changelog/send",
    "/api/v1/admin/maintenance/changelog/templates",  # Schalter der Gruppe
    "/api/v1/admin/groups",
    # Etappe B: IServ je Gruppe — eigene Gruppe oder ``system.groups``
    # (test_groups_iserv.py).
    "/api/v1/admin/groups/{group_id}/iserv",
    # Etappe C: Einstellungen je Gruppe — Superadmin jede, Admin lesend die
    # eigene (test_group_settings.py).
    "/api/v1/admin/groups/{group_id}/settings",
    "/api/v1/admin/groups/{group_id}/iserv-test",
    "/api/v1/admin/groups/{group_id}/qr.png",
    # Protokoll der Zugriffsgrenzen: Superadmin alles, Admin die eigene
    # Gruppe ohne Adressen (test_throttle_log.py).
    "/api/v1/admin/throttle/events",
    "/api/v1/admin/throttle/reset",
    # Statistik: Admin die eigene Gruppe, Superadmin Instanz oder eine Gruppe
    # (test_usage_report.py, isolation/test_isolation_matrix.py).
    "/api/v1/admin/statistics",
    "/api/v1/admin/statistics/users/{uid}",
}

# Bewusst instanzweit (ADR 0010 Punkt 2): Einstellungen, Nutzungsbedingungen,
# Banner, Wartung, Partner-Apps, Updates. Auf einer Instanz mit Gruppen nimmt
# der Superadmin der Rolle Admin die Rechte dafür (G8).
GLOBAL = {
    # Zugänge als CSV: nur Superadmins, über alle Gruppen
    "/api/v1/admin/audit-log/zugaenge.csv",
    "/api/v1/admin/settings",
    "/api/v1/admin/settings/icon",
    "/api/v1/admin/settings/mail-test",
    "/api/v1/admin/settings/iserv-test",
    "/api/v1/admin/storage-default-preview",
    "/api/v1/admin/legal/terms",
    "/api/v1/admin/maintenance/banner",
    "/api/v1/admin/maintenance/broadcast/test",    # geht nur an einen selbst
    "/api/v1/admin/maintenance/broadcast/status",
    "/api/v1/admin/maintenance/changelog/test",    # geht nur an einen selbst
    "/api/v1/admin/maintenance/changelog/status",
    "/api/v1/admin/maintenance/previews",
    "/api/v1/admin/maintenance/previews/rebuild",
    "/api/v1/admin/video-jobs/status",             # nur Superadmin, nur Zahlen
    "/api/v1/admin/partner-apps",
    "/api/v1/admin/partner-apps/{app_id}",
    "/api/v1/admin/partner-apps/{app_id}/rotate",
    "/api/v1/admin/partner-apps/{app_id}/revoke",
    "/api/v1/admin/landing-candidates",            # eigene Freigaben des Kontos
    "/api/v1/admin/groups/enable",                 # nur Superadmin
    "/api/v1/admin/groups/disable",                # nur Superadmin
    "/api/v1/admin/groups/{group_id}",             # nur Superadmin
    "/api/v1/admin/groups/{group_id}/rules",       # nur Superadmin
    "/api/v1/admin/groups/{group_id}/lock",        # nur Superadmin (Notschalter)
    "/api/v1/admin/throttle/summary",              # Zahl nur für Superadmins, sonst 0
    "/api/v1/admin/throttle/school-net",           # nur Superadmin
}


def test_every_admin_route_is_classified():
    """Eine neue Admin-Route ohne Eintrag lässt diesen Test scheitern.

    Wer eine Route ergänzt, entscheidet hier: hängt sie an der Gruppe
    (``SCOPED``, dann mit ``services/groups`` eingrenzen und testen) oder ist
    sie bewusst instanzweit (``GLOBAL``)?
    """
    from app.main import app

    paths = {
        route.path
        for route in app.routes
        if getattr(route, "path", "").startswith("/api/v1/admin")
        and not route.path.startswith("/api/v1/admin/updates")  # nur Superadmin, System
    }
    assert not (SCOPED & GLOBAL)
    unclassified = sorted(paths - SCOPED - GLOBAL)
    assert not unclassified, f"Nicht eingeordnet (Gruppen, ADR 0010): {unclassified}"
    stale = sorted((SCOPED | GLOBAL) - paths)
    assert not stale, f"Eingeordnet, aber nicht mehr vorhanden: {stale}"


# --- Zugang durch, Audit „Zugänge“ --------


def _row(c, uid, query=""):
    rows = c.get("/api/v1/admin/users?limit=500" + query).json()["data"]
    return next(u for u in rows if u["id"] == uid)


def test_access_by_names_the_inviting_admin(world, db):
    admin_a, root = world["admin_a_client"], world["root_client"]
    r = admin_a.post(
        "/api/v1/admin/users",
        json={"first_name": "Nora", "last_name": "Neu", "email": "nora@example.com",
              "role": "teacher", "mode": "invite"},
    )
    assert r.status_code == 201, r.text
    uid = r.json()["data"]["user"]["id"]
    row = _row(admin_a, uid)
    assert row["access_kind"] == "admin"
    assert row["access_by"] == world["admin_a"].display_name
    # Der Admin der anderen Gruppe sieht das Konto gar nicht; der Superadmin sieht den Namen.
    assert _row(root, uid, "&group=all")["access_by"] == world["admin_a"].display_name
    # Konten ohne Angabe.
    assert _row(root, world["root"].id, "&group=all")["access_kind"] == "unknown"


def test_access_by_hides_names_from_other_groups(world, db):
    """Hat ein Superadmin (außerhalb der Gruppe) angelegt, steht dort kein Name."""
    root, admin_b = world["root_client"], world["admin_b_client"]
    r = root.post(
        "/api/v1/admin/users",
        json={"first_name": "Bea", "last_name": "B", "email": "bea@example.com",
              "role": "teacher", "mode": "invite", "group_id": world["b"]},
    )
    assert r.status_code == 201, r.text
    row = _row(admin_b, r.json()["data"]["user"]["id"])
    assert row["access_kind"] == "admin"
    assert row["access_by"] in ("ein Superadmin", world["root"].display_name)
    if world["root"].group_id != world["b"]:
        assert row["access_by"] == "ein Superadmin"


def test_admin_rows_are_superadmin_only_for_admins(world, db):
    root, admin_a = world["root_client"], world["admin_a_client"]
    assert root.put(f"/api/v1/admin/users/{world['teacher_a'].id}", json={"role": "admin"}).status_code == 200
    other = _row(admin_a, world["teacher_a"].id)
    assert other["superadmin_only"] is True
    assert _row(admin_a, world["admin_a"].id)["superadmin_only"] is False  # das eigene Konto
    assert _row(root, world["teacher_a"].id, "&group=all")["superadmin_only"] is False
    # Das eigene Konto bleibt bearbeitbar, die eigene Rolle nicht.
    me = world["admin_a"].id
    assert admin_a.put(f"/api/v1/admin/users/{me}", json={"first_name": "Anna"}).status_code == 200
    r = admin_a.put(f"/api/v1/admin/users/{me}", json={"role": "teacher"})
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"


def test_audit_access_preset_and_csv(world, db):
    root, admin_a = world["root_client"], world["admin_a_client"]
    r = admin_a.post(
        "/api/v1/admin/users",
        json={"first_name": "Nora", "last_name": "Neu", "email": "nora@example.com",
              "role": "teacher", "mode": "invite"},
    )
    assert r.status_code == 201, r.text
    uid = r.json()["data"]["user"]["id"]
    assert root.put(f"/api/v1/admin/users/{uid}", json={"role": "admin"}).status_code == 200

    rows = admin_a.get("/api/v1/admin/audit-log?preset=access").json()["data"]
    assert rows and all(e["action"] in (
        "user.created", "signup.redeemed", "user.iserv.self_provisioned", "user.role_changed",
        "user.group_changed", "user.restored", "user.deleted", "signup.invite.created",
    ) for e in rows)
    created = next(e for e in rows if e["action"] == "user.created" and e["target_id"] == uid)
    assert created["actor_name"] == world["admin_a"].display_name
    assert created["target_name"] == "Nora Neu"
    assert created["action_label"] == "Konto angelegt"
    # Je Admin filterbar.
    mine = admin_a.get(f"/api/v1/admin/audit-log?preset=access&actor={world['admin_a'].id}").json()["data"]
    assert mine and all(e["actor_user_id"] == world["admin_a"].id for e in mine)

    # CSV nur für Superadmins.
    assert admin_a.get("/api/v1/admin/audit-log/zugaenge.csv").status_code == 403
    r = root.get("/api/v1/admin/audit-log/zugaenge.csv")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    text = r.content.decode("utf-8-sig")
    assert text.splitlines()[0] == "Zeit;Vorgang;Durch;Konto;E-Mail;Rolle;Gruppe"
    assert "Konto angelegt" in text and "Nora Neu" in text and "Rolle geändert" in text


def test_users_page_shows_hint_instead_of_admin_role(world, db):
    settings_repo.set_value(db, "admin_contact_email", "kontakt@example.org")
    db.commit()
    html = world["admin_a_client"].get("/admin/users").text
    assert 'data-hs="admin-role-hint"' in html
    assert "Admins ernennt nur ein Superadmin" in html and "kontakt@example.org" in html
    assert "isSuperadmin: false" in html
    assert "isSuperadmin: true" in world["root_client"].get("/admin/users").text
