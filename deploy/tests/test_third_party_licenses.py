"""Jede mitgelieferte Bibliothek hat ihren Lizenztext (THIRD_PARTY_LICENSES.md).

scripts/fetch-vendor.sh pinnt die Versionen und lädt je Bibliothek den
Lizenztext derselben Version. Diese Prüfung hält Skript und Liste gleich.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = (REPO / "scripts" / "fetch-vendor.sh").read_text(encoding="utf-8")
LIST = (REPO / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")


def _versions() -> dict[str, str]:
    return dict(re.findall(r'^([A-Z_]+)_VERSION="([^"]+)"', SCRIPT, re.M))


def _lic_lines() -> list[tuple[str, str]]:
    return re.findall(r'^lic (\S+)\s+"([^"]+)"', SCRIPT, re.M)


def test_every_pinned_library_gets_a_license_text():
    versions = _versions()
    used = {v for _, url in _lic_lines() for v in re.findall(r"\$\{([A-Z_]+)_VERSION\}", url)}
    assert set(versions) == used, f"ohne Lizenztext: {sorted(set(versions) - used)}"


def test_list_names_each_text_with_its_version():
    versions = _versions()
    for target, url in _lic_lines():
        (var,) = re.findall(r"\$\{([A-Z_]+)_VERSION\}", url)
        row = next((line for line in LIST.splitlines() if f"`{target}`" in line), None)
        assert row, f"{target} fehlt in THIRD_PARTY_LICENSES.md"
        assert f"| {versions[var]} |" in row, f"{target}: Version {versions[var]} nicht in der Liste"


def test_license_urls_use_the_pinned_version():
    for target, url in _lic_lines():
        assert url.startswith("https://cdn.jsdelivr.net/"), target
        assert "latest" not in url and re.search(r"@v?\$\{[A-Z_]+_VERSION\}/", url), target
