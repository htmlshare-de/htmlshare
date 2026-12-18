"""Folder-Move via ``PUT /api/v1/folders/{fid}`` mit ``parent_id``.

Deckt die Backend-Pfade für das neue Sidebar-DnD / Bulk-Move / Properties-Picker
ab: erfolgreiche Verschiebung auf Root und auf Geschwister, sowie die drei
Ablehnungs-Pfade (Self-Parent, Zyklus, Tiefen-Cap).
"""
from __future__ import annotations


def _create_folder(client, name, parent_id=None):
    body = {"name": name}
    if parent_id is not None:
        body["parent_id"] = parent_id
    r = client.post("/api/v1/folders", json=body)
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _get_folder(client, fid):
    # Es gibt keinen GET-by-id-Endpoint; die Liste reicht.
    rows = client.get("/api/v1/folders").json()["data"]

    def find(nodes):
        for n in nodes:
            if n["id"] == fid:
                return n
            hit = find(n.get("children") or [])
            if hit:
                return hit
        return None

    return find(rows)


# --- Erfolgs-Pfade ----------------------------------------------------------


def test_move_subfolder_to_root(client, completed_setup):
    """Ein Unterordner kann via ``parent_id=null`` zur Root verschoben werden."""
    root = _create_folder(client, "Mathe")
    sub = _create_folder(client, "Klasse 8", parent_id=root["id"])

    r = client.put(f"/api/v1/folders/{sub['id']}", json={"parent_id": None})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["parent_id"] is None

    # Verifizieren über Listen-Endpoint: Sub steht jetzt als Root-Knoten.
    listing = client.get("/api/v1/folders").json()["data"]
    root_ids = {n["id"] for n in listing}
    assert sub["id"] in root_ids
    # Der alte Eltern-Ordner hat das Kind verloren.
    parent_node = next(n for n in listing if n["id"] == root["id"])
    assert all(c["id"] != sub["id"] for c in parent_node.get("children") or [])


def test_move_to_sibling_folder(client, completed_setup):
    """Ein Ordner wird zu einem Geschwister-Ordner als Kind verschoben."""
    a = _create_folder(client, "A")
    b = _create_folder(client, "B")

    r = client.put(f"/api/v1/folders/{a['id']}", json={"parent_id": b["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["parent_id"] == b["id"]

    node = _get_folder(client, a["id"])
    assert node is not None
    # `a` ist jetzt unterhalb von `b`, also nicht mehr Top-Level.
    top_ids = {n["id"] for n in client.get("/api/v1/folders").json()["data"]}
    assert a["id"] not in top_ids


def test_move_preserves_subtree(client, completed_setup):
    """Verschiebt man einen Ordner, ziehen seine Kinder als Subtree mit."""
    root = _create_folder(client, "Root")
    mid = _create_folder(client, "Mid", parent_id=root["id"])
    leaf = _create_folder(client, "Leaf", parent_id=mid["id"])
    target = _create_folder(client, "Target")

    r = client.put(f"/api/v1/folders/{mid['id']}", json={"parent_id": target["id"]})
    assert r.status_code == 200

    leaf_node = _get_folder(client, leaf["id"])
    assert leaf_node is not None
    # Leaf hängt immer noch unter mid.
    target_node = _get_folder(client, target["id"])
    assert target_node is not None
    mid_in_target = next(
        (c for c in (target_node.get("children") or []) if c["id"] == mid["id"]),
        None,
    )
    assert mid_in_target is not None
    assert any(c["id"] == leaf["id"] for c in mid_in_target.get("children") or [])


# --- Ablehnungs-Pfade -------------------------------------------------------


def test_move_to_self_rejected(client, completed_setup):
    """``parent_id == self`` liefert 400 ``FOLDER_INVALID_PARENT``."""
    f = _create_folder(client, "Self")
    r = client.put(f"/api/v1/folders/{f['id']}", json={"parent_id": f["id"]})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "FOLDER_INVALID_PARENT"


def test_move_into_own_descendant_rejected(client, completed_setup):
    """Verschieben in den eigenen Subtree liefert 400 ``FOLDER_CYCLE``."""
    root = _create_folder(client, "Root")
    sub = _create_folder(client, "Sub", parent_id=root["id"])

    r = client.put(f"/api/v1/folders/{root['id']}", json={"parent_id": sub["id"]})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "FOLDER_CYCLE"


def test_move_exceeding_depth_cap_rejected(client, completed_setup):
    """Move, der ``MAX_FOLDER_DEPTH`` überschreiten würde, liefert 400.

    Wir bauen eine 16-stufige Kette (Indices 0..15, valide), dazu einen
    zweiten Root-Ordner. Verschiebt man den zweiten Root unter das Blatt
    der Kette, wäre die neue Tiefe 16 — Grenzwert überschritten.
    """
    from app.schemas.folder import MAX_FOLDER_DEPTH

    # Tiefste valide Kette aufbauen (Tiefen 0 .. MAX_FOLDER_DEPTH-1).
    chain = [_create_folder(client, "C0")]
    for i in range(1, MAX_FOLDER_DEPTH):
        chain.append(_create_folder(client, f"C{i}", parent_id=chain[-1]["id"]))
    deepest = chain[-1]

    sibling = _create_folder(client, "Sibling")
    r = client.put(
        f"/api/v1/folders/{sibling['id']}", json={"parent_id": deepest["id"]}
    )
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "FOLDER_DEPTH_EXCEEDED"


# --- Audit ------------------------------------------------------------------


def test_move_writes_audit_entry(client, completed_setup, db):
    """Erfolgreicher Move schreibt ``folder.update`` mit ``parent_id``-Änderung."""
    from app.models import AuditLog

    root = _create_folder(client, "Root")
    sub = _create_folder(client, "Sub", parent_id=root["id"])

    r = client.put(f"/api/v1/folders/{sub['id']}", json={"parent_id": None})
    assert r.status_code == 200

    rows = (
        db.query(AuditLog)
        .filter(AuditLog.action == "folder.update", AuditLog.target_id == sub["id"])
        .all()
    )
    assert len(rows) == 1
    changes = (rows[0].payload or {}).get("changes") or {}
    assert "parent_id" in changes
    assert changes["parent_id"] is None
