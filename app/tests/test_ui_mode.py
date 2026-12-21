"""Standard- und Expertenmodus.

Der Modus ist **nur Anzeige**: Er blendet Einstiege aus, entzieht aber kein
Recht. Bestandskonten und das Setup-Konto starten im Expertenmodus, neue
Konten im Modus aus ``ui_mode_default`` (Standard: ``standard``).

Der Admin-``client`` ist das Setup-Konto (Superadmin, Expertenmodus); neue
Lehrkräfte kommen per ``make_teacher`` (Admin-Einladung, Standardmodus).
"""
from __future__ import annotations

import io
import json
import os
import re

import pytest
from sqlalchemy import select

from app.db import SessionLocal
from app.models import AuditLog, Page, User
from app.services import permissions as perms
from app.services import settings as settings_repo
from app.services import signup as signup_service
from app.services import tour


# --- Helfer -------------------------------------------------------------------


def _set(db, key: str, value) -> None:
    settings_repo.set_value(db, key, value)
    db.commit()


def _me(c) -> dict:
    r = c.get("/api/v1/me")
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _dashboard(c) -> str:
    r = c.get("/dashboard")
    assert r.status_code == 200, r.text
    return r.text


def _window_ui(html: str) -> dict:
    m = re.search(r"window\.UI = (\{.*?\});", html)
    assert m, "window.UI fehlt im Dashboard"
    return json.loads(m.group(1))


def _tour_ids(html: str) -> list[str]:
    m = re.search(r"window\.TOUR = (\{.*?\});\n", html)
    assert m, "window.TOUR fehlt"
    return [s["id"] for s in json.loads(m.group(1))["steps"]]


def _nav(html: str) -> str:
    start = html.index("<nav")
    return html[start : html.index("</nav>", start)]


def _admin_menu(html: str) -> str:
    nav = _nav(html)
    start = nav.index("bi-shield-lock")
    return nav[start : nav.index("</ul>", start)]


def _page(c, title="Quiz") -> dict:
    r = c.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Quiz</h1>"), "text/html")},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _set_mode(c, mode: str) -> None:
    r = c.post("/api/v1/me/ui-mode", json={"mode": mode})
    assert r.status_code == 204, r.text


# Einstiege, die im Standardmodus (Vorgabe) fehlen und im Expertenmodus da sind.
EXPERT_MARKERS = {
    "tags": 'data-hs="tags-card"',
    "stats": 'data-hs="menu-stats"',
    "export": 'data-hs="menu-export"',
    "github": 'data-hs="menu-github"',
    "import": "Paket / ZIP importieren",
    "scorm": 'aria-label="SCORM-Paket hochladen"',
}


@pytest.fixture
def scorm_on(db):
    _set(db, "scorm_enabled", True)


# --- Katalog ------------------------------------------------------------------


def test_ui_catalog_is_consistent():
    keys = [i.key for i in perms.UI_ITEMS]
    assert len(keys) == len(set(keys))
    for item in perms.UI_ITEMS:
        assert item.key.startswith("ui.")
        assert perms.is_known(item.requires), item.requires
        assert perms.get(item.requires).group in ("feature", "api")
    # Vorgabe
    assert set(perms.default_standard_items()) == {
        "ui.folders", "ui.shares", "ui.backups", "ui.ki_prompt", "ui.previews", "ui.feedback",
        # Videos sind nur ein weiterer Dateityp.
        "ui.video_upload",
        # Umwandeln gehört dazu: Sonst ginge .mov vom iPad im Standardmodus nicht
        # (ADR 0013).
        "ui.video_convert",
        "ui.links",
        # KI-Assistent verbinden seit 0.36.0 (ADR 0012).
        "ui.mcp",
        # YouTube-Videos teilen (Migration 0057 ergänzt gespeicherte Listen).
        "ui.youtube",
        # Mein Wissen (Migration 0058 ergänzt gespeicherte Listen).
        "ui.knowledge",
    }


def test_tour_ui_keys_exist():
    for step in tour.STEPS:
        if step.ui is not None:
            assert step.ui in perms.UI_CATALOG, step.id
        for key, _ in step.text_without:
            if key.startswith("ui."):
                assert key in perms.UI_CATALOG, (step.id, key)


# --- Startmodus ---------------------------------------------------------------


