"""„Links reparieren“ nach dem Einspielen einer Sicherung.

Herkunft beim
Einspielen aufzeichnen (``source`` bzw. Rückfall ``backup.instance``),
Links zählen wie beim Paket-Import, reparieren nur per Knopf mit neuer
Version (Quelle ``relink``), Ziel ist die neue Freigabe der eigenen Kopie.

Zwei Instanzen werden nachgestellt: Die Sicherung entsteht hier und wird so
umgeschrieben, als käme sie von ``share.alt.example``/``pages.alt.example``.
"""
from __future__ import annotations

import io
import json
import zipfile

from sqlalchemy import select

from app.models import Page, PageVersion
from app.services import backups, storage
from app.tests.test_backups import _enable
from app.tests.test_backups_extras import _blob, _new_page_by_title
from app.tests.test_backups_import import _account, _apply, _manifest, _preview, _rebuild, _uploaded

OLD_SHARE, OLD_PAGES = "share.alt.example", "pages.alt.example"
NEW_PAGES = "pages.example.org"
RELINK = "/api/v1/pages/relink"


def _page(client, title, body: bytes) -> dict:
    r = client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(body), "text/html")},
        data={"title": title, "is_public": "true"},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _slug(client, page_id) -> str:
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]["slug"]


def _links_html(slug: str) -> bytes:
    return (
        f'<a href="https://{OLD_PAGES}/p/{slug}">absolut</a> '
        f'<a href="/p/{slug}">relativ</a>'
    ).encode()


def _from_old_instance(blob: bytes, *, slug_map: dict[str, str] | None = None,
                       drop_origin: bool = False) -> bytes:
    """Sicherung so umschreiben, als stamme sie von der alten Instanz."""
    manifest = _manifest(blob)
    manifest["backup"]["instance"] = {"share_host": OLD_SHARE, "pages_host": OLD_PAGES}
    if drop_origin:
        manifest.pop("source", None)
    else:
        manifest["source"] = {"share_host": OLD_SHARE, "pages_host": OLD_PAGES}
    account = _account(blob)
    slug_map = slug_map or {}
    for share in account["shares"]:
        share["slug"] = slug_map.get(share["slug"], share["slug"])

    def walk(nodes):
        for node in nodes:
            if node["type"] == "folder":
                walk(node["children"])
            elif drop_origin:
                node.pop("origin", None)
            elif "origin" in node:
                node["origin"]["slugs"] = [slug_map.get(s, s) for s in node["origin"]["slugs"]]

    walk(manifest["items"])
    return _rebuild(blob, manifest=manifest, account=account)


def _active_html(db, page_id) -> str:
    db.expire_all()
    page = db.get(Page, page_id)
    return (storage.active_version_dir(page) / "index.html").read_text(encoding="utf-8")


def _setup(client, db, *, target_slug: str | None = None):
    """Seite B und Seite A, die B absolut (alte Instanz) und wurzelrelativ verlinkt."""
    _enable(db)
    b = _page(client, "B-Ziel", b"<h1>B</h1>")
    slug_b = _slug(client, b["id"])
    link_slug = target_slug or slug_b
    _page(client, "A-Quelle", _links_html(link_slug))
    return slug_b, link_slug


# --- Slug belegt: neue Adresse --------------------------------------------------


def test_round_trip_slug_taken_links_point_to_new_slug(client, completed_setup, make_teacher, db):
    slug_b, _ = _setup(client, db)
    blob = _from_old_instance(_blob(client))
    assert _manifest(blob)["source"]["pages_host"] == OLD_PAGES

    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    preview = _preview(teacher, uid).json()["data"]
    assert preview["relink"]["repairable"] == 2  # Slug belegt → beide Links falsch
    r = _apply(teacher, uid, mode="root")
    assert r.status_code == 200, r.text
    result = r.json()["data"]
    assert result["relink"]["repairable"] == 2
    copy_a = _new_page_by_title(db, teacher_id, "A-Quelle")
    copy_b = _new_page_by_title(db, teacher_id, "B-Ziel")
    assert result["relink"]["page_ids"] == [copy_a.id]
    assert copy_a.origin_slugs is not None and OLD_PAGES in copy_a.origin_hosts
    # Nichts still umgeschrieben.
    assert f"https://{OLD_PAGES}/p/{slug_b}" in _active_html(db, copy_a.id)
    new_slug = _slug(teacher, copy_b.id)
    assert new_slug != slug_b

    r = teacher.post(RELINK, json={"page_ids": result["relink"]["page_ids"]})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["links_rewritten"] == 2
    html = _active_html(db, copy_a.id)
    assert f'href="https://{NEW_PAGES}/p/{new_slug}"' in html
    assert f'href="/p/{new_slug}"' in html
    assert slug_b not in html
    db.expire_all()
    newest = db.execute(
        select(PageVersion).where(PageVersion.page_id == copy_a.id)
        .order_by(PageVersion.version.desc())
    ).scalars().first()
    assert newest.source == "relink"

    # Zweiter Lauf ändert nichts.
    r = teacher.post(RELINK, json={"page_ids": [copy_a.id]})
    assert r.json()["data"]["pages_changed"] == 0
    assert _active_html(db, copy_a.id) == html


