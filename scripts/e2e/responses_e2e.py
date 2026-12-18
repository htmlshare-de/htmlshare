"""Browser-Test für „Eingaben speichern“: Klicks mitschreiben und abspielen.

Prüft das eingefügte Skript ``app/static/js/htmlshare-data.js`` an echten
Seiten in einem echten Browser — das kann pytest nicht. Aufruf und
Voraussetzungen: README.md daneben.

Umgebung:
    E2E_JSON   Ausgabe von prep.py (``{"email": …, "password": …}``)
    E2E_SHARE  Adresse von share.X im Test-Stack (Standard http://localhost:8041)
    E2E_PAGES  Adresse von pages.X im Test-Stack (Standard http://127.0.0.1:8041)
    E2E_DIR    Ordner mit den Beispielseiten (Standard ./pages neben dieser Datei)
    E2E_BROWSER  chromium (Standard), webkit (Safari-Technik) oder firefox
"""
import json
import os
import pathlib
import sys
import time
import traceback

from playwright.sync_api import sync_playwright

CREDS = json.loads(os.environ["E2E_JSON"])
SHARE = os.environ.get("E2E_SHARE", "http://localhost:8041")
PAGES = os.environ.get("E2E_PAGES", "http://127.0.0.1:8041")
DIR = pathlib.Path(os.environ.get("E2E_DIR", pathlib.Path(__file__).parent / "pages"))
ENGINE = os.environ.get("E2E_BROWSER", "chromium")

PILL = "document.querySelector('[data-hs-ignore]').shadowRoot.querySelector('.pill').textContent"
MSG = "(document.querySelector('[data-hs-ignore]').shadowRoot.querySelector('.msg') || {}).textContent || ''"


def html(name: str) -> str:
    return (DIR / name).read_text(encoding="utf-8")


class Stack:
    """Lehrkraft-Sitzung: legt Seiten an und liest gespeicherte Stände."""

    def __init__(self, browser):
        self.browser = browser
        self.ctx = browser.new_context(locale="de-DE")
        self.page = self.ctx.new_page()
        self.page.goto(SHARE + "/")
        self.page.fill("#email", CREDS["email"])
        self.page.fill("#password", CREDS["password"])
        self.page.click("button[type=submit]")
        self.page.wait_for_url("**/dashboard")

    def create(self, title: str, source: str, mode: str = "resume") -> dict:
        return self.page.evaluate(
            """async ({title, source, mode}) => {
                const fd = new FormData();
                fd.append('file', new File([source], 'index.html', {type: 'text/html'}));
                fd.append('title', title);
                fd.append('is_public', 'true');
                let r = await HS.fetch('/api/v1/pages', {method: 'POST', body: fd});
                if (!r.ok) throw new Error('Seite anlegen: ' + r.status + ' ' + await r.text());
                const page = (await r.json()).data;
                const share = (await (await HS.fetch(`/api/v1/pages/${page.id}/shares`)).json()).data[0];
                r = await HS.fetch(`/api/v1/page-shares/${share.id}`, {method: 'PUT', json: {responses_mode: mode}});
                if (!r.ok) throw new Error('Stufe setzen: ' + r.status + ' ' + await r.text());
                return {page_id: page.id, share_id: share.id, slug: share.slug};
            }""",
            {"title": "E2E " + title, "source": source, "mode": mode},
        )

    def new_version(self, page_id: int, source: str) -> None:
        self.page.evaluate(
            """async ({pageId, source}) => {
                const fd = new FormData();
                fd.append('file', new File([source], 'index.html', {type: 'text/html'}));
                const r = await HS.fetch(`/api/v1/pages/${pageId}/upload`, {method: 'POST', body: fd});
                if (!r.ok) throw new Error('Neue Version: ' + r.status + ' ' + await r.text());
            }""",
            {"pageId": page_id, "source": source},
        )

    def view_url(self, share_id: int) -> str:
        url = self.page.evaluate(
            """async (shareId) => {
                const rows = (await (await HS.fetch(`/api/v1/page-shares/${shareId}/responses`)).json()).data;
                const r = await HS.fetch(`/api/v1/page-shares/${shareId}/responses/${rows[0].id}/view`, {method: 'POST'});
                return (await r.json()).data.url;
            }""",
            share_id,
        )
        # Der Link nennt https://<pages_host>; im Test-Stack läuft pages.X ohne TLS.
        return PAGES + url[url.index("/rv/"):]

    def export_csv(self, share_id: int) -> str:
        return self.page.evaluate(
            "async (id) => await (await HS.fetch(`/api/v1/page-shares/${id}/responses/export`)).text()",
            share_id,
        )


