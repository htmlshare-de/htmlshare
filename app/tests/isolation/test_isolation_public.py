"""Isolation, Bereich 5: Auslieferung privater, abgelaufener und gesperrter Freigaben.

Die Vorschau-Routen (``/preview/p``, ``/preview/f``)
prüft ``test_isolation_matrix``. Hier die Kürzel-Adressen selbst:

1. Private Seiten- und Ordnerfreigabe von A über den Share-Host: Besitzerin
   und Admin A (Inhalte anderer, Sitzung) sehen sie; alle Angreifer bekommen
   dieselbe Antwort wie für ein Kürzel, das es nicht gibt.
2. Abgelaufene und gesperrte Freigabe von A: niemand bekommt Inhalt, auf
   beiden Hosts, auch nicht Admin B.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.models import PageShare
from app.tests.isolation.conftest import MARK, leak_scan


def _outcome(r) -> tuple:
    return r.status_code, r.headers.get("location")


@pytest.fixture
def private(two_tenants):
    w = two_tenants
    a1 = w.sessions["teacher_a1"]
    r = a1.put(f"/api/v1/page-shares/{w.a['share']}", json={"is_public": False})
    assert r.status_code == 200, r.text
    r = a1.put(f"/api/v1/folder-shares/{w.a['folder_share']}", json={"is_public": False})
    assert r.status_code == 200, r.text
    fs = a1.get(f"/api/v1/folders/{w.a['folder']}/shares").json()["data"]
    w.a["folder_slug"] = next(s["slug"] for s in fs if s["id"] == w.a["folder_share"])
    return w


def test_private_shares_only_for_owner_and_own_admin(private):
    w = private
    urls = {
        f"/p/{w.a['slug']}": "/p/gibt-es-nicht-xyz",
        f"/p/{w.a['slug']}/index.html": "/p/gibt-es-nicht-xyz/index.html",
        f"/f/{w.a['folder_slug']}": "/f/gibt-es-nicht-xyz",
    }
    problems = []
    for name, c in w.attackers.items():
        for url, missing in urls.items():
            r = c.get(url, follow_redirects=False)
            m = c.get(missing, follow_redirects=False)
            if r.status_code == 200 or _outcome(r) != _outcome(m):
                problems.append(f"{name} {url}: {_outcome(r)} ≠ fehlend {_outcome(m)}")
            problems += [f"{name} {url}: {x}" for x in leak_scan(r)]
        # Auch der Seiten-Host liefert private Freigaben nicht aus.
    for url in urls:
        r = w.pages_client.get(url, follow_redirects=False)
        if r.status_code == 200:
            problems.append(f"pages-Host {url}: 200")
        problems += [f"pages-Host {url}: {x}" for x in leak_scan(r)]
    assert not problems, problems

    for key in ("teacher_a1", "admin_a"):
        r = w.sessions[key].get(f"/p/{w.a['slug']}")
        assert r.status_code == 200 and MARK in r.text, (key, r.status_code)
        r = w.sessions[key].get(f"/f/{w.a['folder_slug']}")
        assert r.status_code == 200 and MARK in r.text, (key, r.status_code)


@pytest.mark.parametrize("state", ["expired", "blocked"])
def test_expired_or_blocked_share_shows_nothing(two_tenants, db, state):
    w = two_tenants
    if state == "expired":
        row = db.get(PageShare, w.a["share"])
        row.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
        db.commit()
    else:
        r = w.sessions["root"].post(f"/api/v1/admin/shares/page/{w.a['share']}/block", json={"reason": "Test"})
        assert r.status_code == 200, r.text
    problems = []
    clients = {**w.attackers, "pages-Host": w.pages_client}
    for name, c in clients.items():
        for url in (f"/p/{w.a['slug']}", f"/p/{w.a['slug']}/index.html"):
            r = c.get(url)
            if r.status_code == 200 and MARK in r.text:
                problems.append(f"{name} {url}: Inhalt ausgeliefert")
            problems += [f"{name} {url}: {x}" for x in leak_scan(r)]
    assert not problems, problems
