"""SMTP mit optionaler Anmeldung und wählbarer Verschlüsselung.

Abgedeckt sind die drei Modi (STARTTLS, SSL/TLS, keine) jeweils mit und ohne
Zugangsdaten — im Mail-Service, im Setup-Wizard und in den
Admin-Einstellungen — sowie die Rückwärtskompatibilität zum alten Häkchen
``mail_starttls`` (true → STARTTLS, false → SSL/TLS).
"""
from __future__ import annotations

import pytest

from app.routers import setup as setup_router
from app.services import mail
from app.services import settings as settings_repo

SECURITY_MODES = ["starttls", "ssl", "none"]


# --- Hilfen ---------------------------------------------------------------


class FakeSMTP:
    """Ersatz für smtplib.SMTP/SMTP_SSL, protokolliert die Aufrufe."""

    instances: list["FakeSMTP"] = []

    def __init__(self, host, port, timeout=None, *, ssl=False):
        self.host = host
        self.port = port
        self.ssl = ssl
        self.calls: list[str] = []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self):
        self.calls.append("ehlo")

    def starttls(self):
        self.calls.append("starttls")

    def login(self, user, password):
        self.calls.append(f"login:{user}:{password}")

    def sendmail(self, from_addr, to_addrs, msg):
        self.calls.append(f"sendmail:{from_addr}->{','.join(to_addrs)}")


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.instances = []

    def plain(host, port, timeout=None):
        return FakeSMTP(host, port, timeout, ssl=False)

    def implicit(host, port, timeout=None):
        return FakeSMTP(host, port, timeout, ssl=True)

    monkeypatch.setattr(setup_router.smtplib, "SMTP", plain)
    monkeypatch.setattr(setup_router.smtplib, "SMTP_SSL", implicit)
    return FakeSMTP


@pytest.fixture
def fake_fastmail(monkeypatch):
    """Fängt die ConnectionConfig ab, statt wirklich zu versenden."""
    seen: list = []

    class _FakeFastMail:
        def __init__(self, config):
            seen.append(config)

        async def send_message(self, message):
            return None

    monkeypatch.setattr(mail, "FastMail", _FakeFastMail)
    return seen


def _values(security="starttls", user="mailer", password="geheim"):
    return {
        "host": "smtp.example.com",
        "port": 587,
        "user": user,
        "password": password,
        "from_addr": "noreply@example.com",
        "security": security,
        "app_name": "HTMLShare",
    }


def _open_wizard(client):
    client.post("/api/v1/setup/welcome")
    r = client.post(
        "/api/v1/setup/admin",
        json={
            "first_name": "Alex",
            "last_name": "Muster",
            "email": "alex@example.com",
            "password": "super-secret-pw",
        },
    )
    assert r.status_code == 200, r.text


def _wizard_mail(**overrides):
    body = {
        "host": "smtp.example.com",
        "port": 587,
        "user": "mailer",
        "password": "geheim",
        "from_addr": "noreply@example.com",
        "test_to": "alex@example.com",
    }
    body.update(overrides)
    return body


def _settings(client) -> dict:
    r = client.get("/api/v1/admin/settings")
    assert r.status_code == 200, r.text
    return r.json()["data"]


# --- Mail-Service ---------------------------------------------------------


@pytest.mark.parametrize(
    ("security", "starttls", "expected"),
    [
        (None, None, "starttls"),
        (None, True, "starttls"),
        (None, False, "ssl"),
        ("none", True, "none"),
        ("ssl", True, "ssl"),
        ("starttls", False, "starttls"),
        ("unsinn", None, "starttls"),
    ],
)
def test_resolve_security(security, starttls, expected):
    assert mail.resolve_security(security, starttls) == expected


@pytest.mark.parametrize("security", SECURITY_MODES)
@pytest.mark.parametrize("with_auth", [True, False])
def test_connection_config_modes(security, with_auth):
    values = _values(security, *(("mailer", "geheim") if with_auth else ("", None)))
    cfg = mail.build_connection_config(values)
    assert cfg.MAIL_STARTTLS is (security == "starttls")
    assert cfg.MAIL_SSL_TLS is (security == "ssl")
    assert cfg.USE_CREDENTIALS is with_auth
    if with_auth:
        assert cfg.MAIL_USERNAME == "mailer"
        assert cfg.MAIL_PASSWORD == "geheim"