def pupil(browser, **kwargs):
    ctx = browser.new_context(locale="de-DE", **kwargs)
    page = ctx.new_page()
    page.loads = 0

    def count(_):
        page.loads += 1

    page.on("load", count)
    return ctx, page


def opened(page, url: str) -> None:
    page.goto(url)
    settled(page)


def settled(page) -> None:
    """Stand geladen und abgespielt: das Skript meldet es an seiner Marke."""
    page.wait_for_selector("[data-hs-ready]", state="attached", timeout=30000)


def saved(page, share_id: int) -> None:
    page.wait_for_function(
        "(id) => HTMLShare.code !== null && localStorage.getItem('hs:pending:' + id) === null",
        arg=share_id,
        timeout=15000,
    )


def server_state(page, slug: str) -> dict:
    return page.evaluate(
        """async (slug) => (await (await fetch(`/p/${slug}/_hs/state`,
               {headers: {'X-HS-Code': HTMLShare.code}})).json()).data.state""",
        slug,
    )


# ---------------------------------------------------------------------------
# Fälle
# ---------------------------------------------------------------------------

BERTA_LOOK = """() => ({
    punkte: document.getElementById('punkte').textContent,
    fertig: document.getElementById('fertig').textContent,
    richtig: document.querySelectorAll('button.richtig').length,
    falsch: document.querySelectorAll('button.falsch').length,
    gesperrt: document.querySelectorAll('button.w:disabled').length,
    blase: document.getElementById('blase').textContent,
    texte: [...document.querySelectorAll('textarea')].map(t => t.value),
    urkunde: document.getElementById('urkundeText').textContent,
})"""


def case_berta(stack, browser):
    """Knöpfe, Mehrfachauswahl mit „prüfen“, namenlose Textfelder, Urkunde."""
    made = stack.create("Berta", html("berta.html"))
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    page.click("#kuh")
    cards = page.locator(".karte")
    for nr in range(cards.count()):
        card = cards.nth(nr)
        if card.locator("button.pruefen").count():
            card.locator("button.w").nth(0).click()
            card.locator("button.w").nth(2).click()
            card.locator("button.pruefen").click()
        else:
            # abwechselnd die erste und die letzte Antwort — richtig und falsch gemischt
            options = card.locator("button.w")
            options.nth(0 if nr % 2 == 0 else options.count() - 1).click()
    areas = page.locator("textarea")
    assert areas.count() == 2, "Die Seite hat zwei Textfelder ohne Namen"
    areas.nth(0).fill("Lieber Rudi, willkommen!")
    areas.nth(1).fill("Ich vermute, dass Schweine klug sind.")
    saved(page, made["share_id"])
    before = page.evaluate(BERTA_LOOK)
    assert before["fertig"] == "5" and int(before["punkte"]) > 0, before
    assert "Geschafft" in before["urkunde"], before

    state = server_state(page, made["slug"])
    assert len(state["clicks"][""]["seq"]) > 20, state["clicks"]
    assert state["fields"][""]["~textarea:0"] == "Lieber Rudi, willkommen!", state["fields"]

    start = time.time()
    page.reload()
    settled(page)
    after = page.evaluate(BERTA_LOOK)
    assert after == before, f"nach dem Neuladen anders:\n{before}\n{after}"
    assert time.time() - start < 5, "Abspielen dauert zu lange"
    # Firefox meldet beim Verlassen noch ein „change“ — dann wird einmal nachgesendet.
    page.wait_for_function(PILL + " === 'Gespeichert'", timeout=8000)
    ctx.close()


