"""Zwei-Faktor-Anmeldung (TOTP) für den Admin-Bereich.

Die Uhr der 2FA (``services.mfa.now``) wird per monkeypatch angehalten, damit
Fenster, Sperre und TOTP-Zeitschritte deterministisch sind.
"""
from __future__ import annotations

import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog, User, UserRecoveryCode, UserSession, UserTotp
from app.services import crypto, mfa
from app.services import settings as settings_repo

ADMIN_EMAIL = "admin@example.com"
ADMIN_PW = "test-admin-pw-12345"
OTHER_PW = "other-admin-pw-12345"


# --- Helfer -------------------------------------------------------------------


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 6, 12, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.t

    def advance(self, **kw) -> None:
        self.t += timedelta(**kw)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(mfa, "now", c)
    return c


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    """Factory: eigener TestClient mit eigener Sitzung (Passwort-Login)."""
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str, password: str) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


def _set(db, key: str, value) -> None:
    settings_repo.set_value(db, key, value)
    db.commit()


def _policy(db, value: str) -> None:
    # Seit 2026-11-07 getrennt je Rolle; das Setup-Konto ist Superadmin.
    _set(db, "admin_2fa_policy", value)
    _set(db, "superadmin_2fa_policy", value)


def _code(secret: str, clock: Clock, steps: int = 0) -> str:
    return crypto.hotp_code(secret, crypto.totp_counter(clock().timestamp()) + steps)


def _enrol(c: TestClient, clock: Clock, password: str = ADMIN_PW) -> tuple[str, list[str]]:
    """Einrichten und bestätigen; danach ist die Sitzung bestätigt."""
    r = c.post("/api/v1/me/2fa/setup", json={"password": password})
    assert r.status_code == 200, r.text
    secret = r.json()["data"]["secret"].replace(" ", "")
    r = c.post("/api/v1/me/2fa/confirm", json={"code": _code(secret, clock)})
    assert r.status_code == 200, r.text
    codes = r.json()["data"]["recovery_codes"]
    # Nächster Zeitschritt, damit der nächste Code nicht als Replay gilt.
    clock.advance(seconds=30)
    return secret, codes


