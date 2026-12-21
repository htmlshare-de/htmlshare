"""Rollenbezogene Hilfe (services/help.py, routers/help.py, docs/hilfe).

- Hilfe-Menü zeigt die neuen Einträge; Lehrkräfte sehen nur ihren Bereich
- „Hilfe zu dieser Seite“ führt zur passenden Seite, sonst zur Übersicht
- Alle Verweise und Bilder in den Hilfeseiten zeigen auf Vorhandenes
- ``hilfe-index.json`` passt zum Frontmatter
- Öffentliches Video: nur mit Schalter, nie für den Admin-Bereich
"""
from __future__ import annotations

import json
import re

import pytest

from app.services import help as help_svc
from app.services import settings as settings_repo


def _hrefs(html: str) -> list[str]:
    return re.findall(r'(?:href|src)="([^"]+)"', html)


def test_menu_shows_help_entries(client, completed_setup):
    html = client.get("/dashboard").text
    assert 'data-hs="nav-hilfe-seite"' in html
    assert 'href="/hilfe/zu?pfad=/dashboard"' in html
    assert 'href="/hilfe/themen"' in html
    assert 'href="/hilfe/neu"' in html


def test_help_menu_has_four_entries(client, completed_setup):
    """Vier Einträge: Hilfe zu dieser Seite, Alle Hilfethemen, Rundgang, Was ist neu?.

    „Neuigkeiten“ und „Anleitung als Text“ standen früher zusätzlich im Menü;
    sie sind über die Hilfethemen erreichbar.
    """
    html = client.get("/dashboard").text
    start = html.index('data-tour="help"')
    menu = html[start : html.index("</ul>", start)]
    assert menu.count('class="dropdown-item') >= 4
    for marker in ('data-hs="nav-hilfe-seite"', 'data-hs="nav-hilfe-themen"',
                   'data-tour-start="full"', 'data-hs="nav-hilfe-neu"'):
        assert marker in menu
    assert "Was ist neu?" in menu
    assert "Anleitung als Text" not in menu and "Neuigkeiten" not in menu
    assert 'href="/hilfe"' not in menu and 'data-tour-start="new"' not in menu
    # Die alten Seiten gibt es weiter, erreichbar über die Hilfethemen.
    themen = client.get("/hilfe/themen").text
    assert 'href="/hilfe/neu"' in themen and 'data-hs="hilfe-kurzueberblick"' in themen
    assert client.get("/hilfe").status_code == 200
    assert "Was ist neu?" in client.get("/hilfe/neu").text


def test_teacher_sees_only_own_area(client, make_teacher):
    teacher, _ = make_teacher()
    html = teacher.get("/hilfe/themen").text
    assert 'data-hs="hilfe-bereich-lehrkraefte"' in html
    assert 'data-hs="hilfe-bereich-admin"' not in html
    assert "/hilfe/themen/admin/" not in html
    assert 'data-hs="nav-hilfe-themen"' in html
    # Der Admin-Bereich antwortet wie eine unbekannte Seite.
    admin_page = help_svc.pages_in("admin")[0]
    assert teacher.get(admin_page.url).status_code == 404
    assert teacher.get("/hilfe/videos/admin.mp4").status_code == 404


def test_admin_sees_both_areas(client, completed_setup):
    html = client.get("/hilfe/themen").text
    assert 'data-hs="hilfe-bereich-lehrkraefte"' in html
    assert 'data-hs="hilfe-bereich-admin"' in html
    for area in help_svc.AREAS:
        page = help_svc.pages_in(area)[0]
        r = client.get(page.url)
        assert r.status_code == 200
        assert page.title in r.text