SHUFFLE_LOOK = """() => ({
    score: document.getElementById('score').textContent,
    done: document.getElementById('done').textContent,
    fragen: [...document.querySelectorAll('.karte')].map(k => k.querySelector('h2').textContent + ':' +
        [...k.querySelectorAll('button')].map(b => b.textContent + (b.dataset.wahl ? '=' + b.dataset.wahl : '')).join(',')),
})"""


def case_shuffle(stack, browser):
    """Gemischte Antworten und Reihenfolge, zweites Gerät, „Von vorn beginnen“."""
    made = stack.create("Gemischt", html("shuffle.html"))
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    fresh = page.evaluate(SHUFFLE_LOOK)
    cards = page.locator(".karte")
    for nr in range(cards.count()):
        # immer die „4“, wo es sie gibt — sonst die erste Antwort
        exact = [b for b in cards.nth(nr).locator("button").all() if b.text_content() == "4"]
        (exact[0] if exact else cards.nth(nr).locator("button").first).click()
    saved(page, made["share_id"])
    before = page.evaluate(SHUFFLE_LOOK)
    assert before["done"] == "6", before

    page.reload()
    settled(page)
    assert page.evaluate(SHUFFLE_LOOK) == before, "gleiches Gerät: Stand weicht ab"
    code = page.evaluate("HTMLShare.code")

    # Zweites Gerät über den persönlichen Link: lädt einmal von selbst neu.
    ctx2, other = pupil(browser)
    other.goto(f"{PAGES}/p/{made['slug']}#hs={code.lower()}")
    other.wait_for_function("document.getElementById('done') && document.getElementById('done').textContent === '6'",
                            timeout=20000)
    settled(other)
    assert other.evaluate(SHUFFLE_LOOK) == before, "zweites Gerät: Stand weicht ab"
    assert other.loads == 2, f"erwartet genau ein Neuladen, gezählt {other.loads} Ladevorgänge"
    assert "#hs=" not in other.url
    ctx2.close()

    # „Von vorn beginnen“: Stand leer, Code bleibt, neu gewürfelt.
    page.once("dialog", lambda d: d.accept())
    page.evaluate("document.querySelector('[data-hs-ignore]').shadowRoot.querySelector('.pill').click()")
    with page.expect_navigation():
        page.evaluate("document.querySelector('[data-hs-ignore]').shadowRoot.querySelector('button.link').click()")
    settled(page)
    again = page.evaluate(SHUFFLE_LOOK)
    assert again["done"] == "0" and again["score"] == "0", again
    assert page.evaluate("HTMLShare.code") == code
    assert again["fragen"] != fresh["fragen"], "nach „Von vorn beginnen“ wurde nicht neu gewürfelt"
    state = server_state(page, made["slug"])
    assert not state["clicks"] and not state["fields"], state
    ctx.close()


def case_delay(stack, browser):
    """Pause vor der nächsten Frage: Abspielen spult vor."""
    made = stack.create("Pause", html("delay.html"))
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    for answer in ("Paris", "Rom", "Rom", "Warschau", "Lissabon"):
        page.locator("#app button:not([disabled])", has_text=answer).click()
        page.wait_for_selector(".rueckmeldung", state="detached")
    page.wait_for_selector("#ende")
    saved(page, made["share_id"])
    assert page.locator("#score").text_content() == "4"

    start = time.time()
    page.reload()
    page.wait_for_selector("#ende", timeout=20000)
    took = time.time() - start
    settled(page)
    assert page.locator("#score").text_content() == "4"
    assert took < 3, f"Abspielen hat {took:.1f} s gebraucht — Vorspulen greift nicht"
    ctx.close()


