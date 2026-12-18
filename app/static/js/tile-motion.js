// Kachel-Bewegung (CSS in static/css/homelab.css,
// Abschnitt „Kachel-Bewegung“):
//   - Antippen: Leuchten breitet sich vom Finger aus (Kacheln mit .hl-tile).
//   - Aufsteigen: sichtbare Kacheln beim Laden nacheinander, die übrigen erst
//     beim Hinscrollen (IntersectionObserver).
//   - Suchen/Umsortieren: Kacheln gleiten an ihren neuen Platz (View
//     Transitions), sonst wird einfach umgeschaltet.
// Bei „Bewegung reduzieren“ (prefers-reduced-motion) ist alles aus.
//
// Dashboard (Alpine) ruft HSMotion.swap()/rise() selbst; server-gerenderte
// Seiten markieren ihre Kachel-Raster mit data-hl-rise.
(function () {
  const reduceQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
  const enabled = () => !reduceQuery.matches;
  const MAX_STAGGER = 8;   // ab der neunten Kachel nicht noch später starten

  let observer = null;
  const waiting = new Set();

  function shown(el) {
    return el.tagName !== 'TEMPLATE' && el.getClientRects().length > 0;
  }

  function start(el, i) {
    el.classList.remove('hl-wait');
    el.style.setProperty('--hl-i', Math.min(i, MAX_STAGGER));
    el.classList.add('hl-rise');
  }

  function observe(el) {
    if (!observer) {
      observer = new IntersectionObserver(entries => {
        let batch = 0;
        for (const entry of entries) {
          if (!entry.isIntersecting) continue;
          observer.unobserve(entry.target);
          waiting.delete(entry.target);
          start(entry.target, batch++);
        }
      }, { rootMargin: '0px 0px -8% 0px', threshold: 0.15 });
    }
    el.classList.add('hl-wait');
    waiting.add(el);
    observer.observe(el);
  }

  // Kacheln (die Kinder der Raster) aufsteigen lassen.
  function rise(...grids) {
    if (!enabled()) return;
    const items = [];
    for (const grid of grids) {
      if (grid) items.push(...Array.from(grid.children).filter(shown));
    }
    let i = 0;
    for (const el of items) {
      if (el.classList.contains('hl-wait') || el.classList.contains('hl-rise')) continue;
      if (el.getBoundingClientRect().top > window.innerHeight && 'IntersectionObserver' in window) {
        observe(el);
      } else {
        start(el, i++);
      }
    }
  }

  // Wartende Kacheln gleich zeigen (vor dem Umschalten der Liste).
  function settle(scope) {
    for (const el of Array.from(waiting)) {
      if (scope && !scope.contains(el)) continue;
      if (observer) observer.unobserve(el);
      waiting.delete(el);
      el.classList.remove('hl-wait');
    }
  }

  // Liste umschalten: update() ändert die Daten und wartet, bis das DOM
  // stimmt. Kinder des Rasters mit data-vt-key behalten dabei ihren Platz-
  // namen; Namen gibt es nur für den Übergang und nur für sichtbare Kacheln.
  async function swap(grid, update) {
    settle(grid);
    const hasTiles = grid && Array.from(grid.children).some(el => el.dataset && el.dataset.vtKey);
    if (!enabled() || !document.startViewTransition || !grid || !shown(grid) || document.hidden) {
      await update();
      return;
    }
    if (!hasTiles) {
      // Vorher leer: neue Kacheln steigen auf, statt einzublenden.
      await update();
      rise(grid);
      return;
    }
    const named = [];
    const name = (el, value) => { el.style.viewTransitionName = value; named.push(el); };
    const tagTiles = () => {
      const vh = window.innerHeight;
      for (const el of grid.querySelectorAll(':scope > [data-vt-key]')) {
        const r = el.getBoundingClientRect();
        if (r.width && r.bottom > 0 && r.top < vh) name(el, 'hl-' + el.dataset.vtKey);
      }
    };
    tagTiles();
    // Klebende Leiste und runder Knopf bleiben über den gleitenden Kacheln.
    const nav = document.querySelector('.navbar.sticky-top');
    if (nav) name(nav, 'hl-nav');
    const fab = document.querySelector('.hl-fab');
    if (fab && shown(fab)) name(fab, 'hl-fab');

    const root = document.documentElement;
    root.classList.add('hl-vt');
    const t = document.startViewTransition(async () => {
      await update();
      tagTiles();
    });
    t.finished.finally(() => {
      for (const el of named) el.style.viewTransitionName = '';
      root.classList.remove('hl-vt');
    }).catch(() => {});
    await t.updateCallbackDone;
  }

  // --- Antippen ---------------------------------------------------------
  function tapLayer(card) {
    let layer = card.querySelector(':scope > .hl-tap');
    if (!layer) {
      layer = document.createElement('span');
      layer.className = 'hl-tap';
      layer.setAttribute('aria-hidden', 'true');
      card.appendChild(layer);
    }
    return layer;
  }

  document.addEventListener('pointerdown', e => {
    if (!enabled() || e.button > 0) return;
    const card = e.target.closest('.hl-tile');
    if (!card || e.target.closest('.dropdown-menu')) return;
    const layer = tapLayer(card);
    const r = card.getBoundingClientRect();
    layer.style.setProperty('--hl-tap-x', (e.clientX - r.left).toFixed(0) + 'px');
    layer.style.setProperty('--hl-tap-y', (e.clientY - r.top).toFixed(0) + 'px');
    card.classList.remove('hl-tapped');
    void card.offsetWidth; // Animation neu starten
    card.classList.add('hl-tapped');
  });
  // Wird aus dem Antippen ein Scrollen, das Leuchten gleich wieder wegnehmen.
  document.addEventListener('pointercancel', e => {
    const card = e.target.closest && e.target.closest('.hl-tile');
    if (card) card.classList.remove('hl-tapped');
  });
  document.addEventListener('animationend', e => {
    if (e.animationName === 'hl-tap') {
      const card = e.target.closest('.hl-tile');
      if (card) card.classList.remove('hl-tapped');
    } else if (e.animationName === 'hl-rise') {
      // Klasse weg, sonst startet die Animation neu, wenn Alpine umsortiert.
      e.target.classList.remove('hl-rise');
      e.target.style.removeProperty('--hl-i');
    }
  });

  // Server-gerenderte Raster (z. B. Ordner-Index /f/).
  function boot() {
    rise(...document.querySelectorAll('[data-hl-rise]'));
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();

  window.HSMotion = { enabled, rise, swap, settle };
})();