def test_help_needs_login(client, completed_setup):
    client.post("/api/v1/auth/logout")
    client.cookies.clear()
    for url in ("/hilfe/themen", "/hilfe/neu", "/hilfe/zu?pfad=/dashboard"):
        r = client.get(url, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/"
    page = help_svc.pages_in("lehrkraefte")[0]
    assert client.get(page.url, follow_redirects=False).status_code == 303
    assert client.get("/hilfe/bilder/lehrkraefte/x.png").status_code == 404


def test_help_for_route(client, make_teacher):
    teacher, _ = make_teacher()
    # Lehrkraft: /dashboard → Schnellstart; unbekannte Adresse → Übersicht.
    r = teacher.get("/hilfe/zu?pfad=/dashboard", follow_redirects=False)
    assert r.headers["location"] == "/hilfe/themen/lehrkraefte/schnellstart"
    r = teacher.get("/hilfe/zu?pfad=/gibt-es-nicht", follow_redirects=False)
    assert r.headers["location"] == "/hilfe/themen"
    # Admin-Routen kennt die Lehrkraft nicht, der Admin schon.
    r = teacher.get("/hilfe/zu?pfad=/admin/users", follow_redirects=False)
    assert r.headers["location"] == "/hilfe/themen"
    r = client.get("/hilfe/zu?pfad=/admin/users", follow_redirects=False)
    assert r.headers["location"].startswith("/hilfe/themen/admin/")
    # Routen mit Platzhalter.
    assert help_svc.page_for_route("/ergebnisse/17", ("lehrkraefte",)) is not None


def test_every_area_has_required_pages():
    for area in help_svc.AREAS:
        slugs = {p.slug for p in help_svc.pages_in(area)}
        assert "haeufige-fragen" in slugs, area
        assert len(slugs) >= 5, area
    assert help_svc.get_page("lehrkraefte", "schnellstart") is not None


def test_links_and_images_resolve():
    """Jeder interne Verweis zeigt auf eine vorhandene Seite, jedes Bild liegt vor."""
    pages = [p for a in help_svc.AREAS for p in help_svc.pages_in(a)]
    assert pages
    problems = []
    for page in pages:
        for target in _hrefs(page.html):
            path = target.split("#", 1)[0]
            if re.match(r"^(https?:|mailto:)", target) or not path:
                continue
            m = re.match(r"^/hilfe/themen/([a-z]+)/([a-z0-9-]+)$", path)
            if m:
                if help_svc.get_page(m.group(1), m.group(2)) is None:
                    problems.append(f"{page.area}/{page.slug}: {target}")
                elif page.area == "lehrkraefte" and m.group(1) == "admin":
                    problems.append(f"{page.area}/{page.slug}: Verweis in den Admin-Bereich {target}")
                continue
            m = re.match(r"^/hilfe/bilder/([a-z]+)/([a-z0-9.-]+)$", path)
            if m:
                if help_svc.media_path("bilder", m.group(1), m.group(2)) is None:
                    problems.append(f"{page.area}/{page.slug}: Bild fehlt {target}")
                continue
            if path in ("/hilfe/themen", "/hilfe/neu", "/hilfe", "/hilfe/ki-prompt"):
                continue
            if path.startswith("/"):
                continue  # Verweis in die App (z. B. /profil)
            problems.append(f"{page.area}/{page.slug}: unbekannter Verweis {target}")
    assert not problems, "\n".join(problems)


def test_images_have_alt_text():
    for area in help_svc.AREAS:
        for page in help_svc.pages_in(area):
            for tag in re.findall(r"<img[^>]*>", page.html):
                alt = re.search(r'alt="([^"]*)"', tag)
                assert alt and len(alt.group(1)) >= 10, f"{area}/{page.slug}: {tag}"


def test_index_file_matches_frontmatter():
    stored = json.loads((help_svc.HELP_DIR / "hilfe-index.json").read_text(encoding="utf-8"))
    assert stored == help_svc.build_index()
    for area, routes in stored.items():
        for slug in routes.values():
            assert help_svc.get_page(area, slug) is not None


def test_news_only_own_area(client, make_teacher):
    teacher, _ = make_teacher()
    assert teacher.get("/hilfe/neu").status_code == 200
    names = {name for _, parts in help_svc.news_for(("lehrkraefte",)) for name, _ in parts}
    assert names <= {"Lehrkräfte"}
    assert help_svc.news_for(("lehrkraefte", "admin"))


def test_public_video_follows_switch(client, db, completed_setup, tmp_path, monkeypatch):
    # Eigener Ordner mit Platzhalter-Dateien: Der Test hängt nicht an den
    # echten Videos.
    videos = tmp_path / "videos"
    videos.mkdir()
    for name in ("lehrkraefte.mp4", "admin.mp4"):
        (videos / name).write_bytes(b"0123456789")
    monkeypatch.setattr(help_svc, "HELP_DIR", tmp_path)

    client.post("/api/v1/auth/logout")
    anon = client
    anon.cookies.clear()
    assert anon.get("/info/video/lehrkraefte").status_code == 404
    assert anon.get("/info/video/lehrkraefte/datei/lehrkraefte.mp4").status_code == 404

    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    r = anon.get("/info/video/lehrkraefte")
    assert r.status_code == 200
    assert "/info/video/lehrkraefte/datei/lehrkraefte.mp4" in r.text
    assert "_nav" not in r.text and "/admin/" not in r.text
    r = anon.get("/info/video/lehrkraefte/datei/lehrkraefte.mp4", headers={"Range": "bytes=2-5"})
    assert r.status_code == 206 and r.content == b"2345"
    # Das Admin-Video bleibt hinter der Anmeldung, auch über fremde Pfade.
    assert anon.get("/info/video/admin").status_code == 404
    assert anon.get("/info/video/lehrkraefte/datei/admin.mp4").status_code == 404
    assert anon.get("/hilfe/videos/lehrkraefte.mp4").status_code == 404


def test_help_video_switch_in_settings(client, completed_setup):
    r = client.get("/api/v1/admin/settings")
    assert r.json()["data"]["help_video_public"] is False
    r = client.put("/api/v1/admin/settings", json={"help_video_public": True})
    assert r.status_code == 204, r.text
    assert client.get("/api/v1/admin/settings").json()["data"]["help_video_public"] is True


@pytest.mark.parametrize(
    "target, expected",
    [
        ("freigaben.md", "/hilfe/themen/lehrkraefte/freigaben"),
        ("freigaben.md#qr", "/hilfe/themen/lehrkraefte/freigaben#qr"),
        ("../admin/benutzer.md", "/hilfe/themen/admin/benutzer"),
        ("../bilder/lehrkraefte/freigaben-1.png", "/hilfe/bilder/lehrkraefte/freigaben-1.png"),
        ("index.md", "/hilfe/themen#lehrkraefte"),
        ("https://example.org/x", "https://example.org/x"),
        ("/profil", "/profil"),
    ],
)
def test_relative_links_are_rewritten(target, expected):
    assert help_svc._resolve("lehrkraefte", target) == expected


def _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte", "lehrkraefte-ki", "admin")):
    videos = tmp_path / "videos"
    videos.mkdir()
    for name in names:
        (videos / f"{name}.mp4").write_bytes(b"0123456789")
    monkeypatch.setattr(help_svc, "HELP_DIR", tmp_path)


def test_second_teacher_video_in_overview_and_on_ki_page(client, make_teacher, tmp_path, monkeypatch):
    """„Seite mit KI bauen“: Karte in der Übersicht und oben auf der Seite „KI“."""
    _fake_videos(tmp_path, monkeypatch)
    teacher, _ = make_teacher()
    html = teacher.get("/hilfe/themen").text
    assert 'data-hs="hilfe-video-lehrkraefte"' in html
    assert 'data-hs="hilfe-video-lehrkraefte-ki"' in html
    assert "Video: Seite mit KI bauen" in html
    assert html.index("hilfe-video-lehrkraefte\"") < html.index("hilfe-video-lehrkraefte-ki\"")
    assert 'data-hs="hilfe-video-admin"' not in html
    # Der Schalter ist aus: kein öffentlicher Link.
    assert "/info/video/" not in html

    page = teacher.get("/hilfe/themen/lehrkraefte/ki").text
    assert 'data-hs="hilfe-seite-video"' in page
    assert 'src="/hilfe/videos/lehrkraefte-ki.mp4"' in page
    # Andere Seiten zeigen kein Video.
    assert 'data-hs="hilfe-seite-video"' not in teacher.get("/hilfe/themen/lehrkraefte/schnellstart").text

    assert teacher.get("/hilfe/videos/lehrkraefte-ki.mp4").status_code == 200
    assert teacher.get("/hilfe/videos/admin.mp4").status_code == 404
    assert teacher.get("/hilfe/videos/gibt-es-nicht.mp4").status_code == 404


def test_third_teacher_video_on_folders_page(client, make_teacher, tmp_path, monkeypatch):
    """„Mit KI sortieren und aufräumen“: Karte in der Übersicht, oben auf „Ordner und Tags“."""
    _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte", "lehrkraefte-ki", "lehrkraefte-ki-aufraeumen"))
    teacher, _ = make_teacher()
    html = teacher.get("/hilfe/themen").text
    assert 'data-hs="hilfe-video-lehrkraefte-ki-aufraeumen"' in html
    assert "Video: Mit KI sortieren und aufräumen" in html
    page = teacher.get("/hilfe/themen/lehrkraefte/ordner-und-tags").text
    assert 'src="/hilfe/videos/lehrkraefte-ki-aufraeumen.mp4"' in page
    # Die Seite „KI“ behält ihr eigenes Video.
    assert 'src="/hilfe/videos/lehrkraefte-ki.mp4"' in teacher.get("/hilfe/themen/lehrkraefte/ki").text
    assert any(v["name"] == "lehrkraefte-ki-aufraeumen" for v in help_svc.public_videos())


def test_ai_voice_note_only_on_the_spoken_video(client, db, completed_setup, make_teacher, tmp_path, monkeypatch):
    """Unter dem gesprochenen Video steht „KI-generiert“; die Sprachstücke liefert die App nicht aus."""
    _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte", "lehrkraefte-ki", "lehrkraefte-ki-aufraeumen"))
    sprache = tmp_path / "videos" / "sprache"
    sprache.mkdir()
    (sprache / "0123456789abcdef.mp3").write_bytes(b"0123456789")
    (tmp_path / "videos" / "0123456789abcdef.mp3").write_bytes(b"0123456789")
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    teacher, _ = make_teacher()

    html = teacher.get("/hilfe/themen").text
    assert html.count('data-hs="video-ki-stimme"') == 1
    # Der Hinweis steht in der Karte des gesprochenen Videos, also nach deren Anfang.
    assert html.index('data-hs="hilfe-video-lehrkraefte-ki-aufraeumen"') < html.index('data-hs="video-ki-stimme"')
    assert "Die Sprecherstimme ist KI-generiert." in html
    assert 'data-hs="video-ki-stimme"' in teacher.get("/hilfe/themen/lehrkraefte/ordner-und-tags").text
    assert 'data-hs="video-ki-stimme"' not in teacher.get("/hilfe/themen/lehrkraefte/ki").text
    assert 'data-hs="video-ki-stimme"' in teacher.get("/info/video/lehrkraefte-ki-aufraeumen").text
    assert 'data-hs="video-ki-stimme"' not in teacher.get("/info/video/lehrkraefte-ki").text

    for url in (
        "/hilfe/videos/sprache/0123456789abcdef.mp3",
        "/hilfe/videos/0123456789abcdef.mp3",
        "/info/video/lehrkraefte-ki-aufraeumen/datei/0123456789abcdef.mp3",
        "/info/video/lehrkraefte-ki-aufraeumen/datei/sprache/0123456789abcdef.mp3",
    ):
        assert teacher.get(url).status_code == 404, url


def test_missing_video_file_hides_the_card(client, make_teacher, tmp_path, monkeypatch):
    _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte",))
    teacher, _ = make_teacher()
    assert 'data-hs="hilfe-video-lehrkraefte-ki"' not in teacher.get("/hilfe/themen").text
    assert 'data-hs="hilfe-seite-video"' not in teacher.get("/hilfe/themen/lehrkraefte/ki").text


def test_without_video_folder_no_card_and_no_dead_link(client, db, completed_setup, make_teacher, tmp_path, monkeypatch):
    """Ohne ``docs/hilfe/videos/`` (öffentliches Repo): keine Videokarte, kein toter Link."""
    help_svc._get()  # Hilfeseiten aus dem echten Ordner, Medien aus einem leeren
    monkeypatch.setattr(help_svc, "HELP_DIR", tmp_path)
    assert help_svc.videos_for("lehrkraefte") == [] and help_svc.videos_for("admin") == []
    assert help_svc.public_videos() == []
    teacher, _ = make_teacher()
    for c in (teacher, client):
        html = c.get("/hilfe/themen").text
        assert 'data-hs="hilfe-video-' not in html
        assert "/hilfe/videos/" not in html and "/info/video/" not in html
    for slug in ("ki", "ordner"):
        html = teacher.get(f"/hilfe/themen/lehrkraefte/{slug}").text
        assert 'data-hs="hilfe-seite-video"' not in html and "<video" not in html
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    html = client.get("/admin/settings").text
    assert "/info/video/" not in html
    assert 'data-hs="help-video-none"' in html
    for name in ("lehrkraefte", "lehrkraefte-ki"):
        assert client.get(f"/info/video/{name}").status_code == 404
        assert client.get(f"/hilfe/videos/{name}.mp4").status_code == 404
    _public_on(db)
    html = client.get("/info/hilfe").text
    assert "/info/video/" not in html and "<video" not in html


def test_second_public_video_follows_switch(client, db, completed_setup, tmp_path, monkeypatch):
    _fake_videos(tmp_path, monkeypatch)
    # Die Einstellungen nennen beide Adressen, aber nie die des Admin-Videos.
    html = client.get("/admin/settings").text
    assert 'href="/info/video/lehrkraefte"' in html
    assert 'href="/info/video/lehrkraefte-ki"' in html
    assert "/info/video/admin" not in html

    client.post("/api/v1/auth/logout")
    anon = client
    anon.cookies.clear()
    assert anon.get("/info/video/lehrkraefte-ki").status_code == 404
    assert anon.get("/info/video/lehrkraefte-ki/datei/lehrkraefte-ki.mp4").status_code == 404

    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    r = anon.get("/info/video/lehrkraefte-ki")
    assert r.status_code == 200
    assert "Seite mit KI bauen" in r.text
    assert "/info/video/lehrkraefte-ki/datei/lehrkraefte-ki.mp4" in r.text
    assert "/admin/" not in r.text
    assert anon.get("/info/video/lehrkraefte-ki/datei/lehrkraefte-ki.mp4").status_code == 200
    # Jede Adresse liefert nur die Dateien ihres eigenen Videos.
    assert anon.get("/info/video/lehrkraefte-ki/datei/lehrkraefte.mp4").status_code == 404
    assert anon.get("/info/video/lehrkraefte/datei/lehrkraefte-ki.mp4").status_code == 404
    assert anon.get("/info/video/lehrkraefte-ki/datei/admin.mp4").status_code == 404
    assert anon.get("/info/video/admin").status_code == 404
    assert anon.get("/hilfe/videos/lehrkraefte-ki.mp4").status_code == 404


def test_every_video_belongs_to_a_known_area_and_page():
    names = [v.name for v in help_svc.VIDEOS]
    assert len(names) == len(set(names))
    for v in help_svc.VIDEOS:
        assert v.area in help_svc.AREAS, v.name
        if v.page:
            assert help_svc.get_page(v.area, v.page) is not None, v.name
        # Öffentlich darf nur sein, was für Lehrkräfte gedacht ist.
        assert not (v.public and v.area == "admin"), v.name


def test_iserv_guide_and_video_for_admins_only(client, completed_setup, make_teacher, db, tmp_path, monkeypatch):
    """„IServ anbinden“: Seite und Video nur für die Administration, nie öffentlich."""
    assert help_svc.get_page("admin", "iserv-einrichten") is not None
    video = next(v for v in help_svc.VIDEOS if v.name == "admin-iserv")
    assert video.area == "admin" and video.page == "iserv-einrichten" and not video.public

    _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte", "admin", "admin-iserv"))
    page = client.get("/hilfe/themen/admin/iserv-einrichten")
    assert page.status_code == 200
    assert 'data-hs="hilfe-seite-video"' in page.text
    assert "/hilfe/videos/admin-iserv.mp4" in page.text
    assert "nachgestellt" in page.text
    assert client.get("/hilfe/videos/admin-iserv.mp4").status_code == 200

    teacher, _ = make_teacher()
    assert teacher.get("/hilfe/themen/admin/iserv-einrichten").status_code == 404
    assert teacher.get("/hilfe/videos/admin-iserv.mp4").status_code == 404

    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app, base_url="http://share.example.org") as anon:
        assert anon.get("/info/video/admin-iserv").status_code == 404
        assert anon.get("/hilfe/videos/admin-iserv.mp4").status_code == 404


