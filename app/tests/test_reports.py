"""„Seite melden“ und Sperre einzelner Freigaben.

Abgedeckt:

- **Adresse bleibt:** Kürzel, ``custom_slug`` und Inhalt sind nach Sperren
  und Entsperren unverändert; die Adresse liefert wieder dieselbe Seite.
- Eine Meldung sperrt nicht von selbst.
- Das Formular antwortet immer gleich: unbekannte, fremde oder private
  Adresse, Honigtopf, erreichte Grenze — keine Zeile.
- Höchstens 20 offene Meldungen je Freigabe.
- Gesperrt: 403 mit Hinweisseite, auch für Dateien, Passwort-Abfrage und
  „Eingaben speichern“; andere Freigaben unberührt.
- Keine neue Freigabe für die Seite, solange eine gesperrt ist.
- Lehrkraft: sieht Grund, kann löschen, nicht ändern, nicht entsperren.
- Gruppen: Admin sieht und bearbeitet nur die eigene Gruppe; ohne Recht nichts.
- Reihenfolge: abgelaufen vor gesperrt vor Gruppe offline.
- Mail an die Lehrkraft, Tagesmail, Löschfrist, Ordner-Freigaben.
"""
from __future__ import annotations

import io
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.models import AuditLog, FolderShare, PageShare, ShareReport, User
from app.services import crypto, mail, reports, throttle, throttle_log
from app.services import permissions as perms
from app.services import settings as settings_repo

PW = "melden-test-pw-12345"
HTML = b"<h1>Arbeitsblatt Bruchrechnung</h1>"
PAGES = "http://pages.example.org"


def _prime(c: TestClient) -> None:
    c.get("/healthz")
    token = c.cookies.get("csrftoken")
    if token:
        c.headers.update({"X-CSRF-Token": token})


@pytest.fixture
def login():
    from app.main import app

    opened: list[TestClient] = []

    def _login(email: str) -> TestClient:
        c = TestClient(app, base_url="http://share.example.org")
        c.__enter__()
        opened.append(c)
        _prime(c)
        r = c.post("/api/v1/auth/login", json={"email": email, "password": PW})
        assert r.status_code == 200, r.text
        return c

    yield _login
    for c in opened:
        c.__exit__(None, None, None)


@pytest.fixture
def anon():
    """Besucher:in ohne Sitzung und ohne CSRF-Kopf, auf der App-Adresse."""
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as c:
        yield c


