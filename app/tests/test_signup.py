"""Selbstregistrierung per Einladungscode, Infoseite, Rechtliches (ADR 0006).

"""
from __future__ import annotations

import io
import threading
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import SessionLocal
from app.models import SignupCode, User, UserSession
from app.services import signup as signup_service

from .conftest import _prime_csrf


# --- Helfer -----------------------------------------------------------------

def _enable(client, **extra):
    r = client.put("/api/v1/admin/settings", json={"signup_codes_enabled": True, **extra})
    assert r.status_code == 204, r.text


def _invite(client, *, kind="batch", count=2, storage_mb=None, expires_at=None, label="Fortbildung"):
    body = {"kind": kind, "label": label, "count": count}
    if storage_mb is not None:
        body["storage_mb"] = storage_mb
    if expires_at is not None:
        body["expires_at"] = expires_at.isoformat()
    elif kind == "pool":
        body["expires_at"] = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    r = client.post("/api/v1/admin/signup-invites", json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _plain(url: str) -> str:
    return url.rsplit("/auth/join/", 1)[1]


@pytest.fixture
def anon():
    """Frischer, nicht angemeldeter Browser."""
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as c:
        _prime_csrf(c)
        yield c


def _join(c, code, **fields):
    data = {"first_name": "Berta", "last_name": "Teil", "accept_terms": "1", **fields}
    return c.post(f"/auth/join/{code}", data=data, follow_redirects=False)


# --- Schalter ---------------------------------------------------------------

def test_join_is_404_when_disabled(client, completed_setup, anon):
    assert anon.get("/auth/join").status_code == 404
    assert anon.get("/auth/join/inv_xyz").status_code == 404
    assert _join(anon, "inv_xyz").status_code == 404


def test_login_page_hides_code_link_when_disabled(client, completed_setup, anon):
    html = anon.get("/").text
    assert "Einladungscode" not in html
    _enable(client)
    assert "Ich habe einen Einladungscode" in anon.get("/").text


# --- Anlegen ----------------------------------------------------------------

def test_create_batch_and_pool(client, completed_setup):
    _enable(client, signup_default_quota_mb=33)
    batch = _invite(client, count=3)
    assert batch["kind"] == "batch"
    assert len(batch["codes"]) == 3
    assert all(c["max_uses"] == 1 for c in batch["codes"])
    assert batch["storage_mb"] == 33  # Vorbelegung aus den Einstellungen
    assert batch["capacity"] == 3 and batch["used"] == 0

    pool = _invite(client, kind="pool", count=25, storage_mb=50)
    assert len(pool["codes"]) == 1 and pool["codes"][0]["max_uses"] == 25
    assert pool["storage_mb"] == 50

    # Klartext liegt nicht in der DB, nur Hash + verschlüsselt
    with SessionLocal() as s:
        for code in s.execute(select(SignupCode)).scalars():
            assert not code.token_hash.startswith("inv_")
            assert "inv_" not in code.token_enc


def test_pool_requires_expiry_within_30_days(client, completed_setup):
    _enable(client)
    r = client.post("/api/v1/admin/signup-invites",
                    json={"kind": "pool", "label": "x", "count": 5})
    assert r.status_code == 422
    far = (datetime.now(timezone.utc) + timedelta(days=31)).isoformat()
    r = client.post("/api/v1/admin/signup-invites",
                    json={"kind": "pool", "label": "x", "count": 5, "expires_at": far})
    assert r.status_code == 422


def test_print_sheet_lists_active_codes(client, completed_setup):
    _enable(client)
    inv = _invite(client, count=2)
    r = client.get(f"/admin/einladungen/{inv['id']}/druck")
    assert r.status_code == 200
    assert r.text.count("data:image/png;base64,") == 2
    assert "share.example.org/auth/join" in r.text


def test_teacher_cannot_manage_invites(client, completed_setup, make_teacher):
    _enable(client)
    teacher, _ = make_teacher()
    assert teacher.post("/api/v1/admin/signup-invites",
                        json={"kind": "batch", "label": "x", "count": 1}).status_code == 403
    assert teacher.get("/api/v1/admin/signup-invites").status_code == 403


# --- Einlösen ---------------------------------------------------------------

def test_join_without_credentials(client, completed_setup, anon):
    _enable(client)
    inv = _invite(client, count=1, storage_mb=25)
    code = _plain(inv["codes"][0]["url"])

    form = anon.get(f"/auth/join/{code}")
    assert form.status_code == 200
    assert "Ohne E-Mail und Passwort kannst du dich später nicht wieder anmelden" in form.text

    r = _join(anon, code)
    assert r.status_code == 303 and r.headers["location"] == "/dashboard"
    cookie = r.headers["set-cookie"]
    assert "Max-Age=2592000" in cookie  # 30 Tage

    me = anon.get("/api/v1/me").json()["data"]
    assert me["email"] is None
    assert me["is_credentialless"] is True and me["is_pending"] is False
    assert me["storage_mb"] == 25

    with SessionLocal() as s:
        user = s.get(User, me["id"])
        assert user.terms_accepted_version  # Zustimmung beim Registrieren
        sess = s.execute(select(UserSession).where(UserSession.user_id == user.id)).scalar_one()
        left = sess.expires_at - datetime.now(timezone.utc)
        assert timedelta(days=29) < left <= timedelta(days=30)

    # Banner im Dashboard
    assert "Noch keine Zugangsdaten" in anon.get("/dashboard").text

    # Code ist verbraucht
    again = _join(anon_client_fresh(), code)
    assert again.status_code == 410


def anon_client_fresh():
    from app.main import app

    c = TestClient(app, base_url="http://share.example.org")
    c.__enter__()
    _prime_csrf(c)
    return c


def test_join_with_credentials_then_login(client, completed_setup, anon):
    _enable(client)
    code = _plain(_invite(client, count=1)["codes"][0]["url"])
    r = _join(anon, code, email="berta@example.com",
              password="berta-pw-12345", password_repeat="berta-pw-12345")
    assert r.status_code == 303
    me = anon.get("/api/v1/me").json()["data"]
    assert me["email"] == "berta@example.com" and me["has_credentials"] is True
    assert "Max-Age=259200" in r.headers["set-cookie"]  # 72 h

    other = anon_client_fresh()
    r = other.post("/api/v1/auth/login",
                   json={"email": "berta@example.com", "password": "berta-pw-12345"})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("fields, field", [
    ({"email": "b@example.com"}, "password"),
    ({"password": "berta-pw-12345", "password_repeat": "berta-pw-12345"}, "email"),
    ({"email": "b@example.com", "password": "berta-pw-12345", "password_repeat": "anders-12345"}, "password_repeat"),
    ({"first_name": ""}, "first_name"),
    ({"accept_terms": ""}, "accept_terms"),
])
def test_join_validation_keeps_code(client, completed_setup, anon, fields, field):
    _enable(client)
    inv = _invite(client, count=1)
    code = _plain(inv["codes"][0]["url"])
    r = _join(anon, code, **fields)
    assert r.status_code == 422
    assert "is-invalid" in r.text
    # Code bleibt einlösbar
    assert _join(anon, code).status_code == 303


def test_join_email_taken(client, completed_setup, anon):
    _enable(client)
    code = _plain(_invite(client, count=1)["codes"][0]["url"])
    r = _join(anon, code, email="ADMIN@example.com",
              password="berta-pw-12345", password_repeat="berta-pw-12345")
    assert r.status_code == 422
    assert "schon vergeben" in r.text


def test_pool_until_exhausted(client, completed_setup):
    _enable(client)
    code = _plain(_invite(client, kind="pool", count=2)["codes"][0]["url"])
    assert _join(anon_client_fresh(), code).status_code == 303
    assert _join(anon_client_fresh(), code).status_code == 303
    r = _join(anon_client_fresh(), code)
    assert r.status_code == 410 and "aufgebraucht" in r.text


def test_join_rate_limit_fits_a_workshop(client, completed_setup):
    """Eine Fortbildung teilt sich eine Adresse: 40 Konten in Folge gehen durch."""
    from app.services import throttle

    _enable(client)
    code = _plain(_invite(client, kind="pool", count=40)["codes"][0]["url"])
    throttle.reset()
    throttle.enabled = True
    try:
        for _ in range(40):
            assert _join(anon_client_fresh(), code).status_code == 303
    finally:
        throttle.enabled = False
        throttle.reset()


def test_revoked_expired_unknown(client, completed_setup, anon):
    _enable(client)
    inv = _invite(client, count=2)
    c1, c2 = inv["codes"]
    assert client.post(f"/api/v1/admin/signup-codes/{c1['id']}/revoke").status_code == 200
    r = anon.get(f"/auth/join/{_plain(c1['url'])}")
    assert r.status_code == 410 and "zurückgezogen" in r.text

    assert client.post(f"/api/v1/admin/signup-invites/{inv['id']}/revoke").status_code == 200
    assert anon.get(f"/auth/join/{_plain(c2['url'])}").status_code == 410

    pool = _invite(client, kind="pool", count=3)
    with SessionLocal() as s:
        from app.models import SignupInvite

        s.get(SignupInvite, pool["id"]).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        s.commit()
    r = anon.get(f"/auth/join/{_plain(pool['codes'][0]['url'])}")
    assert r.status_code == 410 and "abgelaufen" in r.text

    r = anon.get("/auth/join/inv_gibtsnicht")
    assert r.status_code == 410 and "gibt es nicht" in r.text


def test_code_entry_normalizes(client, completed_setup, anon):
    _enable(client)
    code = _plain(_invite(client, count=1)["codes"][0]["url"])
    short = code.removeprefix("inv_")
    r = anon.get(f"/auth/join?code=  {short} ", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/auth/join/{code}"


def test_parallel_redeem_creates_one_account(client, completed_setup):
    _enable(client)
    code = _plain(_invite(client, count=1)["codes"][0]["url"])
    results = []

    def worker():
        with SessionLocal() as s:
            try:
                reg = signup_service.Registration("P", "Q", None, None)
                signup_service.redeem(s, code, reg)
                s.commit()
                results.append("ok")
            except signup_service.SignupRejected:
                s.rollback()
                results.append("rejected")

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 1
    with SessionLocal() as s:
        assert s.execute(select(SignupCode)).scalar_one().used_count == 1


def test_logged_in_user_sees_hint(client, completed_setup):
    _enable(client)
    code = _plain(_invite(client, count=1)["codes"][0]["url"])
    r = client.get(f"/auth/join/{code}")
    assert r.status_code == 409 and "schon angemeldet" in r.text


def test_invite_detail_lists_accounts(client, completed_setup):
    _enable(client)
    inv = _invite(client, count=2)
    _join(anon_client_fresh(), _plain(inv["codes"][0]["url"]), first_name="Carla")
    d = client.get(f"/api/v1/admin/signup-invites/{inv['id']}").json()["data"]
    assert d["used"] == 1
    assert [a["display_name"] for a in d["accounts"]] == ["Carla Teil"]
    assert d["accounts"][0]["has_credentials"] is False

    users = client.get(f"/api/v1/admin/users?status=credentialless").json()["data"]
    assert [u["first_name"] for u in users] == ["Carla"]
    assert client.get("/api/v1/admin/users?status=pending").json()["data"] == []
    by_invite = client.get(f"/api/v1/admin/users?signup_invite_id={inv['id']}").json()["data"]
    assert len(by_invite) == 1


# --- Konto ohne Zugangsdaten ------------------------------------------------

def test_set_credentials(client, completed_setup, anon):
    _enable(client)
    _join(anon, _plain(_invite(client, count=1)["codes"][0]["url"]))
    r = anon.post("/api/v1/me/credentials", json={
        "email": "dora@example.com", "password": "dora-pw-12345", "password_repeat": "dora-pw-12345",
    })
    assert r.status_code == 200, r.text
    assert r.json()["data"]["is_credentialless"] is False
    # Zweites Mal → 409
    r = anon.post("/api/v1/me/credentials", json={
        "email": "x@example.com", "password": "dora-pw-12345", "password_repeat": "dora-pw-12345",
    })
    assert r.status_code == 409
    assert anon_client_fresh().post("/api/v1/auth/login", json={
        "email": "dora@example.com", "password": "dora-pw-12345"}).status_code == 200


def test_credentials_endpoint_rejects_normal_accounts(client, completed_setup):
    r = client.post("/api/v1/me/credentials", json={
        "email": "x@example.com", "password": "xxxx-pw-12345", "password_repeat": "xxxx-pw-12345",
    })
    assert r.status_code == 409


def test_session_slides_for_credentialless(client, completed_setup, anon):
    _enable(client)
    _join(anon, _plain(_invite(client, count=1)["codes"][0]["url"]))
    with SessionLocal() as s:
        sess = s.execute(select(UserSession)).scalars().all()[-1]
        sess.expires_at = datetime.now(timezone.utc) + timedelta(days=10)
        s.commit()
        token = sess.token
    r = anon.get("/dashboard")
    assert r.status_code == 200
    assert "Max-Age=2592000" in r.headers.get("set-cookie", "")
    with SessionLocal() as s:
        left = s.get(UserSession, token).expires_at - datetime.now(timezone.utc)
        assert left > timedelta(days=29)


def test_rescue_link_without_email(client, completed_setup, anon):
    _enable(client)
    _join(anon, _plain(_invite(client, count=1)["codes"][0]["url"]))
    uid = anon.get("/api/v1/me").json()["data"]["id"]

    r = client.post(f"/api/v1/admin/users/{uid}/reset")
    data = r.json()["data"]
    assert data["mail_sent"] is False
    assert data["reset_qr"].startswith("data:image/png;base64,")
    token = data["reset_link"].rsplit("/", 1)[-1]

    rescued = anon_client_fresh()
    form = rescued.get(f"/auth/reset/{token}")
    assert 'name="email"' in form.text
    r = rescued.post(f"/auth/reset/{token}",
                     data={"email": "emil@example.com", "password": "emil-pw-12345"},
                     follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/dashboard"
    me = rescued.get("/api/v1/me").json()["data"]
    assert me["id"] == uid and me["email"] == "emil@example.com"


def test_admin_invite_still_pending(client, completed_setup):
    r = client.post("/api/v1/admin/users", json={
        "first_name": "Ina", "last_name": "Offen", "email": "ina@example.com",
        "role": "teacher", "mode": "invite"})
    assert r.status_code == 201
    u = r.json()["data"]["user"]
    assert u["is_pending"] is True and u["is_credentialless"] is False


# --- Infoseite & Rechtliches ------------------------------------------------

def _upload(client, title="Info"):
    files = {"file": ("index.html", io.BytesIO(b"<h1>Willkommen</h1>"), "text/html")}
    return client.post("/api/v1/pages", files=files,
                       data={"title": title, "is_public": "true"}).json()["data"]


def test_landing_page(client, completed_setup, anon):
    page = _upload(client)
    share = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]

    cands = client.get("/api/v1/admin/landing-candidates").json()["data"]
    assert [c["share_id"] for c in cands] == [share["id"]]

    r = client.put("/api/v1/admin/settings",
                   json={"landing_enabled": True, "landing_share_id": share["id"]})
    assert r.status_code == 204, r.text
    html = anon.get("/").text
    assert f"https://pages.example.org/p/{share['slug']}" in html
    assert 'href="/anmelden"' in html
    # /anmelden zeigt immer die Anmeldeseite
    assert "Bitte mit Konto anmelden" in anon.get("/anmelden").text
    # Hinweis-Parameter → Anmeldeseite
    assert "Bitte mit Konto anmelden" in anon.get("/?logged_out=terms").text

    # Freigabe privat → zurück zur Anmeldeseite
    client.put(f"/api/v1/page-shares/{share['id']}", json={"is_public": False})
    assert "Bitte mit Konto anmelden" in anon.get("/").text


def test_landing_rejects_private_share(client, completed_setup):
    page = _upload(client)
    share = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
    client.put(f"/api/v1/page-shares/{share['id']}", json={"is_public": False})
    r = client.put("/api/v1/admin/settings", json={"landing_share_id": share["id"]})
    assert r.status_code == 422
    assert client.put("/api/v1/admin/settings", json={"landing_share_id": 0}).status_code == 204


def test_legal_pages(client, completed_setup, anon):
    assert anon.get("/impressum").status_code == 404
    assert "Impressum" not in anon.get("/").text
    client.put("/api/v1/admin/settings", json={"imprint_text": "Max Muster\nStraße 1"})
    r = anon.get("/impressum")
    assert r.status_code == 200 and "Max Muster" in r.text
    assert 'href="/impressum"' in anon.get("/").text
    assert anon.get("/datenschutz").status_code == 404
