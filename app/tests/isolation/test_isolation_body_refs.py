"""Isolation, Ebene B: IDs aus A im Anfrage-Inhalt eigener Routen von B.

Lehrkraft B arbeitet an ihren
eigenen Objekten, schiebt aber eine ID aus A in den Inhalt (Ordner, Tag,
Seite einer Sendung oder eines Exports). Erwartet:

- Daten von A unverändert, kein Marker in der Antwort;
- dieselbe Antwort (Status, Fehlercode) wie mit einer ID, die es gar nicht
  gibt — sonst verrät die Antwort, dass das Objekt in A existiert.

Ob abgewiesen (4xx) oder still verworfen (2xx), ist damit zweitrangig;
beides ist dicht, solange es für „fremd“ und „gibt es nicht“ gleich aussieht.
"""
from __future__ import annotations

import pytest

from app.tests.isolation.conftest import diff, html_file, leak_scan, snapshot
from app.tests.isolation.test_isolation_matrix import MISSING_INT, outcome

# Name → (Art der fremden ID, Bauplan (w, id) → (Methode, URL, Inhalt))
CASES = {
    "neue Seite in Ordner A": ("folder", lambda w, x: ("POST", "/api/v1/pages", {
        "files": html_file("Beta"), "data": {"title": "B", "folder_id": str(x)}})),
    "eigene Seite in Ordner A": ("folder", lambda w, x: ("PUT", f"/api/v1/pages/{w.b['page']}", {
        "json": {"folder_id": x}})),
    "Tag von A an eigene Seite": ("tag", lambda w, x: ("PUT", f"/api/v1/pages/{w.b['page']}/tags", {
        "json": {"tag_ids": [x]}})),
    "Unterordner in Ordner A": ("folder", lambda w, x: ("POST", "/api/v1/folders", {
        "json": {"name": "B", "parent_id": x}})),
    "eigenen Ordner unter Ordner A": ("folder", lambda w, x: ("PUT", f"/api/v1/folders/{w.b['folder']}", {
        "json": {"parent_id": x}})),
    "Seite von A mit eigenem Ordner löschen": ("page", lambda w, x: ("DELETE", f"/api/v1/folders/{w.b['folder']}", {
        "json": {"delete_page_ids": [x]}})),
    "Ordner von A mit eigenem Ordner löschen": ("folder", lambda w, x: ("DELETE", f"/api/v1/folders/{w.b['folder']}", {
        "json": {"delete_folder_ids": [x]}})),
    "Link in Link-Ordner A": ("link_folder", lambda w, x: ("POST", "/api/v1/links", {
        "json": {"url": "https://example.org/x", "folder_id": x}})),
    "eigenen Link in Link-Ordner A": ("link_folder", lambda w, x: ("PUT", f"/api/v1/links/{w.b['link']}", {
        "json": {"folder_id": x}})),
    "Links in Link-Ordner A (Liste)": ("link_folder", lambda w, x: ("POST", "/api/v1/links/bulk", {
        "json": {"urls": ["https://example.org/y"], "folder_id": x}})),
    "Link von A verschieben": ("link", lambda w, x: ("POST", "/api/v1/links/move", {
        "json": {"ids": [x], "folder_id": w.b["link_folder"]}})),
    "Link von A umsortieren": ("link", lambda w, x: ("POST", "/api/v1/links/reorder", {
        "json": {"ids": [x, w.b["link"]], "folder_id": None}})),
    "Link-Ordner unter Link-Ordner A": ("link_folder", lambda w, x: ("POST", "/api/v1/link-folders", {
        "json": {"name": "B", "parent_id": x}})),
    "Seite von A versenden": ("page", lambda w, x: ("POST", "/api/v1/transfers", {
        "json": {"page_ids": [x], "folder_ids": [], "recipient_ids": [w.users["teacher_b2"].id]}})),
    "Ordner von A versenden": ("folder", lambda w, x: ("POST", "/api/v1/transfers", {
        "json": {"page_ids": [], "folder_ids": [x], "recipient_ids": [w.users["teacher_b2"].id]}})),
    "Seite von A exportieren": ("page", lambda w, x: ("POST", "/api/v1/exports", {
        "json": {"page_ids": [x], "folder_ids": []}})),
    "Ordner von A exportieren": ("folder", lambda w, x: ("POST", "/api/v1/exports", {
        "json": {"page_ids": [], "folder_ids": [x]}})),
    "Seite von A neu verknüpfen": ("page", lambda w, x: ("POST", "/api/v1/pages/relink", {
        "json": {"page_ids": [x], "folder_id": None}})),
}


