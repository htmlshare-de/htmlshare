"""Linksammlung (Stufe 1).

Abgedeckt:

- Adressen: nur http/https, ohne Zugangsdaten; fehlendes Schema wird ergänzt
- Eigentum: fremde Links und Ordner antworten mit 404
- Schalter ``links_enabled``, Recht ``feature.links``, Scopes ``links:read``/``links:write``
- Obergrenze je Konto und Budget ``budget_links`` — auch über ``/bulk``
- Ordner: Tiefe, Kreis, Papierkorb und Zurückholen samt Inhalt
- Vorschau-Job: Reihenfolge der Bilder, ``image_mode``, eigener Titel bleibt,
  neue Adresse verwirft erzeugte Bilder, Renderer weg = bleibt offen, Seiten zuerst
- Link auf eine Seite dieser Instanz zeigt deren Vorschaubild — nur solange erlaubt
- Sicherung: hin und zurück, alte Sicherung ohne Linksammlung
- Endgültiges Löschen von Konto und Papierkorb räumt die Bilder weg
- Freigabe-Adressen ``/p/`` und ``/f/`` bleiben unverändert
"""
from __future__ import annotations

import base64
import io
from datetime import datetime, timedelta, timezone

import pytest
from PIL import Image
from sqlalchemy import select

from app.models import FolderShare, Link, LinkFolder, Page, PageShare, User
from app.schemas.folder import MAX_FOLDER_DEPTH
from app.services import link_previews, previews, throttle
from app.services import links as links_service
from app.services import permissions as perms
from app.services import settings as settings_repo
from app.services.previews import PreviewFailed, RendererUnavailable

LINKS = "/api/v1/links"
FOLDERS = "/api/v1/link-folders"


# --- Hilfen -------------------------------------------------------------------

def _png(color=(0, 128, 0), size=(1280, 720)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _add(c, url="https://example.org/seite", **body):
    r = c.post(LINKS, json={"url": url, **body})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _folder(c, name="Mathe", parent_id=None):
    r = c.post(FOLDERS, json={"name": name, "parent_id": parent_id})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _get(c, lid):
    r = c.get(f"{LINKS}/{lid}")
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _code(r) -> str:
    return r.json()["error"]["code"]


def _set(db, **values):
    for key, value in values.items():
        settings_repo.set_value(db, key, value)
    db.commit()
    perms.invalidate_cache()
    throttle.invalidate()


@pytest.fixture(autouse=True)
def _links_on(db):
    """Seit 0.38 ist die Linksammlung in der Vorgabe aus (Migration 0053)."""
    _set(db, links_enabled=True)


def _upload(c, title="Demo"):
    r = c.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(b"<h1>Hi</h1>"), "text/html")},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _result(**over) -> dict:
    out = {
        "status": 200, "final_url": "https://example.org/seite", "title": "Geholter Titel",
        "screenshot": _b64(_png((0, 128, 0))),
        "site_image": _b64(_png((200, 0, 0), (1200, 630))),
        "icon": _b64(_png((0, 0, 200), (32, 32))),
    }
    out.update(over)
    return out


@pytest.fixture
def renderer(monkeypatch):
    """Renderer-Attrappe: ``answers[url]`` oder die Vorgabe; notiert die Aufrufe."""
    state = {"calls": [], "answers": {}, "default": _result()}

    def fake(url):
        state["calls"].append(url)
        answer = state["answers"].get(url, state["default"])
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(link_previews, "fetch", fake)
    return state


def _drain(db) -> int:
    n = 0
    while link_previews.process_next(db):
        n += 1
        assert n < 50
    return n


def _pixel(c, lid) -> tuple[int, int, int]:
    r = c.get(f"{LINKS}/{lid}/image")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "image/webp"
    image = Image.open(io.BytesIO(r.content)).convert("RGB")
    return image.getpixel((image.width // 2, image.height // 2))


def _near(pixel, color) -> bool:
    return all(abs(a - b) <= 12 for a, b in zip(pixel, color))


# --- Adressen -----------------------------------------------------------------

def test_create_and_list(client, completed_setup, db):
    link = _add(client, "HTTPS://Example.org/Pfad?a=1", title="  Mein   Link ", note=" Notiz ")
    assert link["url"] == "https://Example.org/Pfad?a=1"
    assert link["host"] == "example.org"
    assert link["title"] == "Mein Link" and link["display_title"] == "Mein Link"
    assert link["note"] == "Notiz"
    assert link["preview_state"] == "pending" and link["has_image"] is False
    assert link["internal"] is False and link["folder_id"] is None

    bare = _add(client, "beispiel.de/seite")
    assert bare["url"] == "https://beispiel.de/seite"
    assert bare["display_title"] == "beispiel.de"
    assert [bare["position"], link["position"]] == [1, 0]

    rows = client.get(LINKS, params={"root": "true"}).json()["data"]
    assert [r["id"] for r in rows] == [link["id"], bare["id"]]
    usage = client.get(f"{LINKS}/usage").json()["data"]
    assert usage == {"count": 2, "limit": 500}


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "ftp://example.org/x",
        "mailto:a@example.org", "https://user:pw@example.org/", "https://", "http://exa mple.org/",
        "https://example.org:99999/", "https://example.org/" + "a" * 2100,
    ],
)
def test_invalid_urls_rejected(client, completed_setup, url):
    r = client.post(LINKS, json={"url": url})
    assert r.status_code in (400, 422), (url, r.text)
    assert client.get(f"{LINKS}/usage").json()["data"]["count"] == 0