def test_setup_account_starts_expert(client, completed_setup):
    me = _me(client)
    assert me["role"] == "superadmin"
    assert me["ui_mode"] == "expert"
    assert "ui.tags" in me["ui_visible"]


def test_invited_teacher_starts_standard(client, completed_setup, make_teacher):
    teacher, _ = make_teacher()
    me = _me(teacher)
    assert me["ui_mode"] == "standard"
    assert set(me["ui_visible"]) <= set(perms.default_standard_items())
    assert "ui.folders" in me["ui_visible"]
    assert "ui.tags" not in me["ui_visible"]
    # Die Rechte bleiben unverändert (R1).
    assert "feature.folders_tags" in me["permissions"]
    assert "feature.stats" in me["permissions"]


def test_default_mode_expert_applies_to_new_accounts(client, completed_setup, make_teacher, db):
    _set(db, "ui_mode_default", "expert")
    teacher, _ = make_teacher()
    assert _me(teacher)["ui_mode"] == "expert"


def test_signup_code_account_starts_standard(client, completed_setup):
    r = client.put("/api/v1/admin/settings", json={"signup_codes_enabled": True})
    assert r.status_code == 204, r.text
    r = client.post(
        "/api/v1/admin/signup-invites", json={"kind": "batch", "label": "Kurs", "count": 1}
    )
    assert r.status_code == 201, r.text
    code = r.json()["data"]["codes"][0]["url"].rsplit("/auth/join/", 1)[1]
    with SessionLocal() as s:
        user = signup_service.redeem(s, code, signup_service.Registration("P", "Q", None, None))
        s.commit()
        assert user.ui_mode == "standard"


def test_iserv_account_starts_standard(client, completed_setup, db):
    from app.services import iserv

    cfg = iserv.load_config(db)
    claims = {"sub": "uuid-ui-1", "uuid": "uuid-ui-1", "email": "neu@schule.example.org",
              "given_name": "Neu", "family_name": "Lehrkraft"}
    user = iserv.provision_teacher(db, claims, cfg)
    db.commit()
    assert user.ui_mode == "standard"


# --- Umschalten ---------------------------------------------------------------


def test_switch_persists_after_relogin_and_writes_audit(client, completed_setup, make_teacher, db):
    teacher, uid = make_teacher()
    _set_mode(teacher, "expert")
    teacher.post("/api/v1/auth/logout")
    r = teacher.post(
        "/api/v1/auth/login", json={"email": "anne@example.com", "password": "teacher-pw-12345"}
    )
    assert r.status_code == 200, r.text
    from app.tests.conftest import _prime_csrf

    _prime_csrf(teacher)
    assert _me(teacher)["ui_mode"] == "expert"
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "user.ui_mode_changed", AuditLog.target_id == uid)
    ).scalar_one()
    assert entry.payload == {"old": "standard", "new": "expert"}
    # Gleicher Wert erneut: kein zweiter Eintrag.
    _set_mode(teacher, "expert")
    rows = db.execute(
        select(AuditLog).where(AuditLog.action == "user.ui_mode_changed", AuditLog.target_id == uid)
    ).scalars().all()
    assert len(rows) == 1


def test_switch_rejects_bad_value(client, completed_setup):
    r = client.post("/api/v1/me/ui-mode", json={"mode": "beides"})
    assert r.status_code == 422


def test_switch_requires_session_and_csrf(client, completed_setup, db):
    from app.main import app
    from fastapi.testclient import TestClient

    # Ohne Anmeldung
    with TestClient(app, base_url="http://share.example.org") as anon:
        from app.tests.conftest import _prime_csrf

        _prime_csrf(anon)
        assert anon.post("/api/v1/me/ui-mode", json={"mode": "expert"}).status_code == 401
    # Ohne CSRF-Header
    token = client.headers.pop("X-CSRF-Token")
    try:
        r = client.post("/api/v1/me/ui-mode", json={"mode": "standard"})
        assert r.status_code == 403
    finally:
        client.headers["X-CSRF-Token"] = token
    # Per Token
    r = client.post("/api/v1/api-tokens", json={"name": "t", "scopes": ["pages:read"]})
    assert r.status_code == 201, r.text
    plain = r.json()["data"]["token"]
    with TestClient(app, base_url="http://share.example.org") as bearer:
        r = bearer.post(
            "/api/v1/me/ui-mode", json={"mode": "standard"},
            headers={"Authorization": f"Bearer {plain}"},
        )
        assert r.status_code == 403
    assert _me(client)["ui_mode"] == "expert"