def test_iserv_dialog_links_to_the_guide(client, completed_setup):
    client.post("/api/v1/admin/groups/enable", json={"name": "Kollegium"})
    html = client.get("/admin/gruppen").text
    assert 'data-hs="group-iserv-help"' in html
    assert "/hilfe/themen/admin/iserv-einrichten" in html


# --- Öffentliche Hilfe ------------------


def _teacher_images() -> set[str]:
    """Dateinamen aller Bilder, die eine Lehrkräfte-Seite zeigt."""
    names: set[str] = set()
    for page in help_svc.pages_in("lehrkraefte"):
        names.update(re.findall(r'src="/hilfe/bilder/lehrkraefte/([^"]+)"', page.html))
    return names


def test_public_images_are_in_capture_list():
    """Nachweis „nur Demo-Daten“: Jedes Bild einer Lehrkräfte-Seite steht in
    ``aufnahmen.json``, also in der Liste dessen, was im Demo-Stack entsteht."""
    listed = {
        entry["datei"]
        for entry in json.loads(
            (help_svc.HELP_DIR / "bilder" / "lehrkraefte" / "aufnahmen.json").read_text(encoding="utf-8")
        )
    }
    shown = _teacher_images()
    assert shown, "keine Bilder gefunden"
    assert not shown - listed, f"ohne Eintrag in aufnahmen.json: {sorted(shown - listed)}"


# Endgültige Zuordnung: Seite → Schalter der Instanz, den sie
# braucht ("" = keiner). Eine neue Lehrkräfte-Seite muss hier oder in
# ``_NOT_PUBLIC`` eingetragen werden; das ist Absicht (bewusste Entscheidung).
_PUBLIC_PAGES = {
    "api-tokens": "api_tokens_enabled",
    "befristetes-konto": "",
    "eingaben-speichern": "responses_enabled",
    "export-import": "",
    "feedback": "feedback_enabled",
    "freigaben": "",
    "haeufige-fragen": "",
    "hochladen": "",
    "ki": "",
    "linksammlung": "links_enabled",
    "mein-wissen": "knowledge_enabled",
    "modus": "",
    "ordner-und-tags": "",
    "postkorb": "transfers_enabled",
    "profil": "",
    "schnellstart": "",
    "schueleransicht": "",
    "scorm": "scorm_enabled",
    "sicherung": "backups_enabled",
    "versionen": "",
    "videos": "video_enabled",
    "youtube": "youtube_enabled",
}
# „Als PDF speichern“ (v0.35.0) bleibt hinter der Anmeldung (Entscheidung vom 2026-12-15).
_NOT_PUBLIC: set[str] = {"pdf-speichern"}
_PUBLIC_LINK = re.compile(
    r"^(/info/hilfe(/[a-z0-9-]+)?(#.*)?|/info/hilfe/bilder/[a-z0-9.-]+|/info/video/.+"
    r"|/anmelden|/impressum|/datenschutz|#.*|https?://.+|mailto:.+)$"
)


def _switches(db, **values):
    """Schalter der Instanz setzen; ohne Angabe sind alle zehn an."""
    state = {k: True for k in help_svc.PUBLIC_SWITCHES} | values
    for key, value in state.items():
        settings_repo.set_value(db, key, value)
    db.commit()


@pytest.fixture
def fake_help(tmp_path, monkeypatch):
    """Eigener Hilfe-Ordner; danach liegt wieder die echte Hilfe im Speicher."""
    real = help_svc.HELP_DIR

    def build(pages: dict[str, str], admin: dict[str, str] | None = None, images=(), admin_images=()):
        for area, files in (("lehrkraefte", pages), ("admin", admin or {})):
            (tmp_path / area).mkdir()
            for slug, raw in files.items():
                (tmp_path / area / f"{slug}.md").write_text(raw, encoding="utf-8")
        for area, names in (("lehrkraefte", images), ("admin", admin_images)):
            (tmp_path / "bilder" / area).mkdir(parents=True)
            for name in names:
                (tmp_path / "bilder" / area / name).write_bytes(b"\x89PNG\r\n")
        monkeypatch.setattr(help_svc, "HELP_DIR", tmp_path)
        help_svc.reload()

    yield build
    monkeypatch.setattr(help_svc, "HELP_DIR", real)
    help_svc.reload()
    help_svc.pages_in("lehrkraefte")


def _page(body: str, **head) -> str:
    lines = ["titel: " + head.pop("titel", "Seite"), "rolle: lehrkraefte", "routen: []", "stand: 2026-12-04"]
    lines += [f"{k}: {json.dumps(v)}" for k, v in head.items()]
    return "---\n" + "\n".join(lines) + "\n---\n\n" + body + "\n"


def test_help_head_keys_are_valid():
    """``oeffentlich``/``braucht``/``beschreibung`` nur bei Lehrkräften, nur mit
    bekannten Werten, und genau nach der freigegebenen Zuordnung."""
    for area in help_svc.AREAS:
        for path in sorted((help_svc.HELP_DIR / area).glob("*.md")):
            meta, _ = help_svc.split_frontmatter(path.read_text(encoding="utf-8"))
            where = f"{area}/{path.name}"
            if area != help_svc.PUBLIC_AREA:
                assert not {"oeffentlich", "braucht", "beschreibung"} & meta.keys(), where
                continue
            assert meta.get("oeffentlich", True) is True, where
            if "braucht" in meta:
                assert meta["braucht"] in help_svc.PUBLIC_SWITCHES, where
                assert meta.get("oeffentlich") is True, where
            if "beschreibung" in meta:
                assert 20 <= len(str(meta["beschreibung"])) <= 160, where
    index = help_svc.get_page("lehrkraefte", "index")
    assert index is not None and not index.public and index.lead
    pages = help_svc.pages_in("lehrkraefte")
    assert {p.slug for p in pages} == _PUBLIC_PAGES.keys() | _NOT_PUBLIC
    assert {p.slug: p.needs for p in pages if p.public} == _PUBLIC_PAGES
    for page in pages:
        assert 20 <= len(page.description) <= 160, page.slug
    assert not any(p.public or p.needs for p in help_svc.pages_in("admin"))