def case_restart(stack, browser):
    """„Neu starten“ lädt die Seite neu: keine Schleife, danach zählt nur das Neue."""
    made = stack.create("Neustart", html("restart.html"))
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    for _ in range(3):
        page.click("#plus")
    saved(page, made["share_id"])
    with page.expect_navigation():
        page.click("#neu")
    settled(page)
    assert page.locator("#n").text_content() == "0", "nach „Neu starten“ muss die Seite leer sein"
    page.click("#plus")
    saved(page, made["share_id"])

    page.loads = 0
    page.reload()
    settled(page)
    page.wait_for_timeout(1500)
    assert page.locator("#n").text_content() == "1"
    assert page.loads == 1, f"Seite hat {page.loads}-mal geladen — Schleife?"
    assert len(server_state(page, made["slug"])["clicks"][""]["seq"]) == 1

    # Auch wenn der Neustart-Klick doch einmal in der Folge steht (Browser, die
    # beforeunload spät melden): abspielen, kürzen, nicht kreiseln.
    code = page.evaluate("HTMLShare.code")
    page.evaluate(
        """async (slug) => {
            const s = (await (await fetch(`/p/${slug}/_hs/state`, {headers: {'X-HS-Code': HTMLShare.code}})).json()).data.state;
            s.clicks[''] = {v: 1, locs: [{id: 'plus', x: 'Eins mehr'}, {id: 'neu', x: 'Neu starten'}], seq: [0, 0, 1, 0, 0], dlg: []};
            await fetch(`/p/${slug}/_hs/state`, {method: 'PUT', headers: {'X-HS-Code': HTMLShare.code, 'Content-Type': 'application/json'},
                         body: JSON.stringify({state: s})});
        }""",
        made["slug"],
    )
    page.loads = 0
    page.reload()
    page.wait_for_function("document.getElementById('n') && document.getElementById('n').textContent === '2'",
                           timeout=20000)
    settled(page)
    page.wait_for_timeout(1500)
    assert page.loads == 2, f"erwartet genau ein zusätzliches Neuladen, gezählt {page.loads}"
    saved(page, made["share_id"])
    assert len(server_state(page, made["slug"])["clicks"][""]["seq"]) == 2
    assert page.evaluate("HTMLShare.code") == code
    ctx.close()


def case_dialogs(stack, browser):
    """Antworten auf prompt/confirm werden wieder eingesetzt, nichts bleibt hängen."""
    made = stack.create("Meldefenster", html("dialogs.html"))
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    answers = iter([("accept", "Rudi"), ("dismiss", None), ("accept", None)])

    def answer(dialog):
        how, text = next(answers)
        if how == "accept":
            dialog.accept(text) if text is not None else dialog.accept()
        else:
            dialog.dismiss()

    page.on("dialog", answer)
    page.click("#name")
    page.click("#sicher")
    page.click("#hinweis")
    page.remove_listener("dialog", answer)
    saved(page, made["share_id"])
    look = "() => ['tier', 'antwort', 'hinweise'].map(id => document.getElementById(id).textContent)"
    assert page.evaluate(look) == ["Rudi", "nein", "1"]

    seen = []
    page.on("dialog", lambda d: (seen.append(d.message), d.dismiss()))
    page.reload()
    settled(page)
    assert page.evaluate(look) == ["Rudi", "nein", "1"]
    assert not seen, f"beim Abspielen ging ein Meldefenster auf: {seen}"
    ctx.close()


def case_api(stack, browser):
    """Seite speichert selbst: keine Klickfolge daneben."""
    made = stack.create("Eigener Stand", html("api.html"))
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    for _ in range(3):
        page.click("#plus")
    saved(page, made["share_id"])
    state = server_state(page, made["slug"])
    assert state["app"] == {"punkte": 3}, state
    assert not state.get("clicks"), state
    page.reload()
    page.wait_for_function("document.getElementById('punkte').textContent === '3'")
    ctx.close()


def case_off(stack, browser):
    """Meta-Tag schaltet das Mitschreiben ab."""
    made = stack.create("Abgeschaltet", html("off.html"))
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    page.click("#plus")
    page.wait_for_timeout(2600)
    assert page.evaluate("HTMLShare.code") is None, "ohne Mitschreiben darf kein Code entstehen"
    assert page.evaluate(PILL) == "Diese Seite kann nicht speichern"
    ctx.close()