# --- Anzeige im Dashboard -----------------------------------------------------


def test_standard_hides_expert_entries(client, completed_setup, make_teacher, scorm_on):
    teacher, _ = make_teacher()
    html = _dashboard(teacher)
    for name, marker in EXPERT_MARKERS.items():
        assert marker not in html, name
    assert "window.TRANSFERS_ENABLED = false" in html
    assert 'href="/postkorb"' not in _nav(html)
    assert 'data-hs="nav-api-tokens"' not in html
    ui = _window_ui(html)
    assert ui["mode"] == "standard"
    # Hinweis „Es gibt weitere Funktionen“
    assert 'data-hs="ui-mode-hint"' in html
    assert "Tags, Statistik, Postkorb und SCORM" in html
    # Schalter im Konto-Menü, aus
    assert 'id="hs-ui-mode"' in html
    assert re.search(r'id="hs-ui-mode"\s+aria-describedby', html)


def test_expert_shows_expert_entries(client, completed_setup, make_teacher, scorm_on):
    teacher, _ = make_teacher()
    _set_mode(teacher, "expert")
    html = _dashboard(teacher)
    for name, marker in EXPERT_MARKERS.items():
        assert marker in html, name
    assert "window.TRANSFERS_ENABLED = true" in html
    assert 'href="/postkorb"' in _nav(html)
    assert 'data-hs="nav-api-tokens"' in html
    assert 'data-hs="ui-mode-hint"' not in html
    assert re.search(r'id="hs-ui-mode"\s+checked', html)


def test_hidden_feature_still_works_via_api(client, completed_setup, make_teacher, db):
    """R1: Der Modus ändert an keinem Endpunkt das Ergebnis."""
    teacher, uid = make_teacher()
    page = _page(teacher)
    assert teacher.get(f"/api/v1/pages/{page['id']}/stats").status_code == 200
    # Token anlegen geht per API, obwohl die Karte ausgeblendet ist …
    r = teacher.post("/api/v1/api-tokens", json={"name": "ci", "scopes": ["stats:read"], "expires_in_days": 30})
    assert r.status_code == 201, r.text
    plain = r.json()["data"]["token"]
    from app.main import app
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://share.example.org") as bearer:
        r = bearer.get(
            f"/api/v1/pages/{page['id']}/stats", headers={"Authorization": f"Bearer {plain}"}
        )
        assert r.status_code == 200, r.text
    assert teacher.get("/api/v1/tags").status_code == 200
    assert _me(teacher)["ui_mode"] == "standard"


# --- Vorhandenes bleibt sichtbar ---------------------------------------


def test_waiting_inbox_shows_postkorb_in_standard(client, completed_setup, make_teacher):
    teacher, uid = make_teacher()
    assert 'href="/postkorb"' not in _nav(_dashboard(teacher))
    page = _page(client)
    r = client.post(
        "/api/v1/transfers",
        json={"page_ids": [page["id"]], "folder_ids": [], "recipient_ids": [uid], "note": None},
    )
    assert r.status_code == 201, r.text
    html = _dashboard(teacher)
    assert 'href="/postkorb"' in _nav(html)
    # Senden bleibt trotzdem ausgeblendet.
    assert "window.TRANSFERS_ENABLED = false" in html
    assert teacher.get("/postkorb").status_code == 200


def test_existing_scorm_page_stays_listed(client, completed_setup, make_teacher, db, scorm_on):
    import uuid

    teacher, uid = make_teacher()
    db.add(Page(user_id=uid, title="Modul", uuid=uuid.uuid4(), kind="scorm"))
    db.commit()
    html = _dashboard(teacher)
    assert EXPERT_MARKERS["scorm"] not in html
    # Das SCORM-Abzeichen der Kachel bleibt im Template, die Liste kommt per API.
    assert "p.kind === 'scorm'" in html
    pages = teacher.get("/api/v1/pages").json()["data"]
    assert [p["kind"] for p in pages] == ["scorm"]