def test_public_help_links_stay_public(db, fake_help):
    """Kein Verweis der öffentlichen Fassung führt hinter die Anmeldung."""
    _switches(db)
    public = help_svc.public_help(db)
    assert [p.slug for p in public.pages] == [
        p.slug for p in help_svc.pages_in("lehrkraefte") if p.slug not in _NOT_PUBLIC
    ]
    assert public.intro.startswith("Mit HTMLShare lädst du")
    seen = 0
    for page in public.pages:
        for target in _hrefs(page.html):
            seen += 1
            assert _PUBLIC_LINK.match(target), f"{page.slug}: {target}"
            m = re.match(r"^/info/hilfe/([a-z0-9-]+)(#.*)?$", target)
            if m:
                assert public.page(m.group(1)) is not None, f"{page.slug}: {target}"
            m = re.match(r"^/info/hilfe/bilder/(.+)$", target)
            if m:
                assert m.group(1) in public.images, f"{page.slug}: {target}"
                assert help_svc.public_image(db, m.group(1)) is not None, f"{page.slug}: {target}"
        for needle in ("/hilfe/themen", "/hilfe/bilder", "/hilfe/neu", "/admin", "/dashboard", "/profil"):
            assert f'="{needle}' not in page.html, f"{page.slug}: {needle}"
    assert seen > 50
    # Die Fassung für Angemeldete bleibt, wie sie ist.
    assert 'href="/hilfe/themen/lehrkraefte/modus"' in help_svc.get_page("lehrkraefte", "api-tokens").html

    # Die Regeln an einer eigenen Seite: Was nicht öffentlich ist, wird Text.
    fake_help(
        {
            "index": _page("Einleitung der Hilfe.\n\nZweiter Absatz."),
            "eins": _page(
                "Erster Absatz mit **Fettdruck** und [Zwei](zwei.md#teil).\n\n"
                "[Übersicht](index.md) · [Geheim](geheim.md) · [Profil öffnen](/profil) · "
                "[Neues](../neuigkeiten.md) · [Admin-Seite](../admin/benutzer.md) · "
                "[Fremd](https://example.org/x) · [Sprung](#unten) · [Doppelt](//example.org/x)\n\n"
                "![Ein Bild der Lehrkräfte-Hilfe](../bilder/lehrkraefte/eins-1.png)\n\n"
                "![Ein Bild aus dem Admin-Bereich](../bilder/admin/benutzer-1.png)\n\n"
                "![Ein Bild von einer fremden Seite](https://example.org/bild.png)\n\n"
                "[Bild direkt](../bilder/lehrkraefte/eins-2.png)\n\n"
                # Schräge Ziele: kodierte Punkte, Skript-Adresse, Bild im Verweis.
                "[Kodiert](%2e%2e/admin/benutzer.md) · [Skript](javascript:alert(1))\n\n"
                "[![Fremdes Bild im Verweis](https://example.org/b.png)](zwei.md)\n\n"
                "[![Eigenes Bild im Verweis nach innen](../bilder/lehrkraefte/eins-3.png)](/profil)",
                oeffentlich=True,
            ),
            "zwei": _page("Zweite Seite.", oeffentlich=True),
            "geheim": _page("Nicht öffentlich."),
        },
        admin={"benutzer": _page("Admin.")},
        images=("eins-1.png", "eins-2.png", "eins-3.png"),
        admin_images=("benutzer-1.png",),
    )
    public = help_svc.public_help(db)
    html = public.page("eins").html
    assert set(_hrefs(html)) == {
        "/info/hilfe/zwei#teil", "/info/hilfe", "https://example.org/x", "#unten",
        "/info/hilfe/bilder/eins-1.png", "/info/hilfe/bilder/eins-2.png", "/info/hilfe/bilder/eins-3.png",
    }
    for text in ("Geheim", "Profil öffnen", "Neues", "Admin-Seite", "Doppelt", "Kodiert", "Skript"):
        assert text in html  # der Text bleibt stehen, nur der Verweis fällt weg
    assert "benutzer-1" not in html and "example.org/bild" not in html
    # Fällt das Bild in einem Verweis weg, bleibt kein leerer Verweis zurück.
    assert "example.org/b.png" not in html and not re.search(r"<a\b[^>]*></a>", html)
    assert 'href="javascript' not in html and "%2e" not in "".join(_hrefs(html))
    assert public.images == {"eins-1.png", "eins-2.png", "eins-3.png"}
    assert public.intro == "Einleitung der Hilfe."
    assert public.page("eins").description == "Erster Absatz mit Fettdruck und Zwei."


def test_public_help_video_needs_its_page(db, fake_help, tmp_path, monkeypatch):
    """Ein Video steht nur in der öffentlichen Übersicht, solange die Seite,
    zu der es gehört, selbst gezeigt wird."""
    _fake_videos(tmp_path, monkeypatch)
    fake_help(
        {
            "index": _page("Einleitung der Hilfe."),
            "ki": _page("Seite mit KI bauen.", oeffentlich=True, braucht="links_enabled"),
        }
    )

    def names() -> list[str]:
        return [v["name"] for v in help_svc.public_help_videos(db)]

    _switches(db, help_video_public=True)
    assert names() == ["lehrkraefte", "lehrkraefte-ki"]
    _switches(db, help_video_public=True, links_enabled=False)
    assert help_svc.public_page(db, "ki") is None
    assert names() == ["lehrkraefte"]  # das Überblick-Video gehört zu keiner Seite
    _switches(db, help_video_public=False)
    assert names() == []


def test_public_help_hides_disabled_features(db):
    """Schalter einer Funktion aus: Die Seite fehlt, Verweise auf sie sind Text."""
    by_switch = {s: [slug for slug, need in _PUBLIC_PAGES.items() if need == s] for s in help_svc.PUBLIC_SWITCHES}
    assert all(by_switch.values())
    _switches(db)
    everything = help_svc.public_help(db)
    for switch, slugs in by_switch.items():
        _switches(db, **{switch: False})
        public = help_svc.public_help(db)
        assert [p.slug for p in public.hidden] == slugs
        for slug in slugs:
            assert public.page(slug) is None, slug
            for page in public.pages:
                assert f'"/info/hilfe/{slug}"' not in page.html, f"{page.slug} → {slug}"
                assert f'"/info/hilfe/{slug}#' not in page.html, f"{page.slug} → {slug}"
            # Bilder, die nur diese Seite zeigt, gehen nicht mehr hinaus.
            only_here = everything.page(slug).images - public.images
            for name in only_here:
                assert help_svc.public_image(db, name) is None, name
        assert len(public.pages) == len(_PUBLIC_PAGES) - len(slugs)
    # Der Text des Verweises bleibt lesbar.
    _switches(db, video_enabled=False)
    assert ">Videos</a>" not in help_svc.public_help(db).page("versionen").html
    assert "Videos" in help_svc.public_help(db).page("versionen").html
    # Alles aus: Es bleiben die zwölf Seiten ohne Schalter.
    _switches(db, **{s: False for s in help_svc.PUBLIC_SWITCHES})
    assert {p.slug for p in help_svc.public_help(db).pages} == {s for s, n in _PUBLIC_PAGES.items() if not n}


def test_public_help_page_needs_public_mark(db, fake_help):
    """Ohne ``oeffentlich: true`` ist eine Seite nicht öffentlich; im
    Admin-Bereich hilft auch das Merkmal nicht."""
    fake_help(
        {
            "index": _page("Einleitung.", oeffentlich=True),
            "offen": _page("Offen. [Zu](zu.md) [Falsch](falsch.md) [Text](text.md) [Admin](../admin/geheim.md)", oeffentlich=True),
            "zu": _page("Zu."),
            "falsch": _page("Falsch.", oeffentlich=False),
            "text": _page("Text.", oeffentlich="true"),
            "unbekannt": _page("Unbekannter Schalter.", oeffentlich=True, braucht="gibt_es_nicht"),
            "gebunden": _page("Gebunden.", oeffentlich=True, braucht="links_enabled"),
        },
        admin={"geheim": _page("Geheim.", oeffentlich=True)},
    )
    _switches(db)
    public = help_svc.public_help(db)
    assert {p.slug for p in public.pages} == {"offen", "gebunden"}
    assert _hrefs(public.page("offen").html) == []
    for slug in ("zu", "falsch", "text", "unbekannt", "index", "geheim", "../admin/geheim", "OFFEN", ""):
        assert help_svc.public_page(db, slug) is None, slug
    assert help_svc.public_page(db, "offen") is not None
    # Für Angemeldete gibt es die Seiten weiter.
    assert help_svc.get_page("lehrkraefte", "zu") is not None
    assert help_svc.get_page("admin", "geheim") is not None


