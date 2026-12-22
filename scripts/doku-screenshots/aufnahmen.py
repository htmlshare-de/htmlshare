"""Bildschirmfotos für die Hilfe (docs/hilfe/bilder) aus dem Demo-Stack.

Läuft im Playwright-Container (Image des Renderers) gegen einen Demo-Stack,
den ``prep.py`` vorbereitet hat — Aufruf siehe README.md daneben. Legt beim
ersten Lauf erfundene Inhalte an (Ordner, Seiten, Freigaben, Sendungen,
Eingaben) und nimmt danach jedes Bild aus der Liste ``SHOTS`` auf. Erneut
ausführbar: Vorhandenes wird nicht doppelt angelegt.

    aufnahmen.py                 alle Bilder
    aufnahmen.py freigaben wartung-2   nur Bilder, deren Name so beginnt

Umgebung: ``DOKU_JSON`` (Ausgabe von prep.py), ``DOKU_PORT`` (Port des
Demo-Stacks auf 127.0.0.1, Standard 18041), ``DOKU_OUT`` (Standard /out).
"""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import traceback
import zipfile
from datetime import datetime, timedelta, timezone

from playwright.sync_api import sync_playwright

from material import (
    FLUESSE,
    HAUPTSTAEDTE_V1,
    HAUPTSTAEDTE_V2,
    HAUPTSTAEDTE_V3,
    KLASSENARBEIT_LEHRKRAFT,
    KLIMAZONEN,
    kontinente_quiz,
    KONTINENTE_UEBERBLICK,
    scorm_package,
)

PORT = os.environ.get("DOKU_PORT", "18041")
OUT = os.environ.get("DOKU_OUT", "/out")
SHARE = "http://share.demo.example.org"
PAGES = "http://pages.demo.example.org"
ACCOUNTS = json.loads(os.environ["DOKU_JSON"])["accounts"]
VIEWPORT = {"width": 1440, "height": 900}

API_JS = """async ({method, path, json, form, files, binary}) => {
  const csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
  const opt = {method, credentials: 'same-origin', headers: {'X-CSRF-Token': csrf}};
  if (json !== null && json !== undefined) {
    opt.headers['Content-Type'] = 'application/json';
    opt.body = JSON.stringify(json);
  } else if (form || files) {
    const fd = new FormData();
    for (const [k, v] of Object.entries(form || {})) fd.append(k, v);
    for (const f of (files || [])) {
      const bin = atob(f.b64);
      const u = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) u[i] = bin.charCodeAt(i);
      fd.append(f.field, new Blob([u], {type: f.type}), f.name);
    }
    opt.body = fd;
  }
  const r = await fetch(path, opt);
  if (binary) {
    const buf = new Uint8Array(await r.arrayBuffer());
    let s = '';
    for (let i = 0; i < buf.length; i += 0x8000) s += String.fromCharCode.apply(null, buf.subarray(i, i + 0x8000));
    return {status: r.status, b64: btoa(s)};
  }
  const t = await r.text();
  let d = null;
  try { d = JSON.parse(t); } catch (e) {}
  return {status: r.status, data: d, text: t.slice(0, 400)};
}"""

HIGHLIGHT_JS = """(sel) => {
  // Manche IDs gibt es doppelt (Dialoge für Seiten und Ordner): das sichtbare nehmen.
  const el = [...document.querySelectorAll(sel)].find((e) => e.offsetParent !== null || e.getClientRects().length);
  if (!el) return false;
  el.style.outline = '3px solid #dc3545';
  el.style.outlineOffset = '3px';
  el.style.borderRadius = el.style.borderRadius || '6px';
  return true;
}"""


def api(page, method, path, *, json=None, form=None, files=None, binary=False, ok=(200, 201, 202, 204)):
    res = page.evaluate(
        API_JS,
        {"method": method, "path": path, "json": json, "form": form, "files": files, "binary": binary},
    )
    if res["status"] not in ok:
        raise RuntimeError(f"{method} {path} → {res['status']}: {res.get('text')}")
    if binary:
        return base64.b64decode(res["b64"])
    data = res.get("data")
    return data.get("data") if isinstance(data, dict) and "data" in data else data


def upload(name: str, content: bytes, mime: str = "text/html") -> list[dict]:
    return [{"field": "file", "name": name, "type": mime, "b64": base64.b64encode(content).decode()}]


class Demo:
    """Browser, je Konto ein angemeldeter Kontext, und die angelegten Inhalte."""

    def __init__(self, browser):
        self.browser = browser
        self._pages: dict[str, object] = {}
        self.last_anonymous = None
        self.ids: dict[str, object] = {}

    def new_context(self, **kw):
        return self.browser.new_context(viewport=VIEWPORT, locale="de-DE", timezone_id="Europe/Berlin", **kw)

    def user(self, local: str):
        """Angemeldete Seite des Kontos (ein Tab je Konto, wird wiederverwendet)."""
        if local not in self._pages:
            acc = ACCOUNTS[local]
            page = self.new_context().new_page()
            page.goto(SHARE + "/anmelden")
            page.fill("#email", acc["email"])
            page.fill("#password", acc["password"])
            page.click("button[type=submit]")
            page.wait_for_url("**/dashboard*", timeout=20000)
            self._pages[local] = page
        return self._pages[local]

    def anonymous(self):
        self.last_anonymous = self.new_context().new_page()
        return self.last_anonymous


# --- Inhalte anlegen ------------------------------------------------------------


def by(items, key, value):
    return next((i for i in items if i.get(key) == value), None)


def all_folders(page) -> list[dict]:
    """Ordnerbaum der API als flache Liste."""
    flat, todo = [], list(api(page, "GET", "/api/v1/folders"))
    while todo:
        folder = todo.pop(0)
        flat.append(folder)
        todo.extend(folder.get("children") or [])
    return flat


def ensure_folder(page, name, parent_id=None):
    found = [f for f in all_folders(page) if f["name"] == name and f.get("parent_id") == parent_id]
    for extra in found[1:]:  # Reste früherer Läufe
        api(page, "DELETE", f"/api/v1/folders/{extra['id']}", json={"delete_folder_ids": [extra["id"]]})
    if found:
        return found[0]["id"]
    return api(page, "POST", "/api/v1/folders", json={"name": name, "parent_id": parent_id})["id"]


def ensure_tag(page, name, color):
    tag = by(api(page, "GET", "/api/v1/tags"), "name", name)
    if tag:
        return tag["id"]
    return api(page, "POST", "/api/v1/tags", json={"name": name, "color": color})["id"]


def ensure_page(page, title, content, *, folder_id=None, public=True, kind="auto", filename="index.html", mime="text/html"):
    existing = by(api(page, "GET", "/api/v1/pages?limit=200"), "title", title)
    if existing:
        return existing, False
    form = {"title": title, "is_public": "true" if public else "false", "kind": kind}
    if folder_id is not None:
        form["folder_id"] = str(folder_id)
    created = api(page, "POST", "/api/v1/pages", form=form, files=upload(filename, content, mime))
    return by(api(page, "GET", "/api/v1/pages?limit=200"), "title", title) or created, True


