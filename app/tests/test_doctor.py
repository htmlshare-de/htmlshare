"""Startprüfung der Einstellungen (app/doctor.py), in diesem Release nur Warnung."""
from __future__ import annotations

import logging

import pytest
from fastapi.testclient import TestClient

from app import doctor
from app.models import User
from app.services import crypto, settings as settings_repo

GOOD_KEY = "a" * 64
GOOD_SECRET = "b" * 64
CLEAN = (
    "APP_SECRET={s}\nENCRYPTION_KEY={k}\nPOSTGRES_PASSWORD=abc123def456\n"
    "RENDERER_TOKEN=c0ffee\nTRUSTED_PROXIES=127.0.0.1,10.0.0.0/24\nPREVIEWS_ENABLED=true\n"
).format(s=GOOD_SECRET, k=GOOD_KEY)


def _env(tmp_path, text: str, crlf: bool = False):
    p = tmp_path / ".env"
    p.write_bytes(text.replace("\n", "\r\n" if crlf else "\n").encode("utf-8"))
    return p


def _keys(findings) -> set[tuple[str, str]]:
    return {(f.level, f.key) for f in findings}


def test_clean_file_has_no_findings(tmp_path):
    assert doctor.check_file(_env(tmp_path, CLEAN)) == []
    assert doctor.main(["--env", str(_env(tmp_path, CLEAN))]) == 0


def test_windows_line_endings(tmp_path):
    findings = doctor.check_file(_env(tmp_path, CLEAN, crlf=True))
    assert (doctor.FEHLER, "Datei") in _keys(findings)
    assert doctor.main(["--env", str(_env(tmp_path, CLEAN, crlf=True))]) == 1


def test_placeholders_from_example(tmp_path):
    text = CLEAN.replace(f"APP_SECRET={GOOD_SECRET}", "APP_SECRET=change-me-please-32-byte-hex")
    text = text.replace("POSTGRES_PASSWORD=abc123def456", "POSTGRES_PASSWORD=change-me-please")
    keys = _keys(doctor.check_file(_env(tmp_path, text)))
    assert (doctor.FEHLER, "APP_SECRET") in keys and (doctor.FEHLER, "POSTGRES_PASSWORD") in keys


def test_encryption_key_must_be_64_hex(tmp_path):
    text = CLEAN.replace(GOOD_KEY, "z" * 64)
    assert (doctor.FEHLER, "ENCRYPTION_KEY") in _keys(doctor.check_file(_env(tmp_path, text)))
    text = CLEAN.replace(GOOD_KEY, "a" * 32)
    assert (doctor.FEHLER, "ENCRYPTION_KEY") in _keys(doctor.check_file(_env(tmp_path, text)))


def test_short_app_secret_is_a_warning(tmp_path):
    text = CLEAN.replace(GOOD_SECRET, "kurz-aber-16-zeichen")
    assert _keys(doctor.check_file(_env(tmp_path, text))) == {(doctor.WARNUNG, "APP_SECRET")}


@pytest.mark.parametrize("pw", ["ab@cd", "ab:cd", "ab/cd", "ab?cd", "ab#cd", "ab%cd"])
def test_password_that_breaks_the_url(tmp_path, pw):
    text = CLEAN.replace("POSTGRES_PASSWORD=abc123def456", f"POSTGRES_PASSWORD='{pw}'")
    findings = doctor.check_file(_env(tmp_path, text))
    hit = [f for f in findings if f.key == "POSTGRES_PASSWORD"]
    assert hit and hit[0].level == doctor.FEHLER and hit[0].line == 3


def test_comment_behind_a_value(tmp_path):
    text = CLEAN.replace("RENDERER_TOKEN=c0ffee", "RENDERER_TOKEN= # später setzen")
    keys = _keys(doctor.check_file(_env(tmp_path, text)))
    assert (doctor.WARNUNG, "RENDERER_TOKEN") in keys


def test_value_that_starts_with_hash_in_environment():
    env = {"APP_SECRET": GOOD_SECRET, "ENCRYPTION_KEY": GOOD_KEY, "RENDERER_TOKEN": "# todo"}
    assert (doctor.WARNUNG, "RENDERER_TOKEN") in _keys(doctor.check_environment(env))


def test_trusted_proxies(tmp_path):
    keys = _keys(doctor.check_file(_env(tmp_path, CLEAN.replace("127.0.0.1,10.0.0.0/24", "*"))))
    assert (doctor.WARNUNG, "TRUSTED_PROXIES") in keys
    keys = _keys(doctor.check_file(_env(tmp_path, CLEAN.replace("127.0.0.1,10.0.0.0/24", "proxy.local"))))
    assert (doctor.WARNUNG, "TRUSTED_PROXIES") in keys


def test_previews_without_token(tmp_path):
    text = CLEAN.replace("RENDERER_TOKEN=c0ffee", "RENDERER_TOKEN=")
    assert (doctor.WARNUNG, "RENDERER_TOKEN") in _keys(doctor.check_file(_env(tmp_path, text)))
    text = text.replace("PREVIEWS_ENABLED=true", "PREVIEWS_ENABLED=false")
    assert doctor.check_file(_env(tmp_path, text)) == []