def test_public_help_follows_feature_switch_at_runtime(db):
    """Schalter im Betrieb umlegen: Seite, Verweise und Bilder folgen sofort."""
    _switches(db)
    assert help_svc.public_page(db, "videos") is not None
    images = help_svc.public_page(db, "videos").images
    assert images and all(help_svc.public_image(db, n) is not None for n in images)
    assert 'href="/info/hilfe/videos"' in help_svc.public_page(db, "versionen").html

    _switches(db, video_enabled=False)  # kein reload()
    assert help_svc.public_page(db, "videos") is None
    assert 'href="/info/hilfe/videos"' not in help_svc.public_page(db, "versionen").html
    only_videos = images - help_svc.public_help(db).images
    assert only_videos and all(help_svc.public_image(db, n) is None for n in only_videos)

    _switches(db)
    assert help_svc.public_page(db, "videos") is not None
    assert 'href="/info/hilfe/videos"' in help_svc.public_page(db, "versionen").html
    assert all(help_svc.public_image(db, n) is not None for n in images)


def test_public_help_reads_instance_value_not_group(client, db, completed_setup):
    """Weicht eine Gruppe ab, zählt für die öffentliche Hilfe trotzdem die Instanz."""
    from app.services import group_settings

    _switches(db)
    db.info[group_settings.INFO_KEY] = {"links_enabled": {"v": False}}
    db.info[group_settings.GID_KEY] = 1
    try:
        assert settings_repo.get_scalar(db, "links_enabled") is False
        assert help_svc.public_page(db, "linksammlung") is not None
    finally:
        db.info.pop(group_settings.INFO_KEY, None)
        db.info.pop(group_settings.GID_KEY, None)


# --- Öffentliche Hilfe: Schalter ``help_public`` ---------------------------------

from app.tests.test_groups import PW as _GROUP_PW  # noqa: E402
from app.tests.test_groups import _user as _account  # noqa: E402
from app.tests.test_groups import login  # noqa: E402, F401 — Fixture

_SETTINGS = "/api/v1/admin/settings"


def _legal(db, imprint: str = "Impressum der Instanz.", privacy: str = "Datenschutz der Instanz."):
    settings_repo.set_value(db, "imprint_text", imprint)
    settings_repo.set_value(db, "privacy_text", privacy)
    db.commit()


def _public_on(db):
    """Öffentliche Hilfe wirksam: Rechtstexte da, Schalter an, alle Funktionen an."""
    _legal(db)
    _switches(db, help_public=True)


def test_public_help_switch_is_superadmin_only(client, completed_setup, db, login):
    from sqlalchemy import select

    from app.models import AuditLog
    from app.services import group_settings
    from app.services import permissions as perms

    _legal(db)
    assert settings_repo.DEFAULTS["help_public"] is False
    assert perms.SETTING_OWNER["help_public"] == "system.settings"
    assert perms.setting_owner("help_public_active") == "system.settings"
    assert "help_public" not in perms.FEATURE_SWITCHES
    assert "help_public" in group_settings.INSTANCE_ONLY and "help_public" not in group_settings.SPECS

    data = client.get(_SETTINGS).json()["data"]
    assert data["help_public"] is False and data["help_public_active"] is False
    assert "help_public" in data["editable"] and "help_public" not in data["features"]

    # Admin ohne Superadmin-Rolle: sieht den Schalter nicht, auch nicht lesend.
    _account(db, "a@example.com", "admin")
    admin = login("a@example.com")
    data = admin.get(_SETTINGS).json()["data"]
    assert "help_public" not in data and "help_public_active" not in data
    assert "help_public" not in data["editable"] and "help_public" not in data["features"]
    r = admin.put(_SETTINGS, json={"help_public": True})
    assert r.status_code == 403 and r.json()["error"]["code"] == "SETTING_FORBIDDEN"
    # Auch nicht huckepack mit einem Feld, das der Admin ändern darf.
    r = admin.put(_SETTINGS, json={"app_name": "Neu", "help_public": True})
    assert r.status_code == 403 and r.json()["error"]["field"] == "help_public"
    db.expire_all()
    assert not settings_repo.get_scalar(db, "help_public")
    assert not help_svc.public_active(db)

    # Mit Gruppen: Der Gruppen-Admin kommt gar nicht an die Einstellungen der
    # Instanz, und je Gruppe lässt sich der Schalter nicht setzen.
    r = client.post("/api/v1/admin/groups/enable", json={"name": "Schule A"})
    assert r.status_code == 201, r.text
    gid = r.json()["data"]["id"]
    r = admin.put(_SETTINGS, json={"help_public": True})
    assert r.status_code == 403, r.text
    r = admin.get(_SETTINGS)
    assert r.status_code == 403 or "help_public" not in r.json()["data"]
    r = client.put(f"/api/v1/admin/groups/{gid}/settings", json={"values": {"help_public": True}})
    assert r.status_code in (400, 422), r.text
    db.expire_all()
    assert not settings_repo.get_scalar(db, "help_public")

    # Der Superadmin schaltet ein; das steht im Audit-Log.
    assert client.put(_SETTINGS, json={"help_public": True}).status_code == 204
    data = client.get(_SETTINGS).json()["data"]
    assert data["help_public"] is True and data["help_public_active"] is True
    db.expire_all()
    entry = db.execute(select(AuditLog).where(AuditLog.action == "settings.help_public.updated")).scalar_one()
    assert entry.payload == {"help_public": True}
    # Speichern ohne Änderung schreibt keinen zweiten Eintrag.
    assert client.put(_SETTINGS, json={"help_public": True}).status_code == 204
    assert client.put(_SETTINGS, json={"help_public": False}).status_code == 204
    db.expire_all()
    rows = db.execute(
        select(AuditLog).where(AuditLog.action == "settings.help_public.updated").order_by(AuditLog.id)
    ).scalars().all()
    assert [r.payload for r in rows] == [{"help_public": True}, {"help_public": False}]


def test_public_help_needs_legal_texts(client, completed_setup, db):
    """Einschalten nur mit Impressum und Datenschutz; fehlt später einer der
    Texte, ruht die öffentliche Hilfe von selbst."""
    def put(**values):
        return client.put(_SETTINGS, json=values)

    def state():
        data = client.get(_SETTINGS).json()["data"]
        db.expire_all()
        assert data["help_public_active"] is help_svc.public_active(db)
        return data["help_public"], data["help_public_active"]

    for imprint, privacy, missing in (
        ("", "", "Impressum und Datenschutz"),
        ("Impressum.", "", "Datenschutz"),
        ("", "Datenschutz.", "Impressum"),
        ("   ", "Datenschutz.", "Impressum"),
    ):
        assert put(imprint_text=imprint, privacy_text=privacy).status_code == 204
        r = put(help_public=True)
        assert r.status_code == 409, r.text
        error = r.json()["error"]
        assert error["code"] == "HELP_PUBLIC_NEEDS_LEGAL" and error["field"] == "help_public"
        assert error["message"].startswith(
            "Die Hilfe kann erst öffentlich gezeigt werden, wenn Impressum und Datenschutz gefüllt sind."
        )
        assert error["message"].endswith(f"{missing}.")
        assert state() == (False, False)
    # Nichts wird halb gespeichert.
    r = put(app_name="Halb", help_public=True)
    assert r.status_code == 409
    db.expire_all()
    assert settings_repo.get_scalar(db, "app_name") != "Halb"

    # Texte und Schalter in einem Zug gehen.
    assert put(imprint_text="Impressum.", privacy_text="Datenschutz.", help_public=True).status_code == 204
    assert state() == (True, True)
    # Ausschalten geht immer.
    assert put(help_public=False).status_code == 204
    assert state() == (False, False)
    assert put(help_public=True).status_code == 204

    # Leert jemand später einen Text, ruht die Hilfe; der Schalter bleibt an.
    assert put(privacy_text="").status_code == 204
    assert state() == (True, False)
    assert put(privacy_text="Datenschutz.").status_code == 204
    assert state() == (True, True)
    assert put(imprint_text="").status_code == 204
    assert state() == (True, False)
    # Texte leeren und einschalten in einem Zug geht nicht.
    assert put(imprint_text="Impressum.").status_code == 204
    assert put(imprint_text="", help_public=True).status_code == 409
    assert state() == (True, True)


