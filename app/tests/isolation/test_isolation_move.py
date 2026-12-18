"""Isolation, Bereiche 18 und 19: Konto umhängen, laufende Sitzungen.

Die Lehrkraft A1 (Besitzerin aller Daten
von A) wechselt durch den Superadmin nach B.

Bereich 18 — danach:

- Admin A (mit „Inhalte anderer“) sieht weder Konto noch Inhalte, Freigaben
  oder Statistik von A1; in seinen Listen steht kein Marker mehr außer in
  dem, was A behält (Kollegin A2, Audit-Einträge aus der Zeit in A).
- Admin B sieht A1 jetzt, aber nicht die alten Audit-Einträge aus A
  (die tragen die Gruppe A); Admin A behält sie.
- Freigabe-Adressen von A1 bleiben gleich und liefern dieselbe Seite
  (Feedback: Adressen bleiben stabil).
- Das API-Token von A1 wirkt weiter nur für A1.

Bereich 19 — laufende Sitzungen werden bei jeder Anfrage neu bewertet:

- Die Sitzung von A1 gilt sofort mit Gruppe B (Kollegen-Verzeichnis).
- Wird Admin A zur Lehrkraft, verliert die offene Sitzung sofort die
  Admin-Routen; wird Admin A nach B umgehängt, sieht er sofort nur B.
- Sperre der Gruppe A trifft A1 nicht mehr, Sperre von B trifft A1.
"""
from __future__ import annotations

import pytest

from app.tests.isolation.conftest import MARK, html_file, leak_scan


def _move(w, key: str, group: str):
    r = w.sessions["root"].put(f"/api/v1/admin/users/{w.users[key].id}", json={"group_id": w.groups[group]})
    assert r.status_code == 200, r.text


@pytest.fixture
def moved(two_tenants):
    w = two_tenants
    w.a["public_before"] = w.pages_client.get(f"/p/{w.a['slug']}")
    assert w.a["public_before"].status_code == 200
    _move(w, "teacher_a1", "b")
    return w


def test_admin_a_loses_the_moved_account(moved):
    w = moved
    admin_a = w.sessions["admin_a"]
    uid = w.users["teacher_a1"].id
    for url in (f"/api/v1/pages/{w.a['page']}",
                f"/api/v1/pages/{w.a['page']}/shares", f"/api/v1/pages/{w.a['page']}/stats",
                f"/api/v1/page-shares/{w.a['share']}/stats", f"/preview/p/{w.a['page']}"):
        r = admin_a.get(url, follow_redirects=False)
        assert r.status_code in (302, 303, 403, 404), (url, r.status_code, r.text[:200])
        assert not leak_scan(r), url
    users = admin_a.get("/api/v1/admin/users?limit=500").json()["data"]
    assert uid not in {u["id"] for u in users}
    for url in ("/api/v1/admin/users?limit=500", "/api/v1/admin/pages", "/admin/users", "/admin/audit"):
        r = admin_a.get(url)
        # Seitentitel und Ordner von A1 tragen den Marker; sie sind weg.
        assert f"Seite {MARK}" not in r.text, url


def test_admin_b_sees_the_account_but_not_its_history_in_a(moved):
    w = moved
    uid = w.users["teacher_a1"].id
    admin_b, admin_a = w.sessions["admin_b"], w.sessions["admin_a"]
    assert uid in {u["id"] for u in admin_b.get("/api/v1/admin/users?limit=500").json()["data"]}
    # Inhalte anderer: jetzt in derselben Gruppe.
    assert admin_b.get(f"/api/v1/pages/{w.a['page']}").status_code == 200

    def audit_of(c):
        r = c.get("/api/v1/admin/audit-log?limit=500")
        assert r.status_code == 200, r.text
        return [e for e in r.json()["data"] if e.get("actor_user_id") == uid]

    old_in_a = [e for e in audit_of(admin_a) if e.get("action") != "user.group_changed"]
    assert old_in_a, "Admin A sieht die alten Einträge von A1 nicht mehr"
    seen_by_b = {e["id"] for e in audit_of(admin_b)}
    assert not seen_by_b & {e["id"] for e in old_in_a}, "Admin B sieht Audit-Einträge aus der Zeit in A"


def test_addresses_and_token_stay_with_the_person(moved):
    w = moved
    again = w.pages_client.get(f"/p/{w.a['slug']}")
    assert again.status_code == 200 and again.text == w.a["public_before"].text
    # Das Token von A1 gehört weiter A1; es sieht die eigenen Seiten, sonst nichts.
    tokens = w.sessions["teacher_a1"].get("/api/v1/api-tokens").json()["data"]
    assert any(t["id"] == w.a["api_token"] for t in tokens)
    for name in ("admin_b", "teacher_b1", "admin_a"):
        r = w.sessions[name].get("/api/v1/api-tokens")
        assert all(t["id"] != w.a["api_token"] for t in r.json()["data"]), name


