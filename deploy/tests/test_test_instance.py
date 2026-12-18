"""Vorlage der Test-Instanz (deploy/test-instance).

Statische Prüfungen laufen überall. ``docker compose config`` braucht die
Compose-CLI (kein Daemon) und POSIX-Pfadtrenner in ``COMPOSE_FILE``.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TI = REPO / "deploy" / "test-instance"
OVERRIDE = TI / "compose.test.yml"
ENV_EXAMPLE = TI / "env.test.example"


def _env(path: Path) -> dict[str, str]:
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def test_env_template_is_the_test_instance():
    env = _env(ENV_EXAMPLE)
    assert env["COMPOSE_PROJECT_NAME"] == "htmlshare-test"
    assert env["HTMLSHARE_INSTANCE"] == "test"
    assert env["COMPOSE_FILE"] == "docker-compose.yml:deploy/test-instance/compose.test.yml"
    # Keine echten Schlüssel in der Vorlage.
    assert env["TS_AUTHKEY_SHARE"] == "" and env["TS_AUTHKEY_PAGES"] == ""
    for key in ("APP_SECRET", "ENCRYPTION_KEY", "RENDERER_TOKEN", "POSTGRES_PASSWORD"):
        assert env[key] == "change-me"


def test_env_template_covers_every_variable_of_base_compose():
    """Alles, was docker-compose.yml ohne Vorgabe braucht, steht in der Vorlage."""
    env = _env(ENV_EXAMPLE)
    base = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    needed = set(re.findall(r"\$\{([A-Z_]+)\}", base)) - {"COMPOSE_PROJECT_NAME"}
    assert needed <= set(env), needed - set(env)


def _fixed_addresses() -> dict[str, str]:
    """Dienst → feste Adresse in tsproxy, aus compose.test.yml."""
    out, service = {}, None
    for line in OVERRIDE.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^  ([a-z][\w-]*):\s*$", line)
        if m:
            service = m.group(1)
        m = re.search(r"ipv4_address:\s*([\d.]+)", line)
        if m:
            out[service] = m.group(1)
    return out


def test_trusted_proxies_are_exactly_the_sidecars():
    fixed = _fixed_addresses()
    assert _env(ENV_EXAMPLE)["TRUSTED_PROXIES"].split(",") == [fixed["ts-share"], fixed["ts-pages"]]


def test_every_service_in_tsproxy_has_a_distinct_fixed_address():
    """Sonst nimmt Docker der App die Adresse eines Sidecars weg (Erststart 08.11.2026)."""
    fixed = _fixed_addresses()
    assert set(fixed) == {"app", "ts-share", "ts-pages"}
    assert len(set(fixed.values())) == 3


def test_demo_seed_flag_only_in_test_override():
    assert "HTMLSHARE_DEMO_SEED" not in (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    assert 'HTMLSHARE_DEMO_SEED: "1"' in OVERRIDE.read_text(encoding="utf-8")


def test_mailpit_never_relays():
    text = OVERRIDE.read_text(encoding="utf-8")
    assert not re.search(r"^\s+MP_SMTP_RELAY\w*\s*:", text, re.MULTILINE)


def test_serve_config_proxies_to_app():
    cfg = json.loads((TI / "serve.json").read_text(encoding="utf-8"))
    assert cfg["TCP"] == {"443": {"HTTPS": True}}
    (domain, web), = cfg["Web"].items()
    assert domain == "${TS_CERT_DOMAIN}:443"
    assert web["Handlers"] == {"/": {"Proxy": "http://app:8000"}}


def _compose_available() -> bool:
    if os.name == "nt" or shutil.which("docker") is None:
        return False
    p = subprocess.run(["docker", "compose", "version"], capture_output=True)
    return p.returncode == 0


@pytest.mark.skipif(not _compose_available(), reason="braucht docker compose (POSIX)")
def test_compose_config_resolves_like_on_the_host(tmp_path):
    """Wie auf der VM: nur .env, kein -f — COMPOSE_FILE aus der .env greift."""
    env = os.environ.copy()
    env.pop("COMPOSE_FILE", None)
    env.pop("COMPOSE_PROJECT_NAME", None)
    p = subprocess.run(
        ["docker", "compose", "--env-file", str(ENV_EXAMPLE), "config", "--format", "json"],
        cwd=REPO, env=env, capture_output=True, text=True,
    )
    assert p.returncode == 0, p.stderr
    cfg = json.loads(p.stdout)
    assert cfg["name"] == "htmlshare-test"
    s = cfg["services"]
    assert {"app", "db", "renderer", "ts-share", "ts-pages", "mailpit"} <= set(s)
    assert [(x.get("host_ip"), x["target"]) for x in s["app"]["ports"]] == [("127.0.0.1", 8000)]
    assert s["app"]["environment"]["HTMLSHARE_DEMO_SEED"] == "1"
    assert s["ts-share"]["environment"]["TS_HOSTNAME"] == "htmlshare-test"
    assert s["ts-pages"]["environment"]["TS_HOSTNAME"] == "htmlshare-test-pages"
    for name in ("ts-share", "ts-pages"):
        e = s[name]["environment"]
        assert e["TS_EXTRA_ARGS"] == "--advertise-tags=tag:htmlshare-test"
        assert e["TS_USERSPACE"] == "true"
