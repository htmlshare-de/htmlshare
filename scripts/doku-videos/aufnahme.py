"""Erklärvideos der Hilfe aufnehmen (Rohfassung ohne Einspieler und Musik).

Läuft wie ``scripts/doku-screenshots/aufnahmen.py`` im Playwright-Container
gegen den Demo-Stack mit erfundenen Daten (README.md daneben). Je Zielgruppe
entsteht ``<out>/video/<bereich>.webm`` und ``<bereich>.json`` mit den
Zeitmarken der Einblendungen; ``schnitt.sh`` macht daraus das fertige Video.

    aufnahme.py                 alle Videos
    aufnahme.py lehrkraefte     nur eines (lehrkraefte, lehrkraefte-ki,
                                lehrkraefte-ki-aufraeumen, admin, admin-iserv)

Die Szenen stehen in ``docs/hilfe/videos/<bereich>-drehbuch.md``; die Texte
der Einblendungen hier müssen dazu passen.

Videos mit Sprecherstimme haben ihre Texte unter ``texte/<bereich>.json``
(siehe ``sprechtext.py``). ``Film.scene`` zeigt die Einblendung von dort und
hält die Szene, bis ihr Sprachstück zu Ende ist. Die Sprachstücke kommen aus
``sprache.py``; der Container sieht sie unter ``DOKU_SPRACHE``. Fehlen sie,
läuft die Aufnahme wie ohne Stimme.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import time

from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "doku-screenshots"))

from aufnahmen import (  # noqa: E402
    ACCOUNTS, ISERV_ADMIN, ISERV_ADRESSE, ISERV_CLIENT_ID, ISERV_GEHEIMNIS, ISERV_TEST_MELDUNG,
    KI_DOPPELT, KI_FRAGE, KI_ORDNER_NEU, PAGES, PORT,
    SCHULSERVER,
    SHARE, Demo, _groups_off, _groups_on, api, by, iserv_group_fresh, iserv_group_remove,
    ki_sort_apply, ki_sort_fresh, ki_sort_remove, ki_vorschlag, route_ki_chat,
    route_schulserver, setup, upload,
)
from material import _page  # noqa: E402

import sprechtext  # noqa: E402

OUT = os.path.join(os.environ.get("DOKU_OUT", "/out"), "video")
# Aufnahme in 1920×1080. Die Seite selbst wird 1,5-fach vergrößert (wie ein
# 1280 Pixel breites Fenster), damit die Oberfläche im Video gut lesbar ist.
VIDEO = {"width": 1920, "height": 1080}
VIEWPORT = VIDEO
# Die Stimme setzt kurz nach der Einblendung ein; nach ihrem Ende bleibt die
# Szene noch einen Augenblick stehen. schnitt.py legt den Ton genauso.
VORLAUF = sprechtext.VORLAUF
NACHLAUF = 0.6

# Einblendung unten, sichtbarer Mauszeiger und Klick-Markierung. Läuft als
# Init-Skript in jedem Dokument der Aufnahme; die letzte Einblendung wandert
# über sessionStorage mit auf die nächste Seite.
OVERLAY_JS = r"""
(() => {
  if (window.top !== window) return;
  const make = () => {
    if (!document.documentElement || document.getElementById('doku-caption')) return;
    const zoom = document.createElement('style');
    zoom.textContent = 'body{zoom:1.5}';
    document.documentElement.appendChild(zoom);
    const cap = document.createElement('div');
    cap.id = 'doku-caption';
    cap.style.cssText = 'position:fixed;left:50%;bottom:50px;transform:translateX(-50%);z-index:2147483646;' +
      'max-width:86vw;padding:20px 40px;border-radius:20px;background:rgba(17,24,39,.92);color:#fff;' +
      'font:600 44px/1.25 system-ui,"DejaVu Sans",sans-serif;text-align:center;box-shadow:0 8px 30px rgba(0,0,0,.35);' +
      'opacity:0;transition:opacity .35s;pointer-events:none';
    const cur = document.createElement('div');
    cur.id = 'doku-cursor';
    cur.style.cssText = 'position:fixed;left:0;top:0;z-index:2147483647;width:40px;height:40px;pointer-events:none;' +
      'transform:translate(-200px,-200px)';
    cur.innerHTML = '<svg viewBox="0 0 24 24" width="40" height="40"><path d="M3 2l7.5 18 2.4-7.3L20 10.2z" ' +
      'fill="#111827" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.documentElement.append(cap, cur);
    const last = sessionStorage.getItem('doku-caption');
    if (last) { cap.textContent = last; cap.style.opacity = '1'; }
    const pos = JSON.parse(sessionStorage.getItem('doku-cursor') || 'null');
    if (pos) cur.style.transform = `translate(${pos[0]}px,${pos[1]}px)`;
    addEventListener('mousemove', (e) => {
      cur.style.transform = `translate(${e.clientX}px,${e.clientY}px)`;
      sessionStorage.setItem('doku-cursor', JSON.stringify([e.clientX, e.clientY]));
    }, true);
    addEventListener('mousedown', (e) => {
      const r = document.createElement('div');
      r.style.cssText = `position:fixed;left:${e.clientX - 33}px;top:${e.clientY - 33}px;width:66px;height:66px;` +
        'border-radius:50%;border:6px solid #dc3545;z-index:2147483646;pointer-events:none;opacity:.9;' +
        'transition:transform .45s ease-out,opacity .45s ease-out';
      document.documentElement.append(r);
      requestAnimationFrame(() => { r.style.transform = 'scale(1.9)'; r.style.opacity = '0'; });
      setTimeout(() => r.remove(), 500);
    }, true);
  };
  window.__dokuCaption = (text) => {
    make();
    const cap = document.getElementById('doku-caption');
    if (text) { cap.textContent = text; cap.style.opacity = '1'; sessionStorage.setItem('doku-caption', text); }
    else { cap.style.opacity = '0'; sessionStorage.removeItem('doku-caption'); }
  };
  make();
  new MutationObserver((_, obs) => { if (document.documentElement) { make(); obs.disconnect(); } })
    .observe(document, {childList: true});
  document.addEventListener('DOMContentLoaded', make);
})();
"""


class Film:
    """Eine Aufnahme: Seite mit Einblendungen, Mauszeiger und Zeitmarken."""

    def __init__(self, browser, area: str, account: str):
        self.area = area
        self.ctx = browser.new_context(
            viewport=VIEWPORT, locale="de-DE", timezone_id="Europe/Berlin",
            record_video_dir=os.path.join(OUT, "roh"), record_video_size=VIDEO,
        )
        self.ctx.add_init_script(OVERLAY_JS)
        self.page = self.ctx.new_page()
        self.t0 = time.monotonic()  # Beginn der Videodatei
        self.start = 0.0  # ab hier zählt das Video (Anmeldung wird abgeschnitten)
        self.cues: list[dict] = []
        self.mouse = (960.0, 540.0)
        self.texte = {s.id: s for s in sprechtext.szenen(area)} if area in sprechtext.videos() else {}
        self.frei = 0.0  # vorher darf die nächste Szene nicht beginnen (Sprachstück läuft noch)
        acc = ACCOUNTS[account]
        p = self.page
        p.goto(SHARE + "/anmelden")
        p.fill("#email", acc["email"])
        p.fill("#password", acc["password"])
        p.click("button[type=submit]")
        p.wait_for_url("**/dashboard*", timeout=20000)

    def now(self) -> float:
        return time.monotonic() - self.t0 - self.start

    def begin(self) -> None:
        """Ab jetzt gehört das Bild zum Video."""
        self.page.wait_for_timeout(600)
        self.start = time.monotonic() - self.t0
        self.page.mouse.move(*self.mouse)

    def say(self, text: str, scene: str | None = None) -> None:
        if self.cues and "end" not in self.cues[-1]:
            self.cues[-1]["end"] = round(self.now(), 2)
        self.page.evaluate("(t) => window.__dokuCaption && window.__dokuCaption(t)", text)
        if text:
            cue = {"start": round(self.now(), 2), "text": text}
            if scene:
                cue["id"] = scene
            self.cues.append(cue)

    def finish_speech(self) -> None:
        """Warten, bis das Sprachstück der laufenden Szene zu Ende ist."""
        rest = self.frei - self.now()
        if rest > 0:
            self.wait(rest)

    def scene(self, scene: str) -> None:
        """Nächste Szene aus ``texte/<bereich>.json``: Einblendung zeigen, Zeit für die Stimme merken."""
        s = self.texte[scene]
        self.finish_speech()
        self.say(s.einblendung, scene)
        teil = sprechtext.stueck(s)
        self.frei = self.now() + VORLAUF + teil[1]["laenge"] + NACHLAUF if teil else 0.0

    def wait(self, seconds: float) -> None:
        self.page.wait_for_timeout(int(seconds * 1000))

    def move(self, target, steps: int = 28) -> None:
        loc = self.page.locator(target).first if isinstance(target, str) else target
        loc.scroll_into_view_if_needed()
        box = loc.bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        x0, y0 = self.mouse
        for i in range(1, steps + 1):
            f = i / steps
            f = f * f * (3 - 2 * f)  # weich anfahren und abbremsen
            self.page.mouse.move(x0 + (x - x0) * f, y0 + (y - y0) * f)
            self.page.wait_for_timeout(16)
        self.mouse = (x, y)

    def click(self, target, after: float = 0.9) -> None:
        self.move(target)
        self.wait(0.35)
        self.page.mouse.click(*self.mouse)
        self.wait(after)

    def goto(self, url: str, wait_for: str | None = None, after: float = 0.8) -> None:
        self.page.goto(url)
        if wait_for:
            self.page.wait_for_selector(wait_for, timeout=20000)
        self.wait(after)

    def scroll(self, pixels: int, seconds: float = 1.2) -> None:
        steps = max(1, int(seconds * 30))
        for _ in range(steps):
            self.page.mouse.wheel(0, pixels / steps)
            self.page.wait_for_timeout(33)

    def finish(self) -> None:
        self.finish_speech()
        self.say("")
        self.wait(1.2)
        end = self.now()
        video = self.page.video
        self.ctx.close()
        os.makedirs(OUT, exist_ok=True)
        shutil.move(video.path(), os.path.join(OUT, f"{self.area}.webm"))
        meta = {"start": round(self.start, 2), "duration": round(end, 2), "cues": self.cues}
        with open(os.path.join(OUT, f"{self.area}.json"), "w", encoding="utf-8") as fh:
            json.dump(meta, fh, ensure_ascii=False, indent=2)
        print(f"ok   {self.area}: {end:.0f} s, {len(self.cues)} Einblendungen")


PLANETEN = _page(
    "Planeten unseres Sonnensystems",
    "<ol><li>Merkur</li><li>Venus</li><li>Erde</li><li>Mars</li><li>Jupiter</li>"
    "<li>Saturn</li><li>Uranus</li><li>Neptun</li></ol>"
    '<div class="karte">Merksatz: Mein Vater erklärt mir jeden Sonntag unseren Nachthimmel.</div>',
)
PLANETEN_V2 = PLANETEN.replace(b"Merksatz:", b"Merksatz zum Lernen:")


def tile(page, title: str):
    return page.locator("section.hl-main .row.g-3 .card", has=page.locator(f"h3:text-is('{title}')")).first


def lehrkraefte(demo: Demo, browser) -> None:
    ids = demo.ids
    helper = demo.user("lehrkraft1")
    api(helper, "POST", "/api/v1/me/ui-mode", json={"mode": "standard"})
    for old in [p for p in api(helper, "GET", "/api/v1/pages?limit=200") if p["title"].startswith("Planeten")]:
        api(helper, "DELETE", f"/api/v1/pages/{old['id']}?purge=true")

    f = Film(browser, "lehrkraefte", "lehrkraft1")
    p = f.page
    f.goto(SHARE + "/dashboard", "section.hl-main .row.g-3 .card", 1.0)
    f.begin()

    f.say("HTMLShare bringt deine Lernseiten per Link zur Klasse")
    f.wait(4.5)

    f.say("Hochladen: Datei wählen oder einfach hineinziehen")
    f.move("[data-tour=upload] button:not(.dropdown-toggle-split)")
    f.wait(0.8)
    f.move("[data-tour=dropzone]")
    f.wait(0.6)
    p.locator("[data-tour=dropzone] input[type=file], input[x-ref=fileInput]").first.set_input_files(
        {"name": "Planeten unseres Sonnensystems.html", "mimeType": "text/html", "buffer": PLANETEN}
    )
    tile(p, "Planeten unseres Sonnensystems").wait_for(timeout=20000)
    tile(p, "Planeten unseres Sonnensystems").scroll_into_view_if_needed()
    f.wait(1.0)
    f.say("Fertig: Die Seite hat sofort einen eigenen Link")
    f.move(tile(p, "Planeten unseres Sonnensystems"))
    f.wait(3.0)

    f.say("Im ⋮-Menü: Link kopieren oder QR-Code zeigen")
    f.click(tile(p, "Planeten unseres Sonnensystems").locator(".dropdown > button[data-bs-toggle=dropdown]"))
    f.wait(1.5)
    f.click(".dropdown-menu.show button.dropdown-item:has(i.bi-qr-code)", after=1.2)
    f.wait(4.0)
    p.keyboard.press("Escape")
    f.wait(0.6)

    f.say("So sieht deine Klasse die Seite – ganz ohne Anmeldung")
    planeten = by(api(p, "GET", "/api/v1/pages?limit=200"), "title", "Planeten unseres Sonnensystems")
    f.goto(f"{PAGES}/p/{planeten['primary_share_slug']}", "h1", 0.5)
    f.wait(4.5)
    f.goto(SHARE + "/dashboard", "section.hl-main .row.g-3 .card", 0.8)

    f.say("Fehler entdeckt? Neue Version hochladen – der Link bleibt gleich")
    card = tile(p, "Planeten unseres Sonnensystems")
    f.click(card.locator(".dropdown > button[data-bs-toggle=dropdown]"))
    f.move(".dropdown-menu.show button.dropdown-item:has(i.bi-cloud-upload)")
    f.wait(2.0)
    p.keyboard.press("Escape")
    api(p, "POST", f"/api/v1/pages/{planeten['id']}/upload", form={"note": "Merksatz"},
        files=upload("index.html", PLANETEN_V2))
    f.wait(1.5)

    f.say("In den Eigenschaften: je Klasse ein eigener Link")
    f.click(".hl-folder-row:has-text('Erdkunde 7b')", after=1.0)
    f.click(tile(p, "Hauptstädte Europas").locator(".dropdown > button[data-bs-toggle=dropdown]"))
    f.click(".dropdown-menu.show button.dropdown-item:has(i.bi-sliders)", after=1.0)
    f.click(".modal .nav-tabs .nav-link:text-is('Freigaben'):visible", after=1.0)
    f.wait(2.5)
    f.say("Mit Passwort und Ablaufdatum, wenn du möchtest")
    f.click(".modal .list-group-item button[title='Bearbeiten']:visible >> nth=1", after=1.0)
    # Passwort und Ablauf über die Einblendung holen.
    p.evaluate(
        "() => { const e = [...document.querySelectorAll('#sm-unlim')].find((x) => x.offsetParent);"
        " if (e) e.scrollIntoView({behavior: 'smooth', block: 'center'}); }"
    )
    f.wait(1.0)
    f.move("#sm-unlim:visible")
    f.wait(3.5)
    p.keyboard.press("Escape")
    f.wait(0.5)
    close = p.locator(".modal button:text-is('Abbrechen'):visible")
    if close.count():
        f.click(close.last, after=0.6)

    f.say("Mehr Funktionen? Schalte den Expertenmodus ein")
    f.click("[data-tour=account] > a.dropdown-toggle", after=1.0)
    f.move("[data-hs=ui-mode]")
    f.wait(1.2)
    f.click("#hs-ui-mode", after=1.5)
    p.wait_for_load_state("load")
    f.wait(2.5)

    f.say("Eingaben der Klasse einsammeln und auswerten")
    f.goto(f"{SHARE}/ergebnisse/{ids['share_7a']['id']}", "main table.table tbody tr", 0.8)
    f.move("main table.table tbody tr")
    f.wait(4.0)

    f.say("Material mit Kolleg:innen teilen: der Postkorb")
    f.click("#hs-postkorb-link, a[href='/postkorb']", after=1.2)
    p.wait_for_selector("main .card button.btn-success")
    f.move("main .card button.btn-success")
    f.wait(4.0)

    f.say("Mehr Hilfe findest du oben rechts unter ?")
    f.click("[data-tour=help] > a.dropdown-toggle", after=1.2)
    f.move("[data-hs=nav-hilfe-themen]")
    f.wait(1.0)
    f.click("[data-hs=nav-hilfe-themen]", after=1.0)
    p.wait_for_selector("[data-hs=hilfe-bereich-lehrkraefte]")
    f.wait(4.5)
    f.finish()

    api(helper, "POST", "/api/v1/me/ui-mode", json={"mode": "expert"})


def admin(demo: Demo, browser) -> None:
    f = Film(browser, "admin", "admin")
    p = f.page
    f.goto(SHARE + "/dashboard", "nav.navbar", 1.0)
    f.begin()

    f.say("Als Admin verwaltest du Konten, Rechte und Einstellungen")
    f.click("nav .dropdown-toggle:has(i.bi-shield-lock)", after=1.0)
    f.wait(4.0)

    f.say("Benutzer: Konten per Einladung anlegen")
    f.click(".dropdown-menu.show a[href='/admin/users']", after=1.0)
    p.wait_for_selector("main table.table-hover tbody tr")
    f.wait(2.0)
    f.click("button[\\@click='openInvite()']", after=1.2)
    for selector, value in (("first_name", "Nora"), ("last_name", "Lindner"), ("email", "nora.lindner@demo.example.org")):
        field = p.locator(f".modal input[x-model='form.{selector}']:visible, .modal input[x-model='invite.{selector}']:visible").first
        if field.count():
            f.move(field)
            field.click()
            field.type(value, delay=55)
            f.wait(0.3)
    f.wait(2.0)
    p.keyboard.press("Escape")
    cancel = p.locator(".modal button:text-is('Abbrechen'):visible")
    if cancel.count():
        f.click(cancel.last, after=0.6)

    f.say("Im Menü je Konto: Rechte, Sperren, Passwort-Reset")
    row = p.locator("main table.table-hover tbody tr", has_text="Lena Berger").first
    f.click(row.locator("button[data-bs-toggle=dropdown]"), after=1.0)
    f.wait(4.0)
    p.keyboard.press("Escape")

    f.say("Berechtigungen: festlegen, was Admins und Lehrkräfte dürfen")
    f.goto(SHARE + "/admin/permissions", "main table.table-hover tbody tr", 0.8)
    f.move("ul.nav.nav-tabs")
    f.wait(2.0)
    f.click(p.locator("ul.nav.nav-tabs button.nav-link", has_text="Verwaltung"), after=2.0)
    f.say("Der Standardmodus zeigt neuen Konten nur das Wichtigste")
    f.click(p.locator("ul.nav.nav-tabs button.nav-link", has_text="Standardmodus"), after=1.0)
    f.wait(3.5)

    f.say("Einstellungen: Funktionen der Instanz ein- und ausschalten")
    f.goto(SHARE + "/admin/settings?reiter=allgemein", "input[x-model='form.app_name']", 0.8)
    f.wait(2.0)
    for heading in ("Versand an Kolleg", "Eingaben speichern", "Datenschutz-Check"):
        p.evaluate(
            "(t) => { const h = [...document.querySelectorAll('main h2')].find((e) => e.textContent.includes(t));"
            " if (h) h.closest('.card').scrollIntoView({behavior: 'smooth', block: 'start'}); }",
            heading,
        )
        f.wait(2.6)

    f.say("System: Zwei-Faktor-Anmeldung, Mail und Sicherungen")
    f.goto(SHARE + "/admin/settings?reiter=anmeldung", "#zwei-faktor", 0.8)
    p.evaluate("document.querySelector('#zwei-faktor').scrollIntoView({behavior: 'smooth', block: 'center'})")
    f.wait(1.5)
    f.move("#zwei-faktor")
    f.wait(4.0)

    f.say("Wartung: Banner und Info-Mail vor einem Update")
    f.goto(SHARE + "/admin/mitteilungen", "input[x-model='banner.text']", 0.8)
    field = p.locator("input[x-model='banner.text']")
    f.scroll(260, 0.8)
    f.move(field)
    field.click()
    field.type("Update am Mittwoch 18:00–18:30, kurze Downtime möglich.", delay=40)
    f.wait(3.0)

    f.say("Das Audit-Log zeigt, wer wann was geändert hat")
    f.goto(SHARE + "/admin/audit", "main table tbody tr", 0.8)
    f.move("main table tbody tr >> nth=2")
    f.wait(4.5)

    f.say("Mehr Hilfe findest du oben rechts unter ?")
    f.click("[data-tour=help] > a.dropdown-toggle", after=1.2)
    f.click("[data-hs=nav-hilfe-themen]", after=1.0)
    p.wait_for_selector("[data-hs=hilfe-bereich-admin]")
    p.evaluate("document.querySelector('#admin').scrollIntoView({behavior: 'smooth', block: 'start'})")
    f.wait(5.0)
    f.finish()


# --- „Seite mit KI bauen“ ---------------------------------------------------------
# Der KI-Chat ist nachgestellt (ki-chat.html): kein Anbieter, keine echte KI.
# Die „Antwort“ ist das vorbereitete Quiz aus ki-quiz.html. Zwischenablage: Die
# Aufnahme setzt die Texte selbst ein (der Demo-Stack läuft ohne HTTPS, und der
# Browser der Aufnahme hat keine Zwischenablage) — die Oberfläche reagiert wie
# bei Strg+V.

HERE = os.path.dirname(os.path.abspath(__file__))
KI_CHAT = "http://ki-chat.demo.example.org/"
KI_TITLE = "Quiz: Hauptstädte Europas"
KI_WISH = "Ein Quiz mit 10 Fragen zu den Hauptstädten Europas, Klasse 7"
KI_FILE = "hauptstaedte-quiz.html"

PASTE_JS = """(code) => {
  const dt = new DataTransfer();
  dt.setData('text/plain', code);
  document.body.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dt, bubbles: true, cancelable: true}));
}"""


def _read(name: str) -> str:
    with open(os.path.join(HERE, name), encoding="utf-8") as fh:
        return fh.read()


def _purge_ki_pages(page) -> None:
    for old in [x for x in api(page, "GET", "/api/v1/pages?limit=200") if x["title"] == KI_TITLE]:
        api(page, "DELETE", f"/api/v1/pages/{old['id']}?purge=true")


def _center(f: Film, loc) -> None:
    """Kachel nach oben holen, damit ihr Menü nicht unter der Einblendung liegt."""
    loc.evaluate(
        "(e) => { for (const el of [document.body, document.querySelector('section.hl-main')])"
        " if (el) el.style.paddingBottom = '420px';"
        " e.scrollIntoView({behavior: 'smooth', block: 'start'}); }"
    )
    f.wait(0.7)


def _hop(f: Film, url: str, wait_for: str, text: str = "", scene: str | None = None) -> None:
    """Auf eine andere Adresse wechseln und dort die nächste Einblendung zeigen.

    Die Einblendung liegt je Adresse im sessionStorage; ohne das Aufräumen
    blitzt bei der Rückkehr die alte Einblendung dieser Adresse auf. Mit
    ``scene`` kommt die Einblendung aus der Textdatei; gewechselt wird erst,
    wenn das Sprachstück der Szene davor zu Ende ist.
    """
    f.finish_speech()
    f.page.evaluate("() => sessionStorage.removeItem('doku-caption')")
    f.goto(url, wait_for, 0.2)
    if scene:
        f.scene(scene)
    else:
        f.say(text)
    f.wait(0.6)


def lehrkraefte_ki(demo: Demo, browser) -> None:
    quiz = _read("ki-quiz.html")
    quiz_v2 = quiz.replace("font-size: 18px", "font-size: 22px")
    assert quiz_v2 != quiz
    chat_html = _read("ki-chat.html")
    helper = demo.user("lehrkraft1")
    api(helper, "POST", "/api/v1/me/ui-mode", json={"mode": "standard"})
    _purge_ki_pages(helper)

    f = Film(browser, "lehrkraefte-ki", "lehrkraft1")
    p = f.page
    f.ctx.route(
        KI_CHAT + "**",
        lambda route: route.fulfill(status=200, content_type="text/html; charset=utf-8", body=chat_html),
    )
    f.goto(SHARE + "/dashboard", "section.hl-main .row.g-3 .card", 1.0)
    f.begin()

    f.say("Lass dir Lernseiten von einer KI bauen")
    f.wait(3.0)
    link = p.locator("[data-tour=dropzone] a[href='/hilfe/ki-prompt']")
    f.move(link)
    f.wait(1.2)
    f.click(link, after=0.8)
    p.wait_for_selector("#ki-prompt-copy")

    f.say("Der KI-Prompt erklärt der KI die Regeln")
    f.wait(1.5)
    f.scroll(320, 1.2)
    f.wait(1.8)
    f.scroll(-320, 0.9)
    prompt = p.locator("#ki-prompt-text").input_value()
    f.click("#ki-prompt-copy", after=2.2)

    _hop(f, KI_CHAT, "#input", "In einen neuen Chat einfügen: Strg+V")
    f.click("#input", after=0.9)
    p.evaluate("(t) => window.kiChat.paste(t)", prompt)
    f.wait(3.5)

    f.say("Darunter schreibst du deinen Wunsch")
    p.locator("#input").press("Control+End")
    p.keyboard.type(KI_WISH, delay=45)
    f.wait(1.6)
    f.click("#send", after=2.4)

    f.say("Die KI liefert eine fertige HTML-Datei")
    p.evaluate(
        "([t, n, c]) => window.kiChat.reply(t, n, c)",
        ["Gern! Hier ist das Quiz als eine einzige HTML-Datei, ohne fremde Server:", KI_FILE, quiz],
    )
    f.wait(3.0)
    f.click(p.locator(".code .copy").last, after=2.0)

    _hop(f, SHARE + "/dashboard", "section.hl-main .row.g-3 .card", "Im Dashboard einfügen: Strg+V")
    f.wait(2.0)
    p.evaluate(PASTE_JS, quiz)
    p.wait_for_selector("#paste-title", state="visible")
    f.wait(3.5)
    f.click(p.locator(".modal-footer button.btn-primary:visible", has_text="Veröffentlichen"), after=0.5)
    tile(p, KI_TITLE).wait_for(timeout=20000)
    tile(p, KI_TITLE).scroll_into_view_if_needed()
    f.move(tile(p, KI_TITLE))
    f.wait(2.5)

    f.say("HTMLShare prüft die Seite auf fremde Server")
    _center(f, tile(p, KI_TITLE))
    f.click(tile(p, KI_TITLE).locator(".dropdown > button[data-bs-toggle=dropdown]"))
    f.click(".dropdown-menu.show button.dropdown-item:has(i.bi-clock-history)", after=1.2)
    badge = p.locator("button[title='Datenschutz-Check anzeigen']:visible").first
    badge.wait_for(timeout=20000)
    f.move(badge)
    f.wait(4.0)
    f.click(p.locator(".modal-header .btn-close:visible").last, after=0.6)

    page_row = by(api(p, "GET", "/api/v1/pages?limit=200"), "title", KI_TITLE)
    _hop(f, f"{PAGES}/p/{page_row['primary_share_slug']}", "#antworten button", "So sieht deine Klasse das Quiz")
    f.wait(1.0)
    f.click("#antworten button:text-is('Paris')", after=1.8)
    f.click("#weiter", after=2.2)

    _hop(f, SHARE + "/dashboard", "section.hl-main .row.g-3 .card", "Link oder QR-Code gibst du an die Klasse")
    _center(f, tile(p, KI_TITLE))
    f.click(tile(p, KI_TITLE).locator(".dropdown > button[data-bs-toggle=dropdown]"))
    f.wait(1.0)
    f.click(".dropdown-menu.show button.dropdown-item:has(i.bi-qr-code)", after=1.2)
    f.wait(3.5)
    p.keyboard.press("Escape")
    f.wait(0.6)

    _hop(f, KI_CHAT, "#input", "Nachbessern? Schreib es einfach der KI")
    f.click("#input", after=0.5)
    p.keyboard.type("Bitte mach die Schrift größer.", delay=50)
    f.wait(1.0)
    f.click("#send", after=2.0)
    p.evaluate(
        "([t, n, c]) => window.kiChat.reply(t, n, c)",
        ["Erledigt, die Schrift ist jetzt größer. Hier ist die neue Fassung:", KI_FILE, quiz_v2],
    )
    f.wait(2.2)
    f.click(p.locator(".code .copy").last, after=1.6)

    _hop(f, SHARE + "/dashboard", "section.hl-main .row.g-3 .card", "Neue Version – der Link bleibt gleich")
    _center(f, tile(p, KI_TITLE))
    f.click(tile(p, KI_TITLE).locator(".dropdown > button[data-bs-toggle=dropdown]"))
    f.click(".dropdown-menu.show button.dropdown-item:has(i.bi-code-slash)", after=1.2)
    area = p.locator(".modal textarea.font-monospace:visible").first
    area.wait_for(timeout=20000)
    f.wait(1.0)
    area.evaluate(
        "(el, code) => { el.value = code; el.dispatchEvent(new Event('input', {bubbles: true})); }", quiz_v2
    )
    f.wait(2.5)
    f.click(p.locator(".modal-footer button.btn-primary:visible", has_text="Neue Version anlegen"), after=2.5)

    f.say("Mehr dazu findest du unter ? → KI")
    f.click("[data-tour=help] > a.dropdown-toggle", after=1.2)
    f.click("[data-hs=nav-hilfe-themen]", after=1.0)
    p.wait_for_selector("[data-hs=hilfe-bereich-lehrkraefte]")
    f.click("a[href='/hilfe/themen/lehrkraefte/ki']", after=1.0)
    p.wait_for_selector("[data-hs=hilfe-seite]")
    f.wait(4.0)
    f.finish()

    _purge_ki_pages(helper)
    api(helper, "POST", "/api/v1/me/ui-mode", json={"mode": "expert"})


# --- „Mit KI sortieren und aufräumen“ -----------------------------------------------
#
# Drehbuch: docs/hilfe/videos/lehrkraefte-ki-aufraeumen-drehbuch.md. Der
# verbundene KI-Assistent ist nachgestellt (ki-chat.html). Was er „tut“,
# erledigt die Aufnahme über die API, damit das Dashboard den echten Stand
# zeigt. Ältere Versionen löscht die Aufnahme nicht wirklich: Das träfe das
# ganze Demo-Konto und damit die Bilder zum Thema „Versionen“.


def _ask(f: Film, text: str, after: float = 1.6) -> None:
    f.click("#input", after=0.4)
    f.page.keyboard.type(text, delay=38)
    f.wait(0.9)
    f.click("#send", after=after)


def _answer(f: Film, text: str, tools: list[str]) -> None:
    f.page.evaluate("([t, tools]) => window.kiChat.answer(t, tools)", [text, tools])


def _old_versions(page) -> tuple[int, int]:
    """Ältere Versionen des Kontos, wenn je Seite die aktuelle und die davor bleiben."""
    count = size = 0
    for row in api(page, "GET", "/api/v1/pages?limit=200"):
        versions = sorted(api(page, "GET", f"/api/v1/pages/{row['id']}/versions"),
                          key=lambda v: v["version"], reverse=True)[2:]
        count += len(versions)
        size += sum(v["size_bytes"] for v in versions)
    return count, size


def lehrkraefte_ki_aufraeumen(demo: Demo, browser) -> None:
    helper = demo.user("lehrkraft1")
    api(helper, "POST", "/api/v1/me/ui-mode", json={"mode": "expert"})
    ki_sort_fresh(helper)
    # Reste des Probedurchgangs (scripts/durchgang) gehören nicht ins Bild des Papierkorbs.
    for old in api(helper, "GET", "/api/v1/pages?limit=200&deleted=true"):
        if old["title"].startswith("Durchgang"):
            api(helper, "POST", f"/api/v1/pages/{old['id']}/restore")
            api(helper, "DELETE", f"/api/v1/pages/{old['id']}?purge=true")
    helper.wait_for_timeout(15000)  # Vorschaubilder der neuen Seiten abwarten
    try:
        f = Film(browser, "lehrkraefte-ki-aufraeumen", "lehrkraft1")
        p = f.page
        route_ki_chat(f.ctx)
        cards = "section.hl-main .row.g-3 .card"
        f.goto(SHARE + "/dashboard", cards, 1.0)
        f.begin()

        f.scene("sortieren")
        f.wait(1.5)
        f.scroll(420, 1.4)
        f.wait(1.6)
        f.scroll(-420, 1.0)
        f.wait(0.8)

        f.scene("verbinden")
        f.goto(SHARE + "/einstellungen#ki-assistenten", "[data-hs=mcp-connect]", 0.6)
        p.evaluate("document.querySelector('#ki-assistenten').scrollIntoView({behavior: 'smooth', block: 'start'})")
        f.wait(1.0)
        f.move("[data-hs=mcp-url]")
        f.wait(3.6)

        _hop(f, KI_CHAT, "#input", scene="bitten")
        p.evaluate("(n) => window.kiChat.connect(n)", "HTMLShare")
        f.wait(0.8)
        _ask(f, KI_FRAGE, after=2.2)

        f.scene("vorschlag")
        _answer(f, ki_vorschlag(), ["HTMLShare · Seiten lesen", "HTMLShare · Ordner lesen"])
        f.wait(6.5)

        f.scene("ja")
        _ask(f, "Ja, mach das.", after=2.0)
        ki_sort_apply(helper)
        _answer(
            f,
            f"Erledigt.\n- Ordner „{KI_ORDNER_NEU}“ angelegt\n- 6 Seiten einsortiert\n\n"
            "Alle Links sind gleich geblieben.",
            ["HTMLShare · Ordner anlegen", "HTMLShare · Seite verschieben (6)"],
        )
        f.wait(4.5)

        _hop(f, SHARE + "/dashboard", cards, scene="ordner")
        row = p.locator("aside#hl-sidebar .hl-folder-row", has_text=KI_ORDNER_NEU).first
        row.wait_for(timeout=20000)
        f.move(row)
        f.wait(1.0)
        f.click(row, after=1.2)
        f.scroll(300, 0.9)  # Kacheln über die Einblendung holen, der Ordner bleibt im Bild
        f.wait(2.4)
        f.scene("links")
        f.move(tile(p, "Vokabeln Unit 3"))
        f.wait(3.6)

        count, size = _old_versions(helper)
        kb = max(1, round(size / 1024))
        _hop(f, KI_CHAT, "#input", scene="aufraeumen")
        _ask(f, "Räum bitte auch auf: doppelte Seiten und alte Versionen.", after=2.2)
        _answer(
            f,
            "Das habe ich gefunden:\n"
            f"- „{KI_DOPPELT}“ ist ein Doppel von „Vokabeln Unit 3“. Vorschlag: in den Papierkorb.\n"
            f"- {count} ältere Versionen ({kb} kB). Die aktuelle und die davor bleiben je Seite.\n\n"
            "Den Papierkorb kannst du 30 Tage lang zurückholen. Gelöschte Versionen sind endgültig weg. "
            "Soll ich beides machen?",
            ["HTMLShare · Seiten lesen", "HTMLShare · Versionen zählen"],
        )
        f.wait(7.5)

        f.scene("endgueltig")
        _ask(f, "Ja, beides.", after=2.0)
        doppelt = by(api(helper, "GET", "/api/v1/pages?limit=200"), "title", KI_DOPPELT)
        api(helper, "DELETE", f"/api/v1/pages/{doppelt['id']}")
        _answer(
            f,
            f"Erledigt.\n- „{KI_DOPPELT}“ liegt im Papierkorb\n- {count} ältere Versionen gelöscht ({kb} kB frei)",
            ["HTMLShare · In den Papierkorb", "HTMLShare · Ältere Versionen löschen"],
        )
        f.wait(4.5)

        _hop(f, SHARE + "/dashboard", cards, scene="papierkorb")
        trash = p.locator("aside#hl-sidebar button.list-group-item", has_text="Papierkorb").first
        f.click(trash, after=1.4)
        f.scroll(300, 0.9)
        f.move(tile(p, KI_DOPPELT))
        f.wait(4.0)

        f.scene("hilfe")
        f.click("[data-tour=help] > a.dropdown-toggle", after=1.2)
        f.click("[data-hs=nav-hilfe-themen]", after=1.0)
        p.wait_for_selector("[data-hs=hilfe-bereich-lehrkraefte]")
        f.click("a[href='/hilfe/themen/lehrkraefte/ki']", after=1.0)
        p.wait_for_selector("[data-hs=hilfe-seite]")
        f.wait(4.0)
        f.finish()
    finally:
        ki_sort_remove(helper)


# --- IServ anbinden (für Admins einer Gruppe) ----------------------------------------
#
# Drehbuch: docs/hilfe/videos/admin-iserv-drehbuch.md. Die Seiten des
# Schulservers sind nachgestellt (schulserver.html), ebenso die Zwischenablage
# und die Antwort auf „Verbindung prüfen“.


def _type(f: Film, selector: str, text: str, delay: int = 55) -> None:
    f.click(selector, after=0.3)
    f.page.locator(selector).first.fill("")
    f.page.keyboard.type(text, delay=delay)
    f.wait(0.5)


def _open_iserv_dialog(f: Film) -> None:
    # Der Dialog endet über der Einblendung, damit seine Knöpfe sichtbar bleiben.
    f.page.add_style_tag(content=".modal-dialog{height:calc(100% - 160px)!important;"
                                 "max-height:calc(100% - 160px)!important}")
    f.click("[data-hs=group-iserv]", after=1.0)
    f.page.wait_for_selector("[data-hs=group-iserv-issuer]", state="visible")
    f.wait(0.6)


def admin_iserv(demo: Demo, browser) -> None:
    admin_page = demo.user("admin")
    admin_page.goto(SHARE + "/admin/gruppen")
    _groups_on(admin_page)
    iserv_group_fresh(admin_page)
    redirect = SHARE.replace("http://", "https://") + "/auth/iserv/callback"
    try:
        f = Film(browser, "admin-iserv", ISERV_ADMIN)
        p = f.page
        route_schulserver(f.ctx)
        f.goto(SHARE + "/admin/gruppen", "[data-hs=group-iserv]", 1.0)
        f.begin()

        f.say("Dein Kollegium meldet sich mit dem IServ-Konto an")
        f.wait(4.0)

        f.say("Die Einrichtung startest du unter „Meine Gruppe“")
        f.move("[data-hs=group-iserv]")
        f.wait(1.2)
        _open_iserv_dialog(f)
        f.wait(2.0)

        f.say("Kopiere zuerst die Weiterleitungs-URI")
        f.move("[data-hs=group-iserv-redirect] code")
        f.wait(1.2)
        f.click("[data-hs=group-iserv-redirect] button", after=2.2)

        _hop(f, SCHULSERVER, "[data-ss=band]", "Im IServ: Verwaltung, System, Single-Sign-On")
        f.wait(1.0)
        f.click("[data-ss=nav-system]", after=1.4)
        f.click("[data-ss=menu-sso]", after=1.6)

        f.say("Lege einen neuen Client an")
        f.wait(0.8)
        f.click("[data-ss=add]", after=1.6)

        f.say("Name eintragen, „Vertrauenswürdig“ auf Ja")
        _type(f, "[data-ss=name]", "HTMLShare")
        f.move("[data-ss=trust]")
        f.wait(0.5)
        p.select_option("[data-ss=trust]", "1")
        f.wait(2.2)

        f.say("Nur das Kollegium darf sich anmelden")
        f.click("[data-ss=tab-rechte]", after=1.0)
        f.move("[data-ss=groups]")
        f.wait(0.5)
        p.select_option("[data-ss=groups]", "Lehrer")
        f.wait(2.6)

        f.say("Grant-Typ: nur Autorisierungs-Code")
        f.click("[data-ss=tab-beschraenkungen]", after=1.0)
        f.click("[data-ss=grant-code]", after=2.4)

        f.say("Alle sechs Scopes anhaken")
        f.scroll(190, 0.8)  # die Liste liegt sonst unter der Einblendung
        for box in p.locator("[data-ss=scope]").all():
            f.click(box, after=0.25)
        f.wait(2.0)

        f.say("Weiterleitungs-URI einfügen und speichern")
        f.scroll(-190, 0.5)
        f.click("[data-ss=tab-anwendung]", after=1.0)
        f.click("[data-ss=uri-add]", after=0.8)
        p.fill("[data-ss=uri]", redirect)  # nachgestellte Zwischenablage
        f.wait(2.0)
        f.click("[data-ss=save]", after=2.2)

        f.say("Client öffnen: Client-ID und Geheimnis kopieren")
        f.click(p.locator("[data-ss=client-link]").first, after=1.6)
        f.click("[data-ss=copy-id]", after=1.4)
        f.click("[data-ss=copy-secret]", after=2.0)

        _hop(f, SHARE + "/admin/gruppen", "[data-hs=group-iserv]", "In HTMLShare eintragen und speichern")
        _open_iserv_dialog(f)
        _type(f, "[data-hs=group-iserv-issuer]", ISERV_ADRESSE, delay=28)
        f.click("[data-hs=group-iserv-client-id]", after=0.3)
        p.fill("[data-hs=group-iserv-client-id]", ISERV_CLIENT_ID)  # nachgestellte Zwischenablage
        f.wait(0.8)
        f.click("[data-hs=group-iserv-secret]", after=0.3)
        p.fill("[data-hs=group-iserv-secret]", ISERV_GEHEIMNIS)
        f.wait(1.2)
        f.click("[data-hs=group-iserv-save]", after=1.8)

        f.say("Prüfe die Verbindung")
        _open_iserv_dialog(f)
        f.click("[data-hs=group-iserv-test]", after=1.0)
        p.wait_for_selector(ISERV_TEST_MELDUNG, state="visible")
        p.locator(ISERV_TEST_MELDUNG).scroll_into_view_if_needed()
        f.wait(3.0)

        f.say("Dann schaltest du die Anmeldung ein")
        f.click("[data-hs=group-iserv-enabled]", after=1.8)
        f.click("[data-hs=group-iserv-save]", after=2.0)

        f.say("Diese Adresse gibst du deinem Kollegium")
        _open_iserv_dialog(f)
        p.locator("[data-hs=group-url]").scroll_into_view_if_needed()
        f.wait(0.6)
        f.move("[data-hs=group-url]")
        f.wait(4.0)
        # Der Dialog schließt nicht mit Escape — über „Abbrechen“ verlassen.
        f.click(p.locator("button:visible", has_text="Abbrechen").last, after=0.8)

        f.say("Die Anleitung findest du unter ? → Hilfethemen")
        f.click("nav [data-tour=help] .dropdown-toggle", after=1.0)
        f.move(".dropdown-menu.show [data-hs=nav-hilfe-themen]")
        f.wait(3.5)
        f.finish()
    finally:
        admin_page.goto(SHARE + "/admin/gruppen")
        iserv_group_remove(admin_page)
        _groups_off(admin_page)


FILMS = {
    "lehrkraefte": lehrkraefte, "lehrkraefte-ki": lehrkraefte_ki,
    "lehrkraefte-ki-aufraeumen": lehrkraefte_ki_aufraeumen, "admin": admin,
    "admin-iserv": admin_iserv,
}


def main() -> int:
    wanted = [a for a in sys.argv[1:] if a in FILMS] or list(FILMS)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            args=["--no-sandbox", "--lang=de-DE",
                  f"--host-resolver-rules=MAP *.demo.example.org 127.0.0.1:{PORT}"]
        )
        demo = Demo(browser)
        setup(demo)
        for name in wanted:
            FILMS[name](demo, browser)
        browser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