@pytest.mark.parametrize(("user", "password"), [("mailer", None), ("", "geheim")])
def test_connection_config_rejects_half_credentials(user, password):
    with pytest.raises(mail.MailNotConfigured):
        mail.build_connection_config(_values(user=user, password=password))


@pytest.mark.parametrize("missing", ["host", "port", "from_addr"])
def test_connection_config_requires_server_fields(missing):
    values = _values()
    values[missing] = None
    with pytest.raises(mail.MailNotConfigured):
        mail.build_connection_config(values)


@pytest.mark.parametrize(("legacy", "starttls", "ssl"), [(True, True, False), (False, False, True)])
def test_legacy_starttls_setting_without_migration(db, legacy, starttls, ssl):
    """Bestand vor dem Update: nur ``mail_starttls``, kein ``mail_security``."""
    for key, value in {
        "mail_host": "smtp.example.com",
        "mail_port": 587,
        "mail_user": "mailer",
        "mail_password": "geheim",
        "mail_from": "noreply@example.com",
        "mail_starttls": legacy,
    }.items():
        settings_repo.set_value(db, key, value)
    db.commit()

    cfg = mail._build_config(db)
    assert cfg.MAIL_STARTTLS is starttls
    assert cfg.MAIL_SSL_TLS is ssl
    assert cfg.USE_CREDENTIALS is True
    assert cfg.MAIL_USERNAME == "mailer"
    assert cfg.MAIL_PASSWORD == "geheim"


def test_service_without_credentials_sends_unauthenticated(db, fake_fastmail):
    for key, value in {
        "mail_host": "192.168.100.15",
        "mail_port": 25,
        "mail_from": "absender@example.com",
        "mail_security": "none",
    }.items():
        settings_repo.set_value(db, key, value)
    db.commit()

    import asyncio

    asyncio.run(mail.send_test(db, recipient="alex@example.com"))
    (cfg,) = fake_fastmail
    assert cfg.USE_CREDENTIALS is False
    assert cfg.MAIL_STARTTLS is False
    assert cfg.MAIL_SSL_TLS is False
    assert cfg.MAIL_SERVER == "192.168.100.15"
    assert cfg.MAIL_PORT == 25


# --- Setup-Wizard ---------------------------------------------------------


@pytest.mark.parametrize("security", SECURITY_MODES)
@pytest.mark.parametrize("with_auth", [True, False])
def test_wizard_smtp_modes(client, db, fake_smtp, security, with_auth):
    _open_wizard(client)
    creds = {} if with_auth else {"user": "", "password": ""}
    r = client.post("/api/v1/setup/mail", json=_wizard_mail(security=security, **creds))
    assert r.status_code == 200, r.text
    assert r.json()["data"]["sent"] is True

    (smtp,) = fake_smtp.instances
    assert smtp.ssl is (security == "ssl")
    assert ("starttls" in smtp.calls) is (security == "starttls")
    logins = [c for c in smtp.calls if c.startswith("login:")]
    assert logins == (["login:mailer:geheim"] if with_auth else [])
    assert smtp.calls[-1] == "sendmail:noreply@example.com->alex@example.com"

    db.expire_all()
    assert settings_repo.get_scalar(db, "mail_security") == security
    assert settings_repo.get_scalar(db, "mail_starttls") is (security == "starttls")
    assert settings_repo.get_scalar(db, "mail_configured") is True
    if with_auth:
        assert settings_repo.get_scalar(db, "mail_user") == "mailer"
        assert settings_repo.get(db, "mail_password") == "geheim"
    else:
        assert settings_repo.get(db, "mail_user") is None
        assert settings_repo.get(db, "mail_password") is None
    # Was der Wizard speichert, kann der Mail-Service auch versenden.
    cfg = mail._build_config(db)
    assert cfg.USE_CREDENTIALS is with_auth


