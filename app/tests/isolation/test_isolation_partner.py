"""Isolation, Bereich 10: Partner-Apps.

Eine Partner-App ist instanzweit (der Superadmin
legt sie an); die Zuordnung zu einer Lehrkraft bestätigt der Admin ihrer
Gruppe. Aufbau: eine App, bestätigte Zuordnung für eine Lehrkraft aus A und
eine aus B, eine offene Anfrage für eine zweite Lehrkraft aus A, je eine
über die App angelegte Seite in A und B, eine zweite App.

1. Kein Angreifer bestätigt, lehnt ab oder trennt eine Zuordnung aus A
   (auch nicht die eigene „Meine Verbindungen“-Route); Antwort wie für eine
   fehlende ID, Datenbank unverändert. Die Listen zeigen nichts aus A.
2. Die App schreibt mit der Zuordnung aus B nie in eine Seite aus A (und
   umgekehrt); die zweite App kann die Zuordnungen der ersten nicht nutzen.
3. Schaltet Gruppe B die Partner-Apps ab, gilt das nur für B.
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models import PageVersion, PartnerLink
from app.tests.isolation.conftest import MARK, diff, is_hidden, leak_scan, snapshot
from app.tests.test_partner_apps import _scorm_zip

MISSING_INT = 999_999_999


def _h(key, ref=None) -> dict:
    headers = {"Authorization": f"Bearer {key}"}
    if ref:
        headers["X-Partner-User"] = ref
    return headers


def _outcome(r) -> tuple:
    code = None
    if r.headers.get("content-type", "").startswith("application/json"):
        code = (r.json().get("error") or {}).get("code")
    return r.status_code, code


def _ok(r, *codes):
    assert r.status_code in (codes or (200, 201, 202, 204)), (r.request.url, r.status_code, r.text[:300])
    return r.json()["data"] if r.content and r.headers.get("content-type", "").startswith("application/json") else None


@pytest.fixture
def world(two_tenants, open_client, db):
    w = two_tenants
    root = w.sessions["root"]
    assert root.put("/api/v1/admin/settings", json={"scorm_enabled": True, "partner_apps_enabled": True}).status_code == 204
    app = _ok(root.post("/api/v1/admin/partner-apps", json={"name": "Partner", "expires_in_days": 365}), 201)
    other = _ok(root.post("/api/v1/admin/partner-apps", json={"name": "Zweiter Partner", "expires_in_days": 365}), 201)
    anon = open_client()
    w.a["partner"] = {"key": app["key"], "other_key": other["key"], "anon": anon}

    def propose(user_key):
        ref = _ok(anon.post("/api/v1/partner/links", json={"email": w.users[user_key].email},
                            headers=_h(app["key"])), 202)["ref"]
        return ref, db.execute(select(PartnerLink.id).where(PartnerLink.ref == ref)).scalar_one()

    w.a["ref"], w.a["link"] = propose("teacher_a1")
    w.a["ref_pending"], w.a["link_pending"] = propose("teacher_a2")
    w.b["ref"], w.b["link"] = propose("teacher_b1")
    _ok(w.sessions["admin_a"].post(f"/api/v1/admin/partner-links/{w.a['link']}/confirm"))
    _ok(w.sessions["admin_b"].post(f"/api/v1/admin/partner-links/{w.b['link']}/confirm"))

    def send(ref, title):
        return _ok(anon.post("/api/v1/partner/pages", headers=_h(app["key"], ref), data={"title": title},
                             files={"file": ("kurs.zip", _scorm_zip(), "application/zip")}), 201)["page_id"]

    w.a["partner_page"] = send(w.a["ref"], f"Kurs {MARK}")
    w.b["partner_page"] = send(w.b["ref"], "Kurs Beta")
    return w


ADMIN_ACTIONS = ("confirm", "reject", "disconnect")


def test_a_links_cannot_be_handled_from_b(world):
    w = world
    a_emails = [w.users[k].email for k in ("teacher_a1", "teacher_a2")]
    before = snapshot()
    problems = []
    for name, c in w.attackers.items():
        for link in (w.a["link"], w.a["link_pending"]):
            for action in ADMIN_ACTIONS:
                url = f"/api/v1/admin/partner-links/{link}/{action}"
                r = c.post(url)
                missing = c.post(f"/api/v1/admin/partner-links/{MISSING_INT}/{action}")
                if not is_hidden(r, url):
                    problems.append(f"{name} {url}: {r.status_code} {r.text[:200]}")
                if _outcome(r) != _outcome(missing):
                    problems.append(f"{name} {action}: A {_outcome(r)} ≠ fehlend {_outcome(missing)}")
                problems += [f"{name} {url}: {m}" for m in leak_scan(r, (MARK, *a_emails))]
        url = f"/api/v1/me/partner-links/{w.a['link']}/disconnect"
        r = c.post(url)
        missing = c.post(f"/api/v1/me/partner-links/{MISSING_INT}/disconnect")
        if not is_hidden(r, url) or _outcome(r) != _outcome(missing):
            problems.append(f"{name} {url}: {_outcome(r)} / fehlend {_outcome(missing)}")
        for listing in ("/api/v1/admin/partner-links?status=all", "/api/v1/admin/partner-links?status=pending",
                        "/api/v1/admin/partner-links", "/api/v1/me/partner-links", "/api/v1/admin/partner-apps"):
            r = c.get(listing)
            problems += [f"{name} {listing}: {m}" for m in leak_scan(r, (MARK, *a_emails))]
    assert not problems, problems
    assert not diff(before, snapshot())

    # Gegenprobe: Admin A sieht und bearbeitet die eigenen.
    seen = w.sessions["admin_a"].get("/api/v1/admin/partner-links?status=all").text
    assert w.users["teacher_a2"].email in seen
    assert w.sessions["admin_a"].post(f"/api/v1/admin/partner-links/{w.a['link_pending']}/reject").status_code == 204
    r = w.sessions["teacher_a1"].post(f"/api/v1/me/partner-links/{w.a['link']}/disconnect")
    assert r.status_code in (200, 204), r.text


def test_partner_never_crosses_from_b_to_a(world, db):
    w = world
    p = w.a["partner"]
    anon, key = p["anon"], p["key"]

    def version(ref, page_id, k=key):
        return anon.post(f"/api/v1/partner/pages/{page_id}/versions", headers=_h(k, ref),
                         data={"note": "Partner"},
                         files={"file": ("kurs.zip", _scorm_zip(), "application/zip")})

    def count(page_id):
        db.expire_all()
        return db.execute(select(func.count()).select_from(PageVersion)
                          .where(PageVersion.page_id == page_id)).scalar_one()

    before = snapshot()
    a_versions, b_versions = count(w.a["partner_page"]), count(w.b["partner_page"])
    # Zuordnung aus B auf die Seite aus A und auf jede andere Seite aus A.
    for page_id in (w.a["partner_page"], w.a["page"]):
        r = version(w.b["ref"], page_id)
        missing = version(w.b["ref"], MISSING_INT)
        assert r.status_code == 404 and _outcome(r) == _outcome(missing), r.text
        assert MARK not in r.text
    # Umgekehrt.
    r = version(w.a["ref"], w.b["partner_page"])
    assert r.status_code == 404, r.text
    # Die zweite App kennt die Zuordnungen der ersten nicht.
    for ref in (w.a["ref"], w.b["ref"]):
        r = anon.get("/api/v1/partner/limits", headers=_h(p["other_key"], ref))
        assert r.status_code in (401, 403, 404) and MARK not in r.text, r.text
        r = anon.get(f"/api/v1/partner/links/{ref}", headers=_h(p["other_key"]))
        assert r.status_code == 404, r.text
        r = version(ref, w.a["partner_page"], k=p["other_key"])
        assert r.status_code in (403, 404), r.text
    # Eine offene Anfrage berechtigt zu nichts.
    r = version(w.a["ref_pending"], w.a["partner_page"])
    assert r.status_code == 403, r.text
    changes = [c for c in diff(before, snapshot()) if not c.startswith(("partner_apps ", "partner_links "))]
    assert not changes, changes
    assert (count(w.a["partner_page"]), count(w.b["partner_page"])) == (a_versions, b_versions)

    # Gegenprobe: Mit der eigenen Zuordnung geht es; die Seite gehört B, Admin A sieht sie nicht.
    assert version(w.b["ref"], w.b["partner_page"]).status_code == 201
    assert count(w.b["partner_page"]) == b_versions + 1
    assert w.sessions["admin_a"].get(f"/api/v1/pages/{w.b['partner_page']}").status_code == 404


def test_group_switch_for_partner_apps_stays_in_its_group(world):
    w = world
    p = w.a["partner"]
    r = w.sessions["root"].put(f"/api/v1/admin/groups/{w.groups['b']}/settings",
                               json={"values": {"partner_apps_enabled": False}})
    assert r.status_code == 200, r.text
    rb = p["anon"].get("/api/v1/partner/limits", headers=_h(p["key"], w.b["ref"]))
    ra = p["anon"].get("/api/v1/partner/limits", headers=_h(p["key"], w.a["ref"]))
    assert rb.status_code in (403, 404), rb.text
    assert ra.status_code == 200, ra.text
    # Und Admin B schaltet nicht für A ab.
    r = w.sessions["admin_b"].put(f"/api/v1/admin/groups/{w.groups['a']}/settings",
                                  json={"values": {"partner_apps_enabled": False}})
    assert r.status_code in (403, 404), r.text
    assert p["anon"].get("/api/v1/partner/limits", headers=_h(p["key"], w.a["ref"])).status_code == 200
