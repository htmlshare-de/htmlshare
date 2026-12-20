"""Gestaltete Update-Info."""
from __future__ import annotations

import asyncio
import json
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from fastapi_mail.msg import MailMsg
from sqlalchemy.orm import Session

from app import version as version_mod
from app.models import AuditLog
from app.services import mail
from app.services import settings as settings_repo
from app.services import update_mails
from app.services import video_jobs

KI = "0.36.0-ki-assistent"
VIDEO = "0.40.0-videos-umwandeln"
ANSAGE = "0.41.0-updates-mit-ansage"
VERWALTUNG = "0.42.0-aufgeraeumte-verwaltung"
SICHERHEIT = "0.43.0-sicherheit-im-hintergrund"
YOUTUBE = "0.44.0-youtube-teilen"
API = "/api/v1/admin/maintenance/changelog"


def _set(db, key, value):
    settings_repo.set_value(db, key, value)
    db.commit()


def _smtp(db):
    for k, v in (
        ("mail_host", "smtp.example.com"),
        ("mail_port", 25),
        ("mail_from", "noreply@example.com"),
        ("mail_security", "none"),
    ):
        settings_repo.set_value(db, k, v)
    db.commit()


def _mcp_on(db):
    _set(db, "api_tokens_enabled", True)
    _set(db, "mcp_enabled", True)


def _login(client: TestClient, setup: dict) -> None:
    r = client.post("/api/v1/auth/login", json={"email": setup["email"], "password": setup["password"]})
    assert r.status_code == 200
    version = client.get("/api/v1/me/terms").json()["data"]["version"]
    assert client.post("/api/v1/me/accept-terms", json={"version": version}).status_code == 204


@pytest.fixture
def admin(client, completed_setup, db):
    _login(client, completed_setup)
    _mcp_on(db)
    return client


@pytest.fixture
def outbox(monkeypatch):
    box = SimpleNamespace(sent=[])

    class _FakeFastMail:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            # So wie fastapi-mail sie baut (liest dabei die Bilder aus).
            box.sent.append((message, await MailMsg(message)._message("noreply@example.com")))

    monkeypatch.setattr(mail, "FastMail", _FakeFastMail)
    return box


# --- Vorlagen im Repo ------------------------------------------------------------


def test_allowed_switches_are_reported(db):
    """Jeder Name, den ``braucht`` nennen darf, kommt auch aus ``switches()``."""
    assert set(update_mails.SWITCHES) <= set(update_mails.switches(db, None))


def test_every_template_in_repo_follows_the_rules():
    folders = [d for d in update_mails.ROOT.iterdir() if d.is_dir()]
    assert folders, "keine Vorlage im Repo"
    for d in folders:
        assert update_mails.ID_RE.match(d.name), d.name
        meta = json.loads((d / "vorlage.json").read_text(encoding="utf-8"))
        assert {"titel", "betreff", "ab_version", "bilder"} <= set(meta)
        assert update_mails._version_tuple(meta["ab_version"]) > (0, 0, 0)
        assert set(meta.get("braucht", [])) <= set(update_mails.SWITCHES)
        html = (d / "mail.html").read_text(encoding="utf-8")
        assert '{% extends "mail/updates/_rahmen.html" %}' in html
        used = set(re.findall(r"bild\('([a-z0-9_-]+)'\)", html))
        assert used == set(meta["bilder"]), d.name
        total = 0
        for name, filename in meta["bilder"].items():
            path = d / filename
            assert path.suffix.lower() in update_mails.IMAGE_TYPES, filename
            total += path.stat().st_size
        assert total <= update_mails.MAX_IMAGE_BYTES, f"{d.name}: {total} Bytes Bilder"
        # Keine Bilder oder Zählpixel von außen.
        assert not re.search(r"<img[^>]+src=\"https?:", html)


# --- Auswahl ---------------------------------------------------------------------


def test_offered_only_when_version_and_switches_allow(db, completed_setup, monkeypatch):
    _mcp_on(db)
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.36.0")
    assert KI in [t["id"] for t in update_mails.available(db, None)]
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.36.1-dev")
    assert KI in [t["id"] for t in update_mails.available(db, None)]
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.35.9")
    assert KI not in [t["id"] for t in update_mails.available(db, None)]
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.36.0")
    _set(db, "mcp_enabled", False)
    assert KI not in [t["id"] for t in update_mails.available(db, None)]