def case_changed(stack, browser):
    """Neue Seitenversion mit umbenanntem Knopf: Abbruch, der Anfang bleibt."""
    source = html("steps.html")
    made = stack.create("Geändert", source)
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    for text in ("Schritt A", "Schritt B", "Schritt C"):
        page.get_by_role("button", name=text).click()
    saved(page, made["share_id"])
    assert page.locator("#log").text_content() == "ABC"

    stack.new_version(made["page_id"], source.replace("<button>Schritt B</button>", "<button>Schritt X</button>"))
    page.reload()
    page.wait_for_function(MSG + " !== ''", timeout=20000)
    assert page.locator("#log").text_content() == "A"
    assert "nicht wiederhergestellt" in page.evaluate(MSG)
    saved(page, made["share_id"])
    assert len(server_state(page, made["slug"])["clicks"][""]["seq"]) == 1
    # danach ist die Seite wieder bedienbar
    page.get_by_role("button", name="Schritt C").click()
    assert page.locator("#log").text_content() == "AC"
    ctx.close()


def case_view(stack, browser):
    """Lehrkraft-Ansicht: Zustand sichtbar, Klicks ändern nichts; Export nennt die Klicks."""
    made = stack.create("Ansicht", html("shuffle.html"), mode="collect")
    ctx, page = pupil(browser)
    opened(page, f"{PAGES}/p/{made['slug']}")
    cards = page.locator(".karte")
    for nr in range(4):
        cards.nth(nr).locator("button").first.click()
    saved(page, made["share_id"])
    before = page.evaluate(SHUFFLE_LOOK)
    ctx.close()

    ctx, view = pupil(browser)
    view.goto(stack.view_url(made["share_id"]))
    view.wait_for_function("document.getElementById('done') && document.getElementById('done').textContent === '4'",
                           timeout=20000)
    assert view.evaluate(SHUFFLE_LOOK) == before, "Ansicht zeigt einen anderen Stand"
    assert view.evaluate("HTMLShare.readOnly") is True
    view.locator(".karte button:not([disabled])").first.click(force=True)
    view.wait_for_timeout(300)
    assert view.evaluate(SHUFFLE_LOOK) == before, "in der Ansicht ließ sich etwas ändern"
    bar = view.evaluate("document.querySelector('[data-hs-ignore]').shadowRoot.querySelector('.bar').textContent")
    assert bar.startswith("Ansicht für die Lehrkraft"), bar
    ctx.close()

    csv = stack.export_csv(made["share_id"])
    header, row = csv.lstrip("﻿").split("\r\n")[:2]
    assert "klicks" in header.split(";"), header
    assert row.split(";")[header.split(";").index("klicks")].count("›") == 3, row


CASES = [
    ("Berta trifft Rudi (Knöpfe, Felder ohne Namen)", case_berta),
    ("Gemischtes Quiz, zweites Gerät, von vorn beginnen", case_shuffle),
    ("Pause vor der nächsten Frage", case_delay),
    ("Neu-starten-Knopf", case_restart),
    ("Meldefenster", case_dialogs),
    ("Seite mit HTMLShare.save()", case_api),
    ("Meta-Tag „off“", case_off),
    ("Geänderte Seitenversion", case_changed),
    ("Lehrkraft-Ansicht und Export", case_view),
]


def main() -> int:
    only = sys.argv[1:]
    failed = 0
    with sync_playwright() as pw:
        launcher = getattr(pw, ENGINE)
        browser = launcher.launch(args=["--no-sandbox"]) if ENGINE == "chromium" else launcher.launch()
        print(f"Browser: {ENGINE} {browser.version}", flush=True)
        stack = Stack(browser)
        for name, case in CASES:
            if only and not any(word.lower() in name.lower() for word in only):
                continue
            started = time.time()
            try:
                case(stack, browser)
                print(f"OK    {name}  ({time.time() - started:.1f} s)", flush=True)
            except Exception:  # noqa: BLE001 — jeder Fehler zählt, die übrigen Fälle laufen weiter
                failed += 1
                print(f"FEHLER {name}", flush=True)
                traceback.print_exc()
        browser.close()
    print(f"\n{len(CASES) - failed} von {len(CASES)} Fällen bestanden" if not only else f"\nFehler: {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
