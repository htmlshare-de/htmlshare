"""Passwort-Gate öffentlicher Freigaben: signiertes Unlock-Cookie + Grenzen.

Sicherheitsfunde vom 2026-11-20: Der Cookie-Wert war ``password_hash[:32]``
(bei Argon2id bis auf ein Zeichen konstant, also fälschbar), und die
Unlock-Routen ließen beliebig viele Passwort-Versuche zu.
"""
from __future__ import annotations

import io
import time

import pytest

from app.models import FolderShare, PageShare
from app.services import throttle, unlock as unlock_service

PASSWORD = "geheim"
HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHRzYWx0$" + "A" * 43


# --- Helpers ----------------------------------------------------------------

def _page_share(client, *, password=PASSWORD, name="Sicher"):
    files = {"file": ("index.html", io.BytesIO(b"<h1>Hi</h1>"), "text/html")}
    page = client.post(
        "/api/v1/pages", files=files, data={"title": "Demo", "is_public": "true"}
    ).json()["data"]
    r = client.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": name, "is_public": True, "password": password},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _folder_share(client, *, password=PASSWORD):
    folder = client.post("/api/v1/folders", json={"name": "Klasse 9a"}).json()["data"]
    r = client.post(
        f"/api/v1/folders/{folder['id']}/shares",
        json={"name": "Sicher", "is_public": True, "password": password},
    )
    assert r.status_code == 201, r.text
    return r.json()["data"]


def _with_cookie(pages_client, url, name, value):
    """GET mit genau diesem Cookie — am Cookie-Speicher des Clients vorbei."""
    return pages_client.get(url, headers={"Cookie": f"{name}={value}"})


def _unlock(pages_client, url, password=PASSWORD):
    return pages_client.post(
        f"{url}/unlock", data={"password": password}, follow_redirects=False
    )


@pytest.fixture
def bad_password_limit_on():
    """Die Grenzen sind in Tests aus (DISABLE_RATE_LIMIT) — hier gezielt an."""
    throttle.reset()
    throttle.enabled = True
    yield
    throttle.enabled = False
    throttle.reset()


BAD_PASSWORDS = throttle.LIMITS["limit_unlock_fail"].default


# --- Bausteine ohne HTTP ----------------------------------------------------

def test_token_roundtrip():
    value = unlock_service.issue("s", 7, HASH, now=1000)
    assert unlock_service.verify(value, "s", 7, HASH, now=1000)
    assert unlock_service.verify(value, "s", 7, HASH, now=1000 + unlock_service.TTL_SECONDS)


def test_token_expires():
    value = unlock_service.issue("s", 7, HASH, now=1000)
    assert not unlock_service.verify(
        value, "s", 7, HASH, now=1000 + unlock_service.TTL_SECONDS + 1
    )


def test_token_bound_to_kind_share_and_hash():
    value = unlock_service.issue("s", 7, HASH, now=1000)
    assert not unlock_service.verify(value, "fs", 7, HASH, now=1000)
    assert not unlock_service.verify(value, "s", 8, HASH, now=1000)
    assert not unlock_service.verify(value, "s", 7, HASH[:-1] + "B", now=1000)
    assert not unlock_service.verify(value, "s", 7, None, now=1000)


def test_token_rejects_tampering_and_garbage():
    value = unlock_service.issue("s", 7, HASH, now=1000)
    exp, sig = value.split(".")
    # Ablauf nach hinten geschoben — die Signatur passt nicht mehr.
    assert not unlock_service.verify(f"{int(exp) + 86400}.{sig}", "s", 7, HASH, now=1000)
    assert not unlock_service.verify(f"{exp}.{'0' * len(sig)}", "s", 7, HASH, now=1000)
    assert not unlock_service.verify(f"{exp}.{sig[:32]}", "s", 7, HASH, now=1000)
    for junk in (None, "", ".", exp, f"{exp}.", f".{sig}", f"x.{sig}", f"١٢٣.{sig}", "a.b.c", "ä.ö"):
        assert not unlock_service.verify(junk, "s", 7, HASH, now=1000)
    # Das alte Schema: die ersten 32 Zeichen des Hashes.
    assert not unlock_service.verify(HASH[:32], "s", 7, HASH, now=1000)


# --- Seiten-Freigabe ----------------------------------------------------------

def test_correct_password_unlocks_page(pages_client, client, completed_setup):
    share = _page_share(client)
    url = f"/p/{share['slug']}"
    assert pages_client.get(url).status_code == 401

    r = _unlock(pages_client, url)
    assert r.status_code == 303
    set_cookie = r.headers["set-cookie"]
    assert f"unlock_s_{share['id']}=" in set_cookie
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
    assert f"Path={url}" in set_cookie

    r2 = pages_client.get(url)
    assert r2.status_code == 200
    assert "<h1>Hi</h1>" in r2.text


def test_wrong_password_sets_no_cookie(pages_client, client, completed_setup):
    share = _page_share(client)
    url = f"/p/{share['slug']}"
    r = _unlock(pages_client, url, "falsch")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "WRONG_PASSWORD"
    assert "set-cookie" not in r.headers
    assert pages_client.get(url).status_code == 401


def test_legacy_cookie_value_no_longer_unlocks(pages_client, client, db, completed_setup):
    """Altes Schema ``password_hash[:32]`` — war mit 64 Versuchen zu erraten."""
    share = _page_share(client)
    password_hash = db.get(PageShare, share["id"]).password_hash
    name = f"unlock_s_{share['id']}"
    url = f"/p/{share['slug']}"
    assert _with_cookie(pages_client, url, name, password_hash[:32]).status_code == 401
    assert _with_cookie(pages_client, url, name, password_hash).status_code == 401


