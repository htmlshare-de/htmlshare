// Einmal-Adresse /vu/<token> (templates/video_upload.html, ADR 0013).
// Ohne Skript schickt das Formular die Datei per POST. Mit Skript und
// Umwandlung: PUT als Datenstrom mit Balken, danach alle 3 s der Stand
// von /vu/<token>/status, bis das Video fertig oder gescheitert ist.
(function () {
  'use strict';

  const POLL_MS = 3000;

  function statusText(d) {
    if (d.status === 'done') {
      return d.embed_state === 'ok'
        ? 'Das Video liegt in deinem Konto und lässt sich einbetten. Du kannst zu deinem KI-Assistenten zurückgehen.'
        : 'Das Video liegt in deinem Konto. Zum Einbetten muss seine Freigabe im Dashboard öffentlich sein.';
    }
    if (d.status === 'failed') return 'Gescheitert: ' + ((d.error && d.error.message) || 'unbekannter Fehler');
    if (d.status === 'cancelled') return 'Abgebrochen.';
    if (d.disturbed) return 'Umwandlung zurzeit gestört — es geht von selbst weiter.';
    if (d.status === 'queued') return 'In der Warteschlange' + (d.position ? ` (Platz ${d.position})` : '') + '.';
    if (d.status === 'running') {
      const eta = d.eta_s ? `, noch etwa ${Math.max(1, Math.round(d.eta_s / 60))} min` : '';
      return `Wird umgewandelt, ${d.progress || 0} %${eta}.`;
    }
    return 'Wird geprüft …';
  }

  const DONE_HEAD = { done: 'Video fertig', failed: 'Umwandlung gescheitert', cancelled: 'Umwandlung abgebrochen' };

  // Am Ende passen Überschrift und Hinweise „läuft weiter“ nicht mehr.
  function finish(box, status) {
    const head = box.querySelector('[data-hs="vu-status-head"]');
    if (head && DONE_HEAD[status]) head.textContent = DONE_HEAD[status];
    box.querySelectorAll('[data-hs="vu-status-lead"], [data-hs="vu-status-hint"]')
      .forEach((el) => el.classList.add('d-none'));
    const bar = box.querySelector('[data-hs="vu-status-bar"]');
    if (bar && status !== 'done') bar.parentElement.classList.add('d-none');
  }

  function poll(box) {
    const url = box.dataset.statusUrl;
    const text = box.querySelector('[data-hs="vu-status-text"]');
    const bar = box.querySelector('[data-hs="vu-status-bar"]');
    if (!url || !text) return;
    const tick = () => {
      fetch(url, { headers: { Accept: 'application/json' }, cache: 'no-store' })
        .then((r) => (r.ok ? r.json() : null))
        .then((body) => {
          if (!body || !body.data) return;
          const d = body.data;
          text.textContent = statusText(d);
          if (bar) bar.style.width = `${d.status === 'done' ? 100 : d.progress || 0}%`;
          if (['done', 'failed', 'cancelled'].includes(d.status)) finish(box, d.status);
          else setTimeout(tick, POLL_MS);
        })
        .catch(() => setTimeout(tick, POLL_MS * 3));
    };
    setTimeout(tick, POLL_MS);
  }

  function showStatus(card, data, statusUrl) {
    const box = document.createElement('div');
    box.className = 'text-center';
    box.dataset.hs = 'vu-status';
    box.dataset.statusUrl = statusUrl;
    const h = document.createElement('h1');
    h.className = 'h4 mb-2';
    h.dataset.hs = 'vu-status-head';
    h.textContent = 'Video hochgeladen';
    const p = document.createElement('p');
    p.className = 'mb-2';
    p.dataset.hs = 'vu-status-lead';
    p.textContent = `„${data.title}“ wird jetzt umgewandelt und erscheint danach in deinem Konto.`;
    const text = document.createElement('p');
    text.className = 'mb-2';
    text.dataset.hs = 'vu-status-text';
    text.textContent = statusText(data);
    const progress = document.createElement('div');
    progress.className = 'progress mb-3';
    progress.style.height = '.6rem';
    const bar = document.createElement('div');
    bar.className = 'progress-bar';
    bar.dataset.hs = 'vu-status-bar';
    bar.style.width = `${data.progress || 0}%`;
    progress.appendChild(bar);
    const hint = document.createElement('p');
    hint.className = 'text-muted small mb-0';
    hint.dataset.hs = 'vu-status-hint';
    hint.textContent = 'Du kannst diese Seite schließen; die Umwandlung läuft weiter. Das Original wird danach gelöscht.';
    box.append(h, p, text, progress, hint);
    card.replaceChildren(box);
    poll(box);
  }

  function enhance(form) {
    const input = form.querySelector('input[type="file"]');
    const wrap = form.querySelector('[data-hs="vu-upload-progress"]');
    const bar = wrap && wrap.querySelector('.progress-bar');
    const err = form.querySelector('[data-hs="vu-js-error"]');
    const button = form.querySelector('button[type="submit"]');
    form.addEventListener('submit', (ev) => {
      const file = input && input.files && input.files[0];
      if (!file) return;
      ev.preventDefault();
      const base = location.pathname.replace(/\/+$/, '');
      const xhr = new XMLHttpRequest();
      xhr.open('PUT', `${base}?name=${encodeURIComponent(file.name)}`);
      xhr.setRequestHeader('Accept', 'application/json');
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && bar) bar.style.width = `${Math.round((e.loaded / e.total) * 100)}%`;
      };
      const guard = (e) => { e.preventDefault(); e.returnValue = ''; };
      window.addEventListener('beforeunload', guard);
      const fail = (message) => {
        window.removeEventListener('beforeunload', guard);
        if (button) button.disabled = false;
        if (wrap) wrap.classList.add('d-none');
        if (err) {
          err.textContent = message;
          err.classList.remove('d-none');
        }
      };
      xhr.onload = () => {
        let body = null;
        try { body = JSON.parse(xhr.responseText); } catch (_) { /* kein JSON */ }
        if (xhr.status === 202 && body && body.data) {
          window.removeEventListener('beforeunload', guard);
          showStatus(form.closest('.card-body'), body.data, `${base}/status`);
          return;
        }
        if (xhr.status === 201) {
          window.removeEventListener('beforeunload', guard);
          location.reload();
          return;
        }
        fail((body && body.error && body.error.message) || 'Das Hochladen hat nicht geklappt.');
      };
      xhr.onerror = () => fail('Die Verbindung ist abgebrochen. Bitte nochmal versuchen.');
      if (err) err.classList.add('d-none');
      if (wrap) wrap.classList.remove('d-none');
      if (button) button.disabled = true;
      xhr.send(file);
    });
  }

  document.addEventListener('DOMContentLoaded', () => {
    const form = document.querySelector('form[data-hs="vu-form"][data-convert="1"]');
    if (form) enhance(form);
    const box = document.querySelector('[data-hs="vu-status"][data-status-url]');
    if (box) poll(box);
  });
})();
