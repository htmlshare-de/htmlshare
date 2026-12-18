"""App-Version aus dem Build-Argument."""
from __future__ import annotations

import importlib

import pytest

from app import version


@pytest.fixture
def reload_version(monkeypatch):
    def _reload(value: str | None):
        if value is None:
            monkeypatch.delenv("APP_VERSION", raising=False)
        else:
            monkeypatch.setenv("APP_VERSION", value)
        return importlib.reload(version)

    yield _reload
    monkeypatch.delenv("APP_VERSION", raising=False)
    importlib.reload(version)


@pytest.mark.parametrize(
    "raw, expected",
    [("v0.6.1", "0.6.1"), ("0.6.1", "0.6.1"), ("v0.7.0-rc2", "0.7.0-rc2"), (" v1.2.3 ", "1.2.3")],
)
def test_version_from_build_arg(reload_version, raw, expected):
    assert reload_version(raw).APP_VERSION == expected


@pytest.mark.parametrize("raw", [None, "", "   "])
def test_without_build_arg_dev_version(reload_version, raw):
    mod = reload_version(raw)
    assert mod.APP_VERSION == mod.DEV_VERSION
    assert mod.APP_VERSION.endswith("-dev")


def test_healthz_reports_version(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json()["version"] == version.APP_VERSION