# --- Slug frei: bleibt, nur der Host stimmt nicht ---------------------------------


def test_round_trip_slug_kept_absolute_link_gets_new_host(client, completed_setup, make_teacher, db):
    slug_b, _ = _setup(client, db, target_slug="freiesZielB42")
    blob = _from_old_instance(_blob(client), slug_map={_slug(client, _page_id(db, "B-Ziel")): "freiesZielB42"})

    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    assert _preview(teacher, uid).json()["data"]["relink"]["repairable"] == 1
    result = _apply(teacher, uid, mode="root").json()["data"]
    copy_a = _new_page_by_title(db, teacher_id, "A-Quelle")
    copy_b = _new_page_by_title(db, teacher_id, "B-Ziel")
    assert _slug(teacher, copy_b.id) == "freiesZielB42"  # Slug war frei und bleibt
    assert result["relink"]["repairable"] == 1  # nur der absolute Link

    r = teacher.post(RELINK, json={"page_ids": [copy_a.id]})
    assert r.json()["data"]["links_rewritten"] == 1
    html = _active_html(db, copy_a.id)
    assert f'href="https://{NEW_PAGES}/p/freiesZielB42"' in html
    assert 'href="/p/freiesZielB42"' in html
    assert OLD_PAGES not in html
    assert teacher.post(RELINK, json={"page_ids": [copy_a.id]}).json()["data"]["pages_changed"] == 0


def _page_id(db, title) -> int:
    db.expire_all()
    return db.execute(select(Page.id).where(Page.title == title)).scalars().first()


# --- Alte Sicherung ohne source/origin --------------------------------------------


def test_old_backup_without_source_falls_back_to_instance(client, completed_setup, make_teacher, db):
    slug_b, _ = _setup(client, db)
    blob = _from_old_instance(_blob(client), drop_origin=True)
    manifest = _manifest(blob)
    assert "source" not in manifest
    assert all("origin" not in n for n in manifest["items"])

    teacher, teacher_id = make_teacher()
    uid = _uploaded(teacher, blob)
    result = _apply(teacher, uid, mode="root").json()["data"]
    assert result["relink"]["repairable"] == 2
    copy_a = _new_page_by_title(db, teacher_id, "A-Quelle")
    assert copy_a.origin_hosts == [OLD_PAGES, OLD_SHARE]
    copy_b = _new_page_by_title(db, teacher_id, "B-Ziel")
    assert slug_b in (copy_b.origin_slugs or [])

    assert teacher.post(RELINK, json={"page_ids": [copy_a.id]}).json()["data"]["links_rewritten"] == 2
    new_slug = _slug(teacher, copy_b.id)
    assert f"https://{NEW_PAGES}/p/{new_slug}" in _active_html(db, copy_a.id)


# --- Export schreibt die Herkunft, Oberfläche ----------------------------------------


def test_backup_manifest_has_source_and_origin(client, completed_setup, db):
    slug_b, _ = _setup(client, db)
    blob = _blob(client)
    manifest = _manifest(blob)
    assert manifest["source"] == {"pages_host": "pages.example.org", "share_host": "share.example.org"}
    origin = {n["title"]: n["origin"]["slugs"] for n in manifest["items"]}
    assert origin["B-Ziel"] == [slug_b]
    # Format bleibt 1 (die Felder kennt schon der Paket-Import).
    assert manifest["backup"]["backup_format_version"] == 1


def test_same_instance_restore_counts_nothing_when_links_still_valid(client, completed_setup, db):
    """Eigenes Konto, Originale leben noch: Links zeigen auf eigene Freigaben."""
    _setup(client, db)
    blob = _blob(client)
    uid = _uploaded(client, blob)
    result = _apply(client, uid).json()["data"]
    assert result["relink"]["repairable"] == 0


def test_profile_result_has_relink_hint(client, completed_setup, db):
    _enable(db)
    html = client.get("/profil").text
    assert 'data-hs="backup-import-relink"' in html
    assert "noch auf die alte Instanz" in html
    assert "Links reparieren …" in html


def test_relink_allowed_with_backup_permission_only(client, completed_setup, make_teacher, db):
    from app.models import User
    from app.services import permissions as perms

    _setup(client, db)
    blob = _from_old_instance(_blob(client))
    teacher, teacher_id = make_teacher()
    user = db.get(User, teacher_id)
    for key in ("feature.transfers", "feature.export_import"):
        perms.set_override(db, target=user, key=key, granted=False, actor_user_id=None)
    db.commit()
    uid = _uploaded(teacher, blob)
    result = _apply(teacher, uid, mode="root").json()["data"]
    r = teacher.post(RELINK, json={"page_ids": result["relink"]["page_ids"]})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["links_rewritten"] == 2
