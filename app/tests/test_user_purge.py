"""Konten löschen, wiederherstellen und endgültig löschen.

Admin ist der ``client`` (Anna Admin), die Lehrkraft entsteht per
``make_teacher`` und hat eine eigene Sitzung.
"""
from __future__ import annotations

import io
import os
import shutil
import time
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text

from app.models import (
    ApiToken,
    AppSetting,
    AuditLog,
    Folder,
    Page,
    PageShare,
    PageVersion,
    ScormAttempt,
    ShareResponse,
    Tag,
    Transfer,
    TransferPackage,
    User,
    UserBackup,
    UserSession,
    UserTotp,
)
from app.services import backups as backups_service
from app.services import settings as settings_repo
from app.services import storage
from app.services import transfers as transfers_service
from app.services import user_purge

EMAIL = "anne@example.com"
HTML = b"<!doctype html><html><head><title>T</title></head><body><input name='a'></body></html>"


# --- Helfer -----------------------------------------------------------------

def _page(c, title="Quiz", folder_id=None):
    data = {"title": title, "is_public": "true"}
    if folder_id is not None:
        data["folder_id"] = str(folder_id)
    r = c.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(HTML), "text/html")},
        data=data,
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _share(c, page_id):
    return c.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]


def _count(db, model, *where):
    return db.execute(select(func.count()).select_from(model).where(*where)).scalar_one()


def _delete(client, uid):
    r = client.delete(f"/api/v1/admin/users/{uid}")
    assert r.status_code == 204, r.text


def _purge(client, uid, confirm=EMAIL):
    return client.post(f"/api/v1/admin/users/{uid}/purge", json={"confirm": confirm})


def _filled_account(client, make_teacher, db):
    """Lehrkraft mit Seite, Ordner, Tag, Freigaben, Eingabe, SCORM-Versuch,
    Sicherung, API-Token, 2FA-Secret und offener Sendung an den Admin."""
    anne, uid = make_teacher()
    settings_repo.set_value(db, "responses_enabled", True)
    db.commit()
    folder = anne.post("/api/v1/folders", json={"name": "Mathe"}).json()["data"]
    page = _page(anne, "Brüche", folder_id=folder["id"])
    share = _share(anne, page["id"])
    assert anne.put(f"/api/v1/page-shares/{share['id']}",
                    json={"responses_mode": "resume"}).status_code == 200
    r = anne.post(f"/api/v1/folders/{folder['id']}/shares", json={"name": "Klasse"})
    assert r.status_code == 201, r.text
    folder_share = r.json()["data"]
    assert anne.post("/api/v1/tags", json={"name": "Klasse 7"}).status_code in (200, 201)
    r = anne.post("/api/v1/api-tokens",
                  json={"name": "ci", "scopes": ["pages:read"], "expires_in_days": 30})
    assert r.status_code == 201, r.text

    response = ShareResponse(share_id=share["id"], code="ABCD1234", state={"a": "1"})
    db.add(response)
    db.flush()
    db.add(ScormAttempt(response_id=response.id, sco_key="sco1", page_version=1, cmi={}))
    backup = UserBackup(user_id=uid, kind="export", status="ready", size_bytes=3)
    db.add(backup)
    db.add(UserTotp(user_id=uid, secret_enc="x"))
    db.commit()
    backups_service.backup_dir().mkdir(parents=True, exist_ok=True)
    backups_service.file_path(backup).write_bytes(b"zip")

    r = anne.post("/api/v1/transfers", json={
        "page_ids": [page["id"]], "folder_ids": [], "recipient_ids": [1], "note": "für dich",
    })
    assert r.status_code in (200, 201), r.text
    return {
        "client": anne, "uid": uid, "page": page, "share": share,
        "folder_share": folder_share, "backup_uuid": backup.uuid,
    }


# --- Stufe 1: Löschen sperrt sofort ------------------------------------------

