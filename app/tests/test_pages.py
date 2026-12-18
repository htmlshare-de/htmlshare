"""Page-CRUD + Versionierung.

Seit Migration 0011 (Multi-Share) identifiziert die Pages-API über
``page_id``; Slugs gehören zu PageShare. Beim Upload wird automatisch
eine Default-Share angelegt.
"""
from __future__ import annotations

import io


def _upload(client, *, filename="index.html", content=b"<h1>Hi</h1>", title="Demo", **form):
    files = {"file": (filename, io.BytesIO(content), "text/html")}
    data = {"title": title, "is_public": "true", **form}
    return client.post("/api/v1/pages", files=files, data=data)


def test_create_and_list(client, completed_setup):
    r = _upload(client)
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    assert page["id"] > 0
    assert page["active_version"] == 1
    assert page["storage_bytes"] > 0
    # Default-Share wird automatisch angelegt
    assert page["share_count"] == 1
    assert page["public_share_count"] == 1
    assert page["primary_share_slug"]

    lst = client.get("/api/v1/pages").json()
    assert len(lst["data"]) == 1


def test_versions_increment(client, completed_setup):
    page = _upload(client).json()["data"]
    pid = page["id"]

    second = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(b"<h1>v2</h1>"), "text/html")},
        data={"note": "neue Version"},
    )
    assert second.status_code == 200
    assert second.json()["data"]["version"] == 2

    versions = client.get(f"/api/v1/pages/{pid}/versions").json()["data"]
    assert [v["version"] for v in versions] == [2, 1]


def test_rollback(client, completed_setup):
    page = _upload(client).json()["data"]
    pid = page["id"]
    client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(b"<h1>v2</h1>"), "text/html")},
    )
    r = client.post(f"/api/v1/pages/{pid}/rollback", json={"version": 1})
    assert r.status_code == 204

    meta = client.get(f"/api/v1/pages/{pid}").json()["data"]
    assert meta["active_version"] == 3


def test_delete_is_soft(client, completed_setup, db):
    from app.models import Page

    page = _upload(client).json()["data"]
    pid = page["id"]
    r = client.delete(f"/api/v1/pages/{pid}")
    assert r.status_code == 204

    assert len(client.get("/api/v1/pages").json()["data"]) == 0

    row = db.query(Page).filter(Page.id == pid).first()
    assert row is not None
    assert row.deleted_at is not None


def test_default_share_is_public_when_form_says_so(client, completed_setup):
    """``is_public=true`` im Upload-Form schaltet die Default-Share öffentlich."""
    r = _upload(client, is_public="true")
    assert r.status_code == 201
    assert r.json()["data"]["public_share_count"] == 1


def test_default_share_is_private_without_form_value(client, completed_setup):
    """Ohne explizites ``is_public`` ist die Default-Share privat (API-Default)."""
    files = {"file": ("index.html", io.BytesIO(b"<h1>secret</h1>"), "text/html")}
    r = client.post("/api/v1/pages", files=files, data={"title": "Privat-Default"})
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert data["share_count"] == 1
    assert data["public_share_count"] == 0


def test_update_via_upload_keeps_page_id(client, completed_setup):
    """Bei einer 'Verbesserung' nutzt der Client ``/pages/{id}/upload``,
    nicht erneut ``POST /pages``. Damit bleiben URL und Historie erhalten.
    """
    first = _upload(client, title="Huehner Klasse 5").json()["data"]
    pid = first["id"]

    second = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(b"<h1>v2</h1>"), "text/html")},
        data={"note": "Bilder ergänzt"},
    )
    assert second.status_code == 200
    assert second.json()["data"]["version"] == 2

    pages = client.get("/api/v1/pages").json()["data"]
    assert len(pages) == 1, "Update darf keine neue Page anlegen"
    assert pages[0]["id"] == pid


# --- Datenschutz-Check (services/privacy_check.py) ---------------------------

FONTS_HTML = b'<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto"><h1>x</h1>'
GTAG_HTML = b'<script async src="https://www.googletagmanager.com/gtag/js?id=G-1"></script>'


def _pv(db, pid, version):
    from app.models import PageVersion

    db.expire_all()
    return (
        db.query(PageVersion)
        .filter(PageVersion.page_id == pid, PageVersion.version == version)
        .one()
    )


def test_privacy_fields_on_create_list_and_get(client, completed_setup):
    r = _upload(client, content=FONTS_HTML)
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    assert page["privacy_level"] == "warn"
    assert page["privacy_hosts"] == ["fonts.googleapis.com"]

    listed = client.get("/api/v1/pages").json()["data"][0]
    assert listed["privacy_level"] == "warn"
    assert listed["privacy_hosts"] == ["fonts.googleapis.com"]
    got = client.get(f"/api/v1/pages/{page['id']}").json()["data"]
    assert got["privacy_level"] == "warn"


