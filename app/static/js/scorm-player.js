/*
 * SCORM-Abspielseite (templates/pages/scorm_player.html).
 *
 * - Inhaltsverzeichnis aus dem ausgewerteten Manifest (Konfiguration im
 *   <script id="hs-scorm-config">), frei wählbar + Weiter/Zurück.
 * - Je Lerneinheit (SCO) eine frische scorm-again-Instanz als window.API
 *   (SCORM 1.2) bzw. window.API_1484_11 (SCORM 2004); die Einheit läuft im
 *   iframe und findet die Schnittstelle über window.parent.
 * - Stand je Einheit: bei einer Freigabe mit „Eingaben speichern" auf dem
 *   Server unter dem Code des Kindes (/p/{slug}/_hs/scorm/…), sonst nur im
 *   Browser des Geräts (localStorage). Der Gerätespeicher ist immer auch
 *   Rückfall, wenn der Server nicht erreichbar ist.
 * - Navigation ist ein eigener Baustein (navigate*), damit Ausbaustufe C
 *   später einen Sequencing-Navigator einsetzen kann.
 */
(function () {
  'use strict';

  var cfgEl = document.getElementById('hs-scorm-config');
  if (!cfgEl) return;
  var cfg;
  try { cfg = JSON.parse(cfgEl.textContent); } catch (e) { return; }

  var is2004 = String(cfg.standard || '').indexOf('2004') === 0;
  var ApiClass = is2004 ? window.Scorm2004API : window.Scorm12API;
  var EV_COMMIT = is2004 ? 'Commit' : 'LMSCommit';
  var EV_FINISH = is2004 ? 'Terminate' : 'LMSFinish';
  var LOG_ERROR = 4;
  var UNLOAD_WAIT_MS = 2000;

  var el = function (id) { return document.getElementById(id); };
  var frame = el('hs-frame');
  var toc = el('hs-toc');
  var tocToggle = el('hs-toc-toggle');
  var nav = el('hs-nav');
  var btnPrev = el('hs-prev');
  var btnNext = el('hs-next');
  var progress = el('hs-progress');
  var ended = el('hs-ended');
  var btnRestart = el('hs-restart');

  // --- Einheiten -----------------------------------------------------------
  var units = [];
  var indexByKey = {};
  (function flatten(items) {
    (items || []).forEach(function (it) {
      if (it.href) {
        indexByKey[it.key] = units.length;
        units.push(it);
      }
      flatten(it.children);
    });
  })(cfg.items);
  if (!units.length || !ApiClass) return;

  // --- Gerätespeicher ----------------------------------------------------
  var prefix = 'hs-scorm:' + cfg.storageKey + ':v' + cfg.version + ':';
  function readStore(key) {
    try { return JSON.parse(window.localStorage.getItem(prefix + key) || 'null'); }
    catch (e) { return null; }
  }
  function writeStore(key, value) {
    try { window.localStorage.setItem(prefix + key, JSON.stringify(value)); }
    catch (e) { /* Speicher gesperrt (z. B. iframe in IServ): ohne Merken weiter */ }
  }

  // --- Server (Code wie bei „Eingaben speichern") -------------------------
  var MODE = cfg.mode || 'off';
  var REMOTE = MODE !== 'off' && !!cfg.api;
  var CODE_RE = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{8}$/;
  var KEY_CODE = 'hs:code:' + cfg.share;
  var remoteStatus = {};
  var pushTimer = null;
  var pending = {};

  function normalizeCode(raw) {
    var c = String(raw || '').replace(/[\s-]/g, '').toUpperCase();
    return CODE_RE.test(c) ? c : null;
  }
  function prettyCode(c) { return c.slice(0, 4) + '-' + c.slice(4); }
  function lsGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { window.localStorage.setItem(k, v); return true; } catch (e) { return false; } }
  function lsDel(k) { try { window.localStorage.removeItem(k); } catch (e) { /* egal */ } }

  var code = null;
  if (REMOTE) {
    var hashMatch = /[#&]hs=([^&]+)/.exec(window.location.hash || '');
    var fromLink = hashMatch ? normalizeCode(decodeURIComponent(hashMatch[1])) : null;
    if (fromLink) {
      lsSet(KEY_CODE, fromLink);
      try { window.history.replaceState(null, '', window.location.pathname + window.location.search); } catch (e) { /* egal */ }
    }
    code = fromLink || normalizeCode(lsGet(KEY_CODE));
  }

  function call(method, path, body, withCode, keepalive) {
    var headers = { 'Content-Type': 'application/json' };
    if (withCode) headers['X-HS-Code'] = withCode;
    return window.fetch(cfg.api + path, {
      method: method,
      headers: headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'same-origin',
      keepalive: !!keepalive,
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        return { ok: r.ok, status: r.status, data: j && j.data, error: j && j.error };
      });
    }, function () { return { ok: false, status: 0 }; });
  }

  function unknownCode(res) {
    return res.status === 404 && res.error && res.error.code === 'CODE_UNKNOWN';
  }

  function dropCode() {
    code = null;
    lsDel(KEY_CODE);
    remoteStatus = {};
    renderCode();
  }

  function ensureCode(keepalive) {
    if (code) return Promise.resolve(true);
    return call('POST', '/join', {}, null, keepalive).then(function (res) {
      if (res.ok && res.data && normalizeCode(res.data.code)) {
        code = normalizeCode(res.data.code);
        lsSet(KEY_CODE, code);
        renderCode();
        return true;
      }
      return false;
    });
  }

  function pushUnit(key, data, keepalive) {
    if (!REMOTE) return;
    pending[key] = data;
    if (keepalive) { flushPush(true); return; }
    window.clearTimeout(pushTimer);
    pushTimer = window.setTimeout(function () { flushPush(false); }, 1500);
  }

  function flushPush(keepalive) {
    window.clearTimeout(pushTimer);
    var keys = Object.keys(pending);
    if (!keys.length) return;
    var batch = pending;
    pending = {};
    ensureCode(keepalive).then(function (ok) {
      if (!ok) return;
      keys.forEach(function (key) {
        call('PUT', '/scorm/' + encodeURIComponent(key), { cmi: batch[key] }, code, keepalive).then(function (res) {
          if (res.ok && res.data) {
            remoteStatus[key] = res.data;
            renderStatus();
          } else if (unknownCode(res)) {
            dropCode();
          }
        });
      });
    });
  }

  // Stand einer Einheit laden: Server (mit Code), sonst Gerät.
  function loadUnit(unit) {
    if (!REMOTE || !code) return Promise.resolve(readStore(unit.key));
    return call('GET', '/scorm/' + encodeURIComponent(unit.key), undefined, code).then(function (res) {
      if (res.ok && res.data) return res.data.cmi || {};
      if (unknownCode(res)) dropCode();
      return readStore(unit.key);
    });
  }

  function loadOverview() {
    if (!REMOTE || !code) return Promise.resolve();
    return call('GET', '/scorm', undefined, code).then(function (res) {
      if (res.ok && res.data) remoteStatus = res.data.units || {};
      else if (unknownCode(res)) dropCode();
    });
  }

  function remoteState(key) {
    var r = remoteStatus[key];
    if (!r) return null;
    if (r.success === 'failed') return 'failed';
    if (r.success === 'passed' || r.completion === 'completed') return 'done';
    if (r.completion === 'incomplete') return 'started';
    return null;
  }

  // Felder, die je Sitzung neu entstehen oder vom LMS gesetzt werden.
  var SKIP = /(^|\.)(session_time|entry|exit|student_id|student_name|learner_id|learner_name)$|\._(children|count|version)$/;

  function statusOf(data) {
    if (!data) return 'new';
    if (is2004) {
      var success = data['cmi.success_status'];
      var completion = data['cmi.completion_status'];
      if (success === 'failed') return 'failed';
      if (success === 'passed' || completion === 'completed') return 'done';
      if (completion === 'incomplete') return 'started';
      return data['cmi.location'] || data['cmi.suspend_data'] ? 'started' : 'new';
    }
    var s = data['cmi.core.lesson_status'];
    if (s === 'passed' || s === 'completed') return 'done';
    if (s === 'failed') return 'failed';
    if (s === 'incomplete' || s === 'browsed') return 'started';
    return data['cmi.core.lesson_location'] || data['cmi.suspend_data'] ? 'started' : 'new';
  }

  // --- Schnittstelle je Einheit ------------------------------------------
  var api = null;
  var current = -1;
  var switching = false;

  function persist(keepalive) {
    if (!api || current < 0) return;
    try {
      var data = api.renderCommitCMI(false, true);
      if (!data || Array.isArray(data)) return;
      var clean = {};
      Object.keys(data).forEach(function (k) {
        if (!/session_time$/.test(k)) clean[k] = data[k];
      });
      writeStore(units[current].key, clean);
      pushUnit(units[current].key, clean, !!keepalive);
    } catch (e) { /* Speichern ist nie Voraussetzung fürs Abspielen */ }
    renderStatus();
  }

  function createApi(unit, prev) {
    var a = new ApiClass({
      lmsCommitUrl: false,
      autocommit: false,
      dataCommitFormat: 'flattened',
      logLevel: LOG_ERROR,
    });
    prev = prev || {};
    var hadData = Object.keys(prev).length > 0;
    var suspended = prev[is2004 ? 'cmi.exit' : 'cmi.core.exit'] === 'suspend';
    var data = {};
    Object.keys(prev).forEach(function (k) { if (!SKIP.test(k)) data[k] = prev[k]; });
    var entry = suspended ? 'resume' : (hadData ? '' : 'ab-initio');
    if (is2004) {
      data['cmi.learner_id'] = code ? prettyCode(code) : 'anonym';
      data['cmi.learner_name'] = '';
      data['cmi.entry'] = entry;
    } else {
      data['cmi.core.student_id'] = code ? prettyCode(code) : 'anonym';
      data['cmi.core.student_name'] = '';
      data['cmi.core.entry'] = entry;
      if (unit.mastery_score !== null && unit.mastery_score !== undefined) {
        data['cmi.student_data.mastery_score'] = String(unit.mastery_score);
      }
    }
    if (unit.data_from_lms) data['cmi.launch_data'] = unit.data_from_lms;
    try { a.loadFromFlattenedJSON(data, ''); } catch (e) { /* alter Stand passt nicht: frisch starten */ }

    // scorm-again setzt adl.nav.request beim Beenden auf "_none_" zurück —
    // deshalb den Wunsch schon beim Setzen merken.
    var navRequest = '';
    if (is2004) {
      a.on('SetValue.adl.nav.request', function (_el, value) { navRequest = String(value || ''); });
    }
    a.on(EV_COMMIT, function () { persist(); });
    a.on(EV_FINISH, function () {
      persist(true);
      if (!switching && a === api) window.setTimeout(function () { afterFinish(navRequest); }, 0);
    });
    return a;
  }

  function expose(a) {
    if (is2004) window.API_1484_11 = a; else window.API = a;
  }

  // Einheit beenden: iframe leeren (der Inhalt beendet sich meist selbst
  // beim Entladen), sonst nach kurzer Wartezeit selbst beenden.
  function unloadCurrent(done) {
    if (!api) { done(); return; }
    var finished = false;
    var timer = null;
    function go() {
      if (finished) return;
      finished = true;
      window.clearTimeout(timer);
      frame.removeEventListener('load', go);
      try {
        if (api.isInitialized() && !api.isTerminated()) {
          if (is2004) api.Terminate(''); else api.LMSFinish('');
        }
      } catch (e) { /* egal */ }
      persist();
      done();
    }
    frame.addEventListener('load', go);
    timer = window.setTimeout(go, UNLOAD_WAIT_MS);
    frame.src = 'about:blank';
  }

  // --- Navigator (frei + Weiter/Zurück) -----------------------------------
  function navigateTo(i) {
    if (i < 0 || i >= units.length || switching) return;
    switching = true;
    unloadCurrent(function () {
      loadUnit(units[i]).then(function (prev) {
        current = i;
        api = createApi(units[i], prev);
        expose(api);
        ended.hidden = true;
        writeStore('_last', units[i].key);
        frame.src = units[i].href;
        switching = false;
        renderStatus();
        if (window.matchMedia('(max-width: 760px)').matches && units.length > 1) setToc(false);
      });
    });
  }

  function afterFinish(req) {
    // SCORM 2004: Navigationswunsch der Einheit (adl.nav.request).
    var choice = /^\{target=([^}]+)\}(choice|jump)$/.exec(req);
    if (req === 'continue') { if (current + 1 < units.length) navigateTo(current + 1); else showEnded(); }
    else if (req === 'previous') { if (current > 0) navigateTo(current - 1); }
    else if (choice && indexByKey[choice[1]] !== undefined) navigateTo(indexByKey[choice[1]]);
    else if (req === 'exitAll' || req === 'suspendAll' || req === 'abandonAll' || req === 'exit') showEnded();
  }

  function showEnded() {
    frame.src = 'about:blank';
    ended.hidden = false;
    if (units.length > 1) setToc(true);
  }

  // --- Oberfläche ----------------------------------------------------------
  var ICON = {
    done: 'bi-check-circle-fill hs-st-done',
    failed: 'bi-x-circle-fill hs-st-failed',
    started: 'bi-circle-half hs-st-started',
    new: 'bi-circle hs-st-new',
  };
  var LABEL = { done: 'erledigt', failed: 'nicht bestanden', started: 'begonnen', new: 'offen' };
  var buttons = {};

  function buildToc(items, parent) {
    var ul = document.createElement('ul');
    (items || []).forEach(function (it) {
      var li = document.createElement('li');
      if (it.href) {
        var b = document.createElement('button');
        b.type = 'button';
        var icon = document.createElement('i');
        icon.setAttribute('aria-hidden', 'true');
        var text = document.createElement('span');
        text.textContent = it.title || it.key;
        var sr = document.createElement('span');
        sr.className = 'hs-sr';
        b.appendChild(icon);
        b.appendChild(text);
        b.appendChild(sr);
        b.addEventListener('click', function () { navigateTo(indexByKey[it.key]); });
        buttons[it.key] = { button: b, icon: icon, sr: sr };
        li.appendChild(b);
      } else {
        var g = document.createElement('div');
        g.className = 'hs-group';
        g.textContent = it.title || it.key;
        li.appendChild(g);
      }
      if (it.children && it.children.length) buildToc(it.children, li);
      ul.appendChild(li);
    });
    parent.appendChild(ul);
  }

  function renderStatus() {
    var done = 0;
    units.forEach(function (u, i) {
      var st = remoteState(u.key) || statusOf(readStore(u.key));
      if (st === 'done') done += 1;
      var b = buttons[u.key];
      if (!b) return;
      b.icon.className = 'bi ' + ICON[st];
      b.sr.textContent = ' (' + LABEL[st] + ')';
      if (i === current) b.button.setAttribute('aria-current', 'true');
      else b.button.removeAttribute('aria-current');
    });
    if (units.length > 1) {
      progress.textContent = done + ' von ' + units.length + ' erledigt';
      btnPrev.disabled = current <= 0;
      btnNext.disabled = current < 0 || current >= units.length - 1;
    }
  }

  // --- Code-Anzeige (nur mit Speichern auf dem Server) ---------------------
  var codeBtn = el('hs-code-btn');
  var codePanel = el('hs-code-panel');
  var panelMsg = '';

  function personalLink() {
    return window.location.origin + window.location.pathname + '#hs=' + code;
  }

  function renderCode() {
    if (!REMOTE || !codeBtn) return;
    codeBtn.hidden = false;
    el('hs-code-label').textContent = code ? prettyCode(code) : 'Code';
    el('hs-code-have').hidden = !code;
    el('hs-code-none').hidden = !!code;
    el('hs-code-value').textContent = code ? prettyCode(code) : '';
    el('hs-code-other-label').textContent = code ? 'Anderen Code verwenden:' : 'Du hast schon einen Code?';
    el('hs-code-msg').textContent = panelMsg;
  }

  function useCode() {
    var input = el('hs-code-input');
    var c = normalizeCode(input.value);
    if (!c) { panelMsg = 'Der Code hat 8 Zeichen, z. B. K7MQ-4XTP.'; renderCode(); return; }
    call('GET', '/scorm', undefined, c).then(function (res) {
      if (res.ok) {
        persist(true);
        lsSet(KEY_CODE, c);
        window.location.reload();
      } else if (unknownCode(res)) {
        panelMsg = 'Diesen Code gibt es nicht.';
        renderCode();
      } else {
        panelMsg = 'Gerade nicht erreichbar. Bitte gleich noch einmal versuchen.';
        renderCode();
      }
    });
  }

  if (REMOTE && codeBtn) {
    el('hs-code-note').textContent = MODE === 'collect'
      ? 'Deine Lehrerin oder dein Lehrer kann deine Ergebnisse sehen.'
      : 'Deine Lehrerin oder dein Lehrer sieht deine Ergebnisse nicht.';
    el('hs-collect-hint').hidden = MODE !== 'collect';
    codeBtn.addEventListener('click', function () {
      codePanel.hidden = !codePanel.hidden;
      codeBtn.setAttribute('aria-expanded', codePanel.hidden ? 'false' : 'true');
    });
    el('hs-code-close').addEventListener('click', function () {
      codePanel.hidden = true;
      codeBtn.setAttribute('aria-expanded', 'false');
    });
    el('hs-code-go').addEventListener('click', useCode);
    el('hs-code-input').addEventListener('keydown', function (e) {
      if (e.key === 'Enter') { e.preventDefault(); useCode(); }
    });
    el('hs-code-copy').addEventListener('click', function () {
      var link = personalLink();
      var done = function () { panelMsg = 'Link kopiert.'; renderCode(); };
      var fallback = function () { window.prompt('Dein persönlicher Link:', link); };
      if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(link).then(done, fallback);
      else fallback();
    });
  }

  function setToc(open) {
    toc.hidden = !open;
    tocToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
  }

  if (units.length > 1) {
    buildToc(cfg.items, toc);
    tocToggle.hidden = false;
    nav.hidden = false;
    progress.hidden = false;
    setToc(!window.matchMedia('(max-width: 760px)').matches);
    tocToggle.addEventListener('click', function () { setToc(toc.hidden); });
    btnPrev.addEventListener('click', function () { navigateTo(current - 1); });
    btnNext.addEventListener('click', function () { navigateTo(current + 1); });
  }
  btnRestart.addEventListener('click', function () {
    ended.hidden = true;
    if (units.length > 1) setToc(true); else navigateTo(0);
  });

  // Beim Verlassen der Seite: laufende Einheit beenden und Stand merken.
  window.addEventListener('pagehide', function () {
    switching = true;
    try {
      if (api && api.isInitialized() && !api.isTerminated()) {
        if (is2004) api.Terminate(''); else api.LMSFinish('');
      }
    } catch (e) { /* egal */ }
    persist(true);
    flushPush(true);
  });

  // Aus dem Back/Forward-Cache zurück: Schnittstelle ist beendet → neu laden.
  window.addEventListener('pageshow', function (e) { if (e.persisted) window.location.reload(); });

  renderCode();
  loadOverview().then(function () {
    var last = readStore('_last');
    navigateTo(last && indexByKey[last] !== undefined ? indexByKey[last] : 0);
  });
})();
