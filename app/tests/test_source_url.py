"""Open-Source-Hinweis und Quellcode (AGPL §13, Einstellung ``source_url``).

Vorgabe aus dem Code, Änderung nur durch Superadmins, nur ``https://``. Der
Verweis lässt sich nicht ausblenden: ``/ueber``, Fußzeilen, Impressum und
Hilfe-Menü zeigen ihn immer. ``/healthz`` bleibt unverändert.
"""
from __future__ import annotations

import pytest

from app.services import group_settings
from app.services import permissions as perms
from app.services import settings as settings_repo
from app.tests.test_groups import _user as _account
from app.tests.test_groups import login  # noqa: F401 — Fixture
from app.tests.test_help import _public_on

_SETTINGS = "/api/v1/admin/settings"
DEFAULT = "https://github.com/htmlshare-de/htmlshare"


def _menu(c) -> str:
    return c.get("/dashboard").text


def test_default_and_owner():
    assert settings_repo.DEFAULTS["source_url"] == DEFAULT
    assert perms.setting_owner("source_url") == "system.settings"
    assert "source_url" in group_settings.INSTANCE_ONLY
    assert "source_url" not in group_settings.SPECS


def _anon():
    from fastapi.testclient import TestClient

    from app.main import app

    return TestClient(app, base_url="http://share.example.org")


def test_link_in_help_menu(client, completed_setup, make_teacher):
    teacher, _ = make_teacher()
    for c in (client, teacher):
        html = _menu(c)
        assert 'data-hs="nav-ueber"' in html
        assert "Über HTMLShare (Open Source)" in html


def test_about_page_without_login(client, completed_setup):
    with _anon() as anon:
        r = anon.get("/ueber")
        assert r.status_code == 200
        assert "Open-Source-Software" in r.text
        assert f'href="{DEFAULT}"' in r.text
        assert 'data-hs="ueber-original"' not in r.text
        assert 'data-hs="ueber-version"' not in r.text
    assert 'data-hs="ueber-version"' in client.get("/ueber").text


def test_footer_on_login_privacy_and_landing_note_in_imprint(client, completed_setup, db):
    settings_repo.set_value(db, "imprint_text", "Impressum der Instanz.")
    settings_repo.set_value(db, "privacy_text", "Datenschutz der Instanz.")
    db.commit()
    with _anon() as anon:
        for path in ("/anmelden", "/datenschutz"):
            html = anon.get(path).text
            assert 'data-hs="fuss-quellcode"' in html, path
            assert f'href="{DEFAULT}"' in html, path
        html = anon.get("/impressum").text
        assert 'data-hs="impressum-open-source"' in html
        assert f">{DEFAULT}</a>" in html
        assert 'data-hs="impressum-open-source"' not in anon.get("/datenschutz").text


def test_footer_on_landing_page(client, completed_setup, db, monkeypatch):
    from app.services import landing

    monkeypatch.setattr(landing, "landing_url", lambda db: "https://pages.example.org/p/info")
    with _anon() as anon:
        html = anon.get("/").text
        assert "landing-frame" in html
        assert 'data-hs="fuss-quellcode"' in html


def test_superadmin_changes_address_original_stays(client, completed_setup, db):
    data = client.get(_SETTINGS).json()["data"]
    assert data["source_url"] == DEFAULT
    assert "source_url" in data["editable"]
    assert 'data-hs="source-url-settings"' in client.get("/admin/system").text

    own = "https://git.example.org/schule/htmlshare"
    r = client.put(_SETTINGS, json={"source_url": f"  {own}  "})
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get_scalar(db, "source_url") == own
    with _anon() as anon:
        for path in ("/ueber", "/anmelden"):
            html = anon.get(path).text
            assert f'href="{own}"' in html, path
            assert f'href="{DEFAULT}"' in html, path


@pytest.mark.parametrize("stored", ["", "javascript:alert(1)"])
def test_cannot_be_hidden(client, completed_setup, db, stored):
    """Leer oder Unsinn in der Datenbank: Es bleibt das Originalprojekt."""
    settings_repo.set_value(db, "source_url", stored)
    db.commit()
    assert settings_repo.source_url(db) == DEFAULT
    with _anon() as anon:
        for path in ("/ueber", "/anmelden"):
            html = anon.get(path).text
            assert f'href="{DEFAULT}"' in html, path
            assert "javascript:alert(1)" not in html, path


@pytest.mark.parametrize("same", [DEFAULT + "/", DEFAULT + ".git", DEFAULT.upper().replace("HTTPS", "https")])
def test_same_repository_is_not_listed_twice(db, same):
    settings_repo.set_value(db, "source_url", same)
    db.commit()
    assert settings_repo.source_context(db)["source_original"] is None


@pytest.mark.parametrize("bad", [
    "http://github.com/htmlshare-de/htmlshare",
    "javascript:alert(1)",
    "https://",
    "github.com/htmlshare-de/htmlshare",
    "https://example.org/mit leerzeichen",
    "https://example.org/" + "x" * 500,
])
def test_only_https_addresses(client, completed_setup, db, bad):
    r = client.put(_SETTINGS, json={"source_url": bad})
    assert r.status_code == 422, (bad, r.text)
    db.expire_all()
    assert settings_repo.source_url(db) == DEFAULT


def test_admin_without_superadmin_gets_403(client, completed_setup, db, login):
    _account(db, "a@example.com", "admin")
    admin = login("a@example.com")
    data = admin.get(_SETTINGS).json()["data"]
    assert "source_url" not in data["editable"]
    r = admin.put(_SETTINGS, json={"source_url": "https://evil.example.org/"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "SETTING_FORBIDDEN"
    r = admin.put(_SETTINGS, json={"app_name": "Neu", "source_url": "https://evil.example.org/"})
    assert r.status_code == 403 and r.json()["error"]["field"] == "source_url"
    db.expire_all()
    assert settings_repo.source_url(db) == DEFAULT


def test_link_in_public_help_footer(client, completed_setup, db):
    _public_on(db)
    with _anon() as anon:
        html = anon.get("/info/hilfe").text
        assert 'data-hs="fuss-quellcode"' in html
        assert f'href="{DEFAULT}"' in html
        faq = anon.get("/info/hilfe/haeufige-fragen").text
        assert 'href="/ueber"' in faq
        assert f'href="{DEFAULT}"' in faq


def test_healthz_unchanged(client):
    body = client.get("/healthz").json()
    assert "source" not in body and "source_url" not in body


def test_attribution_notice_is_fixed(client, completed_setup, db):
    """Urheberhinweis (NOTICE, AGPL §7(b)): nur Text, immer da, auch mit eigener Adresse."""
    with _anon() as anon:
        html = anon.get("/ueber").text
        assert 'data-hs="ueber-urheber"' in html
        assert "Basiert auf HTMLShare, © Marc Hötten-Löns" in html
        assert "AGPL-3.0-or-later" in html
    settings_repo.set_value(db, "source_url", "https://git.example.org/schule/htmlshare")
    settings_repo.set_value(db, "app_name", "Lernseiten Musterschule")
    db.commit()
    with _anon() as anon:
        html = anon.get("/ueber").text
        assert 'data-hs="ueber-urheber"' in html
        assert "github.com/htmlshare-de/htmlshare" in html
        assert "<img" not in html.split('data-hs="ueber-urheber"')[1].split("</p>")[0]