def test_unreadable_database_url():
    env = {"DATABASE_URL": "postgresql+psycopg://u:p@ss@db:5432/"}
    assert (doctor.FEHLER, "DATABASE_URL") in _keys(doctor.check_environment(env))
    env = {"DATABASE_URL": "postgresql+psycopg://u:pw@db:5432/htmlshare"}
    assert doctor.check_environment(env) == []


def test_findings_never_contain_values(tmp_path):
    text = (
        "APP_SECRET=geheim-kurz-16zei\nENCRYPTION_KEY=nicht-hex-geheimnis\n"
        "POSTGRES_PASSWORD='p@ss-geheimnis'\nTRUSTED_PROXIES=*\n"
    )
    for f in doctor.check_file(_env(tmp_path, text)):
        assert "geheim" not in f.as_text()


def test_hosts_after_setup(client, completed_setup, db):
    assert doctor.check_hosts(db) == []
    settings_repo.set_value(db, "pages_host", settings_repo.get_scalar(db, "share_host"))
    db.commit()
    assert (doctor.FEHLER, "pages_host") in _keys(doctor.check_hosts(db))
    settings_repo.set_value(db, "share_host", "https://share.example.org/")
    db.commit()
    assert (doctor.FEHLER, "share_host") in _keys(doctor.check_hosts(db))


def test_hosts_not_checked_before_setup(db):
    assert doctor.check_hosts(db) == []


def test_startup_logs_summary_without_secrets(db, caplog, monkeypatch):
    # Alembic (fileConfig) schaltet beim Migrationstest bestehende Logger ab.
    monkeypatch.setattr(logging.getLogger("app.doctor"), "disabled", False)
    env = {"APP_SECRET": "change-me-please-geheim", "ENCRYPTION_KEY": "kurz-geheim"}
    with caplog.at_level(logging.INFO, logger="app.doctor"):
        findings = doctor.run_startup(db, environ=env)
    assert {f.key for f in findings} >= {"APP_SECRET", "ENCRYPTION_KEY"}
    assert doctor.STARTUP == findings
    text = caplog.text
    assert "Start: HTMLShare" in text and "Startprüfung:" in text
    assert "geheim" not in text


def test_startup_never_raises(db, monkeypatch):
    def boom(_db):
        raise RuntimeError("kaputt")

    monkeypatch.setattr(doctor, "check_hosts", boom)
    assert doctor.run_startup(db, environ={}) == []


def _login(email: str, password: str) -> TestClient:
    from app.main import app

    c = TestClient(app, base_url="http://share.example.org")
    c.__enter__()
    c.get("/healthz")
    c.headers.update({"X-CSRF-Token": c.cookies.get("csrftoken")})
    r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return c


def test_card_for_superadmin_only(client, completed_setup, db, monkeypatch):
    finding = doctor.Finding(doctor.FEHLER, "ENCRYPTION_KEY", "Der Schlüssel muss …", "Mit openssl …")
    monkeypatch.setattr(doctor, "STARTUP", [finding])
    html = client.get("/admin/updates").text
    assert 'data-hs="doctor-card"' in html and "ENCRYPTION_KEY" in html

    db.add(User(email="a@example.com", first_name="A", last_name="Test",
                password_hash=crypto.hash_password("admin-pw-123456"), role="admin", is_active=True))
    db.commit()
    admin = _login("a@example.com", "admin-pw-123456")
    try:
        r = admin.get("/admin/updates")
        assert 'data-hs="doctor-card"' not in r.text
    finally:
        admin.__exit__(None, None, None)


def test_no_card_without_findings(client, completed_setup, monkeypatch):
    monkeypatch.setattr(doctor, "STARTUP", [])
    assert 'data-hs="doctor-card"' not in client.get("/admin/updates").text


def test_env_from_stdin(tmp_path):
    """docker compose run -T app python -m app.doctor --env /dev/stdin < .env"""
    import subprocess
    import sys

    r = subprocess.run(
        [sys.executable, "-m", "app.doctor", "--env", "/dev/stdin"],
        input=CLEAN.replace(GOOD_KEY, "z" * 64).encode(), capture_output=True,
        cwd=str(__import__("pathlib").Path(__file__).resolve().parents[2]), timeout=60,
    )
    assert r.returncode == 1, r.stderr
    assert b"ENCRYPTION_KEY" in r.stdout and b"zzzz" not in r.stdout


def test_ytfetch_profile_needs_token(tmp_path):
    text = CLEAN + "COMPOSE_PROFILES=youtube-offline\nYTFETCH_TOKEN=\n"
    assert (doctor.WARNUNG, "YTFETCH_TOKEN") in _keys(doctor.check_file(_env(tmp_path, text)))
    text = CLEAN + "COMPOSE_PROFILES=youtube-offline\nYTFETCH_TOKEN=c0ffee\n"
    assert (doctor.WARNUNG, "YTFETCH_TOKEN") not in _keys(doctor.check_file(_env(tmp_path, text)))
    # Ohne Profil ist ein leeres Token in Ordnung.
    text = CLEAN + "YTFETCH_TOKEN=\n"
    assert (doctor.WARNUNG, "YTFETCH_TOKEN") not in _keys(doctor.check_file(_env(tmp_path, text)))
