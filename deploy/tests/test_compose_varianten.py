"""TLS-Varianten als Compose-Ergänzungen (docs/selfhosting/02-tls-und-proxy.md).

- Vorgabe (B): nur docker-compose.yml, die App lauscht auf APP_PORT, kein Caddy.
- A: docker-compose.caddy.yml, Caddy mit Let's Encrypt.
- C: zusätzlich docker-compose.tls-dateien.yml, Caddy mit eigenen Dateien.

Statische Prüfungen laufen überall. ``docker compose config`` braucht die
Compose-CLI (kein Daemon) und läuft deshalb nur auf POSIX mit Docker, in CI
im Job „Deploy-Skripte“. Den Weg über einen echten Caddy prüft das nicht; den
zeigt die Anleitung (Abschnitt „Prüfen“).
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BASE = REPO / "docker-compose.yml"
CADDY = REPO / "docker-compose.caddy.yml"
DATEIEN = REPO / "docker-compose.tls-dateien.yml"
CADDYFILE = REPO / "deploy" / "caddy" / "Caddyfile"
CADDYFILE_DATEIEN = REPO / "deploy" / "caddy" / "Caddyfile.dateien"
ENV_EXAMPLE = REPO / ".env.example"

ENV = {
    "COMPOSE_PROJECT_NAME": "tlsprobe",
    "POSTGRES_USER": "u",
    "POSTGRES_PASSWORD": "p",
    "POSTGRES_DB": "d",
    "APP_SECRET": "x",
    "ENCRYPTION_KEY": "x",
    "APP_PORT": "8123",
}
HOSTS = {"SHARE_HOST": "share.example.org", "PAGES_HOST": "pages.example.org"}


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _addresses(text: str, key: str) -> list[str]:
    return re.findall(rf"^\s*(?:-\s*)?{key}:\s*([0-9./]+)\s*$", text, re.M)


# --- Statisch ---------------------------------------------------------------------


def test_caddy_image_is_pinned():
    images = re.findall(r"^\s*image:\s*(\S+)", _text(CADDY), re.M)
    assert images and all(re.fullmatch(r"caddy:\d+\.\d+\.\d+-alpine", i) for i in images), images


def test_trusted_proxy_is_exactly_caddy():
    text = _text(CADDY)
    trusted = re.search(r"^\s*TRUSTED_PROXIES:\s*(\S+)\s*$", text, re.M).group(1)
    caddy_ip = re.search(r"caddy:.*?ipv4_address:\s*(\S+)", text, re.S).group(1)
    assert trusted == caddy_ip
    (subnet,) = _addresses(text, "subnet")
    addresses = _addresses(text, "ipv4_address")
    assert len(addresses) == 2 and len(set(addresses)) == 2  # App und Caddy, verschieden
    assert all(ipaddress.ip_address(a) in ipaddress.ip_network(subnet) for a in addresses)


def test_caddyfiles_serve_both_hosts_and_keep_host_header():
    for path in (CADDYFILE, CADDYFILE_DATEIEN):
        text = _text(path)
        assert "{$SHARE_HOST}, {$PAGES_HOST} {" in text, path.name
        assert "reverse_proxy app:8000" in text, path.name
        # Den Host-Header überschreibt niemand; services/hosts.py braucht ihn.
        assert "header_up Host" not in text and "X-Forwarded-Host" not in text, path.name
    assert "tls /certs/fullchain.pem /certs/privkey.pem" in _text(CADDYFILE_DATEIEN)
    assert "tls " not in _text(CADDYFILE)


def test_env_example_names_every_variable_of_the_variants():
    env = _text(ENV_EXAMPLE)
    for name in ("SHARE_HOST", "PAGES_HOST", "ACME_EMAIL", "TLS_CERT_DIR"):
        assert re.search(rf"^# {name}=", env, re.M), name
    for files in (
        "docker-compose.yml:docker-compose.caddy.yml",
        "docker-compose.yml:docker-compose.caddy.yml:docker-compose.tls-dateien.yml",
    ):
        assert f"COMPOSE_FILE={files}\n" in env, files


# --- docker compose config ---------------------------------------------------------


def _compose_available() -> bool:
    if os.name == "nt" or shutil.which("docker") is None:
        return False
    return subprocess.run(["docker", "compose", "version"], capture_output=True).returncode == 0


needs_compose = pytest.mark.skipif(not _compose_available(), reason="braucht docker compose (POSIX)")


def _config(tmp_path: Path, *files: Path, **extra: str) -> subprocess.CompletedProcess:
    env_file = tmp_path / ".env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in (ENV | extra).items()), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("COMPOSE_FILE", "COMPOSE_PROJECT_NAME")}
    for key in ("SHARE_HOST", "PAGES_HOST", "ACME_EMAIL", "TLS_CERT_DIR", "TRUSTED_PROXIES"):
        env.pop(key, None)
    args = ["docker", "compose", "--env-file", str(env_file)]
    for f in files:
        args += ["-f", str(f)]
    return subprocess.run(
        [*args, "config", "--format", "json"], cwd=REPO, env=env, capture_output=True, text=True
    )


def _services(p: subprocess.CompletedProcess) -> dict:
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)["services"]


@needs_compose
def test_default_has_no_caddy_and_app_on_app_port(tmp_path):
    s = _services(_config(tmp_path, BASE))
    assert "caddy" not in s
    assert [(x.get("host_ip"), str(x["published"]), x["target"]) for x in s["app"]["ports"]] in (
        [(None, "8123", 8000)],
        [("", "8123", 8000)],
    )


@needs_compose
def test_variant_a(tmp_path):
    s = _services(_config(tmp_path, BASE, CADDY, **HOSTS))
    app, caddy = s["app"], s["caddy"]
    # App nur noch an 127.0.0.1 (Healthcheck von deploy.sh), von außen nur Caddy.
    assert [(x.get("host_ip"), x["target"]) for x in app["ports"]] == [("127.0.0.1", 8000)]
    assert sorted((str(x["published"]), x.get("protocol", "tcp")) for x in caddy["ports"]) == [
        ("443", "tcp"), ("443", "udp"), ("80", "tcp"),
    ]
    assert app["environment"]["TRUSTED_PROXIES"] == caddy["networks"]["edge"]["ipv4_address"]
    assert caddy["environment"]["SHARE_HOST"] == "share.example.org"
    assert caddy["depends_on"]["app"]["condition"] == "service_healthy"
    # edge verbindet nur App und Caddy; Datenbank und Renderer bleiben draußen.
    assert {n for n, svc in s.items() if "edge" in (svc.get("networks") or {})} == {"app", "caddy"}
    assert set(caddy["networks"]) == {"edge"}
    mounts = {v["target"]: v for v in caddy["volumes"]}
    assert mounts["/etc/caddy/Caddyfile"]["source"].endswith("deploy/caddy/Caddyfile")
    assert mounts["/etc/caddy/Caddyfile"].get("read_only") is True
    assert mounts["/data"]["source"] == "caddy-data"


@needs_compose
def test_variant_a_needs_both_hosts(tmp_path):
    p = _config(tmp_path, BASE, CADDY, SHARE_HOST="share.example.org")
    assert p.returncode != 0 and "PAGES_HOST" in p.stderr


@needs_compose
def test_variant_c(tmp_path):
    certs = tmp_path / "certs"
    certs.mkdir()
    s = _services(_config(tmp_path, BASE, CADDY, DATEIEN, TLS_CERT_DIR=str(certs), **HOSTS))
    mounts = {v["target"]: v for v in s["caddy"]["volumes"]}
    assert set(mounts) == {"/etc/caddy/Caddyfile", "/certs", "/data", "/config"}
    assert mounts["/etc/caddy/Caddyfile"]["source"].endswith("deploy/caddy/Caddyfile.dateien")
    assert mounts["/certs"]["source"] == str(certs) and mounts["/certs"].get("read_only") is True


@needs_compose
def test_variant_c_needs_cert_dir(tmp_path):
    p = _config(tmp_path, BASE, CADDY, DATEIEN, **HOSTS)
    assert p.returncode != 0 and "TLS_CERT_DIR" in p.stderr
