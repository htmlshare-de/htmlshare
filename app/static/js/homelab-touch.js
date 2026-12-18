// homelab-touch.js — Pull-to-Refresh + Swipe-Actions.
// Vanilla JS, Touch-Events, htmx-Integration.
(() => {
  const PULL_THRESHOLD  = 80;
  const SWIPE_THRESHOLD = 60;

  // --- Pull-to-Refresh ---
  const pull = document.querySelector('[data-hl-refresh]');
  if (pull && window.htmx) {
    let startY = null, dy = 0;
    pull.addEventListener('touchstart', e => {
      if (window.scrollY > 0) return;
      startY = e.touches[0].clientY;
    }, { passive: true });
    pull.addEventListener('touchmove', e => {
      if (startY === null) return;
      dy = e.touches[0].clientY - startY;
      if (dy > 0) {
        pull.style.setProperty('--hl-pull', Math.min(dy, PULL_THRESHOLD * 1.5) + 'px');
      }
    }, { passive: true });
    pull.addEventListener('touchend', () => {
      if (dy > PULL_THRESHOLD) {
        window.htmx.ajax('GET', pull.dataset.hlRefresh, pull);
      }
      pull.style.removeProperty('--hl-pull');
      startY = null; dy = 0;
    });
  }

  // --- Swipe-Actions ---
  document.body.addEventListener('touchstart', e => {
    const el = e.target.closest('[data-hl-swipe-left], [data-hl-swipe-right]');
    if (!el || !window.htmx) return;
    const startX = e.touches[0].clientX;
    let dx = 0;
    const onMove = ev => {
      dx = ev.touches[0].clientX - startX;
      el.style.transform = `translateX(${dx}px)`;
    };
    const onEnd = () => {
      el.style.transform = '';
      el.removeEventListener('touchmove', onMove);
      el.removeEventListener('touchend',  onEnd);
      if (Math.abs(dx) < SWIPE_THRESHOLD) return;
      const action = el.dataset[dx < 0 ? 'hlSwipeLeft' : 'hlSwipeRight'];
      if (!action) return;
      const confirmText = el.dataset.hlSwipeConfirm;
      if (confirmText && !window.confirm(confirmText)) return;
      const [method, url] = action.trim().split(/\s+/);
      window.htmx.ajax(method.toUpperCase(), url, el);
    };
    el.addEventListener('touchmove', onMove, { passive: true });
    el.addEventListener('touchend',  onEnd);
  }, { passive: true });
})();
