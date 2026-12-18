"""Durchgang im Browser: bedient die Oberfläche im Demo-Stack wie ein Mensch.

Läuft wie ``scripts/doku-screenshots/aufnahmen.py`` im Playwright-Container und
nutzt dessen Hilfen (Demo-Konten, Anmeldung, Demo-Gruppen). Jeder Schritt meldet
PASS oder FAIL und legt Bilder unter ``/out/durchgang/`` ab. Der letzte Schritt
meldet sich mit Zwei-Faktor an: Das können die pytest-Tests nicht, und genau dort
saß der Fehler aus 0.19.0 (Endlosschleife an ``/admin/bestaetigen``).

Aufruf und Hinweise: ``README.md`` in diesem Ordner. Nie gegen eine echte Instanz.
"""
import base64
import hashlib
import hmac
import os
import struct
import sys
import time
import traceback

from playwright.sync_api import sync_playwright

import aufnahmen as a
from aufnahmen import ACCOUNTS, PAGES, PORT, SHARE, Demo, api

OUT = os.path.join(a.OUT, "durchgang")
os.makedirs(OUT, exist_ok=True)
RESULTS: list[tuple[str, str, str]] = []
TITLE = "Durchgang Testseite"


def shot(page, name):
    page.wait_for_timeout(400)
    page.screenshot(path=os.path.join(OUT, name + ".png"))


def check(cond, what):
    if not cond:
        raise AssertionError(what)


def step(name):
    def deco(fn):
        def run(d):
            try:
                note = fn(d) or ""
                RESULTS.append(("PASS", name, note))
            except Exception as exc:  # noqa: BLE001
                RESULTS.append(("FAIL", name, f"{type(exc).__name__}: {str(exc)[:300]}"))
                traceback.print_exc(limit=2)
                for local, page in d._pages.items():
                    try:
                        page.screenshot(path=os.path.join(OUT, f"FEHLER-{fn.__name__}-{local}.png"))
                    except Exception:  # noqa: BLE001
                        pass
        run.__name__ = fn.__name__
        return run
    return deco


