// Schüler-Sortierung für den Folder-Index (pages.X/f/{slug}).
// Default: Server liefert Name A-Z. Schüler kann per Drag&Drop oder Touch
// umsortieren; Reihenfolge liegt pro Folder in localStorage.
//
// Edge-Cases:
// - Page gelöscht/neu hinzu: alte IDs im Storage werden ignoriert,
//   neue DOM-Knoten ohne Match hängen ans Ende.
// - Folder-Slug-Rename: Storage-Key nutzt folder.id, nicht Slug.

(function () {
  const grid = document.getElementById('pageGrid');
  if (!grid || typeof Sortable === 'undefined') return;

  const folderId = grid.dataset.folderId;
  if (!folderId) return;

  const STORAGE_KEY = `htmlshare.folderSort.v1.${folderId}`;
  const resetBtn = document.getElementById('resetSortBtn');

  function loadOrder() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed.map(String) : null;
    } catch {
      return null;
    }
  }

  function saveOrder(ids) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(ids));
    } catch { /* QuotaExceeded o.ae. — leise */ }
  }

  function clearOrder() {
    try { localStorage.removeItem(STORAGE_KEY); } catch {}
  }

  function applyStoredOrder() {
    const stored = loadOrder();
    if (!stored) return false;
    // Alle aktuell vorhandenen Page-IDs sammeln (Server-Reihenfolge).
    const cards = Array.from(grid.children);
    const byId = new Map(cards.map(c => [String(c.dataset.pageId), c]));
    // 1) Reihenfolge aus Storage in vorhandener Reihenfolge anwenden,
    //    überspringen was es nicht mehr gibt.
    const ordered = [];
    const seen = new Set();
    for (const id of stored) {
      const node = byId.get(id);
      if (node) { ordered.push(node); seen.add(id); }
    }
    // 2) Neue Karten (nicht im Storage) in Server-Reihenfolge ans Ende.
    for (const card of cards) {
      if (!seen.has(String(card.dataset.pageId))) ordered.push(card);
    }
    // DOM neu mounten.
    for (const node of ordered) grid.appendChild(node);
    return true;
  }

  function currentOrder() {
    return Array.from(grid.children).map(c => String(c.dataset.pageId));
  }

  function updateResetVisibility() {
    if (!resetBtn) return;
    resetBtn.hidden = loadOrder() === null;
  }

  // Initial: gespeicherte Reihenfolge anwenden, Reset-Button anzeigen falls
  // abweichend.
  applyStoredOrder();
  updateResetVisibility();

  // Sortable mit Touch-Support. delay=150ms verhindert versehentliches
  // Greifen beim Scrollen; auf Desktop (Mouse) wirkt der Delay nicht.
  Sortable.create(grid, {
    animation: 150,
    delay: 150,
    delayOnTouchOnly: true,
    touchStartThreshold: 5,
    ghostClass: 'sortable-ghost',
    onEnd: () => {
      saveOrder(currentOrder());
      updateResetVisibility();
    },
  });

  if (resetBtn) {
    resetBtn.addEventListener('click', () => {
      clearOrder();
      // Seite neu laden — Server liefert Default Name A-Z.
      window.location.reload();
    });
  }
})();