def test_bulk_skips_invalid_and_duplicates(client, completed_setup):
    folder = _folder(client)
    r = client.post(f"{LINKS}/bulk", json={
        "urls": ["https://a.example/", "javascript:alert(1)", " ", "https://a.example/", "b.example"],
        "folder_id": folder["id"],
    })
    assert r.status_code == 201, r.text
    data = r.json()["data"]
    assert [x["url"] for x in data["created"]] == ["https://a.example/", "https://b.example"]
    assert [x["folder_id"] for x in data["created"]] == [folder["id"]] * 2
    assert [x["url"] for x in data["skipped"]] == ["javascript:alert(1)"]
    assert client.post(f"{LINKS}/bulk", json={"urls": ["x.example"] * 21}).status_code == 422


def test_search_and_update(client, completed_setup):
    a = _add(client, "https://a.example/", title="Bruchrechnen")
    b = _add(client, "https://b.example/", note="100%_sicher")
    found = client.get(LINKS, params={"q": "bruch"}).json()["data"]
    assert [x["id"] for x in found] == [a["id"]]
    found = client.get(LINKS, params={"q": "%_"}).json()["data"]
    assert [x["id"] for x in found] == [b["id"]]
    assert [x["id"] for x in client.get(LINKS, params={"q": "b.example"}).json()["data"]] == [b["id"]]

    r = client.put(f"{LINKS}/{a['id']}", json={"title": "", "note": "neu"})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["title"] is None and r.json()["data"]["note"] == "neu"
    r = client.put(f"{LINKS}/{a['id']}", json={"image_mode": "custom"})
    assert r.status_code in (400, 422)  # ohne eigenes Bild nicht wählbar
    assert client.put(f"{LINKS}/{a['id']}", json={"url": "javascript:x"}).status_code in (400, 422)


def test_reorder_and_move(client, completed_setup):
    a, b, c = (_add(client, f"https://{n}.example/") for n in "abc")
    r = client.post(f"{LINKS}/reorder", json={"folder_id": None, "ids": [c["id"], a["id"]]})
    assert r.status_code == 204, r.text
    rows = client.get(LINKS, params={"root": "true"}).json()["data"]
    assert [x["id"] for x in rows] == [c["id"], a["id"], b["id"]]

    folder = _folder(client)
    r = client.post(f"{LINKS}/move", json={"ids": [a["id"], b["id"]], "folder_id": folder["id"]})
    assert r.status_code == 204, r.text
    rows = client.get(LINKS, params={"folder_id": folder["id"]}).json()["data"]
    assert [x["id"] for x in rows] == [a["id"], b["id"]]
    tree = client.get(FOLDERS).json()["data"]
    assert tree[0]["link_count"] == 2
    # Ein Link aus einem anderen Ordner lässt sich hier nicht einsortieren.
    r = client.post(f"{LINKS}/reorder", json={"folder_id": folder["id"], "ids": [c["id"]]})
    assert r.status_code == 404
    assert client.post(f"{LINKS}/move", json={"ids": [999999], "folder_id": None}).status_code == 404


# --- Eigentum, Schalter, Rechte -------------------------------------------------

def test_foreign_ids_are_404(client, make_teacher, renderer, db):
    anne, _ = make_teacher()
    bert, _ = make_teacher("Bert", "Beispiel", "bert@example.com")
    folder = _folder(anne)
    link = _add(anne, folder_id=folder["id"])
    _drain(db)
    lid, fid = link["id"], folder["id"]

    assert bert.get(f"{LINKS}/{lid}").status_code == 404
    assert bert.get(f"{LINKS}/{lid}/image").status_code == 404
    assert bert.put(f"{LINKS}/{lid}", json={"title": "x"}).status_code == 404
    assert bert.delete(f"{LINKS}/{lid}").status_code == 404
    assert bert.post(f"{LINKS}/{lid}/refresh").status_code == 404
    assert bert.post(f"{LINKS}/move", json={"ids": [lid], "folder_id": None}).status_code == 404
    assert bert.get(LINKS, params={"folder_id": fid}).status_code == 404
    assert bert.post(LINKS, json={"url": "https://x.example/", "folder_id": fid}).status_code == 404
    assert bert.post(FOLDERS, json={"name": "x", "parent_id": fid}).status_code == 404
    assert bert.put(f"{FOLDERS}/{fid}", json={"name": "x"}).status_code == 404
    assert bert.delete(f"{FOLDERS}/{fid}").status_code == 404
    assert bert.get(f"{LINKS}/preview-status", params={"ids": str(lid)}).json()["data"] == []
    assert bert.get(LINKS).json()["data"] == [] and bert.get(FOLDERS).json()["data"] == []

    assert anne.get(f"{LINKS}/{lid}/image").status_code == 200
    anne.cookies.delete("session")
    assert anne.get(f"{LINKS}/{lid}").status_code == 401
    assert anne.get(f"{LINKS}/{lid}/image").status_code == 401


