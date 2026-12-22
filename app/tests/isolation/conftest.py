"""Isolationstest Gruppen, Ebene B: zwei Schulen auf einer Instanz.

``two_tenants`` baut eine Instanz mit eingeschalteten Gruppen:

- **Verwaltung** (Standardgruppe) mit dem Superadmin — die Gegenprobe.
- **Schule A** mit ``admin_a``, ``teacher_a1``, ``teacher_a2``. Von
  ``teacher_a1`` gibt es Daten in jeder Funktion: Ordner, Seite mit zwei
  Versionen und Titelbild, Seiten- und Ordnerfreigabe, Tag, Linksammlung,
  gespeicherte Eingabe, Sendung an ``teacher_a2``, API-Token, Sicherung,
  GitHub-Verknüpfung; dazu eine Einladung von ``admin_a`` und eine Meldung.
  Jeder Text trägt den Marker ``MARK`` (``LEAK-…``).
- **Schule B** mit ``admin_b``, ``teacher_b1``, ``teacher_b2`` und einer
  eigenen Seite von ``teacher_b1``.
- Zwei Konten **ohne Gruppe** (Lehrkraft und Admin), der Randfall
  ``NO_GROUP``.

Die Admins aller drei Schulen haben ``admin.content_others``: Wenn B nichts
von A sieht, liegt es an der Gruppe, nicht an einem fehlenden Recht.

Helfer: ``assert_hidden`` (Antwort verrät nichts), ``leak_scan`` (Marker in
der Antwort), ``snapshot``/``diff`` (Datenbank vor und nach einem Angriff).
"""
from __future__ import annotations

import base64
import functools
import io
import uuid
from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.db import engine
from app.models import (
    ApiToken, GithubLink, PageShare, ShareReport, ShareResponse, Transfer, User, UserBackup, VideoJob,
)
from app.services import backups, crypto, link_previews
from app.services import permissions as perms
from app.services import settings as settings_repo

MARK = "LEAK-" + uuid.uuid4().hex[:12]
PW = "isolation-pw-12345"
HOST = "http://share.example.org"
PAGES_HOST = "http://pages.example.org"

FEATURES = (
    "responses_enabled", "backups_enabled", "links_enabled", "transfers_enabled",
    "api_tokens_enabled", "mcp_enabled", "admin_api_enabled", "signup_codes_enabled",
    "knowledge_enabled",
)

HTML = (
    "<!doctype html><html><head><title>Arbeitsblatt {m}</title></head>"
    "<body><h1>Geheim {m}</h1><input name='a'></body></html>"
)


@functools.cache
def _hash() -> str:
    return crypto.hash_password(PW)


@functools.cache
def png() -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (64, 36), (0, 128, 0)).save(buf, format="PNG")
    return buf.getvalue()


def html_file(marker: str = MARK, name: str = "index.html"):
    return {"file": (name, io.BytesIO(HTML.format(m=marker).encode()), "text/html")}


def png_file():
    return {"file": ("bild.png", io.BytesIO(png()), "image/png")}


# --- Clients -------------------------------------------------------------------


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def open_client():
    """Fabrik für TestClients; alle werden am Ende geschlossen."""
    from app.main import app

    opened: list[TestClient] = []

    def _open(*, base_url: str = HOST, email: str | None = None, token: str | None = None) -> TestClient:
        headers = {"Authorization": f"Bearer {token}"} if token else None
        c = TestClient(app, base_url=base_url, headers=headers)
        c.__enter__()
        opened.append(c)
        if token is None:
            _prime(c)
        if email is not None:
            r = c.post("/api/v1/auth/login", json={"email": email, "password": PW})
            assert r.status_code == 200, (email, r.text)
            _prime(c)
        return c

    yield _open
    for c in opened:
        c.__exit__(None, None, None)


# --- Helfer für Prüfungen --------------------------------------------------------


DENIED = (401, 403, 404)
REDIRECTS = (302, 303, 307)


def is_hidden(r, url: str) -> bool:
    """Abgewiesen ohne Inhalt: 401/403/404, bei HTML-Seiten auch Weiterleitung."""
    if r.status_code in DENIED:
        return True
    return not url.startswith("/api/") and r.status_code in REDIRECTS


