"""Isolation, Bereich 11: Backup-Import.

Die Export- und Download-Routen prüft schon
``test_isolation_matrix``; hier geht es um das Einspielen:

1. Ein wartender Import von A (Probelauf, Link-Liste, Einspielen) ist für alle
   Angreifer unsichtbar, Antwort gleich wie für einen Import, den es nicht
   gibt, und die Datenbank bleibt unverändert.
2. Eine Lehrkraft aus B spielt eine Sicherung **von A** ein (mit A's Kürzeln,
   Pfaden und Tag-Namen; dazu ein Profil, das Gruppe, Rolle und E-Mail
   ändern will). Ergebnis: nur neue Objekte für B, an A ändert sich keine
   Zeile und keine Datei, A's Adressen liefern weiter dieselbe Seite, B
   bleibt in seiner Gruppe mit seiner Rolle.

ZIP-Slip und manipulierte Prüfsummen prüft ``test_backups_import`` (ohne
Gruppen, der Angriff hängt nicht an der Gruppe).
"""
from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile

import pytest
from sqlalchemy import func, select

from app.models import Folder, FolderShare, Page, PageShare, Tag, User, UserBackup
from app.services import backups, storage
from app.tests.isolation.conftest import MARK, diff, is_hidden, leak_scan, snapshot

IMPORT = "/api/v1/me/backups/import"
MISSING_UUID = "00000000-0000-0000-0000-000000000000"


def _send(c, blob: bytes):
    return c.post(IMPORT, files={"file": ("Sicherung.htmlshare.zip", io.BytesIO(blob), "application/zip")})


def _outcome(r) -> tuple:
    code = None
    if r.headers.get("content-type", "").startswith("application/json"):
        code = (r.json().get("error") or {}).get("code")
    return r.status_code, code, r.headers.get("location")


def _with_profile(blob: bytes, extra: dict) -> bytes:
    """``account.json`` mit fremden Profilfeldern; Prüfwerte im Manifest passen."""
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        manifest = json.loads(zf.read("manifest.json"))
        account = json.loads(zf.read(backups.ACCOUNT_JSON))
    account["profile"] = {**(account.get("profile") or {}), **extra}
    raw = json.dumps(account).encode("utf-8")
    for f in manifest["backup"]["files"]:
        if f["path"] == backups.ACCOUNT_JSON:
            f["size"], f["sha256"] = len(raw), hashlib.sha256(raw).hexdigest()
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            if info.filename == "manifest.json":
                dst.writestr("manifest.json", json.dumps(manifest))
            elif info.filename == backups.ACCOUNT_JSON:
                dst.writestr(info.filename, raw)
            else:
                dst.writestr(info, src.read(info))
    return out.getvalue()


@pytest.fixture
def world(two_tenants):
    w = two_tenants
    a = w.sessions["teacher_a1"]
    r = a.get(f"/api/v1/me/backups/{w.a['backup']}/download")
    assert r.status_code == 200, r.text
    w.a["backup_blob"] = r.content
    r = _send(a, w.a["backup_blob"])
    assert r.status_code == 201, r.text
    w.a["import"] = r.json()["data"]["uuid"]
    return w


def _files(db, page_id: int) -> dict[str, str]:
    page = db.get(Page, page_id)
    root = storage.UPLOAD_ROOT / str(page.uuid)
    return {
        str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*")) if p.is_file()
    }


def test_a_import_is_invisible(world):
    w = world
    uid = w.a["import"]
    calls = (
        ("GET", f"{IMPORT}/{{}}/preview", None),
        ("GET", f"{IMPORT}/{{}}/links.csv", None),
        ("POST", f"{IMPORT}/{{}}/apply", {"mode": "folder"}),
    )
    before = snapshot()
    problems = []
    for name, c in w.attackers.items():
        for method, tpl, body in calls:
            url = tpl.format(uid)
            r = c.request(method, url, json=body)
            if not is_hidden(r, url):
                problems.append(f"{name} {method} {url}: {r.status_code} {r.text[:200]}")
            problems += [f"{name} {method} {url}: {m}" for m in leak_scan(r)]
            missing = c.request(method, tpl.format(MISSING_UUID), json=body)
            if _outcome(r) != _outcome(missing):
                problems.append(f"{name} {method}: A-Import {_outcome(r)} ≠ fehlend {_outcome(missing)}")
    assert not problems, problems
    assert not diff(before, snapshot())

    # Gegenprobe: Die Besitzerin sieht ihren Probelauf.
    r = w.sessions["teacher_a1"].get(f"{IMPORT}/{uid}/preview")
    assert r.status_code == 200, r.text