TEACHER_HTML = (
    "<title>Einheit – Lehrkraft</title><script>var h = '<h3>Erwartungshorizont</h3>';"
    "function enc(S){ return btoa(JSON.stringify(S)); }</script>"
).encode("utf-8")


def test_privacy_signals_on_create_list_and_report(client, completed_setup):
    """Inhalts-Signale in Seite, Liste und Bericht."""
    r = _upload(client, content=TEACHER_HTML)
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    assert page["privacy_level"] == "alert"
    assert page["privacy_signals"] == ["teacher", "submission"]

    listed = client.get("/api/v1/pages").json()["data"][0]
    assert listed["privacy_signals"] == ["teacher", "submission"]

    report = client.get(f"/api/v1/pages/{page['id']}/versions/1/privacy").json()["data"]
    assert report["signals"] == ["teacher", "submission"]
    assert report["content_total"] == 3
    assert [(c["signal"], c["weight"], c["term"]) for c in report["content"]] == [
        ("teacher", "strong", "Erwartungshorizont"),
        ("teacher", "title", "Lehrkraft"),
        ("submission", None, "btoa+JSON.stringify"),
    ]

    # Seite ohne Signale: leere Liste, nicht null.
    plain = _upload(client, content=b"<h1>x</h1>").json()["data"]
    assert plain["privacy_signals"] == []


def test_teacher_material_is_not_shared_publicly_on_upload(client, db, completed_setup):
    """Öffentlich gewünscht, aber privat angelegt."""
    from app.models import AuditLog

    page = _upload(client, content=TEACHER_HTML).json()["data"]
    assert page["share_count"] == 1
    assert page["public_share_count"] == 0
    share = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
    assert share["is_public"] is False

    entry = (
        db.query(AuditLog)
        .filter(AuditLog.action == "page.created", AuditLog.target_id == page["id"])
        .one()
    )
    assert entry.payload["held_private"] is True

    # Keine Sperre: Die Lehrkraft kann die Freigabe selbst öffentlich stellen.
    r = client.put(
        f"/api/v1/page-shares/{share['id']}",
        json={"name": share["name"], "is_public": True, "expires_at": share["expires_at"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["is_public"] is True


def test_teacher_material_with_password_stays_public(client, completed_setup):
    page = _upload(client, content=TEACHER_HTML, password="geheim-1234").json()["data"]
    assert page["privacy_signals"] == ["teacher", "submission"]
    assert page["public_share_count"] == 1


def test_weaker_signals_do_not_hold_the_share(client, db, completed_setup):
    from app.models import AuditLog

    html = (
        "<p>Notenschlüssel</p><p>Bewertungsraster</p>"
        "<script>var c = btoa(JSON.stringify({a:1}));</script>"
    ).encode("utf-8")
    page = _upload(client, content=html).json()["data"]
    assert page["privacy_signals"] == ["teacher_maybe", "submission"]
    assert page["privacy_level"] == "warn"
    assert page["public_share_count"] == 1
    entry = (
        db.query(AuditLog)
        .filter(AuditLog.action == "page.created", AuditLog.target_id == page["id"])
        .one()
    )
    assert "held_private" not in entry.payload


def test_privacy_on_upload_and_versions(client, completed_setup):
    pid = _upload(client).json()["data"]["id"]
    r = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(GTAG_HTML), "text/html")},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["privacy_level"] == "alert"
    assert data["privacy"]["hosts"][0]["host"] == "www.googletagmanager.com"
    assert data["privacy"]["hosts"][0]["category"] == "tracker"

    versions = client.get(f"/api/v1/pages/{pid}/versions").json()["data"]
    assert [(v["version"], v["privacy_level"]) for v in versions] == [(2, "alert"), (1, "ok")]
    # Je Version nur die Ampel, nicht der volle Bericht
    assert versions[0]["privacy"] is None

    full = client.get(f"/api/v1/pages/{pid}/versions/2/privacy")
    assert full.status_code == 200, full.text
    assert full.json()["data"]["level"] == "alert"
    assert client.get(f"/api/v1/pages/{pid}/versions/9/privacy").status_code == 404


def test_privacy_storage_passed_through(client, completed_setup):
    """Speicher-Funde kommen über Upload und Bericht an."""
    pid = _upload(client).json()["data"]["id"]
    html = b"<script>localStorage.setItem('quiz', 1)</script><h1>x</h1>"
    r = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(html), "text/html")},
    )
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["privacy_level"] == "warn"
    assert data["privacy"]["storage"] == [{"api": "localStorage", "file": "index.html", "count": 1}]
    full = client.get(f"/api/v1/pages/{pid}/versions/2/privacy").json()["data"]
    assert full["storage_total"] == 1


