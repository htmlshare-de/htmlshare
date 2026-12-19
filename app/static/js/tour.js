// Geführter Rundgang durchs Dashboard — dünner Wrapper um driver.js.
//
// Die Schritte kommen aus services/tour.py (window.TOUR, serverseitig
// gerendert); hier steht nur das Verhalten: Ziele sichtbar machen
// (Schublade, Menüs, Beispielkachel), wieder aufräumen und den Stand per
// POST /api/v1/me/tour speichern. Ziele ausschließlich über data-tour="…".
(function () {
  'use strict';

  const CFG = window.TOUR || null;
  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  let dash = null;        // Alpine-Daten der dashboard()-Komponente
  let drv = null;         // aktive driver.js-Instanz
  let token = 0;          // Abbruch-Token: jede Wartezeit prüft, ob es noch gilt
  let steps = [];         // Schritte des laufenden Rundgangs
  let active = null;      // { key, undo } — aktuell wirksame Vorbereitung

  const $ = (sel) => document.querySelector(sel);
  const target = (name) => $(`[data-tour="${name}"]`);
  const nextFrame = () => new Promise((r) => requestAnimationFrame(() => r()));

  function esc(s) {
    const d = document.createElement('div');
    d.textContent = s == null ? '' : String(s);
    return d.innerHTML;
  }

  // Wartet auf ein Bootstrap-Event, höchstens `ms` (Animation kann fehlen,
  // z. B. bei reduced-motion oder wenn das Element schon offen ist).
  function once(el, evt, ms = 600) {
    return new Promise((resolve) => {
      const t = setTimeout(resolve, ms);
      el.addEventListener(evt, () => { clearTimeout(t); resolve(); }, { once: true });
    });
  }

  const visible = (el) => !!el && el.offsetParent !== null;

  // ------------------------------------------------------------------
  // Vorbereitungen: jede gibt eine Aufräum-Funktion zurück (oder null).
  // ------------------------------------------------------------------
  const PREPARE = {
    async openSidebar() {
      const aside = $('#hl-sidebar');
      if (!aside) return null;
      if (window.matchMedia('(max-width: 991.98px)').matches) {
        if (aside.classList.contains('show')) return null;
        const oc = bootstrap.Offcanvas.getOrCreateInstance(aside);
        const shown = once(aside, 'shown.bs.offcanvas');
        oc.show();
        await shown;
        return async () => {
          const hidden = once(aside, 'hidden.bs.offcanvas');
          oc.hide();
          await hidden;
        };
      }
      // Ab lg: eingeklappte Leiste nur optisch ausklappen, nicht speichern.
      if (!dash.sidebarCollapsed) return null;
      dash.sidebarCollapsed = false;
      await nextFrame();
      return () => { dash.sidebarCollapsed = true; };
    },

    async openUploadMenu() {
      const toggle = $('[data-tour="upload"] [data-bs-toggle="dropdown"]');
      if (!toggle) return null;
      const dd = bootstrap.Dropdown.getOrCreateInstance(toggle);
      dd.show();
      await nextFrame();
      return () => dd.hide();
    },

    async showDemoTile() {
      dash.tour.demo = true;
      await nextFrame();
      return () => { dash.tour.demo = false; dash.tour.menu = false; };
    },

    async openDemoMenu() {
      dash.tour.demo = true;
      dash.tour.menu = true;
      await nextFrame();
      return () => { dash.tour.menu = false; dash.tour.demo = false; };
    },

    async showDemoBulk() {
      dash.tour.demo = true;
      dash.tour.bulk = true;
      await nextFrame();
      return () => { dash.tour.bulk = false; dash.tour.demo = false; };
    },

    async openNav() {
      // Unter md liegt die Navigation in einem Collapse hinter dem Burger.
      const nav = $('#nav');
      const toggler = $('.navbar-toggler');
      if (!nav || !visible(toggler) || nav.classList.contains('show')) return null;
      const c = bootstrap.Collapse.getOrCreateInstance(nav, { toggle: false });
      const shown = once(nav, 'shown.bs.collapse');
      c.show();
      await shown;
      return () => c.hide();
    },

    async showPostkorbDrop() {
      // Hervorhebung wie beim echten Ziehen (homelab.css), damit man das Ziel erkennt.
      const undoNav = await PREPARE.openNav();
      document.body.classList.add('hs-dragging-items');
      return () => {
        document.body.classList.remove('hs-dragging-items');
        if (undoNav) undoNav();
      };
    },
  };

  async function undoActive() {
    if (!active) return;
    const { undo } = active;
    active = null;
    if (undo) await undo();
  }

  // Vorbereitung für Schritt `step` herstellen; gleiche Vorbereitung bleibt stehen.
  async function prepareFor(step) {
    const key = step.prepare || null;
    if (active && active.key === key) return;
    await undoActive();
    if (!key || !PREPARE[key]) return;
    const undo = await PREPARE[key]();
    active = { key, undo };
  }

  // ------------------------------------------------------------------
  // Ablauf
  // ------------------------------------------------------------------
  function pickSteps(mode) {
    const all = CFG.steps || [];
    if (mode !== 'new' || CFG.seen == null) return all;
    const fresh = all.filter((s) => !s.frame && s.since > CFG.seen);
    if (fresh.length === 0) {
      return [{
        id: 'nothing-new', target: null, frame: true,
        title: 'Nichts Neues',
        text: 'Seit deinem letzten Rundgang ist nichts dazugekommen.',
      }];
    }
    const [first, ...rest] = all.filter((s) => s.frame);
    return [first, ...fresh, ...rest].filter(Boolean);
  }

  function toDriverStep(s) {
    const step = { popover: { title: esc(s.title), description: esc(s.text) } };
    // Ohne Ziel: zentrierte Sprechblase. Fehlt ein Ziel (z. B. Umbau am
    // Dashboard), zeigt driver.js die Sprechblase ebenfalls zentriert.
    if (s.target) step.element = () => target(s.target) || undefined;
    return step;
  }

  async function go(index) {
    const my = ++token;
    if (index < 0) return;
    if (index >= steps.length) { drv && drv.destroy(); return; }
    await prepareFor(steps[index]);
    if (my !== token || !drv) return;   // inzwischen übersprungen/neu gestartet
    drv.moveTo(index);
  }

  function persist() {
    const fd = new FormData();
    fd.append('version', String(CFG.current));
    HS.fetch('/api/v1/me/tour', { method: 'POST', body: fd }).catch(() => {});
    CFG.seen = Math.max(CFG.seen || 0, CFG.current);
    // Der Rundgang zu Neuem ist erledigt: Knopf auf „Was ist neu?“ und Marke im Menü.
    document.querySelectorAll('[data-tour-start="new"]').forEach((a) => {
      a.classList.add('disabled');
      a.setAttribute('aria-disabled', 'true');
      a.title = 'Du bist auf dem aktuellen Stand';
    });
    document.querySelectorAll('[data-hs="nav-neu-badge"]').forEach((b) => b.remove());
  }

  async function start(mode) {
    if (!CFG || !window.driver || !dash) return;
    if (drv) drv.destroy();
    steps = pickSteps(mode);
    if (steps.length === 0) return;
    const my = ++token;

    drv = window.driver.js.driver({
      steps: steps.map(toDriverStep),
      animate: !reducedMotion,
      smoothScroll: !reducedMotion,
      allowClose: true,
      overlayClickBehavior: 'close',
      disableActiveInteraction: true,
      showProgress: true,
      progressText: '{{current}} / {{total}}',
      nextBtnText: 'Weiter',
      prevBtnText: 'Zurück',
      doneBtnText: 'Fertig',
      popoverClass: 'hl-tour',
      stagePadding: 6,
      onNextClick: () => go(drv.getActiveIndex() + 1),
      onPrevClick: () => go(drv.getActiveIndex() - 1),
      onDestroyed: () => {
        token++;
        drv = null;
        undoActive();
        persist();   // beendet und übersprungen zählen gleich
      },
    });

    await prepareFor(steps[0]);
    if (my !== token || !drv) return;
    drv.drive(0);
  }

  // ------------------------------------------------------------------
  // Einstiege
  // ------------------------------------------------------------------
  // Hilfe-Menü: auf dem Dashboard ohne Reload starten.
  document.addEventListener('click', (e) => {
    const a = e.target.closest('[data-tour-start]');
    if (!a || !dash || a.classList.contains('disabled')) return;
    e.preventDefault();
    const dd = a.closest('.dropdown');
    const toggle = dd && dd.querySelector('[data-bs-toggle="dropdown"]');
    if (toggle) bootstrap.Dropdown.getOrCreateInstance(toggle).hide();
    start(a.dataset.tourStart);
  });

  // Aufruf aus dashboard.html, sobald die Kacheln geladen sind.
  function boot(component) {
    dash = component;
    if (!CFG) return;
    const params = new URLSearchParams(location.search);
    const asked = params.get('tour');
    if (asked) {
      params.delete('tour');
      const qs = params.toString();
      history.replaceState(null, '', location.pathname + (qs ? `?${qs}` : '') + location.hash);
    }
    const mode = asked === 'full' || asked === 'new' ? asked : CFG.autostart;
    if (mode) startWhenFree(mode);
  }

  // Ein offener Dialog (z. B. „Video umwandeln“ direkt nach dem Ablegen
  // einer Datei) geht vor: Der Rundgang wartet, bis er zu ist.
  function dialogOpen() {
    return [...document.querySelectorAll('.modal, .modal-backdrop')].some(
      (el) => el.getClientRects().length > 0 && getComputedStyle(el).display !== 'none');
  }

  function startWhenFree(mode) {
    if (!dialogOpen()) {
      start(mode);
      return;
    }
    const iv = setInterval(() => {
      if (dialogOpen()) return;
      clearInterval(iv);
      start(mode);
    }, 1000);
  }

  window.HSTour = { boot, start };
})();