def test_open_session_follows_the_move(moved):
    w = moved
    a1 = w.sessions["teacher_a1"]
    me = a1.get("/api/v1/me").json()["data"]
    assert me["group_id"] == w.groups["b"]
    # Postkorb: jetzt Kolleginnen aus B, nicht mehr aus A.
    r = a1.get("/api/v1/users/directory")
    assert r.status_code == 200, r.text
    ids = {x["id"] for x in r.json()["data"]}
    assert w.users["teacher_b1"].id in ids and w.users["teacher_a2"].id not in ids
    r = w.sessions["teacher_a2"].get("/api/v1/users/directory")
    assert w.users["teacher_a1"].id not in {x["id"] for x in r.json()["data"]}


def test_open_admin_session_loses_rights_at_once(two_tenants):
    w = two_tenants
    admin_a = w.sessions["admin_a"]
    assert admin_a.get("/api/v1/admin/users").status_code == 200
    r = w.sessions["root"].put(f"/api/v1/admin/users/{w.users['admin_a'].id}", json={"role": "teacher"})
    assert r.status_code == 200, r.text
    assert admin_a.get("/api/v1/admin/users").status_code == 403
    assert admin_a.get(f"/api/v1/pages/{w.a['page']}").status_code == 404   # kein „Inhalte anderer“ mehr


def test_open_admin_session_follows_the_move(two_tenants):
    w = two_tenants
    admin_a = w.sessions["admin_a"]
    _move(w, "admin_a", "b")
    r = admin_a.get("/api/v1/admin/users?limit=500")
    ids = {u["id"] for u in r.json()["data"]}
    assert w.users["teacher_b1"].id in ids
    assert not ids & {w.users["teacher_a1"].id, w.users["teacher_a2"].id}
    assert admin_a.get(f"/api/v1/pages/{w.a['page']}").status_code == 404
    assert not leak_scan(admin_a.get("/api/v1/admin/audit-log?limit=500"), (f"Seite {MARK}",))


def test_group_lock_follows_the_move(moved):
    """Sperre „nur lesen“ hält Schreibzugriffe an; sie gilt nach der aktuellen Gruppe."""
    w = moved
    a1, a2 = w.sessions["teacher_a1"], w.sessions["teacher_a2"]
    root = w.sessions["root"]

    def write(c):
        return c.post("/api/v1/folders", json={"name": "Neu"}).status_code

    assert root.post(f"/api/v1/admin/groups/{w.groups['a']}/lock", json={"mode": "readonly"}).status_code in (200, 204)
    assert write(a1) == 201
    assert write(a2) >= 400
    assert root.delete(f"/api/v1/admin/groups/{w.groups['a']}/lock").status_code in (200, 204)
    assert root.post(f"/api/v1/admin/groups/{w.groups['b']}/lock", json={"mode": "readonly"}).status_code in (200, 204)
    assert write(a1) >= 400
    assert write(a2) == 201
    # Offline: die Adressen von A1 folgen ebenfalls der Gruppe B.
    assert root.post(f"/api/v1/admin/groups/{w.groups['b']}/lock", json={"mode": "offline"}).status_code in (200, 204)
    assert MARK not in w.pages_client.get(f"/p/{w.a['slug']}").text


def test_pending_transfer_after_move_stays_a_snapshot(moved):
    """Offene Sendung von A1 an A2, danach wechselt A1 nach B.

    A2 kann sie noch annehmen (Absenden geschah in derselben Gruppe); sie
    enthält den Stand beim Absenden. Was A1 danach in B ändert, fließt nicht
    nach, und B sieht die angenommene Kopie nicht.
    """
    w = moved
    a1, a2 = w.sessions["teacher_a1"], w.sessions["teacher_a2"]
    tid = w.a["transfer"]
    later = "NACH-DEM-WECHSEL"
    r = a1.post(f"/api/v1/pages/{w.a['page']}/upload", files=html_file(later))
    assert r.status_code in (200, 201), r.text

    r = a2.post(f"/api/v1/transfers/{tid}/accept", json={})
    assert r.status_code == 200, r.text
    summary = r.json()["data"]
    assert summary["pages_created"] == 1
    (copy_id,) = summary["root_page_ids"]
    hop = a2.get(f"/preview/p/{copy_id}", follow_redirects=False)
    body = a2.get(hop.headers["location"]).text
    assert MARK in body and later not in body

    for key in ("admin_b", "teacher_b1"):
        c = w.sessions[key]
        assert c.get(f"/api/v1/pages/{copy_id}").status_code == 404, key
        assert not leak_scan(c.get("/api/v1/transfers/inbox")), key
