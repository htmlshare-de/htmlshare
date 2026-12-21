"""Geführter Rundgang (services/tour.py, POST /api/v1/me/tour, /hilfe).

- Stand pro User in ``users.tour_seen_version``; nie zurückstufen, Cookie-only
- ``window.TOUR.autostart``: ``full`` beim ersten Mal, ``new`` nach einem
  Update, ``null`` danach und solange die Nutzungsbedingungen offen sind
- Jedes Schritt-Ziel existiert als ``data-tour="…"`` im Dashboard — schützt
  davor, dass ein Umbau den Rundgang ins Leere zeigen lässt
- ``/hilfe`` ist die Textfassung derselben Schritte
"""
from __future__ import annotations

import json
import re

import pytest
from markupsafe import escape
from sqlalchemy import text

from app.services import previews, tour, video_jobs


def _accept_terms(client) -> None:
    version = client.get("/api/v1/me/terms").json()["data"]["version"]
    r = client.post("/api/v1/me/accept-terms", json={"version": version})
    assert r.status_code == 204, r.text


def _dashboard(client) -> str:
    r = client.get("/dashboard")
    assert r.status_code == 200, r.text
    return r.text


def _tour(html: str) -> dict:
    m = re.search(r"window\.TOUR = (.*);\n", html)
    assert m, "window.TOUR fehlt im Dashboard"
    return json.loads(m.group(1))


@pytest.fixture
def previews_on(monkeypatch):
    """Automatische Vorschauen an (in Tests fehlt sonst das Renderer-Kennwort)."""
    monkeypatch.setattr(previews, "enabled", lambda: True)


@pytest.fixture(autouse=True)
def transcoder_configured(monkeypatch):
    """Umwandlungsdienst gilt als eingerichtet (in Tests fehlt TRANSCODER_TOKEN)."""
    monkeypatch.setattr(video_jobs, "configured", lambda: True)


@pytest.fixture
def previews_off(monkeypatch):
    monkeypatch.setattr(previews, "enabled", lambda: False)


def _set_transfers(db, enabled: bool) -> None:
    from app.services import settings as settings_repo

    settings_repo.set_value(db, "transfers_enabled", enabled)
    db.commit()


def _set_features(
    db, *, privacy=True, reminders=False, smtp=True, tokens=True, mcp=False, scorm=False,
    links=False, video=False, convert=False, youtube=False, youtube_offline=False,
    knowledge=False,
) -> None:
    """Schalter der Schritte seit Version 4 (Datenschutz-Check, Erinnerung, MCP)."""
    from app.services import settings as settings_repo

    settings_repo.set_value(db, "privacy_check_enabled", privacy)
    settings_repo.set_value(db, "expiry_reminders_enabled", reminders)
    if smtp:
        settings_repo.set_value(db, "mail_host", "smtp.example.com")
        settings_repo.set_value(db, "mail_port", 25)
        settings_repo.set_value(db, "mail_from", "noreply@example.com")
        settings_repo.set_value(db, "mail_security", "none")
    else:
        settings_repo.set_value(db, "mail_host", "")
    settings_repo.set_value(db, "api_tokens_enabled", tokens)
    settings_repo.set_value(db, "mcp_enabled", mcp)
    settings_repo.set_value(db, "scorm_enabled", scorm)
    settings_repo.set_value(db, "links_enabled", links)
    settings_repo.set_value(db, "video_enabled", video)
    settings_repo.set_value(db, "video_convert_enabled", convert)
    settings_repo.set_value(db, "youtube_enabled", youtube)
    settings_repo.set_value(db, "youtube_offline_enabled", youtube_offline)
    settings_repo.set_value(db, "knowledge_enabled", knowledge)
    db.commit()
    from app.services import permissions as perms

    perms.invalidate_cache()


ALL_ON = dict(
    privacy=True, reminders=True, smtp=True, tokens=True, mcp=True, scorm=True,
    links=True, video=True, convert=True, youtube=True, youtube_offline=True,
    knowledge=True,
)


# --- API --------------------------------------------------------------------

def test_tour_endpoint_marks_seen(client, completed_setup):
    _accept_terms(client)
    assert _tour(_dashboard(client))["seen"] is None

    r = client.post("/api/v1/me/tour", data={"version": str(tour.TOUR_VERSION)})
    assert r.status_code == 204, r.text
    cfg = _tour(_dashboard(client))
    assert cfg["seen"] == tour.TOUR_VERSION
    assert cfg["autostart"] is None


