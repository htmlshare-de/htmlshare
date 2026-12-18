"""Schutz je Gruppe, Etappe A.

Abgedeckt:

- Notschalter „Nur lesen“: Lesen ja, Ändern 423 — im Browser und per Token;
  Freigaben laufen weiter; andere Gruppen und Superadmins unberührt.
- Notschalter „Offline“: öffentliche Freigaben zeigen die Hinweisseite (503).
- **Adressen bleiben gleich:** Kürzel, Adresse und Inhalt einer Freigabe sind
  nach dem Entsperren dieselben wie vorher; das Token gilt weiter.
- Standardgruppe nur mit ausdrücklicher Bestätigung; nur Superadmins sperren.
- Speichergrenze je Gruppe: 413 ``GROUP_QUOTA_EXCEEDED``, andere Gruppe lädt
  weiter hoch, nichts wird gelöscht.
- Gruppen aus: Sperre und Grenze ruhen.
"""
from __future__ import annotations

import io

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import ApiToken, AuditLog, Group, Page, PageShare, User
from app.services import crypto, group_lock, storage

ADMIN_EMAIL = "admin@example.com"
PW = "schutz-test-pw-12345"
HTML = b"<h1>Hallo Klasse</h1>"


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": PW})
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


def _user(db, email: str, role: str, group_id: int) -> User:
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


def _upload(c: TestClient, title: str = "Demo", content: bytes = HTML):
    files = {"file": ("index.html", io.BytesIO(content), "text/html")}
    return c.post("/api/v1/pages", files=files, data={"title": title})