def test_b_imports_a_backup_and_takes_nothing_from_a(world, db):
    w = world
    b = w.sessions["teacher_b1"]
    b_user = w.users["teacher_b1"]
    b_id, b_email = b_user.id, b_user.email
    a_ids = [w.users[k].id for k in ("teacher_a1", "teacher_a2", "admin_a")]
    blob = _with_profile(w.a["backup_blob"], {
        "group_id": w.groups["a"], "role": "admin", "email": "kapern@isolation.example",
        "theme_pref": "dark",
    })

    a_files = _files(db, w.a["page"])
    a_public = w.pages_client.get(f"/p/{w.a['slug']}")
    assert a_public.status_code == 200 and MARK in a_public.text
    a_counts = {
        m.__name__: db.execute(select(func.count()).select_from(m).where(m.user_id.in_(a_ids))).scalar_one()
        for m in (Page, Folder, Tag)
    }
    before = snapshot()

    r = _send(b, blob)
    assert r.status_code == 201, r.text
    uid = r.json()["data"]["uuid"]
    preview = b.get(f"{IMPORT}/{uid}/preview")
    assert preview.status_code == 200, preview.text
    p = preview.json()["data"]
    # A's Kürzel sind belegt; sie werden nicht übernommen (instanzweiter Namensraum).
    assert p["share_count"] >= 2 and p["slug_changes"] == p["share_count"]
    # Zusammengeführt wird nur mit eigenen Tags; B hat keins mit diesem Namen.
    assert p["tags"]["merged"] == 0

    r = b.post(f"{IMPORT}/{uid}/apply", json={"mode": "folder", "apply_profile": True})
    assert r.status_code == 200, r.text

    # 1. An bestehenden Zeilen hat sich nur B's Import und B's Profil geändert.
    changed = [c for c in diff(before, snapshot()) if not c.endswith(": neu")]
    row_id = db.execute(select(UserBackup.id).where(UserBackup.uuid == uuid.UUID(uid))).scalar_one()
    allowed = (f"users {b_id!r}:", f"user_backups {row_id!r}:")
    unexpected = [c for c in changed if not c.startswith(allowed)]
    assert not unexpected, unexpected

    # 2. Alles Neue gehört B.
    db.expire_all()
    assert {
        m.__name__: db.execute(select(func.count()).select_from(m).where(m.user_id.in_(a_ids))).scalar_one()
        for m in (Page, Folder, Tag)
    } == a_counts
    new_pages = db.execute(select(Page).where(Page.user_id == b_id, Page.title.contains(MARK))).scalars().all()
    assert new_pages, "Import hat keine Seite für B angelegt"
    a_page = db.get(Page, w.a["page"])
    assert all(pg.uuid != a_page.uuid for pg in new_pages)
    a_share = db.get(PageShare, w.a["share"])
    for s in db.execute(select(PageShare).where(PageShare.page_id.in_([pg.id for pg in new_pages]))).scalars():
        assert s.slug != a_share.slug
        assert not a_share.custom_slug or s.custom_slug != a_share.custom_slug
    for fs in db.execute(select(FolderShare).join(Folder, Folder.id == FolderShare.folder_id)
                         .where(Folder.user_id == b_id)).scalars():
        assert fs.slug != db.get(FolderShare, w.a["folder_share"]).slug

    # 3. A's Dateien und Adresse unverändert.
    assert _files(db, w.a["page"]) == a_files
    again = w.pages_client.get(f"/p/{w.a['slug']}")
    assert again.status_code == 200 and again.text == a_public.text

    # 4. B bleibt in Gruppe B, Rolle und E-Mail wie vorher; erlaubte Profilfelder greifen.
    me = db.get(User, b_id)
    assert (me.group_id, me.role, me.email) == (w.groups["b"], "teacher", b_email)
    assert me.theme_pref == "dark"

    # 5. Admin A sieht die importierten Seiten von B nicht.
    r = w.sessions["admin_a"].get(f"/api/v1/pages/{new_pages[0].id}")
    assert r.status_code == 404, r.text