def test_expired_or_tampered_cookie_rejected(pages_client, client, db, completed_setup):
    share = _page_share(client)
    password_hash = db.get(PageShare, share["id"]).password_hash
    name = f"unlock_s_{share['id']}"
    url = f"/p/{share['slug']}"

    valid = unlock_service.issue("s", share["id"], password_hash)
    assert _with_cookie(pages_client, url, name, valid).status_code == 200

    expired = unlock_service.issue("s", share["id"], password_hash, ttl=-60)
    assert _with_cookie(pages_client, url, name, expired).status_code == 401

    exp, sig = expired.split(".")
    stretched = f"{int(time.time()) + 3600}.{sig}"
    assert _with_cookie(pages_client, url, name, stretched).status_code == 401

    exp, sig = valid.split(".")
    flipped = f"{exp}.{'0' if sig[0] != '0' else '1'}{sig[1:]}"
    assert _with_cookie(pages_client, url, name, flipped).status_code == 401


def test_cookie_of_other_share_rejected(pages_client, client, db, completed_setup):
    first = _page_share(client, name="A")
    second = _page_share(client, name="B")
    foreign = unlock_service.issue(
        "s", first["id"], db.get(PageShare, first["id"]).password_hash
    )
    r = _with_cookie(
        pages_client, f"/p/{second['slug']}", f"unlock_s_{second['id']}", foreign
    )
    assert r.status_code == 401


def test_password_change_invalidates_cookie(pages_client, client, completed_setup):
    share = _page_share(client)
    url = f"/p/{share['slug']}"
    assert _unlock(pages_client, url).status_code == 303
    assert pages_client.get(url).status_code == 200

    r = client.put(f"/api/v1/page-shares/{share['id']}", json={"password": "neu-geheim"})
    assert r.status_code == 200, r.text
    assert pages_client.get(url).status_code == 401

    # Auch dasselbe Passwort erneut gesetzt ergibt einen neuen Hash.
    assert _unlock(pages_client, url, "neu-geheim").status_code == 303
    assert pages_client.get(url).status_code == 200
    client.put(f"/api/v1/page-shares/{share['id']}", json={"password": "neu-geheim"})
    assert pages_client.get(url).status_code == 401


# --- Ordner-Freigabe ----------------------------------------------------------

def test_folder_unlock(pages_client, client, db, completed_setup):
    share = _folder_share(client)
    url = f"/f/{share['slug']}"
    name = f"unlock_fs_{share['id']}"
    password_hash = db.get(FolderShare, share["id"]).password_hash

    assert pages_client.get(url).status_code == 401
    assert _with_cookie(pages_client, url, name, password_hash[:32]).status_code == 401
    # Ein Seiten-Cookie mit gleicher ID öffnet den Ordner nicht.
    as_page = unlock_service.issue("s", share["id"], password_hash)
    assert _with_cookie(pages_client, url, name, as_page).status_code == 401
    expired = unlock_service.issue("fs", share["id"], password_hash, ttl=-60)
    assert _with_cookie(pages_client, url, name, expired).status_code == 401

    assert _unlock(pages_client, url, "falsch").status_code == 401
    r = _unlock(pages_client, url)
    assert r.status_code == 303
    assert f"{name}=" in r.headers["set-cookie"]
    assert pages_client.get(url).status_code == 200

    r = client.put(f"/api/v1/folder-shares/{share['id']}", json={"password": "neu-geheim"})
    assert r.status_code == 200, r.text
    assert pages_client.get(url).status_code == 401


# --- Grenzen ------------------------------------------------------------------

def test_bad_passwords_lock_out_per_share(
    pages_client, client, completed_setup, bad_password_limit_on
):
    locked = _page_share(client, name="A")
    other = _page_share(client, name="B")
    url = f"/p/{locked['slug']}"
    for _ in range(BAD_PASSWORDS):
        assert _unlock(pages_client, url, "falsch").status_code == 401
    # Danach ist auch das richtige Passwort von dieser Adresse vorerst gesperrt.
    r = _unlock(pages_client, url)
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
    # Eine andere Freigabe bleibt erreichbar.
    assert _unlock(pages_client, f"/p/{other['slug']}").status_code == 303


def test_correct_passwords_do_not_count(
    pages_client, client, completed_setup, bad_password_limit_on
):
    """Eine Klasse teilt sich eine IP — richtige Eingaben sperren niemanden aus."""
    share = _folder_share(client)
    url = f"/f/{share['slug']}"
    for _ in range(BAD_PASSWORDS + 5):
        assert _unlock(pages_client, url).status_code == 303


def test_bad_folder_passwords_lock_out(
    pages_client, client, completed_setup, bad_password_limit_on
):
    share = _folder_share(client)
    url = f"/f/{share['slug']}"
    for _ in range(BAD_PASSWORDS):
        assert _unlock(pages_client, url, "falsch").status_code == 401
    assert _unlock(pages_client, url).status_code == 429


def test_unlock_calls_limited_per_address(
    pages_client, client, completed_setup, db, bad_password_limit_on
):
    """Die Gesamtzahl je Adresse zählt jede Eingabe, auch die richtige."""
    from app.services import settings as settings_repo

    settings_repo.set_value(db, "limit_unlock_ip", 25)
    db.commit()
    throttle.invalidate()
    share = _page_share(client)
    for _ in range(25):
        assert _unlock(pages_client, f"/p/{share['slug']}").status_code == 303
    r = _unlock(pages_client, f"/p/{share['slug']}")
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "RATE_LIMITED"
