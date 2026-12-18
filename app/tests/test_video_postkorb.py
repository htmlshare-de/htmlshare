"""Videos im Postkorb und im Export, Etappe B.

„Mitsenden?“ (eingebettete, nicht ausgewählte Videos erkennen), sofortiges
Umbiegen der Einbettung auf die eigene Kopie beim Annehmen und Importieren,
Art und Größe in der Vorschau einer Sendung.

Absenderin ist der Admin-``client``, Empfängerin eine per ``make_teacher``
angelegte Lehrkraft auf derselben Instanz.
"""
from __future__ import annotations

import io

from app.models import Page, PageShare, PageVersion
from app.services import storage


def _mp4(size: int = 4096, seed: bytes = b"a") -> bytes:
    head = b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00isomiso2"
    return head + seed * (size - len(head))


def _enable(client):
    r = client.put("/api/v1/admin/settings", json={"video_enabled": True})
    assert r.status_code == 204, r.text


def _video(client, title="Film", public=True, seed=b"a"):
    r = client.post(
        "/api/v1/pages",
        files={"file": ("film.mp4", io.BytesIO(_mp4(seed=seed)), "application/octet-stream")},
        data={"title": title, "is_public": "true" if public else "false"},
    )
    assert r.status_code == 201, r.text
    return client.get(f"/api/v1/pages/{r.json()['data']['id']}").json()["data"]


def _html(client, title, body: bytes, folder_id=None):
    data = {"title": title, "is_public": "true"}
    if folder_id is not None:
        data["folder_id"] = str(folder_id)
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(body), "text/html")},
        data=data,
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _embed(url: str) -> bytes:
    return f'<h1>Lernvideo</h1><video src="{url}" controls></video>'.encode()


def _missing(client, *, page_ids=(), folder_ids=()):
    return client.post(
        "/api/v1/pages/embedded-videos",
        json={"page_ids": list(page_ids), "folder_ids": list(folder_ids)},
    )


