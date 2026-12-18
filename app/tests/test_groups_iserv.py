"""Gruppen, Etappe B: IServ je Gruppe (ADR 0010).


Geprüft wird vor allem die Trennung: Eine Anmeldung über den IServ der
Gruppe B findet, verknüpft und erzeugt nur Konten der Gruppe B. Dazu die
Rechte an den Einstellungen, die Anmeldeadresse ``/g/<kürzel>``, die Auswahl
„Schule wählen“ und das Verhalten bei ausgeschalteten Gruppen.
"""
from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import AuditLog, Group, User
from app.services import iserv as iserv_service
from app.services import oidc
from app.services import settings as settings_repo
from app.tests.test_groups import (  # noqa: F401 — Fixtures und Helfer
    PW,
    _err,
    _user,
    login,
    world,
)

ISSUER_A = "https://iserv-a.example.org"
ISSUER_B = "https://iserv-b.example.org"
ISSUER_C = "https://iserv-c.example.org"
STATE = "state-fuer-den-test"
VERIFIER = "verifier-fuer-den-test"

LEHRKRAFT = {
    "iserv:uuid": "uuid-neu",
    "email": "neu@example.com",
    "given_name": "Nina",
    "family_name": "Neu",
    "iserv:roles": ["Lehrer"],
}


def _put(c, gid, **body):
    return c.put(f"/api/v1/admin/groups/{gid}/iserv", json=body)


@pytest.fixture
def oidc_fake(monkeypatch):
    """Zwei (oder mehr) IServ ohne Netz.

    ``antworten[issuer] = claims`` legt fest, was welcher IServ zurückgibt.
    ``getauscht`` merkt sich, gegen welchen Aussteller getauscht wurde.
    """
    antworten: dict[str, dict] = {}
    getauscht: list[str] = []

    monkeypatch.setattr(
        oidc,
        "authorization_url",
        lambda issuer, client_id, redirect_uri, groups_scope=None: (f"{issuer}/iserv/oauth/v2/auth", STATE, VERIFIER),
    )

    def exchange_code(**kwargs):
        getauscht.append(kwargs["issuer"])
        if kwargs["issuer"] not in antworten:
            raise oidc.OidcError("kein Token von diesem IServ")
        return antworten[kwargs["issuer"]]

    monkeypatch.setattr(oidc, "exchange_code", exchange_code)
    return {"antworten": antworten, "getauscht": getauscht}