@pytest.mark.parametrize(("starttls", "ssl"), [(True, False), (False, True)])
def test_wizard_legacy_starttls_flag(client, db, fake_smtp, starttls, ssl):
    """Ältere Clients schicken nur ``starttls`` — Bedeutung wie bisher."""
    _open_wizard(client)
    r = client.post("/api/v1/setup/mail", json=_wizard_mail(starttls=starttls))
    assert r.status_code == 200, r.text
    (smtp,) = fake_smtp.instances
    assert smtp.ssl is ssl
    assert ("starttls" in smtp.calls) is starttls
    assert "login:mailer:geheim" in smtp.calls
    db.expire_all()
    assert settings_repo.get_scalar(db, "mail_security") == ("starttls" if starttls else "ssl")


def test_wizard_defaults_to_starttls(client, fake_smtp):
    _open_wizard(client)
    r = client.post("/api/v1/setup/mail", json=_wizard_mail())
    assert r.status_code == 200, r.text
    (smtp,) = fake_smtp.instances
    assert smtp.calls[:3] == ["ehlo", "starttls", "ehlo"]


@pytest.mark.parametrize(("user", "password"), [("mailer", ""), ("", "geheim")])
def test_wizard_rejects_half_credentials(client, fake_smtp, user, password):
    _open_wizard(client)
    r = client.post("/api/v1/setup/mail", json=_wizard_mail(user=user, password=password))
    assert r.status_code == 422
    assert fake_smtp.instances == []


def test_wizard_accepts_missing_credential_fields(client, fake_smtp):
    """Benutzer und Passwort dürfen im JSON ganz fehlen."""
    _open_wizard(client)
    body = _wizard_mail(security="none", port=25)
    del body["user"], body["password"]
    r = client.post("/api/v1/setup/mail", json=body)
    assert r.status_code == 200, r.text
    (smtp,) = fake_smtp.instances
    assert smtp.calls == ["ehlo", "sendmail:noreply@example.com->alex@example.com"]


# --- Admin-Einstellungen --------------------------------------------------


def test_admin_relay_without_auth(client, completed_setup, db, fake_fastmail):
    """Der Anwendungsfall einer Schul-Instanz: Relay im LAN, Port 25, ohne alles."""
    r = client.put(
        "/api/v1/admin/settings",
        json={
            "mail_host": "192.168.100.15",
            "mail_port": 25,
            "mail_from": "absender@example.com",
            "mail_security": "none",
            "mail_auth": False,
        },
    )
    assert r.status_code == 204, r.text
    data = _settings(client)
    assert data["mail_configured"] is True
    assert data["mail_auth"] is False
    assert data["mail_security"] == "none"
    assert data["mail_starttls"] is False

    r = client.post("/api/v1/admin/settings/mail-test", json={"test_to": "alex@example.com"})
    assert r.json()["data"] == {"sent": True, "error": None}
    (cfg,) = fake_fastmail
    assert cfg.USE_CREDENTIALS is False
    assert cfg.MAIL_STARTTLS is False and cfg.MAIL_SSL_TLS is False


@pytest.mark.parametrize("security", SECURITY_MODES)
def test_admin_security_modes_with_auth(client, completed_setup, fake_fastmail, security):
    r = client.put(
        "/api/v1/admin/settings",
        json={
            "mail_host": "smtp.example.com",
            "mail_port": 587,
            "mail_user": "mailer",
            "mail_password": "geheim",
            "mail_from": "noreply@example.com",
            "mail_security": security,
            "mail_auth": True,
        },
    )
    assert r.status_code == 204, r.text
    data = _settings(client)
    assert data["mail_configured"] is True
    assert data["mail_auth"] is True
    assert data["mail_security"] == security
    assert data["mail_starttls"] is (security == "starttls")

    client.post("/api/v1/admin/settings/mail-test", json={"test_to": "alex@example.com"})
    (cfg,) = fake_fastmail
    assert cfg.USE_CREDENTIALS is True
    assert cfg.MAIL_STARTTLS is (security == "starttls")
    assert cfg.MAIL_SSL_TLS is (security == "ssl")