def leak_scan(r, markers=(MARK,)) -> list[str]:
    """Marker, die in Antwort-Text oder Kopfzeilen stehen."""
    body = r.content.decode("utf-8", "replace")
    head = " ".join(f"{k}: {v}" for k, v in r.headers.items())
    return [m for m in markers if m in body or m in head]


def assert_hidden(r, url: str) -> None:
    assert is_hidden(r, url), (url, r.status_code, r.text[:300])
    assert not leak_scan(r), (url, "Marker in der Antwort")


# Tabellen, die ein abgewiesener Angriff nicht verändern darf. Protokolle,
# Sitzungen und Zähler ändern sich legitim bei jeder Anfrage.
_SNAPSHOT_SKIP = {
    "sessions", "audit_log", "access_log", "throttle_events", "mail_usage", "app_updates",
}


def _volatile(column: str) -> bool:
    return column.startswith("last_") or column in {"use_count"}


def snapshot() -> dict[str, dict]:
    from app.tests.test_isolation_inventory import MODELS

    out: dict[str, dict] = {}
    with engine.connect() as conn:
        for table in sorted(set(MODELS) - _SNAPSHOT_SKIP):
            rows = conn.execute(text(f'SELECT * FROM "{table}"')).mappings().all()
            out[table] = {
                repr(r.get("id", tuple(r.values()))): {k: v for k, v in r.items() if not _volatile(k)}
                for r in rows
            }
    return out


def diff(before: dict, after: dict) -> list[str]:
    changes = []
    for table in before:
        old, new = before[table], after[table]
        for key in sorted(set(old) | set(new)):
            if key not in new:
                changes.append(f"{table} {key}: gelöscht")
            elif key not in old:
                changes.append(f"{table} {key}: neu")
            elif old[key] != new[key]:
                cols = sorted(c for c in old[key] if old[key][c] != new[key].get(c))
                changes.append(f"{table} {key}: geändert {cols}")
    return changes


# --- Die Instanz ------------------------------------------------------------------


@dataclass
class Tenants:
    groups: dict[str, int]
    users: dict[str, User]
    a: dict[str, object]                     # IDs der Daten von Schule A
    b: dict[str, object]                     # IDs der Daten von Schule B
    sessions: dict[str, TestClient] = field(default_factory=dict)
    tokens: dict[str, TestClient] = field(default_factory=dict)
    pages_client: TestClient | None = None

    @property
    def attackers(self) -> dict[str, TestClient]:
        """Alle, die nichts von Schule A sehen dürfen."""
        return {
            "lehrkraft_b": self.sessions["teacher_b1"],
            "lehrkraft_b_token": self.tokens["teacher_b1"],
            "admin_b": self.sessions["admin_b"],
            "admin_b_token": self.tokens["admin_b"],
            "lehrkraft_ohne_gruppe": self.sessions["teacher_nogroup"],
            "admin_ohne_gruppe": self.sessions["admin_nogroup"],
        }