def test_switch_off_blocks_everything(client, completed_setup, db):
    link = _add(client)
    _set(db, links_enabled=False)
    for r in (
        client.get(LINKS), client.get(FOLDERS), client.get(f"{LINKS}/{link['id']}"),
        client.post(LINKS, json={"url": "https://x.example/"}),
        client.post(FOLDERS, json={"name": "x"}),
    ):
        assert r.status_code == 403, r.text
        assert _code(r) == "LINKS_DISABLED"
    _set(db, links_enabled=True)
    assert client.get(f"{LINKS}/{link['id']}").status_code == 200  # nichts ging verloren


def test_permission_off_blocks_account(client, make_teacher, db):
    anne, uid = make_teacher()
    _add(anne)
    perms.set_override(
        db, target=db.get(User, uid), key="feature.links", granted=False, actor_user_id=None
    )
    db.commit()
    perms.invalidate_cache()
    assert anne.get(LINKS).status_code == 403
    assert anne.post(LINKS, json={"url": "https://x.example/"}).status_code == 403
    assert "ui.links" not in anne.get("/api/v1/me").json()["data"]["ui_visible"]


def test_token_scopes(client, completed_setup):
    def token(scopes):
        r = client.post(
            "/api/v1/api-tokens", json={"name": "t", "scopes": scopes, "expires_in_days": 30}
        )
        assert r.status_code == 201, r.text
        return {"Authorization": f"Bearer {r.json()['data']['token']}"}

    read, write, other = token(["links:read"]), token(["links:write"]), token(["pages:read"])
    client.cookies.delete("session")
    assert client.get(LINKS, headers=read).status_code == 200
    r = client.post(LINKS, json={"url": "https://x.example/"}, headers=read)
    assert r.status_code == 403 and _code(r) == "SCOPE_DENIED"
    assert client.post(LINKS, json={"url": "https://x.example/"}, headers=write).status_code == 201
    r = client.get(LINKS, headers=other)
    assert r.status_code == 403 and _code(r) == "SCOPE_DENIED"


# --- Obergrenze und Budget ------------------------------------------------------

def test_capacity_per_account(client, completed_setup, db):
    _set(db, links_max_per_account=10)
    r = client.post(f"{LINKS}/bulk", json={"urls": [f"https://x{i}.example/" for i in range(9)]})
    assert r.status_code == 201, r.text
    # Zwei passen nicht mehr: der ganze Aufruf scheitert, nichts wird angelegt.
    r = client.post(f"{LINKS}/bulk", json={"urls": ["https://y1.example/", "https://y2.example/"]})
    assert r.status_code == 409 and _code(r) == "LINK_LIMIT_REACHED"
    assert client.get(f"{LINKS}/usage").json()["data"] == {"count": 9, "limit": 10}

    last = _add(client, "https://z.example/")
    r = client.post(LINKS, json={"url": "https://zu-viel.example/"})
    assert r.status_code == 409 and _code(r) == "LINK_LIMIT_REACHED"
    # Papierkorb zählt nicht mit; Zurückholen prüft die Grenze wieder.
    assert client.delete(f"{LINKS}/{last['id']}").status_code == 204
    _add(client, "https://ersatz.example/")
    r = client.post(f"{LINKS}/{last['id']}/restore")
    assert r.status_code == 409 and _code(r) == "LINK_LIMIT_REACHED"


@pytest.fixture
def small_budget(monkeypatch, db):
    spec = throttle.BUDGETS["budget_links"]
    monkeypatch.setitem(
        throttle.BUDGETS, "budget_links", throttle.Limit(3, spec.window, 1, spec.high, spec.label)
    )
    _set(db, budgets_observe_only=False)
    throttle.reset()
    throttle.enabled = True
    yield
    throttle.enabled = False
    throttle.reset()


def test_budget_counts_single_and_bulk(client, make_teacher, db, small_budget):
    anne, _ = make_teacher()
    first = _add(anne, "https://a.example/")
    r = anne.post(f"{LINKS}/bulk", json={"urls": ["https://b.example/", "https://c.example/"]})
    assert r.status_code == 201, r.text
    for r in (
        anne.post(LINKS, json={"url": "https://d.example/"}),
        anne.post(f"{LINKS}/bulk", json={"urls": ["https://e.example/"]}),
        anne.post(f"{LINKS}/{first['id']}/refresh"),
        anne.put(f"{LINKS}/{first['id']}", json={"url": "https://neu.example/"}),
    ):
        assert r.status_code == 429, r.text
        assert _code(r) == "BUDGET_EXCEEDED"
    assert anne.get(f"{LINKS}/usage").json()["data"]["count"] == 3
    # Titel ändern und löschen kosten kein Budget der Linksammlung.
    assert _get(anne, first["id"])["url"] == "https://a.example/"