def iso(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def day(days: int) -> str:
    """Kalendertag in ``days`` Tagen als JJJJ-MM-TT (für Datumsfelder)."""
    return (datetime.now(timezone.utc) + timedelta(days=days)).date().isoformat()


def remove_imported(page, folder_name: str) -> None:
    """Ordner aus einem früheren Paket-Import samt Seiten endgültig entfernen."""
    for folder in [f for f in all_folders(page) if f["name"] == folder_name]:
        for item in api(page, "GET", "/api/v1/pages?limit=200"):
            if item.get("folder_id") == folder["id"]:
                api(page, "DELETE", f"/api/v1/pages/{item['id']}?purge=true")
        api(page, "DELETE", f"/api/v1/folders/{folder['id']}", json={"delete_folder_ids": [folder["id"]]})


def setup(demo: Demo) -> None:
    ids = demo.ids
    l1 = demo.user("lehrkraft1")
    api(l1, "POST", "/api/v1/me/ui-mode", json={"mode": "expert"})
    remove_imported(l1, "Kontinente")

    ids["erdkunde"] = ensure_folder(l1, "Erdkunde 7b")
    ids["europa"] = ensure_folder(l1, "Europa", ids["erdkunde"])
    ids["mathe"] = ensure_folder(l1, "Mathe 6a")
    ids["tag_ka"] = ensure_tag(l1, "Klassenarbeit", "#dc3545")
    ids["tag_station"] = ensure_tag(l1, "Station", "#198754")

    haupt, new = ensure_page(l1, "Hauptstädte Europas", HAUPTSTAEDTE_V1, folder_id=ids["erdkunde"])
    ids["haupt"] = haupt["id"]
    if new:
        for note, content in (("Karte ergänzt", HAUPTSTAEDTE_V2), ("Aufgabe 4 neu", HAUPTSTAEDTE_V3)):
            api(l1, "POST", f"/api/v1/pages/{haupt['id']}/upload", form={"note": note}, files=upload("index.html", content))
        api(l1, "PUT", f"/api/v1/pages/{haupt['id']}/tags", json={"tag_ids": [ids["tag_station"]]})
    fluesse, _ = ensure_page(l1, "Flüsse in Deutschland", FLUESSE, folder_id=ids["europa"])
    ids["fluesse"] = fluesse["id"]
    # Lehrkraft-Fassung: wird trotz „öffentlich“ privat angelegt (Datenschutz-Check).
    lehrkraft, _ = ensure_page(l1, LEHRKRAFT_TITEL, KLASSENARBEIT_LEHRKRAFT, folder_id=ids["erdkunde"])
    ids["lehrkraft_seite"] = lehrkraft["id"]

    pages = api(l1, "GET", "/api/v1/pages?limit=200")
    bruch = by(pages, "title", "Bruchrechnen – Übungsblatt")
    wochenplan = by(pages, "title", "Wochenplan 7b")
    for p in (bruch, wochenplan):
        if p and p.get("folder_id") != ids["mathe"]:
            api(l1, "PUT", f"/api/v1/pages/{p['id']}", json={"folder_id": ids["mathe"]})
    if bruch and not bruch.get("tags"):
        api(l1, "PUT", f"/api/v1/pages/{bruch['id']}/tags", json={"tag_ids": [ids["tag_ka"]]})

    # Freigaben der Seite „Hauptstädte Europas“: 7a (Einsammeln), 7b (Passwort,
    # läuft bald ab), dazu je eine unbegrenzte und eine abgelaufene woanders.
    shares = api(l1, "GET", f"/api/v1/pages/{haupt['id']}/shares")
    first = shares[0]
    if first["name"] != "Klasse 7a":
        api(l1, "PUT", f"/api/v1/page-shares/{first['id']}", json={"name": "Klasse 7a", "is_public": True, "responses_mode": "collect"})
    if not by(shares, "name", "Klasse 7b"):
        api(l1, "POST", f"/api/v1/pages/{haupt['id']}/shares",
            json={"name": "Klasse 7b", "is_public": True, "password": "erdkunde-7b", "expires_at": iso(10), "responses_mode": "resume"})
    shares = api(l1, "GET", f"/api/v1/pages/{haupt['id']}/shares")
    ids["share_7a"] = by(shares, "name", "Klasse 7a")
    ids["share_7b"] = by(shares, "name", "Klasse 7b")
    # „Läuft bald ab“ bei jedem Lauf neu setzen, sonst ist 7b nach zehn Tagen abgelaufen.
    api(l1, "PUT", f"/api/v1/page-shares/{ids['share_7b']['id']}", json={"expires_at": iso(10)})
    fl_share = api(l1, "GET", f"/api/v1/pages/{fluesse['id']}/shares")[0]
    if fl_share.get("expires_at"):
        api(l1, "PUT", f"/api/v1/page-shares/{fl_share['id']}", json={"name": "Dauerlink", "expires_at": None})
    if bruch:
        ids["share_expired"] = api(l1, "GET", f"/api/v1/pages/{bruch['id']}/shares")[0]["id"]

    scorm, _ = ensure_page(l1, "Wetter und Klima (Lernpaket)", scorm_package(), folder_id=ids["erdkunde"],
                           kind="scorm", filename="wetter-und-klima.zip", mime="application/zip")
    ids["scorm"] = scorm["id"]
    sc_share = api(l1, "GET", f"/api/v1/pages/{scorm['id']}/shares")[0]
    if sc_share.get("responses_mode") != "resume":
        api(l1, "PUT", f"/api/v1/page-shares/{sc_share['id']}", json={"responses_mode": "resume", "is_public": True})
    ids["scorm_slug"] = sc_share["slug"]

    # Zweites Konto: Ordner an Lena senden, Paket mit verlinkten Seiten bauen.
    l2 = demo.user("lehrkraft2")
    api(l2, "POST", "/api/v1/me/ui-mode", json={"mode": "expert"})
    f2 = ensure_folder(l2, "Erdkunde 7b")
    _, new_klima = ensure_page(l2, "Klimazonen der Erde", KLIMAZONEN, folder_id=f2)
    if new_klima:
        api(l2, "POST", "/api/v1/transfers",
            json={"folder_ids": [f2], "recipient_ids": [ACCOUNTS["lehrkraft1"]["id"]],
                  "note": "Für die 7b — gern anpassen!"})
    f3 = ensure_folder(l2, "Kontinente")
    ueber, _ = ensure_page(l2, "Kontinente – Überblick", KONTINENTE_UEBERBLICK, folder_id=f3)
    slug = api(l2, "GET", f"/api/v1/pages/{ueber['id']}/shares")[0]["slug"]
    ensure_page(l2, "Kontinente – Quiz", kontinente_quiz(f"https://pages.demo.example.org/p/{slug}"), folder_id=f3)
    ids["paket"] = api(l2, "POST", "/api/v1/exports", json={"folder_ids": [f3]}, binary=True)

    # Drei Schüler:innen bearbeiten die Seite über die Freigabe „Klasse 7a“.
    results = api(l1, "GET", f"/api/v1/page-shares/{ids['share_7a']['id']}/responses", ok=(200, 404))
    if not results:
        for answers in (("Paris", "Rom", "Madrid"), ("Paris", "Rom", ""), ("Paris", "Mailand", "Madrid")):
            kid = demo.anonymous()
            kid.goto(f"{PAGES}/p/{ids['share_7a']['slug']}")
            for field, value in zip(("#frankreich", "#italien", "#spanien"), answers):
                if value:
                    kid.fill(field, value)
            kid.wait_for_timeout(2500)
            kid.context.close()


# --- Aufnahme-Hilfen --------------------------------------------------------------


def set_mode(page, mode: str) -> None:
    api(page, "POST", "/api/v1/me/ui-mode", json={"mode": mode})


def dashboard(page, mode: str = "expert", folder: str | None = None):
    set_mode(page, mode)
    page.goto(SHARE + "/dashboard")
    page.wait_for_selector("section.hl-main .row.g-3 .card", timeout=20000)
    if folder:
        page.locator("aside#hl-sidebar .hl-folder-row", has_text=folder).first.click()
        page.wait_for_timeout(600)
    page.wait_for_timeout(800)
    return page


def tile_menu(page, title: str):
    card = page.locator("section.hl-main .row.g-3 .card", has=page.locator(f"h3:text-is('{title}')")).first
    card.scroll_into_view_if_needed()
    card.locator(".dropdown > button[data-bs-toggle=dropdown]").click()
    page.wait_for_selector(".dropdown-menu.show")
    return card


def menu_item(page, icon: str):
    page.locator(f".dropdown-menu.show button.dropdown-item:has(i.{icon})").first.click()
    page.wait_for_timeout(700)


def snap(page, area: str, name: str, highlight: str | None = None, scroll_to: str | None = None):
    if scroll_to:
        page.locator(scroll_to).first.scroll_into_view_if_needed()
        page.evaluate("(s) => { const e = document.querySelector(s); if (e) window.scrollTo(0, Math.max(0, e.getBoundingClientRect().top + window.scrollY - 90)); }", scroll_to)
        page.wait_for_timeout(300)
    if highlight:
        page.evaluate(HIGHLIGHT_JS, highlight)
    page.wait_for_timeout(300)
    target = os.path.join(OUT, "bilder", area, name)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    page.screenshot(path=target)
    print(f"ok   {area}/{name}")


# --- Lehrkräfte ---------------------------------------------------------------------

L = "lehrkraefte"


def schnellstart_1(d):
    p = dashboard(d.user("lehrkraft1"), "standard")
    snap(p, L, "schnellstart-1.png", "[data-tour=upload]")


def schnellstart_2(d):
    p = dashboard(d.user("lehrkraft1"), "standard", "Erdkunde 7b")
    tile_menu(p, "Hauptstädte Europas")
    snap(p, L, "schnellstart-2.png", ".dropdown-menu.show")


def hochladen_1(d):
    p = dashboard(d.user("lehrkraft1"))
    p.click("[data-tour=upload] button.dropdown-toggle-split")
    p.wait_for_selector("[data-tour=upload-menu]")
    snap(p, L, "hochladen-1.png", "[data-tour=upload-menu]")


def hochladen_2(d):
    p = dashboard(d.user("lehrkraft1"))
    p.click("[data-tour=upload] button.dropdown-toggle-split")
    p.locator("[data-tour=upload-menu] button.dropdown-item:has(i.bi-code-slash)").click()
    p.wait_for_selector("#paste-title")
    p.fill("#paste-title", "Hauptstädte Europas")
    p.select_option("#paste-folder", label="Erdkunde 7b")
    p.locator("textarea[x-ref=pasteCode]").fill(HAUPTSTAEDTE_V1.decode("utf-8"))
    p.wait_for_timeout(500)
    snap(p, L, "hochladen-2.png")


def ordner_und_tags_1(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    row = p.locator("aside#hl-sidebar .hl-folder-row", has_text="Erdkunde 7b").first
    caret = row.locator("[aria-label='Unterordner aufklappen']")
    if caret.count():
        caret.first.click()
        p.wait_for_timeout(500)
    snap(p, L, "ordner-und-tags-1.png", "aside#hl-sidebar button[title='Neuer Ordner']")


def _properties(p, title, tab="Freigaben"):
    tile_menu(p, title)
    menu_item(p, "bi-sliders")
    p.locator(f".modal .nav-tabs .nav-link:text-is('{tab}'):visible").first.click()
    p.wait_for_timeout(700)


def freigaben_1(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    _properties(p, "Hauptstädte Europas")
    snap(p, L, "freigaben-1.png", ".modal.show .list-group, .modal[style*='block'] .list-group")


def freigaben_2(d):
    p = d.user("lehrkraft1")
    p.goto(SHARE + "/freigaben")
    p.wait_for_selector("tr[id^=freigabe-]")
    snap(p, L, "freigaben-2.png", "tr[id^=freigabe-] button.btn-outline-primary")


def versionen_1(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    tile_menu(p, "Hauptstädte Europas")
    menu_item(p, "bi-clock-history")
    p.wait_for_selector(".modal table tr.table-success")
    snap(p, L, "versionen-1.png", ".modal table button.btn-outline-primary")


def eingaben_speichern_1(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    _properties(p, "Hauptstädte Europas")
    p.locator(".modal .list-group-item button[title='Bearbeiten']:visible").first.click()
    p.locator("#sm-responses:visible").first.wait_for()
    p.locator("#sm-responses:visible").first.scroll_into_view_if_needed()
    snap(p, L, "eingaben-speichern-1.png", "#sm-responses")


def eingaben_speichern_2(d):
    p = d.user("lehrkraft1")
    p.goto(f"{SHARE}/ergebnisse/{d.ids['share_7a']['id']}")
    p.wait_for_selector("main table.table tbody tr")
    snap(p, L, "eingaben-speichern-2.png", "a[href*='responses/export?format=csv']")


def postkorb_1(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    tile_menu(p, "Hauptstädte Europas")
    menu_item(p, "bi-send")
    p.wait_for_selector("#send-search")
    for name in ("Mira", "Jonas"):
        p.fill("#send-search", name)
        p.wait_for_timeout(700)
        p.locator("#send-people [role=option], #send-people button, #send-people li").first.click()
        p.wait_for_timeout(300)
    p.fill("#send-note", "Für die 7b — gern anpassen!")
    p.click("#send-search")
    p.wait_for_timeout(600)
    snap(p, L, "postkorb-1.png", "#send-search")
    p.keyboard.press("Escape")


def postkorb_2(d):
    p = d.user("lehrkraft1")
    p.goto(SHARE + "/postkorb")
    p.wait_for_selector("main .card button.btn-success")
    toggle = p.locator("main .card", has=p.locator("button.btn-success")).first.get_by_text("Inhalt anzeigen")
    if toggle.count():
        toggle.first.click()
        p.wait_for_timeout(700)
    snap(p, L, "postkorb-2.png", "main .card button.btn-success")


def export_import_1(d):
    p = dashboard(d.user("lehrkraft1"))
    p.locator("input[x-ref=zipInput]").set_input_files(
        {"name": "Kontinente.htmlshare.zip", "mimeType": "application/zip", "buffer": d.ids["paket"]}
    )
    p.wait_for_selector("[data-testid=relink-modal]", state="visible", timeout=30000)
    p.wait_for_timeout(500)
    snap(p, L, "export-import-1.png", "[data-testid=relink-modal] .btn-primary")


def _backup_ready(p):
    backups = api(p, "GET", "/api/v1/me/backups")
    done = [b for b in backups if b.get("status") in ("ready", "done", "finished")]
    if not done:
        api(p, "POST", "/api/v1/me/backups", json={})
        for _ in range(60):
            p.wait_for_timeout(2000)
            backups = api(p, "GET", "/api/v1/me/backups")
            done = [b for b in backups if b.get("status") in ("ready", "done", "finished")]
            if done:
                break
        else:
            raise RuntimeError(f"Sicherung wird nicht fertig: {backups}")
    return done[0]


def sicherung_1(d):
    p = d.user("lehrkraft1")
    p.goto(SHARE + "/profil")
    _backup_ready(p)
    p.goto(SHARE + "/profil#sicherung")
    p.reload()
    p.wait_for_selector("[data-hs=backup-download]")
    snap(p, L, "sicherung-1.png", "[data-hs=backup-create]", scroll_to="#sicherung")


def sicherung_2(d):
    p = d.user("lehrkraft1")
    p.goto(SHARE + "/profil")
    backup = _backup_ready(p)
    ident = backup.get("uuid") or backup.get("id")
    data = api(p, "GET", f"/api/v1/me/backups/{ident}/download", binary=True)
    p.goto(SHARE + "/profil#sicherung")
    p.reload()
    p.locator("[data-hs=backup-import-file]").set_input_files(
        {"name": "htmlshare-sicherung.zip", "mimeType": "application/zip", "buffer": data}
    )
    p.wait_for_selector("[data-hs=backup-import-preview]", state="visible", timeout=60000)
    snap(p, L, "sicherung-2.png", "[data-hs=backup-import-preview]", scroll_to="[data-hs=backup-import]")


def scorm_1(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    snap(p, L, "scorm-1.png", "[data-tour=scorm]")


def scorm_2(d):
    kid = d.anonymous()
    kid.goto(f"{PAGES}/p/{d.ids['scorm_slug']}")
    kid.wait_for_selector("#hs-player")
    kid.wait_for_timeout(2500)
    snap(kid, L, "scorm-2.png")
    kid.context.close()


def ki_1(d):
    p = d.user("lehrkraft1")
    set_mode(p, "expert")
    p.goto(SHARE + "/hilfe/ki-prompt")
    p.wait_for_selector("#ki-prompt-copy")
    snap(p, L, "ki-1.png", "#ki-prompt-copy")


def ki_2(d):
    # Seit 0.36.0 im Standardmodus: so sehen Lehrkräfte die Karte zuerst.
    p = d.user("lehrkraft1")
    set_mode(p, "standard")
    p.goto(SHARE + "/einstellungen#ki-assistenten")
    p.wait_for_selector("[data-hs=mcp-steps]")
    snap(p, L, "ki-2.png", "[data-hs=mcp-steps]", scroll_to="#ki-assistenten")


LEHRKRAFT_TITEL = "Klassenarbeit Europa – Lehrkraft"


def ki_3(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    card = p.locator(
        "section.hl-main .row.g-3 .card", has=p.locator(f"h3:text-is('{LEHRKRAFT_TITEL}')")
    ).first
    card.scroll_into_view_if_needed()
    card.locator("button:has(i.bi-shield-exclamation)").click()
    p.wait_for_selector("[data-hs=privacy-content]")
    p.wait_for_timeout(500)
    snap(p, L, "ki-3.png", "[data-hs=privacy-content]")


def ki_4(d):
    p = dashboard(d.user("lehrkraft1"), "expert", "Erdkunde 7b")
    _properties(p, LEHRKRAFT_TITEL)
    p.locator(".modal button[title='Bearbeiten']:visible").first.click()
    box = p.locator("#sm-public:visible").first
    box.wait_for()
    if not box.is_checked():
        box.check()
    p.locator(".modal .card button.btn-primary:visible", has_text="Speichern").first.click()
    p.wait_for_selector("[data-hs=teacher-confirm]:visible")
    # Der Dialog scrollt in sich: die Rückfrage in die Mitte holen.
    p.locator("[data-hs=teacher-confirm]:visible").first.evaluate(
        "(e) => e.scrollIntoView({block: 'center'})"
    )
    p.wait_for_timeout(400)
    # Nicht bestätigen: Die Freigabe bleibt privat, das Bild ist wiederholbar.
    snap(p, L, "ki-4.png", ".modal[style*='block'] [data-hs=teacher-confirm]")


def api_tokens_1(d):
    p = d.user("lehrkraft1")
    set_mode(p, "expert")
    p.goto(SHARE + "/einstellungen")
    p.wait_for_selector("[data-hs=token-create]")
    p.locator("[data-hs=token-create] input[type=text]").first.fill("Skript Wochenplan")
    box = p.locator("#sc-pages\\:upload")
    if box.count() and not box.is_checked():
        box.check()
    # Ab der Überschrift „API-Tokens“ (Abschnitt der Seite „KI & Verbindungen“, 0.36.0)
    snap(p, L, "api-tokens-1.png", "[data-hs=token-create]", scroll_to="[data-hs=api-tokens-heading]")


def profil_1(d):
    p = d.user("lehrkraft1")
    p.goto(SHARE + "/profil")
    p.wait_for_selector("#pf-first")
    snap(p, L, "profil-1.png")


def befristetes_konto_1(d):
    p = dashboard(d.user("paul.kramer"), "standard")
    p.wait_for_selector("[data-hs=account-expiry-banner]")
    snap(p, L, "befristetes-konto-1.png", "[data-hs=account-expiry-banner]")


def befristetes_konto_2(d):
    # Abgelaufenes Konto: Die Anmeldung führt nur auf die Seite „Konto abgelaufen“.
    acc = ACCOUNTS["greta.sommer"]
    p = d.new_context().new_page()
    d.last_anonymous = p
    p.goto(SHARE + "/anmelden")
    p.fill("#email", acc["email"])
    p.fill("#password", acc["password"])
    p.click("button[type=submit]")
    p.wait_for_url("**/konto-abgelaufen*", timeout=20000)
    p.wait_for_selector("[data-testid=expired-download]", state="visible", timeout=120000)
    snap(p, L, "befristetes-konto-2.png", "[data-testid=expired-download]")
    p.context.close()


def modus_1(d):
    p = dashboard(d.user("lehrkraft1"), "standard")
    p.click("[data-tour=account] > a.dropdown-toggle")
    p.wait_for_selector("[data-hs=ui-mode]")
    snap(p, L, "modus-1.png", "[data-hs=ui-mode]")
    set_mode(p, "expert")


def schueleransicht_1(d):
    kid = d.anonymous()
    kid.goto(f"{PAGES}/p/{d.ids['share_7b']['slug']}")
    kid.wait_for_selector("#password")
    snap(kid, L, "schueleransicht-1.png")
    kid.context.close()


def schueleransicht_2(d):
    kid = d.anonymous()
    kid.goto(f"{PAGES}/p/{d.ids['share_7b']['slug']}")
    kid.fill("#password", "erdkunde-7b")
    kid.click("form[action$='/unlock'] button[type=submit]")
    kid.wait_for_selector("#frankreich")
    kid.fill("#frankreich", "Paris")
    kid.fill("#italien", "Rom")
    kid.wait_for_timeout(2500)
    for _ in range(4):
        kid.locator(".pill").first.click()
        kid.wait_for_timeout(800)
        if kid.locator(".panel").count():
            break
    snap(kid, L, "schueleransicht-2.png")
    kid.context.close()


# --- Administration -----------------------------------------------------------------

A = "admin"


def admin_page(d, path, wait):
    p = d.user("admin")
    p.goto(SHARE + path)
    p.wait_for_selector(wait, timeout=20000, state="attached")
    # Einstellungen mit Reitern (0.42.0): den Reiter öffnen, in dem das Element steht.
    tab = p.evaluate(
        "s => { const el = document.querySelector(s); const pane = el && el.closest('[data-tab]');"
        " return pane ? pane.dataset.tab : null; }", wait)
    if tab:
        p.click(f"[data-hs=settings-tab-{tab}]")
    p.wait_for_selector(wait, timeout=20000)
    p.wait_for_timeout(900)
    return p


def index_1(d):
    """Startseite „Übersicht“ des Admin-Bereichs (0.42.0)."""
    p = admin_page(d, "/admin", "[data-hs=admin-tile-instance]")
    snap(p, A, "index-1.png", "[data-hs=admin-tile-instance]")


def konfiguration_1(d):
    p = admin_page(d, "/admin/settings", "input[x-model='form.app_name']")
    snap(p, A, "konfiguration-1.png")


def konfiguration_2(d):
    p = admin_page(d, "/admin/settings", "#zwei-faktor")
    snap(p, A, "konfiguration-2.png", "#zwei-faktor", scroll_to="#zwei-faktor")


def konfiguration_3(d):
    p = admin_page(d, "/admin/settings", "[data-hs=account-expiry-card]")
    snap(p, A, "konfiguration-3.png", "[data-hs=account-expiry-card]", scroll_to="[data-hs=account-expiry-card]")


def konfiguration_5(d):
    """Verlauf der Zugriffsgrenzen; die Einträge legt ``prep.py`` an."""
    p = admin_page(d, "/admin/settings", "[data-hs=limits-subjects]")
    p.wait_for_timeout(1500)
    snap(p, A, "konfiguration-5.png", "[data-hs=limits-add-net]", scroll_to="#zugriffsgrenzen-verlauf")


def konfiguration_4(d):
    p = admin_page(d, "/admin/settings", "[data-testid=iserv-markers]")
    snap(p, A, "konfiguration-4.png", "[data-testid=iserv-markers]", scroll_to="label[for=iservMarkerNeu]")


def rollen_und_rechte_1(d):
    p = admin_page(d, "/admin/permissions", "main table.table-hover tbody tr")
    snap(p, A, "rollen-und-rechte-1.png", "ul.nav.nav-tabs")


def rollen_und_rechte_2(d):
    p = admin_page(d, "/admin/permissions", "main table.table-hover tbody tr")
    p.locator("ul.nav.nav-tabs button.nav-link", has_text="Standardmodus").click()
    p.wait_for_selector("[data-hs=ui-mode-tab]", state="visible")
    snap(p, A, "rollen-und-rechte-2.png", "#ui-default-mode")


def benutzer_1(d):
    ensure_invited_teacher(d.user("admin"))
    p = admin_page(d, "/admin/users", "main table.table-hover tbody tr")
    snap(p, A, "benutzer-1.png", "button[\\@click='openInvite()']")


def benutzer_2(d):
    p = admin_page(d, "/admin/users", "main table.table-hover tbody tr")
    row = p.locator("main table.table-hover tbody tr", has_text="Lena Berger").first
    row.locator("button[data-bs-toggle=dropdown]").click()
    p.wait_for_selector("tbody tr .dropdown-menu.show")
    snap(p, A, "benutzer-2.png", "tbody tr .dropdown-menu.show")


def benutzer_3(d):
    p = admin_page(d, "/admin/users", "main table.table-hover tbody tr")
    row = p.locator("main table.table-hover tbody tr", has_text="Paul Kramer").first
    row.locator("button[data-bs-toggle=dropdown]").click()
    p.locator("tbody tr .dropdown-menu.show button.dropdown-item", has_text="Bearbeiten").first.click()
    p.wait_for_selector("#editValidUntil", state="visible")
    p.wait_for_timeout(500)
    snap(p, A, "benutzer-3.png", "#editValidUntil")
    p.keyboard.press("Escape")


def _ensure_invites(p):
    invites = api(p, "GET", "/api/v1/admin/signup-invites")
    if not invites:
        api(p, "POST", "/api/v1/admin/signup-invites",
            json={"kind": "batch", "label": "Kollegium St. Beispiel", "count": 12, "storage_mb": 25, "expires_at": iso(30)})
        api(p, "POST", "/api/v1/admin/signup-invites",
            json={"kind": "pool", "label": "Fortbildung KI-Seiten", "count": 40, "storage_mb": 25, "expires_at": iso(14)})
        invites = api(p, "GET", "/api/v1/admin/signup-invites")
    if not by(invites, "label", "Fortbildung Lernseiten (befristet)"):
        api(p, "POST", "/api/v1/admin/signup-invites",
            json={"kind": "pool", "label": "Fortbildung Lernseiten (befristet)", "count": 25, "storage_mb": 25,
                  "expires_at": iso(14), "account_valid_until": day(150)})


def einladungscodes_1(d):
    p = d.user("admin")
    p.goto(SHARE + "/admin/einladungen")
    _ensure_invites(p)
    p = admin_page(d, "/admin/einladungen", "main table.table-hover tbody tr")
    snap(p, A, "einladungscodes-1.png", "button[\\@click='openCreate()']")


def einladungscodes_2(d):
    p = admin_page(d, "/admin/einladungen", "button[\\@click='openCreate()']")
    p.click("button[\\@click='openCreate()']")
    p.wait_for_selector("#invLabel", state="visible")
    p.fill("#invLabel", "Fortbildung KI-Seiten")
    p.fill("#invAccountUntil", day(150))
    snap(p, A, "einladungscodes-2.png", "#invAccountUntil")
    p.keyboard.press("Escape")


def nutzungsbedingungen_1(d):
    p = admin_page(d, "/admin/nutzungsbedingungen", "textarea[x-model='form.text']")
    snap(p, A, "nutzungsbedingungen-1.png", "#trivial")


def wartung_1(d):
    p = admin_page(d, "/admin/mitteilungen", "input[x-model='banner.text']")
    p.fill("input[x-model='banner.text']", "Update am Mittwoch 18:00–18:30, kurze Downtime möglich.")
    snap(p, A, "wartung-1.png", "input[x-model='banner.text']")


def wartung_2(d):
    p = admin_page(d, "/admin/updates", "[data-hs=updates-card]")
    p.wait_for_timeout(1500)
    snap(p, A, "wartung-2.png", "[data-hs=updates-card]", scroll_to="#updates")


def wartung_3(d):
    # Update-Info mit gestalteter Vorlage (0.37.0): Vorlage ist vorausgewählt, Vorschau zeigen.
    p = admin_page(d, "/admin/mitteilungen", "[data-hs=changelog-template]")
    p.wait_for_selector("[data-hs=changelog-template] option[value='0.36.0-ki-assistent']", state="attached")
    p.locator("[data-hs=changelog-card] button", has_text="Vorschau").first.click()
    p.wait_for_selector("[data-hs=changelog-card] iframe", state="visible")
    p.wait_for_timeout(1200)
    snap(p, A, "wartung-3.png", "[data-hs=changelog-template]", scroll_to="#update-info")


def audit_log_1(d):
    p = admin_page(d, "/admin/audit", "main table tbody tr")
    snap(p, A, "audit-log-1.png", "input[x-model='filter.action']")


def ensure_invited_teacher(p) -> None:
    """Eine von der Demo-Admin eingeladene Lehrkraft (idempotent) — sonst steht
    bei allen Demo-Konten „Zugang: nicht erfasst“."""
    users = api(p, "GET", "/api/v1/admin/users?limit=500")
    if not any(u["display_name"] == "Nele Brandt" for u in users):
        api(p, "POST", "/api/v1/admin/users",
            json={"first_name": "Nele", "last_name": "Brandt", "email": "nele.brandt@demo.example.org",
                  "role": "teacher", "mode": "invite"})


def audit_log_2(d):
    """Schnellfilter „Zugänge“: wer wem ein Konto gegeben hat, mit Namen."""
    ensure_invited_teacher(d.user("admin"))
    p = admin_page(d, "/admin/audit", "main table tbody tr")
    p.click("[data-hs=audit-access]")
    p.wait_for_timeout(900)
    snap(p, A, "audit-log-2.png", "[data-hs=audit-access]")


def partner_apps_1(d):
    p = d.user("admin")
    p.goto(SHARE + "/admin/partner")
    if not api(p, "GET", "/api/v1/admin/partner-apps")["apps"]:
        api(p, "POST", "/api/v1/admin/partner-apps", json={"name": "Scormit", "expires_in_days": 365})
    p = admin_page(d, "/admin/partner", "[data-hs=admin-partner]")
    snap(p, A, "partner-apps-1.png", "[data-hs=partner-links]")


def backup_und_update_1(d):
    p = admin_page(d, "/admin/updates", "#updatesUiOn")
    snap(p, A, "backup-und-update-1.png", "#updatesUiOn", scroll_to="#updates-schalter")

# --- Gruppen (ADR 0010) ------------------------------------------------------------
#
# Die übrigen Bilder zeigen eine Instanz ohne Gruppen. Deshalb schaltet jedes
# Gruppen-Bild die Funktion ein, nimmt auf und schaltet sie wieder aus;
# Gruppen, Zuordnungen und Regeln bleiben dabei gespeichert.

GRUPPE_KOLLEGIUM = "Kollegium St. Beispiel"
GRUPPE_FORTBILDUNG = "Fortbildung KI-Seiten"
GRUPPE_PARTNER = "Partnerschule Musterstadt"


def _groups_on(p):
    """Gruppen einschalten und die Demo-Gruppen samt Regeln herstellen (idempotent)."""
    state = api(p, "GET", "/api/v1/admin/groups")
    if not state["enabled"]:
        body = {} if state.get("previous_default_name") else {"name": GRUPPE_KOLLEGIUM}
        api(p, "POST", "/api/v1/admin/groups/enable", json=body)
        state = api(p, "GET", "/api/v1/admin/groups")
    groups = {g["name"]: g for g in state["groups"]}
    for name in (GRUPPE_FORTBILDUNG, GRUPPE_PARTNER):
        if name not in groups:
            groups[name] = api(p, "POST", "/api/v1/admin/groups", json={"name": name})
    course = groups[GRUPPE_FORTBILDUNG]["id"]
    users = api(p, "GET", "/api/v1/admin/users?group=all&limit=500")
    for user in users:
        if user["display_name"] in ("Paul Kramer", "Greta Sommer") and user["group_id"] != course:
            api(p, "PUT", f"/api/v1/admin/users/{user['id']}", json={"group_id": course})
    api(p, "PUT", f"/api/v1/admin/groups/{course}/rules",
        json={"denied": ["feature.github", "tokens.create", "tokens.mcp"],
              "default_storage_mb": 25, "max_users": 40})
    return groups


def _groups_off(p):
    if api(p, "GET", "/api/v1/admin/groups")["enabled"]:
        api(p, "POST", "/api/v1/admin/groups/disable")


def _with_groups(d, shot):
    p = d.user("admin")
    p.goto(SHARE + "/admin/gruppen")
    _groups_on(p)
    try:
        shot(p)
    finally:
        p.goto(SHARE + "/admin/gruppen")
        _groups_off(p)


def gruppen_1(d):
    def shot(p):
        p.goto(SHARE + "/admin/gruppen")
        p.wait_for_selector("[data-hs=group-rules]", timeout=20000)
        p.wait_for_timeout(700)
        snap(p, A, "gruppen-1.png", "[data-hs=group-rules]")

    _with_groups(d, shot)


def gruppen_2(d):
    def shot(p):
        p.goto(SHARE + "/admin/gruppen")
        p.wait_for_selector("[data-hs=group-rules]", timeout=20000)
        row = p.locator("main table.table-hover tbody tr", has_text=GRUPPE_FORTBILDUNG).first
        row.locator("[data-hs=group-rules]").click()
        p.wait_for_selector("#ruleMaxUsers", state="visible")
        p.wait_for_timeout(700)
        snap(p, A, "gruppen-2.png", "#ruleMaxUsers")
        p.keyboard.press("Escape")

    _with_groups(d, shot)


def gruppen_3(d):
    def shot(p):
        groups = {g["name"]: g for g in api(p, "GET", "/api/v1/admin/groups")["groups"]}
        partner = groups[GRUPPE_PARTNER]["id"]
        # Erfundene Zugangsdaten — der Dialog soll einen eingerichteten IServ zeigen.
        api(p, "PUT", f"/api/v1/admin/groups/{partner}/iserv",
            json={"iserv_issuer": "https://iserv.musterstadt.example.org",
                  "iserv_client_id": "htmlshare-musterstadt",
                  "iserv_client_secret": "demo-secret-nicht-echt",
                  "iserv_enabled": True, "listed_on_login": True, "iserv_autocreate": True,
                  "contact_name": "Jonas Winter", "contact_email": "it@musterstadt.example.org"})
        p.goto(SHARE + "/admin/gruppen")
        p.wait_for_selector("[data-hs=group-iserv]", timeout=20000)
        row = p.locator("main table.table-hover tbody tr", has_text=GRUPPE_PARTNER).first
        row.locator("[data-hs=group-iserv]").click()
        p.wait_for_selector("[data-hs=group-url]", state="attached")
        # Der Dialog ist länger als das Fenster: Gezeigt wird der untere Teil
        # mit Ansprechperson, Einschalten und der Anmeldeadresse samt QR-Code.
        p.locator("[data-hs=group-url]").scroll_into_view_if_needed()
        p.wait_for_timeout(1500)
        snap(p, A, "gruppen-3.png", "[data-hs=group-url]")
        p.keyboard.press("Escape")

    _with_groups(d, shot)


def gruppen_4(d):
    def shot(p):
        groups = {g["name"]: g for g in api(p, "GET", "/api/v1/admin/groups")["groups"]}
        partner = groups[GRUPPE_PARTNER]["id"]
        own = {"transfer_ttl_days": 14, "responses_enabled": True, "responses_retention_days": 180}
        api(p, "PUT", f"/api/v1/admin/groups/{partner}/settings", json={"values": own})
        p.goto(SHARE + "/admin/gruppen")
        p.wait_for_selector("[data-hs=group-settings]", timeout=20000)
        row = p.locator("main table.table-hover tbody tr", has_text=GRUPPE_PARTNER).first
        row.locator("[data-hs=group-settings]").click()
        p.wait_for_selector("[data-hs=gs-responses_enabled]", state="visible")
        p.wait_for_timeout(1200)
        snap(p, A, "gruppen-4.png", "[data-hs=gs-responses_enabled]")
        p.keyboard.press("Escape")
        # Die Demo-Instanz soll danach wieder ohne eigene Werte dastehen.
        api(p, "PUT", f"/api/v1/admin/groups/{partner}/settings",
            json={"values": {k: None for k in own}})

    _with_groups(d, shot)


def benutzer_4(d):
    def shot(p):
        p.goto(SHARE + "/admin/users")
        p.wait_for_selector("main table.table-hover tbody tr", timeout=20000)
        p.check("#showAllUsers")
        p.wait_for_timeout(1200)
        snap(p, A, "benutzer-4.png", "label[for=showAllUsers]")

    _with_groups(d, shot)


def einladungscodes_3(d):
    def shot(p):
        p.goto(SHARE + "/admin/einladungen")
        p.wait_for_selector("button[\\@click='openCreate()']", timeout=20000)
        p.click("button[\\@click='openCreate()']")
        p.wait_for_selector("#invGroup", state="visible")
        p.select_option("#invGroup", "__new__")
        p.wait_for_selector("#invNewGroup", state="visible")
        p.fill("#invNewGroup", "Fortbildung Lernseiten Mai")
        p.fill("#invLabel", "Fortbildung Lernseiten 12.05.")
        p.wait_for_timeout(500)
        snap(p, A, "einladungscodes-3.png", "#invGroup")
        p.keyboard.press("Escape")

    _with_groups(d, shot)


# --- Schutz je Gruppe (0.20 bis 0.23) -------------------------------------------------
# Jedes Bild stellt seinen Zustand selbst her und nimmt ihn danach zurück
# (Sperre, Speichergrenze, Meldungen), damit die übrigen Bilder gleich bleiben.


def konfiguration_7(d):
    """Eigene Karte „Kontakt der Administration“ (seit 0.27.2)."""
    p = admin_page(d, "/admin/settings", "[data-hs=admin-contact-settings]")
    p.fill("#adminContactName", "Ada Albrecht")
    p.fill("#adminContactEmail", "kontakt@demo.example.org")
    p.wait_for_timeout(300)
    snap(p, A, "konfiguration-7.png", "[data-hs=admin-contact-settings]",
         scroll_to="[data-hs=admin-contact-settings]")


def konfiguration_6(d):
    p = admin_page(d, "/admin/settings", "[data-hs=limits-card]")
    p.wait_for_timeout(1200)
    snap(p, A, "konfiguration-6.png", "[data-hs='limit-budgets_observe_only']",
         scroll_to="[data-hs='limit-budget_writes']")


def _group_row(p, name):
    return p.locator("main table tbody tr", has=p.locator(f"strong:text-is('{name}')")).first


def gruppen_5(d):
    def shot(p):
        p.goto(SHARE + "/admin/gruppen")
        p.wait_for_selector("[data-hs=group-lock]", timeout=20000)
        _group_row(p, GRUPPE_PARTNER).locator("[data-hs=group-lock]").click()
        p.wait_for_selector("[data-hs=group-lock-modal] .modal-content", state="visible")
        p.fill("[data-hs=group-lock-note]", "Skript mit API-Token läuft in einer Schleife")
        p.wait_for_timeout(500)
        snap(p, A, "gruppen-5.png", "[data-hs=group-lock-save]")
        p.keyboard.press("Escape")

    _with_groups(d, shot)


def gruppen_6(d):
    def shot(p):
        groups = {g["name"]: g for g in api(p, "GET", "/api/v1/admin/groups")["groups"]}
        own, partner = groups[GRUPPE_KOLLEGIUM]["id"], groups[GRUPPE_PARTNER]["id"]
        api(p, "PUT", f"/api/v1/admin/groups/{own}/rules", json={"max_storage_mb": 5})
        api(p, "POST", f"/api/v1/admin/groups/{partner}/lock",
            json={"mode": "readonly", "note": "Skript mit API-Token läuft in einer Schleife"})
        try:
            p.goto(SHARE + "/admin/gruppen")
            # Das Etikett steht in jeder Zeile im Quelltext; sichtbar ist nur das der gesperrten Gruppe.
            badge = _group_row(p, GRUPPE_PARTNER).locator("[data-hs=group-lock-badge]")
            badge.wait_for(state="visible", timeout=20000)
            badge.evaluate("e => e.id = 'doku-lock-badge'")
            p.wait_for_timeout(700)
            snap(p, A, "gruppen-6.png", "#doku-lock-badge")
        finally:
            api(p, "DELETE", f"/api/v1/admin/groups/{partner}/lock")
            api(p, "PUT", f"/api/v1/admin/groups/{own}/rules", json={"max_storage_mb": None})

    _with_groups(d, shot)


def haeufige_fragen_1(d):
    """Band „Lesemodus“ bei der Lehrkraft; ihre Gruppe ist die Standardgruppe."""
    def shot(p):
        groups = {g["name"]: g for g in api(p, "GET", "/api/v1/admin/groups")["groups"]}
        own = groups[GRUPPE_KOLLEGIUM]["id"]
        api(p, "POST", f"/api/v1/admin/groups/{own}/lock",
            json={"mode": "readonly", "note": "Aufnahme der Hilfe-Bilder", "confirm_default": True})
        try:
            l1 = dashboard(d.user("lehrkraft1"), "expert")
            l1.wait_for_selector("[data-hs=group-locked-banner]", timeout=20000)
            snap(l1, L, "haeufige-fragen-1.png", "[data-hs=group-locked-banner]")
        finally:
            api(p, "DELETE", f"/api/v1/admin/groups/{own}/lock")

    _with_groups(d, shot)


def _fluesse_share(d):
    return api(d.user("lehrkraft1"), "GET", f"/api/v1/pages/{d.ids['fluesse']}/shares")[0]


def _report_form(d, text, contact="", reason="phishing"):
    """Meldeformular für die Freigabe „Dauerlink“ ausfüllen (noch nicht absenden)."""
    anon = d.anonymous()
    anon.goto(f"{SHARE}/melden?seite={_fluesse_share(d)['slug']}&art=p")
    anon.wait_for_selector("[data-hs=report-form]")
    anon.select_option("[data-hs=report-reason]", reason)
    anon.fill("[data-hs=report-text]", text)
    if contact:
        anon.fill("[data-hs=report-contact]", contact)
    anon.wait_for_timeout(400)
    return anon


def _report(d, text, contact="", reason="phishing"):
    anon = _report_form(d, text, contact, reason)
    anon.click("[data-hs=report-submit]")
    anon.wait_for_selector("[data-hs=report-thanks]", timeout=10000)
    anon.context.close()


def _dismiss_open(p):
    for item in api(p, "GET", "/api/v1/admin/reports?status=open")["items"]:
        api(p, "POST", f"/api/v1/admin/reports/{item['id']}/dismiss",
            json={"note": "Aufnahme der Hilfe-Bilder"})


def meldungen_1(d):
    anon = _report_form(d, "Auf der Seite soll man sein IServ-Passwort eingeben.",
                        "m.schulte@demo.example.org")
    snap(anon, A, "meldungen-1.png", "[data-hs=report-submit]")
    anon.context.close()


def _with_reports(d, shot):
    p = d.user("admin")
    _dismiss_open(p)
    _report(d, "Auf der Seite soll man sein IServ-Passwort eingeben.", "m.schulte@demo.example.org")
    _report(d, "Das Formular fragt nach Benutzername und Passwort.")
    try:
        p.goto(SHARE + "/admin/meldungen")
        p.wait_for_selector("[data-hs=report-card]", timeout=20000)
        p.wait_for_timeout(900)
        shot(p)
    finally:
        _dismiss_open(p)


def meldungen_2(d):
    _with_reports(d, lambda p: snap(p, A, "meldungen-2.png", "[data-hs=report-block]"))


def meldungen_3(d):
    def shot(p):
        p.locator("[data-hs=report-card] [data-hs=report-block]").first.click()
        p.wait_for_selector("[data-hs=report-block-reason]", state="visible")
        p.fill("[data-hs=report-block-reason]",
               "Verdacht auf Phishing. Bitte melde dich im Sekretariat.")
        p.fill("[data-hs=report-block-note]", "Zwei Meldungen von Eltern, Seite geprüft.")
        p.wait_for_timeout(500)
        snap(p, A, "meldungen-3.png", "[data-hs=report-block-save]")
        p.keyboard.press("Escape")

    _with_reports(d, shot)


def freigaben_3(d):
    """Übersicht „Freigaben“ mit einer von der Administration gesperrten Freigabe."""
    admin = d.user("admin")
    share = _fluesse_share(d)
    api(admin, "POST", f"/api/v1/admin/shares/page/{share['id']}/block",
        json={"reason": "Verdacht auf Phishing. Bitte melde dich im Sekretariat."})
    try:
        p = d.user("lehrkraft1")
        p.goto(SHARE + "/freigaben")
        p.wait_for_selector("[data-hs=share-blocked-badge]", timeout=20000)
        snap(p, L, "freigaben-3.png", "[data-hs=share-blocked-badge]")
    finally:
        api(admin, "POST", f"/api/v1/admin/shares/page/{share['id']}/unblock")


# --- IServ für die eigene Gruppe einrichten ------------------------------------------
#
# Der Admin der Gruppe
# „Realschule Musterstadt“ richtet den IServ selbst ein. Die Seiten des
# Schulservers sind **nachgestellt** (scripts/doku-videos/schulserver.html,
# keine echte Software, keine Marke); der Browser bekommt sie über eine
# Umleitung, es gibt dafür keinen Server. Auch „Verbindung prüfen“ ist
# nachgestellt: Der Demo-Stack erreicht keinen IServ.

GRUPPE_ISERV = "Realschule Musterstadt"
ISERV_ADMIN = "jonas.winter"
SCHULSERVER = "http://schulserver.demo.example.org/"
ISERV_ADRESSE = "https://iserv.realschule-musterstadt.example"
ISERV_CLIENT_ID = "beispiel-client-id-1234"
ISERV_GEHEIMNIS = "beispiel-geheimnis-nicht-echt"
ISERV_TEST_OK = {
    "data": {
        "ok": True,
        "message": "IServ ist erreichbar und vollständig konfiguriert.",
        "authorization_endpoint": ISERV_ADRESSE + "/iserv/oauth/v2/auth",
        "userinfo_endpoint": ISERV_ADRESSE + "/iserv/public/oauth/userinfo",
        "jwks_ok": True,
        "scope_warning": None,
    }
}


ISERV_TEST_MELDUNG = "[data-hs=group-iserv-test-ok]"


def schulserver_html() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "doku-videos", "schulserver.html"), encoding="utf-8") as fh:
        return fh.read()


def route_schulserver(target) -> None:
    """Nachbildung und nachgestellte Verbindungsprüfung einhängen (Seite oder Kontext)."""
    html = schulserver_html()
    target.route(
        SCHULSERVER + "**",
        lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body=html),
    )
    target.route(
        "**/api/v1/admin/groups/*/iserv-test",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=json.dumps(ISERV_TEST_OK)
        ),
    )


def iserv_group_fresh(p) -> int:
    """Gruppe „Realschule Musterstadt“ frisch anlegen: Freigabe an, IServ leer,
    Jonas Winter als ihr Admin. ``p`` ist die Seite des Superadmins, Gruppen sind an."""
    iserv_group_remove(p)
    group = api(p, "POST", "/api/v1/admin/groups", json={"name": GRUPPE_ISERV})
    gid = group["id"]
    users = api(p, "GET", "/api/v1/admin/users?group=all&limit=500")
    jonas = next(u for u in users if u["display_name"] == "Jonas Winter")
    api(p, "PUT", f"/api/v1/admin/users/{jonas['id']}", json={"group_id": gid})
    api(p, "PUT", f"/api/v1/admin/groups/{gid}/iserv", json={"admin_may_connect": True})
    return gid


def iserv_group_remove(p) -> None:
    """Jonas Winter zurück in die Standardgruppe, die Gruppe löschen (idempotent)."""
    state = api(p, "GET", "/api/v1/admin/groups")
    groups = {g["name"]: g for g in state["groups"]}
    if GRUPPE_ISERV not in groups:
        return
    gid = groups[GRUPPE_ISERV]["id"]
    default = next(g["id"] for g in state["groups"] if g.get("is_default"))
    users = api(p, "GET", "/api/v1/admin/users?group=all&limit=500")
    for user in users:
        if user["group_id"] == gid:
            api(p, "PUT", f"/api/v1/admin/users/{user['id']}", json={"group_id": default})
    api(p, "DELETE", f"/api/v1/admin/groups/{gid}")


def _iserv_dialog(p):
    """Als Admin der Gruppe: Admin → Meine Gruppe → IServ öffnen."""
    p.goto(SHARE + "/admin/gruppen")
    p.wait_for_selector("[data-hs=group-iserv]", timeout=20000)
    p.locator("[data-hs=group-iserv]").first.click()
    p.wait_for_selector("[data-hs=group-iserv-issuer]", state="visible")
    p.wait_for_timeout(900)


def _schulserver(p, view: str = "liste"):
    p.goto(SCHULSERVER)
    p.wait_for_selector("[data-ss=band]")
    # Ein Wechsel nur des Ankers lädt die Seite nicht neu — Ansicht direkt setzen.
    p.evaluate("(v) => window.schulserver.go(v)", view)
    p.wait_for_timeout(400)


def _schulserver_fill(p):
    """Formular der Nachbildung so ausfüllen, wie es die Anleitung beschreibt."""
    _schulserver(p, "neu")
    p.fill("[data-ss=name]", "HTMLShare")
    p.select_option("[data-ss=trust]", "1")
    p.click("[data-ss=tab-rechte]")
    p.select_option("[data-ss=groups]", "Lehrer")
    p.click("[data-ss=tab-beschraenkungen]")
    p.check("[data-ss=grant-code]")
    for box in p.locator("[data-ss=scope]").all():
        box.check()
    p.click("[data-ss=tab-anwendung]")
    p.click("[data-ss=uri-add]")
    p.fill("[data-ss=uri]", SHARE.replace("http://", "https://") + "/auth/iserv/callback")


def _with_iserv_group(d, shot):
    admin = d.user("admin")
    admin.goto(SHARE + "/admin/gruppen")
    _groups_on(admin)
    iserv_group_fresh(admin)
    try:
        p = d.user(ISERV_ADMIN)
        route_schulserver(p)
        shot(p)
    finally:
        admin.goto(SHARE + "/admin/gruppen")
        iserv_group_remove(admin)
        _groups_off(admin)


def iserv_einrichten_1(d):
    def shot(p):
        _iserv_dialog(p)
        snap(p, A, "iserv-einrichten-1.png", "[data-hs=group-iserv-redirect]")
        p.keyboard.press("Escape")

    _with_iserv_group(d, shot)


def iserv_einrichten_2(d):
    def shot(p):
        _schulserver(p)
        snap(p, A, "iserv-einrichten-2.png", "[data-ss=add]")

    _with_iserv_group(d, shot)


def iserv_einrichten_3(d):
    def shot(p):
        _schulserver(p, "neu")
        p.fill("[data-ss=name]", "HTMLShare")
        p.select_option("[data-ss=trust]", "1")
        snap(p, A, "iserv-einrichten-3.png", "[data-ss=trust]")

    _with_iserv_group(d, shot)


def iserv_einrichten_4(d):
    def shot(p):
        _schulserver_fill(p)
        p.click("[data-ss=tab-beschraenkungen]")
        snap(p, A, "iserv-einrichten-4.png", "#scopes")

    _with_iserv_group(d, shot)


def iserv_einrichten_5(d):
    def shot(p):
        _schulserver_fill(p)
        p.click("[data-ss=save]")
        p.locator("[data-ss=client-link]").first.click()
        p.wait_for_selector("[data-ss=client-id]", state="visible")
        snap(p, A, "iserv-einrichten-5.png", "[data-ss=client-id]")

    _with_iserv_group(d, shot)


def iserv_einrichten_6(d):
    def shot(p):
        _iserv_dialog(p)
        p.fill("[data-hs=group-iserv-issuer]", ISERV_ADRESSE)
        p.fill("[data-hs=group-iserv-client-id]", ISERV_CLIENT_ID)
        p.fill("[data-hs=group-iserv-secret]", ISERV_GEHEIMNIS)
        p.click("[data-hs=group-iserv-save]")
        p.wait_for_timeout(1200)
        _iserv_dialog(p)
        p.click("[data-hs=group-iserv-test]")
        p.wait_for_selector(ISERV_TEST_MELDUNG, state="visible")
        p.locator(ISERV_TEST_MELDUNG).scroll_into_view_if_needed()
        p.wait_for_timeout(600)
        snap(p, A, "iserv-einrichten-6.png", "[data-hs=group-iserv-test-ok]")
        p.keyboard.press("Escape")

    _with_iserv_group(d, shot)


# --- Mit KI sortieren und aufräumen (ADR 0011) ----------------------------------------
#
# Bild ki-5 und das Video „lehrkraefte-ki-aufraeumen“ zeigen einen verbundenen
# KI-Assistenten. Der Chat ist **nachgestellt** (scripts/doku-videos/ki-chat.html,
# keine echte KI, keine Marke); was er „tut“, erledigt das Skript über die API,
# damit das Dashboard danach den echten Stand zeigt. Die Seiten dafür legt
# ``ki_sort_fresh`` an und ``ki_sort_remove`` räumt sie wieder ab.

KI_CHAT = "http://ki-chat.demo.example.org/"
KI_ORDNER_NEU = "Englisch 6a"
KI_ORDNER_ALT = "Mathe 6a"
KI_UNSORTIERT = [  # (Titel, Zielordner)
    ("Bruchrechnen – Quiz", KI_ORDNER_ALT),
    ("Brüche kürzen – Übung", KI_ORDNER_ALT),
    ("Prozentrechnung – Stationen", KI_ORDNER_ALT),
    ("Vokabeln Unit 3", KI_ORDNER_NEU),
    ("Simple Past – Lückentext", KI_ORDNER_NEU),
    ("Irregular Verbs – Quiz", KI_ORDNER_NEU),
]
KI_DOPPELT = "Vokabeln Unit 3 (Kopie)"
KI_VERSIONEN = "Simple Past – Lückentext"  # bekommt vier Versionen
KI_FRAGE = "Schau dir meine Seiten auf HTMLShare an und schlag mir eine Ordnerstruktur vor."
KI_ASSISTENT = "KI-Assistent (Beispiel)"


def ki_vorschlag() -> str:
    """Antwort des nachgestellten Assistenten auf ``KI_FRAGE``."""
    lines = ["Du hast sieben Seiten ohne Ordner. Mein Vorschlag:", ""]
    for folder, hint in ((KI_ORDNER_ALT, "gibt es schon"), (KI_ORDNER_NEU, "neuer Ordner")):
        titles = [t for t, target in KI_UNSORTIERT if target == folder]
        lines.append(f"- {folder} ({hint}): " + ", ".join(titles))
    lines += [
        "",
        f"„{KI_DOPPELT}“ sieht nach einem Doppel aus, das lasse ich erst einmal liegen.",
        "Die Links deiner Seiten ändern sich durch das Sortieren nicht. Soll ich das so machen?",
    ]
    return "\n".join(lines)


def ki_chat_html() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "..", "doku-videos", "ki-chat.html"), encoding="utf-8") as fh:
        return fh.read()


def route_ki_chat(target) -> None:
    html = ki_chat_html()
    target.route(KI_CHAT + "**", lambda route: route.fulfill(
        status=200, content_type="text/html; charset=utf-8", body=html))


def ki_sort_remove(page) -> None:
    """Seiten und Ordner des Beispiels endgültig entfernen (auch aus dem Papierkorb)."""
    titles = {t for t, _ in KI_UNSORTIERT} | {KI_DOPPELT}
    for old in api(page, "GET", "/api/v1/pages?limit=200&deleted=true"):
        if old["title"] in titles:
            api(page, "POST", f"/api/v1/pages/{old['id']}/restore")
    for old in api(page, "GET", "/api/v1/pages?limit=200"):
        if old["title"] in titles:
            api(page, "DELETE", f"/api/v1/pages/{old['id']}?purge=true")
    for folder in [f for f in all_folders(page) if f["name"] == KI_ORDNER_NEU]:
        api(page, "DELETE", f"/api/v1/folders/{folder['id']}", json={"delete_folder_ids": [folder["id"]]})


def ki_sort_fresh(page) -> None:
    """Sieben Seiten ohne Ordner anlegen, eine davon mit vier Versionen."""
    from material import _page

    ki_sort_remove(page)
    for title in [t for t, _ in KI_UNSORTIERT] + [KI_DOPPELT]:
        body = '<div class="karte">Übungsseite für das Beispiel „Sortieren mit KI“.</div>'
        row, _ = ensure_page(page, title, _page(title.replace(" (Kopie)", ""), body), public=False)
        if title == KI_VERSIONEN:
            for n in (2, 3, 4):
                api(page, "POST", f"/api/v1/pages/{row['id']}/upload", form={"note": f"Fassung {n}"},
                    files=upload("index.html", _page(title, body + f"<p>Fassung {n}</p>")))


def ki_sort_apply(page) -> None:
    """Was der Assistent nach dem „Ja“ tut: Ordner anlegen, Seiten einsortieren."""
    targets = {KI_ORDNER_ALT: ensure_folder(page, KI_ORDNER_ALT), KI_ORDNER_NEU: ensure_folder(page, KI_ORDNER_NEU)}
    pages = api(page, "GET", "/api/v1/pages?limit=200")
    for title, folder in KI_UNSORTIERT:
        row = by(pages, "title", title)
        api(page, "PUT", f"/api/v1/pages/{row['id']}", json={"folder_id": targets[folder]})


def ki_5(d):
    """Nachgestellter Chat: Der Assistent schlägt Ordner vor und wartet auf das Ja."""
    l1 = d.user("lehrkraft1")
    ki_sort_fresh(l1)
    ctx = d.new_context()
    try:
        route_ki_chat(ctx)
        p = ctx.new_page()
        p.goto(KI_CHAT)
        p.wait_for_selector("#input")
        p.add_style_tag(content="#app{bottom:0!important}")  # der Rand unten ist nur für Videos
        p.evaluate("(n) => window.kiChat.connect(n)", "HTMLShare")
        p.fill("#input", KI_FRAGE)
        p.click("#send")
        p.evaluate("([t, tools]) => window.kiChat.answer(t, tools)",
                   [ki_vorschlag(), ["HTMLShare · Seiten lesen", "HTMLShare · Ordner lesen"]])
        p.wait_for_timeout(500)
        snap(p, L, "ki-5.png")
    finally:
        ctx.close()
        ki_sort_remove(l1)


def ki_6(d):
    """Einwilligung beim Verbinden: mit den beiden Ordner-Rechten."""
    p = d.user("lehrkraft1")
    p.goto(SHARE + "/dashboard")
    redirect = "https://ki-assistent.example/callback"
    client = p.evaluate(
        """async ([name, redirect]) => {
          const r = await fetch('/oauth/register', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({client_name: name, redirect_uris: [redirect],
              grant_types: ['authorization_code', 'refresh_token'], response_types: ['code'],
              token_endpoint_auth_method: 'none'})});
          return {status: r.status, body: await r.json()};
        }""",
        [KI_ASSISTENT, redirect],
    )
    if client["status"] != 201:
        raise RuntimeError(f"OAuth-Registrierung: {client}")
    from urllib.parse import urlencode

    query = urlencode({
        "client_id": client["body"]["client_id"], "redirect_uri": redirect, "response_type": "code",
        "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM", "code_challenge_method": "S256",
        "state": "doku",
    })
    p.goto(f"{SHARE}/oauth/authorize?{query}")
    p.wait_for_selector("[data-hs=oauth-consent] [id='oc-folders:write']", timeout=20000)
    p.wait_for_timeout(400)
    snap(p, L, "ki-6.png", "[data-hs=oauth-consent] .border.rounded")
    p.goto(SHARE + "/dashboard")


def konfiguration_8(d):
    p = admin_page(d, "/admin/settings", "[data-hs=mcp-skills-switch]")
    snap(p, A, "konfiguration-8.png", "[data-hs=mcp-skills-switch]", scroll_to="#apiTokensOn")


# --- Linksammlung -------------------------------------------------------------------


def ensure_links(d):
    """Linksammlung von lehrkraft1 frisch aufbauen: Ordner, Links, fertige Vorschaubilder.

    Die Links zeigen auf Seiten der Demo-Instanz und auf die Beispiel-Domains
    (example.org, example.com); fremde Webseiten kommen nicht ins Bild.
    """
    if d.ids.get("links"):
        return d.ids["links"]
    p = d.user("lehrkraft1")
    for link in api(p, "GET", "/api/v1/links"):
        api(p, "DELETE", f"/api/v1/links/{link['id']}")
    for folder in api(p, "GET", "/api/v1/link-folders"):
        api(p, "DELETE", f"/api/v1/link-folders/{folder['id']}")
    for link in api(p, "GET", "/api/v1/links?trash=true"):
        api(p, "DELETE", f"/api/v1/links/{link['id']}?permanent=true")
    for folder in api(p, "GET", "/api/v1/link-folders?trash=true"):
        api(p, "DELETE", f"/api/v1/link-folders/{folder['id']}?permanent=true")

    mathe = api(p, "POST", "/api/v1/link-folders", json={"name": "Mathe"})["id"]
    brueche = api(p, "POST", "/api/v1/link-folders", json={"name": "Brüche", "parent_id": mathe})["id"]
    api(p, "POST", "/api/v1/link-folders", json={"name": "Geometrie", "parent_id": mathe})
    api(p, "POST", "/api/v1/link-folders", json={"name": "Erdkunde"})
    api(p, "POST", "/api/v1/link-folders", json={"name": "Vertretungsstunden"})

    pages = {pg["title"]: pg for pg in api(p, "GET", "/api/v1/pages?limit=200") if pg.get("primary_share_slug")}
    for title in ("Hauptstädte Europas", "Flüsse in Deutschland"):
        if title in pages:
            api(p, "POST", "/api/v1/links", json={"url": f"{PAGES}/p/{pages[title]['primary_share_slug']}"})
    api(p, "POST", "/api/v1/links", json={
        "url": "https://example.org", "title": "Übungsportal Bruchrechnen",
        "note": "Aufgaben mit Lösungen, gut für die Wochenplanarbeit",
    })
    api(p, "POST", "/api/v1/links", json={
        "url": "https://example.com", "title": "Lernvideo: Brüche kürzen", "folder_id": brueche,
    })

    # Der Vorschau-Job läuft jede Minute und nimmt wenige Links je Lauf.
    for _ in range(30):
        if all(link["preview_state"] != "pending" for link in api(p, "GET", "/api/v1/links")):
            break
        p.wait_for_timeout(10000)
    d.ids["links"] = {"mathe": mathe, "brueche": brueche}
    return d.ids["links"]


def links_area(d):
    ensure_links(d)
    p = d.user("lehrkraft1")
    set_mode(p, "standard")
    p.goto(SHARE + "/dashboard?bereich=links")
    p.wait_for_selector('[data-hs="link-tile"]', timeout=20000)
    p.wait_for_timeout(1500)
    return p


def linksammlung_1(d):
    p = links_area(d)
    toggle = p.locator('[data-hs="link-folder-row"]', has_text="Mathe").locator("button[aria-expanded]").first
    if toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
        p.wait_for_timeout(500)
    snap(p, L, "linksammlung-1.png", '[data-hs="links-entry"]')


def linksammlung_2(d):
    ids = ensure_links(d)
    p = links_area(d)
    p.click('[data-hs="link-add"]')
    p.wait_for_selector("#lk-urls")
    p.fill("#lk-urls", "https://example.net")
    p.fill("#lk-title", "Geometrie zum Anfassen")
    p.fill("#lk-note", "Bastelvorlagen für Würfel und Quader")
    p.select_option("#lk-folder", str(ids["mathe"]))
    p.wait_for_timeout(500)
    snap(p, L, "linksammlung-2.png", '[data-hs="link-modal"] button[type=submit]')
    p.goto(SHARE + "/dashboard")


def linksammlung_3(d):
    p = links_area(d)
    card = p.locator('[data-hs="link-tile"]', has_text="Bruchrechnen").first
    card.locator(".dropdown > button").click()
    p.wait_for_selector(".dropdown-menu.show")
    p.locator(".dropdown-menu.show button.dropdown-item:has(i.bi-pencil)").click()
    p.wait_for_selector("#lk-image-mode")
    p.wait_for_timeout(600)
    snap(p, L, "linksammlung-3.png", "#lk-image-mode")
    p.goto(SHARE + "/dashboard")


def konfiguration_9(d):
    p = admin_page(d, "/admin/settings", "[data-hs=links-settings]")
    snap(p, A, "konfiguration-9.png", "[data-hs=links-settings]", scroll_to="[data-hs=links-settings]")


# --- Hilfe ohne Anmeldung -----------------------
#
# Beide Bilder schalten die öffentliche Hilfe nur für die Aufnahme ein und
# stellen danach den alten Stand der Einstellungen wieder her.

HILFE_IMPRESSUM = (
    "Demo-Schule Musterstadt\nBeispielweg 1\n12345 Musterstadt\n\n"
    "Dies ist eine Demo-Instanz mit erfundenen Angaben."
)
HILFE_DATENSCHUTZ = "Diese Demo-Instanz verarbeitet nur erfundene Daten."
HILFE_KEYS = ("imprint_text", "privacy_text", "help_public", "help_video_public", "admin_contact_email")


def _hilfe_oeffentlich(d, **extra) -> dict:
    """Rechtstexte der Demo-Instanz setzen, öffentliche Hilfe an; liefert den alten Stand."""
    p = d.user("admin")
    p.goto(SHARE + "/admin/settings")
    before = api(p, "GET", "/api/v1/admin/settings")
    old = {k: before.get(k) for k in HILFE_KEYS}
    api(p, "PUT", "/api/v1/admin/settings",
        json={"imprint_text": HILFE_IMPRESSUM, "privacy_text": HILFE_DATENSCHUTZ})
    api(p, "PUT", "/api/v1/admin/settings", json={"help_public": True, **extra})
    return old


def _hilfe_zurueck(d, old: dict) -> None:
    p = d.user("admin")
    p.goto(SHARE + "/admin/settings")
    # Erst den Schalter, dann die Texte: Mit leeren Texten ließe er sich nicht setzen.
    api(p, "PUT", "/api/v1/admin/settings", json={"help_public": bool(old.get("help_public"))})
    api(p, "PUT", "/api/v1/admin/settings",
        json={k: (old.get(k) or "") if k != "help_video_public" else bool(old.get(k))
              for k in HILFE_KEYS if k != "help_public"})


def konfiguration_10(d):
    """Karte „Hilfe öffentlich zeigen“ unter Admin → Einstellungen, eingeschaltet."""
    old = _hilfe_oeffentlich(d)
    try:
        p = admin_page(d, "/admin/settings", "[data-hs=help-public-settings]")
        snap(p, A, "konfiguration-10.png", "[data-hs=help-public-settings]",
             scroll_to="[data-hs=help-public-settings]")
    finally:
        _hilfe_zurueck(d, old)


def konfiguration_11(d):
    """Öffentliche Hilfe ohne Anmeldung: Übersicht mit Hinweis und Liste der Seiten."""
    # Ohne Videos, damit die Liste der Seiten ins Bild passt; mit Kontaktadresse.
    old = _hilfe_oeffentlich(d, help_video_public=False, admin_contact_email="kontakt@demo.example.org")
    try:
        p = d.anonymous()
        p.goto(SHARE + "/info/hilfe")
        p.wait_for_selector("[data-hs=hilfe-oeffentlich-liste]", timeout=20000)
        snap(p, A, "konfiguration-11.png", "[data-hs=hilfe-oeffentlich-hinweis]")
        p.context.close()
    finally:
        _hilfe_zurueck(d, old)


# --- Videos -------------------------------------------

VIDEO_TITEL = "Der Wasserkreislauf (Video)"
VIDEO_SEITE = "Der Wasserkreislauf"


def _video_demo(d):
    """Ordner „Videos“ mit einem erfundenen Video und einer Seite, die es einbettet.

    Das Video (``demo-video.mp4`` neben diesem Skript) ist eine mit ffmpeg
    erzeugte Texttafel, als VP9 im MP4-Behälter: Das Chromium des
    Aufnahme-Containers spielt kein H.264 ab.
    """
    p = d.user("lehrkraft1")
    folder = ensure_folder(p, "Videos")
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo-video.mp4"), "rb") as fh:
        blob = fh.read()
    video, _ = ensure_page(p, VIDEO_TITEL, blob, folder_id=folder, filename="wasserkreislauf.mp4", mime="video/mp4")
    video = by(api(p, "GET", "/api/v1/pages?limit=200&kind=video"), "id", video["id"])
    # Der Demo-Stack läuft ohne TLS; die Adresse selbst ist im Bild nicht zu sehen.
    src = video["embed_url"].replace("https://", "http://")
    html = (
        '<!doctype html><html lang="de"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<title>Der Wasserkreislauf</title><style>"
        "body{font-family:system-ui,sans-serif;max-width:760px;margin:2rem auto;padding:0 1rem;color:#212529}"
        "h1{color:#0b5ed7}.karte{background:#f1f5ff;border-radius:12px;padding:1rem 1.25rem;margin-top:1rem}"
        "video{border-radius:12px;background:#000}</style></head><body>"
        "<h1>Der Wasserkreislauf</h1>"
        "<p>Schau dir zuerst das Video an. Beantworte danach die Fragen.</p>"
        f'<video src="{src}" controls preload="metadata" style="max-width:100%"></video>'
        '<div class="karte"><strong>Aufgabe 1:</strong> Nenne die vier Stationen des Wasserkreislaufs.</div>'
        '<div class="karte"><strong>Aufgabe 2:</strong> Warum regnet es an Gebirgen häufiger?</div>'
        "</body></html>"
    ).encode("utf-8")
    seite, _ = ensure_page(p, VIDEO_SEITE, html, folder_id=folder)
    return video, seite


def _videos_folder(d, mode):
    """Ordner „Videos“ öffnen; wartet, bis das Vorschaubild der Seite fertig ist."""
    _video_demo(d)
    p = dashboard(d.user("lehrkraft1"), mode, "Videos")
    for _ in range(12):
        if not p.get_by_text("Vorschau wird erstellt").count():
            break
        p.wait_for_timeout(5000)
        p = dashboard(d.user("lehrkraft1"), mode, "Videos")
    p.mouse.move(700, 860)  # kein Kästchen durch den Mauszeiger über der Ordnerzeile
    p.wait_for_timeout(300)
    return p


def videos_1(d):
    p = _videos_folder(d, "standard")
    snap(p, L, "videos-1.png", "span[title^='Video']")


def videos_2(d):
    p = _videos_folder(d, "standard")
    tile_menu(p, VIDEO_TITEL)
    snap(p, L, "videos-2.png", "[data-hs=menu-video-embed]")
    p.keyboard.press("Escape")


def videos_3(d):
    _, seite = _video_demo(d)
    slug = api(d.user("lehrkraft1"), "GET", f"/api/v1/pages/{seite['id']}/shares")[0]["slug"]
    kid = d.anonymous()
    kid.goto(f"{PAGES}/p/{slug}")
    kid.wait_for_function("() => { const v = document.querySelector('video'); return v && v.readyState >= 1; }", timeout=20000)
    kid.evaluate("() => { const v = document.querySelector('video'); v.currentTime = 3; }")
    kid.wait_for_function(
        "() => { const v = document.querySelector('video'); return v.readyState >= 3 && !v.seeking; }",
        timeout=20000,
    )
    kid.wait_for_timeout(2500)  # bis das Lade-Symbol des Abspielers weg ist
    snap(kid, L, "videos-3.png", "video")
    kid.context.close()


def videos_4(d):
    p = _videos_folder(d, "expert")
    tile_menu(p, VIDEO_SEITE)
    menu_item(p, "bi-send")
    p.wait_for_selector("#send-search")
    p.wait_for_selector("[data-hs=send-videos]", state="visible", timeout=10000)
    p.fill("#send-search", "Mira")
    p.wait_for_timeout(700)
    p.locator("#send-people [role=option], #send-people button, #send-people li").first.click()
    p.wait_for_timeout(400)
    p.fill("#send-note", "Mit Video — viel Spaß damit!")  # schließt zugleich die Namensliste
    p.wait_for_timeout(500)
    snap(p, L, "videos-4.png", "[data-hs=send-videos]")
    p.keyboard.press("Escape")


# --- Mein Wissen (ADR 0015) ---------------------------------------------
#
# Hausregeln und Themen von Lena Berger entstehen bei jedem Lauf frisch, dazu
# ein Vorschlag einer KI (über ein kurzlebiges API-Token, das danach widerrufen
# wird). Die Vorlage „quiz“ bleibt liegen und wird nur einmal angelegt.

WISSEN_REGELN = [
    ("ansprache", "Ansprache und Ton", "Für jede Seite",
     "- Sprich die Klasse mit „du“ an.\n- Kurze Sätze, höchstens 15 Wörter.\n"
     "- Arbeitsaufträge beginnen mit einem Verb."),
    ("schrift", "Schrift und Farben", "Für jede Seite",
     "- Schrift mindestens 18 Pixel.\n- Hoher Kontrast, nie Rot auf Grün.\n- Überschriften in Blau."),
    ("bilder", "Bilder und Grafiken", "Wenn eine Seite Bilder braucht",
     "- Keine Bilder aus dem Netz.\n- Einfache Grafiken als SVG direkt in der Seite."),
]
WISSEN_THEMEN = [
    ("quiz", "Quiz", "Abfragen mit Auswertung am Ende",
     "- Zehn Fragen, je vier Antworten.\n- Falsch beantwortete Fragen am Ende wiederholen.\n"
     "- Auswertung mit Punkten und einem Satz zum Weiterlernen."),
    ("vokabelabfrage", "Vokabelabfrage", "Seiten zum Üben von Vokabeln",
     "- Karteikarten zum Umdrehen.\n- Richtung wählbar: Deutsch → Englisch und umgekehrt.\n"
     "- Gewusste Wörter fallen aus dem Stapel."),
    ("lueckentext", "Lückentext", "Texte mit Lücken zum Ausfüllen",
     "- Lücken als Eingabefelder, Groß- und Kleinschreibung egal.\n- Prüfen erst auf Knopfdruck."),
]
WISSEN_VORSCHLAG = (
    "- Sprich die Klasse mit „du“ an.\n- Kurze Sätze, höchstens 15 Wörter.\n"
    "- Arbeitsaufträge beginnen mit einem Verb.\n- Am Ende jeder Seite ein Satz, der lobt."
)
WISSEN_VORLAGE = (
    '<!doctype html><html lang="de"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1"><title>Quiz</title><style>'
    "body{font-family:system-ui,sans-serif;font-size:18px;max-width:760px;margin:2rem auto;padding:0 1rem;color:#212529}"
    "h1{color:#0b5ed7}.frage{background:#f1f5ff;border-radius:12px;padding:1rem 1.25rem;margin:1rem 0}"
    "label{display:block;margin:.35rem 0}button{font-size:18px;padding:.5rem 1.2rem;border-radius:8px;"
    "border:0;background:#0b5ed7;color:#fff}</style></head><body>"
    "<h1>Quiz: Titel des Themas</h1><p>Lies jede Frage genau. Wähle eine Antwort.</p>"
    '<div class="frage"><strong>Frage 1</strong><label><input type="radio" name="f1"> Antwort A</label>'
    '<label><input type="radio" name="f1"> Antwort B</label><label><input type="radio" name="f1"> Antwort C</label>'
    '<label><input type="radio" name="f1"> Antwort D</label></div>'
    '<div class="frage"><strong>Frage 2</strong><label><input type="radio" name="f2"> Antwort A</label>'
    '<label><input type="radio" name="f2"> Antwort B</label></div>'
    "<button>Auswerten</button></body></html>"
)
WISSEN_BLOCK = """Hier ist das neue Wissen aus unserem Gespräch:

```htmlshare-wissen
art: thema
schluessel: quiz
titel: Quiz
wann: Abfragen mit Auswertung am Ende
---
- Zehn Fragen, je vier Antworten.
- Falsch beantwortete Fragen am Ende wiederholen.
- Auswertung mit Punkten und einem Satz zum Weiterlernen.
- Nach jeder Frage sofort zeigen, ob sie richtig war.
```

```htmlshare-wissen
art: thema
schluessel: gruppenpuzzle
titel: Gruppenpuzzle
wann: Seiten für Arbeit in Stammgruppen und Expertengruppen
---
- Je Expertengruppe ein eigener Abschnitt mit Farbe.
- Am Ende eine Tabelle zum Austausch in der Stammgruppe.
```

```htmlshare-wissen
art: thema
schluessel: zeitstrahl
titel: Zeitstrahl
wann: Ereignisse in eine Reihenfolge bringen
```
"""


def _wissen_bearer(p, token: str, method: str, path: str, body: dict) -> None:
    """Aufruf mit API-Token statt Sitzung — so schreibt eine verbundene KI."""
    res = p.evaluate(
        """async ([token, method, path, body]) => {
          const r = await fetch(path, {method, credentials: 'omit',
            headers: {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'},
            body: JSON.stringify(body)});
          return {status: r.status, text: (await r.text()).slice(0, 400)};
        }""",
        [token, method, path, body],
    )
    if res["status"] not in (200, 201):
        raise RuntimeError(f"{method} {path} mit Token → {res['status']}: {res['text']}")


def _wissen_demo(d):
    """Hausregeln, Themen, Vorlage „quiz“ und ein offener Vorschlag einer KI."""
    p = d.user("lehrkraft1")
    p.goto(SHARE + "/wissen")
    for kind in ("rule", "topic"):
        for it in api(p, "GET", f"/api/v1/knowledge?kind={kind}&limit=200")["items"]:
            api(p, "DELETE", f"/api/v1/knowledge/{it['id']}")
    made = {}
    for kind, rows in (("rule", WISSEN_REGELN), ("topic", WISSEN_THEMEN)):
        for key, title, when, body in rows:
            res = api(p, "POST", "/api/v1/knowledge",
                      json={"kind": kind, "key": key, "title": title, "use_when": when, "body": body})
            made[key] = res["entry"]
    templates = api(p, "GET", "/api/v1/knowledge?kind=template&limit=200")["items"]
    if not by(templates, "key", "quiz"):
        api(p, "POST", "/api/v1/knowledge",
            json={"kind": "template", "key": "quiz", "title": "Quiz-Grundgerüst",
                  "use_when": "Abfragen mit Auswertung am Ende", "html": WISSEN_VORLAGE})
    # Vorschlag: Eine KI ändert eine Hausregel — das gilt erst nach „Übernehmen“.
    tok = api(p, "POST", "/api/v1/api-tokens",
              json={"name": KI_ASSISTENT, "scopes": ["knowledge:read", "knowledge:write"],
                    "expires_in_days": 1})
    try:
        entry = made["ansprache"]
        _wissen_bearer(p, tok["token"], "PUT", f"/api/v1/knowledge/{entry['id']}",
                       {"expected_version": entry["latest_version"], "body": WISSEN_VORSCHLAG})
    finally:
        api(p, "POST", f"/api/v1/api-tokens/{tok['id']}/revoke")
    return p


def _wissen_seite(p, path: str, wait: str):
    p.goto(SHARE + path)
    p.wait_for_selector(wait, timeout=20000)
    p.wait_for_timeout(700)
    return p


def mein_wissen_1(d):
    """Mein Wissen, Reiter „Hausregeln“, mit dem Hinweis auf einen offenen Vorschlag."""
    p = _wissen_seite(_wissen_demo(d), "/wissen", "[data-hs=knowledge-item]")
    p.wait_for_selector("[data-hs=knowledge-pending-bar]", state="visible")
    snap(p, L, "mein-wissen-1.png", "[data-hs=knowledge-new]")


def mein_wissen_2(d):
    """Dialog „Als Vorlage verwenden“ an der Seite „Hauptstädte Europas“ (nicht gespeichert)."""
    p = dashboard(d.user("lehrkraft1"), "standard", "Erdkunde 7b")
    tile_menu(p, "Hauptstädte Europas")
    p.locator(".dropdown-menu.show [data-hs=menu-as-template]").first.click()
    p.wait_for_selector("#tp-as-key", state="visible")
    p.fill("#tp-as-key", "abfrage-hauptstaedte")
    p.fill("#tp-as-title", "Abfrage mit Karte")
    p.fill("#tp-as-when", "Abfragen zu Orten mit einer Karte")
    p.wait_for_timeout(300)
    snap(p, L, "mein-wissen-2.png", "[data-hs=as-template-modal] .modal-content")
    p.locator("[data-hs=as-template-modal] .btn-close").click()


def mein_wissen_3(d):
    """Vorlagen im Dashboard: Bereich „Vorlagen“ in der linken Leiste."""
    p = dashboard(d.user("lehrkraft1"), "standard")
    p.click("[data-hs=templates-entry]")
    p.wait_for_selector("[data-hs=template-tile]", state="visible", timeout=20000)
    for _ in range(12):  # Vorschaubild der Vorlage
        if p.locator("[data-hs=template-tile] img.card-img-top").count():
            break
        p.wait_for_timeout(5000)
        p.reload()
        p.click("[data-hs=templates-entry]")
        p.wait_for_selector("[data-hs=template-tile]", state="visible", timeout=20000)
    p.wait_for_timeout(1200)
    p.mouse.move(700, 860)
    snap(p, L, "mein-wissen-3.png", "[data-hs=templates-entry]")


def mein_wissen_4(d):
    """Vorschläge: geänderte Hausregel einer KI mit Vergleich."""
    _wissen_demo(d)
    p = _wissen_seite(d.user("lehrkraft1"), "/wissen/vorschlaege", "[data-hs=knowledge-proposal]")
    snap(p, L, "mein-wissen-4.png", "[data-hs=knowledge-accept]")


def mein_wissen_5(d):
    """Wissensblock einfügen: Vorschau mit „ändert“, „neu“ und einem Fehler (nicht gespeichert)."""
    p = _wissen_seite(d.user("lehrkraft1"), "/wissen/einfuegen", "[data-hs=knowledge-import-text]")
    p.fill("[data-hs=knowledge-import-text]", WISSEN_BLOCK)
    p.click("[data-hs=knowledge-import-preview]")
    p.wait_for_selector("[data-hs=knowledge-import-rows] tbody tr", state="visible")
    # Den Anfang der eingefügten Antwort zeigen; die Tabelle samt Rahmen rahmen.
    p.eval_on_selector("[data-hs=knowledge-import-text]", "(e) => { e.scrollTop = 0; }")
    p.mouse.move(1400, 880)
    p.wait_for_timeout(500)
    snap(p, L, "mein-wissen-5.png", "[data-hs=knowledge-import] .table-responsive")


def mein_wissen_6(d):
    """KI-Prompt mit „Mein Wissen einbeziehen“ und dem Thema „Quiz“."""
    p = d.user("lehrkraft1")
    set_mode(p, "standard")
    _wissen_seite(p, "/hilfe/ki-prompt", "[data-hs=ki-prompt-knowledge]")
    box = p.locator("#ki-prompt-wissen")
    if not box.is_checked():
        box.check()
        p.wait_for_timeout(800)
    quiz = p.locator("#ki-prompt-themen label", has_text="Quiz").first
    if quiz.count():
        cb = p.locator("#" + quiz.get_attribute("for"))
        if not cb.is_checked():
            cb.check()
            p.wait_for_timeout(800)
    snap(p, L, "mein-wissen-6.png", "[data-hs=ki-prompt-knowledge]", scroll_to="[data-hs=ki-prompt-knowledge]")


def konfiguration_12(d):
    p = admin_page(d, "/admin/settings", "[data-hs=knowledge-settings]")
    snap(p, A, "konfiguration-12.png", "[data-hs=knowledge-settings]", scroll_to="[data-hs=knowledge-settings]")


def update_info_wissen(d):
    """Bild der Update-Info 0.45.0: Ausschnitt von Mein Wissen als JPG."""
    p = _wissen_seite(_wissen_demo(d), "/wissen", "[data-hs=knowledge-item]")
    p.wait_for_selector("[data-hs=knowledge-pending-bar]", state="visible")
    p.mouse.move(1400, 880)
    p.wait_for_timeout(300)
    box = p.locator("[data-hs=knowledge-page]").bounding_box()
    target = os.path.join(OUT, "update", "0.45.0-mein-wissen", "wissen.jpg")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    p.screenshot(path=target, type="jpeg", quality=82,
                 clip={"x": box["x"], "y": box["y"], "width": box["width"], "height": min(box["height"], 640)})
    print("ok   update/0.45.0-mein-wissen/wissen.jpg")


SHOTS = [
    schnellstart_1, schnellstart_2, hochladen_1, hochladen_2, ordner_und_tags_1,
    freigaben_1, freigaben_2, versionen_1, eingaben_speichern_1, eingaben_speichern_2,
    postkorb_1, postkorb_2, sicherung_1, sicherung_2, scorm_1, scorm_2, ki_1, ki_2, ki_3, ki_4,
    api_tokens_1, profil_1, befristetes_konto_1, befristetes_konto_2, modus_1, schueleransicht_1, schueleransicht_2,
    # Der Paket-Import legt Seiten an und kommt deshalb nach den Dashboard-Bildern.
    export_import_1,
    index_1, konfiguration_1, konfiguration_2, konfiguration_3, konfiguration_4, konfiguration_5, rollen_und_rechte_1, rollen_und_rechte_2,
    benutzer_1, benutzer_2, benutzer_3, einladungscodes_1, einladungscodes_2, nutzungsbedingungen_1,
    wartung_1, wartung_2, wartung_3, audit_log_1, audit_log_2, partner_apps_1, backup_und_update_1,
    gruppen_1, gruppen_2, gruppen_3, gruppen_4, benutzer_4, einladungscodes_3,
    # Schutz je Gruppe: nehmen ihren Zustand selbst zurück.
    konfiguration_6, konfiguration_7, gruppen_5, gruppen_6, haeufige_fragen_1,
    meldungen_1, meldungen_2, meldungen_3, freigaben_3,
    # IServ einrichten: legt die Gruppe frisch an und räumt sie wieder ab.
    iserv_einrichten_1, iserv_einrichten_2, iserv_einrichten_3,
    iserv_einrichten_4, iserv_einrichten_5, iserv_einrichten_6,
    # Skills und Aufräum-Werkzeuge (ADR 0011): ki_5 legt Seiten an und räumt sie wieder ab.
    ki_5, ki_6, konfiguration_8,
    # Linksammlung: baut die Sammlung von lehrkraft1 bei jedem Lauf frisch auf.
    linksammlung_1, linksammlung_2, linksammlung_3, konfiguration_9,
    # Videos: legen den Ordner „Videos“ mit einem Video und einer Seite an.
    videos_1, videos_2, videos_3, videos_4,
    # Hilfe ohne Anmeldung: schalten sie nur für die Aufnahme ein.
    konfiguration_10, konfiguration_11,
    # Mein Wissen: Hausregeln und Themen entstehen je Lauf frisch, dazu ein Vorschlag.
    mein_wissen_1, mein_wissen_2, mein_wissen_3, mein_wissen_4, mein_wissen_5, mein_wissen_6,
    konfiguration_12, update_info_wissen,
]


def main() -> int:
    wanted = [a for a in sys.argv[1:] if not a.startswith("-")]
    failed = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            args=["--no-sandbox", "--lang=de-DE",
                  f"--host-resolver-rules=MAP *.demo.example.org 127.0.0.1:{PORT}"]
        )
        demo = Demo(browser)
        setup(demo)
        print("ids", {k: v for k, v in demo.ids.items() if k != "paket"})
        for shot in SHOTS:
            name = shot.__name__.replace("_", "-")
            if wanted and not any(name.startswith(w) for w in wanted):
                continue
            try:
                shot(demo)
            except Exception:  # noqa: BLE001 — weiter mit dem nächsten Bild
                failed.append(name)
                print(f"FAIL {name}\n{traceback.format_exc(limit=3)}")
                for local, page in [*demo._pages.items(), ("anonym", demo.last_anonymous)]:
                    try:
                        page.screenshot(path=os.path.join(OUT, f"fehler-{name}-{local}.png"))
                    except Exception:  # noqa: BLE001
                        pass
        browser.close()
    print(f"{len(failed)} fehlgeschlagen: {', '.join(failed)}" if failed else "alle Bilder aufgenommen")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