def test_delete_takes_shares_offline_and_ends_access(client, pages_client, make_teacher, db):
    acc = _filled_account(client, make_teacher, db)
    slug, fslug = acc["share"]["slug"], acc["folder_share"]["slug"]
    assert pages_client.get(f"/p/{slug}").status_code == 200
    assert pages_client.get(f"/f/{fslug}").status_code == 200

    _delete(client, acc["uid"])

    assert pages_client.get(f"/p/{slug}").status_code == 404
    assert pages_client.get(f"/f/{fslug}").status_code == 404
    assert pages_client.post(f"/p/{slug}/_hs/join", json={}).status_code == 404
    db.expire_all()
    uid = acc["uid"]
    assert _count(db, UserSession, UserSession.user_id == uid) == 0
    assert _count(db, ApiToken, ApiToken.user_id == uid, ApiToken.revoked_at.is_(None)) == 0
    assert _count(db, Transfer, Transfer.sender_id == uid, Transfer.status == "pending") == 0
    # Daten bleiben im Papierkorb
    assert _count(db, Page, Page.user_id == uid) == 1
    page_uuid = db.execute(select(Page.uuid).where(Page.user_id == uid)).scalar_one()
    assert (storage.UPLOAD_ROOT / str(page_uuid)).is_dir()
    # Die Lehrkraft ist abgemeldet
    assert acc["client"].get("/api/v1/me").status_code == 401


def test_deactivate_takes_shares_offline_and_reactivate_restores(client, pages_client, make_teacher, db):
    anne, uid = make_teacher()
    slug = _share(anne, _page(anne)["id"])["slug"]
    assert client.put(f"/api/v1/admin/users/{uid}", json={"is_active": False}).status_code == 200
    assert pages_client.get(f"/p/{slug}").status_code == 404
    db.expire_all()
    assert _count(db, UserSession, UserSession.user_id == uid) == 0
    assert client.put(f"/api/v1/admin/users/{uid}", json={"is_active": True}).status_code == 200
    assert pages_client.get(f"/p/{slug}").status_code == 200


# --- Wiederherstellen ---------------------------------------------------------

def test_restore_brings_back_pages(client, pages_client, make_teacher):
    anne, uid = make_teacher()
    slug = _share(anne, _page(anne)["id"])["slug"]
    _delete(client, uid)
    r = client.post(f"/api/v1/admin/users/{uid}/restore")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["deleted_at"] is None and data["is_active"] is True
    assert pages_client.get(f"/p/{slug}").status_code == 200


def test_restore_rejects_not_deleted_and_taken_email(client, make_teacher, db):
    _, uid = make_teacher()
    r = client.post(f"/api/v1/admin/users/{uid}/restore")
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOT_DELETED"

    _delete(client, uid)
    make_teacher("Anne", "Neu", EMAIL)  # Adresse neu vergeben
    r = client.post(f"/api/v1/admin/users/{uid}/restore")
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_TAKEN"


def test_list_shows_purge_date(client, make_teacher, db):
    _, uid = make_teacher()
    _delete(client, uid)
    (item,) = client.get("/api/v1/admin/users?status=deleted").json()["data"]
    deleted = datetime.fromisoformat(item["deleted_at"])
    purge_at = datetime.fromisoformat(item["purge_at"])
    assert purge_at - deleted == timedelta(days=30)


# --- Vorschau und Schutz -------------------------------------------------------

def test_purge_preview_counts(client, make_teacher, db):
    acc = _filled_account(client, make_teacher, db)
    _delete(client, acc["uid"])
    r = client.get(f"/api/v1/admin/users/{acc['uid']}/purge-preview")
    assert r.status_code == 200, r.text
    p = r.json()["data"]
    assert p["confirm_label"] == EMAIL
    assert (p["pages"], p["folders"], p["tags"], p["responses"], p["scorm_attempts"],
            p["backups"]) == (1, 1, 1, 1, 1, 1)
    assert p["shares"] >= 1 and p["page_versions"] == 1 and p["storage_bytes"] > 0
    # Stufe 1 hat Sendung und Token schon beendet.
    assert p["transfers_pending_sent"] == 0 and p["api_tokens"] == 0