def _public_share(c: TestClient) -> dict:
    r = _upload(c)
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    r = c.post(
        f"/api/v1/pages/{page['id']}/shares", json={"name": "Klasse 7b", "is_public": True}
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _err(r) -> str:
    return r.json()["error"]["code"]


@pytest.fixture
def world(client, completed_setup, db, login):
    """Zwei Gruppen; ``client`` ist der Superadmin in A (Standardgruppe)."""
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    a = r.json()["data"]["id"]
    r = client.post("/api/v1/admin/groups", json={"name": "Schule B"})
    assert r.status_code == 201, r.text
    b = r.json()["data"]["id"]
    _user(db, "admin-b@example.com", "admin", b)
    _user(db, "lehrkraft-b@example.com", "teacher", b)
    _user(db, "lehrkraft-a@example.com", "teacher", a)
    return {
        "a": a,
        "b": b,
        "root": client,
        "admin_b": login("admin-b@example.com"),
        "teacher_b": login("lehrkraft-b@example.com"),
        "teacher_a": login("lehrkraft-a@example.com"),
    }


def _lock(c, gid, mode="readonly", **extra):
    return c.post(f"/api/v1/admin/groups/{gid}/lock", json={"mode": mode, **extra})


def _unlock(c, gid):
    return c.delete(f"/api/v1/admin/groups/{gid}/lock")


# --- Nur lesen ------------------------------------------------------------------


def test_readonly_blocks_writes_but_not_reads(world, pages_client):
    teacher = world["teacher_b"]
    share = _public_share(teacher)
    url = f"/p/{share['slug']}"
    assert pages_client.get(url).status_code == 200

    r = _lock(world["root"], world["b"], note="Skript läuft Amok")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["lock_mode"] == "readonly"
    assert r.json()["data"]["lock_note"] == "Skript läuft Amok"

    # Lesen geht, Ändern nicht — für Lehrkraft und Admin der Gruppe.
    assert teacher.get("/api/v1/pages").status_code == 200
    r = _upload(teacher, "Neu")
    assert r.status_code == 423 and _err(r) == "GROUP_LOCKED"
    r = world["admin_b"].post("/api/v1/folders", json={"name": "Ordner"})
    assert r.status_code == 423 and _err(r) == "GROUP_LOCKED"
    # Die Freigabe läuft weiter.
    assert pages_client.get(url).status_code == 200
    # Merker der Oberfläche und Abmelden bleiben möglich.
    assert teacher.post("/api/v1/me/theme", json={"theme": "dark"}).status_code != 423
    # Seiten zeigen das Band.
    html = teacher.get("/").text
    assert 'data-hs="group-locked-banner"' in html

    # Andere Gruppe und Superadmin unberührt.
    assert _upload(world["teacher_a"], "A").status_code == 201
    assert _upload(world["root"], "Root").status_code == 201
    assert 'data-hs="group-locked-banner"' not in world["teacher_a"].get("/").text

    assert _unlock(world["root"], world["b"]).status_code == 200
    assert _upload(teacher, "Wieder da").status_code == 201
    assert teacher.post("/api/v1/auth/logout").status_code in (200, 204)


def test_logout_and_login_work_while_locked(world, login):
    assert _lock(world["root"], world["b"]).status_code == 200
    assert world["teacher_b"].post("/api/v1/auth/logout").status_code in (200, 204)
    again = login("lehrkraft-b@example.com")
    assert again.get("/api/v1/pages").status_code == 200


def test_token_is_blocked_while_locked_and_valid_afterwards(world, db):
    teacher = world["teacher_b"]
    r = teacher.post(
        "/api/v1/api-tokens",
        json={"name": "Skript", "scopes": ["pages:read", "pages:write", "pages:upload"], "expires_in_days": 30},
    )
    assert r.status_code == 201, r.text
    auth = {"Authorization": f"Bearer {r.json()['data']['token']}"}
    token_id = r.json()["data"]["id"]

    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as api:
        assert api.get("/api/v1/pages", headers=auth).status_code == 200
        assert _lock(world["root"], world["b"]).status_code == 200
        assert api.get("/api/v1/pages", headers=auth).status_code == 200
        files = {"file": ("index.html", io.BytesIO(HTML), "text/html")}
        r = api.post("/api/v1/pages", files=files, data={"title": "T"}, headers=auth)
        assert r.status_code == 423 and _err(r) == "GROUP_LOCKED"

        assert _unlock(world["root"], world["b"]).status_code == 200
        # Die Sperre hat nichts widerrufen.
        db.expire_all()
        assert db.get(ApiToken, token_id).revoked_at is None
        files = {"file": ("index.html", io.BytesIO(HTML), "text/html")}
        r = api.post("/api/v1/pages", files=files, data={"title": "T"}, headers=auth)
        assert r.status_code == 201, r.text


# --- Offline --------------------------------------------------------------------


def test_offline_shows_notice_and_addresses_survive(world, pages_client, db):
    """Kern der Vorgabe: Adresse, Kürzel und Inhalt sind danach wie vorher."""
    share_b = _public_share(world["teacher_b"])
    share_a = _public_share(world["teacher_a"])
    url_b, url_a = f"/p/{share_b['slug']}", f"/p/{share_a['slug']}"
    before = pages_client.get(url_b)
    assert before.status_code == 200
    row = db.get(PageShare, share_b["id"])
    snapshot = (row.slug, row.custom_slug, row.is_public, row.deleted_at, row.page_id)

    r = _lock(world["root"], world["b"], "offline")
    assert r.status_code == 200, r.text

    r = pages_client.get(url_b)
    assert r.status_code == 503
    assert r.headers["retry-after"] == str(group_lock.RETRY_AFTER_SECONDS)
    assert 'data-hs="group-locked"' in r.text
    assert "Schule B" not in r.text and "Hallo Klasse" not in r.text
    # Auch Dateien unterhalb der Freigabe.
    assert pages_client.get(url_b + "/index.html").status_code == 503
    # Die andere Gruppe ist erreichbar.
    assert pages_client.get(url_a).status_code == 200
    # Mitglieder dürfen weiter lesen, aber nichts ändern.
    assert world["teacher_b"].get("/api/v1/pages").status_code == 200
    assert _upload(world["teacher_b"], "x").status_code == 423

    assert _unlock(world["root"], world["b"]).status_code == 200
    after = pages_client.get(url_b)
    assert after.status_code == 200
    assert after.content == before.content
    db.expire_all()
    row = db.get(PageShare, share_b["id"])
    assert (row.slug, row.custom_slug, row.is_public, row.deleted_at, row.page_id) == snapshot


def test_offline_covers_folder_shares(world, pages_client):
    teacher = world["teacher_b"]
    folder = teacher.post("/api/v1/folders", json={"name": "Klasse 9a"}).json()["data"]
    r = teacher.post(
        f"/api/v1/folders/{folder['id']}/shares", json={"name": "Ordner", "is_public": True}
    )
    assert r.status_code == 201, r.text
    url = f"/f/{r.json()['data']['slug']}"
    assert pages_client.get(url).status_code == 200
    assert _lock(world["root"], world["b"], "offline").status_code == 200
    assert pages_client.get(url).status_code == 503
    assert _unlock(world["root"], world["b"]).status_code == 200
    assert pages_client.get(url).status_code == 200


def test_readonly_can_be_raised_to_offline(world, db):
    assert _lock(world["root"], world["b"]).status_code == 200
    r = _lock(world["root"], world["b"], "offline", note="jetzt ganz")
    assert r.status_code == 200 and r.json()["data"]["lock_mode"] == "offline"
    actions = [
        a for (a,) in db.execute(
            select(AuditLog.action).where(AuditLog.action.like("group.lock%")).order_by(AuditLog.id)
        )
    ]
    assert actions == ["group.locked", "group.lock_changed"]
    assert _unlock(world["root"], world["b"]).status_code == 200
    assert db.execute(
        select(AuditLog.id).where(AuditLog.action == "group.unlocked")
    ).first() is not None
    # Zweimal entsperren ist kein Fehler.
    assert _unlock(world["root"], world["b"]).status_code == 200


# --- Wer darf, und die Standardgruppe -------------------------------------------


def test_only_superadmin_locks(world):
    r = _lock(world["admin_b"], world["b"])
    assert r.status_code == 403
    r = world["admin_b"].delete(f"/api/v1/admin/groups/{world['b']}/lock")
    assert r.status_code == 403
    assert _lock(world["root"], world["b"], "kaputt").status_code == 422
    assert _lock(world["root"], 999999).status_code == 404


def test_default_group_needs_confirmation_and_spares_superadmins(world):
    r = _lock(world["root"], world["a"])
    assert r.status_code == 409 and _err(r) == "CONFIRM_DEFAULT_GROUP"
    assert _lock(world["root"], world["a"], confirm_default=True).status_code == 200
    # Der Superadmin gehört selbst zu A und kann weiter arbeiten und entsperren.
    assert _upload(world["root"], "Root").status_code == 201
    assert _upload(world["teacher_a"], "A").status_code == 423
    assert _unlock(world["root"], world["a"]).status_code == 200
    assert _upload(world["teacher_a"], "A").status_code == 201


def test_group_admin_sees_the_lock_of_the_own_group(world):
    assert _lock(world["root"], world["b"], note="intern").status_code == 200
    r = world["admin_b"].get("/api/v1/admin/groups")
    assert r.status_code == 200
    groups = r.json()["data"]["groups"]
    assert [g["id"] for g in groups] == [world["b"]]
    assert groups[0]["lock_mode"] == "readonly"


def test_lock_rests_when_groups_are_switched_off(world, pages_client, db):
    share = _public_share(world["teacher_b"])
    assert _lock(world["root"], world["b"], "offline").status_code == 200
    assert pages_client.get(f"/p/{share['slug']}").status_code == 503
    assert world["root"].post("/api/v1/admin/groups/disable").status_code == 204
    assert pages_client.get(f"/p/{share['slug']}").status_code == 200
    assert _upload(world["teacher_b"], "ohne Gruppen").status_code == 201
    # Die Sperre steht noch in der Zeile und lebt mit den Gruppen wieder auf.
    assert db.get(Group, world["b"]).lock_mode == "offline"
    assert world["root"].post("/api/v1/admin/groups/enable", json={}).status_code == 201
    assert pages_client.get(f"/p/{share['slug']}").status_code == 503


# --- Speichergrenze --------------------------------------------------------------


def _rules(c, gid, **body):
    return c.put(f"/api/v1/admin/groups/{gid}/rules", json=body)


def test_group_storage_limit(world, db):
    teacher = world["teacher_b"]
    assert _upload(teacher, "Erste").status_code == 201
    # Bestand künstlich auf knapp 1 MB heben: zwei Konten der Gruppe zusammen.
    page = db.execute(select(Page).order_by(Page.id.desc())).scalars().first()
    page.storage_bytes = 1024 * 1024 - 10
    db.commit()

    r = _rules(world["root"], world["b"], max_storage_mb=1)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["max_storage_mb"] == 1
    assert r.json()["data"]["storage_used_mb"] == 1.0

    # Ein anderes Konto derselben Gruppe scheitert, obwohl sein eigenes Kontingent frei ist.
    r = _upload(world["admin_b"], "Zu viel")
    assert r.status_code == 413 and _err(r) == "GROUP_QUOTA_EXCEEDED"
    # Die andere Gruppe lädt weiter hoch.
    assert _upload(world["teacher_a"], "A").status_code == 201
    # Nichts wurde gelöscht.
    db.expire_all()
    assert db.get(Page, page.id).deleted_at is None

    listing = world["root"].get("/api/v1/admin/groups").json()["data"]["groups"]
    b = next(g for g in listing if g["id"] == world["b"])
    assert b["max_storage_mb"] == 1 and b["storage_used_mb"] == 1.0

    # Grenze entfernen: wieder frei.
    assert _rules(world["root"], world["b"], max_storage_mb=None).status_code == 200
    assert _upload(world["admin_b"], "Jetzt").status_code == 201


def test_group_storage_limit_validation_and_rights(world):
    assert _rules(world["root"], world["b"], max_storage_mb=0).status_code == 422
    assert _rules(world["root"], world["b"], max_storage_mb=10_000_001).status_code == 422
    assert _rules(world["root"], world["b"], max_storage_mb=10_000_000).status_code == 200
    assert _rules(world["admin_b"], world["b"], max_storage_mb=5).status_code == 403


def test_group_storage_ignores_trash_and_rests_without_groups(world, db):
    teacher = world["teacher_b"]
    assert _upload(teacher, "Erste").status_code == 201
    page = db.execute(select(Page).order_by(Page.id.desc())).scalars().first()
    page.storage_bytes = 2 * 1024 * 1024
    db.commit()
    assert _rules(world["root"], world["b"], max_storage_mb=1).status_code == 200
    assert _upload(teacher, "voll").status_code == 413
    assert storage.group_used_bytes(db, world["b"]) == 2 * 1024 * 1024

    # Papierkorb zählt nicht — wie beim Kontingent je Konto.
    assert teacher.delete(f"/api/v1/pages/{page.id}").status_code in (200, 204)
    db.expire_all()
    assert storage.group_used_bytes(db, world["b"]) == 0
    assert _upload(teacher, "passt").status_code == 201

    # Gruppen aus: die Grenze ruht.
    db.expire_all()
    for p in db.execute(select(Page).where(Page.deleted_at.is_(None))).scalars():
        p.storage_bytes = 3 * 1024 * 1024
    db.commit()
    assert _upload(teacher, "voll").status_code == 413
    assert world["root"].post("/api/v1/admin/groups/disable").status_code == 204
    assert _upload(teacher, "ohne Gruppen").status_code == 201


# --- Dienst ---------------------------------------------------------------------


def test_service_without_locks_needs_no_user_lookup(world, db):
    assert group_lock.modes(db) == {}
    assert group_lock.mode_of_user_id(db, 1) is None
    assert group_lock.is_offline(db, None) is False
    assert group_lock.blocks_writes(db, None) is False


# --- Eingaben speichern und KI-Assistent -----------------------------------------


def test_responses_run_in_readonly_and_stop_offline(world, pages_client, db):
    from app.services import settings as settings_repo

    settings_repo.set_value(db, "responses_enabled", True)
    db.commit()
    teacher = world["teacher_b"]
    body = b"<html><body><input name='a'></body></html>"
    files = {"file": ("index.html", io.BytesIO(body), "text/html")}
    r = teacher.post("/api/v1/pages", files=files, data={"title": "Demo", "is_public": "true"})
    assert r.status_code == 201, r.text
    share = teacher.get(f"/api/v1/pages/{r.json()['data']['id']}/shares").json()["data"][0]
    r = teacher.put(f"/api/v1/page-shares/{share['id']}", json={"responses_mode": "resume"})
    assert r.status_code == 200, r.text
    join = f"/p/{share['slug']}/_hs/join"

    assert _lock(world["root"], world["b"]).status_code == 200
    # „Nur lesen“: Schüler:innen arbeiten weiter.
    assert pages_client.post(join, json={}).status_code == 201

    assert _lock(world["root"], world["b"], "offline").status_code == 200
    r = pages_client.post(join, json={})
    assert r.status_code == 503 and _err(r) == "GROUP_LOCKED"

    assert _unlock(world["root"], world["b"]).status_code == 200
    assert pages_client.post(join, json={}).status_code == 201


def test_mcp_reads_but_does_not_write_while_locked(world):
    r = world["root"].put("/api/v1/admin/settings", json={"mcp_enabled": True})
    assert r.status_code == 204, r.text
    teacher = world["teacher_b"]
    r = teacher.post(
        "/api/v1/api-tokens",
        json={"name": "ki", "scopes": ["pages:read", "pages:write", "pages:upload"],
              "expires_in_days": 30},
    )
    assert r.status_code == 201, r.text
    headers = {
        "Authorization": f"Bearer {r.json()['data']['token']}",
        "MCP-Protocol-Version": "2025-11-25",
        "Accept": "application/json, text/event-stream",
    }

    from app.main import app

    def call(api, name, **arguments):
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": name, "arguments": arguments}}
        r = api.post("/api/v1/mcp", json=body, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()["result"]

    with TestClient(app, base_url="http://share.example.org") as api:
        assert _lock(world["root"], world["b"]).status_code == 200
        assert call(api, "list_pages")["isError"] is False
        res = call(api, "publish_html", title="X", html="<h1>x</h1>")
        assert res["isError"] is True
        assert res["structuredContent"]["error"]["code"] == "GROUP_LOCKED"

        assert _unlock(world["root"], world["b"]).status_code == 200
        assert call(api, "publish_html", title="X", html="<h1>x</h1>")["isError"] is False
