"""Isolation, Bereich 15: IServ-Anmeldung mit vertauschtem oder manipuliertem Flow-Cookie.

Was ``test_groups_iserv`` schon zeigt (Konten nur
in der Gruppe des IServ, fremde E-Mail, fremde Antwort, gleiche Kennung in
zwei Gruppen, Verknüpfen nur in der eigenen Gruppe), wird hier nicht
wiederholt. Neu:

1. Ein verändertes Flow-Cookie ist wertlos: kein Tausch, keine Anmeldung.
2. Das Flow-Cookie eines Starts über A, zurückgespielt in einen Ablauf über B
   (der Code stammt von B): getauscht wird nur gegen den IServ von A, also
   scheitert der Tausch; kein Konto, keine Sitzung.
3. Ein abgelaufenes Flow-Cookie gilt nicht, auch wenn es sonst stimmt.
4. Wird der IServ von A nach dem Start ausgeschaltet, endet der Rücksprung
   ohne Tausch.
5. Ein gefälschtes Schul-Cookie (``hs_group``) führt höchstens zur
   Anmeldeseite einer Schule, nie an Konten vorbei.

IServ ist gefälscht (``oidc_fake``), kein Netz.
"""
from __future__ import annotations

import time

from sqlalchemy import select

from app.models import User
from app.services import iserv as iserv_service
from app.tests.test_groups import _user, login, world  # noqa: F401 — Fixtures
from app.tests.test_groups_iserv import (  # noqa: F401 — Fixtures
    ISSUER_A,
    ISSUER_B,
    LEHRKRAFT,
    STATE,
    _put,
    oidc_fake,
    schulen,
)

FLOW = iserv_service.FLOW_COOKIE


def _start(c, slug: str):
    r = c.get(f"/auth/iserv/start?flow=login&g={slug}", follow_redirects=False)
    assert r.status_code == 303, r.text
    return r


def _flow_cookie(c) -> str:
    value = c.cookies.get(FLOW, path=iserv_service.FLOW_COOKIE_PATH)
    assert value, "kein Flow-Cookie"
    return value


def _set_flow(c, value: str) -> None:
    # Nach einem Rücksprung hat der Server das Cookie gelöscht; dann gilt die
    # Domain der übrigen Cookies.
    jar = list(c.cookies.jar)
    domain = next((ck.domain for ck in jar if ck.name == FLOW), None) or jar[0].domain
    if any(ck.name == FLOW for ck in jar):
        c.cookies.delete(FLOW, domain=domain, path=iserv_service.FLOW_COOKIE_PATH)
    c.cookies.set(FLOW, value, domain=domain, path=iserv_service.FLOW_COOKIE_PATH)


def _back(c):
    return c.get(f"/auth/iserv/callback?code=abc&state={STATE}", follow_redirects=False)


def _no_account(db, email="neu@example.com"):
    db.expire_all()
    return db.execute(select(User).where(User.email == email)).first() is None


def _logged_out(c) -> bool:
    return c.get("/api/v1/me").status_code == 401


def test_tampered_flow_cookie_is_worthless(schulen, db, login):
    schulen["antworten"][ISSUER_B] = LEHRKRAFT
    c = login()
    _start(c, "schule-b")
    value = _flow_cookie(c)
    for forged in (value[:-4] + ("AAAA" if not value.endswith("AAAA") else "BBBB"),
                   value[::-1], "x" + value, ""):
        _set_flow(c, forged)
        r = _back(c)
        assert r.headers["location"] == "/?iserv_error=state", (forged[:20], r.headers.get("location"))
    assert schulen["getauscht"] == []
    assert _no_account(db) and _logged_out(c)


def test_flow_cookie_of_a_replayed_into_flow_of_b(schulen, db, login):
    """Code von B, Cookie von A: getauscht wird gegen A — und A kennt den Code nicht."""
    schulen["antworten"][ISSUER_B] = LEHRKRAFT          # nur B antwortet
    x = login()
    _start(x, "schule-a")
    cookie_a = _flow_cookie(x)

    y = login()
    assert _start(y, "schule-b").headers["location"].startswith(ISSUER_B)
    _set_flow(y, cookie_a)
    r = _back(y)
    assert r.headers["location"] == "/?iserv_error=token", r.headers.get("location")
    assert schulen["getauscht"] == [ISSUER_A]
    assert _no_account(db) and _logged_out(y)

    # Gegenprobe: mit dem eigenen Cookie klappt derselbe Ablauf über B.
    z = login()
    _start(z, "schule-b")
    r = _back(z)
    assert r.headers["location"] == "/dashboard", r.headers.get("location")
    db.expire_all()
    konto = db.execute(select(User).where(User.email == "neu@example.com")).scalar_one()
    assert konto.group_id == schulen["b"]


def test_a_answer_with_a_cookie_never_lands_in_b(schulen, db, login):
    """Auch wenn A antwortet: Das Konto entsteht in A, nie in B."""
    schulen["antworten"][ISSUER_A] = LEHRKRAFT
    x = login()
    _start(x, "schule-a")
    cookie_a = _flow_cookie(x)
    y = login()
    _start(y, "schule-b")
    _set_flow(y, cookie_a)
    _back(y)
    db.expire_all()
    rows = db.execute(select(User).where(User.iserv_uuid == LEHRKRAFT["iserv:uuid"])).scalars().all()
    assert [u.group_id for u in rows] in ([], [schulen["a"]])
    assert schulen["getauscht"] == [ISSUER_A]


def test_expired_flow_cookie_is_rejected(schulen, db, login, monkeypatch):
    schulen["antworten"][ISSUER_B] = LEHRKRAFT
    c = login()
    _start(c, "schule-b")
    later = time.time() + iserv_service.COOKIE_TTL_SECONDS + 5
    monkeypatch.setattr(iserv_service.time, "time", lambda: later)
    r = _back(c)
    assert r.headers["location"] == "/?iserv_error=state"
    assert schulen["getauscht"] == [] and _no_account(db)


def test_iserv_switched_off_after_start(schulen, db, login):
    schulen["antworten"][ISSUER_A] = LEHRKRAFT
    c = login()
    _start(c, "schule-a")
    assert _put(schulen["root_client"], schulen["a"], iserv_enabled=False).status_code == 200
    r = _back(c)
    assert r.headers["location"].startswith("/?iserv_error="), r.headers.get("location")
    assert schulen["getauscht"] == [] and _no_account(db) and _logged_out(c)


def test_forged_school_cookie(schulen, db, login):
    schulen["antworten"][ISSUER_A] = LEHRKRAFT
    schulen["antworten"][ISSUER_B] = LEHRKRAFT
    for value in ("gibt-es-nicht", "schule-a", "../schule-b", "schule-a; hs_x=1"):
        c = login()
        c.cookies.set(iserv_service.GROUP_COOKIE, value)
        r = c.get("/auth/iserv/start?flow=login", follow_redirects=False)
        assert r.status_code in (303, 200), (value, r.status_code)
        loc = r.headers.get("location", "")
        if value == "schule-a":
            # Gemerkte Schule A: führt zum IServ von A — nicht weiter.
            assert loc.startswith(ISSUER_A), loc
        else:
            assert not loc.startswith(ISSUER_B), (value, loc)
        assert _logged_out(c)
    assert schulen["getauscht"] == [] and _no_account(db)