def test_tour_endpoint_never_downgrades(client, completed_setup, monkeypatch):
    monkeypatch.setattr(tour, "TOUR_VERSION", 3)
    assert client.post("/api/v1/me/tour", data={"version": "3"}).status_code == 204
    assert client.post("/api/v1/me/tour", data={"version": "2"}).status_code == 204
    assert _tour(_dashboard(client))["seen"] == 3


def test_tour_endpoint_rejects_out_of_range(client, completed_setup):
    for bad in ("0", str(tour.TOUR_VERSION + 1)):
        r = client.post("/api/v1/me/tour", data={"version": bad})
        assert r.status_code == 422, (bad, r.text)


def test_tour_endpoint_rejects_bearer(client, completed_setup):
    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "tour", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    client.cookies.delete("session")
    r = client.post(
        "/api/v1/me/tour",
        data={"version": "1"},
        headers={"Authorization": f"Bearer {issued['token']}"},
    )
    assert r.status_code == 403


def test_tour_endpoint_requires_login(client, completed_setup):
    client.post("/api/v1/auth/logout")
    r = client.post("/api/v1/me/tour", data={"version": "1"})
    assert r.status_code == 401


# --- Auto-Start -------------------------------------------------------------

def test_autostart_waits_for_terms(client, completed_setup):
    """Solange das Nutzungsbedingungen-Modal offen ist, startet nichts."""
    html = _dashboard(client)
    assert 'id="terms-modal"' in html
    assert _tour(html)["autostart"] is None

    _accept_terms(client)
    assert _tour(_dashboard(client))["autostart"] == "full"


def test_autostart_new_after_update(client, completed_setup, monkeypatch):
    _accept_terms(client)
    client.post("/api/v1/me/tour", data={"version": "1"})
    monkeypatch.setattr(tour, "TOUR_VERSION", 2)
    cfg = _tour(_dashboard(client))
    assert cfg["autostart"] == "new"
    assert cfg["current"] == 2


# --- Ziele + Feature-Schalter -----------------------------------------------

def test_every_step_target_is_in_dashboard(client, completed_setup, db, previews_on):
    _set_transfers(db, True)
    _set_features(db, **ALL_ON)
    html = _dashboard(client)
    for step in tour.STEPS:
        if step.target:
            assert f'data-tour="{step.target}"' in html, step.id
    ids = [s["id"] for s in _tour(html)["steps"]]
    assert ids == [s.id for s in tour.STEPS]


def test_transfers_disabled_drops_postkorb_step(client, completed_setup, db):
    _set_transfers(db, False)
    html = _dashboard(client)
    assert "postkorb" not in [s["id"] for s in _tour(html)["steps"]]
    assert 'data-tour="postkorb"' not in html
    assert "postkorb-drop" not in [s["id"] for s in _tour(html)["steps"]]
    assert 'data-hs-drop="postkorb"' not in html
    postkorb = next(s for s in tour.STEPS if s.id == "postkorb")
    assert str(escape(postkorb.text)) not in client.get("/hilfe").text


def test_whats_new_disabled_when_up_to_date(client, completed_setup):
    _accept_terms(client)
    # Solange Neues im Rundgang wartet: Marke im Menü und Knopf auf „Was ist neu?“.
    assert 'data-hs="nav-neu-badge"' in _dashboard(client)
    assert 'data-tour-start="new"' in client.get("/hilfe/neu").text
    client.post("/api/v1/me/tour", data={"version": str(tour.TOUR_VERSION)})
    assert 'data-hs="nav-neu-badge"' not in _dashboard(client)
    assert 'data-tour-start="new"' not in client.get("/hilfe/neu").text