def _user(db, email: str, role: str = "teacher", group_id: int | None = None) -> User:
    u = User(
        email=email,
        first_name=email.split("@")[0].title(),
        last_name="Test",
        password_hash=crypto.hash_password(PW),
        role=role,
        is_active=True,
        group_id=group_id,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _page_with_share(c: TestClient, title="Bruchrechnung", **share) -> tuple[dict, dict]:
    files = {"file": ("index.html", io.BytesIO(HTML), "text/html")}
    r = c.post("/api/v1/pages", files=files, data={"title": title, "is_public": "true"})
    assert r.status_code == 201, r.text
    page = r.json()["data"]
    r = c.post(
        f"/api/v1/pages/{page['id']}/shares",
        json={"name": "Klasse 6c", "is_public": True, **share},
    )
    assert r.status_code == 201, r.text
    return page, r.json()["data"]


def _report(c: TestClient, address: str, **extra):
    data = {"address": address, "reason": "phishing", "text": "Sieht nach Betrug aus.", **extra}
    return c.post("/melden", data=data)


def _rows(db) -> list[ShareReport]:
    db.expire_all()
    return list(db.execute(select(ShareReport).order_by(ShareReport.id)).scalars())


def _err(r) -> str:
    return r.json()["error"]["code"]


@pytest.fixture
def world(client, completed_setup, db, login):
    """Zwei Gruppen; ``client`` ist der Superadmin in A."""
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    a = r.json()["data"]["id"]
    r = client.post("/api/v1/admin/groups", json={"name": "Schule B"})
    assert r.status_code == 201, r.text
    b = r.json()["data"]["id"]
    _user(db, "admin-a@example.com", "admin", a)
    _user(db, "admin-b@example.com", "admin", b)
    _user(db, "lehrkraft-b@example.com", "teacher", b)
    throttle.invalidate()
    teacher = login("lehrkraft-b@example.com")
    page, share = _page_with_share(teacher)
    return {
        "a": a, "b": b, "root": client,
        "admin_a": login("admin-a@example.com"),
        "admin_b": login("admin-b@example.com"),
        "teacher": teacher, "page": page, "share": share,
        "url": f"{PAGES}/p/{share['slug']}",
        "path": f"/p/{share['slug']}",
    }


# --- Formular ----------------------------------------------------------------------


def test_form_is_public_and_prefills(world, anon):
    r = anon.get("/melden")
    assert r.status_code == 200 and 'data-hs="report-form"' in r.text
    r = anon.get(f"/melden?seite={world['share']['slug']}&art=p")
    assert f"/p/{world['share']['slug']}" in r.text
    # Auf der Seiten-Adresse gibt es das Formular nicht.
    from app.main import app

    with TestClient(app, base_url=PAGES) as pages:
        assert pages.get("/melden").status_code == 404
    # Die Anmeldeseite verlinkt das Formular.
    assert 'href="/melden"' in anon.get("/anmelden").text


def test_report_does_not_block_by_itself(world, anon, pages_client, db):
    r = _report(anon, world["url"], contact="eltern@example.org")
    assert r.status_code == 200 and 'data-hs="report-thanks"' in r.text
    rows = _rows(db)
    assert len(rows) == 1
    row = rows[0]
    assert (row.share_kind, row.share_id, row.status) == ("page", world["share"]["id"], "open")
    assert (row.reason, row.contact_email, row.group_id) == ("phishing", "eltern@example.org", world["b"])
    assert row.ip_hash and len(row.ip_hash) == 64
    # Die Seite ist weiter erreichbar.
    assert pages_client.get(world["path"]).status_code == 200
    audit_row = db.execute(select(AuditLog).where(AuditLog.action == "report.created")).scalars().one()
    assert "text" not in audit_row.payload and "contact" not in str(audit_row.payload)


def test_same_answer_and_no_row_for_everything_else(world, anon, db, login):
    teacher = world["teacher"]
    r = teacher.post(
        f"/api/v1/pages/{world['page']['id']}/shares", json={"name": "privat", "is_public": False}
    )
    assert r.status_code == 201, r.text
    private_slug = r.json()["data"]["slug"]
    for address, extra in (
        (f"{PAGES}/p/gibtesnicht", {}),
        ("https://boese.example.com/p/" + world["share"]["slug"], {}),
        (f"{PAGES}/p/{private_slug}", {}),
        ("einfach nur Text", {}),
        ("", {}),
        (world["url"], {"website": "http://spam.example"}),  # Honigtopf
    ):
        r = _report(anon, address, **extra)
        assert r.status_code == 200 and 'data-hs="report-thanks"' in r.text, address
    assert _rows(db) == []
    # Verschiedene Schreibweisen derselben Adresse werden erkannt.
    for address in (world["path"], f"pages.example.org{world['path']}", world["url"] + "/index.html"):
        assert _report(anon, address).status_code == 200
    assert len(_rows(db)) == 3


def test_form_limit_and_cap_per_share(world, anon, db):
    throttle.reset()
    throttle.enabled = True
    try:
        for _ in range(7):
            assert 'data-hs="report-thanks"' in _report(anon, world["url"]).text
        assert len(_rows(db)) == throttle.LIMITS["limit_report_ip"].default == 5
    finally:
        throttle.enabled = False
        throttle.reset()
    # Höchstens 20 offene Meldungen je Freigabe (Grenze je Adresse ist hier aus).
    for _ in range(30):
        _report(anon, world["url"])
    assert len(_rows(db)) == reports.MAX_OPEN_PER_SHARE


# --- Sperren und Adresse ----------------------------------------------------------


def test_block_keeps_the_address_and_unblock_restores_it(world, anon, pages_client, db):
    """Kern der Vorgabe: Adresse, Kürzel und Inhalt sind danach wie vorher."""
    teacher = world["teacher"]
    _page, other = _page_with_share(teacher, "Andere Seite")
    before = pages_client.get(world["path"])
    assert before.status_code == 200
    row = db.get(PageShare, world["share"]["id"])
    snapshot = (row.slug, row.custom_slug, row.is_public, row.deleted_at, row.page_id, row.expires_at)

    _report(anon, world["url"])
    listing = world["admin_b"].get("/api/v1/admin/reports").json()["data"]
    assert listing["open_count"] == 1
    item = listing["items"][0]
    assert (item["count"], item["share"]["title"]) == (1, "Bruchrechnung")
    assert item["items"][0]["text"] == "Sieht nach Betrug aus."

    r = world["admin_b"].post(
        f"/api/v1/admin/reports/{item['id']}/block",
        json={"reason": "Verdacht auf Phishing", "note": "mit Schulleitung besprochen"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["reports_closed"] == 1

    r = pages_client.get(world["path"])
    assert r.status_code == 403 and 'data-hs="share-blocked"' in r.text
    assert "Bruchrechnung" not in r.text and "Phishing" not in r.text
    assert pages_client.get(world["path"] + "/index.html").status_code == 403
    # Die andere Freigabe derselben Lehrkraft ist unberührt.
    assert pages_client.get(f"/p/{other['slug']}").status_code == 200
    # Erledigt: steht unter „done“, nicht mehr unter „open“.
    assert world["admin_b"].get("/api/v1/admin/reports").json()["data"]["items"] == []
    done = world["admin_b"].get("/api/v1/admin/reports?status=done").json()["data"]["items"]
    assert done[0]["share"]["blocked"] is True and done[0]["note"] == "mit Schulleitung besprochen"
    # Eine weitere Meldung zu einer gesperrten Freigabe legt nichts an.
    _report(anon, world["url"])
    assert [x.status for x in _rows(db)] == ["blocked"]

    r = world["admin_b"].post(f"/api/v1/admin/shares/page/{world['share']['id']}/unblock")
    assert r.status_code == 200 and r.json()["data"]["changed"] is True
    after = pages_client.get(world["path"])
    assert after.status_code == 200 and after.content == before.content
    db.expire_all()
    row = db.get(PageShare, world["share"]["id"])
    assert (row.slug, row.custom_slug, row.is_public, row.deleted_at, row.page_id, row.expires_at) == snapshot
    assert (row.blocked_at, row.blocked_by, row.block_reason) == (None, None, None)
    actions = [
        a for (a,) in db.execute(
            select(AuditLog.action).where(AuditLog.action.like("share.%block%")).order_by(AuditLog.id)
        )
    ]
    assert actions == ["share.blocked", "share.unblocked"]


def test_dismiss_leaves_the_page_alone(world, anon, pages_client, db):
    _report(anon, world["url"])
    _report(anon, world["url"], reason="copyright")
    item = world["root"].get("/api/v1/admin/reports").json()["data"]["items"][0]
    assert item["count"] == 2 and len(item["reasons"]) == 2
    r = world["root"].post(f"/api/v1/admin/reports/{item['id']}/dismiss", json={"note": "harmlos"})
    assert r.status_code == 200 and r.json()["data"]["reports_closed"] == 2
    assert {x.status for x in _rows(db)} == {"dismissed"}
    assert pages_client.get(world["path"]).status_code == 200
    assert world["root"].get("/api/v1/admin/reports/summary").json()["data"]["open_count"] == 0


def test_block_without_report_and_validation(world):
    sid = world["share"]["id"]
    r = world["admin_b"].post(f"/api/v1/admin/shares/page/{sid}/block", json={"reason": "  "})
    assert r.status_code == 422
    r = world["admin_b"].post(f"/api/v1/admin/shares/page/{sid}/block", json={"reason": "Test"})
    assert r.status_code == 200, r.text
    assert world["admin_b"].post(f"/api/v1/admin/shares/page/999999/block", json={"reason": "x"}).status_code == 404
    assert world["admin_b"].post(f"/api/v1/admin/shares/page/{sid}/unblock").json()["data"]["changed"] is True
    assert world["admin_b"].post(f"/api/v1/admin/shares/page/{sid}/unblock").json()["data"]["changed"] is False


# --- Lehrkraft ---------------------------------------------------------------------


def test_owner_sees_reason_cannot_edit_or_get_a_new_address(world, pages_client):
    teacher, sid, pid = world["teacher"], world["share"]["id"], world["page"]["id"]
    assert world["root"].post(
        f"/api/v1/admin/shares/page/{sid}/block", json={"reason": "Bitte Rücksprache"}
    ).status_code == 200

    shares = teacher.get(f"/api/v1/pages/{pid}/shares").json()["data"]
    mine = next(s for s in shares if s["id"] == sid)
    assert mine["blocked_at"] and mine["block_reason"] == "Bitte Rücksprache"
    assert mine["slug"] == world["share"]["slug"]

    # Ändern geht nicht — auch nicht „privat schalten und wieder öffentlich“.
    r = teacher.put(f"/api/v1/page-shares/{sid}", json={"name": "umbenannt"})
    assert r.status_code == 409 and _err(r) == "SHARE_BLOCKED"
    r = teacher.put(f"/api/v1/page-shares/{sid}", json={"custom_slug": "neue-adresse"})
    assert r.status_code == 409
    # Keine neue Adresse für dieselbe Seite.
    r = teacher.post(f"/api/v1/pages/{pid}/shares", json={"name": "zweite", "is_public": True})
    assert r.status_code == 409 and _err(r) == "ITEM_BLOCKED"
    # Entsperren darf die Lehrkraft nicht.
    assert teacher.post(f"/api/v1/admin/shares/page/{sid}/unblock").status_code == 403
    # Eine andere Seite bleibt frei.
    _page_with_share(teacher, "Unbeteiligt")

    # Löschen geht — und öffnet trotzdem keine neue Adresse für diese Seite.
    assert teacher.delete(f"/api/v1/page-shares/{sid}").status_code in (200, 204)
    assert sid not in [s["id"] for s in teacher.get(f"/api/v1/pages/{pid}/shares").json()["data"]]
    assert pages_client.get(world["path"]).status_code == 404
    r = teacher.post(f"/api/v1/pages/{pid}/shares", json={"name": "zweite", "is_public": True})
    assert r.status_code == 409 and _err(r) == "ITEM_BLOCKED"
    # Die Administration hebt die Sperre auch jetzt noch auf; dann ist die Seite frei.
    r = world["root"].post(f"/api/v1/admin/shares/page/{sid}/unblock")
    assert r.status_code == 200 and r.json()["data"]["changed"] is True
    r = teacher.post(f"/api/v1/pages/{pid}/shares", json={"name": "zweite", "is_public": True})
    assert r.status_code == 201, r.text


def test_new_shares_work_again_after_unblock(world):
    teacher, sid, pid = world["teacher"], world["share"]["id"], world["page"]["id"]
    world["root"].post(f"/api/v1/admin/shares/page/{sid}/block", json={"reason": "x"})
    world["root"].post(f"/api/v1/admin/shares/page/{sid}/unblock")
    assert teacher.put(f"/api/v1/page-shares/{sid}", json={"name": "wieder frei"}).status_code == 200
    r = teacher.post(f"/api/v1/pages/{pid}/shares", json={"name": "zweite", "is_public": True})
    assert r.status_code == 201, r.text


# --- Gruppen und Rechte -------------------------------------------------------------


def test_group_admins_only_handle_their_own_group(world, anon, db):
    _report(anon, world["url"])
    report_id = _rows(db)[0].id
    sid = world["share"]["id"]

    a = world["admin_a"]
    assert a.get("/api/v1/admin/reports").json()["data"]["items"] == []
    assert a.get("/api/v1/admin/reports/summary").json()["data"]["open_count"] == 0
    assert a.post(f"/api/v1/admin/reports/{report_id}/dismiss", json={}).status_code == 404
    assert a.post(f"/api/v1/admin/reports/{report_id}/block", json={"reason": "x"}).status_code == 404
    # Eine Freigabe der anderen Gruppe sieht aus wie eine, die es nicht gibt
    # (Isolationstest, Befund B-01).
    for path, body in (("block", {"reason": "x"}), ("unblock", None)):
        foreign = a.post(f"/api/v1/admin/shares/page/{sid}/{path}", json=body)
        missing = a.post(f"/api/v1/admin/shares/page/999999/{path}", json=body)
        assert foreign.status_code == missing.status_code == 404
        assert _err(foreign) == _err(missing) == "SHARE_NOT_FOUND"

    # Admin der Gruppe und Superadmin sehen sie; der Superadmin mit Gruppennamen.
    assert len(world["admin_b"].get("/api/v1/admin/reports").json()["data"]["items"]) == 1
    data = world["root"].get("/api/v1/admin/reports").json()["data"]
    assert len(data["items"]) == 1 and "Schule B" in data["group_names"].values()
    # Lehrkräfte und Besucher kommen nicht an die Liste.
    assert world["teacher"].get("/api/v1/admin/reports").status_code == 403
    assert anon.get("/api/v1/admin/reports").status_code == 401

    # Zähler im Menü: nur für die, die es betrifft.
    assert 'data-hs="nav-reports-badge"' in world["admin_b"].get("/admin/meldungen").text
    assert 'data-hs="nav-reports-badge"' not in world["admin_a"].get("/admin/meldungen").text


def test_right_can_be_denied_for_a_group(world, anon, db):
    assert "admin.reports" in perms.deniable_keys()
    r = world["root"].put(
        f"/api/v1/admin/groups/{world['b']}/rules", json={"denied": ["admin.reports"]}
    )
    assert r.status_code == 200, r.text
    assert world["admin_b"].get("/api/v1/admin/reports").status_code == 403
    assert world["admin_b"].get("/admin/meldungen").status_code in (403, 303, 302)
    assert world["root"].get("/api/v1/admin/reports").status_code == 200


# --- Reihenfolge, Eingaben, Ordner ---------------------------------------------------


def test_order_expired_then_blocked_then_group_offline(world, pages_client, db):
    sid = world["share"]["id"]
    world["root"].post(f"/api/v1/admin/shares/page/{sid}/block", json={"reason": "x"})
    world["root"].post(f"/api/v1/admin/groups/{world['b']}/lock", json={"mode": "offline"})
    assert pages_client.get(world["path"]).status_code == 403  # gesperrt vor offline
    share = db.get(PageShare, sid)
    share.expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db.commit()
    assert pages_client.get(world["path"]).status_code == 410  # abgelaufen vor gesperrt


def test_blocked_share_stops_saved_inputs(world, pages_client, db):
    settings_repo.set_value(db, "responses_enabled", True)
    db.commit()
    sid = world["share"]["id"]
    r = world["teacher"].put(f"/api/v1/page-shares/{sid}", json={"responses_mode": "resume"})
    assert r.status_code == 200, r.text
    join = world["path"] + "/_hs/join"
    assert pages_client.post(join, json={}).status_code == 201
    world["root"].post(f"/api/v1/admin/shares/page/{sid}/block", json={"reason": "x"})
    r = pages_client.post(join, json={})
    assert r.status_code == 403 and _err(r) == "SHARE_BLOCKED"


def test_folder_shares_can_be_reported_and_blocked(world, anon, pages_client, db):
    teacher = world["teacher"]
    folder = teacher.post("/api/v1/folders", json={"name": "Klasse 9a"}).json()["data"]
    r = teacher.post(
        f"/api/v1/folders/{folder['id']}/shares", json={"name": "Ordner", "is_public": True}
    )
    assert r.status_code == 201, r.text
    share = r.json()["data"]
    path = f"/f/{share['slug']}"
    page_html = pages_client.get(path)
    assert page_html.status_code == 200
    # Die Ordner-Ansicht verlinkt „Seite melden“ mit der eigenen Adresse.
    assert 'data-hs="report-link"' in page_html.text and f"seite={share['slug']}" in page_html.text

    _report(anon, f"{PAGES}{path}")
    rows = _rows(db)
    assert [(x.share_kind, x.share_id) for x in rows] == [("folder", share["id"])]
    r = world["admin_b"].post(f"/api/v1/admin/reports/{rows[0].id}/block", json={"reason": "x"})
    assert r.status_code == 200, r.text
    assert pages_client.get(path).status_code == 403
    r = teacher.post(f"/api/v1/folders/{folder['id']}/shares", json={"name": "neu", "is_public": True})
    assert r.status_code == 409 and _err(r) == "ITEM_BLOCKED"
    assert teacher.put(f"/api/v1/folder-shares/{share['id']}", json={"name": "y"}).status_code == 409
    # Die Seiten-Freigabe der Lehrkraft ist davon unberührt.
    assert pages_client.get(world["path"]).status_code == 200
    world["admin_b"].post(f"/api/v1/admin/shares/folder/{share['id']}/unblock")
    assert pages_client.get(path).status_code == 200
    assert db.get(FolderShare, share["id"]).slug == share["slug"]


# --- Mail, Tagesmail, Löschfrist -------------------------------------------------------


@pytest.fixture
def outbox(monkeypatch, db):
    box = SimpleNamespace(sent=[])

    class _FakeFastMail:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            box.sent.append(message)

    monkeypatch.setattr(mail, "FastMail", _FakeFastMail)
    for key, value in (
        ("mail_host", "smtp.example.com"), ("mail_port", 25),
        ("mail_from", "noreply@example.com"), ("mail_security", "none"),
        ("mail_configured", True),
    ):
        settings_repo.set_value(db, key, value)
    db.commit()
    return box


def test_owner_gets_a_mail_even_at_the_mail_limit(world, outbox, db):
    for key, value in (("budgets_observe_only", False), ("mail_max_per_day_group", 1)):
        settings_repo.set_value(db, key, value)
    db.commit()
    throttle.invalidate()
    # Die Gruppe hat ihre Tagesgrenze schon verbraucht.
    from app.services import mail_limits

    mail_limits.count("transfer", world["b"], 5)

    r = world["admin_b"].post(
        f"/api/v1/admin/shares/page/{world['share']['id']}/block",
        json={"reason": "Bitte melde dich im Sekretariat."},
    )
    assert r.status_code == 200, r.text
    assert r.json()["data"]["owner_notified"] is True
    assert len(outbox.sent) == 1
    message = outbox.sent[0]
    assert message.recipients == ["lehrkraft-b@example.com"] or [
        str(x) for x in message.recipients
    ] == ["lehrkraft-b@example.com"]
    assert "gesperrt" in message.subject
    body = str(message.body) + str(getattr(message, "alternative_body", ""))
    assert "Bitte melde dich im Sekretariat." in body and world["share"]["slug"] in body
    # Der Link führt zur hervorgehobenen Zeile in der Freigaben-Übersicht.
    assert f"https://share.example.org/freigaben?markiert=page-{world['share']['id']}" in body
    # Erneutes Sperren derselben Freigabe schickt keine zweite Mail.
    world["admin_b"].post(
        f"/api/v1/admin/shares/page/{world['share']['id']}/block", json={"reason": "neu"}
    )
    assert len(outbox.sent) == 1


def test_daily_mail_names_open_reports(world, anon, db):
    assert throttle_log.mail_summary(db) is None
    _report(anon, world["url"])
    summary = throttle_log.mail_summary(db)
    assert summary is not None and summary["open_reports"] == 1
    subject, html, text = throttle_log.render_mail(db, summary)
    assert "gemeldete Freigaben" in subject
    assert "/admin/meldungen" in html and "/admin/meldungen" in text


def test_retention_keeps_open_reports(world, anon, db):
    _report(anon, world["url"])
    _report(anon, world["url"])
    rows = _rows(db)
    rows[0].status = "dismissed"
    rows[0].handled_at = datetime.now(timezone.utc) - timedelta(days=reports.RETENTION_DAYS + 1)
    db.commit()
    later = datetime.now(timezone.utc) + timedelta(days=400)
    assert reports.cleanup(db, datetime.now(timezone.utc)) == 1
    db.commit()
    assert [x.status for x in _rows(db)] == ["open"]
    # Offene Meldungen bleiben, egal wie alt.
    assert reports.cleanup(db, later) == 0


def test_reports_survive_a_group_lock_but_writes_are_paused(world, anon, db):
    """Im Lesemodus kann weiter gemeldet werden; bearbeiten muss der Superadmin."""
    world["root"].post(f"/api/v1/admin/groups/{world['b']}/lock", json={"mode": "readonly"})
    _report(anon, world["url"])
    rows = _rows(db)
    assert len(rows) == 1
    r = world["admin_b"].post(f"/api/v1/admin/reports/{rows[0].id}/dismiss", json={})
    assert r.status_code == 423
    r = world["root"].post(f"/api/v1/admin/reports/{rows[0].id}/dismiss", json={})
    assert r.status_code == 200, r.text