def test_share_with_responses_keeps_selection(client, completed_setup, make_teacher, db):
    _set(db, "responses_enabled", True)
    teacher, _ = make_teacher()
    html = _dashboard(teacher)
    assert "window.RESPONSES_ENABLED = false" in html
    # Eine Freigabe mit Eingaben zeigt die Auswahl trotzdem (_share_manager.html).
    assert "responsesEnabled || shareMgr.form.responses_mode !== 'off'" in html
    _set_mode(teacher, "expert")
    assert "window.RESPONSES_ENABLED = true" in _dashboard(teacher)


def test_existing_token_keeps_api_tokens_page(client, completed_setup, make_teacher, db):
    teacher, uid = make_teacher()
    r = teacher.get("/einstellungen")
    assert 'data-hs="token-create"' not in r.text
    assert 'data-hs="ui-mode-tokens-hidden"' in r.text
    assert 'data-hs="nav-api-tokens"' not in _nav(r.text)
    r = teacher.post("/api/v1/api-tokens", json={"name": "alt", "scopes": ["pages:read"], "expires_in_days": 30})
    assert r.status_code == 201, r.text
    html = _dashboard(teacher)
    assert 'data-hs="nav-api-tokens"' in html


def test_partner_link_keeps_api_tokens_link(client, completed_setup, make_teacher, db):
    from datetime import datetime, timedelta, timezone

    from app.models import PartnerApp, PartnerLink

    teacher, uid = make_teacher()
    app_row = PartnerApp(
        name="Scormit", key_hash="h" * 64, key_prefix="pk_test",
        expires_at=datetime.now(timezone.utc) + timedelta(days=30),
    )
    db.add(app_row)
    db.flush()
    db.add(PartnerLink(partner_app_id=app_row.id, ref="ref-ui-1", status="confirmed",
                       user_id=uid))
    db.commit()
    assert 'data-hs="nav-api-tokens"' in _dashboard(teacher)


# --- Recht und Instanz-Schalter schlagen den Modus ----------------------------


def test_without_right_hidden_in_expert_too(client, completed_setup, make_teacher, db):
    teacher, uid = make_teacher()
    _set_mode(teacher, "expert")
    target = db.get(User, uid)
    perms.set_override(db, target=target, key="feature.stats", granted=False, actor_user_id=None)
    db.commit()
    html = _dashboard(teacher)
    assert EXPERT_MARKERS["stats"] not in html
    assert EXPERT_MARKERS["github"] in html
    assert "ui.stats" not in _me(teacher)["ui_visible"]


def test_instance_switch_off_hides_in_expert(client, completed_setup, db):
    _set(db, "scorm_enabled", False)
    html = _dashboard(client)
    assert EXPERT_MARKERS["scorm"] not in html
    assert "ui.scorm_upload" not in _me(client)["ui_visible"]


def test_switch_off_also_in_standard_list(client, completed_setup, make_teacher, db):
    """Ein Punkt in der Standard-Liste erscheint trotzdem nicht ohne Schalter."""
    r = client.put(
        "/api/v1/permissions/ui",
        json={"default_mode": "standard", "standard_items": ["ui.scorm_upload", "ui.folders"]},
    )
    assert r.status_code == 200, r.text
    _set(db, "scorm_enabled", False)
    teacher, _ = make_teacher()
    assert _me(teacher)["ui_visible"] == ["ui.folders"]


# --- Instanz-Vorgaben (PUT /permissions/ui) -----------------------------------


def test_ui_config_get_and_put(client, completed_setup, make_teacher, db):
    teacher, _ = make_teacher()
    r = client.get("/api/v1/permissions/ui")
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["default_mode"] == "standard"
    assert data["standard_items"] == perms.default_standard_items()
    assert [i["key"] for i in data["items"]] == [i.key for i in perms.UI_ITEMS]

    items = perms.default_standard_items() + ["ui.tags"]
    r = client.put("/api/v1/permissions/ui", json={"default_mode": "expert", "standard_items": items})
    assert r.status_code == 200, r.text
    assert "ui.tags" in r.json()["data"]["standard_items"]
    # Wirkt sofort für bestehende Konten im Standardmodus.
    assert 'data-hs="tags-card"' in _dashboard(teacher)
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "permission.ui_changed")
    ).scalar_one()
    assert entry.payload["new"]["default_mode"] == "expert"
    assert entry.payload["old"]["default_mode"] == "standard"