def _make_admin(db, email: str = "zweit@example.com", password: str = OTHER_PW) -> User:
    user = User(
        email=email,
        first_name="Zora",
        last_name="Zweit",
        password_hash=crypto.hash_password(password),
        role="admin",
        is_active=True,
        storage_mb=100,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _make_teacher(db, email: str = "t@example.com", password: str = "teacher-pw-12345") -> User:
    user = User(
        email=email,
        first_name="Teo",
        last_name="Teacher",
        password_hash=crypto.hash_password(password),
        role="teacher",
        is_active=True,
        storage_mb=100,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _err(r) -> str:
    return r.json()["error"]["code"]


def _admin_id(db) -> int:
    return db.execute(select(User.id).where(User.email == ADMIN_EMAIL)).scalar_one()


# --- 1. RFC-6238-Testvektoren ------------------------------------------------


RFC_SECRET = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # b"12345678901234567890"


@pytest.mark.parametrize(
    "ts, expected",
    [
        (59, "94287082"),
        (1111111109, "07081804"),
        (1111111111, "14050471"),
        (1234567890, "89005924"),
        (2000000000, "69279037"),
        (20000000000, "65353130"),
    ],
)
def test_rfc6238_sha1_vectors(ts, expected):
    assert crypto.hotp_code(RFC_SECRET, crypto.totp_counter(ts), digits=8) == expected
    assert crypto.verify_totp(RFC_SECRET, expected, -1, ts, digits=8) == crypto.totp_counter(ts)


def test_totp_window_one_step_only():
    ts = 1234567890
    t = crypto.totp_counter(ts)
    for steps, ok in [(-2, False), (-1, True), (0, True), (1, True), (2, False)]:
        code = crypto.hotp_code(RFC_SECRET, t + steps)
        result = crypto.verify_totp(RFC_SECRET, code, -1, ts)
        assert (result == t + steps) if ok else result is None, steps
    assert crypto.verify_totp(RFC_SECRET, "abc123", -1, ts) is None
    assert crypto.verify_totp(RFC_SECRET, "12345", -1, ts) is None


def test_generated_secret_and_recovery_codes():
    secret = crypto.generate_totp_secret()
    assert len(secret) == 32 and re.fullmatch(r"[A-Z2-7]+", secret)
    code = crypto.generate_recovery_code()
    assert re.fullmatch(r"[A-Z2-7]{3}(-[A-Z2-7]{3}){3}", code)
    assert crypto.hash_recovery_code(code) == crypto.hash_recovery_code(
        code.lower().replace("-", " ")
    )
    uri = crypto.totp_uri(secret, "a@b.example.org", "HTML Share")
    assert uri.startswith("otpauth://totp/HTML%20Share:a@b.example.org?")
    assert f"secret={secret}" in uri and "period=30" in uri and "digits=6" in uri


# --- 2. Replay ----------------------------------------------------------------


def test_replay_same_code_twice_is_rejected(client, completed_setup, db, clock):
    _policy(db, "optional")
    secret, _ = _enrol(client, clock)
    code = _code(secret, clock)
    assert client.post("/api/v1/auth/2fa/verify", json={"code": code}).status_code == 200
    r = client.post("/api/v1/auth/2fa/verify", json={"code": code})
    assert r.status_code == 401 and _err(r) == "MFA_CODE_INVALID"
    replay = db.execute(
        select(AuditLog).where(AuditLog.action == "user.2fa.failed")
    ).scalars().all()
    assert [a.payload for a in replay] == [{"reason": "replay"}]
    # Unit-Ebene: Zähler muss größer als last_counter sein.
    ts = clock().timestamp()
    t = crypto.totp_counter(ts)
    assert crypto.verify_totp(secret, code, t, ts) is None


# --- 3. off: alles wie bisher -------------------------------------------------


def test_off_changes_nothing(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    _enrol(client, clock)
    _policy(db, "off")
    c2 = login(ADMIN_EMAIL, ADMIN_PW)  # neue, unbestätigte Sitzung
    assert c2.get("/api/v1/admin/users").status_code == 200
    assert c2.get("/admin/users").status_code == 200
    assert c2.get("/api/v1/permissions/matrix").status_code == 200
    assert c2.get("/api/v1/admin/signup-invites").status_code == 200
    # Superadmins sehen die Profilkarte immer (Updates, Ernennen brauchen 2FA).
    assert 'id="zwei-faktor"' in c2.get("/profil").text


def test_default_policy_is_off(client, completed_setup, db):
    assert mfa.policy(db) == "off"
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["admin_2fa_policy"] == "off"
    assert data["admin_2fa_window_minutes"] == 30


# --- 4. optional ----------------------------------------------------------------


def test_optional_flow_and_sliding_window(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    # Ohne 2FA: durch.
    assert client.get("/api/v1/admin/users").status_code == 200
    assert 'id="zwei-faktor"' in client.get("/profil").text
    secret, _ = _enrol(client, clock)
    # Bestätigung aus der Einrichtung gilt.
    assert client.get("/api/v1/admin/users").status_code == 200

    c2 = login(ADMIN_EMAIL, ADMIN_PW)
    r = c2.get("/api/v1/admin/users")
    assert r.status_code == 403 and _err(r) == "MFA_REQUIRED"
    r = c2.post("/api/v1/auth/2fa/verify", json={"code": _code(secret, clock)})
    assert r.status_code == 200, r.text
    assert c2.get("/api/v1/admin/users").status_code == 200

    # Gleitend: alle 20 Minuten eine Admin-Anfrage hält die Bestätigung.
    for _ in range(3):
        clock.advance(minutes=20)
        assert c2.get("/api/v1/admin/stats").status_code == 200
    # 31 Minuten Pause: abgelaufen.
    clock.advance(minutes=31)
    r = c2.get("/api/v1/admin/users")
    assert r.status_code == 403 and _err(r) == "MFA_REQUIRED"


def test_window_setting_is_validated(client, completed_setup):
    r = client.put("/api/v1/admin/settings", json={"admin_2fa_window_minutes": 4})
    assert r.status_code == 422
    r = client.put("/api/v1/admin/settings", json={"admin_2fa_window_minutes": 481})
    assert r.status_code == 422
    r = client.put("/api/v1/admin/settings", json={"admin_2fa_policy": "sometimes"})
    assert r.status_code == 422
    r = client.put(
        "/api/v1/admin/settings",
        json={"admin_2fa_policy": "optional", "admin_2fa_window_minutes": 120},
    )
    assert r.status_code == 204
    data = client.get("/api/v1/admin/settings").json()["data"]
    assert data["admin_2fa_policy"] == "optional" and data["admin_2fa_window_minutes"] == 120


def test_html_redirects_for_admin_pages(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    _enrol(client, clock)
    c2 = login(ADMIN_EMAIL, ADMIN_PW)
    r = c2.get("/admin/settings?tab=x", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/admin/bestaetigen?weiter=%2Fadmin%2Fsettings%3Ftab%3Dx"
    page = c2.get("/admin/bestaetigen?weiter=/admin/settings")
    assert page.status_code == 200
    assert "Admin-Bereich bestätigen" in page.text
    assert '"/admin/settings"' in page.text
    # API und POST bleiben JSON.
    r = c2.post("/api/v1/admin/users", json={}, follow_redirects=False)
    assert r.status_code in (403, 422)


# --- 5. required ----------------------------------------------------------------


def test_required_without_2fa_needs_enrolment(client, completed_setup, db, clock):
    _policy(db, "required")
    r = client.get("/api/v1/admin/users")
    assert r.status_code == 403 and _err(r) == "MFA_ENROLMENT_REQUIRED"
    r = client.get("/admin/users", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/profil#zwei-faktor"
    r = client.get("/admin/bestaetigen", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/profil#zwei-faktor"
    # Profil und Einrichtung bleiben erreichbar.
    assert client.get("/profil").status_code == 200
    st = client.get("/api/v1/me/2fa").json()["data"]
    assert st["required_for_me"] is True and st["enabled"] is False and st["available"] is True
    _enrol(client, clock)
    assert client.get("/api/v1/admin/users").status_code == 200
    r = client.request("DELETE", "/api/v1/me/2fa", json={"code": "000000"})
    assert r.status_code == 409 and _err(r) == "MFA_REQUIRED_BY_POLICY"


# --- 6. Keine Selbstaussperrung -----------------------------------------------


def test_required_needs_own_setup_first(client, completed_setup, db, clock):
    r = client.put("/api/v1/admin/settings", json={"superadmin_2fa_policy": "required"})
    assert r.status_code == 409 and _err(r) == "MFA_SETUP_FIRST"
    assert mfa.policy(db, "superadmin") == "off"
    assert client.put(
        "/api/v1/admin/settings", json={"superadmin_2fa_policy": "optional"}
    ).status_code == 204
    assert client.get("/api/v1/admin/settings").json()["data"]["admin_2fa_self_ready"] is False
    _enrol(client, clock)
    assert client.get("/api/v1/admin/settings").json()["data"]["admin_2fa_self_ready"] is True
    r = client.put("/api/v1/admin/settings", json={"superadmin_2fa_policy": "required"})
    assert r.status_code == 204
    db.expire_all()
    assert mfa.policy(db, "superadmin") == "required"
    actions = db.execute(
        select(AuditLog.payload).where(AuditLog.action == "settings.2fa.updated")
    ).scalars().all()
    assert {"superadmin_2fa_policy": "required"} in actions


# --- 7. Lehrkräfte, Bearer, OAuth ---------------------------------------------


def test_teachers_and_bearer_unchanged(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    _enrol(client, clock)
    issued = client.post(
        "/api/v1/api-tokens",
        json={"name": "t", "scopes": ["pages:read"], "expires_in_days": 30},
    ).json()["data"]
    _policy(db, "required")
    _make_teacher(db)
    teacher = login("t@example.com", "teacher-pw-12345")
    assert teacher.get("/api/v1/pages").status_code == 200
    assert teacher.get("/dashboard").status_code == 200
    r = teacher.get("/api/v1/admin/users")
    assert r.status_code == 403 and _err(r) == "FORBIDDEN"
    r = teacher.post("/api/v1/me/2fa/setup", json={"password": "teacher-pw-12345"})
    assert r.status_code == 403
    assert teacher.get("/api/v1/me/2fa").json()["data"]["available"] is False

    bearer = {"Authorization": f"Bearer {issued['token']}"}
    client.cookies.delete("session")
    assert client.get("/api/v1/pages", headers=bearer).status_code == 200
    r = client.get("/api/v1/admin/users", headers=bearer)
    # Verwaltung per API ist standardmäßig aus.
    assert r.status_code == 403 and _err(r) == "ADMIN_API_DISABLED"
    r = client.get("/api/v1/me/2fa", headers=bearer)
    assert r.status_code == 403
    r = client.post("/api/v1/auth/2fa/verify", headers=bearer, json={"code": "123456"})
    assert r.status_code == 403


# --- 8. Offene Sitzung beim Umschalten ----------------------------------------


def test_open_session_survives_switch_to_required(client, completed_setup, db, clock):
    assert client.get("/api/v1/admin/users").status_code == 200
    _policy(db, "required")
    assert client.get("/api/v1/me").status_code == 200  # nicht abgemeldet
    assert client.get("/dashboard").status_code == 200
    r = client.get("/api/v1/admin/users")
    assert r.status_code == 403 and _err(r) == "MFA_ENROLMENT_REQUIRED"
    _enrol(client, clock)
    assert client.get("/api/v1/admin/users").status_code == 200


# --- 9. Wiederherstellungscodes ------------------------------------------------


def test_recovery_codes_one_time_and_regenerate(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    secret, codes = _enrol(client, clock)
    assert len(codes) == 10 and len(set(codes)) == 10
    c2 = login(ADMIN_EMAIL, ADMIN_PW)
    r = c2.post("/api/v1/auth/2fa/verify", json={"recovery_code": codes[0].lower()})
    assert r.status_code == 200 and r.json()["data"]["recovery_left"] == 9
    assert c2.get("/api/v1/admin/users").status_code == 200
    r = c2.post("/api/v1/auth/2fa/verify", json={"recovery_code": codes[0]})
    assert r.status_code == 401
    assert c2.get("/api/v1/me/2fa").json()["data"]["recovery_left"] == 9

    r = c2.post("/api/v1/me/2fa/recovery-codes", json={"code": _code(secret, clock)})
    assert r.status_code == 200
    new_codes = r.json()["data"]["recovery_codes"]
    assert len(new_codes) == 10 and not set(new_codes) & set(codes)
    r = c2.post("/api/v1/auth/2fa/verify", json={"recovery_code": codes[1]})
    assert r.status_code == 401
    r = c2.post("/api/v1/auth/2fa/verify", json={"recovery_code": new_codes[1]})
    assert r.status_code == 200
    actions = set(db.execute(select(AuditLog.action)).scalars())
    assert {"user.2fa.recovery_used", "user.2fa.recovery_regenerated", "user.2fa.verified"} <= actions
    # Neuerzeugen nur mit TOTP, nicht mit einem Wiederherstellungscode.
    r = c2.post("/api/v1/me/2fa/recovery-codes", json={"code": new_codes[2]})
    assert r.status_code == 401


# --- 10. Sperre -----------------------------------------------------------------


def test_lockout_after_five_failures(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    secret, _ = _enrol(client, clock)
    c2 = login(ADMIN_EMAIL, ADMIN_PW)
    good = _code(secret, clock)
    wrong = "000000" if good != "000000" else "111111"
    for i in range(4):
        r = c2.post("/api/v1/auth/2fa/verify", json={"code": wrong})
        assert r.status_code == 401, i
    r = c2.post("/api/v1/auth/2fa/verify", json={"code": wrong})
    assert r.status_code == 423 and _err(r) == "MFA_LOCKED"
    r = c2.post("/api/v1/auth/2fa/verify", json={"code": good})
    assert r.status_code == 423
    assert r.json()["error"]["message"] == "Zu viele Fehlversuche. Bitte in 15 Minuten erneut versuchen."
    # Sperre gilt je Konto, auch für die schon bestätigte Sitzung nicht als Umweg.
    r = client.post("/api/v1/auth/2fa/verify", json={"recovery_code": "AAA-AAA-AAA-AAA"})
    assert r.status_code == 423
    clock.advance(minutes=15, seconds=1)
    r = c2.post("/api/v1/auth/2fa/verify", json={"code": _code(secret, clock)})
    assert r.status_code == 200, r.text
    actions = db.execute(select(AuditLog.action)).scalars().all()
    assert "user.2fa.locked" in actions


# --- 11. Zurücksetzen durch einen Admin -----------------------------------------


def test_admin_reset(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    own_id = _admin_id(db)
    r = client.delete(f"/api/v1/admin/users/{own_id}/2fa")
    assert r.status_code == 409 and _err(r) == "SELF_ACTION_BLOCKED"

    other = _make_admin(db)
    c2 = login(other.email, OTHER_PW)
    _enrol(c2, clock, OTHER_PW)
    assert c2.get("/api/v1/admin/users").status_code == 200
    listing = {u["id"]: u for u in client.get("/api/v1/admin/users").json()["data"]}
    assert listing[other.id]["mfa_enabled"] is True
    assert listing[own_id]["mfa_enabled"] is False

    r = client.delete(f"/api/v1/admin/users/{other.id}/2fa")
    assert r.status_code == 204
    db.expire_all()
    assert db.get(UserTotp, other.id) is None
    assert not db.execute(
        select(UserRecoveryCode).where(UserRecoveryCode.user_id == other.id)
    ).scalars().all()
    sessions = db.execute(
        select(UserSession).where(UserSession.user_id == other.id)
    ).scalars().all()
    assert sessions and all(s.mfa_valid_until is None for s in sessions)
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "user.2fa.reset")
    ).scalar_one()
    assert entry.target_id == other.id and entry.payload == {"via": "admin"}
    assert entry.actor_user_id == own_id
    # Unter optional ohne 2FA wieder durch.
    assert c2.get("/api/v1/admin/users").status_code == 200


# --- 12. Pflicht je Konto ------------------------------------------------------


def test_per_account_required_acts_like_required(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    other = _make_admin(db)
    c2 = login(other.email, OTHER_PW)
    assert c2.get("/api/v1/admin/users").status_code == 200
    r = client.put(f"/api/v1/admin/users/{other.id}", json={"mfa_required": True})
    assert r.status_code == 200 and r.json()["data"]["mfa_required"] is True
    r = c2.get("/api/v1/admin/users")
    assert r.status_code == 403 and _err(r) == "MFA_ENROLMENT_REQUIRED"
    assert c2.get("/api/v1/me/2fa").json()["data"]["required_for_me"] is True
    # Fürs eigene Konto erst nach eigener Einrichtung.
    own_id = _admin_id(db)
    r = client.put(f"/api/v1/admin/users/{own_id}", json={"mfa_required": True})
    assert r.status_code == 409 and _err(r) == "MFA_SETUP_FIRST"
    # Bei off hat die Pflicht je Konto keine Wirkung.
    _policy(db, "off")
    assert c2.get("/api/v1/admin/users").status_code == 200
    assert db.execute(
        select(AuditLog).where(AuditLog.action == "user.2fa.required_changed")
    ).scalar_one().payload == {"required": True}


# --- 13. Secret nur verschlüsselt ----------------------------------------------


def test_secret_only_encrypted_and_never_returned(client, completed_setup, db, clock):
    _policy(db, "optional")
    secret, codes = _enrol(client, clock)
    row = db.get(UserTotp, _admin_id(db))
    assert row.secret_enc and secret not in row.secret_enc
    assert crypto.decrypt(row.secret_enc) == secret
    hashes = db.execute(select(UserRecoveryCode.code_hash)).scalars().all()
    assert len(hashes) == 10 and not set(hashes) & set(codes)
    status = client.get("/api/v1/me/2fa").text
    assert secret not in status and "secret" not in status
    users = client.get("/api/v1/admin/users").text
    assert secret not in users and row.secret_enc not in users
    # Keine Codes oder Secrets im Audit-Log.
    payloads = " ".join(
        str(p) for p in db.execute(select(AuditLog.payload)).scalars().all()
    )
    assert secret not in payloads
    assert not any(c in payloads or c.replace("-", "") in payloads for c in codes)
    # Status vor/nach der Einrichtung, Abschalten mit Code.
    r = client.request("DELETE", "/api/v1/me/2fa", json={"code": _code(secret, clock)})
    assert r.status_code == 204
    assert client.get("/api/v1/me/2fa").json()["data"]["enabled"] is False
    assert "user.2fa.disabled" in db.execute(select(AuditLog.action)).scalars().all()


def test_setup_requires_password_and_rejects_double_setup(client, completed_setup, db, clock):
    _policy(db, "optional")
    r = client.post("/api/v1/me/2fa/setup", json={"password": "falsch-falsch-falsch"})
    assert r.status_code == 422
    r = client.post("/api/v1/me/2fa/setup", json={})
    assert r.status_code == 422
    r = client.post("/api/v1/me/2fa/setup", json={"password": ADMIN_PW})
    assert r.status_code == 200
    data = r.json()["data"]
    assert data["qr"].startswith("data:image/png;base64,")
    assert data["otpauth_uri"].startswith("otpauth://totp/")
    assert client.get("/api/v1/me/2fa").json()["data"]["pending"] is True
    # Angefangen zählt noch nicht: Admin-Bereich frei.
    assert client.get("/api/v1/admin/users").status_code == 200
    secret = data["secret"].replace(" ", "")
    r = client.post("/api/v1/me/2fa/confirm", json={"code": "000000" if _code(secret, clock) != "000000" else "111111"})
    assert r.status_code == 401
    r = client.post("/api/v1/me/2fa/confirm", json={"code": _code(secret, clock)})
    assert r.status_code == 200
    r = client.post("/api/v1/me/2fa/setup", json={"password": ADMIN_PW})
    assert r.status_code == 409 and _err(r) == "MFA_ALREADY_ENABLED"


def test_unreadable_secret_gives_clear_error(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    _enrol(client, clock)
    row = db.get(UserTotp, _admin_id(db))
    row.secret_enc = crypto.encrypt("x")[:-4] + "AAAA"
    db.commit()
    c2 = login(ADMIN_EMAIL, ADMIN_PW)
    r = c2.post("/api/v1/auth/2fa/verify", json={"code": "123456"})
    assert r.status_code == 409 and _err(r) == "MFA_SECRET_UNREADABLE"


# --- 14. weiter: kein Open Redirect --------------------------------------------


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("/admin/settings", "/admin/settings"),
        ("/admin/users?status=active", "/admin/users?status=active"),
        ("https://evil.example/admin/users", "/admin/users"),
        ("//evil.example/admin", "/admin/users"),
        ("/\\evil.example", "/admin/users"),
        ("/admin\\..\\x", "/admin/users"),
        ("/dashboard", "/admin/users"),
        ("/administrator", "/admin/users"),
        ("javascript:alert(1)", "/admin/users"),
        ("/admin/bestaetigen", "/admin/users"),
        ("/admin/users\r\nSet-Cookie: x", "/admin/users"),
        ("", "/admin/users"),
        (None, "/admin/users"),
    ],
)
def test_safe_next(raw, expected):
    assert mfa.safe_next(raw) == expected


def test_confirm_page_ignores_foreign_weiter(client, completed_setup, db, clock, login):
    _policy(db, "optional")
    _enrol(client, clock)
    c2 = login(ADMIN_EMAIL, ADMIN_PW)
    for bad in ("https://evil.example/", "//evil.example/admin"):
        page = c2.get("/admin/bestaetigen", params={"weiter": bad})
        assert page.status_code == 200
        m = re.search(r'id="hs-mfa-next">(.*?)</script>', page.text)
        assert m and m.group(1) == '"/admin/users"'
        assert "evil.example" not in page.text
    # Bestätigte Sitzung: direkt weiter, nur lokal.
    r = client.get("/admin/bestaetigen", params={"weiter": "//evil.example"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/users"
    r = client.get("/admin/bestaetigen", params={"weiter": "/admin/audit"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin/audit"


# --- 15. CLI und Migration ------------------------------------------------------


def test_cli_reset_2fa(client, completed_setup, db, clock, capsys):
    from app import cli

    _policy(db, "optional")
    _enrol(client, clock)
    assert cli.main(["reset-2fa", ADMIN_EMAIL.upper()]) == 0
    assert "zurückgesetzt" in capsys.readouterr().out
    db.expire_all()
    assert db.get(UserTotp, _admin_id(db)) is None
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "user.2fa.reset")
    ).scalar_one()
    assert entry.payload == {"via": "cli"} and entry.actor_user_id is None
    assert cli.main(["reset-2fa", ADMIN_EMAIL]) == 0
    assert "Nichts geändert" in capsys.readouterr().out
    assert cli.main(["reset-2fa", "niemand@example.com"]) == 1


def test_migration_0028_down_and_up():
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect

    from app.db import engine

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", os.environ["DATABASE_URL"])

    def columns(table):
        return {c["name"] for c in inspect(engine).get_columns(table)}

    command.downgrade(cfg, "0027")
    try:
        tables = set(inspect(engine).get_table_names())
        assert not {"user_totp", "user_recovery_codes"} & tables
        assert "mfa_valid_until" not in columns("sessions")
        assert "mfa_required" not in columns("users")
    finally:
        command.upgrade(cfg, "head")
    tables = set(inspect(engine).get_table_names())
    assert {"user_totp", "user_recovery_codes"} <= tables
    assert "mfa_valid_until" in columns("sessions")
    assert "mfa_required" in columns("users")


# --- 16. Kein Endpunkt verlangt einen Admin-Scope -------------------------------


def _dependency_calls(dependant):
    for dep in dependant.dependencies:
        yield dep.call
        yield from _dependency_calls(dep)


def test_no_endpoint_requires_admin_scope():
    from app.main import app
    from app.services import scopes

    from app.services import permissions

    admin_scopes = scopes.admin_only_scopes()
    # Seit 2026-11-07: Admin-Scopes prüft require_permission, nicht require_scope.
    assert admin_scopes == permissions.admin_scope_keys()
    seen_scopes: set[str] = set()
    for route in app.routes:
        dependant = getattr(route, "dependant", None)
        if dependant is None:
            continue
        for call in _dependency_calls(dependant):
            # Admin-Scopes prüft require_permission; hier
            # geht es nur um require_scope.
            if getattr(call, "__qualname__", "").split(".")[0] != "require_scope":
                continue
            for cell in getattr(call, "__closure__", None) or ():
                try:
                    value = cell.cell_contents
                except ValueError:
                    continue
                if isinstance(value, str) and value in scopes.SCOPES:
                    seen_scopes.add(value)
                    assert value not in admin_scopes, (route.path, value)
    # Der Suchlauf findet require_scope überhaupt (sonst wäre er wertlos).
    assert "pages:read" in seen_scopes

    root = Path(__file__).resolve().parents[1]
    pattern = re.compile(r"(require_scope|ensure_scope)\([^)]*[\"'](%s)[\"']" % "|".join(
        re.escape(s) for s in sorted(admin_scopes)
    ))
    hits = []
    for path in root.rglob("*.py"):
        if "tests" in path.parts or "alembic" in path.parts:
            continue
        if pattern.search(path.read_text(encoding="utf-8")):
            hits.append(str(path))
    assert hits == []


# --- Alle Admin-Wege laufen über require_admin ----------------------------------


def test_every_admin_route_is_guarded(client, completed_setup, db, clock, login):
    """Unter ``required`` ohne Einrichtung: keine Admin-Route antwortet mit Daten."""
    from app.main import app

    _policy(db, "required")
    checked = 0
    for route in app.routes:
        path = getattr(route, "path", "")
        methods = getattr(route, "methods", set()) or set()
        if "GET" not in methods or "{" in path:
            continue
        if not (
            path.startswith("/api/v1/admin")
            or path.startswith("/admin")
            or path == "/api/v1/permissions/matrix"
        ):
            continue
        r = client.get(path, follow_redirects=False)
        checked += 1
        if path == "/admin/bestaetigen" or path.startswith("/admin"):
            assert r.status_code == 303, (path, r.status_code)
            assert r.headers["location"] == "/profil#zwei-faktor", path
        else:
            assert r.status_code == 403 and _err(r) == "MFA_ENROLMENT_REQUIRED", (path, r.text)
    assert checked >= 10


# --- 17. Pflicht je Konto bei Richtlinie „off“ (Fehler vom 07.11.2026) --------
#
# Bei „off“ wirkt ``mfa_required`` nicht, und das Profil zeigt keine Karte zum
# Einrichten. Die Meldung „Richte zuerst … im Profil ein“ schickte den Admin
# deshalb im Kreis.


def test_per_account_required_refused_while_policy_off(client, completed_setup, db, clock):
    other = _make_admin(db)
    for uid in (other.id, _admin_id(db)):
        r = client.put(f"/api/v1/admin/users/{uid}", json={"mfa_required": True})
        assert r.status_code == 409 and _err(r) == "MFA_POLICY_OFF"
        msg = r.json()["error"]["message"]
        assert "Einstellungen" in msg and "optional" in msg
    db.expire_all()
    assert db.get(User, other.id).mfa_required is False
    assert db.execute(
        select(AuditLog).where(AuditLog.action == "user.2fa.required_changed")
    ).first() is None
    # Eine alte Pflicht lässt sich auch bei „off“ aufheben.
    other.mfa_required = True
    db.commit()
    r = client.put(f"/api/v1/admin/users/{other.id}", json={"mfa_required": False})
    assert r.status_code == 200 and r.json()["data"]["mfa_required"] is False


def test_setup_first_message_points_to_settings_while_off(client, completed_setup, db, clock):
    r = client.put("/api/v1/admin/settings", json={"superadmin_2fa_policy": "required"})
    assert r.status_code == 409 and _err(r) == "MFA_SETUP_FIRST"
    # Superadmins können 2FA immer einrichten — der Hinweis zeigt ins Profil.
    assert "im Profil ein" in r.json()["error"]["message"]
    _policy(db, "optional")
    r = client.put("/api/v1/admin/settings", json={"superadmin_2fa_policy": "required"})
    assert r.status_code == 409 and _err(r) == "MFA_SETUP_FIRST"
    msg = r.json()["error"]["message"]
    assert "im Profil ein" in msg and "ausgeschaltet" not in msg


def test_users_page_knows_policy_for_per_account_toggle(client, completed_setup, db):
    assert 'mfaPolicy: "off"' in client.get("/admin/users").text
    _policy(db, "optional")
    assert 'mfaPolicy: "optional"' in client.get("/admin/users").text
