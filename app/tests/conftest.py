"""Test-Fixtures für HTMLShare.

Strategie:
- Eine separate Test-DB `htmlshare_test` (gleicher Server, anderer Name)
- Pro Test alle Anwendungstabellen TRUNCATE'n — schnell und einfach,
  reicht für Integrationstests gegen die Real-API
- TestClient überschreibt nichts — wir nutzen die echten DB-Sessions
"""
from __future__ import annotations

import os
from typing import Generator

import pytest
import psycopg
from fastapi.testclient import TestClient
from sqlalchemy import text

# --- Test-DB-URL bauen, bevor irgendwer ``app.config`` importiert -----------

_BASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://htmlshare:dev-htmlshare-pw-not-for-prod@db:5432/htmlshare",
)
_TEST_DB_NAME = "htmlshare_test"


def _swap_db(url: str, db_name: str) -> str:
    """Ersetze den DB-Namen in einer SQLAlchemy-URL."""
    head, _, _ = url.rpartition("/")
    return f"{head}/{db_name}"


def _admin_url(url: str) -> str:
    """Verbindung zur Postgres-Default-DB, um die Test-DB zu erzeugen."""
    return _swap_db(url, "postgres")


TEST_DB_URL = _swap_db(_BASE_URL, _TEST_DB_NAME)
os.environ["DATABASE_URL"] = TEST_DB_URL
# Login-Rate-Limit für Tests deaktivieren — sonst blocken sich Tests gegenseitig.
os.environ["DISABLE_RATE_LIMIT"] = "1"
# APScheduler in Tests aus — sonst könnte der Cleanup-Job die Test-DB anfassen.
os.environ["DISABLE_SCHEDULER"] = "1"
# ToS-Enforcement-Middleware in Tests aus — Bestands-Tests erwarten direkte
# Mutationen nach Login ohne separate Acceptance. Die ToS-spezifischen Tests
# heben die Var pro Test wieder auf (siehe test_terms_acceptance.py).
os.environ["DISABLE_TERMS_ENFORCEMENT"] = "1"

# Importe NACH dem URL-Swap, damit get_settings() die Test-URL sieht.
from app.config import get_settings  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402


def _ensure_test_db() -> None:
    """Lege die Test-DB an, falls sie nicht existiert (Erstlauf)."""
    # psycopg-URL braucht 'postgresql://' (ohne +psycopg)
    raw = _admin_url(_BASE_URL).replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(raw, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (_TEST_DB_NAME,))
            if cur.fetchone() is None:
                cur.execute(f'CREATE DATABASE "{_TEST_DB_NAME}"')


@pytest.fixture(scope="session", autouse=True)
def _prepare_db():
    """Session-weit: Test-DB anlegen, Schema migrieren, Settings cachen."""
    _ensure_test_db()
    get_settings.cache_clear()  # type: ignore[attr-defined]
    # Cache war evtl. mit alter URL gefüllt; jetzt frisch.

    # Schema via Alembic erzeugen — Migrationsweg muss zur Tabellenstruktur
    # passen.
    from alembic import command
    from alembic.config import Config

    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.upgrade(cfg, "head")
    yield


@pytest.fixture(autouse=True)
def _clean_tables():
    """Vor jedem Test alle Anwendungstabellen leeren."""
    with engine.begin() as conn:
        names = [
            "page_tags", "access_log", "github_links", "page_versions",
            "page_shares", "folder_shares", "pages",
            "tags", "folders", "user_tokens", "api_tokens", "role_scopes", "user_permissions",
            "sessions", "audit_log", "app_settings",
            "signup_codes", "signup_invites", "users", "group_denied_permissions", "groups",
            "oauth_refresh_tokens", "oauth_authorization_codes", "oauth_clients",
            "partner_links", "partner_apps", "usage_alerts",
        ]
        conn.execute(text("TRUNCATE TABLE " + ", ".join(names) + " RESTART IDENTITY CASCADE"))
    from app.services import group_lock, permissions, throttle, usage, usage_limits

    permissions.invalidate_cache()
    group_lock.invalidate()
    throttle.invalidate()
    usage.reset()
    usage_limits.reset()
    yield


@pytest.fixture
def db() -> Generator:
    """Direkte Session für Tests, die ohne API arbeiten."""
    s = SessionLocal()
    try:
        yield s
        s.commit()
    finally:
        s.close()


def _prime_csrf(c: TestClient) -> None:
    """Tests mit POST/PUT/DELETE brauchen das CSRF-Cookie + den Header.

    Wir lösen das Double-Submit-Pattern einmal pro TestClient:
    GET /healthz setzt das Cookie; den Wert pinnen wir als Default-Header.
    """
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    """HTTP-Client gegen die echte FastAPI-App mit CSRF-priming + Lifespan."""
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as c:
        _prime_csrf(c)
        yield c


@pytest.fixture
def pages_client() -> Generator[TestClient, None, None]:
    """HTTP-Client, der Anfragen mit `Host: pages.example.org` schickt."""
    from app.main import app

    with TestClient(app, base_url="http://pages.example.org") as c:
        _prime_csrf(c)
        yield c


@pytest.fixture
def make_teacher(client: TestClient, completed_setup):
    """Factory: Admin lädt eine Lehrkraft ein; liefert ``(TestClient, user_id)``.

    Der zurückgegebene Client hat eine eigene Session (Invite eingelöst),
    der Admin-``client`` bleibt eingeloggt — so lassen sich Absender und
    Empfänger (Postkorb, Paket-Import) nebeneinander testen.
    """
    from app.main import app

    opened: list[TestClient] = []

    def _make(first="Anne", last="Beispiel", email="anne@example.com"):
        r = client.post(
            "/api/v1/admin/users",
            json={"first_name": first, "last_name": last, "email": email,
                  "role": "teacher", "mode": "invite"},
        )
        assert r.status_code == 201, r.text
        data = r.json()["data"]
        token = data["invite_link"].rsplit("/", 1)[-1]
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime_csrf(c)
        r = c.post(f"/auth/invite/{token}", data={"password": "teacher-pw-12345"},
                   follow_redirects=False)
        assert r.status_code == 303, r.text  # Einlösen meldet direkt an
        _prime_csrf(c)
        return c, data["user"]["id"]

    yield _make
    for c in opened:
        c.__exit__(None, None, None)


@pytest.fixture
def completed_setup(client: TestClient) -> dict:
    """Wizard komplett durchlaufen, Admin-Cookie ist gesetzt; gibt Admin-Daten zurück."""
    admin_pw = "test-admin-pw-12345"
    admin_email = "admin@example.com"
    client.post("/api/v1/setup/welcome")
    r = client.post(
        "/api/v1/setup/admin",
        json={
            "first_name": "Anna",
            "last_name": "Admin",
            "email": admin_email,
            "password": admin_pw,
        },
    )
    assert r.status_code == 200, r.text
    client.post(
        "/api/v1/setup/branding",
        json={
            "share_host": "share.example.org",
            "pages_host": "pages.example.org",
            "app_name": "HTMLShare",
            "theme_color": "#0d6efd",
        },
    )
    client.post("/api/v1/setup/mail/skip")
    client.post("/api/v1/setup/finish")
    return {"email": admin_email, "password": admin_pw}