def test_whats_new_lists_steps_since_last_seen(client, completed_setup, db, previews_on):
    """Bestandskonten bekommen genau die Schritte, die seit ihrem Stand dazukamen."""
    _set_transfers(db, True)
    _set_features(db, **ALL_ON)
    assert tour.TOUR_VERSION == 10
    _accept_terms(client)

    def fresh_after(seen: int) -> list[str]:
        db.execute(text("UPDATE users SET tour_seen_version = :v"), {"v": seen})
        db.commit()
        cfg = _tour(_dashboard(client))
        assert cfg["autostart"] == "new"
        return [s["id"] for s in cfg["steps"] if not s["frame"] and s["since"] > cfg["seen"]]

    assert fresh_after(1) == ["postkorb-drop", "previews", *V4, "scorm", "ui-mode", *V7, *V8, *V9, *V10]
    assert fresh_after(2) == ["previews", *V4, "scorm", "ui-mode", *V7, *V8, *V9, *V10]
    assert fresh_after(3) == [*V4, "scorm", "ui-mode", *V7, *V8, *V9, *V10]
    assert fresh_after(4) == ["scorm", "ui-mode", *V7, *V8, *V9, *V10]
    assert fresh_after(5) == ["ui-mode", *V7, *V8, *V9, *V10]
    assert fresh_after(6) == [*V7, *V8, *V9, *V10]
    assert fresh_after(7) == [*V8, *V9, *V10]
    assert fresh_after(8) == [*V9, *V10]
    assert fresh_after(9) == V10
    html = _dashboard(client)
    assert 'data-hs-drop="postkorb"' in html
    assert 'data-tour="previews-toggle"' in html


# --- /hilfe -----------------------------------------------------------------

def test_hilfe_lists_steps(client, completed_setup, db, previews_on):
    _set_transfers(db, True)
    _set_features(db, **ALL_ON)
    html = client.get("/hilfe").text
    for step in tour.STEPS:
        if step.frame:
            assert str(escape(step.title)) not in html, step.id
        else:
            assert str(escape(step.title)) in html, step.id
            assert str(escape(step.text)) in html, step.id