def totp(secret: str, at: float | None = None) -> str:
    key = base64.b32decode(secret.replace(" ", "").upper() + "=" * (-len(secret.replace(" ", "")) % 8))
    counter = int((at or time.time()) // 30)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    pos = digest[-1] & 0x0F
    return f"{(struct.unpack('>I', digest[pos:pos + 4])[0] & 0x7FFFFFFF) % 1000000:06d}"


def next_window():
    """Auf das nächste 30-Sekunden-Fenster warten (ein Code gilt nur einmal)."""
    time.sleep(30 - (time.time() % 30) + 1)


def accept_dialogs(page, log):
    def handler(dialog):
        log.append((dialog.type, dialog.message))
        dialog.accept()
    page.on("dialog", handler)
    return handler


def group_row(page, name):
    return page.locator("main table tbody tr", has=page.locator(f"strong:text-is('{name}')")).first


# ---------------------------------------------------------------------------- Schritte


@step("System: Karte Zugriffsgrenzen mit Budget, Mail-Grenze, Meldegrenze")
def system_card(d):
    p = d.user("admin")
    p.goto(SHARE + "/admin/system")
    p.wait_for_selector("[data-hs=limits-card]", timeout=20000)
    p.wait_for_timeout(1200)
    for key in ("budget_writes", "budget_uploads", "budget_transfers", "budget_group_factor",
                "mail_max_per_day", "mail_max_per_day_group", "limit_report_ip"):
        loc = p.locator(f"[data-hs='limit-{key}']")
        check(loc.count() == 1 and loc.first.is_visible(), f"Feld {key} fehlt")
    check(p.input_value("[data-hs='limit-budget_writes']") == "1500", "budget_writes nicht 1500")
    check(p.is_checked("[data-hs='limit-budgets_observe_only']"), "Beobachten nicht an")
    check(p.locator("[data-hs=mails-today]").inner_text().strip().isdigit(), "Mails heute keine Zahl")
    p.locator("[data-hs='limit-budget_writes']").scroll_into_view_if_needed()
    shot(p, "system-budget")
    # Ändern, speichern, neu laden, zurückstellen.
    p.fill("[data-hs='limit-budget_writes']", "2000")
    p.click("[data-hs=limits-save]")
    p.wait_for_timeout(1500)
    p.reload()
    p.wait_for_selector("[data-hs=limits-card]")
    p.wait_for_timeout(1200)
    check(p.input_value("[data-hs='limit-budget_writes']") == "2000", "Speichern hat nicht gehalten")
    p.fill("[data-hs='limit-budget_writes']", "1500")
    p.click("[data-hs=limits-save]")
    p.wait_for_timeout(1500)
    p.reload()
    p.wait_for_selector("[data-hs=limits-card]")
    p.wait_for_timeout(1200)
    check(p.input_value("[data-hs='limit-budget_writes']") == "1500", "Zurückstellen fehlgeschlagen")
    return "7 Felder, speichern und neu laden geht"


@step("Gruppen: Speichergrenze in den Regeln, Balken in der Liste")
def group_storage(d):
    p = d.user("admin")
    p.goto(SHARE + "/admin/gruppen")
    d.groups = a._groups_on(p)
    p.goto(SHARE + "/admin/gruppen")
    p.wait_for_selector("[data-hs=group-rules]", timeout=20000)
    row = group_row(p, a.GRUPPE_KOLLEGIUM)
    row.locator("[data-hs=group-rules]").click()
    p.wait_for_selector("[data-hs=rule-max-storage]", state="visible")
    used = p.locator("[data-hs=rule-storage-used]").inner_text()
    p.fill("[data-hs=rule-max-storage]", "200")
    shot(p, "gruppen-regeln-speicher")
    p.click("[data-hs=group-rules-save]")
    p.wait_for_timeout(1500)
    row = group_row(p, a.GRUPPE_KOLLEGIUM)
    bar = row.locator("[data-hs=group-storage]")
    check(bar.is_visible(), "Balken fehlt")
    text = bar.inner_text()
    check("von 200 MB" in text and "%" in text, f"Balkentext: {text!r}")
    shot(p, "gruppen-liste-speicher")
    return f"belegt laut Dialog: {used}; Liste: {text.strip()}"


@step("Notschalter: Standardgruppe braucht Haken; Nur lesen; Band; Aufheben")
def group_lock(d):
    p = d.user("admin")
    dialogs: list = []
    handler = accept_dialogs(p, dialogs)
    try:
        p.goto(SHARE + "/admin/gruppen")
        p.wait_for_selector("[data-hs=group-lock]", timeout=20000)
        row = group_row(p, a.GRUPPE_KOLLEGIUM)
        row.locator("[data-hs=group-lock]").click()
        p.wait_for_selector("[data-hs=group-lock-modal] .modal-content", state="visible")
        check(p.locator("[data-hs=group-lock-default]").is_visible(), "Haken für Standardgruppe fehlt")
        check(p.locator("[data-hs=group-lock-save]").is_disabled(), "Sperren ohne Haken möglich")
        p.check("[data-hs=group-lock-confirm-default]")
        p.fill("[data-hs=group-lock-note]", "Durchgang im Browser")
        shot(p, "notschalter-dialog")
        p.click("[data-hs=group-lock-save]")
        p.wait_for_timeout(1500)
        check(any(t == "confirm" for t, _ in dialogs), "keine Rückfrage")
        row = group_row(p, a.GRUPPE_KOLLEGIUM)
        badge = row.locator("[data-hs=group-lock-badge]")
        check(badge.is_visible() and "Nur lesen" in badge.inner_text(), "Etikett fehlt")
        shot(p, "notschalter-gesperrt")

        # Lehrkraft der Gruppe: Band, Ändern scheitert, Mehrfachaktion meldet sich.
        l1 = d.user("lehrkraft1")
        l1_dialogs: list = []
        l1_handler = accept_dialogs(l1, l1_dialogs)
        try:
            a.dashboard(l1)
            check(l1.locator("[data-hs=group-locked-banner]").is_visible(), "Band fehlt")
            shot(l1, "notschalter-band")
            res = l1.evaluate(a.API_JS, {"method": "POST", "path": "/api/v1/folders",
                                         "json": {"name": "darf nicht"}, "form": None,
                                         "files": None, "binary": False})
            check(res["status"] == 423, f"Ordner anlegen: {res['status']}")
            pid = d.ids["test_page"]
            l1.evaluate(
                """async (pid) => {
                  for (const el of document.querySelectorAll('[x-data]')) {
                    const data = window.Alpine.$data(el);
                    if (data && typeof data.bulkMove === 'function') {
                      data.selected = [pid];
                      await data.bulkMove('__root__');
                      return true;
                    }
                  }
                  throw new Error('Dashboard-Daten nicht gefunden');
                }""", pid)
            l1.wait_for_timeout(800)
            alerts = [m for t, m in l1_dialogs if t == "alert"]
            check(alerts and "1 von 1 Seiten wurden nicht verschoben" in alerts[-1],
                  f"Meldung der Mehrfachaktion: {l1_dialogs!r}")
            bulk_text = alerts[-1]
        finally:
            l1.remove_listener("dialog", l1_handler)

        # Aufheben über den Dialog.
        row = group_row(p, a.GRUPPE_KOLLEGIUM)
        row.locator("[data-hs=group-lock]").click()
        p.wait_for_selector("[data-hs=group-lock-current]", state="visible")
        p.click("[data-hs=group-unlock]")
        p.wait_for_timeout(1500)
        row = group_row(p, a.GRUPPE_KOLLEGIUM)
        check(not row.locator("[data-hs=group-lock-badge]").is_visible(), "Etikett noch da")
        a.dashboard(l1)
        check(not l1.locator("[data-hs=group-locked-banner]").is_visible(), "Band noch da")
        return "Mehrfachaktion meldet: " + bulk_text[:110]
    finally:
        p.remove_listener("dialog", handler)
        state = api(p, "GET", "/api/v1/admin/groups")
        for g in state["groups"]:
            if g.get("lock_mode"):
                api(p, "DELETE", f"/api/v1/admin/groups/{g['id']}/lock")


@step("Notschalter: Offline zeigt die Hinweisseite, danach wieder die Seite")
def group_offline(d):
    p = d.user("admin")
    gid = d.groups[a.GRUPPE_KOLLEGIUM]["id"]
    url = f"{PAGES}/p/{d.ids['test_slug']}"
    anon = d.anonymous()
    check(anon.goto(url).status == 200, "Seite vorher nicht erreichbar")
    api(p, "POST", f"/api/v1/admin/groups/{gid}/lock",
        json={"mode": "offline", "note": "Durchgang", "confirm_default": True})
    try:
        r = anon.goto(url)
        check(r.status == 503, f"Status {r.status}")
        check(anon.locator("[data-hs=group-locked]").is_visible(), "Hinweisseite fehlt")
        shot(anon, "notschalter-offline")
    finally:
        api(p, "DELETE", f"/api/v1/admin/groups/{gid}/lock")
    check(anon.goto(url).status == 200, "Seite danach nicht erreichbar")
    return "503 mit Hinweisseite, danach 200"


@step("Melden: Link auf der Anmeldeseite, Formular vorbefüllt, Dankesseite")
def report_form(d):
    anon = d.anonymous()
    anon.goto(SHARE + "/anmelden")
    check(anon.locator("[data-hs=report-link]").is_visible(), "Link auf der Anmeldeseite fehlt")
    anon.goto(f"{SHARE}/melden?seite={d.ids['test_slug']}&art=p")
    anon.wait_for_selector("[data-hs=report-form]")
    value = anon.input_value("[data-hs=report-address]")
    check(value.endswith("/p/" + d.ids["test_slug"]), f"Adresse nicht vorbefüllt: {value!r}")
    anon.select_option("[data-hs=report-reason]", "phishing")
    anon.fill("[data-hs=report-text]", "Die Seite fragt nach einem Passwort.")
    anon.fill("[data-hs=report-contact]", "eltern@demo.example.org")
    shot(anon, "melden-formular")
    anon.click("[data-hs=report-submit]")
    anon.wait_for_selector("[data-hs=report-thanks]", timeout=10000)
    shot(anon, "melden-danke")
    return "vorbefüllt mit " + value


@step("Meldungen: Zähler im Menü, Karte, Sperren, Hinweisseite, Etikett, Übersicht, Aufheben")
def report_admin(d):
    p = d.user("admin")
    dialogs: list = []
    handler = accept_dialogs(p, dialogs)
    url = f"{PAGES}/p/{d.ids['test_slug']}"
    try:
        p.goto(SHARE + "/admin/meldungen")
        p.wait_for_selector("[data-hs=report-card]", timeout=20000)
        check(p.locator("[data-hs=nav-reports-badge]").count() == 1, "Zähler im Menü fehlt")
        card = p.locator("[data-hs=report-card]", has_text=TITLE).first
        check(card.is_visible(), "Karte der Testseite fehlt")
        check("Die Seite fragt nach einem Passwort." in card.inner_text(), "Text der Meldung fehlt")
        check("eltern@demo.example.org" in card.inner_text(), "Kontakt fehlt")
        shot(p, "meldungen-offen")
        card.locator("[data-hs=report-block]").click()
        p.wait_for_selector("[data-hs=report-block-reason]", state="visible")
        p.fill("[data-hs=report-block-reason]", "Verdacht auf Phishing, bitte melde dich.")
        p.fill("[data-hs=report-block-note]", "Durchgang im Browser")
        shot(p, "meldungen-sperren")
        p.click("[data-hs=report-block-save]")
        p.wait_for_timeout(1500)
        check(p.locator("[data-hs=report-card]", has_text=TITLE).count() == 0, "Karte noch offen")

        anon = d.anonymous()
        r = anon.goto(url)
        check(r.status == 403 and anon.locator("[data-hs=share-blocked]").is_visible(),
              f"gesperrte Seite: Status {r.status}")
        shot(anon, "freigabe-gesperrt")

        # Lehrkraft: Etikett und Grund in der Freigaben-Verwaltung.
        l1 = d.user("lehrkraft1")
        a.dashboard(l1)
        a._properties(l1, TITLE)
        badge = l1.locator("[data-hs=share-blocked-badge]:visible").first
        check(badge.is_visible(), "Etikett bei der Lehrkraft fehlt")
        reason = l1.locator("[data-hs=share-blocked-reason]:visible").first.inner_text()
        check("Verdacht auf Phishing" in reason, f"Grund fehlt: {reason!r}")
        shot(l1, "freigabe-etikett")
        l1.keyboard.press("Escape")

        # Freigaben-Übersicht: Etikett, Grund, ganz oben, Dialog nur zum Ansehen.
        l1.goto(SHARE + "/freigaben")
        rows = l1.locator("main table tbody tr")
        check(TITLE in rows.first.inner_text(), "gesperrte Freigabe steht nicht oben")
        row = rows.filter(has_text=TITLE).first
        check(row.locator("[data-hs=share-blocked-badge]").is_visible(), "Etikett in der Übersicht fehlt")
        check("Verdacht auf Phishing" in row.locator("[data-hs=share-blocked-reason]").inner_text(),
              "Grund in der Übersicht fehlt")
        check(row.locator("button").count() == 0, "„+1 Jahr“ an der gesperrten Zeile")
        shot(l1, "freigaben-gesperrt")
        row.click()
        l1.wait_for_selector("[data-hs=freigabe-blocked-note]", state="visible")
        check("Verdacht auf Phishing" in l1.locator("[data-hs=freigabe-blocked-note]").inner_text(),
              "Grund im Dialog fehlt")
        check(not l1.locator("[data-hs=freigabe-save]").is_visible(), "„Speichern“ sichtbar")
        check(l1.locator("#freig-name").is_disabled(), "Name änderbar")
        shot(l1, "freigaben-gesperrt-dialog")
        l1.locator("button", has_text="Schließen").click()
        # Schmal: Die Spalte „URL“ fällt weg, das Etikett muss umbrechen.
        l1.set_viewport_size({"width": 390, "height": 844})
        try:
            l1.reload()
            row = l1.locator("main table tbody tr").filter(has_text=TITLE).first
            check(row.locator("[data-hs=share-blocked-badge]").is_visible(), "Etikett schmal fehlt")
            shot(l1, "freigaben-gesperrt-schmal")
        finally:
            l1.set_viewport_size(a.VIEWPORT)

        # Aufheben im Reiter „Erledigt“.
        p.click("[data-hs=reports-tab-done]")
        p.wait_for_timeout(1200)
        card = p.locator("[data-hs=report-card]", has_text=TITLE).first
        check(card.locator("[data-hs=report-blocked]").is_visible(), "Etikett „gesperrt“ fehlt")
        shot(p, "meldungen-erledigt")
        card.locator("[data-hs=report-unblock]").click()
        p.wait_for_timeout(1500)
        check(anon.goto(url).status == 200, "nach dem Aufheben nicht erreichbar")
        l1.goto(SHARE + "/freigaben")
        check(l1.locator("[data-hs=share-blocked-badge]").count() == 0,
              "Etikett in der Übersicht nach dem Aufheben noch da")
        return "gesperrt 403, Etikett mit Grund (auch in der Übersicht), aufgehoben 200"
    finally:
        p.remove_listener("dialog", handler)
        try:
            api(p, "POST", f"/api/v1/admin/shares/page/{d.ids['test_share']}/unblock")
        except Exception:  # noqa: BLE001
            pass


@step("Melde-Link in der Passwort-Abfrage und in der Ordner-Ansicht")
def report_links(d):
    l1 = d.user("lehrkraft1")
    share = api(l1, "POST", f"/api/v1/pages/{d.ids['test_page']}/shares",
                json={"name": "mit Passwort", "is_public": True, "password": "geheim-1234"})
    fshare = api(l1, "POST", f"/api/v1/folders/{d.ids['erdkunde']}/shares",
                 json={"name": "Durchgang Ordner", "is_public": True})
    try:
        anon = d.anonymous()
        anon.goto(f"{PAGES}/p/{share['slug']}")
        link = anon.locator("[data-hs=report-link]")
        check(link.is_visible(), "Link in der Passwort-Abfrage fehlt")
        check(f"seite={share['slug']}" in link.get_attribute("href"), "Link ohne Kürzel")
        shot(anon, "melden-link-passwort")
        anon.goto(f"{PAGES}/f/{fshare['slug']}")
        link = anon.locator("[data-hs=report-link]")
        check(link.is_visible(), "Link in der Ordner-Ansicht fehlt")
        href = link.get_attribute("href")
        check("art=f" in href, f"Link: {href}")
        shot(anon, "melden-link-ordner")
        # Der Link führt auf das Formular der App-Adresse.
        anon.goto(href.replace("https://", "http://"))
        anon.wait_for_selector("[data-hs=report-form]")
        check(anon.input_value("[data-hs=report-address]").endswith("/f/" + fshare["slug"]),
              "Ordner-Adresse nicht vorbefüllt")
        return href
    finally:
        api(l1, "DELETE", f"/api/v1/page-shares/{share['id']}")
        api(l1, "DELETE", f"/api/v1/folder-shares/{fshare['id']}")


@step("Zwei-Faktor: keine Schleife, Bestätigung führt zum Ziel")
def two_factor(d):
    acc = ACCOUNTS["admin"]
    p = d.user("admin")
    p.goto(SHARE + "/admin/system")
    api(p, "PUT", "/api/v1/admin/settings", json={"superadmin_2fa_policy": "optional"})
    secret = None
    try:
        setup = api(p, "POST", "/api/v1/me/2fa/setup", json={"password": acc["password"]})
        secret = setup["secret"]
        next_window()
        api(p, "POST", "/api/v1/me/2fa/confirm", json={"code": totp(secret)})

        # Frische Sitzung, wie nach einer neuen Anmeldung.
        page = d.new_context().new_page()
        urls: list[str] = []
        page.on("framenavigated", lambda f: urls.append(f.url) if f == page.main_frame else None)
        page.goto(SHARE + "/anmelden")
        page.fill("#email", acc["email"])
        page.fill("#password", acc["password"])
        page.click("button[type=submit]")
        page.wait_for_url("**/dashboard*", timeout=20000)
        page.wait_for_timeout(6000)
        check("/dashboard" in page.url, f"vom Dashboard weggeleitet: {page.url}")
        shot(page, "2fa-dashboard")

        before = len(urls)
        page.goto(SHARE + "/admin/users")
        page.wait_for_selector("input[x-model='code'], #mfaCode, input[autocomplete='one-time-code']",
                               timeout=20000)
        page.wait_for_timeout(8000)
        hops = urls[before:]
        check(page.url.count("bestaetigen") == 1 and "weiter=%2Fadmin%2Fusers" in page.url,
              f"Adresse der Bestätigung: {page.url}")
        check(len(hops) <= 3, f"zu viele Seitenwechsel ({len(hops)}): {hops[-3:]}")
        shot(page, "2fa-bestaetigen")

        next_window()
        field = page.locator("input[x-model='code'], #mfaCode, input[autocomplete='one-time-code']").first
        field.fill(totp(secret))
        page.locator("main button[type=submit], main button.btn-primary").first.click()
        page.wait_for_url("**/admin/users*", timeout=20000)
        page.wait_for_selector("main table.table-hover tbody tr", timeout=20000)
        shot(page, "2fa-im-admin")
        note = f"{len(hops)} Seitenwechsel bis zur Bestätigung, danach /admin/users"

        # Aufräumen in der bestätigten Sitzung.
        next_window()
        page.evaluate(a.API_JS, {"method": "DELETE", "path": "/api/v1/me/2fa",
                                 "json": {"code": totp(secret)}, "form": None,
                                 "files": None, "binary": False})
        secret = None
        api(page, "PUT", "/api/v1/admin/settings", json={"superadmin_2fa_policy": "off"})
        page.context.close()
        return note
    finally:
        if secret is not None:
            print("AUFRÄUMEN NÖTIG: Zwei-Faktor des Demo-Admins ist noch an.")


STEPS = [system_card, group_storage, group_lock, group_offline, report_form, report_admin,
         report_links, two_factor]


def main() -> int:
    wanted = [x for x in sys.argv[1:] if not x.startswith("-")]
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            args=["--no-sandbox", "--lang=de-DE",
                  f"--host-resolver-rules=MAP *.demo.example.org 127.0.0.1:{PORT}"]
        )
        d = Demo(browser)
        d.groups = {}
        a.setup(d)
        l1 = d.user("lehrkraft1")
        page, _new = a.ensure_page(l1, TITLE, b"<h1>Durchgang</h1><p>Nur ein Test.</p>")
        shares = api(l1, "GET", f"/api/v1/pages/{page['id']}/shares")
        d.ids.update(test_page=page["id"], test_share=shares[0]["id"], test_slug=shares[0]["slug"])
        try:
            for fn in STEPS:
                if wanted and not any(fn.__name__.startswith(w) for w in wanted):
                    continue
                fn(d)
        finally:
            admin = d.user("admin")
            try:
                admin.goto(SHARE + "/admin/gruppen")
                if d.groups:
                    gid = d.groups[a.GRUPPE_KOLLEGIUM]["id"]
                    api(admin, "PUT", f"/api/v1/admin/groups/{gid}/rules", json={"max_storage_mb": None})
                a._groups_off(admin)
                api(l1, "DELETE", f"/api/v1/pages/{page['id']}")
            except Exception:  # noqa: BLE001
                traceback.print_exc(limit=2)
        browser.close()
    print()
    for status, name, note in RESULTS:
        print(f"{status}  {name}\n      {note}")
    failed = [r for r in RESULTS if r[0] == "FAIL"]
    print(f"\n{len(RESULTS) - len(failed)} von {len(RESULTS)} Schritten bestanden")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
