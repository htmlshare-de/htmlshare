"""Isolation, Bereich 2: Einladungscodes (Rest der Lückentabelle).

``test_groups`` zeigt schon: Einladungen tragen die
Gruppe des Admins, Admin A kann keine für B anlegen, Codes führen in ihre
Gruppe, fremde Einladungen sind 404. Neu:

1. Widerrufene und abgelaufene Codes aus A zeigen weder Gruppe noch
   Bezeichnung der Einladung, nur den allgemeinen Hinweis.
2. Eine angemeldete Lehrkraft aus B kommt mit einem Code aus A nicht an das
   Formular; schickt sie es trotzdem ab (mit untergeschobener Gruppe B),
   entsteht ein neues Konto in A, und ihr eigenes Konto bleibt unverändert.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import SignupInvite, User
from app.tests.isolation.conftest import MARK


def _code(entry) -> str:
    return entry["url"].rstrip("/").rsplit("/", 1)[-1]


def _invite(c, label, count=1):
    r = c.post("/api/v1/admin/signup-invites",
               json={"kind": "batch", "label": label, "count": count, "storage_mb": 10})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def test_dead_codes_of_a_reveal_nothing(two_tenants, open_client, db):
    w = two_tenants
    admin_a = w.sessions["admin_a"]
    live = _invite(admin_a, f"Lebt {MARK}", count=2)
    expired = _invite(admin_a, f"Abgelaufen {MARK}")
    revoked_code = live["codes"][1]
    r = admin_a.post(f"/api/v1/admin/signup-codes/{revoked_code['id']}/revoke")
    assert r.status_code in (200, 204), r.text
    row = db.get(SignupInvite, expired["id"])
    row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()

    guest = open_client()
    ok = guest.get(f"/auth/join/{_code(live['codes'][0])}")
    assert ok.status_code == 200 and "Schule A" in ok.text   # Gegenprobe: gültiger Code nennt die Schule
    unknown = guest.get("/auth/join/gibt-es-nicht-1234567890")
    for name, code in (("widerrufen", _code(revoked_code)), ("abgelaufen", _code(expired["codes"][0]))):
        r = guest.get(f"/auth/join/{code}")
        assert r.status_code == unknown.status_code == 410, (name, r.status_code, unknown.status_code)
        assert "Schule A" not in r.text and MARK not in r.text, name
        r = guest.post(f"/auth/join/{code}", data={"first_name": "X", "last_name": "Y", "accept_terms": "1"},
                       follow_redirects=False)
        assert r.status_code == 410 and MARK not in r.text, name
    db.expire_all()
    assert db.execute(select(User).where(User.first_name == "X")).first() is None


def test_logged_in_teacher_of_b_with_a_code(two_tenants, db):
    w = two_tenants
    invite = _invite(w.sessions["admin_a"], f"Kurs {MARK}")
    code = _code(invite["codes"][0])
    b = w.sessions["teacher_b1"]
    me = db.get(User, w.users["teacher_b1"].id)
    before = (me.group_id, me.email, me.role)

    r = b.get(f"/auth/join/{code}")
    assert r.status_code == 409 and "Schule A" not in r.text and MARK not in r.text

    r = b.post(f"/auth/join/{code}", data={
        "first_name": "Neu", "last_name": "InA", "accept_terms": "1", "group_id": str(w.groups["b"]),
    }, follow_redirects=False)
    assert r.status_code == 303, r.text
    db.expire_all()
    new = db.execute(select(User).where(User.last_name == "InA")).scalar_one()
    assert new.group_id == w.groups["a"] and new.id != w.users["teacher_b1"].id
    me = db.get(User, w.users["teacher_b1"].id)
    assert (me.group_id, me.email, me.role) == before