def test_hilfe_requires_login(client, completed_setup):
    client.post("/api/v1/auth/logout")
    r = client.get("/hilfe", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/"


# --- Text und Schritte je Feature-Schalter -----------------------------------

BULK = next(st for st in tour.STEPS if st.id == "bulk")
BULK_WITHOUT_TRANSFERS = dict(BULK.text_without)["transfers"]


def _step(html: str, step_id: str) -> dict:
    return next(st for st in _tour(html)["steps"] if st["id"] == step_id)


def test_bulk_text_mentions_sending_only_with_transfers(client, completed_setup, db):
    _set_transfers(db, True)
    assert "senden" in _step(_dashboard(client), "bulk")["text"]
    assert str(escape(BULK.text)) in client.get("/hilfe").text

    _set_transfers(db, False)
    step = _step(_dashboard(client), "bulk")
    assert step["text"] == BULK_WITHOUT_TRANSFERS
    assert "senden" not in step["text"]
    assert "text_without" not in step
    hilfe = client.get("/hilfe").text
    assert str(escape(BULK_WITHOUT_TRANSFERS)) in hilfe
    assert str(escape(BULK.text)) not in hilfe


def test_tour_texts_are_plain_text():
    for st in tour.STEPS:
        for text_ in (st.text, *(t for _, t in st.text_without)):
            assert "<" not in text_ and ">" not in text_, st.id


def test_previews_disabled_drops_step_button_and_help(client, completed_setup, db, previews_off):
    _set_transfers(db, True)
    html = _dashboard(client)
    assert "previews" not in [st["id"] for st in _tour(html)["steps"]]
    assert 'data-tour="previews-toggle"' not in html
    hilfe = client.get("/hilfe").text
    assert 'id="hilfe-previews"' not in hilfe
    assert 'id="hilfe-vorschaubilder-details"' not in hilfe


def test_previews_enabled_shows_step_button_and_help(client, completed_setup, db, previews_on):
    html = _dashboard(client)
    assert "previews" in [st["id"] for st in _tour(html)["steps"]]
    assert 'data-tour="previews-toggle"' in html
    hilfe = client.get("/hilfe").text
    assert 'id="hilfe-previews"' in hilfe
    assert 'id="hilfe-vorschaubilder-details"' in hilfe


def test_whats_new_without_previews(client, completed_setup, db, previews_off):
    """Ohne Vorschauen bleibt „Was ist neu?“ heil: nur Rahmen, kein leerer Schritt."""
    _set_transfers(db, True)
    _set_features(db, privacy=False)
    _accept_terms(client)

    def cfg_after(seen: int) -> dict:
        db.execute(text("UPDATE users SET tour_seen_version = :v"), {"v": seen})
        db.commit()
        return _tour(_dashboard(client))

    def fresh(cfg: dict) -> list[str]:
        return [st["id"] for st in cfg["steps"] if not st["frame"] and st["since"] > cfg["seen"]]

    assert fresh(cfg_after(1)) == ["postkorb-drop", "ui-mode"]
    cfg = cfg_after(3)
    assert cfg["autostart"] == "new"
    # Seit Version 3 nur der Schritt zum Modus; Rahmen da, alle Schritte vollständig.
    assert fresh(cfg) == ["ui-mode"]
    assert {"welcome", "done"} <= {st["id"] for st in cfg["steps"]}
    assert all(st["title"] and st["text"] for st in cfg["steps"])

    _set_transfers(db, False)
    assert fresh(cfg_after(1)) == ["ui-mode"]


# --- Schritte seit Version 4 -------------------------------------------------

V4 = ["privacy-check", "expiry-reminders", "mcp"]
# Linksammlung und Videos (Version 7)
V7 = ["links", "video"]
# Video-Umwandlung (Version 8)
V8 = ["video-convert"]
# YouTube-Seiten (Version 9)
V9 = ["youtube"]
# Version 10: Mein Wissen (ADR 0015)
V10 = ["knowledge"]


@pytest.mark.parametrize(
    ("features", "expected"),
    [
        (dict(), []),
        (dict(links=True), ["links"]),
        (dict(video=True), ["video"]),
        (dict(links=True, video=True), V7),
    ],
)
def test_v7_steps_follow_switches(client, completed_setup, db, previews_on, features, expected):
    """Linksammlung und Videos erscheinen nur, wenn die Instanz sie eingeschaltet hat."""
    _set_transfers(db, True)
    _set_features(db, **features)
    _accept_terms(client)
    client.post("/api/v1/me/tour", data={"version": "6"})
    cfg = _tour(_dashboard(client))
    assert cfg["autostart"] == "new"
    fresh = [s["id"] for s in cfg["steps"] if not s["frame"] and s["since"] > cfg["seen"]]
    assert fresh == expected
    hilfe = client.get("/hilfe").text
    for sid in V7:
        assert (f'id="hilfe-{sid}"' in hilfe) == (sid in expected), sid


@pytest.mark.parametrize(
    ("features", "expected"),
    [
        (dict(), []),
        (dict(video=True), []),
        # Umwandlung braucht die Videos selbst
        (dict(convert=True), []),
        (dict(video=True, convert=True), V8),
    ],
)
def test_v8_step_follows_switches(client, completed_setup, db, previews_on, features, expected):
    """„Videos vom iPad umwandeln“ nur, wenn das Konto wirklich umwandeln darf."""
    _set_transfers(db, True)
    _set_features(db, **features)
    _accept_terms(client)
    client.post("/api/v1/me/tour", data={"version": "7"})
    cfg = _tour(_dashboard(client))
    fresh = [s["id"] for s in cfg["steps"] if not s["frame"] and s["since"] > cfg["seen"]]
    assert fresh == expected
    assert ('id="hilfe-video-convert"' in client.get("/hilfe").text) == bool(expected)


def test_v8_step_needs_service(client, completed_setup, db, previews_on, monkeypatch):
    """Ohne TRANSCODER_TOKEN fehlt der Schritt, auch mit eingeschaltetem Schalter."""
    monkeypatch.setattr(video_jobs, "configured", lambda: False)
    _set_features(db, video=True, convert=True)
    _accept_terms(client)
    ids = [s["id"] for s in _tour(_dashboard(client))["steps"]]
    assert "video" in ids and "video-convert" not in ids


def test_v8_step_follows_permission(client, completed_setup, db, previews_on, make_teacher):
    """Wem das Recht „Videos umwandeln lassen“ fehlt, dem zeigt der Rundgang den Schritt nicht."""
    from app.models import User
    from app.services import permissions

    _set_features(db, video=True, convert=True)
    teacher, tid = make_teacher()
    _accept_terms(teacher)
    assert "video-convert" in [s["id"] for s in _tour(_dashboard(teacher))["steps"]]
    permissions.set_override(db, target=db.get(User, tid), key="feature.video_convert",
                             granted=False, actor_user_id=None)
    db.commit()
    ids = [s["id"] for s in _tour(_dashboard(teacher))["steps"]]
    assert "video" in ids and "video-convert" not in ids


def test_v8_step_has_target_and_comes_before_help():
    ids = [s.id for s in tour.STEPS]
    step = {s.id: s for s in tour.STEPS}["video-convert"]
    assert step.target == "dropzone" and step.since == 8
    assert step.requires == "video_convert" and step.ui == "ui.video_convert"
    assert ids.index("video") < ids.index("video-convert") < ids.index("help")


def test_v7_steps_have_targets_and_come_before_help():
    ids = [s.id for s in tour.STEPS]
    steps = {s.id: s for s in tour.STEPS}
    assert steps["links"].target == "links" and steps["video"].target == "dropzone"
    for sid in V7:
        assert steps[sid].since == 7 and steps[sid].requires and steps[sid].ui
        assert ids.index(sid) < ids.index("help")


@pytest.mark.parametrize(
    ("features", "expected"),
    [
        (dict(privacy=False), []),
        (dict(privacy=True), ["privacy-check"]),
        # Erinnerung nur mit Schalter UND Mailversand
        (dict(privacy=False, reminders=True, smtp=False), []),
        (dict(privacy=False, reminders=True, smtp=True), ["expiry-reminders"]),
        (dict(privacy=False, reminders=False, smtp=True), []),
        # MCP nur mit API-Tokens UND mcp_enabled
        (dict(privacy=False, tokens=True, mcp=False), []),
        (dict(privacy=False, tokens=False, mcp=True), []),
        (dict(privacy=False, tokens=True, mcp=True), ["mcp"]),
        (ALL_ON, V4),
    ],
)
def test_v4_steps_follow_switches(client, completed_setup, db, previews_on, features, expected):
    _set_transfers(db, True)
    _set_features(db, **features)
    _accept_terms(client)
    ids = [s["id"] for s in _tour(_dashboard(client))["steps"]]
    assert [i for i in ids if i in V4] == expected
    hilfe = client.get("/hilfe").text
    for step in tour.STEPS:
        if step.id in V4:
            assert (f'id="hilfe-{step.id}"' in hilfe) == (step.id in expected), step.id


def test_whats_new_after_v4_only_lists_active_v4_steps(client, completed_setup, db, previews_on):
    """Wie eine Schul-Instanz (Erinnerung und MCP aus): „Was ist neu?“ zeigt nur den Check."""
    _set_transfers(db, True)
    _set_features(db, privacy=True, reminders=False, mcp=False)
    _accept_terms(client)
    client.post("/api/v1/me/tour", data={"version": "3"})
    cfg = _tour(_dashboard(client))
    assert cfg["autostart"] == "new"
    fresh = [s["id"] for s in cfg["steps"] if not s["frame"] and s["since"] > cfg["seen"]]
    assert fresh == ["privacy-check", "ui-mode"]

    _set_features(db, privacy=False, reminders=False, mcp=False)
    cfg = _tour(_dashboard(client))
    fresh = [s["id"] for s in cfg["steps"] if not s["frame"] and s["since"] > cfg["seen"]]
    assert fresh == ["ui-mode"]  # Standard- und Expertenmodus gilt überall
    assert {"welcome", "done"} <= {s["id"] for s in cfg["steps"]}


def test_v4_steps_are_centered_and_before_help():
    ids = [s.id for s in tour.STEPS]
    for sid in V4:
        step = next(s for s in tour.STEPS if s.id == sid)
        assert step.target is None and step.since == 4 and step.requires
        assert ids.index(sid) < ids.index("help")


@pytest.mark.parametrize(("features", "expected"), [(dict(), []), (dict(youtube=True), V9)])
def test_v9_step_follows_switch(client, completed_setup, db, previews_on, features, expected):
    """„YouTube-Videos teilen“ nur mit eingeschaltetem Schalter."""
    _set_transfers(db, True)
    _set_features(db, **features)
    _accept_terms(client)
    client.post("/api/v1/me/tour", data={"version": "8"})
    cfg = _tour(_dashboard(client))
    fresh = [s["id"] for s in cfg["steps"] if not s["frame"] and s["since"] > cfg["seen"]]
    assert fresh == expected
    assert ('id="hilfe-youtube"' in client.get("/hilfe").text) == bool(expected)


def test_youtube_step_mentions_offline_only_when_on():
    """Der Schritt nennt „offline vorhalten“ nur, wenn die Offline-Kopie erlaubt ist (ADR 0014)."""
    def text(**kw):
        steps = tour.steps_for(transfers_enabled=True, previews_enabled=True, youtube_enabled=True, **kw)
        return next(s for s in steps if s.id == "youtube").text

    assert "offline vorhalten" in text(youtube_offline_enabled=True)
    assert "offline" not in text(youtube_offline_enabled=False)