def test_privacy_report_stored_on_write(client, completed_setup, db):
    pid = _upload(client, content=b'<img src="foto.jpg">').json()["data"]["id"]
    report = _pv(db, pid, 1).privacy_report
    assert report["level"] == "warn"
    assert report["missing"][0]["ref"] == "foto.jpg"


def test_privacy_lazy_fill_for_null_and_outdated(client, completed_setup, db):
    pid = _upload(client, content=FONTS_HTML).json()["data"]["id"]
    for stale in (None, {"v": 0, "level": "ok"}):
        pv = _pv(db, pid, 1)
        pv.privacy_report = stale
        db.commit()
        r = client.get(f"/api/v1/pages/{pid}/versions/1/privacy")
        assert r.status_code == 200, r.text
        assert r.json()["data"]["level"] == "warn"
        assert _pv(db, pid, 1).privacy_report["level"] == "warn"


def test_privacy_list_fills_missing_reports(client, completed_setup, db):
    pid = _upload(client, content=GTAG_HTML).json()["data"]["id"]
    pv = _pv(db, pid, 1)
    pv.privacy_report = None
    db.commit()
    listed = client.get("/api/v1/pages").json()["data"][0]
    assert listed["privacy_level"] == "alert"
    assert _pv(db, pid, 1).privacy_report["level"] == "alert"


def test_privacy_foreign_page_404(client, completed_setup, make_teacher):
    pid = _upload(client, content=FONTS_HTML).json()["data"]["id"]
    other, _uid = make_teacher()
    r = other.get(f"/api/v1/pages/{pid}/versions/1/privacy")
    assert r.status_code == 404


def test_privacy_switch_off(client, completed_setup):
    pid = _upload(client, content=FONTS_HTML).json()["data"]["id"]
    assert client.put("/api/v1/admin/settings", json={"privacy_check_enabled": False}).status_code == 204

    page = _upload(client, content=GTAG_HTML, title="Aus").json()["data"]
    assert page["privacy_level"] is None and page["privacy_hosts"] is None
    assert client.get(f"/api/v1/pages/{pid}").json()["data"]["privacy_level"] is None
    versions = client.get(f"/api/v1/pages/{pid}/versions").json()["data"]
    assert versions[0]["privacy_level"] is None
    r = client.get(f"/api/v1/pages/{pid}/versions/1/privacy")
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "PRIVACY_CHECK_DISABLED"
    up = client.post(
        f"/api/v1/pages/{pid}/upload",
        files={"file": ("index.html", io.BytesIO(GTAG_HTML), "text/html")},
    ).json()["data"]
    assert up["privacy_level"] is None and up["privacy"] is None


def test_privacy_extra_hosts_recompute(client, completed_setup):
    html = b'<img src="https://schule.example.org/logo.png">'
    pid = _upload(client, content=html).json()["data"]["id"]
    assert client.get(f"/api/v1/pages/{pid}").json()["data"]["privacy_level"] == "warn"
    r = client.put(
        "/api/v1/admin/settings", json={"privacy_check_extra_hosts": "Schule.Example.org"}
    )
    assert r.status_code == 204, r.text
    report = client.get(f"/api/v1/pages/{pid}/versions/1/privacy").json()["data"]
    assert report["level"] == "ok" and report["hosts"] == []


def test_privacy_github_sync_fills_report(client, completed_setup, db, monkeypatch):
    from app.services import github

    async def fake_fetch(**_kw):
        return github.GitHubFile(content=GTAG_HTML, filename="index.html", size_bytes=len(GTAG_HTML))

    monkeypatch.setattr(github, "fetch_file", fake_fetch)
    pid = _upload(client).json()["data"]["id"]
    r = client.post(f"/api/v1/pages/{pid}/github", json={"repo": "owner/repo"})
    assert r.status_code == 200, r.text
    r = client.post(f"/api/v1/pages/{pid}/github/sync")
    assert r.status_code == 200, r.text
    pv = _pv(db, pid, 2)
    assert pv.source == "github"
    assert pv.privacy_report["level"] == "alert"


def test_privacy_migration_down_and_up():
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    cfg = Config("alembic.ini")
    # conftest hat DATABASE_URL bereits auf die Test-DB umgebogen.
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns():
        return {c["name"] for c in inspect(engine).get_columns("page_versions")}

    command.downgrade(cfg, "0020")
    try:
        assert "privacy_report" not in columns()
    finally:
        command.upgrade(cfg, "head")
    assert "privacy_report" in columns()


def test_dashboard_has_privacy_modal_without_x_html(client, completed_setup):
    from pathlib import Path

    html = client.get("/dashboard").text
    assert "Datenschutz-Check" in html
    assert "openPrivacy(" in html
    assert "privacyToast.items" in html
    partial = Path("app/templates/_privacy_report.html").read_text(encoding="utf-8")
    assert "x-html" not in partial