@pytest.mark.parametrize(("legacy", "expected"), [(True, "starttls"), (False, "ssl")])
def test_admin_legacy_client_payload(client, completed_setup, db, legacy, expected):
    """Ein PUT wie vor dem Update (nur ``mail_starttls``, kein ``mail_auth``)."""
    r = client.put(
        "/api/v1/admin/settings",
        json={
            "mail_starttls": legacy,
            "mail_host": "smtp.example.com",
            "mail_port": 587,
            "mail_user": "mailer",
            "mail_password": "geheim",
            "mail_from": "noreply@example.com",
        },
    )
    assert r.status_code == 204, r.text
    data = _settings(client)
    assert data["mail_security"] == expected
    assert data["mail_starttls"] is legacy
    assert data["mail_auth"] is True
    assert data["mail_configured"] is True


@pytest.mark.parametrize(("legacy", "expected"), [(True, "starttls"), (False, "ssl"), (None, "starttls")])
def test_admin_reads_legacy_settings(client, completed_setup, db, legacy, expected):
    """Bestand ohne ``mail_security`` — die Anzeige folgt ``mail_starttls``."""
    values = {
        "mail_host": "smtp.example.com",
        "mail_port": 587,
        "mail_user": "mailer",
        "mail_password": "geheim",
        "mail_from": "noreply@example.com",
    }
    if legacy is not None:
        values["mail_starttls"] = legacy
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    data = _settings(client)
    assert data["mail_security"] == expected
    assert data["mail_auth"] is True
    assert data["mail_configured"] is True


def test_admin_switch_auth_off_deletes_credentials(client, completed_setup, db):
    client.put(
        "/api/v1/admin/settings",
        json={
            "mail_host": "smtp.example.com",
            "mail_port": 587,
            "mail_user": "mailer",
            "mail_password": "geheim",
            "mail_from": "noreply@example.com",
            "mail_security": "starttls",
            "mail_auth": True,
        },
    )
    # Auch wenn der Client die Felder noch mitschickt: aus ist aus.
    r = client.put(
        "/api/v1/admin/settings",
        json={"mail_auth": False, "mail_user": "mailer", "mail_security": "none", "mail_port": 25},
    )
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get(db, "mail_user") is None
    assert settings_repo.get(db, "mail_password") is None
    data = _settings(client)
    assert data["mail_auth"] is False
    assert data["mail_configured"] is True


def test_admin_empty_password_keeps_stored_one(client, completed_setup, db):
    """Leeres Passwortfeld heißt weiterhin "unverändert"."""
    base = {
        "mail_host": "smtp.example.com",
        "mail_port": 587,
        "mail_user": "mailer",
        "mail_from": "noreply@example.com",
        "mail_security": "starttls",
        "mail_auth": True,
    }
    client.put("/api/v1/admin/settings", json={**base, "mail_password": "geheim"})
    r = client.put("/api/v1/admin/settings", json={**base, "mail_password": ""})
    assert r.status_code == 204, r.text
    db.expire_all()
    assert settings_repo.get(db, "mail_password") == "geheim"


def test_admin_rejects_user_without_password(client, completed_setup, db):
    r = client.put(
        "/api/v1/admin/settings",
        json={
            "mail_host": "smtp.example.com",
            "mail_port": 587,
            "mail_user": "mailer",
            "mail_from": "noreply@example.com",
            "mail_security": "starttls",
            "mail_auth": True,
        },
    )
    assert r.status_code == 422
    assert r.json()["error"]["field"] == "mail_password"
    db.expire_all()
    # Nichts davon wurde gespeichert.
    assert settings_repo.get(db, "mail_host") is None
    assert settings_repo.get(db, "mail_user") is None


def test_admin_incomplete_server_is_not_configured(client, completed_setup):
    r = client.put(
        "/api/v1/admin/settings",
        json={"mail_host": "192.168.100.15", "mail_security": "none", "mail_auth": False},
    )
    assert r.status_code == 204, r.text
    assert _settings(client)["mail_configured"] is False
