"""Sicherung je Konto, Etappe 3: Sicherung einspielen.

Dazu: Probelauf ohne Nebenwirkungen, zweites Einspielen → 409,
Linkliste als CSV, Streaming-Grenze (nichts bleibt liegen), Schalter
„Sicherungen zählen gegen das Kontingent“ in beiden Stellungen, Aufräumen
der Importe und die Profil-Karte.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import stat
import uuid
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from app.exceptions import AppError
from app.models import (
    AuditLog,
    Folder,
    FolderShare,
    Page,
    PageShare,
    PageTag,
    PageVersion,
    Tag,
    User,
    UserBackup,
)
from app.services import backups, settings as settings_repo, storage
from app.tests.test_backups import (
    NEW_HTML,
    STYLE,
    _admin,
    _download,
    _enable,
    _folder,
    _populate,
    _ready_backup,
    _upload,
)

IMPORT = "/api/v1/me/backups/import"


# --- Hilfen -------------------------------------------------------------------


def _now():
    return datetime.now(timezone.utc)


def _backup_blob(client) -> bytes:
    return _download(client, _ready_backup(client)["uuid"])


def _send(client, blob: bytes, name: str = "Sicherung.htmlshare.zip"):
    return client.post(IMPORT, files={"file": (name, io.BytesIO(blob), "application/zip")})


def _uploaded(client, blob: bytes) -> str:
    r = _send(client, blob)
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["status"] == "pending"
    return data["uuid"]


def _preview(client, uid):
    return client.get(f"{IMPORT}/{uid}/preview")


def _apply(client, uid, **body):
    return client.post(f"{IMPORT}/{uid}/apply", json=body)


def _row(db, uid) -> UserBackup:
    db.expire_all()
    return db.execute(select(UserBackup).where(UserBackup.uuid == uuid.UUID(str(uid)))).scalar_one()


def _counts(db) -> dict:
    db.expire_all()
    return {
        model.__name__: db.execute(select(func.count()).select_from(model)).scalar_one()
        for model in (Page, Folder, PageShare, FolderShare, Tag, PageTag, PageVersion)
    }


def _manifest(blob: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return json.loads(zf.read("manifest.json"))


def _account(blob: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return json.loads(zf.read(backups.ACCOUNT_JSON))


def _rebuild(blob: bytes, *, manifest=None, account=None, add=None, replace=None,
             drop=(), extra_infos=()) -> bytes:
    """Sicherung gezielt verändern; eine neue ``account.json`` bekommt passende Prüfwerte."""
    if account is not None:
        raw = json.dumps(account).encode("utf-8")
        manifest = manifest or _manifest(blob)
        manifest["backup"]["files"] = [{
            "path": backups.ACCOUNT_JSON, "size": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
        }]
        replace = {**(replace or {}), backups.ACCOUNT_JSON: raw}
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if info.filename in drop:
                continue
            if info.filename == "manifest.json" and manifest is not None:
                dst.writestr("manifest.json", json.dumps(manifest))
            elif replace and info.filename in replace:
                dst.writestr(info.filename, replace[info.filename])
            else:
                dst.writestr(info, src.read(info))
        for name, content in (add or {}).items():
            dst.writestr(name, content)
        for info, content in extra_infos:
            dst.writestr(info, content)
    return out.getvalue()


def _backup_files() -> set[str]:
    target = backups.backup_dir()
    return {p.name for p in target.iterdir()} if target.is_dir() else set()


def _free_admin_slugs(db):
    """Freigaben der Quelle löschen, damit ihre Slugs frei sind."""
    for model in (PageShare, FolderShare):
        for share in db.execute(select(model)).scalars():
            share.deleted_at = _now()
    db.commit()


def _audit(db, action):
    db.expire_all()
    return db.execute(select(AuditLog).where(AuditLog.action == action)).scalars().all()


# --- Schalter, Eigentum, Dashboard-Import --------------------------------------


def test_switch_off_import_endpoints_404(client, completed_setup):
    some = uuid.uuid4()
    for method, url, kwargs in (
        ("post", IMPORT, {"files": {"file": ("a.zip", io.BytesIO(b"x"), "application/zip")}}),
        ("get", f"{IMPORT}/{some}/preview", {}),
        ("post", f"{IMPORT}/{some}/apply", {"json": {}}),
        ("get", f"{IMPORT}/{some}/links.csv", {}),
    ):
        r = getattr(client, method)(url, **kwargs)
        assert r.status_code == 404, (url, r.text)
        assert r.json()["error"]["code"] == "BACKUPS_DISABLED"


def test_dashboard_import_rejects_backup_with_is_backup(client, completed_setup, db):
    """Der normale Paket-Import erkennt eine Sicherung."""
    _enable(db)
    _populate(client, db)
    blob = _backup_blob(client)
    before = _counts(db)
    r = client.post(
        "/api/v1/imports/zip",
        files={"file": ("Sicherung.htmlshare.zip", io.BytesIO(blob), "application/zip")},
    )
    assert r.status_code == 422, r.text
    err = r.json()["error"]
    assert err["code"] == "IS_BACKUP"
    assert "/profil#sicherung" in err["message"]
    assert _counts(db) == before


def test_foreign_uuid_is_404(client, make_teacher, db):
    _enable(db)
    _upload(client, "Seite")
    uid = _uploaded(client, _backup_blob(client))
    other, _ = make_teacher()
    assert _preview(other, uid).status_code == 404
    assert _apply(other, uid).status_code == 404
    assert other.get(f"{IMPORT}/{uid}/links.csv").status_code == 404
    assert _preview(client, "kein-uuid").status_code == 404
    assert _row(db, uid).status == "pending"


def test_upload_rejects_plain_package_and_replaces_pending(client, completed_setup, db):
    _enable(db)
    page = _upload(client, "Seite")
    package = client.get(f"/api/v1/pages/{page['id']}/export").content
    r = _send(client, package)
    assert r.status_code == 422 and r.json()["error"]["code"] == "BACKUP_INVALID"

    blob = _backup_blob(client)
    first = _uploaded(client, blob)
    second = _uploaded(client, blob)
    assert _row(db, first).status == "deleted"
    assert _row(db, second).status == "pending"
    assert not backups.file_path(_row(db, first)).exists()
    assert backups.file_path(_row(db, second)).is_file()


# --- Probelauf ------------------------------------------------------------------


def test_preview_has_no_side_effects(client, completed_setup, db):
    _enable(db)
    _populate(client, db)
    blob = _backup_blob(client)
    uid = _uploaded(client, blob)
    before = _counts(db)
    admin = _admin(db)
    theme = admin.theme_pref

    r = _preview(client, uid)
    assert r.status_code == 200, r.text
    p = r.json()["data"]
    assert p["page_count"] == 2 and p["folder_count"] == 2
    assert p["unpacked_bytes"] > 0
    assert p["account_has_pages"] is True and p["root_allowed"] is False
    # Dieselbe Instanz: alle Slugs sind belegt, der Custom-Slug entfällt.
    # Standard (Bruchrechnen), privat mit Custom-Slug und abgelaufen (Quiz), Ordnerlink
    assert p["share_count"] == len(p["shares"]) == 4
    assert p["slug_changes"] == 4
    assert p["custom_slugs_dropped"] == 1
    assert p["responses_forced_off"] == 1  # Eingaben sind hier aus
    assert p["hints"] == []
    assert p["tags"] == {"total": 1, "merged": 1, "new": 0}
    assert p["source"]["share_host"] == "share.example.org"
    assert p["source"]["backup_format_version"] == 1
    assert p["quota"]["fits"] is True
    assert p["quota"]["after_bytes"] == p["quota"]["used_bytes"] + p["unpacked_bytes"]
    assert p["profile"]["theme_pref"] == "dark"

    # Nichts geschrieben, Zeile unverändert, Datei liegt noch.
    assert _counts(db) == before
    row = _row(db, uid)
    assert row.status == "pending"
    assert backups.file_path(row).is_file()
    db.expire_all()
    assert _admin(db).theme_pref == theme
    (entry,) = _audit(db, "backup.import_previewed")
    assert entry.payload["format_version"] == 1
    # Ein zweiter Probelauf geht genauso.
    assert _preview(client, uid).json()["data"]["page_count"] == 2


# --- Round-Trip auf derselben Instanz, Modus folder -----------------------


def test_roundtrip_same_instance_folder_mode(client, pages_client, completed_setup, db):
    _enable(db)
    src = _populate(client, db)
    blob = _backup_blob(client)
    old_shares = {
        s.slug for s in db.execute(select(PageShare).where(PageShare.deleted_at.is_(None))).scalars()
    }
    uid = _uploaded(client, blob)

    r = _apply(client, uid)
    assert r.status_code == 200, r.text
    res = r.json()["data"]
    assert res["mode"] == "folder"
    assert res["pages_created"] == 2
    assert res["folders_created"] == 3  # Wiederhergestellt + Mathe + Brüche
    assert res["tags_created"] == 0 and res["tags_merged"] == 1
    assert res["shares_created"] == 4 and res["slug_changes"] == 4
    assert res["custom_slugs_dropped"] == 1

    db.expire_all()
    target = db.get(Folder, res["target_folder_id"])
    assert target.name == f"Wiederhergestellt am {datetime.now().strftime('%d.%m.%Y')}"
    assert target.parent_id is None
    mathe = db.execute(select(Folder).where(Folder.parent_id == target.id)).scalar_one()
    assert mathe.name == "Mathe"
    brueche = db.execute(select(Folder).where(Folder.parent_id == mathe.id)).scalar_one()
    assert brueche.name == "Brüche"
    bundle = db.execute(select(Page).where(Page.folder_id == brueche.id)).scalar_one()
    quiz = db.execute(
        select(Page).where(Page.folder_id == target.id, Page.title == "Quiz")
    ).scalar_one()

    # Inhalte und Prüfsummen gleich, nur die aktive Version.
    vdir = storage.UPLOAD_ROOT / str(bundle.uuid) / "v1"
    assert (vdir / "css" / "s.css").read_bytes() == STYLE
    assert (storage.UPLOAD_ROOT / str(quiz.uuid) / "v1" / "index.html").read_bytes() == NEW_HTML
    version = db.execute(select(PageVersion).where(PageVersion.page_id == quiz.id)).scalar_one()
    assert version.source == "import"
    assert version.note.startswith("Aus Sicherung vom ")
    assert version.note.endswith("share.example.org")

    # Tags nach Namen zusammengeführt.
    tag = db.execute(select(Tag).where(Tag.name == "Klasse 7")).scalar_one()
    tagged = set(db.execute(select(PageTag.page_id).where(PageTag.tag_id == tag.id)).scalars())
    assert {bundle.id, quiz.id, src["bundle"]["id"], src["quiz"]["id"]} == tagged

    # Freigaben: neue Slugs, Sichtbarkeit und Passwort wie vorher, keine Standard-Freigabe extra.
    quiz_shares = db.execute(select(PageShare).where(PageShare.page_id == quiz.id)).scalars().all()
    assert {s.name for s in quiz_shares} == {"Standard", "Abgelaufen"}
    private = next(s for s in quiz_shares if s.name == "Standard")
    assert private.is_public is False and private.custom_slug is None
    assert private.password_hash.startswith("$argon2id$")
    assert private.responses_mode == "off"  # Eingaben sind hier aus
    assert private.slug not in old_shares
    expired = next(s for s in quiz_shares if s.name == "Abgelaufen")
    assert expired.expires_at < _now()
    assert db.execute(
        select(FolderShare).where(FolderShare.folder_id == brueche.id)
    ).scalar_one().name == "Ordnerlink"

    # Passwort-Login funktioniert mit dem übernommenen Hash.
    r = pages_client.post(f"/p/{private.slug}/unlock", data={"password": "falsch"},
                          follow_redirects=False)
    assert r.status_code == 401
    r = pages_client.post(f"/p/{private.slug}/unlock", data={"password": "geheim-123"},
                          follow_redirects=False)
    assert r.status_code == 303

    # Linkliste: alter Link → neuer Link.
    by_old = {link["old_url"]: link for link in res["links"]}
    link = by_old["https://pages.example.org/p/mein-quiz"]
    assert link["new_url"] == f"https://pages.example.org/p/{private.slug}"
    assert link["slug_changed"] is True and link["custom_slug_dropped"] is True
    assert any(link["new_url"].startswith("https://pages.example.org/f/") for link in res["links"])

    row = _row(db, uid)
    assert row.status == "applied" and row.page_count == 2
    assert not backups.file_path(row).exists()
    assert backups.links_path(row).is_file()
    (entry,) = _audit(db, "backup.imported")
    assert entry.payload["source_host"] == "share.example.org"
    assert entry.payload["format_version"] == 1
    assert entry.payload["slug_changes"] == 4


def test_apply_twice_is_409_and_links_csv(client, completed_setup, db):
    _enable(db)
    _populate(client, db)
    uid = _uploaded(client, _backup_blob(client))
    first = _apply(client, uid)
    assert first.status_code == 200, first.text
    before = _counts(db)

    r = _apply(client, uid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "BACKUP_IMPORT_DONE"
    r = _preview(client, uid)
    assert r.status_code == 409
    assert _counts(db) == before

    r = client.get(f"{IMPORT}/{uid}/links.csv")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("\ufeff")
    lines = text.lstrip("\ufeff").strip().split("\r\n")
    assert lines[0] == "typ;pfad;name;alter_link;neuer_link;slug_geaendert"
    assert len(lines) == 1 + len(first.json()["data"]["links"])
    assert any("https://pages.example.org/p/mein-quiz" in line for line in lines)


def test_links_csv_neutralizes_formulas(client, completed_setup, db):
    _enable(db)
    page = _upload(client, "Seite")
    share = db.execute(select(PageShare).where(PageShare.page_id == page["id"])).scalar_one()
    share.name = "=HYPERLINK(\"x\")"
    db.commit()
    uid = _uploaded(client, _backup_blob(client))
    assert _apply(client, uid).status_code == 200
    text = client.get(f"{IMPORT}/{uid}/links.csv").content.decode("utf-8")
    assert "'=HYPERLINK" in text and ';=HYPERLINK' not in text and ';"=HYPERLINK' not in text


# --- Leeres zweites Konto, Modus root --------------------------------------


def test_root_mode_into_empty_account_keeps_free_slugs(client, make_teacher, db):
    _enable(db)
    _populate(client, db)
    blob = _backup_blob(client)
    expected_slugs = {s["slug"] for s in _account(blob)["shares"]}
    _free_admin_slugs(db)
    other, other_id = make_teacher()

    uid = _uploaded(other, blob)
    p = _preview(other, uid).json()["data"]
    assert p["root_allowed"] is True and p["account_has_pages"] is False
    assert p["slug_changes"] == 0 and p["custom_slugs_dropped"] == 0
    assert p["tags"] == {"total": 1, "merged": 0, "new": 1}

    r = _apply(other, uid, mode="root", apply_profile=True)
    assert r.status_code == 200, r.text
    res = r.json()["data"]
    assert res["target_folder_id"] is None and res["slug_changes"] == 0
    assert set(res["profile_applied"]) >= {"theme_pref", "dashboard_sort"}

    db.expire_all()
    pages = db.execute(select(Page).where(Page.user_id == other_id)).scalars().all()
    assert {p.title for p in pages} == {"Bruchrechnen", "Quiz"}
    quiz = next(p for p in pages if p.title == "Quiz")
    assert quiz.folder_id is None
    mathe = db.execute(
        select(Folder).where(Folder.user_id == other_id, Folder.parent_id.is_(None))
    ).scalar_one()
    assert mathe.name == "Mathe"
    slugs = {s.slug for s in db.execute(select(PageShare).where(PageShare.user_id == other_id)).scalars()}
    slugs |= {s.slug for s in db.execute(select(FolderShare).where(FolderShare.user_id == other_id)).scalars()}
    assert slugs == expected_slugs
    assert db.execute(
        select(PageShare.custom_slug).where(PageShare.user_id == other_id, PageShare.custom_slug.is_not(None))
    ).scalar_one() == "mein-quiz"
    assert db.execute(select(Tag).where(Tag.user_id == other_id)).scalar_one().name == "Klasse 7"
    teacher = db.get(User, other_id)
    assert teacher.theme_pref == "dark" and teacher.dashboard_sort == "updated_desc"

    # Jetzt hat das Konto Seiten: root → 409, die Datei bleibt zum erneuten Versuch.
    again = _uploaded(other, blob)
    assert _preview(other, again).json()["data"]["root_allowed"] is False
    r = _apply(other, again, mode="root")
    assert r.status_code == 409 and r.json()["error"]["code"] == "BACKUP_ROOT_NOT_EMPTY"
    row = _row(db, again)
    assert row.status == "pending" and backups.file_path(row).is_file()
    assert _audit(db, "backup.import_failed")


def test_profile_not_applied_without_checkbox(client, make_teacher, db):
    _enable(db)
    _populate(client, db)
    blob = _backup_blob(client)
    other, other_id = make_teacher()
    uid = _uploaded(other, blob)
    res = _apply(other, uid).json()["data"]
    assert res["profile_applied"] == []
    db.expire_all()
    assert db.get(User, other_id).theme_pref != "dark"


# --- Kontingent reicht nicht ----------------------------------------------


def test_quota_too_small_preview_shows_it_apply_413(client, make_teacher, db):
    _enable(db)
    _populate(client, db)
    blob = _backup_blob(client)
    other, other_id = make_teacher()
    db.get(User, other_id).storage_mb = 0
    db.commit()
    uid = _uploaded(other, blob)
    p = _preview(other, uid).json()["data"]
    assert p["quota"]["fits"] is False and p["quota"]["quota_bytes"] == 0

    before = _counts(db)
    dirs = set(os.listdir(storage.UPLOAD_ROOT))
    r = _apply(other, uid)
    assert r.status_code == 413 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert _counts(db) == before
    assert set(os.listdir(storage.UPLOAD_ROOT)) == dirs
    assert _row(db, uid).status == "pending"


# --- Bösartige ZIPs ----------------------------------------------------------


def _quiz_files(manifest):
    return next(i for i in manifest["items"] if i["path"] == "Quiz")["files"]


def _bad_traversal(blob):
    m = _manifest(blob)
    _quiz_files(m)[0]["path"] = "../../etc/x"
    return _rebuild(blob, manifest=m)


def _bad_absolute(blob):
    m = _manifest(blob)
    next(i for i in m["items"] if i["path"] == "Quiz")["path"] = "/Quiz"
    return _rebuild(blob, manifest=m)


def _bad_symlink(blob):
    info = zipfile.ZipInfo("Quiz/link")
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return _rebuild(blob, extra_infos=[(info, "/etc/passwd")])


def _bad_extra_file(blob):
    return _rebuild(blob, add={"Quiz/evil.js": b"alert(1)"})


def _bad_size(blob):
    m = _manifest(blob)
    _quiz_files(m)[0]["size"] += 1
    return _rebuild(blob, manifest=m)


def _bad_account_checksum(blob):
    # Gleiche Länge, anderer Inhalt: nur die Prüfsumme kann es merken.
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        raw = zf.read(backups.ACCOUNT_JSON)
    tampered = raw.replace(b"\n  ", b"\n\t ", 1)
    assert tampered != raw and len(tampered) == len(raw)
    return _rebuild(blob, replace={backups.ACCOUNT_JSON: tampered})


def _bad_ratio(blob):
    return _rebuild(blob, add={"Quiz/nullen.bin": b"\0" * (2 * 1024 * 1024)})


def _bad_account_size(blob):
    m = _manifest(blob)
    m["backup"]["files"][0]["size"] = 6 * 1024 * 1024
    return _rebuild(blob, manifest=m)


def _bad_missing_path(blob):
    account = _account(blob)
    account["shares"][0]["path"] = "Gibt/es/nicht"
    return _rebuild(blob, account=account)


def _bad_tag_path(blob):
    account = _account(blob)
    account["tags"][0]["pages"].append("Nicht/da")
    return _rebuild(blob, account=account)


def _bad_password_hash(blob):
    account = _account(blob)
    share = next(s for s in account["shares"] if s["password_hash"])
    share["password_hash"] = "$2b$12$abcdefghijklmnopqrstuuMHtbQ0Fv7pQq6kS1vYyL6yq6b6Q1R5e"
    return _rebuild(blob, account=account)


def _bad_plain_password(blob):
    account = _account(blob)
    account["shares"][0]["password_hash"] = "geheim-123"
    return _rebuild(blob, account=account)


def _bad_slug(blob):
    account = _account(blob)
    account["shares"][0]["slug"] = "../admin"
    return _rebuild(blob, account=account)


def _bad_account_type(blob):
    account = _account(blob)
    account["shares"][0]["is_public"] = "ja"
    return _rebuild(blob, account=account)


def _bad_too_many_shares(blob):
    account = _account(blob)
    base = next(s for s in account["shares"] if s["path"] == "Quiz")
    for i in range(21):
        account["shares"].append({**base, "slug": f"viele-{i}", "custom_slug": None})
    return _rebuild(blob, account=account)


def _bad_entry_count(blob):
    infos = []
    for i in range(30):
        infos.append((zipfile.ZipInfo(f"leer{i}/"), b""))
    return _rebuild(blob, extra_infos=infos)


def _bad_extra_backup_file(blob):
    m = _manifest(blob)
    m["backup"]["files"].append({"path": ".htmlshare/backup/mehr.json", "size": 2, "sha256": "0" * 64})
    return _rebuild(blob, manifest=m, add={".htmlshare/backup/mehr.json": b"{}"})


@pytest.mark.parametrize(
    "mutate, code",
    [
        (_bad_traversal, "PACKAGE_INVALID"),
        (_bad_absolute, "PACKAGE_INVALID"),
        (_bad_symlink, "PACKAGE_INVALID"),
        (_bad_extra_file, "PACKAGE_INVALID"),
        (_bad_size, "PACKAGE_INVALID"),
        (_bad_account_checksum, "BACKUP_INVALID"),
        (_bad_ratio, "BACKUP_INVALID"),
        (_bad_account_size, "BACKUP_INVALID"),
        (_bad_missing_path, "BACKUP_INVALID"),
        (_bad_tag_path, "BACKUP_INVALID"),
        (_bad_password_hash, "BACKUP_INVALID"),
        (_bad_plain_password, "BACKUP_INVALID"),
        (_bad_slug, "BACKUP_INVALID"),
        (_bad_account_type, "BACKUP_INVALID"),
        (_bad_too_many_shares, "BACKUP_INVALID"),
        (_bad_entry_count, "BACKUP_INVALID"),
        (_bad_extra_backup_file, "BACKUP_INVALID"),
    ],
    ids=lambda v: getattr(v, "__name__", v),
)
def test_malicious_backups_rejected(client, completed_setup, db, mutate, code):
    _enable(db)
    _populate(client, db)
    blob = mutate(_backup_blob(client))
    uid = _uploaded(client, blob)
    before = _counts(db)
    r = _preview(client, uid)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == code
    r = _apply(client, uid)
    assert r.status_code == 422 and r.json()["error"]["code"] == code
    assert _counts(db) == before
    row = _row(db, uid)
    assert row.status == "failed" and row.error
    assert not backups.file_path(row).exists()
    assert _audit(db, "backup.import_failed")


def test_checksum_mismatch_in_page_file_rolls_back(client, completed_setup, db):
    """Falsche SHA-256 einer Seitendatei fällt erst beim Entpacken auf: nichts bleibt."""
    _enable(db)
    _populate(client, db)
    blob = _backup_blob(client)
    tampered = _rebuild(blob, replace={"Mathe/Brüche/Bruchrechnen/css/s.css": b"h1{color:blu}"})
    uid = _uploaded(client, tampered)
    assert _preview(client, uid).status_code == 200
    before = _counts(db)
    dirs = set(os.listdir(storage.UPLOAD_ROOT))
    r = _apply(client, uid)
    assert r.status_code == 422 and r.json()["error"]["code"] == "PACKAGE_INVALID"
    assert _counts(db) == before
    assert set(os.listdir(storage.UPLOAD_ROOT)) == dirs
    assert _row(db, uid).status == "failed"


# --- Format-Version und Revision ---------------------------------------------


def test_newer_format_version_rejected_with_text(client, completed_setup, db):
    _enable(db)
    _upload(client, "Seite")
    blob = _backup_blob(client)
    m = _manifest(blob)
    m["backup"]["backup_format_version"] = 99
    m["backup"]["app_version"] = "9.9.9"
    uid = _uploaded(client, _rebuild(blob, manifest=m))
    r = _preview(client, uid)
    assert r.status_code == 409, r.text
    err = r.json()["error"]
    assert err["code"] == "BACKUP_VERSION_UNSUPPORTED"
    assert "neueren Version von HTMLShare (9.9.9)" in err["message"]
    assert "Bitte nach dem nächsten Update erneut versuchen." in err["message"]


def test_other_revision_and_instance_only_hints(client, completed_setup, db):
    _enable(db)
    _populate(client, db)
    blob = _backup_blob(client)
    m = _manifest(blob)
    m["backup"]["alembic_revision"] = "0001"
    m["backup"]["instance"] = {"share_host": "share.example.net", "pages_host": "public.example.net"}
    uid = _uploaded(client, _rebuild(blob, manifest=m))
    p = _preview(client, uid).json()["data"]
    texts = " ".join(h["text"] for h in p["hints"])
    assert "anderen Instanz (share.example.net)" in texts
    assert "anderen Datenbankstand (0001" in texts
    assert all(h["level"] in ("warning", "info") for h in p["hints"])

    r = _apply(client, uid)
    assert r.status_code == 200, r.text
    links = r.json()["data"]["links"]
    assert links and all(link["old_url"].startswith("https://public.example.net/") for link in links)
    assert all(link["new_url"].startswith("https://pages.example.org/") for link in links)
    (entry,) = _audit(db, "backup.imported")
    assert entry.payload["source_host"] == "share.example.net"


# --- Streaming-Grenze ---------------------------------------------------------------


def test_upload_over_limit_by_content_length(client, completed_setup, db):
    _enable(db, backup_max_mb=1)
    before = _backup_files()
    r = _send(client, os.urandom(3 * 1024 * 1024))
    assert r.status_code == 413, r.text
    assert r.json()["error"]["code"] == "BACKUP_TOO_LARGE"
    assert _backup_files() == before
    assert db.execute(select(func.count()).select_from(UserBackup)).scalar_one() == 0


def test_upload_over_limit_while_streaming(client, completed_setup, db, monkeypatch):
    """Content-Length passt noch (Rahmen-Zuschlag), der Datenstrom nicht: abbrechen, nichts liegt."""
    from app.services import backup_import

    _enable(db, backup_max_mb=1)
    seen = []
    real = backup_import.store_upload

    async def spy(*args, **kwargs):
        seen.append(True)
        return await real(*args, **kwargs)

    monkeypatch.setattr(backup_import, "store_upload", spy)
    before = _backup_files()
    r = _send(client, os.urandom(1024 * 1024 + 300 * 1024))
    assert r.status_code == 413, r.text
    assert r.json()["error"]["code"] == "BACKUP_TOO_LARGE"
    assert seen, "die Grenze muss beim Schreiben greifen, nicht schon am Header"
    assert _backup_files() == before
    assert db.execute(select(func.count()).select_from(UserBackup)).scalar_one() == 0


def test_upload_limit_follows_quota_not_max_import_mb(client, completed_setup, db):
    from app.services import backup_import
    from app.deps import CurrentUser

    _enable(db)
    admin = _admin(db)
    admin.storage_mb = 1000
    db.commit()
    limit = backup_import.upload_limit_bytes(db, CurrentUser(user=admin, auth_method="session"))
    assert limit == 1000 * 1024 * 1024 + 100 * 1024 * 1024 + 50 * 1024 * 1024


# --- Schalter: Sicherungen zählen gegen das Kontingent -------------------------------


def test_backups_count_toward_quota_toggle(client, completed_setup, db):
    _enable(db)
    _upload(client, "Seite", body=b"<h1>" + b"x" * 5000 + b"</h1>")
    info = _ready_backup(client)
    admin = _admin(db)
    pages = storage.pages_used_bytes(db, admin.id)
    assert pages > 0

    # Aus (Standard): nur die Seiten.
    assert settings_repo.get_scalar(db, "backups_count_toward_quota") is False
    assert storage.storage_used_bytes(db, admin.id) == pages
    stats_off = client.get("/api/v1/admin/stats").json()["data"]["total_storage_bytes"]
    assert stats_off == pages

    # An: fertige Sicherung und hochgeladene, noch nicht eingespielte zählen mit.
    r = client.put("/api/v1/admin/settings", json={"backups_count_toward_quota": True})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["backups_count_toward_quota"] is True
    db.expire_all()
    assert storage.storage_used_bytes(db, admin.id) == pages + info["size_bytes"]
    uid = _uploaded(client, _download(client, info["uuid"]))
    upload_size = _row(db, uid).size_bytes
    assert storage.storage_used_bytes(db, admin.id) == pages + info["size_bytes"] + upload_size
    stats_on = client.get("/api/v1/admin/stats").json()["data"]["total_storage_bytes"]
    assert stats_on == pages + info["size_bytes"] + upload_size

    # Die Prüfung des Kontingents sieht es: Was ohne Sicherungen genau
    # passt, ist jetzt zu viel.
    exactly = 1024 * 1024 - pages
    with pytest.raises(AppError) as exc:
        storage.check_quota(db, admin.id, 1, exactly)
    assert exc.value.detail["code"] == "QUOTA_EXCEEDED"
    # Der Probelauf rechnet die einzuspielende Datei selbst nicht mit.
    p = _preview(client, uid).json()["data"]
    assert p["quota"]["used_bytes"] == pages + info["size_bytes"]

    # Wieder aus: nichts ändert sich gegenüber vorher.
    r = client.put("/api/v1/admin/settings", json={"backups_count_toward_quota": False})
    assert r.status_code == 204
    db.expire_all()
    assert storage.storage_used_bytes(db, admin.id) == pages
    storage.check_quota(db, admin.id, 1, exactly)  # passt wieder
    # Sicherungen ausgeschaltet: auch mit Schalter an zählt nichts.
    settings_repo.set_value(db, "backups_count_toward_quota", True)
    settings_repo.set_value(db, "backups_enabled", False)
    db.commit()
    assert storage.storage_used_bytes(db, admin.id) == pages


# --- Aufräumen ------------------------------------------------------------------------


def test_cleanup_handles_imports(client, completed_setup, db):
    _enable(db)
    _upload(client, "Seite")
    blob = _backup_blob(client)
    pending = _uploaded(client, blob)
    row = _row(db, pending)
    row.expires_at = _now() - timedelta(minutes=1)
    db.commit()

    counts = backups.cleanup(db)
    db.commit()
    assert counts["backup_imports_expired"] == 1
    row = _row(db, pending)
    assert row.status == "expired" and not backups.file_path(row).exists()

    applied = _uploaded(client, blob)
    assert _apply(client, applied).status_code == 200
    row = _row(db, applied)
    assert backups.links_path(row).is_file()
    backups.cleanup(db)
    db.commit()
    assert backups.links_path(_row(db, applied)).is_file()  # noch in der Frist
    row = _row(db, applied)
    row.expires_at = _now() - timedelta(minutes=1)
    db.commit()
    backups.cleanup(db)
    db.commit()
    row = _row(db, applied)
    assert row.status == "applied" and not backups.links_path(row).exists()

    # Verwaiste Linkliste ohne Zeile verschwindet nach der Frist.
    orphan = backups.backup_dir() / f"{uuid.uuid4()}.links.json"
    orphan.write_text("{}")
    old = (_now() - timedelta(hours=2)).timestamp()
    os.utime(orphan, (old, old))
    backups.cleanup(db)
    db.commit()
    assert not orphan.exists()


# --- Oberfläche ------------------------------------------------------------------------


def _card(html: str) -> str:
    start = html.index('id="sicherung"')
    end = html.index("<!-- Theme-Präferenz", start)
    return html[start:end]


def test_profile_card_has_import_section(client, completed_setup, db):
    _enable(db)
    html = client.get("/profil").text
    card = _card(html)
    assert 'data-hs="backup-import"' in card
    assert "Sicherung einspielen" in card
    assert 'data-hs="backup-import-file"' in card
    assert 'data-hs="backup-import-preview"' in card
    assert 'data-hs="backup-import-mode-folder"' in card
    assert 'data-hs="backup-import-mode-root"' in card
    assert ':disabled="!preview.root_allowed"' in card
    assert "Profil-Einstellungen übernehmen" in card
    assert 'data-hs="backup-import-apply"' in card
    assert 'data-hs="backup-import-csv"' in card
    assert "/links.csv" in card
    assert "function backupImport()" in html
    assert "x-html" not in html


def test_admin_card_has_quota_switch(client, completed_setup):
    html = client.get("/admin/system").text
    assert 'data-hs="backups-count-quota"' in html
    assert "Gespeicherte Sicherungen zählen gegen das Kontingent" in html
    assert "backups_count_toward_quota: !!form.backups_count_toward_quota" in html
