"""/readyz: Datenbank und Migrationsstand, knapp und ohne Fehlertext."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app import version


def test_ready_when_db_and_migrations_are_current(client):
    r = client.get("/readyz")
    assert r.status_code == 200
    assert r.json() == {"status": "ready"}


def test_head_matches_the_database(db):
    assert version.alembic_head()
    assert version.alembic_revision(db) == version.alembic_head()


def test_pending_migration_gives_503(client, monkeypatch):
    monkeypatch.setattr(version, "alembic_head", lambda: "9999_kommt_noch")
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready", "code": "MIGRATION_PENDING"}


def test_unreachable_db_gives_503_without_details(client, monkeypatch):
    import app.db as db_module

    class Broken:
        def __call__(self):
            raise RuntimeError("connection refused to 10.0.0.1 user=geheim")

    monkeypatch.setattr(db_module, "SessionLocal", Broken())
    r = client.get("/readyz")
    assert r.status_code == 503
    assert r.json() == {"status": "not_ready", "code": "DB_UNREACHABLE"}
    assert "geheim" not in r.text and "10.0.0.1" not in r.text


def test_readyz_on_both_hosts_and_without_host():
    from app.main import app

    for base in ("http://share.example.org", "http://pages.example.org", "http://127.0.0.1:8000"):
        with TestClient(app, base_url=base) as c:
            r = c.get("/readyz")
            assert r.status_code == 200, (base, r.status_code)


def test_healthz_unchanged(client):
    body = client.get("/healthz").json()
    assert body["status"] == "ok" and "version" in body and "commit" in body