def _user(db, key: str, role: str, group_id: int | None, last_name: str) -> User:
    u = User(
        email=f"{key.replace('_', '-')}@isolation.example",
        first_name=key.replace("_", " ").title(),
        last_name=last_name,
        password_hash=_hash(),
        role=role,
        is_active=True,
        group_id=group_id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _ok(r, *codes):
    assert r.status_code in (codes or (200, 201, 204)), (r.request.method, r.request.url, r.status_code, r.text[:400])
    return r.json()["data"] if r.content and r.headers.get("content-type", "").startswith("application/json") else None


def _token(c: TestClient) -> str:
    scopes = [s["key"] for s in _ok(c.get("/api/v1/scopes"))]
    r = c.post("/api/v1/api-tokens", json={"name": "isolation", "scopes": scopes, "expires_in_days": 30})
    return _ok(r)["token"]


@pytest.fixture
def renderer(monkeypatch):
    """Linkvorschau ohne Renderer (wie ``test_links.renderer``)."""
    shot = base64.b64encode(png()).decode("ascii")
    result = {
        "status": 200, "final_url": "https://example.org/seite", "title": "Geholt",
        "screenshot": shot, "site_image": shot, "icon": shot,
    }
    monkeypatch.setattr(link_previews, "fetch", lambda url: result)


@pytest.fixture
def two_tenants(client, completed_setup, db, open_client, renderer) -> Tenants:
    root = client
    for key in FEATURES:
        settings_repo.set_value(db, key, True)
    db.commit()

    _ok(root.post("/api/v1/admin/groups/enable", json={"name": "Verwaltung"}), 201)
    groups = {"a": _ok(root.post("/api/v1/admin/groups", json={"name": "Schule A"}), 201)["id"],
              "b": _ok(root.post("/api/v1/admin/groups", json={"name": "Schule B"}), 201)["id"]}

    users = {
        "admin_a": _user(db, "admin_a", "admin", groups["a"], MARK),
        "teacher_a1": _user(db, "teacher_a1", "teacher", groups["a"], MARK),
        "teacher_a2": _user(db, "teacher_a2", "teacher", groups["a"], MARK),
        "admin_b": _user(db, "admin_b", "admin", groups["b"], "Beta"),
        "teacher_b1": _user(db, "teacher_b1", "teacher", groups["b"], "Beta"),
        "teacher_b2": _user(db, "teacher_b2", "teacher", groups["b"], "Beta"),
        "teacher_nogroup": _user(db, "teacher_nogroup", "teacher", None, "Ohne"),
        "admin_nogroup": _user(db, "admin_nogroup", "admin", None, "Ohne"),
    }
    users["root"] = db.execute(select(User).where(User.role == "superadmin")).scalar_one()
    for key in ("admin_a", "admin_b", "admin_nogroup"):
        perms.set_override(db, target=users[key], key="admin.content_others", granted=True, actor_user_id=None)
    db.commit()

    w = Tenants(groups=groups, users=users, a={}, b={})
    w.sessions["root"] = root
    for key in users:
        if key != "root":
            w.sessions[key] = open_client(email=users[key].email)
    w.pages_client = open_client(base_url=PAGES_HOST)
    for key in ("teacher_b1", "admin_b"):
        w.tokens[key] = open_client(token=_token(w.sessions[key]))

    _fill_a(w, db)
    _fill_b(w, db)
    return w


def _fill_a(w: Tenants, db) -> None:
    c = w.sessions["teacher_a1"]
    a = w.a
    a["folder"] = _ok(c.post("/api/v1/folders", json={"name": f"Ordner {MARK}"}), 201)["id"]
    page = _ok(c.post("/api/v1/pages", files=html_file(),
                      data={"title": f"Seite {MARK}", "is_public": "true", "folder_id": str(a["folder"])}), 201)
    a["page"] = page["id"]
    _ok(c.post(f"/api/v1/pages/{a['page']}/upload", files=html_file()), 200, 201)
    _ok(c.post(f"/api/v1/pages/{a['page']}/cover", files=png_file()))
    share = _ok(c.get(f"/api/v1/pages/{a['page']}/shares"))[0]
    a["share"], a["slug"] = share["id"], share["slug"]
    # „Einsammeln“: nur damit gelten die Ergebnis-Routen; umstellen geht nur ohne Stände.
    _ok(c.put(f"/api/v1/page-shares/{a['share']}", json={"name": f"Freigabe {MARK}", "responses_mode": "collect"}))
    a["folder_share"] = _ok(c.post(f"/api/v1/folders/{a['folder']}/shares", json={"name": f"Ordner {MARK}"}), 201)["id"]
    a["tag"] = _ok(c.post("/api/v1/tags", json={"name": MARK}), 201)["id"]
    _ok(c.put(f"/api/v1/pages/{a['page']}/tags", json={"tag_ids": [a["tag"]]}))
    a["link_folder"] = _ok(c.post("/api/v1/link-folders", json={"name": f"Links {MARK}"}), 201)["id"]
    a["link"] = _ok(c.post("/api/v1/links", json={
        "url": "https://example.org/seite", "title": f"Link {MARK}", "note": MARK, "folder_id": a["link_folder"],
    }), 201)["id"]
    while link_previews.process_next(db):
        pass
    # Mein Wissen (ADR 0015): ein Thema mit Marker im Text.
    a["knowledge"] = _ok(c.post("/api/v1/knowledge", json={
        "kind": "topic", "key": "quiz", "title": f"Wissen {MARK}", "body": f"Text {MARK}",
    }), 201)["entry"]["id"]

    # Eingabe einer Schülerin an der Seitenfreigabe
    code = _ok(w.pages_client.post(f"/p/{a['slug']}/_hs/join", json={}), 201)["code"]
    state = {"v": 1, "fields": {"": {"a": MARK}}, "app": None}
    _ok(w.pages_client.put(f"/p/{a['slug']}/_hs/state", json={"state": state}, headers={"X-HS-Code": code}))
    a["response"] = db.execute(select(ShareResponse.id).where(ShareResponse.share_id == a["share"])).scalar_one()

    # Sendung an die Kollegin in A
    _ok(c.post("/api/v1/transfers", json={
        "page_ids": [a["page"]], "folder_ids": [], "recipient_ids": [w.users["teacher_a2"].id], "note": MARK,
    }), 200, 201)
    a["transfer"] = db.execute(
        select(Transfer.id).where(Transfer.recipient_id == w.users["teacher_a2"].id)
    ).scalar_one()

    _ok(c.post("/api/v1/api-tokens", json={"name": f"KI {MARK}", "scopes": ["pages:read"], "expires_in_days": 30}), 201)
    a["api_token"] = db.execute(
        select(ApiToken.id).where(ApiToken.user_id == w.users["teacher_a1"].id)
    ).scalar_one()

    _ok(c.post("/api/v1/me/backups"), 202)
    backups.tick()
    a["backup"] = str(db.execute(
        select(UserBackup.uuid).where(UserBackup.user_id == w.users["teacher_a1"].id)
    ).scalar_one())

    db.add(GithubLink(page_id=a["page"], repo=f"schule-a/{MARK.lower()}", webhook_secret="geheim"))
    db.add(ShareReport(share_kind="page", share_id=a["share"], owner_id=w.users["teacher_a1"].id,
                       group_id=w.groups["a"], reason="other", text=MARK))
    # Auftrag der Video-Umwandlung (gescheitert, Original weg): ohne Dienst
    # direkt in die DB, der Titel trägt den Marker.
    job = VideoJob(user_id=w.users["teacher_a1"].id, group_id=w.groups["a"], status="failed",
                   title=f"Video {MARK}", original_name=f"{MARK}.mov", error=MARK,
                   error_code="ENCODE_FAILED", probe={"duration_s": 10.0, "width": 1280, "height": 720,
                                                      "video_codec": "h264", "audio_codec": "aac"})
    db.add(job)
    db.commit()
    a["report"] = db.execute(select(ShareReport.id)).scalar_one()
    a["video_job"] = str(job.uuid)

    invite = _ok(w.sessions["admin_a"].post("/api/v1/admin/signup-invites", json={
        "kind": "batch", "label": f"Kurs {MARK}", "count": 1, "storage_mb": 10,
    }), 201)
    a["invite"], a["code"] = invite["id"], invite["codes"][0]["id"]


def _fill_b(w: Tenants, db) -> None:
    c = w.sessions["teacher_b1"]
    page = _ok(c.post("/api/v1/pages", files=html_file("Beta"), data={"title": "Seite B", "is_public": "true"}), 201)
    w.b["page"] = page["id"]
    w.b["folder"] = _ok(c.post("/api/v1/folders", json={"name": "Ordner B"}), 201)["id"]
    w.b["link_folder"] = _ok(c.post("/api/v1/link-folders", json={"name": "Links B"}), 201)["id"]
    w.b["link"] = _ok(c.post("/api/v1/links", json={"url": "https://example.org/b"}), 201)["id"]
    # Gegenprobe: Die Tokens wirken (sonst wären abgewiesene Token-Anfragen wertlos).
    tok = w.tokens["teacher_b1"]
    assert tok.get("/api/v1/pages").status_code == 200
    _ok(tok.put(f"/api/v1/pages/{w.b['page']}", json={"title": "Seite B per Token"}))