# --- Ordner -------------------------------------------------------------------

def test_folder_depth_and_cycle(client, completed_setup):
    chain = [_folder(client, "E0")]
    for i in range(1, MAX_FOLDER_DEPTH):
        chain.append(_folder(client, f"E{i}", chain[-1]["id"]))
    r = client.post(FOLDERS, json={"name": "zu tief", "parent_id": chain[-1]["id"]})
    assert r.status_code == 400 and _code(r) == "FOLDER_DEPTH_EXCEEDED"

    top, second = chain[0]["id"], chain[1]["id"]
    r = client.put(f"{FOLDERS}/{top}", json={"parent_id": top})
    assert r.status_code == 400 and _code(r) == "FOLDER_INVALID_PARENT"
    r = client.put(f"{FOLDERS}/{top}", json={"parent_id": chain[-1]["id"]})
    assert r.status_code == 400 and _code(r) == "FOLDER_CYCLE"
    other = _folder(client, "Anders")
    r = client.put(f"{FOLDERS}/{top}", json={"parent_id": other["id"]})
    assert r.status_code == 400 and _code(r) == "FOLDER_DEPTH_EXCEEDED"
    # Umbenennen lässt den Platz in Ruhe; ``parent_id: null`` holt nach oben.
    r = client.put(f"{FOLDERS}/{second}", json={"name": "Neu"})
    assert r.json()["data"]["parent_id"] == top and r.json()["data"]["name"] == "Neu"
    r = client.put(f"{FOLDERS}/{second}", json={"parent_id": None})
    assert r.json()["data"]["parent_id"] is None
    assert client.post(FOLDERS, json={"name": "   "}).status_code in (400, 422)


def test_folder_trash_and_restore_with_content(client, completed_setup, db):
    top = _folder(client, "Mathe")
    sub = _folder(client, "Brüche", top["id"])
    in_top = _add(client, "https://a.example/", folder_id=top["id"])
    in_sub = _add(client, "https://b.example/", folder_id=sub["id"])
    loose = _add(client, "https://c.example/")
    earlier = _add(client, "https://frueher.example/", folder_id=sub["id"])
    assert client.delete(f"{LINKS}/{earlier['id']}").status_code == 204

    assert client.delete(f"{FOLDERS}/{top['id']}").status_code == 204
    assert client.get(FOLDERS).json()["data"] == []
    assert [x["id"] for x in client.get(LINKS).json()["data"]] == [loose["id"]]
    assert client.get(f"{LINKS}/{in_sub['id']}").json()["data"]["deleted_at"] is not None
    # Papierkorb: nur der oberste Ordner, dazu der vorher einzeln gelöschte Link.
    trash_folders = client.get(FOLDERS, params={"trash": "true"}).json()["data"]
    assert [f["id"] for f in trash_folders] == [top["id"]]
    trash_links = client.get(LINKS, params={"trash": "true"}).json()["data"]
    assert [x["id"] for x in trash_links] == [earlier["id"]]
    assert client.put(f"{LINKS}/{in_top['id']}", json={"title": "x"}).status_code == 404

    # Einzeln zurückgeholt, während der Ordner noch im Papierkorb liegt: oberste Ebene.
    r = client.post(f"{LINKS}/{earlier['id']}/restore")
    assert r.status_code == 200 and r.json()["data"]["folder_id"] is None

    r = client.post(f"{FOLDERS}/{top['id']}/restore")
    assert r.status_code == 200, r.text
    tree = client.get(FOLDERS).json()["data"]
    assert [(f["id"], f["link_count"]) for f in tree] == [(top["id"], 1)]
    assert [(f["id"], f["link_count"]) for f in tree[0]["children"]] == [(sub["id"], 1)]
    assert _get(client, in_sub["id"])["deleted_at"] is None
    assert client.post(f"{FOLDERS}/{top['id']}/restore").status_code == 404


def test_purge_from_trash_removes_files(client, completed_setup, renderer, db):
    folder = _folder(client)
    a = _add(client, "https://a.example/", folder_id=folder["id"])
    b = _add(client, "https://b.example/")
    _drain(db)
    dirs = [
        links_service.link_dir(db.get(Link, x["id"]).uuid) for x in (a, b)
    ]
    assert all(d.is_dir() for d in dirs)

    # Endgültig löschen geht nur aus dem Papierkorb.
    assert client.delete(f"{LINKS}/{b['id']}", params={"permanent": "true"}).status_code == 404
    assert client.delete(f"{FOLDERS}/{folder['id']}", params={"permanent": "true"}).status_code == 404
    client.delete(f"{LINKS}/{b['id']}")
    client.delete(f"{FOLDERS}/{folder['id']}")
    assert client.get(f"{LINKS}/{b['id']}/image").status_code == 200  # im Papierkorb noch sichtbar
    assert client.delete(f"{LINKS}/{b['id']}", params={"permanent": "true"}).status_code == 204
    assert client.delete(f"{FOLDERS}/{folder['id']}", params={"permanent": "true"}).status_code == 204

    db.expire_all()
    assert db.execute(select(Link)).scalars().all() == []
    assert db.execute(select(LinkFolder)).scalars().all() == []
    assert not any(d.exists() for d in dirs)