def test_purge_guards(client, make_teacher, db):
    _, uid = make_teacher()
    r = _purge(client, uid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "NOT_DELETED"
    _delete(client, uid)
    r = _purge(client, uid, confirm="falsch@example.com")
    assert r.status_code == 422 and r.json()["error"]["code"] == "CONFIRM_MISMATCH"
    assert db.get(User, uid) is not None

    admin_id = db.execute(select(User.id).where(User.email == "admin@example.com")).scalar_one()
    r = _purge(client, admin_id, confirm="admin@example.com")
    assert r.status_code == 409 and r.json()["error"]["code"] == "SELF_ACTION_BLOCKED"


def test_purge_needs_cookie_session(client, make_teacher):
    _, uid = make_teacher()
    _delete(client, uid)
    token = client.post("/api/v1/api-tokens", json={"name": "x", "scopes": ["pages:read"]})
    plain = token.json()["data"]["token"]
    r = client.post(
        f"/api/v1/admin/users/{uid}/purge",
        json={"confirm": EMAIL},
        headers={"Authorization": f"Bearer {plain}"},
        cookies={"session": ""},
    )
    assert r.status_code in (401, 403)


# --- Endgültig löschen ---------------------------------------------------------

def test_purge_removes_everything(client, make_teacher, db):
    acc = _filled_account(client, make_teacher, db)
    uid = acc["uid"]
    page_uuid = db.execute(select(Page.uuid).where(Page.user_id == uid)).scalar_one()
    package_uuid = db.execute(
        select(TransferPackage.uuid).where(TransferPackage.sender_id == uid)
    ).scalar_one()
    page_dir = storage.UPLOAD_ROOT / str(page_uuid)
    assert page_dir.is_dir()

    _delete(client, uid)
    r = _purge(client, uid, confirm="  ANNE@example.com ")
    assert r.status_code == 200, r.text
    result = r.json()["data"]
    assert result["pages"] == 1 and result["files_removed"] >= 2

    db.expire_all()
    assert db.get(User, uid) is None
    for model, col in (
        (Page, Page.user_id), (Folder, Folder.user_id), (Tag, Tag.user_id),
        (PageShare, PageShare.user_id), (ApiToken, ApiToken.user_id),
        (UserBackup, UserBackup.user_id), (UserSession, UserSession.user_id),
        (UserTotp, UserTotp.user_id), (TransferPackage, TransferPackage.sender_id),
        (Transfer, Transfer.sender_id),
    ):
        assert _count(db, model, col == uid) == 0, model.__name__
    assert _count(db, PageVersion) == 0
    assert _count(db, ShareResponse) == 0
    assert _count(db, ScormAttempt) == 0
    assert not page_dir.exists()
    assert not (transfers_service.transfer_dir() / f"{package_uuid}.htmlshare.zip").exists()
    assert not (backups_service.backup_dir() / f"{acc['backup_uuid']}.zip").exists()

    (row,) = db.execute(select(AuditLog).where(AuditLog.action == "user.purged")).scalars()
    assert row.target_id == uid and row.payload["trigger"] == "manual"
    assert "email" not in row.payload


def test_purge_keeps_accepted_copy_of_recipient(client, make_teacher, db):
    anne, anne_id = make_teacher()
    bert, bert_id = make_teacher("Bert", "Muster", "bert@example.com")
    page = _page(anne, "Teilen")
    r = anne.post("/api/v1/transfers", json={
        "page_ids": [page["id"]], "folder_ids": [], "recipient_ids": [bert_id], "note": None,
    })
    assert r.status_code in (200, 201), r.text
    (item,) = bert.get("/api/v1/transfers/inbox").json()["data"]
    assert bert.post(f"/api/v1/transfers/{item['id']}/accept", json={}).status_code == 200
    copy_uuid = db.execute(select(Page.uuid).where(Page.user_id == bert_id)).scalar_one()

    _delete(client, anne_id)
    assert _purge(client, anne_id).status_code == 200

    db.expire_all()
    assert _count(db, Page, Page.user_id == bert_id) == 1
    assert (storage.UPLOAD_ROOT / str(copy_uuid)).is_dir()


def test_purge_anonymizes_audit(client, make_teacher, db):
    anne, uid = make_teacher()
    # Fehlversuch mit Annes Adresse (Payload enthält die E-Mail)
    client.post("/api/v1/auth/login", json={"email": EMAIL, "password": "falsch-falsch"})
    _page(anne)
    _delete(client, uid)
    assert _purge(client, uid).status_code == 200

    db.expire_all()
    rows = db.execute(select(AuditLog)).scalars().all()
    for row in rows:
        blob = str(row.payload or {}).lower()
        assert "anne" not in blob and "beispiel" not in blob, (row.action, row.payload)
    linked = [r for r in rows if r.target_type == "user" and r.target_id == uid]
    assert linked and all(r.ip is None and r.user_agent is None for r in linked)


def test_purge_works_when_account_saved_settings(client, make_teacher, db):
    """Regression Befund 2: ``app_settings.updated_by`` blockierte das Löschen."""
    _, uid = make_teacher()
    settings_repo.set_value(db, "app_name", "Test", actor_user_id=uid)
    db.commit()
    _delete(client, uid)
    assert _purge(client, uid).status_code == 200
    db.expire_all()
    assert db.get(AppSetting, "app_name").updated_by is None


def test_fk_app_settings_is_set_null(db):
    rule = db.execute(text(
        "SELECT confdeltype FROM pg_constraint c JOIN pg_class t ON t.oid = c.conrelid "
        "WHERE t.relname = 'app_settings' AND c.contype = 'f'"
    )).scalar_one()
    assert rule == "n"  # SET NULL


# --- Nachtlauf -----------------------------------------------------------------

def test_cleanup_purges_due_accounts_one_by_one(client, make_teacher, db, monkeypatch):
    from app.services.cleanup import run_cleanup

    _, a = make_teacher()
    _, b = make_teacher("Bert", "Muster", "bert@example.com")
    _, c = make_teacher("Cleo", "Neu", "cleo@example.com")
    for uid in (a, b, c):
        _delete(client, uid)
    old = datetime.now(timezone.utc) - timedelta(days=31)
    db.execute(text("UPDATE users SET deleted_at = :d WHERE id IN (:a, :b)"),
               {"d": old, "a": a, "b": b})
    db.commit()

    real = user_purge.purge

    def flaky(db_, user, **kw):
        if user.id == a:
            raise RuntimeError("kaputt")
        return real(db_, user, **kw)

    monkeypatch.setattr(user_purge, "purge", flaky)
    counts = run_cleanup()
    assert counts["users_purged"] == 1 and counts["users_purge_failed"] == 1
    db.expire_all()
    assert db.get(User, a) is not None  # fehlgeschlagen, bleibt
    assert db.get(User, b) is None      # fällig, gelöscht
    assert db.get(User, c) is not None  # noch in der Frist
    (row,) = db.execute(select(AuditLog).where(AuditLog.action == "user.purged")).scalars()
    assert row.actor_user_id is None and row.payload["trigger"] == "scheduled"


def test_trash_days_setting(client, completed_setup, db):
    r = client.put("/api/v1/admin/settings", json={"cleanup_soft_delete_days": 0})
    assert r.status_code == 422
    r = client.put("/api/v1/admin/settings", json={"cleanup_soft_delete_days": 7})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["cleanup_soft_delete_days"] == 7
    assert user_purge.trash_days(db) == 7


# --- Waisen-Sweep ----------------------------------------------------------------

def _aged_dir(name: str, hours: float):
    path = storage.UPLOAD_ROOT / name
    (path / "v1").mkdir(parents=True, exist_ok=True)
    (path / "v1" / "index.html").write_bytes(b"x")
    stamp = time.time() - hours * 3600
    for p in (path / "v1" / "index.html", path / "v1", path):
        os.utime(p, (stamp, stamp))
    return path


def test_sweep_orphan_page_dirs(client, completed_setup, db):
    page = _page(client)
    live_uuid = db.execute(select(Page.uuid).where(Page.id == page["id"])).scalar_one()
    old_orphan = _aged_dir(str(uuid.uuid4()), 48)
    young_orphan = _aged_dir(str(uuid.uuid4()), 1)
    reserved = _aged_dir("_keepme", 48)
    not_uuid = _aged_dir("irgendwas", 48)
    live = storage.UPLOAD_ROOT / str(live_uuid)
    os.utime(live, (time.time() - 48 * 3600,) * 2)

    assert user_purge.sweep_orphan_page_dirs(db, dry_run=True) >= 1
    assert old_orphan.exists()

    user_purge.sweep_orphan_page_dirs(db)
    assert not old_orphan.exists()
    assert young_orphan.exists() and reserved.exists() and not_uuid.exists() and live.exists()
    for p in (young_orphan, reserved, not_uuid):
        shutil.rmtree(p)
