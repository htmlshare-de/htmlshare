"""Versand an Kolleg:innen (Postkorb): senden, annehmen, ablehnen, zurückziehen.

Absender ist der Admin-``client`` (Anna Admin), Empfängerinnen werden per
``make_teacher`` angelegt und haben eine eigene Sitzung.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone


def _page(client, title="Quiz", body=b"<h1>Quiz</h1>", folder_id=None):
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


def _send(client, recipient_ids, *, page_ids=(), folder_ids=(), note=None):
    return client.post(
        "/api/v1/transfers",
        json={
            "page_ids": list(page_ids),
            "folder_ids": list(folder_ids),
            "recipient_ids": list(recipient_ids),
            "note": note,
        },
    )


# --- Empfängerliste ---------------------------------------------------------

def test_directory_lists_names_without_email_or_self(client, make_teacher):
    make_teacher("Anne", "Beispiel", "anne@example.com")
    make_teacher("Bert", "Muster", "bert@example.com")
    r = client.get("/api/v1/users/directory")
    assert r.status_code == 200, r.text
    people = r.json()["data"]
    assert [p["display_name"] for p in people] == ["Anne Beispiel", "Bert Muster"]
    assert all(set(p) == {"id", "display_name"} for p in people)

    r = client.get("/api/v1/users/directory", params={"q": "mus"})
    assert [p["display_name"] for p in r.json()["data"]] == ["Bert Muster"]


# --- Senden → Annehmen ------------------------------------------------------

def test_send_and_accept_creates_independent_copy(client, make_teacher, db):
    from app.models import Page, PageVersion

    anne, anne_id = make_teacher()
    folder = client.post("/api/v1/folders", json={"name": "Mathe"}).json()["data"]
    original = _page(client, "Brüche", folder_id=folder["id"])

    r = _send(client, [anne_id], folder_ids=[folder["id"]], note="Für eure 7er")
    assert r.status_code == 201, r.text
    (sent,) = r.json()["data"]
    assert sent["status"] == "pending"
    assert (sent["title"], sent["page_count"], sent["folder_count"]) == ("Mathe", 1, 1)
    assert sent["recipient"]["display_name"] == "Anne Beispiel"

    # Anne sieht die Sendung samt Zähler und Struktur.
    assert anne.get("/api/v1/transfers/inbox/count").json()["data"]["pending"] == 1
    (item,) = anne.get("/api/v1/transfers/inbox").json()["data"]
    assert item["note"] == "Für eure 7er" and item["sender"]["display_name"] == "Anna Admin"
    tree = anne.get(f"/api/v1/transfers/{item['id']}/manifest").json()["data"]
    # Seiten nennen Art und Größe.
    assert tree == [{"type": "folder", "name": "Mathe", "kind": None, "size_bytes": None,
                     "children": [{"type": "page", "name": "Brüche", "kind": "html",
                                   "size_bytes": len(b"<h1>Quiz</h1>"), "children": []}]}]

    # Original nach dem Senden ändern — die Sendung ist ein Schnappschuss.
    client.post(
        f"/api/v1/pages/{original['id']}/upload",
        files={"file": ("index.html", io.BytesIO(b"<h1>geaendert</h1>"), "text/html")},
    )

    r = anne.post(f"/api/v1/transfers/{item['id']}/accept", json={})
    assert r.status_code == 200, r.text
    summary = r.json()["data"]
    assert (summary["folders_created"], summary["pages_created"]) == (1, 1)

    copy = db.query(Page).filter(Page.user_id == anne_id).one()
    assert copy.title == "Brüche" and copy.id != original["id"]
    version = db.query(PageVersion).filter(PageVersion.page_id == copy.id).one()
    assert version.source == "transfer"
    assert version.note.startswith("Von Anna Admin erhalten am")

    hop = anne.get(f"/preview/p/{copy.id}", follow_redirects=False)
    assert b"<h1>Quiz</h1>" in anne.get(hop.headers["location"]).content

    # Status für beide Seiten; kein zweites Annehmen.
    assert anne.get("/api/v1/transfers/inbox/count").json()["data"]["pending"] == 0
    (mine,) = client.get("/api/v1/transfers/sent").json()["data"]
    assert mine["status"] == "accepted"
    assert anne.post(f"/api/v1/transfers/{item['id']}/accept", json={}).status_code == 409


def test_accepted_copy_has_own_public_link(client, pages_client, make_teacher, db):
    """Regression 2026-09-29: angenommene Kopie war privat → QR-Code für
    Schüler:innen ergab „Seite nicht gefunden“. Jetzt: neuer, öffentlicher
    Slug wie beim Hochladen, ohne Anmeldung auf pages.X erreichbar."""
    from app.models import Page, PageShare

    anne, anne_id = make_teacher()
    original = _page(client, "Zellen", body=b"<h1>Pflanzenzelle</h1>")
    original_slugs = {
        s.slug for s in db.query(PageShare).filter(PageShare.page_id == original["id"]).all()
    }
    tid = _send(client, [anne_id], page_ids=[original["id"]]).json()["data"][0]["id"]
    assert anne.post(f"/api/v1/transfers/{tid}/accept", json={}).status_code == 200

    copy = db.query(Page).filter(Page.user_id == anne_id).one()
    (share,) = db.query(PageShare).filter(PageShare.page_id == copy.id).all()
    assert share.is_public and share.user_id == anne_id
    assert share.slug not in original_slugs

    listed = next(p for p in anne.get("/api/v1/pages").json()["data"] if p["id"] == copy.id)
    assert listed["public_share_count"] == 1 and listed["primary_share_slug"] == share.slug

    r = pages_client.get(f"/p/{share.slug}", follow_redirects=True)
    assert r.status_code == 200 and b"Pflanzenzelle" in r.content


def test_accept_into_target_folder(client, make_teacher, db):
    from app.models import Page

    anne, anne_id = make_teacher()
    page = _page(client)
    tid = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    target = anne.post("/api/v1/folders", json={"name": "Von Kolleg:innen"}).json()["data"]

    r = anne.post(f"/api/v1/transfers/{tid}/accept", json={"target_folder_id": target["id"]})
    assert r.status_code == 200, r.text
    copy = db.get(Page, r.json()["data"]["root_page_ids"][0])
    assert copy.folder_id == target["id"]


def test_multiple_recipients_share_one_package(client, make_teacher, db):
    from app.models import Transfer, TransferPackage

    _, anne_id = make_teacher()
    _, bert_id = make_teacher("Bert", "Muster", "bert@example.com")
    page = _page(client)
    r = _send(client, [anne_id, bert_id], page_ids=[page["id"]])
    assert r.status_code == 201
    assert db.query(TransferPackage).count() == 1
    assert db.query(Transfer).count() == 2


# --- Ablehnen / Zurückziehen / Berechtigungen ------------------------------

def test_decline_and_withdraw(client, make_teacher):
    anne, anne_id = make_teacher()
    page = _page(client)
    t1 = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    t2 = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]

    r = anne.post(f"/api/v1/transfers/{t1}/decline")
    assert r.status_code == 200 and r.json()["data"]["status"] == "declined"

    # Anne kann nicht zurückziehen, der Absender nicht annehmen.
    assert anne.post(f"/api/v1/transfers/{t2}/withdraw").status_code == 404
    assert client.post(f"/api/v1/transfers/{t2}/accept", json={}).status_code == 404

    r = client.post(f"/api/v1/transfers/{t2}/withdraw")
    assert r.status_code == 200 and r.json()["data"]["status"] == "withdrawn"
    assert anne.post(f"/api/v1/transfers/{t2}/accept", json={}).status_code == 409
    assert anne.get("/api/v1/transfers/inbox").json()["data"] == []
    # Leerer Status = gesamter Verlauf (so lädt die Postkorb-Seite).
    everything = anne.get("/api/v1/transfers/inbox?status=").json()["data"]
    assert sorted(t["status"] for t in everything) == ["declined", "withdrawn"]
    assert anne.get("/api/v1/transfers/inbox?status=kaputt").status_code == 422


def test_sent_pending_counts_own_open_transfers(client, make_teacher, db):
    from app.models import Transfer

    def counts(c):
        d = c.get("/api/v1/transfers/inbox/count").json()["data"]
        return d["pending"], d["sent_pending"]

    anne, anne_id = make_teacher()
    _, bert_id = make_teacher("Bert", "Muster", "bert@example.com")
    page = _page(client)
    t_anne, t_bert = (
        t["id"] for t in _send(client, [anne_id, bert_id], page_ids=[page["id"]]).json()["data"]
    )
    t_late = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    assert counts(client) == (0, 3)
    assert counts(anne) == (2, 0)  # Empfänger:innen zählen hier nichts Eigenes

    # Zurückziehen, Annehmen und Ablauf senken den Zähler.
    assert client.post(f"/api/v1/transfers/{t_bert}/withdraw").status_code == 200
    assert anne.post(f"/api/v1/transfers/{t_anne}/accept", json={}).status_code == 200
    assert counts(client) == (0, 1)
    db.get(Transfer, t_late).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()
    assert counts(client) == (0, 0)


def test_foreign_transfer_is_404(client, make_teacher):
    _, anne_id = make_teacher()
    bert, _ = make_teacher("Bert", "Muster", "bert@example.com")
    page = _page(client)
    tid = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    assert bert.get(f"/api/v1/transfers/{tid}/manifest").status_code == 404
    assert bert.post(f"/api/v1/transfers/{tid}/decline").status_code == 404


def test_send_validation(client, make_teacher, db):
    from app.models import User

    _, anne_id = make_teacher()
    page = _page(client)
    admin_id = db.query(User).filter(User.email == "admin@example.com").one().id

    r = _send(client, [admin_id], page_ids=[page["id"]])
    assert r.json()["error"]["code"] == "RECIPIENT_INVALID"
    r = _send(client, [9999], page_ids=[page["id"]])
    assert r.json()["error"]["code"] == "RECIPIENT_INVALID"
    r = _send(client, [anne_id], page_ids=[4242])
    assert r.status_code == 404

    anne = db.get(User, anne_id)
    anne.is_active = False
    db.commit()
    r = _send(client, [anne_id], page_ids=[page["id"]])
    assert r.json()["error"]["code"] == "RECIPIENT_INVALID"


def test_inbox_full(client, make_teacher, db):
    from app.services import settings as settings_repo

    _, anne_id = make_teacher()
    page = _page(client)
    settings_repo.set_value(db, "transfer_max_pending_per_recipient", 1)
    db.commit()
    assert _send(client, [anne_id], page_ids=[page["id"]]).status_code == 201
    r = _send(client, [anne_id], page_ids=[page["id"]])
    assert r.status_code == 409 and r.json()["error"]["code"] == "INBOX_FULL"


def test_disabled_by_admin(client, make_teacher, db):
    from app.services import settings as settings_repo

    _, anne_id = make_teacher()
    page = _page(client)
    settings_repo.set_value(db, "transfers_enabled", False)
    db.commit()
    r = _send(client, [anne_id], page_ids=[page["id"]])
    assert r.status_code == 403 and r.json()["error"]["code"] == "TRANSFERS_DISABLED"
    assert client.get("/api/v1/users/directory").status_code == 403
    assert client.get("/api/v1/transfers/inbox/count").json()["data"] == {"pending": 0, "sent_pending": 0}


def test_bearer_token_rejected(client, make_teacher):
    r = client.post(
        "/api/v1/api-tokens",
        json={"name": "cli", "scopes": ["transfers:read"], "expires_in_days": None},
    )
    assert r.status_code == 201, r.text
    plain = r.json()["data"]["token"]
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as bare:
        r = bare.get("/api/v1/transfers/inbox", headers={"Authorization": f"Bearer {plain}"})
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "SESSION_REQUIRED"


def test_accept_checks_recipient_quota(client, make_teacher, db):
    from app.models import User

    anne, anne_id = make_teacher()
    page = _page(client, body=b"<h1>" + b"x" * 4096 + b"</h1>")
    tid = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    db.get(User, anne_id).storage_mb = 0
    db.commit()
    r = anne.post(f"/api/v1/transfers/{tid}/accept", json={})
    assert r.status_code == 413 and r.json()["error"]["code"] == "QUOTA_EXCEEDED"
    # Sendung bleibt offen — nach Aufräumen oder mehr Platz erneut annehmbar.
    assert anne.get("/api/v1/transfers/inbox/count").json()["data"]["pending"] == 1


# --- Ablauf und Aufräumen ---------------------------------------------------

def test_expired_transfer_cannot_be_accepted(client, make_teacher, db):
    from app.models import Transfer

    anne, anne_id = make_teacher()
    page = _page(client)
    tid = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    db.get(Transfer, tid).expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    assert anne.get("/api/v1/transfers/inbox/count").json()["data"]["pending"] == 0
    r = anne.post(f"/api/v1/transfers/{tid}/accept", json={})
    assert r.status_code == 409 and r.json()["error"]["code"] == "TRANSFER_NOT_PENDING"
    db.expire_all()
    assert db.get(Transfer, tid).status == "expired"


def test_cleanup_removes_files_and_handles_deleted_accounts(client, make_teacher, db):
    from app.models import Transfer, TransferPackage, User
    from app.services import transfers as svc

    _, anne_id = make_teacher()
    _, bert_id = make_teacher("Bert", "Muster", "bert@example.com")
    page = _page(client)
    t_anne = _send(client, [anne_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    t_bert = _send(client, [bert_id], page_ids=[page["id"]]).json()["data"][0]["id"]
    client.post(f"/api/v1/transfers/{t_anne}/withdraw")

    bert = db.get(User, bert_id)
    bert.deleted_at = datetime.now(timezone.utc)
    db.commit()

    pkg_anne = db.get(TransferPackage, db.get(Transfer, t_anne).package_id)
    pkg_bert = db.get(TransferPackage, db.get(Transfer, t_bert).package_id)
    assert svc.package_path(pkg_anne).is_file()

    counts = svc.cleanup(db)
    db.commit()
    db.expire_all()
    assert counts["transfers_expired_recipient_gone"] == 1
    assert db.get(Transfer, t_bert).status == "expired"
    assert not svc.package_path(pkg_anne).exists()
    assert not svc.package_path(pkg_bert).exists()
    # Verlauf bleibt vorerst sichtbar.
    assert db.get(Transfer, t_anne) is not None


# --- Oberfläche und Einstellungen -------------------------------------------

def test_ui_entry_points_rendered(client, completed_setup):
    dash = client.get("/dashboard").text
    assert "An Kolleg:in senden" in dash and "downloadPackage(" in dash
    assert "Paket / ZIP importieren" in dash
    assert 'href="/postkorb"' in dash
    assert client.get("/postkorb").status_code == 200


def test_admin_settings_roundtrip_and_limits(client, completed_setup):
    d = client.get("/api/v1/admin/settings").json()["data"]
    assert d["transfers_enabled"] is True and d["transfer_ttl_days"] == 30

    r = client.put("/api/v1/admin/settings", json={"transfers_enabled": False, "transfer_ttl_days": 14})
    assert r.status_code == 204
    d = client.get("/api/v1/admin/settings").json()["data"]
    assert d["transfers_enabled"] is False and d["transfer_ttl_days"] == 14
    assert 'href="/postkorb"' not in client.get("/dashboard").text

    r = client.put("/api/v1/admin/settings", json={"transfer_max_recipients": 0})
    assert r.status_code == 422


def test_notification_preference(client, completed_setup, db):
    from app.models import User

    r = client.post("/api/v1/me/notifications", data={"notify_transfers": "false"})
    assert r.status_code == 204
    admin = db.query(User).filter(User.email == "admin@example.com").one()
    assert admin.notify_transfers is False
    # Jeder Schalter speichert einzeln — die Ablauf-Erinnerung bleibt an.
    assert admin.notify_expiry is True