def test_cleanup_removes_old_trash(client, completed_setup, renderer, db):
    from app.services.cleanup import run_cleanup

    folder = _folder(client)
    _folder(client, "Unter", folder["id"])
    old = _add(client, "https://alt.example/", folder_id=folder["id"])
    single = _add(client, "https://einzeln.example/")
    fresh = _add(client, "https://frisch.example/")
    _drain(db)
    old_dir = links_service.link_dir(db.get(Link, old["id"]).uuid)
    for target in (f"{FOLDERS}/{folder['id']}", f"{LINKS}/{single['id']}", f"{LINKS}/{fresh['id']}"):
        assert client.delete(target).status_code == 204
    stamp = datetime.now(timezone.utc) - timedelta(days=400)
    db.expire_all()
    for row in db.execute(select(LinkFolder)).scalars():
        row.deleted_at = stamp
    for lid in (old["id"], single["id"]):
        db.get(Link, lid).deleted_at = stamp
    db.commit()

    counts = run_cleanup()
    assert counts["links"] == 2 and counts["link_folders"] == 2, counts
    db.expire_all()
    assert [x.id for x in db.execute(select(Link)).scalars()] == [fresh["id"]]
    assert db.execute(select(LinkFolder)).scalars().all() == []
    assert not old_dir.exists()


# --- Vorschau-Job -------------------------------------------------------------

def test_job_stores_images_and_auto_order(client, completed_setup, renderer, db):
    link = _add(client, title="Mein Titel")
    assert _drain(db) == 1
    assert renderer["calls"] == ["https://example.org/seite"]
    data = _get(client, link["id"])
    assert data["preview_state"] == "ready" and data["has_image"] is True
    assert sorted(data["variants"]) == ["icon", "shot", "site"]
    # Der eigene Titel bleibt; der geholte steht daneben.
    assert data["title"] == "Mein Titel" and data["display_title"] == "Mein Titel"
    assert data["fetched_title"] == "Geholter Titel"
    assert _near(_pixel(client, link["id"]), (0, 128, 0))  # auto: Bildschirmfoto zuerst

    status = client.get(f"{LINKS}/preview-status", params={"ids": str(link["id"])}).json()["data"]
    assert status[0]["preview_state"] == "ready" and status[0]["has_image"] is True

    for mode, color in (("site", (200, 0, 0)), ("icon", (0, 0, 200)), ("screenshot", (0, 128, 0))):
        r = client.put(f"{LINKS}/{link['id']}", json={"image_mode": mode})
        assert r.status_code == 200, r.text
        assert _near(_pixel(client, link["id"]), color), mode
    assert renderer["calls"] == ["https://example.org/seite"]  # Umschalten ruft nichts neu ab


def test_job_falls_back_without_screenshot(client, completed_setup, renderer, db):
    renderer["answers"] = {
        "https://nur-bild.example/": _result(screenshot=None, icon=None, title=None),
        "https://nur-icon.example/": _result(screenshot=None, site_image="kein-base64!"),
    }
    site = _add(client, "https://nur-bild.example/")
    icon = _add(client, "https://nur-icon.example/")
    _drain(db)
    assert _get(client, site["id"])["variants"] == ["site"]
    assert _get(client, site["id"])["display_title"] == "nur-bild.example"
    assert _near(_pixel(client, site["id"]), (200, 0, 0))
    assert _get(client, icon["id"])["variants"] == ["icon"]
    assert _near(_pixel(client, icon["id"]), (0, 0, 200))


def test_job_failures(client, completed_setup, renderer, db):
    nothing = _result(status=404, screenshot=None, site_image=None, icon=None, title=None)
    renderer["answers"] = {
        "https://weg.example/": nothing,
        "https://gesperrt.example/": link_previews._Final("Adresse nicht abrufbar."),
        "https://wacklig.example/": PreviewFailed("HTTP 500"),
    }
    gone = _add(client, "https://weg.example/")
    blocked = _add(client, "https://gesperrt.example/")
    shaky = _add(client, "https://wacklig.example/")
    _drain(db)
    for link in (gone, blocked):  # 4xx und gesperrte Ziele: ein Versuch, dann Schluss
        data = _get(client, link["id"])
        assert data["preview_state"] == "failed" and data["has_image"] is False
        assert renderer["calls"].count(data["url"]) == 1
        assert client.get(f"{LINKS}/{link['id']}/image").status_code == 404
    assert _get(client, shaky["id"])["preview_state"] == "failed"
    assert renderer["calls"].count("https://wacklig.example/") == previews.MAX_ATTEMPTS

    # „Neu erzeugen“ reiht wieder ein.
    del renderer["answers"]["https://weg.example/"]
    r = client.post(f"{LINKS}/{gone['id']}/refresh")
    assert r.status_code == 200 and r.json()["data"]["preview_state"] == "pending"
    _drain(db)
    assert _get(client, gone["id"])["preview_state"] == "ready"


