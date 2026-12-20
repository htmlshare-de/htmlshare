"""Kontingent-Sperre: gleichzeitige Uploads kommen nicht beide über die Grenze.

Zwei echte Sitzungen gegen Postgres. Sitzung A prüft und hält die Sperre,
Sitzung B wartet im zweiten Thread. A schreibt und committet, B sieht den
neuen Stand und wird abgewiesen.
"""
from __future__ import annotations

import threading
import time

from app.db import SessionLocal
from app.exceptions import AppError
from app.models import Group, Page, User
from app.services import crypto, settings as settings_repo, storage

KB = 1024
MB = 1024 * KB


def _user(db, email: str, group_id: int | None = None) -> int:
    u = User(
        email=email,
        first_name="Test",
        last_name="Person",
        password_hash=crypto.hash_password("pw-12345678"),
        role="teacher",
        is_active=True,
        group_id=group_id,
    )
    db.add(u)
    db.commit()
    return u.id


def _race(user_a: int, user_b: int, quota_mb: int, incoming: int) -> tuple[str, bool]:
    """A hält die Sperre, B prüft parallel. Liefert (Ergebnis B, B hat gewartet)."""
    a, b = SessionLocal(), SessionLocal()
    out: dict = {}

    def run_b() -> None:
        try:
            storage.check_quota(b, user_b, quota_mb, incoming, budget=False)
            out["b"] = "ok"
        except AppError as exc:
            out["b"] = exc.detail["code"]
        finally:
            b.rollback()

    try:
        storage.check_quota(a, user_a, quota_mb, incoming, budget=False)
        t = threading.Thread(target=run_b)
        t.start()
        time.sleep(0.6)
        waited = t.is_alive()
        a.add(Page(user_id=user_a, title="A", storage_bytes=incoming))
        a.commit()
        t.join(15)
        assert not t.is_alive(), "B hängt"
    finally:
        a.close()
        b.close()
    return out["b"], waited


def test_same_account_waits_and_second_upload_is_refused(db):
    uid = _user(db, "lock-a@example.com")
    result, waited = _race(uid, uid, quota_mb=1, incoming=600 * KB)
    assert waited
    assert result == "QUOTA_EXCEEDED"


def test_same_group_waits_and_second_upload_is_refused(db):
    settings_repo.set_value(db, "groups_enabled", True)
    g = Group(name="Schule Sperre", slug="schule-sperre", max_storage_mb=1)
    db.add(g)
    db.commit()
    a = _user(db, "lock-g1@example.com", g.id)
    b = _user(db, "lock-g2@example.com", g.id)
    result, waited = _race(a, b, quota_mb=100, incoming=600 * KB)
    assert waited
    assert result == "GROUP_QUOTA_EXCEEDED"


def test_other_accounts_do_not_wait(db):
    a = _user(db, "lock-x@example.com")
    b = _user(db, "lock-y@example.com")
    result, waited = _race(a, b, quota_mb=1, incoming=600 * KB)
    assert not waited
    assert result == "ok"


def test_lock_timeout_gives_upload_busy(db, monkeypatch):
    monkeypatch.setattr(storage, "QUOTA_LOCK_TIMEOUT_MS", 200)
    uid = _user(db, "lock-t@example.com")
    a, b = SessionLocal(), SessionLocal()
    try:
        storage.check_quota(a, uid, 10, 1 * KB, budget=False)
        try:
            storage.check_quota(b, uid, 10, 1 * KB, budget=False)
            code = "ok"
        except AppError as exc:
            code = exc.detail["code"]
        assert code == "UPLOAD_BUSY"
    finally:
        a.rollback()
        b.rollback()
        a.close()
        b.close()


def test_lock_ends_with_the_transaction(db):
    uid = _user(db, "lock-e@example.com")
    a, b = SessionLocal(), SessionLocal()
    try:
        storage.check_quota(a, uid, 10, 1 * KB, budget=False)
        a.rollback()
        started = time.monotonic()
        storage.check_quota(b, uid, 10, 1 * KB, budget=False)
        assert time.monotonic() - started < 1
    finally:
        b.rollback()
        a.close()
        b.close()