def _send(client, recipient_id, *, page_ids=(), folder_ids=()):
    r = client.post(
        "/api/v1/transfers",
        json={"page_ids": list(page_ids), "folder_ids": list(folder_ids),
              "recipient_ids": [recipient_id]},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"][0]["id"]


def _by_title(c) -> dict[str, dict]:
    return {p["title"]: p for p in c.get("/api/v1/pages").json()["data"]}


def _entry_text(db, page_id) -> str:
    db.expire_all()
    return storage.resolve_entry_file(db.get(Page, page_id)).read_text(encoding="utf-8")


def _slugs(db, page_id) -> list[str]:
    db.expire_all()
    return sorted(
        s.custom_slug or s.slug
        for s in db.query(PageShare).filter(PageShare.page_id == page_id).all()
    )


# --- Erkennen, was fehlt ------------------------------------------------------

def test_embedded_video_is_reported_until_selected(client, completed_setup):
    _enable(client)
    film = _video(client, "Bruchrechnen")
    assert film["embed_state"] == "ok" and film["embed_url"]
    page = _html(client, "Arbeitsblatt", _embed(film["embed_url"]))

    r = _missing(client, page_ids=[page["id"]])
    assert r.status_code == 200, r.text
    (hit,) = r.json()["data"]
    assert hit["id"] == film["id"] and hit["title"] == "Bruchrechnen"
    assert hit["size_bytes"] == len(_mp4())

    # Ist das Video selbst in der Auswahl, fehlt nichts.
    assert _missing(client, page_ids=[page["id"], film["id"]]).json()["data"] == []


def test_embedded_video_found_through_folder_and_relative_link(client, completed_setup):
    _enable(client)
    film = _video(client, "Im Ordner gesucht")
    slug = film["embed_url"].rsplit("/p/", 1)[1]
    folder = client.post("/api/v1/folders", json={"name": "Mathe"}).json()["data"]
    _html(client, "Blatt", f'<video src="/p/{slug}"></video>'.encode(), folder_id=folder["id"])

    (hit,) = _missing(client, folder_ids=[folder["id"]]).json()["data"]
    assert hit["id"] == film["id"]


def test_foreign_host_and_plain_pages_are_not_reported(client, completed_setup):
    _enable(client)
    film = _video(client)
    slug = film["embed_url"].rsplit("/p/", 1)[1]
    other = _html(client, "Andere Seite", b"<h1>x</h1>")
    other_slug = client.get(f"/api/v1/pages/{other['id']}/shares").json()["data"][0]["slug"]
    page = _html(
        client, "Blatt",
        f'<video src="https://woanders.example/p/{slug}"></video>'
        f'<a href="/p/{other_slug}">weiter</a>'.encode(),
    )
    assert _missing(client, page_ids=[page["id"]]).json()["data"] == []


def test_embedded_videos_rejects_foreign_pages(client, make_teacher, completed_setup):
    anne, _ = make_teacher()
    foreign = _html(anne, "Annes Seite", b"<h1>x</h1>")
    r = _missing(client, page_ids=[foreign["id"]])
    assert r.status_code == 404


# --- Annehmen: Einbettung zeigt sofort auf die eigene Kopie --------------------

def test_accept_relinks_embedded_video_to_own_copy(client, make_teacher, db):
    _enable(client)
    anne, anne_id = make_teacher()
    film = _video(client, "Film")
    page = _html(client, "Blatt", _embed(film["embed_url"]))
    sender_slugs = {pid: _slugs(db, pid) for pid in (film["id"], page["id"])}

    tid = _send(client, anne_id, page_ids=[page["id"], film["id"]])

    # Vorschau der Sendung nennt Art und Größe.
    nodes = anne.get(f"/api/v1/transfers/{tid}/manifest").json()["data"]
    by_name = {n["name"]: n for n in nodes}
    assert by_name["Film"]["kind"] == "video"
    assert by_name["Film"]["size_bytes"] == len(_mp4())
    assert by_name["Blatt"]["kind"] == "html"

    r = anne.post(f"/api/v1/transfers/{tid}/accept", json={"target_folder_id": None})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["pages_created"] == 2
    assert data["videos_linked"] == 1

    mine = _by_title(anne)
    own_film = anne.get(f"/api/v1/pages/{mine['Film']['id']}").json()["data"]
    assert own_film["kind"] == "video" and own_film["embed_state"] == "ok"
    assert own_film["embed_url"] != film["embed_url"]

    text = _entry_text(db, mine["Blatt"]["id"])
    assert own_film["embed_url"] in text
    assert film["embed_url"] not in text

    versions = (
        db.query(PageVersion)
        .filter(PageVersion.page_id == mine["Blatt"]["id"])
        .order_by(PageVersion.version)
        .all()
    )
    assert [v.version for v in versions] == [1, 2]
    assert versions[-1].source == "relink"

    # Die Seite der Absenderin bleibt, wie sie war — samt ihren Adressen.
    assert film["embed_url"] in _entry_text(db, page["id"])
    assert {pid: _slugs(db, pid) for pid in sender_slugs} == sender_slugs


def test_accept_without_video_leaves_page_untouched(client, make_teacher, db):
    _enable(client)
    anne, anne_id = make_teacher()
    film = _video(client, "Film")
    page = _html(client, "Blatt", _embed(film["embed_url"]))

    tid = _send(client, anne_id, page_ids=[page["id"]])
    r = anne.post(f"/api/v1/transfers/{tid}/accept", json={"target_folder_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["videos_linked"] == 0

    mine = _by_title(anne)
    assert set(mine) == {"Blatt"}
    # Die Kopie lädt das Video weiter aus der Freigabe der Absenderin.
    assert film["embed_url"] in _entry_text(db, mine["Blatt"]["id"])
    count = db.query(PageVersion).filter(PageVersion.page_id == mine["Blatt"]["id"]).count()
    assert count == 1


def test_accept_only_relinks_videos_not_other_links(client, make_teacher, db):
    """Andere Verweise bleiben dem Knopf „Links reparieren“ überlassen."""
    _enable(client)
    anne, anne_id = make_teacher()
    film = _video(client, "Film")
    other = _html(client, "Lösung", b"<h1>L</h1>")
    other_slug = client.get(f"/api/v1/pages/{other['id']}/shares").json()["data"][0]["slug"]
    page = _html(
        client, "Blatt",
        _embed(film["embed_url"]) + f'<a href="/p/{other_slug}">Lösung</a>'.encode(),
    )

    tid = _send(client, anne_id, page_ids=[page["id"], film["id"], other["id"]])
    data = anne.post(f"/api/v1/transfers/{tid}/accept", json={"target_folder_id": None}).json()["data"]
    assert data["videos_linked"] == 1
    assert data["links"]["repairable"] == 1

    mine = _by_title(anne)
    text = _entry_text(db, mine["Blatt"]["id"])
    assert f'/p/{other_slug}"' in text


def test_accept_with_video_respects_quota(client, make_teacher, db):
    from app.models import User

    _enable(client)
    anne, anne_id = make_teacher()
    film = _video(client, "Film")
    page = _html(client, "Blatt", _embed(film["embed_url"]))
    tid = _send(client, anne_id, page_ids=[page["id"], film["id"]])
    db.get(User, anne_id).storage_mb = 0
    db.commit()

    r = anne.post(f"/api/v1/transfers/{tid}/accept", json={})
    assert r.status_code == 413 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"
    assert _by_title(anne) == {}


def test_accept_video_works_with_switch_off(client, make_teacher, db):
    """Ein Video im Paket wird auch angenommen, wenn der Schalter inzwischen aus ist."""
    _enable(client)
    anne, anne_id = make_teacher()
    film = _video(client, "Film")
    tid = _send(client, anne_id, page_ids=[film["id"]])
    assert client.put("/api/v1/admin/settings", json={"video_enabled": False}).status_code == 204

    r = anne.post(f"/api/v1/transfers/{tid}/accept", json={})
    assert r.status_code == 200, r.text
    assert _by_title(anne)["Film"]["kind"] == "video"


# --- Export und Import ---------------------------------------------------------

def test_export_import_relinks_embedded_video(client, make_teacher, db):
    _enable(client)
    anne, _ = make_teacher()
    film = _video(client, "Film")
    page = _html(client, "Blatt", _embed(film["embed_url"]))

    r = client.post("/api/v1/exports", json={"page_ids": [page["id"], film["id"]], "folder_ids": []})
    assert r.status_code == 200, r.text

    r = anne.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(r.content), "application/zip")},
    )
    assert r.status_code in (200, 201), r.text
    data = r.json()["data"]
    assert data["videos_linked"] == 1

    mine = _by_title(anne)
    own_film = anne.get(f"/api/v1/pages/{mine['Film']['id']}").json()["data"]
    text = _entry_text(db, mine["Blatt"]["id"])
    assert own_film["embed_url"] in text and film["embed_url"] not in text