def test_renderer_down_keeps_pending(client, completed_setup, renderer, db, monkeypatch):
    link = _add(client)
    renderer["default"] = RendererUnavailable("weg")
    with pytest.raises(RendererUnavailable):
        link_previews.process_next(db)
    row = db.get(Link, link["id"])
    db.refresh(row)
    assert (row.preview_state, row.preview_attempts) == ("pending", 0)

    monkeypatch.setattr(previews, "enabled", lambda: True)
    previews.tick()  # darf nicht werfen
    renderer["default"] = _result()
    previews.tick()
    assert _get(client, link["id"])["preview_state"] == "ready"


def test_pages_come_first(client, completed_setup, renderer, db, monkeypatch):
    order: list[str] = []

    def fake_page(page):
        order.append("seite")
        return _png()

    monkeypatch.setattr(previews, "_render_html", fake_page)
    monkeypatch.setattr(previews, "enabled", lambda: True)
    monkeypatch.setattr(previews, "_TICK_MAX_PAGES", 1)
    _add(client)
    _upload(client)
    previews.tick()
    assert order == ["seite"] and renderer["calls"] == []
    previews.tick()
    assert renderer["calls"] == ["https://example.org/seite"]


def test_url_change_drops_generated_images(client, completed_setup, renderer, db):
    link = _add(client)
    _drain(db)
    r = client.post(
        f"{LINKS}/{link['id']}/image",
        files={"file": ("bild.png", io.BytesIO(_png((250, 250, 0))), "image/png")},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["image_mode"] == "custom"
    assert _near(_pixel(client, link["id"]), (250, 250, 0))

    # Gleiche Adresse: nichts passiert.
    r = client.put(f"{LINKS}/{link['id']}", json={"url": "https://example.org/seite"})
    assert sorted(r.json()["data"]["variants"]) == ["custom", "icon", "shot", "site"]
    assert r.json()["data"]["preview_state"] == "ready"

    r = client.put(f"{LINKS}/{link['id']}", json={"url": "https://anders.example/"})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["host"] == "anders.example" and data["fetched_title"] is None
    assert data["variants"] == ["custom"] and data["preview_state"] == "pending"
    folder = links_service.link_dir(db.get(Link, link["id"]).uuid)
    assert sorted(p.name for p in folder.iterdir()) == ["custom.webp"]

    # Eigenes Bild entfernen: zurück auf „automatisch“.
    r = client.delete(f"{LINKS}/{link['id']}/image")
    assert r.json()["data"]["image_mode"] == "auto" and r.json()["data"]["has_image"] is False
    _drain(db)
    assert renderer["calls"][-1] == "https://anders.example/"


def test_custom_image_validation(client, completed_setup):
    link = _add(client)
    url = f"{LINKS}/{link['id']}/image"
    r = client.post(url, files={"file": ("bild.svg", io.BytesIO(b"<svg/>"), "image/svg+xml")})
    assert r.status_code == 415 and _code(r) == "IMAGE_TYPE_NOT_ALLOWED"
    r = client.post(url, files={"file": ("bild.png", io.BytesIO(b"kein bild"), "image/png")})
    assert r.status_code == 415 and _code(r) == "IMAGE_UNREADABLE"
    big = b"x" * (links_service.CUSTOM_MAX_BYTES + 1)
    r = client.post(url, files={"file": ("bild.png", io.BytesIO(big), "image/png")})
    assert r.status_code == 413 and _code(r) == "IMAGE_TOO_LARGE"
    assert _get(client, link["id"])["variants"] == []


def test_edit_during_fetch_is_not_overwritten(client, completed_setup, db, monkeypatch):
    link = _add(client)

    def fake(url):
        # Während der Renderer arbeitet, ändert die Lehrkraft die Adresse.
        r = client.put(f"{LINKS}/{link['id']}", json={"url": "https://neu.example/"})
        assert r.status_code == 200, r.text
        return _result()

    monkeypatch.setattr(link_previews, "fetch", fake)
    assert link_previews.process_next(db) is True
    data = _get(client, link["id"])
    assert data["url"] == "https://neu.example/"
    assert data["preview_state"] == "pending" and data["variants"] == []


# --- Seiten dieser Instanz ------------------------------------------------------

def test_internal_page_shows_its_preview(client, make_teacher, renderer, db, monkeypatch):
    monkeypatch.setattr(previews, "_render_html", lambda page: _png((90, 30, 150)))
    anne, _ = make_teacher()
    bert, _ = make_teacher("Bert", "Beispiel", "bert@example.com")
    page = _upload(anne, "Annes Quiz")
    share = anne.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
    url = f"https://pages.example.org/p/{share['slug']}"

    own = _add(anne, url)
    foreign = _add(bert, url)
    for data in (own, foreign):
        assert data["internal"] is True and data["preview_state"] == "ready"
        assert data["display_title"] == "Annes Quiz" and data["has_image"] is False
    assert _drain(db) == 0 and renderer["calls"] == []  # der Renderer ruft die eigene Instanz nie ab

    while previews.process_next(db):
        pass
    assert _near(_pixel(anne, own["id"]), (90, 30, 150))
    assert _near(_pixel(bert, foreign["id"]), (90, 30, 150))

    # Freigabe nicht mehr öffentlich: Bert sieht das Bild nicht mehr, Anne schon.
    row = db.get(PageShare, share["id"])
    row.is_public = False
    db.commit()
    assert bert.get(f"{LINKS}/{foreign['id']}/image").status_code == 404
    assert _get(bert, foreign["id"])["has_image"] is False
    assert anne.get(f"{LINKS}/{own['id']}/image").status_code == 200

    # Unbekanntes Kürzel und fremde Hosts sind gewöhnliche Links.
    assert _add(anne, "https://pages.example.org/p/gibt-es-nicht")["internal"] is False
    assert _add(anne, f"https://fremd.example/p/{share['slug']}")["internal"] is False


# --- Sicherung ----------------------------------------------------------------

def test_backup_roundtrip_and_old_backup(client, completed_setup, renderer, db):
    from app.tests.test_backups import _enable
    from app.tests.test_backups_import import (
        _account, _apply, _backup_blob, _preview, _rebuild, _uploaded,
    )

    _enable(db)
    _upload(client, "Seite")  # eine Sicherung braucht mindestens eine Seite
    top = _folder(client, "Mathe")
    sub = _folder(client, "Brüche", top["id"])
    plain = _add(client, "https://a.example/", title="A", note="Notiz", folder_id=sub["id"])
    custom = _add(client, "https://b.example/")
    trashed = _add(client, "https://weg.example/")
    client.delete(f"{LINKS}/{trashed['id']}")
    r = client.post(
        f"{LINKS}/{custom['id']}/image",
        files={"file": ("bild.png", io.BytesIO(_png((250, 250, 0))), "image/png")},
    )
    assert r.status_code == 200, r.text
    _drain(db)

    blob = _backup_blob(client)
    account = _account(blob)
    saved = account["links"]
    assert [f["name"] for f in saved["folders"]] == ["Mathe", "Brüche"]
    assert sorted(i["url"] for i in saved["items"]) == ["https://a.example/", "https://b.example/"]
    by_url = {i["url"]: i for i in saved["items"]}
    assert by_url["https://a.example/"]["folder"] == sub["id"] and "image" not in by_url["https://a.example/"]
    assert by_url["https://b.example/"]["image_mode"] == "custom" and by_url["https://b.example/"]["image"]

    uid = _uploaded(client, blob)
    assert _preview(client, uid).json()["data"]["bookmark_count"] == 2
    r = _apply(client, uid)
    assert r.status_code == 200, r.text
    res = r.json()["data"]
    assert res["bookmarks_created"] == 2 and res["bookmark_folders_created"] == 3

    tree = client.get(FOLDERS).json()["data"]
    wrapper = next(f for f in tree if f["name"].startswith("Wiederhergestellt am"))
    assert wrapper["link_count"] == 1  # der Link der obersten Ebene
    assert [f["name"] for f in wrapper["children"]] == ["Mathe"]
    new_sub = wrapper["children"][0]["children"][0]
    assert new_sub["name"] == "Brüche" and new_sub["id"] != sub["id"]
    (copy,) = client.get(LINKS, params={"folder_id": new_sub["id"]}).json()["data"]
    assert (copy["title"], copy["note"], copy["preview_state"]) == ("A", "Notiz", "pending")
    (copy_custom,) = client.get(LINKS, params={"folder_id": wrapper["id"]}).json()["data"]
    assert copy_custom["image_mode"] == "custom" and copy_custom["variants"] == ["custom"]
    assert _near(_pixel(client, copy_custom["id"]), (250, 250, 0))
    assert _get(client, plain["id"])["folder_id"] == sub["id"]  # Bestand unberührt

    # Sicherung aus der Zeit vor der Linksammlung.
    old = _rebuild(blob, account={k: v for k, v in account.items() if k != "links"})
    uid = _uploaded(client, old)
    assert _preview(client, uid).json()["data"]["bookmark_count"] == 0
    r = _apply(client, uid)
    assert r.status_code == 200, r.text
    assert r.json()["data"]["bookmarks_created"] == 0
    assert client.get(f"{LINKS}/usage").json()["data"]["count"] == 4


def test_backup_import_skips_bad_links(client, completed_setup, db):
    from app.tests.test_backups import _enable
    from app.tests.test_backups_import import _account, _apply, _backup_blob, _rebuild, _uploaded

    _enable(db)
    _upload(client, "Seite")
    blob = _backup_blob(client)
    account = _account(blob)
    account["links"] = {
        "folders": [{"id": 1, "parent": 2, "name": "A"}, {"id": 2, "parent": 1, "name": "B"}],
        "items": [
            {"url": "javascript:alert(1)", "folder": None},
            {"url": "https://gut.example/", "folder": 1, "image_mode": "custom", "image": "AAAA"},
        ],
    }
    uid = _uploaded(client, _rebuild(blob, account=account))
    r = _apply(client, uid)
    assert r.status_code == 200, r.text
    res = r.json()["data"]
    assert (res["bookmarks_created"], res["bookmark_folders_created"]) == (1, 1)
    (wrapper,) = client.get(FOLDERS).json()["data"]
    (link,) = client.get(LINKS).json()["data"]
    # Kaputtes Bild und Ordner-Kreis halten das Einspielen nicht auf.
    assert link["url"] == "https://gut.example/" and link["image_mode"] == "auto"
    assert link["variants"] == [] and link["folder_id"] == wrapper["id"]


# --- Konto endgültig löschen ----------------------------------------------------

def test_user_purge_removes_links_and_files(client, make_teacher, renderer, db):
    anne, uid = make_teacher()
    folder = _folder(anne)
    link = _add(anne, folder_id=folder["id"])
    _add(anne, "https://b.example/")
    _drain(db)
    link_dir = links_service.link_dir(db.get(Link, link["id"]).uuid)
    assert link_dir.is_dir()

    assert client.delete(f"/api/v1/admin/users/{uid}").status_code in (200, 204)
    r = client.get(f"/api/v1/admin/users/{uid}/purge-preview")
    assert r.status_code == 200, r.text
    assert r.json()["data"]["links"] == 2
    r = client.post(f"/api/v1/admin/users/{uid}/purge", json={"confirm": "anne@example.com"})
    assert r.status_code == 200, r.text

    db.expire_all()
    assert db.execute(select(Link)).scalars().all() == []
    assert db.execute(select(LinkFolder)).scalars().all() == []
    assert not link_dir.exists()


# --- Freigabe-Adressen ----------------------------------------------------------

def test_share_addresses_stay_stable(client, pages_client, completed_setup, renderer, db):
    page = _upload(client, "Quiz")
    r = client.post("/api/v1/folders", json={"name": "Klasse 7"})
    folder_id = r.json()["data"]["id"]
    assert client.post(f"/api/v1/folders/{folder_id}/shares", json={"name": "Klasse"}).status_code == 201

    def addresses():
        db.expire_all()
        return (
            sorted(db.execute(select(PageShare.slug)).scalars()),
            sorted(db.execute(select(FolderShare.slug)).scalars()),
        )

    before = addresses()
    page_slug, folder_slug = before[0][0], before[1][0]
    assert pages_client.get(f"/p/{page_slug}", follow_redirects=False).status_code == 200

    # Einmal quer durch die Linksammlung — auch mit einem Link auf die eigene Seite.
    link_folder = _folder(client, "Klasse 7")
    _add(client, f"https://pages.example.org/p/{page_slug}", folder_id=link_folder["id"])
    _add(client, f"https://pages.example.org/f/{folder_slug}")
    other = _add(client, "https://example.org/seite")
    _drain(db)
    client.put(f"{LINKS}/{other['id']}", json={"url": "https://anders.example/"})
    client.delete(f"{FOLDERS}/{link_folder['id']}")
    client.delete(f"{FOLDERS}/{link_folder['id']}", params={"permanent": "true"})
    client.delete(f"{LINKS}/{other['id']}")
    client.delete(f"{LINKS}/{other['id']}", params={"permanent": "true"})

    assert addresses() == before
    assert pages_client.get(f"/p/{page_slug}", follow_redirects=False).status_code == 200
    assert db.get(Page, page["id"]).deleted_at is None


# --- Katalog und Oberfläche -----------------------------------------------------

def test_catalog_and_dashboard(client, completed_setup, db):
    assert perms.is_known("feature.links")
    assert {"links:read", "links:write"} <= set(perms.CATALOG)
    assert "ui.links" in perms.UI_CATALOG
    assert throttle.BUDGETS["budget_links"].default == 60

    html = client.get("/dashboard").text
    assert 'data-hs="links-entry"' in html and "/static/js/links.js" in html
    # Der Eintrag steht unter „Alle Seiten“ und vor dem Papierkorb.
    entry = html.index('data-hs="links-entry"')
    assert html.index("Alle Seiten") < entry < html.index("Papierkorb", entry)

    _set(db, links_enabled=False)
    assert 'data-hs="links-entry"' not in client.get("/dashboard").text