def test_ui_config_rejects_unknown_keys(client, completed_setup):
    r = client.put(
        "/api/v1/permissions/ui",
        json={"default_mode": "standard", "standard_items": ["ui.folders", "ui.zauberei"]},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "UI_ITEM_UNKNOWN"
    r = client.put("/api/v1/permissions/ui", json={"default_mode": "mittel", "standard_items": []})
    assert r.status_code == 422


def test_ui_config_needs_permission(client, completed_setup, make_teacher, db):
    teacher, _ = make_teacher()
    assert teacher.get("/api/v1/permissions/ui").status_code == 403
    r = teacher.put("/api/v1/permissions/ui", json={"default_mode": "expert", "standard_items": []})
    assert r.status_code == 403
    # Admin ohne Recht „Berechtigungen“
    admin_client, aid = make_teacher(first="Ali", last="Admin", email="ali@example.com")
    admin = db.get(User, aid)
    admin.role = "admin"
    db.commit()
    perms.set_override(db, target=admin, key="admin.permissions", granted=False, actor_user_id=None)
    db.commit()
    assert admin_client.get("/api/v1/permissions/ui").status_code == 403


# --- Admin-Bereich unverändert ------------------------------------------------


def test_admin_area_same_in_both_modes(client, completed_setup):
    expert = _dashboard(client)
    _set_mode(client, "standard")
    standard = _dashboard(client)
    assert _admin_menu(expert) == _admin_menu(standard)
    for path in ("/admin/users", "/admin/permissions", "/admin/settings", "/admin/audit"):
        assert client.get(path).status_code == 200, path
    assert 'data-hs="ui-mode-tab"' in client.get("/admin/permissions").text


# --- Rundgang und Hilfe -------------------------------------------------------


def test_tour_skips_hidden_steps(client, completed_setup, make_teacher, scorm_on):
    teacher, _ = make_teacher()
    ids = _tour_ids(_dashboard(teacher))
    assert "scorm" not in ids
    assert "postkorb" not in ids and "postkorb-drop" not in ids
    assert "ui-mode" in ids
    _set_mode(teacher, "expert")
    ids = _tour_ids(_dashboard(teacher))
    assert "scorm" in ids and "postkorb-drop" in ids


def test_tour_texts_follow_mode():
    standard = {s.id: s for s in tour.steps_for(
        transfers_enabled=True, previews_enabled=True, ui_visible=set(perms.default_standard_items()),
    )}
    expert = {s.id: s for s in tour.steps_for(transfers_enabled=True, previews_enabled=True)}
    assert "Tags" not in standard["bulk"].text and "Tags" in expert["bulk"].text
    assert "Tags" not in standard["sidebar"].text
    assert "importierst" not in standard["upload-menu"].text
    assert tour.TOUR_VERSION == 10
    assert {s.id for s in tour.STEPS if s.since == 6} == {"ui-mode"}


def test_hilfe_explains_modes(client, completed_setup, make_teacher, scorm_on):
    teacher, _ = make_teacher()
    html = teacher.get("/hilfe").text
    assert 'data-hs="hilfe-ui-mode"' in html
    assert "Standardmodus" in html
    # Expertenfunktion mit Zusatz, Standard-Funktion ohne.
    scorm = html[html.index('id="hilfe-scorm"') : html.index("</li>", html.index('id="hilfe-scorm"'))]
    assert "im Expertenmodus" in scorm
    sicherung_frei = html[html.index('id="hilfe-upload"') : html.index("</li>", html.index('id="hilfe-upload"'))]
    assert "im Expertenmodus" not in sicherung_frei
    _set_mode(teacher, "expert")
    assert 'data-hs="expert-badge"' not in teacher.get("/hilfe").text


# --- Migration ----------------------------------------------------------------


def test_migration_0035_down_and_up(client, completed_setup, make_teacher, db):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    teacher, uid = make_teacher()
    assert db.get(User, uid).ui_mode == "standard"
    db.close()

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns():
        return {c["name"] for c in inspect(engine).get_columns("users")}

    engine.dispose()
    command.downgrade(cfg, "0034")
    try:
        assert "ui_mode" not in columns()
    finally:
        command.upgrade(cfg, "head")
    assert "ui_mode" in columns()
    with SessionLocal() as s:
        # Nach dem (erneuten) Hinweg sind alle vorhandenen Konten Bestand.
        modes = set(s.execute(select(User.ui_mode)).scalars())
        assert modes == {"expert"}
