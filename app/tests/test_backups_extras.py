"""Sicherung je Konto, Etappe 5: ältere Versionen und Eingaben als Opt-in.

Extras der Sicherung, dazu die Schätzung (``GET /api/v1/me/backups/estimate``), die Kennzeichen in
der Liste und der Admin-Schalter ``backup_responses_allowed``.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import zipfile
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect, select, text

from app.models import (
    AuditLog,
    Page,
    PageShare,
    PageVersion,
    ScormAttempt,
    ShareResponse,
    User,
    UserBackup,
)
from app.services import backups, responses as responses_service
from app.services import settings as settings_repo, storage
from app.tests.test_backups import _admin, _download, _enable, _row
from app.tests.test_backups_auto import _configure, _scheduled_ready, _text, outbox  # noqa: F401
from app.tests.test_backups_import import _apply, _manifest, _preview, _uploaded

BACKUPS = "/api/v1/me/backups"


# --- Hilfen -------------------------------------------------------------------


def _now():
    return datetime.now(timezone.utc)


def _page(client, title, versions=1, folder_id=None) -> dict:
    data = {"title": title, "is_public": "true"}
    if folder_id is not None:
        data["folder_id"] = str(folder_id)
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(f"<h1>{title} v1</h1>".encode()), "text/html")},
        data=data,
    )
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    for n in range(2, versions + 1):
        r = client.post(
            f"/api/v1/pages/{page['id']}/upload",
            files={"file": ("index.html", io.BytesIO(f"<h1>{title} v{n}</h1>".encode()), "text/html")},
        )
        assert r.status_code == 200, r.text
    return page


def _ready(client, **body) -> dict:
    r = client.post(BACKUPS, json=body) if body else client.post(BACKUPS)
    assert r.status_code == 202, r.text
    assert backups.tick()["processed"] >= 1
    rows = client.get(BACKUPS).json()["data"]
    assert rows[0]["status"] == "ready", rows[0]
    return rows[0]


def _blob(client, **body) -> bytes:
    return _download(client, _ready(client, **body)["uuid"])


def _member(blob: bytes, name: str) -> dict:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return json.loads(zf.read(name))


def _names(blob: bytes) -> set[str]:
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        return set(zf.namelist())


def _replace_extra(blob: bytes, name: str, data: dict, *, add=None, replace=None) -> bytes:
    """``versions.json``/``responses.json`` ersetzen, Prüfwerte im Manifest anpassen."""
    raw = json.dumps(data).encode("utf-8")
    manifest = _manifest(blob)
    for entry in manifest["backup"]["files"]:
        if entry["path"] == name:
            entry["size"] = len(raw)
            entry["sha256"] = hashlib.sha256(raw).hexdigest()
    swap = {name: raw, **(replace or {})}
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, \
            zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if info.filename == "manifest.json":
                dst.writestr("manifest.json", json.dumps(manifest))
            elif info.filename in swap:
                dst.writestr(info.filename, swap[info.filename])
            else:
                dst.writestr(info, src.read(info))
        for extra_name, content in (add or {}).items():
            dst.writestr(extra_name, content)
    return out.getvalue()


def _set_active(db, page_id, version) -> None:
    page = db.get(Page, page_id)
    page.active_version = version
    db.commit()


def _versions(db, page_id) -> list[PageVersion]:
    db.expire_all()
    return list(
        db.execute(
            select(PageVersion).where(PageVersion.page_id == page_id).order_by(PageVersion.version)
        ).scalars()
    )


def _share(db, page_id) -> PageShare:
    db.expire_all()
    return db.execute(
        select(PageShare).where(PageShare.page_id == page_id, PageShare.deleted_at.is_(None))
    ).scalars().first()


def _responses_on(db, share: PageShare, mode="resume") -> PageShare:
    settings_repo.set_value(db, "responses_enabled", True)
    share.responses_mode = mode
    db.commit()
    return share


def _add_response(db, share, code, *, state=None, updated=None, scorm=False) -> ShareResponse:
    when = updated or _now() - timedelta(days=1)
    row = ShareResponse(
        share_id=share.id, code=code, state=state or {"feld": code}, size_bytes=10,
        page_version=1, score=3.0, score_max=4.0,
        created_at=when - timedelta(hours=1), updated_at=when,
    )
    db.add(row)
    db.flush()
    if scorm:
        db.add(ScormAttempt(
            response_id=row.id, sco_key="sco-1", page_version=1,
            cmi={"cmi.core.lesson_status": "passed"}, completion="completed",
            success="passed", score_scaled=0.7, score_raw=7.0, score_max=10.0,
            total_time_s=600, size_bytes=40, created_at=when, updated_at=when,
        ))
    db.commit()
    return row


def _new_page_by_title(db, user_id, title) -> Page:
    db.expire_all()
    return db.execute(
        select(Page).where(Page.user_id == user_id, Page.title == title, Page.deleted_at.is_(None))
    ).scalar_one()


# --- 1. Häkchen aus → Format 1 --------------------------------------------------


def test_without_extras_format_1_as_before(client, completed_setup, db):
    _enable(db)
    _page(client, "Quiz", versions=3)
    row = _ready(client)
    assert row["include_versions"] is False and row["include_responses"] is False
    blob = _download(client, row["uuid"])
    block = _manifest(blob)["backup"]
    assert block["backup_format_version"] == 1
    assert "extras" not in block
    assert [f["path"] for f in block["files"]] == [backups.ACCOUNT_JSON]
    assert not any(n.startswith(backups.VERSIONS_DIR) for n in _names(blob))
    assert backups.VERSIONS_JSON not in _names(blob)


# --- 2. Versionen hin und zurück -------------------------------------------------


def test_versions_round_trip_with_rollback_and_missing(client, completed_setup, make_teacher, db):
    _enable(db)
    page = _page(client, "Quiz", versions=4)
    _set_active(db, page["id"], 2)  # Rollback-Lage: aktive ≠ höchste
    rows = _versions(db, page["id"])
    rows[0].note = "Erste Fassung"
    db.commit()
    src = db.get(Page, page["id"])
    shutil.rmtree(storage._version_dir(src.uuid, 3))  # fehlt auf der Platte

    row = _ready(client, include_versions=True)
    assert row["include_versions"] is True
    blob = _download(client, row["uuid"])
    block = _manifest(blob)["backup"]
    assert block["backup_format_version"] == 2
    assert block["extras"] == ["versions"]
    assert {f["path"] for f in block["files"]} == {backups.ACCOUNT_JSON, backups.VERSIONS_JSON}
    data = _member(blob, backups.VERSIONS_JSON)
    (entry,) = data["pages"]
    assert entry["path"] == "Quiz" and entry["active_version"] == 2
    by_number = {v["version"]: v for v in entry["versions"]}
    assert sorted(by_number) == [1, 3, 4]  # die aktive steht nicht noch einmal drin
    assert by_number[3]["missing"] is True and by_number[3]["files"] == []
    assert by_number[1]["dir"] == f"{backups.VERSIONS_DIR}/Quiz/v1"
    assert by_number[1]["note"] == "Erste Fassung"
    assert f"{backups.VERSIONS_DIR}/Quiz/v1/index.html" in _names(blob)
    assert "scorm" not in by_number[1] and "privacy_report" not in by_number[1]

    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    preview = _preview(teacher, uid).json()["data"]
    assert preview["extras"] == ["versions"]
    assert preview["versions"]["count"] == 2
    assert preview["versions"]["pages"] == 1
    assert preview["versions"]["dropped_limit"] == 0
    assert preview["versions"]["missing"] == 1
    r = _apply(teacher, uid, mode="root")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["versions"]["count"] == 2

    copy = _new_page_by_title(db, teacher_id, "Quiz")
    assert copy.active_version == 2
    copied = {v.version: v for v in _versions(db, copy.id)}
    assert sorted(copied) == [1, 2, 4]
    original = {v.version: v for v in rows}
    for n in (1, 4):
        assert copied[n].source == original[n].source
        assert copied[n].note == original[n].note
        assert abs(copied[n].created_at - original[n].created_at) < timedelta(seconds=1)
        assert (storage._version_dir(copy.uuid, n) / "index.html").read_bytes() == \
            f"<h1>Quiz v{n}</h1>".encode()
    assert (storage._version_dir(copy.uuid, 2) / "index.html").read_bytes() == b"<h1>Quiz v2</h1>"
    # Ältere Versionen zählen nicht zum Kontingent: nur die aktive.
    assert copy.storage_bytes == copied[2].size_bytes
    # Rollback auf eine eingespielte Version geht.
    r = teacher.post(f"/api/v1/pages/{copy.id}/rollback", json={"version": 4})
    assert r.status_code == 204, r.text


# --- 3. max_versions am Ziel kleiner ---------------------------------------------


def test_target_max_versions_drops_oldest_keeps_active(
    client, completed_setup, make_teacher, db, monkeypatch
):
    _enable(db)
    _page(client, "Viele", versions=4)
    blob = _blob(client, include_versions=True)
    monkeypatch.setattr(storage, "_max_versions", lambda: 2)
    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    preview = _preview(teacher, uid).json()["data"]
    assert preview["versions"]["dropped_limit"] == 2
    assert preview["versions"]["dropped"] == [
        {"path": "Viele", "version": 1}, {"path": "Viele", "version": 2},
    ]
    assert any("höchstens 2 Versionen" in h["text"] for h in preview["hints"])
    r = _apply(teacher, uid, mode="root")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["versions"]["dropped_limit"] == 2
    copy = _new_page_by_title(db, teacher_id, "Viele")
    assert copy.active_version == 4
    assert [v.version for v in _versions(db, copy.id)] == [3, 4]


# --- 4. Eingaben hin und zurück --------------------------------------------------


def test_responses_round_trip_quiz_and_scorm(client, completed_setup, make_teacher, db):
    _enable(db, backup_responses_allowed=True)
    page = _page(client, "Quiz")
    share = _responses_on(db, _share(db, page["id"]))
    old_slug = share.slug
    _add_response(db, share, "ABCDEFGH", state={"a": 1})
    _add_response(db, share, "KMNPQRST", scorm=True)
    _add_response(db, share, "UVWXYZ23", updated=_now() - timedelta(days=200))

    row = _ready(client, include_responses=True)
    assert row["include_responses"] is True
    blob = _download(client, row["uuid"])
    block = _manifest(blob)["backup"]
    assert block["backup_format_version"] == 2 and block["extras"] == ["responses"]
    data = _member(blob, backups.RESPONSES_JSON)
    (entry,) = data["shares"]
    assert entry["slug"] == old_slug and entry["path"] == "Quiz"
    assert {r["code"] for r in entry["responses"]} == {"ABCDEFGH", "KMNPQRST", "UVWXYZ23"}
    assert not any(k in r for r in entry["responses"] for k in ("id", "share_id"))

    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    preview = _preview(teacher, uid).json()["data"]
    assert preview["responses"] == {"count": 2, "dropped_disabled": 0, "dropped_expired": 1}
    r = _apply(teacher, uid, mode="root")
    assert r.status_code == 200, r.text
    copy = _new_page_by_title(db, teacher_id, "Quiz")
    new_share = _share(db, copy.id)
    assert new_share.slug != old_slug  # auf derselben Instanz belegt
    assert new_share.responses_mode == "resume"
    got = {
        r.code: r for r in db.execute(
            select(ShareResponse).where(ShareResponse.share_id == new_share.id)
        ).scalars()
    }
    assert set(got) == {"ABCDEFGH", "KMNPQRST"}
    assert got["ABCDEFGH"].state == {"a": 1}
    assert got["ABCDEFGH"].score == 3.0
    original = db.execute(
        select(ShareResponse).where(ShareResponse.share_id == share.id, ShareResponse.code == "ABCDEFGH")
    ).scalar_one()
    assert abs(got["ABCDEFGH"].updated_at - original.updated_at) < timedelta(seconds=1)
    (attempt,) = db.execute(
        select(ScormAttempt).where(ScormAttempt.response_id == got["KMNPQRST"].id)
    ).scalars().all()
    assert (attempt.sco_key, attempt.success, attempt.score_raw, attempt.total_time_s) == (
        "sco-1", "passed", 7.0, 600
    )
    assert attempt.cmi == {"cmi.core.lesson_status": "passed"}
    audit = db.execute(
        select(AuditLog).where(AuditLog.action == "backup.imported")
    ).scalars().all()[-1]
    assert audit.payload["extras"] == ["responses"]


def test_responses_not_imported_when_target_disabled(client, completed_setup, make_teacher, db):
    _enable(db, backup_responses_allowed=True)
    page = _page(client, "Quiz")
    share = _responses_on(db, _share(db, page["id"]))
    _add_response(db, share, "ABCDEFGH")
    blob = _blob(client, include_responses=True)

    settings_repo.set_value(db, "responses_enabled", False)
    db.commit()
    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    preview = _preview(teacher, uid).json()["data"]
    assert preview["responses"] == {"count": 0, "dropped_disabled": 1, "dropped_expired": 0}
    assert any("nicht übernommen" in h["text"] for h in preview["hints"])
    r = _apply(teacher, uid, mode="root")
    assert r.status_code == 200, r.text
    copy = _new_page_by_title(db, teacher_id, "Quiz")
    new_share = _share(db, copy.id)
    assert db.execute(
        select(ShareResponse).where(ShareResponse.share_id == new_share.id)
    ).first() is None


# --- 5. Schalter und Recht ---------------------------------------------------------


def test_responses_forbidden_without_switch_or_permission(client, completed_setup, make_teacher, db):
    from app.services import permissions as perms

    _enable(db)
    _page(client, "Quiz")
    r = client.post(BACKUPS, json={"include_responses": True})
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "BACKUP_RESPONSES_FORBIDDEN"

    settings_repo.set_value(db, "backup_responses_allowed", True)
    db.commit()
    teacher, teacher_id = make_teacher()
    _page(teacher, "Seite")
    user = db.get(User, teacher_id)
    perms.set_override(db, target=user, key="feature.responses", granted=False, actor_user_id=None)
    db.commit()
    r = teacher.post(BACKUPS, json={"include_responses": True})
    assert r.status_code == 403, r.text
    assert r.json()["error"]["code"] == "BACKUP_RESPONSES_FORBIDDEN"
    # Versionen darf jede Person, die sichern darf.
    r = teacher.post(BACKUPS, json={"include_versions": True})
    assert r.status_code == 202, r.text


def test_request_body_rejects_unknown_fields(client, completed_setup, db):
    _enable(db)
    _page(client, "Quiz")
    r = client.post(BACKUPS, json={"include_versions": True, "alles": True})
    assert r.status_code == 422


def test_autobackup_never_includes_responses(client, completed_setup, db, outbox):
    _configure(db)
    settings_repo.set_value(db, "backup_responses_allowed", True)
    db.commit()
    _page(client, "Quiz", versions=2)
    admin = _admin(db)
    admin.backup_mode = "create"
    admin.backup_auto_versions = True
    db.commit()
    row = _scheduled_ready(db)
    assert row.include_versions is True
    assert row.include_responses is False
    blob_path = backups.file_path(row)
    with zipfile.ZipFile(blob_path) as zf:
        manifest = json.loads(zf.read("manifest.json"))
    assert manifest["backup"]["extras"] == ["versions"]


def test_autobackup_without_versions_checkbox(client, completed_setup, db, outbox):
    _configure(db)
    _page(client, "Quiz", versions=2)
    admin = _admin(db)
    admin.backup_mode = "create"
    db.commit()
    row = _scheduled_ready(db)
    assert row.include_versions is False and row.include_responses is False


def test_profile_checkbox_auto_versions(client, completed_setup, db):
    _configure(db, smtp=False)
    r = client.post("/api/v1/me/notifications", data={"backup_auto_versions": "true"})
    assert r.status_code == 204, r.text
    assert _admin(db).backup_auto_versions is True
    html = client.get("/profil").text
    assert 'data-hs="autobackup-versions"' in html
    r = client.post("/api/v1/me/notifications", data={"backup_auto_versions": "false"})
    assert r.status_code == 204
    db.expire_all()
    assert _admin(db).backup_auto_versions is False


# --- 6. Mail ohne Token-Link bei Eingaben --------------------------------------------


def test_ready_mail_without_token_when_responses(client, completed_setup, db, outbox):
    _configure(db, link=True)
    settings_repo.set_value(db, "backup_responses_allowed", True)
    db.commit()
    _page(client, "Quiz")
    admin = _admin(db)
    admin.backup_mode = "create"
    db.commit()
    assert backups.run_autobackup()["scheduled"] == 1
    db.expire_all()
    row = db.execute(select(UserBackup).where(UserBackup.status == "pending")).scalar_one()
    row.include_responses = True  # nur zum Prüfen von E; die Automatik setzt das nie
    db.commit()
    assert backups.tick()["processed"] >= 1
    assert len(outbox.sent) == 1
    body = _text(outbox.sent[0])
    assert "/b/" not in body
    assert "https://share.example.org/profil#sicherung" in body
    db.expire_all()
    assert db.get(UserBackup, row.id).download_token_hash is None


# --- 7. Bösartige Sicherungen ---------------------------------------------------------


@pytest.fixture
def extras_blob(client, completed_setup, db):
    _enable(db, backup_responses_allowed=True)
    page = _page(client, "Quiz", versions=3)
    share = _responses_on(db, _share(db, page["id"]))
    _add_response(db, share, "ABCDEFGH")
    _add_response(db, share, "KMNPQRST")
    return _blob(client, include_versions=True, include_responses=True)


def _rejected(client, blob, needle: str | None = None):
    uid = _uploaded(client, blob)
    r = _preview(client, uid)
    assert r.status_code in (409, 422), r.text
    if needle:
        assert needle in r.json()["error"]["message"], r.json()
    return r


def test_malicious_wrong_dir(client, extras_blob):
    data = _member(extras_blob, backups.VERSIONS_JSON)
    data["pages"][0]["versions"][0]["dir"] = f"{backups.VERSIONS_DIR}/Andere/v1"
    _rejected(client, _replace_extra(extras_blob, backups.VERSIONS_JSON, data), "Verzeichnis")


def test_malicious_version_equals_active(client, extras_blob):
    data = _member(extras_blob, backups.VERSIONS_JSON)
    page = data["pages"][0]
    page["active_version"] = page["versions"][0]["version"]
    _rejected(client, _replace_extra(extras_blob, backups.VERSIONS_JSON, data), "Versionsnummer")


def test_malicious_duplicate_codes(client, extras_blob):
    data = _member(extras_blob, backups.RESPONSES_JSON)
    rows = data["shares"][0]["responses"]
    rows[1]["code"] = rows[0]["code"]
    _rejected(client, _replace_extra(extras_blob, backups.RESPONSES_JSON, data), "doppelt")


def test_malicious_oversized_state(client, extras_blob, db):
    data = _member(extras_blob, backups.RESPONSES_JSON)
    data["shares"][0]["responses"][0]["state"] = {"x": "a" * (responses_service.max_state_bytes(db) + 10)}
    _rejected(client, _replace_extra(extras_blob, backups.RESPONSES_JSON, data), "zu großen Stand")


def test_malicious_slug_without_share(client, extras_blob):
    data = _member(extras_blob, backups.RESPONSES_JSON)
    data["shares"][0]["slug"] = "gibt-es-nicht"
    _rejected(client, _replace_extra(extras_blob, backups.RESPONSES_JSON, data), "Freigabe")


def test_malicious_file_not_listed(client, extras_blob):
    data = _member(extras_blob, backups.VERSIONS_JSON)
    blob = _replace_extra(
        extras_blob, backups.VERSIONS_JSON, data,
        add={f"{backups.VERSIONS_DIR}/Quiz/v1/boese.html": b"<script>x</script>"},
    )
    _rejected(client, blob, "nicht beschriebene Dateien")


def test_malicious_extra_file_not_in_backup_files(client, extras_blob):
    manifest = _manifest(extras_blob)
    manifest["backup"]["files"] = [
        f for f in manifest["backup"]["files"] if f["path"] != backups.RESPONSES_JSON
    ]
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(extras_blob)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            content = json.dumps(manifest) if info.filename == "manifest.json" else src.read(info)
            dst.writestr(info.filename, content)
    _rejected(client, out.getvalue(), "Zusatzdateien")


def test_malicious_wrong_checksum_of_version_file(client, extras_blob, db):
    data = _member(extras_blob, backups.VERSIONS_JSON)
    v1 = next(v for v in data["pages"][0]["versions"] if v["version"] == 1)
    name = f"{v1['dir']}/index.html"
    with zipfile.ZipFile(io.BytesIO(extras_blob)) as zf:
        original = zf.read(name)
    forged = b"X" * len(original)  # gleiche Größe, anderer Inhalt
    blob = _replace_extra(extras_blob, backups.VERSIONS_JSON, data, replace={name: forged})
    uid = _uploaded(client, blob)
    assert _preview(client, uid).status_code == 200  # Größe stimmt
    before = db.execute(select(PageVersion.id)).all()
    r = _apply(client, uid)
    assert r.status_code == 422, r.text
    assert "Prüfsumme" in r.json()["error"]["message"]
    db.expire_all()
    assert db.execute(select(PageVersion.id)).all() == before


def test_malicious_wrong_checksum_of_versions_json(client, extras_blob):
    manifest = _manifest(extras_blob)
    for f in manifest["backup"]["files"]:
        if f["path"] == backups.VERSIONS_JSON:
            f["sha256"] = "0" * 64
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(extras_blob)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            content = json.dumps(manifest) if info.filename == "manifest.json" else src.read(info)
            dst.writestr(info.filename, content)
    _rejected(client, out.getvalue(), "Prüfsumme von versions.json")


def test_malicious_unknown_field_in_versions_json(client, extras_blob):
    data = _member(extras_blob, backups.VERSIONS_JSON)
    data["pages"][0]["versions"][0]["page_id"] = 1
    _rejected(client, _replace_extra(extras_blob, backups.VERSIONS_JSON, data), "versions.json")


def test_malicious_extras_with_format_1(client, extras_blob):
    manifest = _manifest(extras_blob)
    manifest["backup"]["backup_format_version"] = 1
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(extras_blob)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            content = json.dumps(manifest) if info.filename == "manifest.json" else src.read(info)
            dst.writestr(info.filename, content)
    _rejected(client, out.getvalue())


# --- 8. Format 2 auf einem Stand, der nur 1 kennt ----------------------------------------


def test_format_2_on_old_code_is_unsupported(client, extras_blob, monkeypatch):
    monkeypatch.setattr(backups, "BACKUP_FORMAT_VERSION", 1)
    uid = _uploaded(client, extras_blob)
    r = _preview(client, uid)
    assert r.status_code == 409, r.text
    assert r.json()["error"]["code"] == "BACKUP_VERSION_UNSUPPORTED"
    assert "neueren Version" in r.json()["error"]["message"]


def test_format_1_still_imports(client, completed_setup, make_teacher, db):
    _enable(db)
    _page(client, "Alt", versions=2)
    blob = _blob(client)
    assert _manifest(blob)["backup"]["backup_format_version"] == 1
    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    preview = _preview(teacher, uid).json()["data"]
    assert "versions" not in preview and "responses" not in preview
    assert _apply(teacher, uid, mode="root").status_code == 200
    copy = _new_page_by_title(db, teacher_id, "Alt")
    assert [v.version for v in _versions(db, copy.id)] == [1]


# --- 9. Größengrenze durch Versionen überschritten ------------------------------------------


def test_size_limit_exceeded_by_versions_fails_with_message(client, completed_setup, db):
    _enable(db, backup_max_mb=1)
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>gross</h1>" + b"x" * 1_200_000), "text/html")},
        data={"title": "Groß", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    pid = r.json()["data"]["id"]
    r = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(b"<h1>klein</h1>"), "text/html")},
    )
    assert r.status_code == 200, r.text

    est = client.get(f"{BACKUPS}/estimate").json()["data"]
    assert est["versions_bytes"] > est["base_bytes"]
    assert est["limit_bytes"] == 1024 * 1024

    r = client.post(BACKUPS, json={"include_versions": True})
    assert r.status_code == 202
    backups.tick()
    row = client.get(BACKUPS).json()["data"][0]
    assert row["status"] == "failed"
    assert "älteren Versionen" in row["error"] and "höchstens 1 MB" in row["error"]

    _ready(client)  # ohne Extras passt es


# --- Schätzung, Liste, Admin ------------------------------------------------------------------


def test_estimate(client, completed_setup, db):
    _enable(db)
    page = _page(client, "Quiz", versions=3)
    est = client.get(f"{BACKUPS}/estimate").json()["data"]
    assert set(est) == {"base_bytes", "versions_bytes", "responses_bytes", "limit_bytes"}
    assert est["base_bytes"] == storage.pages_used_bytes(db, _admin(db).id)
    assert est["versions_bytes"] == storage.versions_summary(db, _admin(db).id)["bytes"] > 0
    assert est["responses_bytes"] == 0  # Schalter aus

    settings_repo.set_value(db, "backup_responses_allowed", True)
    db.commit()
    share = _responses_on(db, _share(db, page["id"]))
    _add_response(db, share, "ABCDEFGH")
    assert client.get(f"{BACKUPS}/estimate").json()["data"]["responses_bytes"] == 10


def test_audit_extras_and_responses_included(client, completed_setup, db):
    _enable(db, backup_responses_allowed=True)
    _page(client, "Quiz")
    _ready(client, include_versions=True, include_responses=True)
    db.expire_all()
    entries = {a.action: a for a in db.execute(select(AuditLog).order_by(AuditLog.id)).scalars()}
    assert entries["backup.requested"].payload["extras"] == ["versions", "responses"]
    assert "backup.responses_included" in entries
    assert entries["backup.created"].payload["extras"] == ["versions", "responses"]


def test_switch_revoked_before_build_fails(client, completed_setup, db):
    _enable(db, backup_responses_allowed=True)
    _page(client, "Quiz")
    assert client.post(BACKUPS, json={"include_responses": True}).status_code == 202
    settings_repo.set_value(db, "backup_responses_allowed", False)
    db.commit()
    backups.tick()
    row = client.get(BACKUPS).json()["data"][0]
    assert row["status"] == "failed"
    assert "nicht (mehr)" in row["error"]


def test_admin_switch_round_trip(client, completed_setup, db):
    r = client.get("/api/v1/admin/settings")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["backup_responses_allowed"] is False
    r = client.put("/api/v1/admin/settings", json={"backup_responses_allowed": True})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["backup_responses_allowed"] is True
    html = client.get("/admin/system").text
    assert 'data-hs="backup-responses-allowed"' in html


def test_profile_checkboxes(client, completed_setup, db):
    _enable(db)
    _page(client, "Quiz", versions=2)
    html = client.get("/profil").text
    assert 'data-hs="backup-include-versions"' in html
    assert 'data-hs="backup-include-responses"' not in html
    settings_repo.set_value(db, "backup_responses_allowed", True)
    db.commit()
    html = client.get("/profil").text
    assert 'data-hs="backup-include-responses"' in html
    assert "Enthält personenbezogene Daten der Schüler:innen. Datei nicht weitergeben." in html


# --- 10. Migration 0036 ------------------------------------------------------------------------


def test_migration_0036_down_and_up(completed_setup, db):
    from alembic import command
    from alembic.config import Config

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    db.close()
    assert {"include_versions", "include_responses"} <= columns("user_backups")
    assert "backup_auto_versions" in columns("users")
    command.downgrade(cfg, "0035")
    try:
        assert not {"include_versions", "include_responses"} & columns("user_backups")
        assert "backup_auto_versions" not in columns("users")
    finally:
        command.upgrade(cfg, "head")
    assert {"include_versions", "include_responses"} <= columns("user_backups")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT backup_auto_versions FROM users LIMIT 1")).scalar_one() is False


def test_versions_json_limit_fails_export_with_message(client, completed_setup, db, monkeypatch):
    _enable(db)
    _page(client, "Viele Dateien", versions=3)
    monkeypatch.setattr(backups, "MAX_VERSIONS_JSON_BYTES", 100)
    r = client.post(BACKUPS, json={"include_versions": True})
    assert r.status_code == 202
    backups.tick()
    row = client.get(BACKUPS).json()["data"][0]
    assert row["status"] == "failed"
    assert "zu vielen Dateien" in row["error"]


def test_versions_json_import_limit(client, extras_blob, monkeypatch):
    from app.services import backup_import

    monkeypatch.setattr(backup_import, "MAX_VERSIONS_JSON_BYTES", 10)
    _rejected(client, extras_blob, "versions.json ist zu groß")
