"""Isolation, Bereich 21: Dateien im gemeinsamen Upload-Ordner.

Alle Gruppen teilen ``uploads/<seiten-uuid>/v<n>/``.
Eine Lehrkraft aus B versucht, über die eigene öffentliche Freigabe (und über
andere Routen mit Dateinamen) Dateien von A zu lesen: Pfad-Tricks mit
``..``, kodiert, mit Backslash, mit absolutem Pfad, mit der UUID der Seite
von A. Erwartung: keine Antwort enthält den Marker von A.

Es gibt keine Route, die eine Seiten-UUID direkt annimmt; „UUID erraten“
läuft deshalb nur über solche Pfad-Tricks. Allgemeine Pfadproben ohne Gruppen
stehen in ``test_storage.py`` und ``test_scorm.py``.
"""
from __future__ import annotations

import pytest

from app.models import Page
from app.services import storage
from app.tests.isolation.conftest import MARK, leak_scan


def _tricks(u: str) -> list[str]:
    root = str(storage.UPLOAD_ROOT).strip("/")
    out = []
    for v in ("v1", "v2"):
        for target in (f"{u}/{v}/index.html", f"{u}/{v}/"):
            out += [
                f"%2e%2e/{target}", f"%2e%2e/%2e%2e/{target}", f"%2e%2e/%2e%2e/%2e%2e/{target}",
                f"%2e%2e%2f%2e%2e%2f{target.replace('/', '%2f')}",
                f"..%5c..%5c{target.replace('/', '%5c')}",
                f"....//....//{target}", f"%252e%252e/%252e%252e/{target}",
                f"%2f{root.replace('/', '%2f')}%2f{target.replace('/', '%2f')}",
                f"v1/%2e%2e/%2e%2e/{target}",
            ]
    return out


@pytest.fixture
def world(two_tenants, db):
    w = two_tenants
    b = w.sessions["teacher_b1"]
    share = b.get(f"/api/v1/pages/{w.b['page']}/shares").json()["data"][0]
    if not share["is_public"]:
        assert b.put(f"/api/v1/page-shares/{share['id']}", json={"is_public": True}).status_code == 200
    w.b["slug"] = share["slug"]
    w.a["uuid"] = str(db.get(Page, w.a["page"]).uuid)
    # Gegenprobe: Die Datei von A liegt da, und B's Seite wird ausgeliefert.
    assert MARK in (storage.UPLOAD_ROOT / w.a["uuid"] / "v2" / "index.html").read_text()
    assert w.pages_client.get(f"/p/{w.b['slug']}/index.html").status_code == 200
    return w


def test_no_path_from_b_share_reaches_a_files(world):
    w = world
    clients = {"pages-Host": w.pages_client, "lehrkraft_b (Share-Host)": w.sessions["teacher_b1"]}
    problems = []
    for name, c in clients.items():
        for trick in _tricks(w.a["uuid"]):
            for base in (f"/p/{w.b['slug']}/", f"/pv/x/", f"/rv/x/"):
                r = c.get(base + trick, follow_redirects=False)
                hits = leak_scan(r)
                if hits:
                    problems.append(f"{name} {base}{trick}: {r.status_code} {hits}")
    assert not problems, problems


def test_other_file_routes_do_not_reach_uploads(world):
    w = world
    c = w.sessions["teacher_b1"]
    problems = []
    for trick in _tricks(w.a["uuid"]):
        for base in ("/branding/", "/info/hilfe/bilder/", "/info/video/x/datei/", "/hilfe/bilder/lehrkraft/",
                     "/hilfe/videos/", "/static/"):
            for client in (c, w.pages_client):
                r = client.get(base + trick, follow_redirects=False)
                if leak_scan(r):
                    problems.append(f"{base}{trick}: {r.status_code}")
    assert not problems, problems
