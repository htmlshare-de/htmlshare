"""Gruppen lassen bestehende Freigaben und ihre Adressen unberührt.

Adressen (``/p/<kürzel>``, ``/f/<kürzel>``) sind oft außerhalb eingebunden.
Der Test hält fest, dass sich an den Freigaben nichts ändert — weder in der
Datenbank noch in der Auslieferung —, wenn Gruppen eingeschaltet, Konten
umgehängt, Rechte der Gruppe gesperrt, Gruppen aus- und wieder eingeschaltet
werden (ADR 0010).
"""
from __future__ import annotations

import io

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import FolderShare, PageShare, User
from app.services import crypto
from app.services import permissions as perms

PW = "gruppen-test-pw-12345"


def _share_rows(db) -> dict:
    """Alle Freigaben mit sämtlichen Spalten, damit jede Änderung auffällt."""
    db.expire_all()
    out = {}
    for model in (PageShare, FolderShare):
        for row in db.execute(select(model)).scalars():
            out[(model.__name__, row.id)] = {
                c.name: getattr(row, c.name) for c in model.__table__.columns
            }
    return out


def _upload(c, title: str) -> dict:
    r = c.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(f"<h1>{title}</h1>".encode()), "text/html")},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code in (200, 201), r.text
    return r.json()["data"]


def test_existing_shares_and_addresses_survive_groups(client, completed_setup, db, pages_client):
    from app.main import app

    teacher = User(
        email="bestand@example.com", first_name="Bestand", last_name="Test",
        password_hash=crypto.hash_password(PW), role="teacher", is_active=True,
    )
    db.add(teacher)
    db.commit()
    db.refresh(teacher)

    with TestClient(app, base_url="http://share.example.org") as tc:
        tc.get("/healthz")
        tc.headers.update({"X-CSRF-Token": tc.cookies.get("csrftoken")})
        r = tc.post("/api/v1/auth/login", json={"email": teacher.email, "password": PW})
        assert r.status_code == 200, r.text

        urls: dict[str, str] = {}
        for c, title, custom in (
            (client, "Admin-Seite", "admin-quiz"),
            (tc, "Lehrkraft-Seite", "mein-quiz"),
        ):
            page = _upload(c, title)
            default = c.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
            urls[f"/p/{default['slug']}"] = title
            r = c.post(
                f"/api/v1/pages/{page['id']}/shares",
                json={"name": "Eigen", "custom_slug": custom, "is_public": True},
            )
            assert r.status_code == 201, r.text
            urls[f"/p/{custom}"] = title
            r = c.post(
                f"/api/v1/pages/{page['id']}/shares",
                json={"name": "Geschützt", "is_public": True, "password": "geheim"},
            )
            assert r.status_code == 201, r.text
            urls[f"/p/{r.json()['data']['slug']}"] = ""
        folder = tc.post("/api/v1/folders", json={"name": "Klasse 9a"}).json()["data"]
        r = tc.post(
            f"/api/v1/folders/{folder['id']}/shares",
            json={"name": "Ordner", "custom_slug": "klasse-9a", "is_public": True},
        )
        assert r.status_code == 201, r.text
        urls["/f/klasse-9a"] = "Klasse 9a"

    def answers() -> dict:
        out = {}
        for url, needle in urls.items():
            r = pages_client.get(url)
            assert needle in r.text, (url, r.status_code)
            out[url] = r.status_code
        return out

    rows, http = _share_rows(db), answers()
    # Geschützte Freigaben antworten mit dem Passwort-Formular (401).
    assert len(rows) == 7, rows
    assert sorted(http.values()) == [200] * 5 + [401] * 2, http

    def unchanged(step: str) -> None:
        assert _share_rows(db) == rows, step
        assert answers() == http, step

    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    unchanged("einschalten")

    b = client.post("/api/v1/admin/groups", json={"name": "Schule B"}).json()["data"]["id"]
    r = client.put(f"/api/v1/admin/users/{teacher.id}", json={"group_id": b})
    assert r.status_code == 200, r.text
    unchanged("umhängen")

    items = client.get(f"/api/v1/admin/groups/{b}/rules").json()["data"]["items"]
    deniable = sorted(i["key"] for i in items)
    assert "feature.shares" in deniable
    r = client.put(
        f"/api/v1/admin/groups/{b}/rules",
        json={"denied": deniable, "default_storage_mb": 1, "max_users": 1},
    )
    assert r.status_code == 200, r.text
    db.expire_all()
    assert "feature.shares" not in perms.effective(db, db.get(User, teacher.id))
    unchanged("Rechte gesperrt")

    assert client.post("/api/v1/admin/groups/disable").status_code == 204
    unchanged("ausschalten")

    assert client.post("/api/v1/admin/groups/enable", json={}).status_code == 201
    unchanged("wieder einschalten")
