"""Sicherung je Konto, Etappe 1: Export im Hintergrund.

Dazu: Die Sicherung bleibt ein gültiges Paket für
``packages._plan_import``, Prüfsummen stimmen, keine IDs/Tokens/Eingaben/
älteren Versionen, Größengrenze, zu wenig Platz, Bearer-Token abgewiesen.

Der Job ``backups.tick`` läuft hier direkt (der Scheduler ist in Tests aus).
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.exceptions import AppError
from app.models import (
    AuditLog,
    Folder,
    FolderShare,
    Page,
    PageShare,
    PageTag,
    ShareResponse,
    Tag,
    User,
    UserBackup,
)
from app.services import backups, packages, settings as settings_repo
from app.services.crypto import hash_password

ADMIN_EMAIL = "admin@example.com"
OLD_HTML = b"<h1>alte Version geheim-v1</h1>"
NEW_HTML = b"<h1>neue Version</h1>"
STYLE = b"h1{color:red}"

# Feste Feldlisten (Formatpflege): Wer hier etwas ändert, prüft,
# ob ``backup_format_version`` steigen muss.
PAGE_SHARE_FIELDS = {
    "type", "path", "name", "slug", "custom_slug", "is_public",
    "password_hash", "expires_at", "responses_mode",
}
FOLDER_SHARE_FIELDS = PAGE_SHARE_FIELDS - {"responses_mode"}
TAG_FIELDS = {"name", "color", "pages"}
PROFILE_FIELDS = {
    "theme_pref", "dashboard_sort", "show_previews", "sidebar_collapsed",
    "notify_transfers", "notify_expiry", "knowledge_enabled", "backup_interval", "backup_mode",
}
BACKUP_BLOCK_FIELDS = {
    "backup_format_version", "app_version", "git_commit", "alembic_revision",
    "instance", "created_at", "user_display_name", "files",
}


# --- Hilfen -------------------------------------------------------------------


def _now():
    return datetime.now(timezone.utc)


def _enable(db, **extra):
    settings_repo.set_value(db, "backups_enabled", True)
    for key, value in extra.items():
        settings_repo.set_value(db, key, value)
    db.commit()


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in entries.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _upload(client, title, *, folder_id=None, body=b"<h1>x</h1>", bundle=False):
    data = {"title": title, "is_public": "true"}
    if folder_id is not None:
        data["folder_id"] = str(folder_id)
    if bundle:
        file = ("b.zip", io.BytesIO(_zip({"index.html": body, "css/s.css": STYLE})), "application/zip")
    else:
        file = ("index.html", io.BytesIO(body), "text/html")
    r = client.post("/api/v1/pages", files={"file": file}, data=data)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _folder(client, name, parent_id=None):
    body = {"name": name} if parent_id is None else {"name": name, "parent_id": parent_id}
    r = client.post("/api/v1/folders", json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _request(client):
    return client.post("/api/v1/me/backups")


def _ready_backup(client) -> dict:
    r = _request(client)
    assert r.status_code == 202, r.text
    assert r.json()["data"]["status"] == "pending"
    assert backups.tick()["processed"] >= 1
    rows = client.get("/api/v1/me/backups").json()["data"]
    assert rows[0]["status"] == "ready", rows[0]
    return rows[0]


def _download(client, uid) -> bytes:
    r = client.get(f"/api/v1/me/backups/{uid}/download")
    assert r.status_code == 200, r.text
    return r.content


def _row(db, uid) -> UserBackup:
    db.expire_all()
    return db.execute(select(UserBackup).where(UserBackup.uuid == uuid.UUID(str(uid)))).scalar_one()


def _admin(db) -> User:
    return db.execute(select(User).where(User.email == ADMIN_EMAIL)).scalar_one()


def _all_keys(value) -> set[str]:
    keys: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            keys.add(k)
            keys |= _all_keys(v)
    elif isinstance(value, list):
        for v in value:
            keys |= _all_keys(v)
    return keys


# --- 1. Schalter aus ------------------------------------------------------------


def test_switch_off_all_endpoints_404_and_tick_idle(client, completed_setup, db):
    _upload(client, "Seite")
    assert settings_repo.get_scalar(db, "backups_enabled") is False
    some = uuid.uuid4()
    for method, url in (
        ("post", "/api/v1/me/backups"),
        ("get", "/api/v1/me/backups"),
        ("get", f"/api/v1/me/backups/{some}/download"),
        ("delete", f"/api/v1/me/backups/{some}"),
    ):
        r = getattr(client, method)(url)
        assert r.status_code == 404, (url, r.text)
        assert r.json()["error"]["code"] == "BACKUPS_DISABLED"

    # Eine offene Zeile (etwa von vor dem Abschalten) bleibt liegen.
    admin = _admin(db)
    db.add(UserBackup(user_id=admin.id, kind="export", status="pending", trigger="manual"))
    db.commit()
    assert backups.tick() == {"processed": 0}
    db.expire_all()
    assert db.execute(select(UserBackup.status)).scalar_one() == "pending"


def test_bearer_token_is_rejected(client, completed_setup, db):
    _enable(db)
    r = client.post(
        "/api/v1/api-tokens", json={"name": "t", "scopes": ["pages:read"], "expires_in_days": None}
    )
    assert r.status_code == 201, r.text
    token = r.json()["data"]["token"]
    client.cookies.delete("session")
    for method, url in (("post", "/api/v1/me/backups"), ("get", "/api/v1/me/backups")):
        r = getattr(client, method)(url, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 403, r.text


# --- 2. Inhalt der Sicherung ----------------------------------------------------


def _populate(client, db):
    """Konto mit Ordnern, Tags, Freigaben, Papierkorb, alter Version, Eingaben."""
    root = _folder(client, "Mathe")
    sub = _folder(client, "Brüche", root["id"])
    bundle = _upload(client, "Bruchrechnen", folder_id=sub["id"], bundle=True)
    quiz = _upload(client, "Quiz", body=OLD_HTML)
    r = client.post(
        f"/api/v1/pages/{quiz['id']}/upload",
        files={"file": ("index.html", io.BytesIO(NEW_HTML), "text/html")},
    )
    assert r.status_code == 200, r.text
    trashed = _upload(client, "Im Papierkorb", folder_id=root["id"])
    assert client.delete(f"/api/v1/pages/{trashed['id']}").status_code == 204
    gone_folder = _folder(client, "Weg-Ordner")
    _upload(client, "Im Weg-Ordner", folder_id=gone_folder["id"])

    admin = _admin(db)
    # Ordner samt Seite im Papierkorb (wie das selektive Löschen es setzt).
    db.get(Folder, gone_folder["id"]).deleted_at = _now()
    for p in db.execute(select(Page).where(Page.folder_id == gone_folder["id"])).scalars():
        p.deleted_at = _now()
    quiz_share = db.execute(select(PageShare).where(PageShare.page_id == quiz["id"])).scalar_one()
    quiz_share.is_public = False
    quiz_share.password_hash = hash_password("geheim-123")
    quiz_share.custom_slug = "mein-quiz"
    quiz_share.responses_mode = "collect"
    db.add(PageShare(
        page_id=quiz["id"], user_id=admin.id, name="Abgelaufen", slug="abgelaufen-slug-1",
        is_public=True, expires_at=_now() - timedelta(days=3),
    ))
    db.add(PageShare(
        page_id=quiz["id"], user_id=admin.id, name="Gelöscht", slug="geloescht-slug-1",
        is_public=True, deleted_at=_now(),
    ))
    db.add(FolderShare(
        folder_id=sub["id"], user_id=admin.id, name="Ordnerlink", slug="ordner-slug-1",
        is_public=True,
    ))
    tag = Tag(user_id=admin.id, name="Klasse 7", color="#ff0000")
    old_tag = Tag(user_id=admin.id, name="Alt", color="#00ff00", deleted_at=_now())
    db.add_all([tag, old_tag])
    db.flush()
    db.add(PageTag(page_id=bundle["id"], tag_id=tag.id))
    db.add(PageTag(page_id=quiz["id"], tag_id=tag.id))
    db.add(ShareResponse(
        share_id=quiz_share.id, code="SCHUELER-CODE-XY", state={"antwort": "geheime Eingabe"},
    ))
    admin.theme_pref = "dark"
    admin.dashboard_sort = "updated_desc"
    db.commit()
    return {"root": root, "sub": sub, "bundle": bundle, "quiz": quiz, "trashed": trashed}


def test_backup_content_is_complete_and_clean(client, completed_setup, db):
    _enable(db)
    _populate(client, db)
    info = _ready_backup(client)
    assert info["page_count"] == 2 and info["folder_count"] == 2
    blob = _download(client, info["uuid"])

    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        names = set(zf.namelist())
        manifest = json.loads(zf.read("manifest.json"))
        account_raw = zf.read(backups.ACCOUNT_JSON)
        contents = {n: zf.read(n) for n in names}

        # Gültiges Paket: der vorhandene Import-Planer akzeptiert es mit den
        # Zusatzdateien aus backup.files — und ohne sie nicht.
        plan = packages._plan_import(zf, extra_allowed=backups.extra_files(manifest))
        assert plan.page_count == 2
        with pytest.raises(AppError) as exc:
            packages._plan_import(zf)
        assert exc.value.detail["code"] == "PACKAGE_INVALID"

    assert manifest["format"] == "htmlshare-package" and manifest["format_version"] == 1
    block = manifest["backup"]
    assert set(block) == BACKUP_BLOCK_FIELDS
    assert block["backup_format_version"] == 1
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    head = ScriptDirectory.from_config(Config("alembic.ini")).get_current_head()
    assert block["alembic_revision"] == head
    assert block["instance"] == {"share_host": "share.example.org", "pages_host": "pages.example.org"}
    assert block["user_display_name"] == "Anna Admin"
    (entry,) = block["files"]
    assert entry == {
        "path": ".htmlshare/backup/account.json",
        "size": len(account_raw),
        "sha256": hashlib.sha256(account_raw).hexdigest(),
    }

    # Struktur: Ordner Mathe/Brüche/Bruchrechnen und Quiz auf oberster Ebene.
    paths = {i["path"] for i in manifest["items"]}
    assert paths == {"Mathe", "Quiz"}
    assert "Mathe/Brüche/Bruchrechnen/css/s.css" in names
    assert not any("Papierkorb" in n or "Weg-Ordner" in n for n in names)

    # Prüfsummen und Größen jeder Seitendatei.
    def walk(nodes):
        for node in nodes:
            if node["type"] == "folder":
                yield from walk(node["children"])
            else:
                yield node
    for page in walk(manifest["items"]):
        for f in page["files"]:
            data = contents[f"{page['path']}/{f['path']}"]
            assert len(data) == f["size"]
            assert hashlib.sha256(data).hexdigest() == f["sha256"]

    # Nur die aktive Version, keine Eingaben, keine Tokens.
    assert contents["Quiz/index.html"] == NEW_HTML
    everything = b"".join(contents.values())
    assert b"geheim-v1" not in everything
    assert b"SCHUELER-CODE-XY" not in everything and b"geheime Eingabe" not in everything
    assert b"sk_" not in everything

    account = json.loads(account_raw)
    assert set(account) == {"tags", "shares", "profile", "links", "knowledge"}
    assert account["links"] == {"folders": [], "items": []}  # Linksammlung ist hier leer
    assert account["knowledge"] == {"entries": []}  # Mein Wissen ebenso
    keys = _all_keys(account) | _all_keys(manifest)
    assert not keys & {"id", "page_id", "folder_id", "user_id", "share_id", "tag_id", "uuid"}

    (tag,) = account["tags"]
    assert set(tag) == TAG_FIELDS
    assert tag == {"name": "Klasse 7", "color": "#ff0000",
                   "pages": ["Mathe/Brüche/Bruchrechnen", "Quiz"]}

    by_name = {s["name"]: s for s in account["shares"]}
    assert "Gelöscht" not in by_name
    for s in account["shares"]:
        assert set(s) == (PAGE_SHARE_FIELDS if s["type"] == "page" else FOLDER_SHARE_FIELDS)
    folder_share = by_name["Ordnerlink"]
    assert folder_share["type"] == "folder" and folder_share["path"] == "Mathe/Brüche"
    quiz_shares = [s for s in account["shares"] if s["path"] == "Quiz"]
    private = next(s for s in quiz_shares if s["custom_slug"] == "mein-quiz")
    assert private["is_public"] is False
    assert private["password_hash"].startswith("$argon2id$")
    assert private["responses_mode"] == "collect"
    assert by_name["Abgelaufen"]["expires_at"] is not None
    assert any(s["path"] == "Mathe/Brüche/Bruchrechnen" for s in account["shares"])

    assert set(account["profile"]) == PROFILE_FIELDS
    assert account["profile"]["theme_pref"] == "dark"
    assert account["profile"]["dashboard_sort"] == "updated_desc"
    assert account["profile"]["backup_interval"] == "off"

    # Download vermerkt, Audit geschrieben.
    assert _row(db, info["uuid"]).downloaded_at is not None
    actions = set(db.execute(select(AuditLog.action)).scalars())
    assert {"backup.requested", "backup.created", "backup.downloaded"} <= actions


def test_normal_import_rejects_backup(client, completed_setup, db):
    _enable(db)
    _upload(client, "Seite")
    blob = _download(client, _ready_backup(client)["uuid"])
    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("s.htmlshare.zip", io.BytesIO(blob), "application/zip")},
    )
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "IS_BACKUP"


def test_orphan_page_of_trashed_folder_moves_to_top(client, completed_setup, db):
    _enable(db)
    folder = _folder(client, "Alt")
    page = _upload(client, "Gerettet", folder_id=folder["id"])
    row = db.get(Folder, folder["id"])
    row.deleted_at = _now()  # Ordner im Papierkorb, Seite lebt weiter
    db.commit()
    blob = _download(client, _ready_backup(client)["uuid"])
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert [i["path"] for i in manifest["items"]] == ["Gerettet"]
    assert db.get(Page, page["id"]).deleted_at is None


def test_empty_account_is_rejected(client, completed_setup, db):
    _enable(db)
    r = _request(client)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "BACKUP_EMPTY"


# --- 8. Grenzen -----------------------------------------------------------------


def test_one_open_per_user_daily_limit_and_only_newest_kept(client, completed_setup, db):
    _enable(db, backup_max_per_day=3)
    _upload(client, "Seite")

    first = _ready_backup(client)
    first_path = backups.file_path(_row(db, first["uuid"]))
    assert first_path.is_file()

    r = _request(client)
    assert r.status_code == 202
    r2 = _request(client)
    assert r2.status_code == 409 and r2.json()["error"]["code"] == "BACKUP_PENDING"
    backups.tick()

    rows = client.get("/api/v1/me/backups").json()["data"]
    assert [x["status"] for x in rows] == ["ready", "expired"]
    assert rows[1]["uuid"] == first["uuid"]
    assert not first_path.exists()

    _ready_backup(client)
    r = _request(client)
    assert r.status_code == 429, r.text
    assert r.json()["error"]["code"] == "BACKUP_LIMIT"
    ready = [x for x in client.get("/api/v1/me/backups").json()["data"] if x["status"] == "ready"]
    assert len(ready) == 1


def test_open_row_is_unique_in_database(client, completed_setup, db):
    from sqlalchemy.exc import IntegrityError

    admin = _admin(db)
    db.add(UserBackup(user_id=admin.id, kind="export", status="pending"))
    db.commit()
    db.add(UserBackup(user_id=admin.id, kind="export", status="running"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_delete_backup(client, completed_setup, db):
    _enable(db)
    _upload(client, "Seite")
    info = _ready_backup(client)
    path = backups.file_path(_row(db, info["uuid"]))
    assert client.delete(f"/api/v1/me/backups/{info['uuid']}").status_code == 204
    assert not path.exists()
    assert _row(db, info["uuid"]).status == "deleted"
    assert client.get("/api/v1/me/backups").json()["data"] == []
    assert client.get(f"/api/v1/me/backups/{info['uuid']}/download").status_code == 404

    # Läuft gerade: nicht löschbar.
    r = _request(client)
    row = _row(db, r.json()["data"]["uuid"])
    row.status = "running"
    db.commit()
    r = client.delete(f"/api/v1/me/backups/{row.uuid}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "BACKUP_RUNNING"


def test_size_limit(client, completed_setup, db, monkeypatch):
    _enable(db)
    admin = _admin(db)
    admin.storage_mb = 500
    db.commit()
    mb = 1024 * 1024
    assert backups.size_limit_bytes(db, admin) == 500 * mb + 50 * mb + 50 * mb
    settings_repo.set_value(db, "backup_max_mb", 100)
    db.commit()
    assert backups.size_limit_bytes(db, admin) == 100 * mb

    _upload(client, "Seite")
    # Vorab-Schätzung über der Grenze
    monkeypatch.setattr(backups, "size_limit_bytes", lambda _db, _u: 1)
    r = _request(client)
    backups.tick()
    row = _row(db, r.json()["data"]["uuid"])
    assert row.status == "failed" and "zu groß" in row.error
    assert not backups.file_path(row).exists()

    # Grenze erst beim Packen gerissen (Schätzung zu niedrig)
    monkeypatch.setattr(backups.storage, "pages_used_bytes", lambda _db, _uid: 0)
    r = _request(client)
    backups.tick()
    row = _row(db, r.json()["data"]["uuid"])
    assert row.status == "failed" and "zu groß" in row.error
    assert not backups.file_path(row).exists()
    assert not any(backups.backup_dir().glob(f".{row.uuid}*"))


def test_disk_space_precheck(client, completed_setup, db, monkeypatch):
    _enable(db)
    _upload(client, "Seite")
    monkeypatch.setattr(backups, "disk_free_bytes", lambda: 0)
    r = _request(client)
    backups.tick()
    row = _row(db, r.json()["data"]["uuid"])
    assert row.status == "failed"
    assert row.error == backups.MSG_NO_SPACE
    assert not backups.file_path(row).exists()
    listed = client.get("/api/v1/me/backups").json()["data"][0]
    assert listed["error"] == backups.MSG_NO_SPACE
    assert "backup.failed" in set(db.execute(select(AuditLog.action)).scalars())


# --- 9. Fremde UUID ------------------------------------------------------------------


def test_foreign_uuid_is_404(client, completed_setup, db, make_teacher):
    _enable(db)
    _upload(client, "Seite")
    info = _ready_backup(client)
    teacher, _ = make_teacher()
    for method, url in (
        ("get", f"/api/v1/me/backups/{info['uuid']}/download"),
        ("delete", f"/api/v1/me/backups/{info['uuid']}"),
        ("get", f"/api/v1/me/backups/{uuid.uuid4()}/download"),
        ("get", "/api/v1/me/backups/kein-uuid/download"),
    ):
        r = getattr(teacher, method)(url)
        assert r.status_code == 404, (url, r.text)
    assert teacher.get("/api/v1/me/backups").json()["data"] == []
    assert _row(db, info["uuid"]).status == "ready"


# --- 10. Aufräumen ----------------------------------------------------------------------


def test_cleanup(client, completed_setup, db, make_teacher):
    _enable(db)
    _upload(client, "Seite")
    expired = _ready_backup(client)
    expired_row = _row(db, expired["uuid"])
    expired_path = backups.file_path(expired_row)
    expired_row.expires_at = _now() - timedelta(minutes=1)

    admin = _admin(db)
    stuck = UserBackup(user_id=admin.id, kind="export", status="running",
                       started_at=_now() - timedelta(hours=7))
    old = UserBackup(user_id=admin.id, kind="export", status="failed",
                     created_at=_now() - timedelta(days=backups.HISTORY_DAYS + 1))
    db.add_all([stuck, old])
    db.commit()

    teacher, teacher_id = make_teacher()
    _upload(teacher, "Lehrkraft-Seite")
    t_info = _ready_backup(teacher)
    t_path = backups.file_path(_row(db, t_info["uuid"]))
    teacher_user = db.get(User, teacher_id)
    teacher_user.is_active = False
    db.commit()

    backups.backup_dir().mkdir(parents=True, exist_ok=True)
    orphan = backups.backup_dir() / f"{uuid.uuid4()}.zip"
    orphan.write_bytes(b"x")
    fresh_orphan = backups.backup_dir() / f"{uuid.uuid4()}.zip"
    fresh_orphan.write_bytes(b"x")
    hour_ago = (_now() - timedelta(hours=2)).timestamp()
    os.utime(orphan, (hour_ago, hour_ago))

    counts = backups.cleanup(db)
    db.commit()
    assert counts["backups_expired"] == 1
    assert counts["backups_stuck_failed"] == 1
    assert counts["backups_user_gone"] == 1
    assert counts["backups_history_deleted"] == 1
    assert counts["backup_files_deleted"] >= 3

    assert _row(db, expired["uuid"]).status == "expired"
    assert not expired_path.exists()
    db.expire_all()
    assert db.get(UserBackup, stuck.id).status == "failed"
    assert db.get(UserBackup, old.id) is None
    assert db.execute(
        select(UserBackup).where(UserBackup.user_id == teacher_id)
    ).first() is None
    assert not t_path.exists()
    assert not orphan.exists()
    assert fresh_orphan.exists()  # zu jung: könnte gerade entstehen
    fresh_orphan.unlink()


def test_run_cleanup_includes_backups(client, completed_setup, db):
    from app.services.cleanup import run_cleanup

    counts = run_cleanup()
    assert "backups_expired" in counts and "backup_files_deleted" in counts


# --- Admin ----------------------------------------------------------------------------


def test_admin_settings_roundtrip_and_validation(client, completed_setup, db):
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["backups_enabled"] is False
    assert data["backup_retention_days"] == 7
    assert data["backup_max_mb"] == 0
    assert data["backup_max_per_day"] == 3
    assert data["backup_reminders_enabled"] is False
    assert data["backup_open_jobs"] == 0

    r = client.put("/api/v1/admin/settings", json={
        "backups_enabled": True, "backup_retention_days": 14, "backup_max_mb": 800,
        "backup_max_per_day": 5, "backup_reminders_enabled": True,
    })
    assert r.status_code == 204, r.text
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["backups_enabled"] is True
    assert (data["backup_retention_days"], data["backup_max_mb"], data["backup_max_per_day"]) == (14, 800, 5)
    assert data["backup_reminders_enabled"] is True

    for field, bad in (
        ("backup_retention_days", 0), ("backup_retention_days", 31),
        ("backup_max_mb", -1), ("backup_max_mb", 10241),
        ("backup_max_per_day", 0), ("backup_max_per_day", 21),
    ):
        r = client.put("/api/v1/admin/settings", json={field: bad})
        assert r.status_code == 422, (field, bad, r.text)
        assert r.json()["error"]["field"] == field

    _upload(client, "Seite")
    assert _request(client).status_code == 202
    assert client.get("/api/v1/admin/settings").json()["data"]["backup_open_jobs"] == 1


def test_admin_settings_page_has_card(client, completed_setup):
    html = client.get("/admin/system").text
    assert "Sicherungen" in html
    assert 'id="backupsOn"' in html


# --- 13. Migration ----------------------------------------------------------------------


def test_migration_0026_down_and_up():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    user_cols = {"backup_interval", "backup_mode", "backup_last_notified_at"}
    command.downgrade(cfg, "0025")
    try:
        assert "user_backups" not in inspect(engine).get_table_names()
        assert not user_cols & columns("users")
    finally:
        command.upgrade(cfg, "head")
    assert "user_backups" in inspect(engine).get_table_names()
    assert user_cols <= columns("users")
