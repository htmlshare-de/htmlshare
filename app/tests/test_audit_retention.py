"""Löschfrist für das Audit-Log (``audit_retention_days``, services/audit.py)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, text

from app.models import AuditLog
from app.services import audit, settings as settings_repo

NOW = datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc)


def _seed(db, *ages_days: float) -> None:
    db.execute(text("DELETE FROM audit_log"))
    for age in ages_days:
        db.add(AuditLog(action=f"test.age_{age}", occurred_at=NOW - timedelta(days=age),
                        ip="192.0.2.1", user_agent="pytest"))
    db.commit()


def _actions(db) -> set[str]:
    db.expire_all()
    return set(db.execute(select(AuditLog.action)).scalars())


def test_default_is_zero_and_keeps_everything(db):
    assert settings_repo.get_scalar(db, "audit_retention_days") == 0
    _seed(db, 1, 400, 5000)
    assert audit.cleanup(db, NOW) == {"expired_audit_log": 0}
    db.commit()
    assert len(_actions(db)) == 3


def test_ninety_days_deletes_only_older_entries(db):
    settings_repo.set_value(db, "audit_retention_days", 90)
    _seed(db, 1, 89, 91, 365)
    assert audit.cleanup(db, NOW) == {"expired_audit_log": 2}
    db.commit()
    assert _actions(db) == {"test.age_1", "test.age_89"}


def test_entry_exactly_at_the_limit_stays(db):
    settings_repo.set_value(db, "audit_retention_days", 90)
    _seed(db, 90, 90.0001)
    assert audit.cleanup(db, NOW) == {"expired_audit_log": 1}
    db.commit()
    assert _actions(db) == {"test.age_90"}


def test_run_cleanup_reports_count_without_new_audit_entry(db):
    from app.services.cleanup import run_cleanup

    settings_repo.set_value(db, "audit_retention_days", 90)
    db.execute(text("DELETE FROM audit_log"))
    now = datetime.now(timezone.utc)
    db.add(AuditLog(action="old", occurred_at=now - timedelta(days=200)))
    db.add(AuditLog(action="new", occurred_at=now - timedelta(days=1)))
    db.commit()

    counts = run_cleanup()
    assert counts["expired_audit_log"] == 1
    db.expire_all()
    assert db.execute(select(func.count()).select_from(AuditLog)).scalar_one() == 1


def test_occurred_at_index_exists(db):
    names = set(db.execute(text(
        "SELECT indexname FROM pg_indexes WHERE tablename = 'audit_log'"
    )).scalars())
    assert "ix_audit_log_occurred_at" in names


def test_admin_settings_roundtrip(client, completed_setup):
    assert client.get("/api/v1/admin/settings").json()["data"]["audit_retention_days"] == 0
    r = client.put("/api/v1/admin/settings", json={"audit_retention_days": 90})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["audit_retention_days"] == 90
    r = client.put("/api/v1/admin/settings", json={"audit_retention_days": 0})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["audit_retention_days"] == 0


def test_admin_settings_reject_out_of_range(client, completed_setup):
    for bad in (-1, audit.RETENTION_MAX_DAYS + 1):
        r = client.put("/api/v1/admin/settings", json={"audit_retention_days": bad})
        assert r.status_code == 422, (bad, r.text)
        assert r.json()["error"]["field"] == "audit_retention_days"


def test_admin_page_has_field(client, completed_setup):
    html = client.get("/admin/system").text
    assert 'x-model.number="form.audit_retention_days"' in html
    assert "0 = nie löschen" in html