# Spalten, über die eine neue Zeile von B an ein Objekt aus A hängen könnte.
POINTS_TO = {
    "folder": [("pages", "folder_id"), ("folders", "parent_id")],
    "link_folder": [("links", "folder_id"), ("link_folders", "parent_id")],
    "tag": [("page_tags", "tag_id")],
    "page": [("page_tags", "page_id"), ("page_versions", "page_id")],
    "link": [],
}


@pytest.mark.parametrize("name", sorted(CASES))
@pytest.mark.parametrize("actor", ["lehrkraft_b", "lehrkraft_b_token"])
def test_ids_of_a_in_the_body_are_refused(name, actor, two_tenants):
    w = two_tenants
    kind, build = CASES[name]
    c = w.attackers[actor]
    before = snapshot()
    method, url, kwargs = build(w, w.a[kind])
    r = c.request(method, url, **kwargs)
    after = snapshot()
    touched_a = [ch for ch in diff(before, after) if not ch.endswith(": neu")]
    assert not leak_scan(r), (r.status_code, "Marker in der Antwort")
    assert not touched_a, f"{r.status_code}: {touched_a}"
    pointing = [
        f"{table}.{column}"
        for table, column in POINTS_TO[kind]
        for key, row in after[table].items()
        if key not in before[table] and row.get(column) == w.a[kind]
    ]
    assert not pointing, f"{r.status_code}: neue Zeile von B zeigt auf A: {pointing}"

    method, url, kwargs = build(w, MISSING_INT)
    missing = c.request(method, url, **kwargs)
    assert outcome(r)[:2] == outcome(missing)[:2], (
        f"Existenz-Orakel: A-ID {outcome(r)[:2]} ≠ fehlende ID {outcome(missing)[:2]}"
    )


def test_foreign_tag_is_rejected_and_tags_stay(two_tenants):
    """Fremde Tag-ID wird abgewiesen (404 TAG_NOT_FOUND) wie eine unbekannte
    oder gelöschte, und die vorhandenen Tags der Seite bleiben stehen.
    Bis 17.12.2026 wurde sie still verworfen (Bericht 6.4)."""
    w = two_tenants
    c = w.sessions["teacher_b1"]
    own = c.post("/api/v1/tags", json={"name": "Beta-Tag"})
    assert own.status_code == 201, own.text
    own_id = own.json()["data"]["id"]
    gone = c.post("/api/v1/tags", json={"name": "Beta-weg"}).json()["data"]["id"]
    assert c.delete(f"/api/v1/tags/{gone}").status_code in (200, 204)
    url = f"/api/v1/pages/{w.b['page']}/tags"
    assert c.put(url, json={"tag_ids": [own_id]}).status_code == 200

    for bad in (w.a["tag"], MISSING_INT, gone):
        r = c.put(url, json={"tag_ids": [own_id, bad]})
        assert (r.status_code, r.json()["error"]["code"]) == (404, "TAG_NOT_FOUND"), (bad, r.text)
        assert not leak_scan(r)
    tags = c.get(f"/api/v1/pages/{w.b['page']}").json()["data"]["tags"]
    assert [t["id"] for t in tags] == [own_id]