def test_public_help_waits_for_setup(db):
    """Vor Abschluss der Einrichtung ist nichts öffentlich."""
    _public_on(db)
    assert not help_svc.public_active(db)
    settings_repo.set_value(db, "setup_complete", True)
    db.commit()
    assert help_svc.public_active(db)


# --- Öffentliche Hilfe: Adressen -------------------------------------------------

_PUBLIC_URLS = (
    "/info/hilfe",
    "/info/hilfe/schnellstart",
    "/info/hilfe/bilder/schnellstart-1.png",
    "/sitemap.xml",
)


def test_public_help_follows_switch(client, completed_setup, db, login, pages_client):
    anon = login()

    def all_gone():
        answers = [anon.get(url) for url in _PUBLIC_URLS]
        assert [r.status_code for r in answers] == [404] * len(_PUBLIC_URLS)
        # Alle Absagen sehen gleich aus, auch die für Unbekanntes.
        bodies = {r.text for r in answers} | {anon.get("/info/hilfe/gibt-es-nicht").text}
        assert len(bodies) == 1 and "NOT_FOUND" in bodies.pop()

    # Vorgabe: aus. Auch Rechtstexte allein schalten nichts ein.
    all_gone()
    _legal(db)
    _switches(db)
    all_gone()

    _switches(db, help_public=True)
    r = anon.get("/info/hilfe")
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=300"
    assert r.headers["content-type"].startswith("text/html")
    assert 'data-hs="hilfe-oeffentlich"' in r.text
    assert "Mit HTMLShare lädst du HTML-Seiten" in r.text
    assert "Du liest die Hilfe ohne Anmeldung." in r.text
    for slug in _PUBLIC_PAGES:
        assert f'href="/info/hilfe/{slug}"' in r.text, slug
    assert 'href="/anmelden"' in r.text and 'href="/impressum"' in r.text and 'href="/datenschutz"' in r.text

    r = anon.get("/info/hilfe/schnellstart")
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=300"
    assert "Schnellstart in 5 Minuten" in r.text and "Du liest die Hilfe ohne Anmeldung." in r.text
    assert help_svc.public_page(db, "schnellstart").html in r.text
    assert "Stand: 2026-" in r.text
    # Schlank: keine Navigation der App, keine Skripte der App.
    for needle in ("/static/js/", "htmx", "alpine", "_nav", "csrftoken", "/dashboard", "/hilfe/themen", "/admin"):
        assert needle not in r.text, needle

    r = anon.get("/info/hilfe/bilder/schnellstart-1.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["cache-control"] == "public, max-age=86400"
    assert r.content[:4] == b"\x89PNG"

    # Wer angemeldet ist, bekommt dieselbe Seite.
    for url in ("/info/hilfe", "/info/hilfe/schnellstart"):
        assert client.get(url).text == anon.get(url).text
    teacher_only = anon.get("/hilfe/themen/lehrkraefte/schnellstart", follow_redirects=False)
    assert teacher_only.status_code == 303  # die Hilfe für Angemeldete bleibt hinter der Anmeldung

    # Unbekanntes: eine freundliche Seite, immer dieselbe.
    missing = anon.get("/info/hilfe/gibt-es-nicht")
    assert missing.status_code == 404 and "Diese Hilfeseite gibt es nicht" in missing.text
    assert 'href="/info/hilfe"' in missing.text and "noindex" in missing.text
    for slug in ("index", "Schnellstart", "schnellstart.md", "neuigkeiten", "bilder"):
        r = anon.get(f"/info/hilfe/{slug}")
        assert r.status_code == 404 and r.text == missing.text, slug

    # Nur Abruf, nur unter der App-Adresse.
    assert anon.head("/info/hilfe").status_code == 200
    assert anon.head("/info/hilfe/schnellstart").status_code == 200
    assert anon.post("/info/hilfe", headers={"X-CSRF-Token": anon.cookies.get("csrftoken") or ""}).status_code == 405
    for url in _PUBLIC_URLS:
        assert pages_client.get(url).status_code not in (200, 206), url

    # Funktion aus: Seite, Eintrag in der Übersicht und in der Sitemap fehlen.
    _switches(db, help_public=True, links_enabled=False)
    assert anon.get("/info/hilfe/linksammlung").text == missing.text
    assert 'href="/info/hilfe/linksammlung"' not in anon.get("/info/hilfe").text
    assert "/info/hilfe/linksammlung" not in anon.get("/sitemap.xml").text
    _switches(db, help_public=True)
    assert anon.get("/info/hilfe/linksammlung").status_code == 200

    # Später geleerter Rechtstext oder Schalter aus: alles weg.
    _legal(db, privacy="")
    all_gone()
    _legal(db)
    assert anon.get("/info/hilfe").status_code == 200
    _switches(db, help_public=False)
    all_gone()


def test_public_help_never_serves_admin(client, completed_setup, db, login, tmp_path, monkeypatch):
    """Der Admin-Bereich kommt in der öffentlichen Hilfe nicht vor, auch nicht
    über Umwege in der Adresse."""
    _public_on(db)
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    anon = login()
    missing = anon.get("/info/hilfe/gibt-es-nicht")
    assert missing.status_code == 404 and "Diese Hilfeseite gibt es nicht" in missing.text

    admin_pages = help_svc.pages_in("admin") + [help_svc.get_page("admin", "index")]
    assert len(admin_pages) >= 10
    teacher_slugs = {p.slug for p in help_svc.pages_in("lehrkraefte")}
    for page in admin_pages:
        r = anon.get(f"/info/hilfe/{page.slug}")
        if page.slug in teacher_slugs:
            # Gleicher Name in beiden Bereichen: Es kommt die Lehrkräfte-Seite.
            assert r.status_code == 200, page.slug
            assert help_svc.public_page(db, page.slug).html in r.text
            assert page.html[:300] not in r.text
            continue
        assert r.status_code == 404 and r.text == missing.text, page.slug
        for trick in (f"admin/{page.slug}", f"../admin/{page.slug}", f"admin%2F{page.slug}",
                      f"..%2Fadmin%2F{page.slug}", f"%2e%2e%2fadmin%2f{page.slug}", f"{page.slug}.md"):
            assert anon.get(f"/info/hilfe/{trick}").status_code == 404, trick
        assert anon.get(page.url, follow_redirects=False).status_code == 303
    overview = anon.get("/info/hilfe").text
    assert "/hilfe/themen/admin" not in overview and "Administration" not in overview

    admin_images = sorted(p.name for p in (help_svc.HELP_DIR / "bilder" / "admin").glob("*.png"))
    teacher_images = {p.name for p in (help_svc.HELP_DIR / "bilder" / "lehrkraefte").glob("*.png")}
    assert len(admin_images) >= 20 and not set(admin_images) & teacher_images
    for name in admin_images:
        for url in (
            f"/info/hilfe/bilder/{name}",
            f"/info/hilfe/bilder/admin/{name}",
            f"/info/hilfe/bilder/../admin/{name}",
            f"/info/hilfe/bilder/..%2Fadmin%2F{name}",
            f"/info/hilfe/bilder/%2e%2e%2fadmin%2f{name}",
            f"/info/hilfe/bilder/%2e%2e/admin/{name}",
            f"/info/hilfe/bilder/admin%2F{name}",
            f"/info/hilfe/bilder/lehrkraefte/../admin/{name}",
            f"/info/hilfe/bilder/....//admin/{name}",
            f"/hilfe/bilder/admin/{name}",
        ):
            r = anon.get(url)
            assert r.status_code == 404, url
            assert r.content[:4] != b"\x89PNG", url
    for name in ("aufnahmen.json", "../admin/aufnahmen.json", ".png", "x.mp4"):
        assert anon.get(f"/info/hilfe/bilder/{name}").status_code == 404, name

    # Admin-Videos bleiben hinter der Anmeldung, auch mit beiden Schaltern an.
    _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte", "admin", "admin-iserv"))
    assert anon.get("/info/video/lehrkraefte").status_code == 200
    for url in ("/info/video/admin", "/info/video/admin-iserv", "/info/video/admin/datei/admin.mp4",
                "/info/video/lehrkraefte/datei/admin.mp4", "/info/video/lehrkraefte/datei/admin-iserv.mp4",
                "/hilfe/videos/admin.mp4"):
        assert anon.get(url).status_code == 404, url
    overview = anon.get("/info/hilfe").text
    assert "/info/video/lehrkraefte/datei/lehrkraefte.mp4" in overview
    assert "admin.mp4" not in overview and "admin-iserv" not in overview


def test_public_help_images_only_when_shown(client, completed_setup, db, login, fake_help):
    """Ein Bild geht nur hinaus, wenn eine gerade öffentliche Seite es zeigt."""
    _public_on(db)
    anon = login()
    shown = help_svc.public_help(db).images
    files = {p.name for p in (help_svc.HELP_DIR / "bilder" / "lehrkraefte").iterdir()}
    assert shown <= files and "aufnahmen.json" in files
    for name in sorted(files):
        r = anon.get(f"/info/hilfe/bilder/{name}")
        assert r.status_code == (200 if name in shown else 404), name
    # Funktion aus: Bilder, die nur ihre Seite zeigt, sind weg.
    _switches(db, help_public=True, video_enabled=False)
    gone = shown - help_svc.public_help(db).images
    assert gone
    for name in gone:
        assert anon.get(f"/info/hilfe/bilder/{name}").status_code == 404, name

    fake_help(
        {
            "index": _page("Einleitung."),
            "eins": _page("![Ein Bild der Lehrkräfte-Hilfe](../bilder/lehrkraefte/eins-1.png)", oeffentlich=True),
            "zu": _page("![Ein Bild einer verborgenen Seite](../bilder/lehrkraefte/zu-1.png)"),
        },
        images=("eins-1.png", "eins-2.png", "zu-1.png"),
    )
    assert anon.get("/info/hilfe/bilder/eins-1.png").status_code == 200
    assert anon.get("/info/hilfe/bilder/eins-2.png").status_code == 404  # liegt im Ordner, wird nicht gezeigt
    assert anon.get("/info/hilfe/bilder/zu-1.png").status_code == 404  # Seite ist nicht öffentlich
    assert anon.get("/info/hilfe/bilder/fehlt.png").status_code == 404


def test_public_video_files_cacheable(client, completed_setup, db, login, make_teacher, tmp_path, monkeypatch):
    """Öffentliche Video-Dateien dürfen zwischengespeichert werden, die hinter
    der Anmeldung nicht."""
    _fake_videos(tmp_path, monkeypatch)
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    anon = login()
    r = anon.get("/info/video/lehrkraefte/datei/lehrkraefte.mp4")
    assert r.status_code == 200 and r.headers["cache-control"] == "public, max-age=86400"
    r = anon.get("/info/video/lehrkraefte/datei/lehrkraefte.mp4", headers={"Range": "bytes=2-5"})
    assert r.status_code == 206 and r.content == b"2345"
    assert r.headers["cache-control"] == "public, max-age=86400"
    teacher, _ = make_teacher()
    r = teacher.get("/hilfe/videos/lehrkraefte.mp4")
    assert r.status_code == 200 and r.headers["cache-control"] == "private, max-age=3600"
    # Die Adresse der Seite selbst bleibt, wie sie war.
    assert anon.get("/info/video/lehrkraefte").status_code == 200


def test_public_help_sitemap(client, completed_setup, db, login):
    """Die Sitemap nennt die Übersicht und die öffentlichen Hilfeseiten, sonst nichts."""
    _public_on(db)
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    anon = login()
    r = anon.get("/sitemap.xml")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    assert r.headers["cache-control"] == "public, max-age=3600"
    locs = re.findall(r"<loc>([^<]+)</loc>", r.text)
    base = "https://share.example.org/info/hilfe"
    assert locs[0] == base
    assert set(locs[1:]) == {f"{base}/{slug}" for slug in _PUBLIC_PAGES} and len(locs) == len(_PUBLIC_PAGES) + 1
    assert len(re.findall(r"<lastmod>\d{4}-\d{2}-\d{2}</lastmod>", r.text)) == len(locs)
    for needle in ("/p/", "/f/", "/anmelden", "/info/video", "/hilfe/themen", "admin"):
        assert needle not in r.text, needle
    import xml.etree.ElementTree as ET

    assert ET.fromstring(r.text).tag.endswith("urlset")


# --- Öffentliche Hilfe: Auffindbarkeit und Verweise -------------------------------


def _meta(html: str, key: str) -> str:
    m = re.search(rf'<meta (?:name|property)="{re.escape(key)}" content="([^"]*)"', html)
    assert m, key
    return m.group(1)


def test_public_help_is_findable(client, completed_setup, db, login, tmp_path, monkeypatch):
    """Titel, Beschreibung, maßgebliche Adresse und Vorschau-Angaben; kein
    ``noindex``. Dazu die Verweise, über die Besucher die Hilfe finden."""
    import io as _io

    anon = login()
    base = "https://share.example.org"
    # Solange die Hilfe nicht öffentlich ist, zeigt niemand darauf.
    assert "/info/hilfe" not in anon.get("/anmelden").text
    assert "/info/hilfe" not in client.get("/hilfe/themen").text

    _public_on(db)
    r = anon.get("/info/hilfe")
    assert "<title>Hilfe — HTMLShare</title>" in r.text
    assert _meta(r.text, "description").startswith("Mit HTMLShare lädst du HTML-Seiten")
    assert len(_meta(r.text, "description")) <= 160
    assert f'<link rel="canonical" href="{base}/info/hilfe">' in r.text
    assert _meta(r.text, "og:title") == "Hilfe — HTMLShare"
    assert _meta(r.text, "og:description") == _meta(r.text, "description")
    assert _meta(r.text, "og:url") == f"{base}/info/hilfe"
    assert _meta(r.text, "og:image") == f"{base}/branding/icon-512.png"  # Videos sind nicht öffentlich
    assert "noindex" not in r.text and "x-robots-tag" not in r.headers
    assert "<video" not in r.text

    for page in help_svc.public_help(db).pages:
        r = anon.get(page.url)
        assert r.status_code == 200, page.slug
        assert f"<title>{page.title} — Hilfe — HTMLShare</title>".replace("&", "&amp;") in r.text, page.slug
        assert 20 <= len(_meta(r.text, "description")) <= 160, page.slug
        assert f'<link rel="canonical" href="{base}/info/hilfe/{page.slug}">' in r.text
        assert _meta(r.text, "og:url") == f"{base}/info/hilfe/{page.slug}"
        assert _meta(r.text, "og:title").startswith(page.title.replace("&", "&amp;"))
        assert "noindex" not in r.text and "x-robots-tag" not in r.headers, page.slug
        assert r.text.count("<h1") == 1, page.slug

    # Mit öffentlichen Videos: Vorschaubild des Überblick-Videos, auf der
    # Seite mit eigenem Video dessen Vorschaubild.
    _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte", "lehrkraefte-ki", "admin"))
    for name in ("lehrkraefte", "lehrkraefte-ki", "admin"):
        (tmp_path / "videos" / f"{name}-poster.jpg").write_bytes(b"\xff\xd8\xff")
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    r = anon.get("/info/hilfe")
    assert _meta(r.text, "og:image") == f"{base}/info/video/lehrkraefte/datei/lehrkraefte-poster.jpg"
    assert 'data-hs="hilfe-oeffentlich-video-lehrkraefte"' in r.text
    assert 'data-hs="hilfe-oeffentlich-video-lehrkraefte-ki"' in r.text
    assert 'src="/info/video/lehrkraefte/datei/lehrkraefte.mp4"' in r.text
    assert "/hilfe/videos/" not in r.text and "admin" not in r.text
    r = anon.get("/info/hilfe/ki")
    assert _meta(r.text, "og:image") == f"{base}/info/video/lehrkraefte-ki/datei/lehrkraefte-ki-poster.jpg"
    assert 'data-hs="hilfe-oeffentlich-seite-video"' in r.text
    assert 'src="/info/video/lehrkraefte-ki/datei/lehrkraefte-ki.mp4"' in r.text
    r = anon.get("/info/hilfe/schnellstart")
    assert _meta(r.text, "og:image") == f"{base}/info/video/lehrkraefte/datei/lehrkraefte-poster.jpg"
    assert "<video" not in r.text

    # Satz zum Konto: nur mit eingetragener Kontaktadresse.
    assert 'data-hs="hilfe-oeffentlich-kontakt"' not in r.text
    settings_repo.set_value(db, "admin_contact_name", "Frau Beispiel")
    settings_repo.set_value(db, "admin_contact_email", "kontakt@schule.example")
    db.commit()
    for url in ("/info/hilfe", "/info/hilfe/schnellstart"):
        text = " ".join(anon.get(url).text.split())
        assert "Du möchtest HTMLShare ausprobieren? Schreib an Frau Beispiel (" in text, url
        assert 'href="mailto:kontakt@schule.example"' in text, url

    # Verweise: Anmeldeseite, Infoseite, Hilfethemen für Angemeldete.
    assert 'href="/info/hilfe"' in anon.get("/anmelden").text
    themen = client.get("/hilfe/themen").text
    assert "Diese Hilfe ist auch ohne Anmeldung lesbar." in themen
    assert f'<a href="/info/hilfe">{base}/info/hilfe</a>' in themen
    files = {"file": ("index.html", _io.BytesIO(b"<h1>Willkommen</h1>"), "text/html")}
    page = client.post("/api/v1/pages", files=files, data={"title": "Info", "is_public": "true"}).json()["data"]
    share = client.get(f"/api/v1/pages/{page['id']}/shares").json()["data"][0]
    r = client.put(_SETTINGS, json={"landing_enabled": True, "landing_share_id": share["id"]})
    assert r.status_code == 204, r.text
    landing = anon.get("/").text
    assert "landing-frame" in landing and 'href="/info/hilfe"' in landing

    _switches(db, help_public=False)
    assert "/info/hilfe" not in anon.get("/").text
    assert "/info/hilfe" not in anon.get("/anmelden").text
    assert "/info/hilfe" not in client.get("/hilfe/themen").text


def test_public_help_shows_ai_voice_note(client, completed_setup, db, login, tmp_path, monkeypatch):
    """Der Hinweis „KI-generiert“ steht auch ohne Anmeldung unter dem
    gesprochenen Video: in der Übersicht und oben auf seiner Hilfeseite."""
    anon = login()
    _public_on(db)
    assert 'data-hs="video-ki-stimme"' not in anon.get("/info/hilfe").text  # Videos nicht öffentlich
    _fake_videos(tmp_path, monkeypatch, names=("lehrkraefte", "lehrkraefte-ki", "lehrkraefte-ki-aufraeumen"))
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()

    html = anon.get("/info/hilfe").text
    assert html.count("<video") == 3
    assert html.count('data-hs="video-ki-stimme"') == 1
    # Der Hinweis steht in der Karte des gesprochenen Videos, also nach deren Anfang.
    card = html.index('data-hs="hilfe-oeffentlich-video-lehrkraefte-ki-aufraeumen"')
    assert card < html.index('data-hs="video-ki-stimme"')
    assert "Die Sprecherstimme ist KI-generiert." in html
    assert 'data-hs="video-ki-stimme"' in anon.get("/info/hilfe/ordner-und-tags").text
    assert 'data-hs="video-ki-stimme"' not in anon.get("/info/hilfe/ki").text
    assert 'data-hs="video-ki-stimme"' not in anon.get("/info/hilfe/schnellstart").text


# --- Öffentliche Hilfe: kein Cookie ----------------------------------------------


def test_public_help_sets_no_cookie(client, completed_setup, db, tmp_path, monkeypatch):
    """Wer die öffentliche Hilfe liest, bekommt kein Cookie; der Schutz der
    Formulare bleibt, wie er ist."""
    from fastapi.testclient import TestClient

    from app.main import app

    _public_on(db)
    with TestClient(app, base_url="http://share.example.org") as anon:
        urls = (
            "/info/hilfe",
            "/info/hilfe/schnellstart",
            "/info/hilfe/bilder/schnellstart-1.png",
            "/sitemap.xml",
            "/info/hilfe/gibt-es-nicht",
            # Was eine solche Seite nachlädt:
            "/static/vendor/bootstrap/bootstrap.min.css",
            "/static/css/homelab.css",
            "/branding/icon-192.png",
        )
        for url in urls:
            r = anon.get(url)
            assert "set-cookie" not in r.headers, url
            assert anon.head(url).headers.get("set-cookie") is None, url
        assert not anon.cookies
        # Ähnliche Adressen fallen nicht unter die Ausnahme.
        assert "csrftoken" in anon.get("/info/hilfen").headers.get("set-cookie", "")
        anon.cookies.clear()

        # Ohne Cookie lässt sich weiter nichts abschicken.
        r = anon.post("/api/v1/auth/login", json={"email": "admin@example.com", "password": "falsch"})
        assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"
        # Die Ausnahme gilt nur fürs Lesen, nicht fürs Abschicken an dieselbe Adresse.
        r = anon.post("/info/hilfe")
        assert r.status_code == 403 and r.json()["error"]["code"] == "CSRF_INVALID"
        # Jede Seite mit Formular legt das Cookie bei ihrem eigenen Abruf an.
        r = anon.get("/anmelden")
        assert "csrftoken=" in r.headers["set-cookie"]
        token = anon.cookies.get("csrftoken")
        assert token
        r = anon.post(
            "/api/v1/auth/login",
            json={"email": "admin@example.com", "password": "test-admin-pw-12345"},
            headers={"X-CSRF-Token": token},
        )
        assert r.status_code == 200, r.text
        # Mit vorhandenem Cookie ändert die öffentliche Hilfe nichts daran.
        assert "set-cookie" not in anon.get("/info/hilfe").headers
        assert anon.cookies.get("csrftoken") == token

    # Mit öffentlichen Videos lädt die Hilfe Video und Vorschaubild nach:
    # auch das ohne Cookie. Die Seite /info/video/<name> bleibt in diesem
    # Schritt, wie sie ist (mit Cookie).
    _fake_videos(tmp_path, monkeypatch)
    (tmp_path / "videos" / "lehrkraefte-poster.jpg").write_bytes(b"\xff\xd8\xff")
    settings_repo.set_value(db, "help_video_public", True)
    db.commit()
    with TestClient(app, base_url="http://share.example.org") as anon:
        html = anon.get("/info/hilfe").text
        loaded = re.findall(r'(?:src|poster)="(/info/video/[^"]+)"', html)
        assert "/info/video/lehrkraefte/datei/lehrkraefte.mp4" in loaded
        assert "/info/video/lehrkraefte/datei/lehrkraefte-poster.jpg" in loaded
        for url in loaded:
            r = anon.get(url)
            assert r.status_code == 200 and "set-cookie" not in r.headers, url
        assert "set-cookie" not in anon.get("/info/video/lehrkraefte/datei/gibt-es-nicht.mp4").headers
        assert not anon.cookies
        r = anon.get("/info/video/lehrkraefte")
        assert r.status_code == 200 and "csrftoken=" in r.headers["set-cookie"]


# --- Öffentliche Hilfe: Karte in den Einstellungen --------------------------------


def test_public_help_card_in_system_settings(client, completed_setup, db, login):
    """Die Karte steht nur für Superadmins in den Einstellungen; ihre Hinweise stimmen."""
    def card(html: str) -> str:
        # Die Karte ist die letzte im Reiter „Allgemein“; dahinter folgt der nächste Reiter.
        start = html.index('data-hs="help-public-settings"')
        return html[start : html.index('role="tabpanel"', start)]

    _switches(db, links_enabled=False, scorm_enabled=False)
    html = client.get("/admin/settings").text
    part = card(html)
    assert "Hilfe öffentlich zeigen" in part
    assert 'x-model="form.help_public"' in part and "canEdit('help_public')" in part
    assert "save({help_public: !!form.help_public})" in part
    assert "https://share.example.org/info/hilfe" in part
    # Rechtstexte fehlen: deutlicher Hinweis, die Hilfe ist nicht öffentlich.
    assert 'data-hs="help-public-legal-missing"' in part
    assert "Impressum oder Datenschutz fehlt" in part
    # Wie viele Seiten öffentlich wären, und welche fehlen, weil ihre Funktion aus ist.
    assert "20 von 22 Hilfeseiten" in " ".join(part.split())
    hidden = part[part.index('data-hs="help-public-hidden"'):]
    assert "Linksammlung" in hidden and "SCORM-Pakete" in hidden and "Postkorb" not in hidden
    # Hinweis auf den Video-Schalter und auf die Kontaktadresse.
    assert "Videos für Lehrkräfte öffentlich zeigen" in part
    assert "Kontakt der Administration" in part
    assert "help_public: false" in html and "help_public_active: false" in html

    _legal(db)
    _switches(db)
    part = card(client.get("/admin/settings").text)
    assert 'data-hs="help-public-legal-missing"' not in part
    assert "22 von 22 Hilfeseiten" in " ".join(part.split())
    assert 'data-hs="help-public-hidden"' not in part

    # Admin ohne Superadmin-Rolle: keine Karte, nur je ein Satz.
    _account(db, "a@example.com", "admin")
    admin = login("a@example.com")
    html = admin.get("/admin/settings").text
    assert 'data-hs="help-public-settings"' not in html and "form.help_public\"" not in html
    video_card = html[html.index('data-hs="help-video-settings"'):]
    assert "Hilfe öffentlich zeigen" in video_card[: video_card.index("</div>\n  </div>")]
    contact_card = html[html.index('data-hs="admin-contact-settings"'):]
    assert "öffentlichen Hilfeseite" in contact_card[: contact_card.index("</div>\n  </div>")]

    # Die alte Adresse „System“ bleibt Superadmins vorbehalten.
    assert admin.get("/admin/system", follow_redirects=False).status_code == 403
