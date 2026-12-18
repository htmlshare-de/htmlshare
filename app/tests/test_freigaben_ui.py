"""Freigaben-Sidebar + /freigaben-Seite (Multi-Share)."""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone


def _upload(client, *, title="Page", is_public=True):
    files = {"file": ("index.html", io.BytesIO(b"<h1>x</h1>"), "text/html")}
    data = {"title": title, "is_public": "true" if is_public else "false"}
    return client.post("/api/v1/pages", files=files, data=data)


def _create_folder(client, name):
    return client.post("/api/v1/folders", json={"name": name})


def _create_folder_share(client, folder_id, **fields):
    body = {"name": fields.pop("name", "Standard"), "is_public": True, **fields}
    return client.post(f"/api/v1/folders/{folder_id}/shares", json=body)


def _first_page_share_id(client, page_id):
    return client.get(f"/api/v1/pages/{page_id}/shares").json()["data"][0]["id"]


# ---------------------------------------------------------------------------
# /freigaben — Route + Rendering
# ---------------------------------------------------------------------------

def test_freigaben_redirects_unauthed(client):
    """Nicht eingeloggte User landen auf der Login-Seite."""
    r = client.get("/freigaben", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/"


def test_freigaben_empty_state(client, completed_setup):
    """Ohne aktive Freigaben zeigt die Seite einen Hinweis-Block."""
    r = client.get("/freigaben")
    assert r.status_code == 200
    assert "keine Freigaben" in r.text


def test_freigaben_lists_pages_and_folders(client, completed_setup):
    """Page-Shares und Folder-Shares erscheinen in der Tabelle."""
    _upload(client, title="Mathe-AB").json()  # legt Default-Share an
    folder = _create_folder(client, "Klasse 8a").json()["data"]
    _create_folder_share(client, folder["id"], name="Klassen-Link")

    r = client.get("/freigaben")
    assert r.status_code == 200
    body = r.text
    assert "Mathe-AB" in body
    assert "Klasse 8a" in body
    assert "Klassen-Link" in body


def test_freigaben_shows_expired_with_red_badge(client, completed_setup, db):
    """Eine in der Vergangenheit gesetzte Share taucht mit "abgelaufen"-Badge auf."""
    from app.models import PageShare
    page = _upload(client, title="LaengstWeg").json()["data"]
    sid = _first_page_share_id(client, page["id"])
    db.query(PageShare).filter(PageShare.id == sid).first().expires_at = (
        datetime.now(timezone.utc) - timedelta(days=3)
    )
    db.commit()

    r = client.get("/freigaben")
    assert "LaengstWeg" in r.text
    assert "abgelaufen" in r.text


# ---------------------------------------------------------------------------
# Sidebar im Dashboard
# ---------------------------------------------------------------------------

def test_dashboard_sidebar_shows_expiring_soon(client, completed_setup, db):
    """Shares, die in <= 14 Tagen ablaufen, tauchen im Sidebar-Block auf."""
    from app.models import PageShare
    page = _upload(client, title="GleichWeg").json()["data"]
    sid = _first_page_share_id(client, page["id"])
    db.query(PageShare).filter(PageShare.id == sid).first().expires_at = (
        datetime.now(timezone.utc) + timedelta(days=5)
    )
    db.commit()

    r = client.get("/dashboard")
    assert r.status_code == 200
    body = r.text
    assert "Freigaben" in body
    assert "GleichWeg" in body


def test_dashboard_sidebar_empty_state(client, completed_setup):
    """Ohne demnächst ablaufende Shares zeigt der Block den leeren Zustand."""
    _upload(client, title="LaeuftLangFort")
    r = client.get("/dashboard")
    assert "Freigaben" in r.text
    assert "in den nächsten 14 Tagen" in r.text


def test_freigaben_extend_button_only_with_expiry(client, completed_setup, db):
    """„+1 Jahr“ erscheint nur bei Freigaben mit Ablaufdatum (Ablauf-Erinnerung)."""
    from app.models import PageShare

    page = _upload(client, title="Mit Ablauf").json()["data"]
    assert "+1&nbsp;Jahr" in client.get("/freigaben").text

    share = db.get(PageShare, _first_page_share_id(client, page["id"]))
    share.expires_at = None
    db.commit()
    assert "+1&nbsp;Jahr" not in client.get("/freigaben").text


# ---------------------------------------------------------------------------
# Von der Administration gesperrte Freigaben
# ---------------------------------------------------------------------------

BADGE = 'data-hs="share-blocked-badge"'


def _block(db, share_id, reason="Bitte <b>melde</b> dich."):
    from app.models import PageShare

    share = db.get(PageShare, share_id)
    share.blocked_at = datetime.now(timezone.utc)
    share.block_reason = reason
    db.commit()


def _unblock(db, share_id):
    from app.models import PageShare

    share = db.get(PageShare, share_id)
    share.blocked_at = None
    share.block_reason = None
    db.commit()


def test_freigaben_shows_block_first_without_extend(client, completed_setup, db):
    """Etikett und Grund in der Zeile, ganz oben, ohne „+1 Jahr“; danach wie zuvor."""
    from app.models import PageShare

    expired = _upload(client, title="Abgelaufen-Zeile").json()["data"]
    db.get(PageShare, _first_page_share_id(client, expired["id"])).expires_at = (
        datetime.now(timezone.utc) - timedelta(days=3)
    )
    db.commit()
    reported = _upload(client, title="Gemeldet-Zeile").json()["data"]
    sid = _first_page_share_id(client, reported["id"])
    slug = db.get(PageShare, sid).slug

    before = client.get("/freigaben").text
    assert BADGE not in before
    assert before.count("+1&nbsp;Jahr") == 2
    assert before.index("Abgelaufen-Zeile") < before.index("Gemeldet-Zeile")

    _block(db, sid)
    body = client.get("/freigaben").text
    assert body.count(BADGE) == 1
    assert 'title="von der Administration gesperrt"' in body
    # Der Grund ist Freitext der Administration und wird maskiert.
    assert "Grund: Bitte &lt;b&gt;melde&lt;/b&gt; dich." in body
    assert "<b>melde</b>" not in body
    assert "Adresse zeigt eine Hinweisseite" in body
    assert body.count("+1&nbsp;Jahr") == 1
    assert body.index("Gemeldet-Zeile") < body.index("Abgelaufen-Zeile")
    # Die Adresse steht unverändert in der Zeile.
    assert f"/p/{slug}</code>" in body

    _unblock(db, sid)
    after = client.get("/freigaben").text
    assert BADGE not in after
    assert after.count("+1&nbsp;Jahr") == 2
    assert f"/p/{slug}</code>" in after


def test_blocked_share_is_marked_from_the_mail_link(client, completed_setup, db):
    """``?markiert=`` (Link der Sperr-Mail) hebt die gesperrte Zeile hervor."""
    page = _upload(client, title="Aus der Mail").json()["data"]
    sid = _first_page_share_id(client, page["id"])
    _block(db, sid, reason="")
    body = client.get(f"/freigaben?markiert=page-{sid}").text
    assert f'id="freigabe-page-{sid}"' in body and 'data-marked="1"' in body
    assert BADGE in body
    assert 'data-hs="share-blocked-reason"' not in body


def test_dashboard_sidebar_skips_blocked_shares(client, completed_setup, db):
    """Eine gesperrte Freigabe lässt sich nicht verlängern: kein Eintrag im Kasten."""
    from app.models import PageShare

    page = _upload(client, title="BaldWegGesperrt").json()["data"]
    sid = _first_page_share_id(client, page["id"])
    db.get(PageShare, sid).expires_at = datetime.now(timezone.utc) + timedelta(days=5)
    db.commit()
    assert "Keine Freigaben laufen in den nächsten 14 Tagen ab" not in client.get("/dashboard").text

    _block(db, sid)
    assert "Keine Freigaben laufen in den nächsten 14 Tagen ab" in client.get("/dashboard").text

    _unblock(db, sid)
    assert "Keine Freigaben laufen in den nächsten 14 Tagen ab" not in client.get("/dashboard").text
