"""``python -m app.cli seed-demo`` — Dummy-Daten für die Test-Instanz."""
from __future__ import annotations

import re

import pytest
from sqlalchemy import func, select

from app import cli
from app.models import AuditLog, Page, PageShare, User
from app.services import demo_seed, settings as settings_repo

ARGS = ["seed-demo", "--share-host", "share.example.org", "--pages-host", "pages.example.org"]


@pytest.fixture
def demo_env(monkeypatch):
    monkeypatch.setenv(demo_seed.ENV_FLAG, "1")


def _passwords(out: str) -> dict[str, str]:
    return dict(re.findall(r"^\s+(\S+@demo\.example\.org)\s+(\S+)$", out, re.MULTILINE))


def _count(db, model) -> int:
    return db.execute(select(func.count(model.id))).scalar_one()


def test_refused_without_env_flag(monkeypatch, db, capsys):
    monkeypatch.delenv(demo_seed.ENV_FLAG, raising=False)
    assert cli.main(ARGS) == 1
    assert "HTMLSHARE_DEMO_SEED" in capsys.readouterr().err
    db.expire_all()
    assert _count(db, User) == 0
    assert not settings_repo.is_setup_complete(db)


def test_refused_on_instance_with_real_accounts(client, completed_setup, demo_env, db, capsys):
    assert cli.main(ARGS) == 1
    assert "außerhalb von @demo.example.org" in capsys.readouterr().err
    db.expire_all()
    assert db.execute(
        select(func.count(User.id)).where(User.email.like("%@demo.example.org"))
    ).scalar_one() == 0


def test_seed_configures_instance_and_creates_dummy_data(client, demo_env, db, capsys):
    assert cli.main(ARGS) == 0
    out = capsys.readouterr().out
    pw = _passwords(out)
    assert set(pw) == {a.email for a in demo_seed.ACCOUNTS}

    db.expire_all()
    assert settings_repo.is_setup_complete(db)
    assert settings_repo.get_scalar(db, "share_host") == "share.example.org"
    assert settings_repo.get_scalar(db, "pages_host") == "pages.example.org"
    assert settings_repo.get_scalar(db, "mail_host") == "mailpit"
    assert settings_repo.get_scalar(db, "mail_port") == 1025
    assert settings_repo.get_scalar(db, "mail_security") == "none"
    assert settings_repo.get_scalar(db, "mail_from").endswith("@demo.example.org")

    users = db.execute(select(User).order_by(User.id)).scalars().all()
    assert all(u.email.endswith("@demo.example.org") for u in users)
    assert [u.role for u in users] == ["superadmin", "teacher", "teacher"]
    assert _count(db, Page) == 4
    public = db.execute(
        select(func.count(PageShare.id)).where(PageShare.is_public.is_(True))
    ).scalar_one()
    assert public == 2
    audits = db.execute(
        select(AuditLog).where(AuditLog.action == "user.created")
    ).scalars().all()
    assert {a.payload["via"] for a in audits} == {"seed-demo"}

    client.cookies.delete("session")
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "lehrkraft1@demo.example.org", "password": pw["lehrkraft1@demo.example.org"]},
    )
    assert r.status_code == 200, r.text
    titles = {p["title"] for p in client.get("/api/v1/pages").json()["data"]}
    assert titles == {"Bruchrechnen – Übungsblatt", "Wochenplan 7b"}


def test_seed_is_idempotent(client, demo_env, db, capsys):
    assert cli.main(ARGS) == 0
    first = _passwords(capsys.readouterr().out)
    assert cli.main(ARGS) == 0
    out = capsys.readouterr().out
    assert "Nichts geändert" in out and not _passwords(out)
    db.expire_all()
    assert _count(db, User) == 3 and _count(db, Page) == 4

    client.cookies.delete("session")
    r = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@demo.example.org", "password": first["admin@demo.example.org"]},
    )
    assert r.status_code == 200


def test_reset_passwords(client, demo_env, db, capsys):
    assert cli.main(ARGS) == 0
    old = _passwords(capsys.readouterr().out)
    assert cli.main([*ARGS, "--reset-passwords"]) == 0
    new = _passwords(capsys.readouterr().out)
    assert set(new) == set(old)
    assert all(new[e] != old[e] for e in new)

    client.cookies.delete("session")
    login = lambda pw: client.post(  # noqa: E731
        "/api/v1/auth/login", json={"email": "admin@demo.example.org", "password": pw}
    )
    assert login(old["admin@demo.example.org"]).status_code == 401
    assert login(new["admin@demo.example.org"]).status_code == 200


def test_seed_keeps_existing_setup(client, demo_env, db, capsys):
    """Ist die Instanz schon eingerichtet (nur Demo-Konten), bleiben Hosts und Mail."""
    settings_repo.set_value(db, "share_host", "share.schule.example.org")
    settings_repo.mark_setup_complete(db)
    db.commit()
    assert cli.main(ARGS) == 0
    assert "Instanz eingerichtet" not in capsys.readouterr().out
    db.expire_all()
    assert settings_repo.get_scalar(db, "share_host") == "share.schule.example.org"
    assert settings_repo.get_scalar(db, "mail_host") in (None, "")