def test_subject_carries_app_name(db, completed_setup):
    _mcp_on(db)
    _set(db, "app_name", "Schul-Share")
    item = next(t for t in update_mails.available(db, None) if t["id"] == KI)
    assert item["betreff"].startswith("Neu in Schul-Share:")


def test_templates_endpoint(admin, db):
    r = admin.get(f"{API}/templates")
    assert r.status_code == 200, r.text
    ids = [t["id"] for t in r.json()["data"]]
    assert KI in ids
    # Neueste Vorlage zuerst; welche das ist, hängt von der laufenden Version ab.
    assert ids == sorted(ids, key=lambda i: tuple(int(x) for x in i.split("-")[0].split(".")), reverse=True)
    _set(db, "mcp_enabled", False)
    assert KI not in [t["id"] for t in admin.get(f"{API}/templates").json()["data"]]


def test_unknown_or_forbidden_template_is_422(admin, db):
    r = admin.post(f"{API}/preview", json={"subject": "Hallo Welt", "template": "9.9.9-gibt-es-nicht"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "UPDATE_TEMPLATE_UNKNOWN"
    _set(db, "mcp_enabled", False)
    r = admin.post(f"{API}/preview", json={"subject": "Hallo Welt", "template": KI})
    assert r.json()["error"]["code"] == "UPDATE_TEMPLATE_UNKNOWN"
    # Falsche Form fängt schon das Schema ab.
    assert admin.post(f"{API}/preview", json={"subject": "Hallo Welt", "template": "../x"}).status_code == 422


# --- Inhalt und Anpassung ------------------------------------------------------------


def test_preview_has_images_inline_and_link_to_own_instance(admin, db):
    _set(db, "share_host", "share.schule.example")
    r = admin.post(f"{API}/preview", json={"subject": "Neu: KI-Assistent", "template": KI})
    assert r.status_code == 200, r.text
    html = r.json()["data"]["html"]
    assert 'src="data:image/jpeg;base64,' in html
    assert "cid:" not in html
    assert 'href="https://share.schule.example/einstellungen#ki-assistenten"' in html
    assert "Warum sich das lohnt" in html
    assert "Neu: KI-Assistent" in html  # Betreff im <title>
    assert r.json()["data"]["recipient_count"] >= 1


def test_blocks_follow_switches(db, completed_setup):
    _mcp_on(db)
    _set(db, "video_enabled", True)
    _set(db, "links_enabled", True)
    html = update_mails.render(db, KI, "x", None, preview=True).html
    assert "Videos" in html and "Linksammlung" in html
    _set(db, "video_enabled", False)
    _set(db, "links_enabled", False)
    html = update_mails.render(db, KI, "x", None, preview=True).html
    assert "Videos" not in html and "Linksammlung" not in html
    assert "Als PDF speichern" in html
    # Feedback-Zeile nur, wenn Feedback an ist und eine Adresse hat.
    assert "Knopf „Feedback“" not in html
    _set(db, "feedback_enabled", True)
    _set(db, "feedback_recipient", "kontakt@example.org")
    assert "Knopf „Feedback“" in update_mails.render(db, KI, "x", None, preview=True).html


def test_blocks_use_values_of_the_group(db, completed_setup):
    from app.models import Group, GroupSetting

    _mcp_on(db)
    _set(db, "groups_enabled", True)
    _set(db, "links_enabled", False)
    g = Group(name="Schule B", slug="schule-b")
    db.add(g)
    db.commit()
    db.add(GroupSetting(group_id=g.id, key="links_enabled", value={"v": True}))
    db.commit()
    assert "Linksammlung" not in update_mails.render(db, KI, "x", None, preview=True).html
    assert "Linksammlung" in update_mails.render(db, KI, "x", g.id, preview=True).html


# --- Vorlage 0.40.0: Videos umwandeln ------------------------------------------------


def _convert_on(db, monkeypatch):
    _set(db, "video_enabled", True)
    _set(db, "video_convert_enabled", True)
    monkeypatch.setattr(video_jobs, "configured", lambda: True)


def _ids(db, group=None):
    return [t["id"] for t in update_mails.available(db, group)]


def test_video_template_only_where_conversion_runs(db, completed_setup, monkeypatch):
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.40.0")
    assert VIDEO not in _ids(db)
    _set(db, "video_enabled", True)
    _set(db, "video_convert_enabled", True)
    # Schalter an, aber kein Umwandlungsdienst eingerichtet: nicht anbieten.
    monkeypatch.setattr(video_jobs, "configured", lambda: False)
    assert VIDEO not in _ids(db)
    monkeypatch.setattr(video_jobs, "configured", lambda: True)
    assert VIDEO in _ids(db)
    # Umwandlung hängt an Videos.
    _set(db, "video_enabled", False)
    assert VIDEO not in _ids(db)
    _set(db, "video_enabled", True)
    _set(db, "video_convert_enabled", False)
    assert VIDEO not in _ids(db)
    _set(db, "video_convert_enabled", True)
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.39.9")
    assert VIDEO not in _ids(db)


def test_video_template_follows_group_switch(db, completed_setup, monkeypatch):
    from app.models import Group, GroupSetting

    monkeypatch.setattr(video_jobs, "configured", lambda: True)
    _set(db, "groups_enabled", True)
    _set(db, "video_enabled", True)
    _set(db, "video_convert_enabled", False)
    g = Group(name="Schule B", slug="schule-b")
    db.add(g)
    db.commit()
    db.add(GroupSetting(group_id=g.id, key="video_convert_enabled", value={"v": True}))
    db.commit()
    assert VIDEO not in _ids(db)
    assert VIDEO in _ids(db, g.id)


def test_video_template_content(db, completed_setup, monkeypatch):
    _convert_on(db, monkeypatch)
    _set(db, "share_host", "share.schule.example")
    _set(db, "app_name", "Schul-Share")
    item = next(t for t in update_mails.available(db, None) if t["id"] == VIDEO)
    assert item["betreff"] == "Neu in Schul-Share: Videos direkt vom iPad hochladen"
    html = update_mails.render(db, VIDEO, "x", None, preview=True).html
    assert 'src="data:image/jpeg;base64,' in html
    assert 'href="https://share.schule.example/dashboard"' in html
    assert "Warum sich das lohnt" in html and "In drei Schritten zum Video" in html
    assert "Ort und Gerät bleiben privat" in html
    assert "Schul-Share ist jetzt quelloffen" in html
    # Die KI-Zeile nur mit KI-Zugang.
    assert "Mit dem KI-Assistenten" not in html
    _mcp_on(db)
    assert "Mit dem KI-Assistenten" in update_mails.render(db, VIDEO, "x", None, preview=True).html


def test_video_template_embeds_image_as_cid(db, completed_setup, monkeypatch):
    _convert_on(db, monkeypatch)
    _set(db, "share_host", "share.schule.example")
    rendered = update_mails.render(db, VIDEO, "x", None, preview=False)
    assert [a.cid for a in rendered.inline] == [f"dialog.{VIDEO}@share.schule.example"]
    assert rendered.inline[0].content_type == "image/jpeg"
    assert f'src="cid:dialog.{VIDEO}@share.schule.example"' in rendered.html
    assert "data:image" not in rendered.html


# --- Vorlage 0.41.0: Updates mit Ansage ---------------------------------------------


def _auto_on(db):
    _set(db, "updates_ui_enabled", True)
    _set(db, "auto_update_enabled", True)


def test_ansage_template_offered_everywhere_from_0_41(db, completed_setup, monkeypatch):
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.40.9")
    assert ANSAGE not in _ids(db)
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.41.0")
    ids = _ids(db)
    assert ids[0] == ANSAGE  # neueste zuerst, also vorausgewählt


def test_ansage_switch_needs_updates_and_schedule(db, completed_setup):
    assert update_mails.switches(db, None)["auto_update"] is False
    _set(db, "auto_update_enabled", True)
    assert update_mails.switches(db, None)["auto_update"] is False  # Updates-Karte aus
    _set(db, "updates_ui_enabled", True)
    assert update_mails.switches(db, None)["auto_update"] is True


def test_ansage_template_content(db, completed_setup, monkeypatch):
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.41.0")
    _set(db, "share_host", "share.schule.example")
    _set(db, "app_name", "Schul-Share")
    item = next(t for t in update_mails.available(db, None) if t["id"] == ANSAGE)
    assert item["betreff"] == "Neu in Schul-Share: Updates mit Ansage"
    html = update_mails.render(db, ANSAGE, "x", None, preview=True).html
    assert 'src="data:image/jpeg;base64,' in html
    assert 'href="https://share.schule.example/dashboard"' in html
    assert "Vorher Bescheid" in html and "Nur kurz weg" in html and "Vorher gesichert" in html
    assert "Schul-Share ist dann ein paar Minuten nicht erreichbar" in html
    assert "Kleinere Verbesserungen und Fehlerbehebungen" in html
    # Ohne Zeitplan und ohne Umwandlung fehlen die Blöcke dazu.
    assert "Feste Zeiten" not in html and "Ehrlicher Video-Hinweis" not in html
    _auto_on(db)
    _convert_on(db, monkeypatch)
    html = update_mails.render(db, ANSAGE, "x", None, preview=True).html
    assert "Feste Zeiten" in html and "Einen Tag vorher Bescheid" in html
    assert "Ehrlicher Video-Hinweis" in html


def test_verwaltung_template_from_0_42(db, completed_setup, monkeypatch):
    """0.42.0: kurze Mail ohne Bild, ab 0.42.0 überall angeboten und vorausgewählt."""
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.41.9")
    assert VERWALTUNG not in _ids(db)
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.42.0")
    assert _ids(db)[0] == VERWALTUNG
    _set(db, "share_host", "share.schule.example")
    _set(db, "app_name", "Schul-Share")
    item = next(t for t in update_mails.available(db, None) if t["id"] == VERWALTUNG)
    assert item["betreff"] == "Neu in Schul-Share: aufgeräumte Verwaltung"
    html = update_mails.render(db, VERWALTUNG, "x", None, preview=True).html
    assert "Für dich ändert sich nichts" in html
    assert "Wer Schul-Share an eurer Schule betreut" in html
    assert 'href="https://share.schule.example/dashboard"' in html
    assert "data:image" not in html  # ohne Bild



def test_sicherheit_template_from_0_43(db, completed_setup, monkeypatch):
    """0.43.0: kurze Mail ohne Bild, ab 0.43.0 angeboten und vorausgewählt."""
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.42.0")
    assert SICHERHEIT not in _ids(db)
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.43.0")
    assert _ids(db)[0] == SICHERHEIT
    _set(db, "share_host", "share.schule.example")
    _set(db, "app_name", "Schul-Share")
    item = next(t for t in update_mails.available(db, None) if t["id"] == SICHERHEIT)
    assert item["betreff"] == "Neu in Schul-Share: mehr Sicherheit im Hintergrund"
    html = update_mails.render(db, SICHERHEIT, "x", None, preview=True).html
    assert "Für dich ändert sich nichts" in html
    assert "zählt Schul-Share jede einzelne mit" in html
    assert "Schul-Share prüft bei jedem Start seine Einstellungen" in html
    assert 'href="https://share.schule.example/dashboard"' in html
    assert "data:image" not in html

def test_youtube_template_only_where_youtube_is_on(db, completed_setup, monkeypatch):
    """0.44.0: nur mit YouTube-Schalter, Bild als Anhang, Offline-Kasten und
    Hinweis auf die Nutzungsbedingungen nur, wo sie stimmen."""
    from app.services import legal, ytfetch

    monkeypatch.setattr(version_mod, "APP_VERSION", "0.44.0")
    assert YOUTUBE not in _ids(db)
    _set(db, "youtube_enabled", True)
    assert _ids(db)[0] == YOUTUBE
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.43.0")
    assert YOUTUBE not in _ids(db)
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.44.0")

    _set(db, "share_host", "share.schule.example")
    _set(db, "app_name", "Schul-Share")
    item = next(t for t in update_mails.available(db, None) if t["id"] == YOUTUBE)
    assert item["betreff"] == "Neu in Schul-Share: YouTube-Videos datenschutzfreundlich teilen"
    html = update_mails.render(db, YOUTUBE, "x", None, preview=True).html
    assert "YouTube lädt erst, wenn sie auf „Abspielen“ klicken" in html
    assert "Nur den Ausschnitt zeigen" in html
    assert 'href="https://share.schule.example/dashboard"' in html
    assert "data:image/jpeg" in html  # Vorschau mit eingebettetem Bild
    assert "Offline vorhalten" not in html  # Offline-Kopie aus
    # Noch keine Nutzungsbedingungen gespeichert: Vorlage kommt, Hinweis passt.
    assert "Nutzungsbedingungen ergänzt" in html

    sent = update_mails.render(db, YOUTUBE, "x", None, preview=False)
    assert [a.cid for a in sent.inline] and "cid:" in sent.html

    # Offline-Kasten nur mit Schalter, Abrufdienst und Umwandlung.
    _set(db, "youtube_offline_enabled", True)
    monkeypatch.setattr(video_jobs, "configured", lambda: True)
    monkeypatch.setattr(ytfetch, "configured", lambda: False)
    assert "Offline vorhalten" not in update_mails.render(
        db, YOUTUBE, "x", None, preview=True
    ).html
    monkeypatch.setattr(ytfetch, "configured", lambda: True)
    html = update_mails.render(db, YOUTUBE, "x", None, preview=True).html
    assert "Offline vorhalten" in html and "Für die Rechte bist du selbst verantwortlich" in html

    # Angepasste Nutzungsbedingungen: kein Versprechen über § 2.
    _set(db, "terms_text", "Hausordnung der Schule")
    assert "Nutzungsbedingungen ergänzt" not in update_mails.render(
        db, YOUTUBE, "x", None, preview=True
    ).html
    _set(db, "terms_text", legal.DEFAULT_TERMS_TEXT)
    assert update_mails.switches(db, None)["terms_template"] is True


def test_ansage_template_embeds_image_as_cid(db, completed_setup, monkeypatch):
    monkeypatch.setattr(version_mod, "APP_VERSION", "0.41.0")
    _set(db, "share_host", "share.schule.example")
    rendered = update_mails.render(db, ANSAGE, "x", None, preview=False)
    assert [a.cid for a in rendered.inline] == [f"banner.{ANSAGE}@share.schule.example"]
    assert "data:image" not in rendered.html


# --- MIME ----------------------------------------------------------------------


def test_test_mail_embeds_images_as_cid(admin, db, outbox):
    _smtp(db)
    _set(db, "share_host", "share.schule.example")
    r = admin.post(f"{API}/test", json={"subject": "Neu: KI-Assistent", "template": KI})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["sent"] is True
    _, mime = outbox.sent[-1]
    assert mime.get_content_type() == "multipart/related"
    parts = list(mime.walk())
    html_part = next(p for p in parts if p.get_content_type() == "text/html")
    image = next(p for p in parts if p.get_content_type() == "image/jpeg")
    cid = image["Content-ID"].strip("<>")
    assert cid == f"chat.{KI}@share.schule.example"
    assert image["Content-Disposition"].startswith("inline")
    body = html_part.get_payload(decode=True).decode("utf-8")
    assert f'src="cid:{cid}"' in body
    assert "data:image" not in body
    audit = db.query(AuditLog).filter(AuditLog.action == "changelog.broadcast_test").one()
    assert audit.payload["template"] == KI


def test_send_with_template_embeds_images_and_records_template(admin, db, outbox):
    _smtp(db)
    r = admin.post(f"{API}/send", json={"subject": "Neu: KI-Assistent", "template": KI})
    assert r.status_code == 200, r.text
    assert r.json()["data"]["accepted"] is True
    message, mime = outbox.sent[-1]
    assert message.bcc and mime.get_content_type() == "multipart/related"
    assert any(p.get_content_type() == "image/jpeg" for p in mime.walk())
    last = admin.get(f"{API}/status").json()["data"]["last"]
    assert last["template"] == KI and last["sent_count"] >= 1
    started = db.query(AuditLog).filter(AuditLog.action == "changelog.broadcast_started").one()
    assert started.payload["template"] == KI


def test_free_text_stays_as_before(admin, db, outbox):
    _smtp(db)
    r = admin.post(f"{API}/preview", json={"subject": "Neue Funktionen", "body": "KI & Verbindungen"})
    data = r.json()["data"]
    assert "KI &amp; Verbindungen" in data["html"]
    assert "KI & Verbindungen" in data["text"] and "&amp;" not in data["text"]
    admin.post(f"{API}/send", json={"subject": "Neue Funktionen", "body": "Eine Zeile"})
    _, mime = outbox.sent[-1]
    # Wie bisher: kein multipart/related, keine Bilder (fastapi-mail packt in multipart/mixed).
    assert mime.get_content_type() == "multipart/mixed"
    assert not [p for p in mime.walk() if p.get_content_maintype() == "image"]
    assert admin.get(f"{API}/status").json()["data"]["last"]["template"] is None
    # Ohne Vorlage bleibt der Text Pflicht.
    assert admin.post(f"{API}/preview", json={"subject": "Neue Funktionen", "body": ""}).status_code == 422


def test_broadcast_retry_rebuilds_images(db, completed_setup, monkeypatch):
    """Nach einem Fehlversuch geht die Mail mit Bildern erneut vollständig raus."""
    _smtp(db)
    _mcp_on(db)
    built = []

    class _Flaky:
        def __init__(self, config):
            pass

        async def send_message(self, message):
            mime = await MailMsg(message)._message("noreply@example.com")
            built.append(mime)
            if len(built) == 1:
                raise OSError("kurz weg")

    async def _no_sleep(*_a, **_k):
        return None

    monkeypatch.setattr(mail, "FastMail", _Flaky)
    monkeypatch.setattr(mail._asyncio, "sleep", _no_sleep)
    rendered = update_mails.render(db, KI, "x", None, preview=False)
    result = asyncio.run(mail.send_broadcast(
        db, subject="x", recipients=["a@example.com"], body_html=rendered.html,
        inline=rendered.inline,
    ))
    assert result["sent"] == 1
    images = [p for p in built[-1].walk() if p.get_content_type() == "image/jpeg"]
    assert images and images[0].get_payload(decode=True)


def test_inline_needs_cid_and_no_text_body(db):
    _smtp(db)
    with pytest.raises(ValueError):
        asyncio.run(mail.send(
            db, subject="x", recipients=["a@example.com"], body_html="<p>x</p>",
            kind="system", inline=[mail.Attachment("a.png", "image/png", b"x")],
        ))
    with pytest.raises(ValueError):
        asyncio.run(mail.send(
            db, subject="x", recipients=["a@example.com"], body_html="<p>x</p>",
            body_text="x", kind="system",
            inline=[mail.Attachment("a.png", "image/png", b"x", cid="a@b")],
        ))


# --- Oberfläche ------------------------------------------------------------------


def test_admin_page_offers_template_choice(admin):
    html = admin.get("/admin/mitteilungen").text
    assert 'data-hs="changelog-template"' in html
    assert 'data-hs="changelog-body"' in html
    assert "/api/v1/admin/maintenance/changelog/templates" in html


def test_consent_page_names_new_menu():
    from pathlib import Path

    text = (Path(__file__).resolve().parent.parent / "templates" / "auth" / "oauth_consent.html").read_text(encoding="utf-8")
    assert '<a href="/einstellungen">KI &amp; Verbindungen</a>' in text
    assert ">Einstellungen</a>" not in text


def test_session_is_left_clean(db: Session, completed_setup):
    """render() liest Gruppenwerte nur vorübergehend."""
    from app.services import group_settings

    _mcp_on(db)
    update_mails.render(db, KI, "x", None, preview=True)
    assert group_settings.INFO_KEY not in db.info


# --- Pflicht: jede Version bekommt eine Update-Info ---------------------------------


def _changelog_versions() -> list[tuple[int, int, int]]:
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
    if not path.is_file():
        pytest.skip("CHANGELOG.md liegt nicht im Image; der Test läuft im Repo (CI).")
    found = re.findall(r"^## \[(\d+)\.(\d+)\.(\d+)\]", path.read_text(encoding="utf-8"), re.M)
    return [tuple(int(x) for x in v) for v in found]


def test_newest_release_has_update_mail():
    """Jede Version bekommt eine gestaltete Update-Info, auch reine Fehlerbehebungen.

    Der Release-PR benennt ``## [Unreleased]`` in ``## [X.Y.Z]`` um; ab dann
    muss es eine Vorlage ``app/templates/mail/updates/X.Y.Z-<name>/`` mit
    ``"ab_version": "X.Y.Z"`` geben, sonst ist der PR rot.
    """
    versions = _changelog_versions()
    assert versions, "CHANGELOG.md nennt keine Version"
    newest = max(versions)
    ids = [t.id for t in update_mails.all_templates() if t.since == newest]
    label = ".".join(map(str, newest))
    assert ids, (
        f"Für {label} fehlt die Update-Info. Lege app/templates/mail/updates/"
        f"{label}-<name>/ mit vorlage.json (ab_version {label}) und mail.html an "
        "(siehe docs/release.md, „Update-Info“)."
    )
    assert all(i.startswith(label + "-") for i in ids)
