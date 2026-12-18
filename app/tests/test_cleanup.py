"""Cleanup-Service: alte Soft-Deletes werden tatsächlich entfernt."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone


def _upload_and_delete(client, title):
    """Upload + Soft-Delete einer Page; gibt die page_id zurück."""
    files = {"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")}
    r = client.post("/api/v1/pages", files=files, data={"title": title, "is_public": "true"})
    pid = r.json()["data"]["id"]
    client.delete(f"/api/v1/pages/{pid}")
    return pid


def test_cleanup_removes_old_soft_deletes(client, completed_setup, db):
    from app.models import Page
    from app.services.cleanup import run_cleanup

    pid_old = _upload_and_delete(client, "Old Page")
    pid_new = _upload_and_delete(client, "Recent Page")

    old_page = db.query(Page).filter(Page.id == pid_old).first()
    old_page.deleted_at = datetime.now(timezone.utc) - timedelta(days=100)
    db.commit()

    counts = run_cleanup()
    assert counts["pages"] == 1, counts

    db.expire_all()
    assert db.query(Page).filter(Page.id == pid_old).first() is None
    assert db.query(Page).filter(Page.id == pid_new).first() is not None


def test_cleanup_respects_ttl_setting(client, completed_setup, db):
    from app.models import Page
    from app.services import settings as settings_repo
    from app.services.cleanup import run_cleanup

    pid = _upload_and_delete(client, "Two Day Page")
    page = db.query(Page).filter(Page.id == pid).first()
    page.deleted_at = datetime.now(timezone.utc) - timedelta(days=2)
    settings_repo.set_value(db, "cleanup_soft_delete_days", 1)
    db.commit()

    counts = run_cleanup()
    assert counts["pages"] == 1, counts
    db.expire_all()
    assert db.query(Page).filter(Page.id == pid).first() is None


def test_cleanup_clears_expired_sessions(client, completed_setup, db):
    from app.models import User, UserSession
    from app.services.cleanup import run_cleanup

    token_value = "abandoned-test-token-1234567890"
    sess = UserSession(
        token=token_value,
        user_id=db.query(User).first().id,
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )
    db.add(sess)
    db.commit()
    counts = run_cleanup()
    assert counts["expired_sessions"] >= 1
    db.expire_all()
    assert db.query(UserSession).filter(UserSession.token == token_value).first() is None