@pytest.fixture
def schulen(world, db, oidc_fake):
    """``world`` mit eingeschaltetem IServ in A (Standardgruppe) und B."""
    root = world["root_client"]
    r = _put(
        root, world["a"],
        iserv_issuer=ISSUER_A, iserv_client_id="htmlshare-a", iserv_client_secret="geheim-a",
        iserv_enabled=True, iserv_autocreate=True,
    )
    assert r.status_code == 200, r.text
    r = _put(
        root, world["b"],
        iserv_issuer=ISSUER_B, iserv_client_id="htmlshare-b", iserv_client_secret="geheim-b",
        iserv_enabled=True, iserv_autocreate=True,
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    return {**world, **oidc_fake}


def _rundreise(c, slug: str | None = None, flow: str = "login"):
    """Start und Rücksprung; gibt ``(Ziel des Starts, Antwort des Rücksprungs)``."""
    url = f"/auth/iserv/start?flow={flow}" + (f"&g={slug}" if slug else "")
    start = c.get(url, follow_redirects=False)
    assert start.status_code == 303, start.text
    back = c.get(f"/auth/iserv/callback?code=abc&state={STATE}", follow_redirects=False)
    return start.headers["location"], back


# --- Einstellungen und Rechte --------------------------------------------------


def test_iserv_settings_api_and_rights(world, db):
    root, admin_a, admin_b = world["root_client"], world["admin_a_client"], world["admin_b_client"]
    b = world["b"]

    # Einschalten ohne Zugangsdaten geht nicht.
    r = _put(root, b, iserv_enabled=True)
    assert r.status_code == 422 and r.json()["error"]["field"] == "iserv_enabled"
    r = _put(root, b, iserv_issuer="http://unsicher.example.org")
    assert r.status_code == 422

    r = _put(
        root, b,
        iserv_issuer=ISSUER_B + "/", iserv_client_id=" htmlshare-b ",
        iserv_client_secret="streng-geheim", iserv_enabled=True, listed_on_login=True,
    )
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["iserv_issuer"] == ISSUER_B and d["iserv_client_id"] == "htmlshare-b"
    assert d["iserv_client_secret_set"] is True and d["iserv_configured"] is True
    assert d["is_default"] is False and d["can_edit_connection"] is True
    assert d["redirect_uri"].endswith("/auth/iserv/callback")
    assert d["group_url"].endswith("/g/schule-b")
    assert "streng-geheim" not in r.text

    # Verschlüsselt in der Gruppe, nicht in den Instanz-Einstellungen.
    db.expire_all()
    group = db.get(Group, b)
    assert group.iserv_client_secret_enc and "streng-geheim" not in group.iserv_client_secret_enc
    assert iserv_service.load_config(db, group).client_secret == "streng-geheim"
    assert iserv_service.load_config(db).issuer == ""

    # Leeres Secret heißt „unverändert“.
    assert _put(root, b, iserv_client_secret="").status_code == 200
    db.expire_all()
    assert iserv_service.load_config(db, db.get(Group, b)).client_secret == "streng-geheim"

    # Admin der Gruppe: eigene Gruppe lesen und Örtliches ändern.
    r = admin_b.get(f"/api/v1/admin/groups/{b}/iserv")
    assert r.status_code == 200 and r.json()["data"]["can_edit_connection"] is False
    r = _put(admin_b, b, iserv_autocreate=True, iserv_teacher_markers="Lehrer, Kollegium",
             contact_name="Frau  Beispiel", contact_email="it@schule-b.example.org")
    assert r.status_code == 200, r.text
    d = r.json()["data"]
    assert d["iserv_autocreate"] is True and d["iserv_teacher_markers"] == "lehrer,kollegium"
    assert d["contact_name"] == "Frau Beispiel"
    assert _put(admin_b, b, contact_email="keine-adresse").status_code == 422

    # … aber nicht, wohin die App Anfragen schickt.
    for body in ({"iserv_issuer": ISSUER_C}, {"iserv_client_secret": "x"},
                 {"iserv_enabled": False}, {"listed_on_login": False}):
        r = _put(admin_b, b, **body)
        assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED", body

    # Fremde Gruppe: als gäbe es sie nicht.
    assert admin_a.get(f"/api/v1/admin/groups/{b}/iserv").status_code == 404
    assert _put(admin_a, b, iserv_autocreate=False).status_code == 404
    assert admin_a.post(f"/api/v1/admin/groups/{b}/iserv-test").status_code == 404
    assert admin_a.get(f"/api/v1/admin/groups/{b}/qr.png").status_code == 404
    r = admin_b.get(f"/api/v1/admin/groups/{b}/qr.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"

    # Audit nennt Felder, nie Werte; der Admin der Gruppe sieht den Eintrag.
    rows = db.execute(
        select(AuditLog).where(AuditLog.action == "group.iserv_updated")
    ).scalars().all()
    assert rows and all(row.group_id == b for row in rows)
    assert "streng-geheim" not in str([row.payload for row in rows])
    assert any("iserv_client_secret" in row.payload["fields"] for row in rows)

    # Der Superadmin kann dem Admin der Gruppe auch das nehmen (Regel R1).
    r = root.put(f"/api/v1/admin/groups/{b}/rules", json={"denied": ["admin.group_settings"]})
    assert r.status_code == 200, r.text
    r = admin_b.get(f"/api/v1/admin/groups/{b}/iserv")
    assert r.status_code == 403 and _err(r) == "PERMISSION_DENIED"


def test_default_group_is_the_instance_iserv(world, db):
    """Der IServ der Standardgruppe liegt in den Instanz-Einstellungen."""
    root, a = world["root_client"], world["a"]
    r = _put(root, a, iserv_issuer=ISSUER_A, iserv_client_id="htmlshare-a",
             iserv_client_secret="geheim-a", iserv_enabled=True,
             contact_name="IT der Stammschule")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["is_default"] is True

    db.expire_all()
    group = db.get(Group, a)
    assert group.iserv_issuer == "" and group.iserv_client_secret_enc is None
    assert settings_repo.get_scalar(db, "iserv_issuer") == ISSUER_A
    assert settings_repo.get_scalar(db, "admin_contact_name") == "IT der Stammschule"
    cfg = iserv_service.load_config(db)
    assert cfg.login_available and cfg.client_secret == "geheim-a"
    assert iserv_service.load_config(db, group).issuer == ISSUER_A


def test_without_groups_the_endpoints_are_off(client, completed_setup):
    r = client.get("/api/v1/admin/groups/1/iserv")
    assert r.status_code == 404 and _err(r) == "FEATURE_DISABLED"


# --- Anmeldung bleibt in der Gruppe ---------------------------------------------


def test_login_creates_and_finds_accounts_only_in_its_group(schulen, db, login):
    b, a = schulen["b"], schulen["a"]
    schulen["antworten"][ISSUER_B] = LEHRKRAFT
    schulen["antworten"][ISSUER_A] = {**LEHRKRAFT, "email": "andere@example.com"}

    c = login()
    ziel, back = _rundreise(c, "schule-b")
    assert ziel.startswith(ISSUER_B)
    assert back.headers["location"] == "/dashboard", back.headers["location"]
    assert schulen["getauscht"] == [ISSUER_B]
    konto_b = db.execute(select(User).where(User.email == "neu@example.com")).scalar_one()
    assert konto_b.group_id == b and konto_b.iserv_uuid == "uuid-neu"
    assert c.cookies.get(iserv_service.GROUP_COOKIE) == "schule-b"

    # Dieselbe Kennung über den IServ von A ist eine andere Person.
    c2 = login()
    ziel, back = _rundreise(c2, "schule-a")
    assert ziel.startswith(ISSUER_A)
    assert back.headers["location"] == "/dashboard"
    konto_a = db.execute(select(User).where(User.email == "andere@example.com")).scalar_one()
    assert konto_a.group_id == a and konto_a.iserv_uuid == "uuid-neu"
    assert konto_a.id != konto_b.id

    # Wiederkehrend über B: wieder das Konto aus B.
    c3 = login()
    _ziel, back = _rundreise(c3, "schule-b")
    assert back.headers["location"] == "/dashboard"
    assert c3.get("/api/v1/me").json()["data"]["id"] == konto_b.id

    # In derselben Gruppe bleibt die Kennung eindeutig.
    db.add(User(email="doppelt@example.com", first_name="D", last_name="D", role="teacher",
                is_active=True, group_id=b, iserv_uuid="uuid-neu"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_email_of_another_group_is_rejected(schulen, db, login):
    """Adresse aus Gruppe A über den IServ von B: kein Verknüpfen, kein Konto."""
    fremd = schulen["teacher_a"]
    schulen["antworten"][ISSUER_B] = {**LEHRKRAFT, "email": fremd.email.upper()}
    vorher = db.execute(select(User.id)).all()

    c = login()
    _ziel, back = _rundreise(c, "schule-b")
    assert back.headers["location"] == "/?iserv_error=other_group"
    db.expire_all()
    assert db.get(User, fremd.id).iserv_uuid is None
    assert len(db.execute(select(User.id)).all()) == len(vorher)
    eintrag = db.execute(
        select(AuditLog).where(AuditLog.action == "login.failed").order_by(AuditLog.id.desc())
    ).scalars().first()
    assert eintrag.payload["reason"] == "iserv_other_group" and eintrag.group_id == schulen["b"]
    seite = c.get("/?iserv_error=other_group")
    assert "nicht zu dieser" in seite.text

    # In der eigenen Gruppe bleibt es beim Bestätigen per Passwort.
    schulen["antworten"][ISSUER_A] = {**LEHRKRAFT, "email": fremd.email}
    c2 = login()
    _ziel, back = _rundreise(c2, "schule-a")
    assert back.headers["location"] == "/auth/iserv/verknuepfen"
    r = c2.post("/api/v1/auth/iserv/link-confirm", json={"password": PW})
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(User, fremd.id).iserv_uuid == "uuid-neu"


def test_answer_of_another_iserv_does_not_fit(schulen, db, login):
    """Getauscht wird nur gegen den IServ der Gruppe aus dem Flow-Cookie."""
    schulen["antworten"][ISSUER_A] = LEHRKRAFT  # B antwortet nicht
    c = login()
    _ziel, back = _rundreise(c, "schule-b")
    assert back.headers["location"] == "/?iserv_error=token"
    assert schulen["getauscht"] == [ISSUER_B]
    assert db.execute(select(User).where(User.email == "neu@example.com")).first() is None


def test_self_provisioning_respects_the_account_limit(schulen, db, login):
    """Die Höchstzahl gilt auch für die IServ-Selbstanlage."""
    b = schulen["b"]
    r = schulen["root_client"].put(f"/api/v1/admin/groups/{b}/rules", json={"max_users": 2})
    assert r.status_code == 200, r.text
    # Die Gruppe ist voll: Anlegen durch den Admin scheitert …
    r = schulen["admin_b_client"].post(
        "/api/v1/admin/users",
        json={"email": "voll@example.com", "first_name": "V", "last_name": "V", "role": "teacher"},
    )
    assert r.status_code == 409 and _err(r) == "GROUP_FULL", r.text
    # … und die Selbstanlage über den IServ der Gruppe ebenso.
    schulen["antworten"][ISSUER_B] = LEHRKRAFT
    c = login()
    _ziel, back = _rundreise(c, "schule-b")
    assert back.headers["location"] == "/?iserv_error=group_full"
    assert db.execute(select(User).where(User.email == "neu@example.com")).first() is None
    eintrag = db.execute(
        select(AuditLog).where(AuditLog.action == "login.failed").order_by(AuditLog.id.desc())
    ).scalars().first()
    assert eintrag.payload["reason"] == "iserv_group_full" and eintrag.group_id == b
    assert "Höchstzahl ist erreicht" in c.get("/?iserv_error=group_full").text

    # Mit Platz entsteht das Konto; danach meldet es sich auch in der vollen Gruppe an.
    r = schulen["root_client"].put(f"/api/v1/admin/groups/{b}/rules", json={"max_users": 3})
    assert r.status_code == 200, r.text
    _ziel, back = _rundreise(login(), "schule-b")
    assert back.headers["location"] == "/dashboard"
    db.expire_all()
    konto = db.execute(select(User).where(User.email == "neu@example.com")).scalar_one()
    assert konto.group_id == b
    _ziel, back = _rundreise(login(), "schule-b")
    assert back.headers["location"] == "/dashboard"


def test_link_from_profile_uses_the_own_group(schulen, db, login):
    schulen["antworten"][ISSUER_B] = LEHRKRAFT
    c = login("lehrkraft-b@example.com")
    # ``g`` zählt beim Verknüpfen nicht — es bleibt der IServ der eigenen Gruppe.
    ziel, back = _rundreise(c, "schule-a", flow="link")
    assert ziel.startswith(ISSUER_B)
    assert back.headers["location"] == "/profil?iserv=ok"
    db.expire_all()
    assert db.get(User, schulen["teacher_b"].id).iserv_uuid == "uuid-neu"

    # Dieselbe Kennung ist in Gruppe A noch frei.
    schulen["antworten"][ISSUER_A] = LEHRKRAFT
    c2 = login("lehrkraft-a@example.com")
    _ziel, back = _rundreise(c2, flow="link")
    assert back.headers["location"] == "/profil?iserv=ok"

    # Gruppe ohne IServ: Im Profil gibt es nichts zu verknüpfen.
    r = schulen["root_client"].post("/api/v1/admin/groups", json={"name": "Fortbildung"})
    kurs = r.json()["data"]["id"]
    _user(db, "kurs@example.com", "teacher", kurs)
    c3 = login("kurs@example.com")
    r = c3.get("/auth/iserv/start?flow=link", follow_redirects=False)
    assert r.headers["location"] == "/profil?iserv_error=disabled"
    assert "Mit IServ verknüpfen" not in c3.get("/profil").text
    assert "Mit IServ verknüpfen" in login("admin-b@example.com").get("/profil").text


# --- Anmeldeadresse und Auswahl ---------------------------------------------------


def test_group_address_and_school_chooser(schulen, db, login):
    root, a, b = schulen["root_client"], schulen["a"], schulen["b"]
    r = root.post("/api/v1/admin/groups", json={"name": "Fortbildung KI"})
    kurs = r.json()["data"]["id"]

    # Unbekanntes Kürzel: gleiche Weiterleitung, kein Cookie.
    c = login()
    r = c.get("/g/gibt-es-nicht", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/anmelden"
    assert c.cookies.get(iserv_service.GROUP_COOKIE) is None

    # Nichts gelistet, nichts gemerkt: kein IServ-Knopf.
    assert 'data-hs="iserv-login"' not in c.get("/anmelden").text
    r = c.get("/auth/iserv/start?flow=login", follow_redirects=False)
    assert r.headers["location"] == "/?iserv_error=disabled"
    assert c.get("/anmelden/schule", follow_redirects=False).headers["location"] == "/anmelden"

    # Gruppen-Adresse merkt die Schule.
    r = c.get("/g/schule-b", follow_redirects=False)
    assert r.headers["location"] == "/anmelden"
    assert c.cookies.get(iserv_service.GROUP_COOKIE) == "schule-b"
    seite = c.get("/anmelden").text
    assert 'data-hs="iserv-login"' in seite and "(Schule B)" in seite
    assert 'data-hs="iserv-switch"' not in seite
    r = c.get("/auth/iserv/start?flow=login", follow_redirects=False)
    assert r.headers["location"].startswith(ISSUER_B)

    # Eine gelistete Schule: der Knopf führt ohne Umweg hin.
    assert _put(root, a, listed_on_login=True).status_code == 200
    c2 = login()
    seite = c2.get("/anmelden").text
    assert 'data-hs="iserv-login"' in seite and "(Schule" not in seite
    r = c2.get("/auth/iserv/start?flow=login", follow_redirects=False)
    assert r.headers["location"].startswith(ISSUER_A)

    # Zwei gelistete Schulen: Auswahl. Gruppen ohne IServ erscheinen nie.
    assert _put(root, b, listed_on_login=True).status_code == 200
    assert _put(root, kurs, listed_on_login=True).status_code == 200
    c3 = login()
    r = c3.get("/auth/iserv/start?flow=login", follow_redirects=False)
    assert r.headers["location"] == "/anmelden/schule"
    auswahl = c3.get("/anmelden/schule").text
    assert "Schule A" in auswahl and "Schule B" in auswahl and "Fortbildung KI" not in auswahl
    r = c3.get("/auth/iserv/start?flow=login&g=schule-b", follow_redirects=False)
    assert r.headers["location"].startswith(ISSUER_B)
    assert c3.cookies.get(iserv_service.GROUP_COOKIE) == "schule-b"
    assert 'data-hs="iserv-switch"' in c3.get("/anmelden").text

    # Ausgeschalteter IServ: Die gemerkte Schule zählt nicht mehr.
    assert _put(root, b, iserv_enabled=False).status_code == 200
    r = c3.get("/auth/iserv/start?flow=login", follow_redirects=False)
    assert r.headers["location"].startswith(ISSUER_A)


# --- Umhängen ---------------------------------------------------------------------


def test_moving_an_account_drops_the_iserv_link(schulen, db):
    root, a, b = schulen["root_client"], schulen["a"], schulen["b"]
    mit = schulen["teacher_b"]
    mit.iserv_uuid = "uuid-b-1"
    ohne = User(email="nur-iserv@example.com", first_name="N", last_name="I", role="teacher",
                is_active=True, group_id=b, iserv_uuid="uuid-b-2")
    db.add(ohne)
    db.commit()

    r = root.put(f"/api/v1/admin/users/{ohne.id}", json={"group_id": a})
    assert r.status_code == 409 and _err(r) == "NEEDS_PASSWORD", r.text
    db.expire_all()
    assert db.get(User, ohne.id).group_id == b and db.get(User, ohne.id).iserv_uuid == "uuid-b-2"

    r = root.put(f"/api/v1/admin/users/{mit.id}", json={"group_id": a})
    assert r.status_code == 200, r.text
    db.expire_all()
    konto = db.get(User, mit.id)
    assert konto.group_id == a and konto.iserv_uuid is None and konto.iserv_linked_at is None
    eintrag = db.execute(
        select(AuditLog).where(
            AuditLog.action == "user.iserv.unlinked", AuditLog.target_id == mit.id
        )
    ).scalar_one()
    assert eintrag.payload == {"via": "group_changed"}


# --- Gruppen ausgeschaltet ----------------------------------------------------------


def test_disabled_groups_fall_back_to_the_instance_iserv(schulen, db, login):
    root, b = schulen["root_client"], schulen["b"]
    stamm, fremd = schulen["teacher_a"], schulen["teacher_b"]
    stamm.iserv_uuid = "uuid-stamm"
    fremd.iserv_uuid = "uuid-fremd"
    db.commit()

    # Die Liste nennt, wessen IServ beim Ausschalten ruht.
    nur_iserv = User(email="nur-iserv@example.com", first_name="N", last_name="I",
                     role="teacher", is_active=True, group_id=b, iserv_uuid="uuid-b-2")
    db.add(nur_iserv)
    db.commit()
    zeilen = {g["id"]: g for g in root.get("/api/v1/admin/groups").json()["data"]["groups"]}
    assert zeilen[b]["iserv_enabled"] is True and zeilen[b]["iserv_only_count"] == 1
    assert zeilen[schulen["a"]]["iserv_enabled"] is True

    # Ein Rundgang, der mit Gruppen begann, endet nach dem Ausschalten.
    c = login()
    assert c.get("/auth/iserv/start?flow=login&g=schule-b", follow_redirects=False).status_code == 303
    assert root.post("/api/v1/admin/groups/disable").status_code == 204
    back = c.get(f"/auth/iserv/callback?code=abc&state={STATE}", follow_redirects=False)
    assert back.headers["location"] == "/?iserv_error=state"

    # Jetzt gilt der IServ der Instanz — der der Standardgruppe.
    seite = c.get("/anmelden").text
    assert 'data-hs="iserv-login"' in seite and "(Schule" not in seite
    schulen["antworten"][ISSUER_A] = {**LEHRKRAFT, "iserv:uuid": "uuid-stamm"}
    ziel, back = _rundreise(login())
    assert ziel.startswith(ISSUER_A) and back.headers["location"] == "/dashboard"

    # Konten anderer Gruppen erreicht er nicht, auch nicht über ihre Kennung.
    schulen["antworten"][ISSUER_A] = {**LEHRKRAFT, "iserv:uuid": "uuid-fremd",
                                      "email": "ganz-neu@example.com"}
    _ziel, back = _rundreise(login())
    assert back.headers["location"] == "/dashboard"  # Selbstanlage: neues Konto ohne Gruppe
    neu = db.execute(select(User).where(User.email == "ganz-neu@example.com")).scalar_one()
    assert neu.group_id is None and neu.id != fremd.id
    schulen["antworten"][ISSUER_A] = {**LEHRKRAFT, "email": fremd.email}
    _ziel, back = _rundreise(login())
    assert back.headers["location"] == "/?iserv_error=other_group"
    assert "Mit IServ verknüpfen" not in login("admin-b@example.com").get("/profil").text

    # Wieder einschalten: Der IServ von B gilt wieder, mit denselben Werten.
    assert root.post("/api/v1/admin/groups/enable", json={}).status_code == 201
    db.expire_all()
    assert iserv_service.load_config(db, db.get(Group, b)).login_available
    assert db.get(User, neu.id).group_id == schulen["a"]
    schulen["antworten"][ISSUER_B] = {**LEHRKRAFT, "iserv:uuid": "uuid-fremd"}
    c4 = login()
    _ziel, back = _rundreise(c4, "schule-b")
    assert back.headers["location"] == "/dashboard"
    assert c4.get("/api/v1/me").json()["data"]["id"] == fremd.id


# --- Seiten -------------------------------------------------------------------------


def test_pages_for_group_admin_and_settings(schulen, db, login):
    root, admin_b = schulen["root_client"], schulen["admin_b_client"]
    seite = admin_b.get("/admin/gruppen")
    assert seite.status_code == 200 and "Meine Gruppe" in seite.text
    assert 'data-hs="group-new"' not in seite.text and 'data-hs="group-iserv"' in seite.text
    assert "Meine Gruppe" in admin_b.get("/dashboard").text
    seite = root.get("/admin/gruppen")
    assert seite.status_code == 200 and 'data-hs="group-new"' in seite.text

    # Die IServ-Karte der Instanz verweist mit Gruppen auf die Gruppen-Seite.
    seite = root.get("/admin/settings")
    assert seite.status_code == 200 and 'data-hs="iserv-moved"' in seite.text
    assert "IServ-Einstellungen speichern" not in seite.text
    # „Kontakt der Administration“ hat seit 0.27.2 eine eigene Karte — auch mit Gruppen.
    assert seite.text.count('data-hs="admin-contact-settings"') == 1
    assert seite.text.count('id="adminContactEmail"') == 1
    assert root.post("/api/v1/admin/groups/disable").status_code == 204
    seite = root.get("/admin/settings")
    assert 'data-hs="iserv-moved"' not in seite.text
    assert seite.text.count('data-hs="admin-contact-settings"') == 1
    assert seite.text.count('id="adminContactEmail"') == 1
    assert "IServ-Einstellungen speichern" in seite.text


# --- Freigabe: Der Admin der Gruppe richtet den IServ selbst ein ---------------------


@pytest.fixture
def outbox(monkeypatch, db):
    from types import SimpleNamespace

    from app.services import mail

    for k, v in (("mail_host", "smtp.example.com"), ("mail_port", 25),
                 ("mail_from", "noreply@example.com"), ("mail_security", "none"),
                 ("mail_configured", True)):
        settings_repo.set_value(db, k, v)
    db.commit()
    box = SimpleNamespace(sent=[])

    class _FakeFastMail:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            box.sent.append(message)

    monkeypatch.setattr(mail, "FastMail", _FakeFastMail)
    return box


def _get(c, gid):
    r = c.get(f"/api/v1/admin/groups/{gid}/iserv")
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_group_admin_needs_the_release(world, db):
    root, admin_b, b = world["root_client"], world["admin_b_client"], world["b"]
    assert _get(admin_b, b)["can_edit_connection"] is False
    r = _put(admin_b, b, iserv_issuer=ISSUER_B)
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    # Die Freigabe selbst setzt nur der Superadmin.
    r = _put(admin_b, b, admin_may_connect=True)
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    assert _put(root, b, admin_may_connect=True).status_code == 200
    data = _get(admin_b, b)
    assert data["admin_may_connect"] is True
    assert data["can_edit_connection"] is True
    assert data["can_edit_listing"] is False
    assert _get(root, b)["can_edit_listing"] is True


def test_released_group_admin_sets_up_and_switches_on(world, db):
    root, admin_b, b = world["root_client"], world["admin_b_client"], world["b"]
    _put(root, b, admin_may_connect=True)
    r = _put(admin_b, b, iserv_issuer=ISSUER_B + "/", iserv_client_id=" htmlshare-b ",
             iserv_client_secret="geheim-b")
    assert r.status_code == 200, r.text
    r = _put(admin_b, b, iserv_enabled=True)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["iserv_enabled"] is True and data["iserv_issuer"] == ISSUER_B
    assert data["iserv_client_id"] == "htmlshare-b" and data["iserv_client_secret_set"] is True
    # Sichtbarkeit auf der Anmeldeseite und die Freigabe bleiben beim Superadmin.
    assert _put(admin_b, b, listed_on_login=True).status_code == 403
    assert _put(admin_b, b, admin_may_connect=False).status_code == 403
    db.expire_all()
    assert db.get(Group, b).listed_on_login is False
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "group.iserv_updated").order_by(AuditLog.id.desc())
    ).scalars().first()
    assert entry.payload["by_group_admin"] is True
    assert "geheim-b" not in str(entry.payload)


def test_release_does_not_reach_other_groups_or_the_default_group(world, db):
    root, admin_a, admin_b = world["root_client"], world["admin_a_client"], world["admin_b_client"]
    a, b = world["a"], world["b"]
    _put(root, b, admin_may_connect=True)
    # Fremde Gruppe bleibt unsichtbar.
    assert _put(admin_b, a, iserv_issuer=ISSUER_C).status_code == 404
    assert _put(admin_a, b, iserv_issuer=ISSUER_C).status_code == 404
    # Standardgruppe: Ihr IServ ist der der Instanz — keine Freigabe möglich.
    r = _put(root, a, admin_may_connect=True)
    assert r.status_code == 409 and _err(r) == "GROUP_IS_DEFAULT"
    assert _put(admin_a, a, iserv_issuer=ISSUER_C).status_code == 403


def test_taking_the_release_back_keeps_the_connection(world, db):
    root, admin_b, b = world["root_client"], world["admin_b_client"], world["b"]
    _put(root, b, admin_may_connect=True)
    assert _put(admin_b, b, iserv_issuer=ISSUER_B, iserv_client_id="x", iserv_client_secret="y",
                iserv_enabled=True).status_code == 200
    assert _put(root, b, admin_may_connect=False).status_code == 200
    data = _get(admin_b, b)
    assert data["iserv_enabled"] is True and data["iserv_issuer"] == ISSUER_B
    assert data["can_edit_connection"] is False
    assert _put(admin_b, b, iserv_enabled=False).status_code == 403
    # Selbstanlage, Rollen und Ansprechperson darf der Admin weiterhin.
    assert _put(admin_b, b, iserv_autocreate=True).status_code == 200


def test_superadmins_get_a_mail_only_for_group_admin_changes(world, db, outbox):
    root, admin_b, b = world["root_client"], world["admin_b_client"], world["b"]
    assert _put(root, b, admin_may_connect=True, iserv_issuer=ISSUER_B,
                iserv_client_id="x", iserv_client_secret="y").status_code == 200
    assert outbox.sent == []  # Superadmin ändert selbst: keine Mail
    assert _put(admin_b, b, iserv_autocreate=True).status_code == 200
    assert outbox.sent == []  # kein Feld der Verbindung
    assert _put(admin_b, b, iserv_issuer=ISSUER_C, iserv_client_secret="neu-geheim",
                iserv_enabled=True).status_code == 200
    assert len(outbox.sent) >= 1
    msg = outbox.sent[0]
    assert "wurde geändert" in msg.subject
    text = str(msg.body) + str(getattr(msg, "alternative_body", ""))
    assert ISSUER_B in text and ISSUER_C in text
    assert "neu-geheim" not in text
    assert "eingeschaltet" in text


def test_new_address_drops_the_links_of_that_group_only(schulen, db, login):
    root, b = schulen["root_client"], schulen["b"]
    in_a = _user(db, "a-link@example.com", "teacher", group_id=schulen["a"])
    in_b = _user(db, "b-link@example.com", "teacher", group_id=b)
    ohne_pw = _user(db, "b-nur-iserv@example.com", "teacher", group_id=b)
    for u, uuid in ((in_a, "ua"), (in_b, "ub"), (ohne_pw, "uc")):
        u.iserv_uuid = uuid
    ohne_pw.password_hash = None
    db.commit()
    data = _get(root, b)
    assert data["linked_accounts"] == 2 and data["linked_without_password"] == 1

    # Andere Felder lösen nichts.
    assert _put(root, b, iserv_client_id="anders").status_code == 200
    db.expire_all()
    assert db.get(User, in_b.id).iserv_uuid == "ub"

    assert _put(root, b, iserv_issuer=ISSUER_C).status_code == 200
    db.expire_all()
    assert db.get(User, in_b.id).iserv_uuid is None
    assert db.get(User, ohne_pw.id).iserv_uuid is None
    assert db.get(User, in_a.id).iserv_uuid == "ua"
    entry = db.execute(
        select(AuditLog).where(AuditLog.action == "group.iserv_updated").order_by(AuditLog.id.desc())
    ).scalars().first()
    assert entry.payload["unlinked_accounts"] == 2


def test_internal_hosts_setting_is_superadmin_only(world, db):
    from app.services import permissions as perms
    from app.services import safe_fetch

    root = world["root_client"]
    assert perms.setting_owner("iserv_internal_hosts") == "system.settings"
    r = root.put("/api/v1/admin/settings", json={"iserv_internal_hosts": "IServ.Intern.Example\n"})
    assert r.status_code == 204, r.text
    safe_fetch.reset()
    assert safe_fetch.internal_hosts() == {"iserv.intern.example"}
    r = root.put("/api/v1/admin/settings", json={"iserv_internal_hosts": "https://x.example/"})
    assert r.status_code == 422
    r = world["admin_b_client"].put("/api/v1/admin/settings", json={"iserv_internal_hosts": "x"})
    assert r.status_code == 403
    root.put("/api/v1/admin/settings", json={"iserv_internal_hosts": ""})
    safe_fetch.reset()


def test_groups_scope_is_a_connection_field_per_group(world, db):
    """Neuer IServ-Client einer Gruppe: iserv:auth:groups:v1 statt iserv:groups."""
    root, admin_b, b = world["root_client"], world["admin_b_client"], world["b"]
    v1 = "iserv:auth:groups:v1"
    data = _get(root, b)
    assert data["iserv_groups_scope"] == "iserv:groups"
    assert data["iserv_scopes"] == oidc.SCOPE_STRING
    # Teil der Verbindung: ohne Freigabe nicht für den Admin der Gruppe.
    r = _put(admin_b, b, iserv_groups_scope=v1)
    assert r.status_code == 403 and _err(r) == "SUPERADMIN_REQUIRED"
    r = _put(root, b, iserv_groups_scope="openid admin")
    assert r.status_code == 422
    r = _put(root, b, iserv_groups_scope=v1)
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["iserv_groups_scope"] == v1 and data["iserv_scopes"] == oidc.scope_string(v1)
    db.expire_all()
    assert db.get(Group, b).iserv_groups_scope == v1
    assert iserv_service.load_config(db, db.get(Group, b)).groups_scope == v1
    # Die Instanz und andere Gruppen bleiben beim alten Scope.
    assert iserv_service.load_config(db).groups_scope == "iserv:groups"
