"""Signierte Vorschau privater Seiten auf pages.X (``/pv/{token}/``).

Private Seiten dürfen nie im Origin des Session-Cookies laufen — sonst
könnte fremdes HTML (Postkorb) mit der Sitzung des Betrachters die API
aufrufen. share.X prüft die Sitzung und leitet auf einen kurzlebigen,
HMAC-signierten Link auf dem cookie-freien pages.X um.
"""
from __future__ import annotations

import io
import time

from app.services import preview_tokens


def _upload(client, *, is_public="false", body=b"<h1>Privat</h1>"):
    return client.post(
        "/api/v1/pages",
        files={"file": ("index.html", io.BytesIO(body), "text/html")},
        data={"title": "Privat", "is_public": is_public},
    ).json()["data"]


def _pv_path(location: str) -> str:
    assert location.startswith("https://pages.example.org/pv/"), location
    return location.removeprefix("https://pages.example.org")


# --- Token ------------------------------------------------------------------

def test_token_roundtrip():
    token = preview_tokens.issue(7, 3)
    assert preview_tokens.verify(token) == (7, 3)


def test_token_tampered_or_expired_rejected():
    token = preview_tokens.issue(7, 3)
    page_id, user_id, exp, sig = token.split(".")
    assert preview_tokens.verify(f"8.{user_id}.{exp}.{sig}") is None
    assert preview_tokens.verify(f"{page_id}.{user_id}.{int(exp) + 999}.{sig}") is None
    assert preview_tokens.verify("kaputt") is None
    old = preview_tokens.issue(7, 3, now=time.time() - 2 * preview_tokens.TTL_SECONDS)
    assert preview_tokens.verify(old) is None


# --- Auslieferung ------------------------------------------------------------

def test_owner_preview_served_cookie_free_without_sandbox(
    client, pages_client, completed_setup
):
    page = _upload(client)
    hop = client.get(f"/preview/p/{page['id']}", follow_redirects=False)
    assert hop.status_code == 302

    doc = pages_client.get(_pv_path(hop.headers["location"]))
    assert doc.status_code == 200
    assert b"<h1>Privat</h1>" in doc.content
    # Eigener Origin reicht — sandbox würde localStorage & Co. brechen.
    assert "sandbox" not in doc.headers["content-security-policy"]
    assert "set-cookie" not in doc.headers


def test_private_share_redirect_counts_access_once(
    client, pages_client, completed_setup, db
):
    from app.models import Page

    page = _upload(client)
    slug = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]["slug"]

    hop = client.get(f"/p/{slug}", follow_redirects=False)
    assert hop.status_code == 302
    pages_client.get(_pv_path(hop.headers["location"]))

    db.expire_all()
    assert db.get(Page, page["id"]).downloads == 1


def test_invalid_token_rejected(pages_client, client, completed_setup):
    page = _upload(client)
    token = preview_tokens.issue(page["id"], 1)
    # Letztes Signaturzeichen sicher verändern (nie auf denselben Wert).
    tampered = token[:-1] + ("1" if token[-1] == "0" else "0")
    r = pages_client.get(f"/pv/{tampered}/")
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "PREVIEW_LINK_INVALID"


def test_pv_not_served_on_share_host(client, completed_setup):
    page = _upload(client)
    token = preview_tokens.issue(page["id"], 1)
    assert client.get(f"/pv/{token}/").status_code == 404


def test_token_of_foreign_user_rejected(pages_client, client, completed_setup):
    """Token für einen Nicht-Owner (kein Admin) öffnet die Seite nicht."""
    page = _upload(client)
    r = client.post(
        "/api/v1/admin/users",
        json={
            "first_name": "Anne", "last_name": "Beispiel",
            "email": "anne@example.com", "role": "teacher", "mode": "invite",
        },
    )
    anne_id = r.json()["data"]["user"]["id"]
    token = preview_tokens.issue(page["id"], anne_id)
    assert pages_client.get(f"/pv/{token}/").status_code == 404


def test_deleted_page_no_longer_previewable(pages_client, client, completed_setup):
    page = _upload(client)
    location = client.get(f"/preview/p/{page['id']}", follow_redirects=False).headers["location"]
    client.delete(f"/api/v1/pages/{page['id']}")
    assert pages_client.get(_pv_path(location)).status_code == 404


def test_without_pages_host_falls_back_to_sandbox(client, completed_setup, db):
    """Dev-Setup ohne pages_host: direkt ausliefern, aber im opaken Origin."""
    from app.services import settings as settings_repo

    page = _upload(client)
    settings_repo.set_value(db, "pages_host", "")
    db.commit()

    r = client.get(f"/preview/p/{page['id']}", follow_redirects=False)
    assert r.status_code == 200
    assert "sandbox allow-scripts" in r.headers["content-security-policy"]
    assert "allow-same-origin" not in r.headers["content-security-policy"]
