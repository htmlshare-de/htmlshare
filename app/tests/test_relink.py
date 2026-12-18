"""Links zwischen Seiten beim Senden/Importieren.

Absenderin ist der Admin-``client`` (Anna Admin), Empfängerin eine per
``make_teacher`` angelegte Lehrkraft. Beide liegen auf derselben Instanz
(``pages.example.org``/``share.example.org``) — die Hosts der Quelle sind
also zugleich die eigenen; unterschieden wird über die Slugs.
"""
from __future__ import annotations

import io
import json
import zipfile

PAGES = "https://pages.example.org"
SHARE = "https://share.example.org"


# --- Helfer -------------------------------------------------------------------

def _page(client, title, body=b"<h1>x</h1>", folder_id=None, public=True):
    data = {"title": title, "is_public": "true" if public else "false"}
    if folder_id is not None:
        data["folder_id"] = str(folder_id)
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(body), "text/html")},
        data=data,
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _folder(client, name):
    r = client.post("/api/v1/folders", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _send_and_accept(client, anne, anne_id, *, page_ids=(), folder_ids=()):
    r = client.post(
        "/api/v1/transfers",
        json={"page_ids": list(page_ids), "folder_ids": list(folder_ids),
              "recipient_ids": [anne_id]},
    )
    assert r.status_code == 201, r.text
    (sent,) = r.json()["data"]
    r = anne.post(f"/api/v1/transfers/{sent['id']}/accept", json={"target_folder_id": None})
    assert r.status_code == 200, r.text
    return r.json()["data"]


def _pages_by_title(c) -> dict[str, dict]:
    return {p["title"]: p for p in c.get("/api/v1/pages").json()["data"]}


def _entry_text(db, page_id) -> str:
    from app.models import Page
    from app.services import storage

    db.expire_all()
    page = db.get(Page, page_id)
    return (storage.active_version_dir(page) / page.entry_file).read_text("utf-8")


def _relink(c, **body):
    return c.post("/api/v1/pages/relink", json=body)


def _chain(client):
    """Kette A→B→C im Ordner „Kette“, dazu X (nicht mitgeschickt)."""
    folder = _folder(client, "Kette")
    c = _page(client, "C", b"<h1>C</h1>", folder_id=folder["id"])
    b = _page(
        client, "B",
        f'<h1>B</h1><a href="{PAGES}/p/{c["primary_share_slug"]}#top">C</a>'.encode(),
        folder_id=folder["id"],
    )
    x = _page(client, "X", b"<h1>X</h1>")
    sb, sc, sx = b["primary_share_slug"], c["primary_share_slug"], x["primary_share_slug"]
    a_body = (
        f'<h1>A</h1>'
        f'<a href="{PAGES}/p/{sb}">B</a>'
        f'<a href="{SHARE}/p/{sb}/sub/x.html?q=1">B2</a>'
        f"<a href='/p/{sc}#anker'>C</a>"
        f'<script>var u = "/p/{sb}";</script>'
        f'<a href="{PAGES}/p/{sx}">X</a>'
        f'<a href="{PAGES}/f/abcdefgh">Ordner</a>'
        f'<a href="https://fremd.de/foo/p/{sb}">fremd</a>'
    ).encode()
    a = _page(client, "A", a_body, folder_id=folder["id"])
    return folder, a, b, c, x


# --- Annehmen → Reparieren -------------------------------------------------------

def test_accept_counts_without_rewriting_then_repair(client, make_teacher, pages_client, db):
    from app.models import AuditLog, PageVersion

    anne, anne_id = make_teacher()
    folder, a, b, c, x = _chain(client)
    summary = _send_and_accept(client, anne, anne_id, folder_ids=[folder["id"]])

    links = summary["links"]
    assert links["repairable"] == 5 and links["external"] == 1
    assert links["private_targets"] == 0 and links["pages_affected"] == 2

    mine = _pages_by_title(anne)
    assert mine["A"]["relink_pending"] == 4 and mine["B"]["relink_pending"] == 1
    assert mine["C"]["relink_pending"] == 0
    assert sorted(links["page_ids"]) == sorted([mine["A"]["id"], mine["B"]["id"]])
    (tree,) = anne.get("/api/v1/folders").json()["data"]
    assert tree["relink_pending"] == 5

    # Import schreibt nichts um: v1 zeigt noch auf die Seiten von Anna.
    a_v1 = _entry_text(db, mine["A"]["id"])
    assert f"{PAGES}/p/{b['primary_share_slug']}" in a_v1

    r = _relink(anne, page_ids=links["page_ids"])
    assert r.status_code == 200, r.text
    res = r.json()["data"]
    assert res["pages_changed"] == 2 and res["links_rewritten"] == 5
    assert res["external"] == 1 and res["private_targets"] == 0
    assert {v["version"] for v in res["versions"]} == {2}

    nb, nc = mine["B"]["primary_share_slug"], mine["C"]["primary_share_slug"]
    a_v2 = _entry_text(db, mine["A"]["id"])
    assert f'href="{PAGES}/p/{nb}"' in a_v2
    assert f'href="{PAGES}/p/{nb}/sub/x.html?q=1"' in a_v2  # Share-Host → eigener pages-Host
    assert f"href='/p/{nc}#anker'" in a_v2  # wurzelrelativ bleibt wurzelrelativ
    assert f'var u = "/p/{nb}";' in a_v2
    assert f"{PAGES}/p/{x['primary_share_slug']}" in a_v2  # nicht mitgeschickt
    assert f"{PAGES}/f/abcdefgh" in a_v2
    assert f"https://fremd.de/foo/p/{b['primary_share_slug']}" in a_v2
    assert f'href="{PAGES}/p/{nc}#top"' in _entry_text(db, mine["B"]["id"])

    # Ziele sind ohne Anmeldung erreichbar.
    assert pages_client.get(f"/p/{nb}").status_code == 200
    assert pages_client.get(f"/p/{nc}").status_code == 200

    rows = db.query(PageVersion).filter(PageVersion.page_id == mine["A"]["id"]).all()
    assert {(v.version, v.source) for v in rows} == {(1, "transfer"), (2, "relink")}
    assert {v.note for v in rows if v.version == 2} == {"Links angepasst: 4"}
    assert db.query(AuditLog).filter(AuditLog.action == "page.relinked").count() == 2

    mine = _pages_by_title(anne)
    assert mine["A"]["relink_pending"] == 0 and mine["B"]["relink_pending"] == 0
    assert anne.get("/api/v1/folders").json()["data"][0]["relink_pending"] == 0

    # Zweiter Lauf: nichts mehr zu tun, keine v3.
    res2 = _relink(anne, folder_id=tree["id"]).json()["data"]
    assert res2["pages_changed"] == 0 and res2["links_rewritten"] == 0
    assert _pages_by_title(anne)["A"]["active_version"] == 2

    # Rollback auf v1 stellt das Original her — und das Angebot kommt wieder.
    r = anne.post(f"/api/v1/pages/{mine['A']['id']}/rollback", json={"version": 1})
    assert r.status_code == 204, r.text
    assert _entry_text(db, mine["A"]["id"]) == a_v1
    assert _pages_by_title(anne)["A"]["relink_pending"] == 4


def test_private_target_is_reported_then_repaired(client, make_teacher, db):
    anne, anne_id = make_teacher()
    folder, a, b, c, x = _chain(client)
    _send_and_accept(client, anne, anne_id, folder_ids=[folder["id"]])
    mine = _pages_by_title(anne)
    share_b = mine["B"]["primary_share_id"]
    r = anne.put(f"/api/v1/page-shares/{share_b}", json={"is_public": False})
    assert r.status_code == 200, r.text
    # B ist jetzt privat: drei Links in A zielen auf B, einer auf C bleibt.
    assert _pages_by_title(anne)["A"]["relink_pending"] == 1

    res = _relink(anne, page_ids=[mine["A"]["id"]]).json()["data"]
    assert res["links_rewritten"] == 1 and res["private_targets"] == 3
    text = _entry_text(db, mine["A"]["id"])
    assert f"{PAGES}/p/{b['primary_share_slug']}" in text

    anne.put(f"/api/v1/page-shares/{share_b}", json={"is_public": True})
    assert _pages_by_title(anne)["A"]["relink_pending"] == 3
    res = _relink(anne, page_ids=[mine["A"]["id"]]).json()["data"]
    assert res["links_rewritten"] == 3 and res["private_targets"] == 0
    assert f"{PAGES}/p/{mine['B']['primary_share_slug']}" in _entry_text(db, mine["A"]["id"])


def test_two_separate_transfers_link_up(client, make_teacher):
    anne, anne_id = make_teacher()
    folder, a, b, c, x = _chain(client)
    first = _send_and_accept(client, anne, anne_id, page_ids=[b["id"]])
    # B allein: der Link auf C hat kein Ziel beim Empfänger.
    assert first["links"]["repairable"] == 0 and first["links"]["external"] == 1

    second = _send_and_accept(client, anne, anne_id, page_ids=[a["id"]])
    # A: drei Links auf B sind jetzt reparierbar; C und X fehlen.
    assert second["links"]["repairable"] == 3
    assert second["links"]["external"] == 2

    third = _send_and_accept(client, anne, anne_id, page_ids=[c["id"]])
    # C kam zuletzt: A (rel. Link) und B werden nachträglich reparierbar;
    # gemeldet werden alle reparierbaren Links dieser Seiten (A: 4, B: 1).
    assert third["links"]["repairable"] == 5
    assert third["links"]["pages_affected"] == 2
    mine = _pages_by_title(anne)
    assert mine["A"]["relink_pending"] == 4 and mine["B"]["relink_pending"] == 1


def test_custom_slug_only_with_p_prefix(client, make_teacher, db):
    anne, anne_id = make_teacher()
    quiz = _page(client, "Quiz")
    r = client.post(f"/api/v1/pages/{quiz['id']}/shares",
                    json={"name": "Eigen", "custom_slug": "quiz"})
    assert r.status_code == 201, r.text
    body = (
        f'<a href="{PAGES}/p/quiz">1</a>'
        '<a href="https://fremd.de/foo/p/quiz">2</a>'
        "<p>quiz und /quiz</p>"
        f'<a href="{PAGES}/p/quizzes">3</a>'
    ).encode()
    a = _page(client, "A", body)
    _send_and_accept(client, anne, anne_id, page_ids=[a["id"], quiz["id"]])
    mine = _pages_by_title(anne)
    assert mine["A"]["relink_pending"] == 1
    _relink(anne, page_ids=[mine["A"]["id"]])
    text = _entry_text(db, mine["A"]["id"])
    assert f'href="{PAGES}/p/{mine["Quiz"]["primary_share_slug"]}"' in text
    assert "https://fremd.de/foo/p/quiz" in text
    assert "<p>quiz und /quiz</p>" in text
    assert f"{PAGES}/p/quizzes" in text


# --- Paket-Import ---------------------------------------------------------------

def _export(client, folder_id) -> bytes:
    r = client.post("/api/v1/exports", json={"folder_ids": [folder_id]})
    assert r.status_code == 200, r.text
    return r.content


def _import(c, blob):
    return c.post(
        "/api/v1/imports/zip",
        files={"file": ("paket.htmlshare.zip", io.BytesIO(blob), "application/zip")},
    )


def _with_manifest(blob: bytes, fn) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(blob)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            if info.filename == "manifest.json":
                m = json.loads(src.read(info))
                fn(m)
                dst.writestr("manifest.json", json.dumps(m))
            else:
                dst.writestr(info, src.read(info))
    return out.getvalue()


def _walk_pages(nodes):
    for n in nodes:
        if n["type"] == "folder":
            yield from _walk_pages(n["children"])
        else:
            yield n


def test_package_import_offers_relink(client, make_teacher):
    anne, _ = make_teacher()
    folder, a, b, c, x = _chain(client)
    r = _import(anne, _export(client, folder["id"]))
    assert r.status_code == 200, r.text
    links = r.json()["data"]["links"]
    assert links["repairable"] == 5 and links["external"] == 1
    res = _relink(anne, page_ids=links["page_ids"]).json()["data"]
    assert res["links_rewritten"] == 5


def test_legacy_package_without_origin_offers_nothing(client, make_teacher):
    anne, _ = make_teacher()
    folder, *_ = _chain(client)

    def strip(m):
        m.pop("source", None)
        for p in _walk_pages(m["items"]):
            p.pop("origin", None)

    r = _import(anne, _with_manifest(_export(client, folder["id"]), strip))
    assert r.status_code == 200, r.text
    assert r.json()["data"]["links"] is None
    assert all(p["relink_pending"] == 0 for p in anne.get("/api/v1/pages").json()["data"])


def test_manipulated_manifest_is_limited(client, make_teacher, db):
    from app.models import Page

    anne, anne_id = make_teacher()
    folder, *_ = _chain(client)

    def evil(m):
        m["source"] = {"pages_host": "bad host", "share_host": "x" * 300, "extra": 1}
        pages = list(_walk_pages(m["items"]))
        pages[0]["origin"] = {"slugs": ["a/b", "ok-1", "x" * 65] + [f"s{i}" for i in range(500)]}
        pages[1]["origin"] = "kaputt"
        pages[2]["origin"] = {"slugs": "auch kaputt"}

    r = _import(anne, _with_manifest(_export(client, folder["id"]), evil))
    assert r.status_code == 200, r.text
    rows = db.query(Page).filter(Page.user_id == anne_id).order_by(Page.id).all()
    with_origin = [p for p in rows if p.origin_slugs is not None]
    assert len(with_origin) == 1
    (p,) = with_origin
    assert p.origin_hosts == []
    assert len(p.origin_slugs) == 50 and p.origin_slugs[0] == "ok-1"
    assert "a/b" not in p.origin_slugs


# --- Export ---------------------------------------------------------------------

def test_export_writes_source_and_origin(client, completed_setup):
    page = _page(client, "Quiz")
    client.post(f"/api/v1/pages/{page['id']}/shares", json={"name": "Eigen", "custom_slug": "mein-quiz"})
    r = client.get(f"/api/v1/pages/{page['id']}/export")
    assert r.status_code == 200, r.text
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        m = json.loads(zf.read("manifest.json"))
    assert m["source"] == {"pages_host": "pages.example.org", "share_host": "share.example.org"}
    (item,) = m["items"]
    slugs = item["origin"]["slugs"]
    # Standard-Freigabe, dann die zweite Freigabe mit Custom-Slug und Zufalls-Slug.
    assert slugs[:2] == [page["primary_share_slug"], "mein-quiz"] and len(slugs) == 3


# --- Was nicht angefasst wird -------------------------------------------------------

def test_uploaded_page_without_origin_is_untouched(client, make_teacher):
    anne, _ = make_teacher()
    b = _page(client, "B")
    # Eigener Upload (so legen auch MCP und Partner-Apps Seiten an): keine Herkunft.
    p = _page(anne, "Eigen", f'<a href="{PAGES}/p/{b["primary_share_slug"]}">B</a>'.encode())
    assert p["relink_pending"] == 0
    res = _relink(anne, page_ids=[p["id"]]).json()["data"]
    assert res["pages_changed"] == 0


def test_scorm_page_is_target_but_not_rewritten(client, make_teacher, db):
    from app.tests.test_scorm import MANIFEST_12, _zip

    r = client.put("/api/v1/admin/settings", json={"scorm_enabled": True})
    assert r.status_code == 204, r.text
    b = _page(client, "B")
    sco = f'<a href="{PAGES}/p/{b["primary_share_slug"]}">B</a>'.encode()
    r = client.post(
        "/api/v1/pages",
        files={"file": ("kurs.zip", io.BytesIO(_zip({"imsmanifest.xml": MANIFEST_12,
                                                      "sco/index.html": sco})), "application/zip")},
        data={"title": "Kurs", "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    kurs = r.json()["data"]
    assert kurs["kind"] == "scorm"
    a = _page(client, "A", f'<a href="{PAGES}/p/{kurs["primary_share_slug"]}">Kurs</a>'.encode())

    anne, anne_id = make_teacher()
    summary = _send_and_accept(client, anne, anne_id, page_ids=[a["id"], b["id"], kurs["id"]])
    assert summary["links"]["repairable"] == 1  # nur A → Kurs
    mine = _pages_by_title(anne)
    assert mine["Kurs"]["relink_pending"] == 0
    res = _relink(anne, page_ids=[mine["Kurs"]["id"], mine["A"]["id"]]).json()["data"]
    assert res["pages_changed"] == 1
    assert _pages_by_title(anne)["Kurs"]["active_version"] == 1
    assert f'{PAGES}/p/{mine["Kurs"]["primary_share_slug"]}' in _entry_text(db, mine["A"]["id"])


# --- Zugriff --------------------------------------------------------------------

def test_relink_rejects_foreign_pages_and_tokens(client, make_teacher):
    anne, _ = make_teacher()
    foreign = _page(client, "Fremd")
    assert _relink(anne, page_ids=[foreign["id"]]).status_code == 404
    assert _relink(anne, page_ids=[999999]).status_code == 404
    assert _relink(anne, page_ids=[1], folder_id=1).status_code == 422
    assert _relink(anne).status_code == 422

    r = client.post("/api/v1/api-tokens",
                    json={"name": "t", "scopes": ["pages:write"], "expires_in_days": 30})
    assert r.status_code == 201, r.text
    token = r.json()["data"]["token"]
    client.cookies.clear()
    r = client.post("/api/v1/pages/relink", json={"page_ids": [foreign["id"]]},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "SESSION_REQUIRED"


def test_deleting_target_drops_pending(client, make_teacher):
    anne, anne_id = make_teacher()
    folder, *_ = _chain(client)
    _send_and_accept(client, anne, anne_id, folder_ids=[folder["id"]])
    mine = _pages_by_title(anne)
    assert anne.delete(f"/api/v1/pages/{mine['B']['id']}").status_code == 204
    # A: drei Links auf B haben kein Ziel mehr, der wurzelrelative auf C bleibt.
    assert _pages_by_title(anne)["A"]["relink_pending"] == 1
    assert anne.post(f"/api/v1/pages/{mine['B']['id']}/restore").status_code == 200
    assert _pages_by_title(anne)["A"]["relink_pending"] == 4
