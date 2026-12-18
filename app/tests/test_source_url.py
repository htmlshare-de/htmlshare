"""Link „Quellcode (AGPL)“ (AGPL §13, Einstellung ``source_url``).

Vorgabe aus dem Code, Änderung nur durch Superadmins, nur ``https://``,
leer blendet den Link aus. Der Link steht im Hilfe-Menü und im Fuß der
öffentlichen Hilfe; ``/healthz`` bleibt unverändert.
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


def test_link_in_help_menu_by_default(client, completed_setup, make_teacher):
    teacher, _ = make_teacher()
    for c in (client, teacher):
        html = _menu(c)
        assert 'data-hs="nav-quellcode"' in html
        assert f'href="{DEFAULT}"' in html
        assert "Quellcode (AGPL)" in html


def test_superadmin_changes_and_clears(client, completed_setup, db):
    data = client.get(_SETTINGS).json()["data"]
    assert data["source_url"] == DEFAULT
    assert "source_url" in data["editable"]
    assert 'data-hs="source-url-settings"' in client.get("/admin/system").text

    own = "https://git.example.org/schule/htmlshare"
    r = client.put(_SETTINGS, json={"source_url": f"  {own}  "})
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get_scalar(db, "source_url") == own
    assert f'href="{own}"' in _menu(client)

    r = client.put(_SETTINGS, json={"source_url": ""})
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.source_url(db) == ""
    assert 'data-hs="nav-quellcode"' not in _menu(client)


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


def test_invalid_stored_value_hides_link(client, completed_setup, db):
    """Ein von Hand in die Datenbank geschriebener Unsinn wird nie zum Link."""
    settings_repo.set_value(db, "source_url", "javascript:alert(1)")
    db.commit()
    assert settings_repo.source_url(db) == ""
    html = _menu(client)
    assert 'data-hs="nav-quellcode"' not in html
    assert "javascript:alert(1)" not in html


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
    # Den Link sieht auch der Admin.
    assert f'href="{DEFAULT}"' in _menu(admin)


def test_link_in_public_help_footer(client, completed_setup, db):
    from fastapi.testclient import TestClient

    from app.main import app

    _public_on(db)
    with TestClient(app, base_url="http://share.example.org") as anon:
        html = anon.get("/info/hilfe").text
        assert 'data-hs="hilfe-quellcode"' in html
        assert f'href="{DEFAULT}"' in html
        settings_repo.set_value(db, "source_url", "")
        db.commit()
        assert 'data-hs="hilfe-quellcode"' not in anon.get("/info/hilfe").text


def test_healthz_unchanged(client):
    body = client.get("/healthz").json()
    assert "source" not in body and "source_url" not in body
