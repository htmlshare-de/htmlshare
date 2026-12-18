/* HTMLShare: Eingaben der Schüler:innen auf dem Server speichern.
 *
 * Wird von der App beim Ausliefern einer Seite eingefügt, wenn die Freigabe
 * „Eingaben speichern“ eingeschaltet hat (services/responses.py). Läuft in
 * fremdem HTML und darf dort nichts stören: einziger globaler Name ist
 * `HTMLShare`, die Anzeige liegt in einem Shadow-DOM, jeder Fehler wird
 * geschluckt — Speichern ist nie Voraussetzung dafür, dass die Seite läuft.
 *
 * Drei Wege, wie ein Stand entsteht:
 *   - Formularfelder: alle input/textarea/select werden gesichert und beim
 *     nächsten Öffnen wieder gefüllt — mit name oder id, sonst nach ihrer
 *     Reihenfolge auf der Seite
 *     (abschaltbar: <meta name="htmlshare-auto" content="off">,
 *      einzelne Felder: data-hs-ignore)
 *   - Klicks: Seiten, deren Zustand nur im Skript steckt (Quiz mit Knöpfen),
 *     bekommen ihre Klicks mitgeschrieben und beim nächsten Öffnen in
 *     derselben Reihenfolge wieder abgespielt
 *     (abschaltbar: <meta name="htmlshare-clicks" content="off">)
 *   - ausdrücklich: HTMLShare.load() / save(objekt) / submit({score, max});
 *     wer das benutzt, verwaltet seinen Stand selbst — dann keine Klicks
 *
 * Damit das Abspielen stimmt, liefert Math.random je Kind immer dieselbe
 * Folge (Startwert im Stand), einmalige Wartezeiten der Seite werden beim
 * Abspielen vorgespult, Meldefenster beantwortet wie beim ersten Mal.
 *
 * Kein Konto: der Server vergibt bei der ersten Eingabe einen Code. Er liegt
 * im localStorage dieses Geräts; auf einem anderen Gerät tippt das Kind ihn
 * ein oder öffnet seinen persönlichen Link (…#hs=CODE).
 *
 * Aufbau eines Stands:
 *   { v: 1, seed: <zahl>, fields: { "<datei>": {…} },
 *     clicks: { "<datei>": { v: 1, locs: [...], seq: [...], dlg: [...] } },
 *     app: <beliebig> }
 *
 * Modus „view“ (Lehrkraft öffnet einen Stand, /rv/{token}/): der Stand wird
 * nur gelesen und angezeigt, die Seite ist gesperrt, nichts wird gespeichert.
 *
 * Siehe ADR 0005.
 */
(function () {
  'use strict';
  if (window.HTMLShare) return;
  var tag = document.currentScript;
  if (!tag || !tag.getAttribute('data-hs-base')) return;

  // Absolut machen, solange currentScript bekannt ist — ein späteres
  // <base href> der Seite darf die Adresse nicht verbiegen.
  var BASE = new URL(tag.getAttribute('data-hs-base'), tag.src).href;
  var MODE = tag.getAttribute('data-hs-mode') || 'resume';
  var SHARE = tag.getAttribute('data-hs-share') || '0';
  var FILE = tag.getAttribute('data-hs-file') || '';
  var READONLY = MODE === 'view';

  var CODE_RE = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{8}$/;
  var KEY_CODE = 'hs:code:' + SHARE;
  var KEY_PENDING = 'hs:pending:' + SHARE;
  var KEY_SEED = READONLY ? 'hs:viewseed:' + BASE : 'hs:seed:' + SHARE;
  var KEY_SEED_RELOAD = 'hs:seedreload:' + (READONLY ? BASE : SHARE);
  var KEY_REPLAY = 'hs:replay:' + (READONLY ? BASE : SHARE) + ':' + FILE;
  var KEY_LOOP = 'hs:loop:' + (READONLY ? BASE : SHARE) + ':' + FILE;
  var SAVE_DELAY = 2000;
  var RETRY_MIN = 20000;
  var RETRY_MAX = 300000;
  var MAX_CLICKS = 2000;       // mitgeschriebene Klicks je Datei
  var STEP_MS = 2000;          // so lange wartet das Abspielen auf einen Knopf
  var TOTAL_MS = 20000;        // Obergrenze für das ganze Abspielen
  var FLUSH_MAX_DELAY = 5000;  // Wartezeiten der Seite bis hierhin werden vorgespult
  var FLUSH_MAX_RUNS = 20;     // … höchstens so viele je Schritt

  // Die echten Funktionen festhalten, bevor sie unten umgeleitet werden —
  // das Skript selbst darf weder vorgespult noch stummgeschaltet werden.
  var realSetTimeout = window.setTimeout;
  var realClearTimeout = window.clearTimeout;
  var realAlert = window.alert;
  var realConfirm = window.confirm;
  var realPrompt = window.prompt;
  var realOpen = window.open;
  function later(fn, ms) { return realSetTimeout.call(window, fn, ms); }
  function cancel(id) { realClearTimeout.call(window, id); }
  function now() { return Date.now(); }

  // --- Browser-Speicher (kann in iframes gesperrt sein) -------------------

  var memory = {};
  var storageOk = true;
  function lsGet(key) {
    try { return window.localStorage.getItem(key); }
    catch (e) { storageOk = false; return Object.prototype.hasOwnProperty.call(memory, key) ? memory[key] : null; }
  }
  function lsSet(key, value) {
    try { window.localStorage.setItem(key, value); }
    catch (e) { storageOk = false; memory[key] = value; }
  }
  function lsDel(key) {
    try { window.localStorage.removeItem(key); }
    catch (e) { storageOk = false; delete memory[key]; }
  }
  // sessionStorage: lebt nur in diesem Tab (Schutz vor Schleifen beim Neuladen).
  function ssGet(key) {
    try { return window.sessionStorage.getItem(key); } catch (e) { storageOk = false; return null; }
  }
  function ssSet(key, value) {
    try { window.sessionStorage.setItem(key, value); } catch (e) { storageOk = false; }
  }
  function ssDel(key) {
    try { window.sessionStorage.removeItem(key); } catch (e) { storageOk = false; }
  }

  function normalizeCode(raw) {
    var code = String(raw || '').replace(/[\s\-]/g, '').toUpperCase();
    return CODE_RE.test(code) ? code : null;
  }
  function prettyCode(code) {
    return code ? code.slice(0, 4) + '-' + code.slice(4) : '';
  }
  function clone(value) {
    return value === undefined ? null : JSON.parse(JSON.stringify(value));
  }

  // --- Zufall je Kind -----------------------------------------------------
  //
  // Die Seite soll für dasselbe Kind bei jedem Öffnen gleich würfeln, sonst
  // passen mitgeschriebene Klicks nicht mehr zu gemischten Antworten. Muss
  // stehen, bevor das erste Skript der Seite läuft — deshalb hier, synchron.

  function newSeed() {
    try {
      var buf = new Uint32Array(1);
      window.crypto.getRandomValues(buf);
      return buf[0] || 1;
    } catch (e) {
      return (now() % 4294967295) + 1;
    }
  }
  function parseSeed(raw) {
    var n = Number(raw);
    return raw !== null && raw !== '' && isFinite(n) && n >= 0 && n <= 4294967295 && Math.floor(n) === n ? n : null;
  }
  function mulberry32(a) {
    return function () {
      a |= 0; a = a + 0x6D2B79F5 | 0;
      var t = Math.imul(a ^ a >>> 15, 1 | a);
      t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t;
      return ((t ^ t >>> 14) >>> 0) / 4294967296;
    };
  }
  var seed = parseSeed(READONLY ? ssGet(KEY_SEED) : lsGet(KEY_SEED));
  if (seed === null) {
    // Lehrkraft-Ansicht: der richtige Startwert kommt erst mit dem Stand,
    // danach lädt die Seite einmal neu (siehe unten).
    seed = READONLY ? 1 : newSeed();
    if (!READONLY) lsSet(KEY_SEED, String(seed));
  }
  try { Math.random = mulberry32(seed); } catch (e) { /* dann würfelt die Seite eben frei */ }

  // --- Wartezeiten, Meldefenster, Ton -------------------------------------

  var replaying = false;       // Klicks werden gerade abgespielt
  var trackTimers = true;      // bis das Abspielen durch ist
  var pendingTimers = {};
  var timerSeq = 0;
  var dlgQueue = [];

  window.setTimeout = function (fn, delay) {
    if (!trackTimers || typeof fn !== 'function') return realSetTimeout.apply(window, arguments);
    var args = Array.prototype.slice.call(arguments, 2);
    var id = realSetTimeout.call(window, function () {
      delete pendingTimers[id];
      fn.apply(window, args);
    }, delay);
    pendingTimers[id] = { fn: fn, args: args, delay: +delay || 0, seq: timerSeq++ };
    return id;
  };
  window.clearTimeout = function (id) {
    delete pendingTimers[id];
    return realClearTimeout.call(window, id);
  };

  // Einmalige Wartezeiten der Seite sofort ausführen (kürzeste zuerst).
  function flushTimers() {
    var runs = 0;
    while (runs < FLUSH_MAX_RUNS) {
      var bestId = null;
      var best = null;
      for (var id in pendingTimers) {
        var t = pendingTimers[id];
        if (t.delay > FLUSH_MAX_DELAY) continue;
        if (best === null || t.delay < best.delay || (t.delay === best.delay && t.seq < best.seq)) {
          best = t;
          bestId = id;
        }
      }
      if (best === null) break;
      cancel(+bestId);
      delete pendingTimers[bestId];
      try { best.fn.apply(window, best.args); } catch (e) { /* Fehler der Seite */ }
      runs++;
    }
    return runs > 0;
  }

  window.alert = function (message) {
    if (replaying) return undefined;
    return realAlert.call(window, message);
  };
  window.confirm = function (message) {
    if (replaying) return dlgQueue.length ? !!dlgQueue.shift() : true;
    var answer = realConfirm.call(window, message);
    recordDialog(!!answer);
    return answer;
  };
  window.prompt = function (message, preset) {
    if (replaying) {
      var saved = dlgQueue.length ? dlgQueue.shift() : null;
      return saved === null || saved === undefined ? null : String(saved);
    }
    var answer = realPrompt.call(window, message, preset);
    recordDialog(answer === null || answer === undefined ? null : String(answer));
    return answer;
  };
  window.open = function () {
    if (replaying) return null;
    return realOpen.apply(window, arguments);
  };
  try {
    var realPlay = window.HTMLMediaElement && window.HTMLMediaElement.prototype.play;
    if (realPlay) {
      window.HTMLMediaElement.prototype.play = function () {
        if (replaying) return Promise.resolve();
        return realPlay.apply(this, arguments);
      };
    }
    if (window.speechSynthesis && window.speechSynthesis.speak) {
      var realSpeak = window.speechSynthesis.speak;
      window.speechSynthesis.speak = function () {
        if (replaying) return undefined;
        return realSpeak.apply(window.speechSynthesis, arguments);
      };
    }
  } catch (e) { /* ohne Ton-Schnittstelle gibt es nichts stummzuschalten */ }

  // --- Zustand ------------------------------------------------------------

  var state = { v: 1, seed: seed, fields: {}, clicks: {}, app: null };
  var code = null;
  var dirty = false;       // es gibt Änderungen, die der Server noch nicht hat
  var revision = 0;        // zählt Änderungen, um Überholer beim Senden zu erkennen
  var saveTimer = null;
  var sending = false;
  var waiters = [];
  var status = 'idle';     // idle | saving | saved | local | offline | toobig | nosave
  var applying = false;
  var autoOn = true;       // Formularfelder sichern
  var clicksOn = true;     // Klicks mitschreiben und abspielen
  var apiUsed = false;     // die Seite benutzt HTMLShare.load()/save()
  var limitHit = false;    // Klickfolge voll
  var codeIsNew = false;
  var loaded = false;      // Stand vom Server ist da (oder der Versuch ist durch)
  var settled = false;     // Felder gefüllt, Klicks abgespielt — ab jetzt wird mitgeschrieben
  var halted = false;      // die Seite lädt gleich neu (anderer Startwert)
  var touched = {};        // Felder, die vor dem Laden schon bearbeitet wurden
  var retryDelay = RETRY_MIN;
  var host = null;         // Marke bzw. Leiste (Shadow-DOM)

  function normalizeState(raw) {
    var s = raw && typeof raw === 'object' ? raw : {};
    return {
      v: 1,
      seed: parseSeed(s.seed === undefined ? null : s.seed),
      fields: s.fields && typeof s.fields === 'object' ? s.fields : {},
      clicks: s.clicks && typeof s.clicks === 'object' ? s.clicks : {},
      app: s.app === undefined ? null : s.app
    };
  }

  // Persönlicher Link: Code aus dem Fragment übernehmen und entfernen.
  (function adoptFromHash() {
    if (READONLY) return;
    var m = /(?:^#|[#&])hs=([^&]+)/.exec(window.location.hash || '');
    if (!m) return;
    var fromLink = normalizeCode(decodeURIComponent(m[1]));
    if (fromLink && fromLink !== lsGet(KEY_CODE)) {
      lsSet(KEY_CODE, fromLink);
      lsDel(KEY_PENDING);
    }
    try {
      var rest = window.location.hash.replace(/(^#|&)hs=[^&]*/, '$1').replace(/^#&?$/, '');
      window.history.replaceState(null, '', window.location.pathname + window.location.search + rest);
    } catch (e) { /* ohne History-Zugriff bleibt das Fragment eben stehen */ }
  })();

  // In der Lehrkraft-Ansicht zählt nur der Stand aus dem Link, nie ein
  // Code, der zufällig in diesem Browser liegt.
  code = READONLY ? null : normalizeCode(lsGet(KEY_CODE));
  var viewInfo = null;

  // Ohne Browser-Speicher (gesperrtes iframe) lässt sich der Startwert nicht
  // über ein Neuladen retten — dann keine Klickfolge, nur Felder.
  if (!storageOk) clicksOn = false;

  // --- Sperre -------------------------------------------------------------
  //
  // Solange der Stand lädt und abgespielt wird, darf das Kind nichts
  // anklicken: die Klicks kämen sonst mit dem Abspielen durcheinander. In
  // der Lehrkraft-Ansicht bleibt die Sperre dauerhaft. Scrollen geht weiter.

  var blocking = true;         // bis restore() durch ist; in der Ansicht dauerhaft
  var userActed = false;       // das Kind hat seit dem Abspielen etwas getan
  function isOurs(e) {
    var t = e.target;
    return !!(t && t.closest && t.closest('[data-hs-ignore]'));
  }
  function blocker(e) {
    if (e.isTrusted) userActed = true;
    if (!blocking || !e.isTrusted || isOurs(e)) return;
    e.stopImmediatePropagation();
    if (e.type === 'click' || e.type === 'dblclick' || e.type === 'contextmenu' || e.type === 'submit') e.preventDefault();
  }
  ['click', 'dblclick', 'contextmenu', 'submit', 'mousedown', 'mouseup', 'pointerdown', 'pointerup',
    'touchstart', 'touchend', 'keydown', 'keypress', 'keyup'].forEach(function (type) {
    window.addEventListener(type, blocker, true);
  });

  // --- Schnittstelle zum Server -------------------------------------------

  function call(method, path, body, withCode, keepalive) {
    var headers = { 'Accept': 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (withCode) headers['X-HS-Code'] = withCode;
    return fetch(BASE + path, {
      method: method,
      headers: headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: 'same-origin',
      cache: 'no-store',
      keepalive: !!keepalive
    }).then(function (r) {
      return r.json().catch(function () { return {}; }).then(function (j) {
        return { ok: r.ok, status: r.status, data: j.data || null, error: (j.error && j.error.code) || '' };
      });
    }, function () {
      return { ok: false, status: 0, data: null, error: 'NETWORK' };
    });
  }

  function readPending() {
    try {
      var raw = lsGet(KEY_PENDING);
      return raw ? normalizeState(JSON.parse(raw).state) : null;
    } catch (e) { return null; }
  }
  function writePending() {
    try { lsSet(KEY_PENDING, JSON.stringify({ t: now(), state: state })); } catch (e) { /* voll */ }
  }

  // Der Stand nennt einen anderen Startwert als den, mit dem diese Seite
  // gerade gewürfelt hat (anderes Gerät, Lehrkraft-Ansicht): merken und
  // einmal neu laden. true = lädt neu.
  function adoptSeed() {
    if (state.seed === null) { state.seed = seed; return false; }
    if (state.seed === seed) { ssDel(KEY_SEED_RELOAD); return false; }
    if (!storageOk || ssGet(KEY_SEED_RELOAD)) {
      // Kein zweiter Versuch: mit dem jetzigen Würfel weiter, alte Klicks passen nicht.
      state.seed = seed;
      state.clicks = {};
      return false;
    }
    if (READONLY) ssSet(KEY_SEED, String(state.seed)); else lsSet(KEY_SEED, String(state.seed));
    ssSet(KEY_SEED_RELOAD, '1');
    halted = true;
    try { window.location.reload(); } catch (e) { halted = false; }
    return halted;
  }

  // Beim Laden: Stand vom Server holen. Noch nicht gesendete Änderungen von
  // diesem Gerät sind neuer und gewinnen.
  var ready = ((code || READONLY) ? call('GET', '/state', undefined, code) : Promise.resolve(null)).then(function (res) {
    if (READONLY) {
      if (res && res.ok && res.data) {
        state = normalizeState(res.data.state);
        viewInfo = res.data;
        adoptSeed();
      }
      loaded = true;
      return;
    }
    if (res && res.ok && res.data) {
      state = normalizeState(res.data.state);
    } else if (res && res.status === 404 && res.error === 'CODE_UNKNOWN') {
      // Stand wurde gelöscht (Frist oder Lehrkraft) — neu anfangen.
      code = null;
      lsDel(KEY_CODE);
    } else if (res && !res.ok) {
      status = res.status === 0 ? 'offline' : 'local';
    }
    var pending = readPending();
    if (pending) {
      state = pending;
      dirty = true;
      revision++;
      if (status === 'idle') status = 'saving';
      schedule(SAVE_DELAY);
    } else if (code && res && res.ok) {
      status = 'saved';
    }
    adoptSeed();
    loaded = true;
    render();
  }).catch(function () { loaded = true; /* nie die Seite stören */ });

  function setStatus(next) {
    status = next;
    render();
  }

  function schedule(delay) {
    if (READONLY) return;
    if (saveTimer) cancel(saveTimer);
    saveTimer = later(function () { saveTimer = null; flush(false); }, delay);
  }

  function markDirty() {
    if (READONLY) return;
    dirty = true;
    revision++;
    writePending();
    schedule(SAVE_DELAY);
    if (status === 'saved' || status === 'idle' || status === 'nosave') setStatus('saving');
  }

  function settle(saved) {
    var list = waiters;
    waiters = [];
    for (var i = 0; i < list.length; i++) list[i](saved);
  }

  function ensureCode(keepalive) {
    if (code) return Promise.resolve(true);
    return call('POST', '/join', {}, null, keepalive).then(function (res) {
      if (res.ok && res.data && normalizeCode(res.data.code)) {
        code = res.data.code;
        codeIsNew = true;
        lsSet(KEY_CODE, code);
        return true;
      }
      setStatus(res.status === 0 ? 'offline' : 'local');
      return false;
    });
  }

  function flush(keepalive) {
    if (READONLY) return Promise.resolve(false);
    // Läuft schon ein Senden, auf dessen Ergebnis warten; was danach noch
    // offen ist, schickt der Abschluss unten erneut los.
    if (sending) return new Promise(function (resolve) { waiters.push(resolve); });
    if (!dirty) { settle(true); return Promise.resolve(true); }
    sending = true;
    var sentRevision = revision;
    return ensureCode(keepalive).then(function (hasCode) {
      if (!hasCode) return false;
      return call('PUT', '/state', { state: state }, code, keepalive).then(function (res) {
        if (res.ok) {
          if (sentRevision === revision) {
            dirty = false;
            lsDel(KEY_PENDING);
            setStatus('saved');
          }
          return true;
        }
        if (res.status === 404 && res.error === 'CODE_UNKNOWN') {
          // Code gibt es nicht mehr: beim nächsten Versuch einen neuen holen.
          code = null;
          lsDel(KEY_CODE);
          setStatus('local');
        } else if (res.status === 413) {
          setStatus('toobig');
        } else {
          setStatus(res.status === 0 ? 'offline' : 'local');
        }
        return false;
      });
    }).catch(function () { return false; }).then(function (saved) {
      sending = false;
      if (codeIsNew) { codeIsNew = false; openPanel(); }
      // Fehlversuche mit wachsendem Abstand wiederholen (volle Freigabe,
      // kein Netz) — eine ganze Klasse soll den Server nicht bestürmen.
      retryDelay = saved ? RETRY_MIN : Math.min(retryDelay * 2, RETRY_MAX);
      if (dirty && status !== 'toobig') schedule(saved ? SAVE_DELAY : retryDelay);
      settle(saved);
      return saved;
    });
  }

  // --- Formularfelder -----------------------------------------------------

  var SKIP_TYPES = { password: 1, file: 1, hidden: 1, button: 1, submit: 1, reset: 1, image: 1 };

  // Alle sicherbaren Felder mit ihrem Schlüssel: name, sonst id, sonst
  // „~art:nummer“ nach der Reihenfolge auf der Seite.
  function fieldList() {
    var out = [];
    var counts = {};
    var all = document.querySelectorAll('input, textarea, select');
    for (var i = 0; i < all.length; i++) {
      var el = all[i];
      var type = (el.getAttribute('type') || '').toLowerCase();
      if (SKIP_TYPES[type]) continue;
      if (el.closest && el.closest('[data-hs-ignore]')) continue;
      var key = el.name || el.id;
      if (!key) {
        var kind = el.tagName.toLowerCase();
        counts[kind] = counts[kind] || 0;
        key = '~' + kind + ':' + counts[kind]++;
      }
      out.push({ el: el, key: key });
    }
    return out;
  }
  function keyOf(target) {
    var list = fieldList();
    for (var i = 0; i < list.length; i++) if (list[i].el === target) return list[i].key;
    return null;
  }

  function collectFields() {
    var list = fieldList();
    var boxes = {};
    var out = {};
    var i, el, key;
    for (i = 0; i < list.length; i++) {
      if (list[i].el.type === 'checkbox') boxes[list[i].key] = (boxes[list[i].key] || 0) + 1;
    }
    for (i = 0; i < list.length; i++) {
      el = list[i].el;
      key = list[i].key;
      if (el.type === 'checkbox') {
        if (boxes[key] > 1) {
          if (!out[key]) out[key] = [];
          if (el.checked) out[key].push(el.value);
        } else {
          out[key] = !!el.checked;
        }
      } else if (el.type === 'radio') {
        if (el.checked) out[key] = el.value;
        else if (!(key in out)) out[key] = null;
      } else if (el.tagName === 'SELECT' && el.multiple) {
        out[key] = [];
        for (var o = 0; o < el.options.length; o++) {
          if (el.options[o].selected) out[key].push(el.options[o].value);
        }
      } else {
        out[key] = el.value;
      }
    }
    return out;
  }

  function fire(el) {
    try {
      el.dispatchEvent(new Event('input', { bubbles: true }));
      el.dispatchEvent(new Event('change', { bubbles: true }));
    } catch (e) { /* sehr alte Browser */ }
  }

  // Füllt jedes Feld höchstens einmal — Felder, die das Kind schon angefasst
  // hat oder die schon gefüllt wurden, bleiben, wie sie sind. So lässt sich
  // die Funktion gefahrlos wiederholen, wenn die Seite später Felder nachbaut.
  function applyFields() {
    var saved = state.fields[FILE];
    if (!autoOn || !saved || typeof saved !== 'object') return;
    var list = fieldList();
    applying = true;
    try {
      for (var i = 0; i < list.length; i++) {
        var el = list[i].el;
        var key = list[i].key;
        if (!(key in saved) || touched[key]) continue;
        // Kästchen und Optionsfelder teilen sich einen Schlüssel: je Element merken.
        if (el.__hsApplied) continue;
        el.__hsApplied = true;
        var value = saved[key];
        var changed = false;
        if (el.type === 'checkbox') {
          var on = Array.isArray(value) ? value.indexOf(el.value) !== -1 : !!value;
          changed = el.checked !== on;
          el.checked = on;
        } else if (el.type === 'radio') {
          var pick = value !== null && el.value === String(value);
          changed = el.checked !== pick;
          el.checked = pick;
        } else if (el.tagName === 'SELECT' && el.multiple) {
          var wanted = Array.isArray(value) ? value : [];
          for (var o = 0; o < el.options.length; o++) {
            var sel = wanted.indexOf(el.options[o].value) !== -1;
            if (el.options[o].selected !== sel) changed = true;
            el.options[o].selected = sel;
          }
        } else if (value !== null && typeof value !== 'object') {
          changed = el.value !== String(value);
          el.value = String(value);
        }
        if (changed) fire(el);
      }
    } finally {
      applying = false;
    }
    if (READONLY) lockFields();
  }

  function onFieldEvent(e) {
    if (applying || replaying || !autoOn || READONLY) return;
    var el = e.target;
    if (!el || !el.tagName || !/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
    if (el.closest && el.closest('[data-hs-ignore]')) return;
    var key = keyOf(el);
    if (!key) return;
    el.__hsApplied = true;
    // Vor dem Laden nur merken — sonst überschriebe der Stand vom Server
    // gleich wieder, was das Kind schon getippt hat.
    if (!settled) { touched[key] = 1; return; }
    var next = collectFields();
    if (JSON.stringify(next) === JSON.stringify(state.fields[FILE] || null)) return;
    state.fields[FILE] = next;
    markDirty();
  }

  // Lehrkraft-Ansicht: Felder zeigen den Stand, lassen sich aber nicht ändern.
  function lockFields() {
    var list = fieldList();
    for (var i = 0; i < list.length; i++) {
      var el = list[i].el;
      var isText = el.tagName === 'TEXTAREA' ||
        (el.tagName === 'INPUT' && !/^(checkbox|radio|range|color)$/.test(el.type));
      if (isText) el.readOnly = true;
      else el.disabled = true;
    }
  }

  // Seiten bauen Felder oft erst später (nächste Station, nächste Frage).
  function watchLateFields() {
    if (!autoOn || !window.MutationObserver || !document.body) return;
    var queued = false;
    try {
      new MutationObserver(function () {
        if (queued || applying || replaying) return;
        queued = true;
        later(function () { queued = false; applyFields(); }, 200);
      }).observe(document.body, { childList: true, subtree: true });
    } catch (e) { /* ohne Beobachtung bleibt es beim einmaligen Füllen */ }
  }

  // --- Klicks mitschreiben ------------------------------------------------

  function textOf(el, max) {
    if (!el) return '';
    var raw = el.textContent;
    if ((raw === '' || raw === null || raw === undefined) && typeof el.value === 'string') raw = el.value;
    return String(raw || '').replace(/\s+/g, ' ').trim().slice(0, max);
  }
  function indexIn(parent, child) {
    var kids = parent.children;
    for (var i = 0; i < kids.length; i++) if (kids[i] === child) return i;
    return -1;
  }
  function cardOf(el) {
    var parent = el.parentElement;
    return parent ? (parent.parentElement || parent) : null;
  }

  // Was das Kind angeklickt hat — oder null, wenn der Klick nicht zählt.
  function clickTarget(e) {
    var t = e.target;
    if (!t || t.nodeType !== 1 || !t.closest) return null;
    if (t.closest('[data-hs-ignore]')) return null;
    // Formularfelder sichert die Feld-Stufe.
    if (t.closest('label, select, option, textarea')) return null;
    var input = t.closest('input');
    if (input && !/^(button|submit|reset|image)$/i.test(input.type || '')) return null;
    var c = t.closest('button, summary, [role="button"], [role="tab"], [role="option"], [onclick], input, a') || t;
    if (c.tagName === 'A') {
      var href = c.getAttribute('href');
      // Links, die die Seite verlassen, gehören nicht zum Stand.
      if (href && href.charAt(0) !== '#' && !/^javascript:/i.test(href)) return null;
    }
    if (c === document.body || c === document.documentElement) return null;
    return c;
  }

  function describe(el) {
    var x = textOf(el, 80);
    if (el.id) return { id: el.id, x: x };
    var parent = el.parentElement;
    if (!parent) return null;
    var anchor = parent;
    while (anchor && !anchor.id && anchor !== document.body) anchor = anchor.parentElement;
    if (!anchor) return null;
    var path = [];
    for (var node = parent; node !== anchor; node = node.parentElement) path.unshift(indexIn(node.parentElement, node));
    var same = 0;
    var kids = parent.children;
    for (var i = 0; i < kids.length && kids[i] !== el; i++) {
      if (kids[i].tagName === el.tagName && textOf(kids[i], 80) === x) same++;
    }
    return {
      a: anchor === document.body ? '' : anchor.id,
      p: path,
      t: el.tagName,
      x: x,
      n: same,
      i: indexIn(parent, el),
      c: textOf(cardOf(el), 60)
    };
  }

  function resolve(loc) {
    if (!loc || typeof loc !== 'object') return null;
    var found = null;
    if (loc.id !== undefined) {
      found = document.getElementById(loc.id);
    } else {
      var anchor = loc.a ? document.getElementById(loc.a) : document.body;
      if (!anchor) return null;
      var parent = anchor;
      var path = Array.isArray(loc.p) ? loc.p : [];
      for (var s = 0; s < path.length && parent; s++) parent = parent.children[path[s]] || null;
      if (parent) {
        var kids = parent.children;
        if (loc.x === '') {
          if (kids[loc.i] && kids[loc.i].tagName === loc.t) found = kids[loc.i];
        } else {
          var seen = 0;
          for (var i = 0; i < kids.length; i++) {
            if (kids[i].tagName !== loc.t || textOf(kids[i], 80) !== loc.x) continue;
            if (seen === loc.n) { found = kids[i]; break; }
            seen++;
          }
        }
      }
      // Weg führt ins Leere (Seite umgebaut, Karten anders sortiert): am
      // Text suchen, aber nur bei genau einem Treffer in der passenden Karte.
      if (!found && loc.x !== '') {
        var all = anchor.getElementsByTagName(loc.t);
        var hits = [];
        for (var k = 0; k < all.length && hits.length < 2; k++) {
          if (textOf(all[k], 80) === loc.x && textOf(cardOf(all[k]), 60) === loc.c) hits.push(all[k]);
        }
        if (hits.length === 1) found = hits[0];
      }
    }
    // Gesperrte Knöpfe gelten als „noch nicht da“.
    if (found && found.disabled) return null;
    return found;
  }

  function clickLog(create) {
    var log = state.clicks[FILE];
    if (!log || typeof log !== 'object' || !Array.isArray(log.locs) || !Array.isArray(log.seq)) {
      if (!create) return null;
      log = state.clicks[FILE] = { v: 1, locs: [], seq: [], dlg: [] };
    }
    if (!Array.isArray(log.dlg)) log.dlg = [];
    return log;
  }

  function recordingNow() {
    return clicksOn && !apiUsed && settled && !replaying && !READONLY;
  }

  function onClick(e) {
    if (!e.isTrusted || !recordingNow()) return;
    var el = clickTarget(e);
    if (!el) return;
    var loc = describe(el);
    if (!loc) return;
    var log = clickLog(true);
    if (log.seq.length >= MAX_CLICKS) {
      if (!limitHit) { limitHit = true; render(); }
      return;
    }
    var wanted = JSON.stringify(loc);
    var at = -1;
    for (var i = 0; i < log.locs.length; i++) {
      if (JSON.stringify(log.locs[i]) === wanted) { at = i; break; }
    }
    if (at === -1) { log.locs.push(loc); at = log.locs.length - 1; }
    log.seq.push(at);
    markDirty();
    // Lädt dieser Klick die Seite neu („Neu starten“), meldet sich
    // beforeunload gleich danach — in Chromium noch während der Klick
    // verarbeitet wird, in Safari einen Augenblick später. Siehe onUnloadStart.
    inUserClick = true;
    if (userClickTimer) cancel(userClickTimer);
    userClickTimer = later(function () { inUserClick = false; userClickTimer = null; }, 100);
  }
  // Nach der Sperre angemeldet: gesperrte Klicks kommen hier nie an.
  window.addEventListener('click', onClick, true);

  function recordDialog(answer) {
    if (!recordingNow()) return;
    var log = clickLog(true);
    if (log.dlg.length >= MAX_CLICKS) return;
    log.dlg.push(answer);
    markDirty();
  }

  // Die Seite verwaltet ihren Stand selbst: keine Klickfolge daneben.
  function useApi() {
    if (apiUsed) return;
    apiUsed = true;
    ready.then(function () {
      if (state.clicks[FILE]) {
        delete state.clicks[FILE];
        if (settled) markDirty();
      }
    });
  }

  // --- Klicks abspielen ---------------------------------------------------

  var replayFailed = false;

  // „Neu starten“-Knöpfe laden die Seite neu. Würde so ein Klick einfach
  // wieder abgespielt, lüde die Seite endlos. Drei Sicherungen:
  //  1. Beim Mitschreiben: meldet sich beforeunload unmittelbar nach einem
  //     Klick des Kindes, beginnt die Seite von vorn — Folge leeren.
  //  2. Beim Abspielen: dasselbe für einen abgespielten Klick; seine Nummer
  //     wandert in den sessionStorage, nach dem Neuladen wird bis dorthin
  //     gekürzt. Safari meldet das Neuladen erst im nächsten Durchlauf, deshalb
  //     wartet das Abspielen nach jedem Knopf beim ersten Mal kurz ab.
  //  3. Notbremse für Browser, die beforeunload erst später melden: lädt die
  //     Seite dreimal hintereinander direkt nach dem Abspielen neu, ohne dass
  //     jemand etwas angefasst hat, wird die Klickfolge dieser Datei verworfen.
  var inUserClick = false;
  var userClickTimer = null;
  var inReplayClick = false;
  var reloadSeen = false;
  var replayEndedAt = 0;
  var unloadNoted = false;

  function forgetClicks() {
    delete state.clicks[FILE];
    state.fields[FILE] = {};
  }

  function onUnloadStart() {
    if (inReplayClick) { reloadSeen = true; return; }
    if (inUserClick && !READONLY) {
      forgetClicks();
      dirty = true;
      revision++;
      writePending();
    }
  }
  function onUnload() {
    if (unloadNoted) return;
    unloadNoted = true;
    if (replayEndedAt && !userActed && now() - replayEndedAt < 1500) {
      ssSet(KEY_LOOP, String((parseInt(ssGet(KEY_LOOP), 10) || 0) + 1));
    } else {
      ssDel(KEY_LOOP);
    }
  }
  window.addEventListener('beforeunload', function () { onUnloadStart(); onUnload(); });
  window.addEventListener('pagehide', onUnload);

  // true = die Folge wurde gekürzt oder verworfen
  function dropReloadClicks(log) {
    if ((parseInt(ssGet(KEY_LOOP), 10) || 0) >= 3) {
      ssDel(KEY_LOOP);
      ssDel(KEY_REPLAY);
      forgetClicks();
      if (!READONLY) markDirty();
      return true;
    }
    var raw = ssGet(KEY_REPLAY);
    if (raw === null) return false;
    ssDel(KEY_REPLAY);
    var at = parseInt(raw, 10);
    if (!(at >= 0)) return false;
    log.seq.splice(0, at + 1);
    log.dlg = [];
    state.fields[FILE] = {};
    if (!READONLY) markDirty();
    return true;
  }

  function replay() {
    var log = clickLog(false);
    if (!log || !log.seq.length) { ssDel(KEY_REPLAY); ssDel(KEY_LOOP); return Promise.resolve(true); }
    if (!clicksOn || apiUsed) {
      delete state.clicks[FILE];
      ssDel(KEY_REPLAY);
      return Promise.resolve(true);
    }
    dropReloadClicks(log);
    log = clickLog(false);
    if (!log || !log.seq.length) return Promise.resolve(true);

    replaying = true;
    dlgQueue = log.dlg.slice();
    var veil = later(showVeil, 300);
    var started = now();
    var i = 0;
    var harmless = {};

    return new Promise(function (done) {
      function finish(ok) {
        replaying = false;
        cancel(veil);
        hideVeil();
        if (i > 0) { replayEndedAt = now(); userActed = false; }
        if (!ok) {
          // Nur behalten, was geklappt hat — sonst wüchse ein Stand weiter,
          // der sich nie wieder herstellen lässt.
          replayFailed = true;
          log.seq.length = i;
          log.dlg = log.dlg.slice(0, Math.max(0, log.dlg.length - dlgQueue.length));
          if (!READONLY) markDirty();
        }
        done(ok);
      }
      function step() {
        var waitFrom = now();
        (function attempt() {
          if (i >= log.seq.length) return finish(true);
          if (now() - started > TOTAL_MS) return finish(false);
          var el = resolve(log.locs[log.seq[i]]);
          if (!el) {
            // Vielleicht wartet die Seite noch auf etwas: vorspulen, dann kurz warten.
            if (flushTimers()) return attempt();
            if (now() - waitFrom > STEP_MS) return finish(false);
            later(attempt, 50);
            return;
          }
          var which = log.seq[i];
          reloadSeen = false;
          inReplayClick = true;
          try { el.click(); } catch (e) { /* Fehler der Seite */ }
          var go = function () {
            inReplayClick = false;
            if (reloadSeen) {
              // Dieser Klick lädt die Seite neu: Nummer merken, stehen bleiben.
              ssSet(KEY_REPLAY, String(i));
              // Kommt das Neuladen doch nicht (die Seite fragt nach), weitermachen.
              later(function () { ssDel(KEY_REPLAY); i++; finish(false); }, 4000);
              return;
            }
            harmless[which] = 1;
            i++;
            flushTimers();
            // Zwischendurch dem Browser Luft lassen (und den Aufrufstapel leeren).
            if (i % 40 === 0) later(step, 0); else step();
          };
          // Jeden Knopf beim ersten Mal kurz abwarten: ein Neuladen meldet
          // Safari erst im nächsten Durchlauf. Danach gilt er als harmlos.
          if (reloadSeen || harmless[which]) go(); else later(go, 5);
        })();
      }
      step();
    });
  }

  // --- Anzeige (Shadow-DOM) -----------------------------------------------

  var root = null;
  var panelOpen = false;
  var panelMessage = '';
  var veilHost = null;

  var STATUS_TEXT = {
    idle: 'Noch nichts gespeichert',
    saving: 'Speichert …',
    saved: 'Gespeichert',
    local: 'Nur auf diesem Gerät gespeichert',
    offline: 'Keine Verbindung – wird später gespeichert',
    toobig: 'Zu viel Inhalt – nur auf diesem Gerät gespeichert',
    nosave: 'Diese Seite kann nicht speichern',
    limit: 'Zu viele Schritte – ab hier wird nicht mehr gespeichert'
  };

  var CSS = [
    ':host{all:initial}',
    '*{box-sizing:border-box;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}',
    '.wrap{position:fixed;right:12px;bottom:12px;z-index:2147483000;font-size:14px;line-height:1.4;color:#1f2933}',
    '.pill{display:flex;align-items:center;gap:6px;margin-left:auto;padding:6px 12px;border:1px solid #c5ccd3;',
    'border-radius:999px;background:#fff;color:#1f2933;font-size:13px;cursor:pointer;box-shadow:0 1px 4px rgba(0,0,0,.18)}',
    '.pill:focus-visible,button:focus-visible,input:focus-visible{outline:2px solid #0b5ed7;outline-offset:2px}',
    '.dot{width:9px;height:9px;border-radius:50%;background:#8a94a0;flex:none}',
    '.dot.saved{background:#198754}.dot.saving{background:#e0a800}',
    '.dot.local,.dot.offline,.dot.toobig,.dot.limit,.dot.nosave{background:#dc3545}',
    '.panel{width:min(320px,calc(100vw - 24px));margin-bottom:8px;padding:14px;border:1px solid #c5ccd3;border-radius:10px;',
    'background:#fff;box-shadow:0 4px 18px rgba(0,0,0,.22);max-height:calc(100vh - 80px);overflow:auto}',
    '.panel h2{margin:0 0 6px;font-size:15px;font-weight:600}',
    '.panel p{margin:0 0 8px}',
    '.code{display:block;margin:4px 0 8px;padding:8px;border-radius:6px;background:#f1f3f5;font:600 22px/1.2 ui-monospace,Consolas,monospace;',
    'letter-spacing:2px;text-align:center;user-select:all}',
    '.row{display:flex;gap:6px;margin-bottom:8px}',
    'input{flex:1;min-width:0;padding:6px 8px;border:1px solid #8a94a0;border-radius:6px;font:inherit;text-transform:uppercase}',
    'button.btn{padding:6px 10px;border:1px solid #0b5ed7;border-radius:6px;background:#0b5ed7;color:#fff;font:inherit;cursor:pointer}',
    'button.btn.plain{background:#fff;color:#0b5ed7}',
    'button.link{padding:0;border:0;background:none;color:#b02a37;font:inherit;font-size:12.5px;text-decoration:underline;cursor:pointer}',
    '.note{font-size:12.5px;color:#52606d}',
    '.msg{font-size:13px;color:#b02a37;min-height:1em}',
    '@media print{.wrap{display:none}}'
  ].join('');

  function el(name, attrs, text) {
    var node = document.createElement(name);
    for (var k in attrs || {}) node.setAttribute(k, attrs[k]);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  // „Dein Stand wird geladen …“ über der Seite, solange abgespielt wird.
  function showVeil() {
    if (veilHost || !document.body) return;
    try {
      veilHost = document.createElement('div');
      veilHost.setAttribute('data-hs-ignore', '');
      var shadow = veilHost.attachShadow ? veilHost.attachShadow({ mode: 'open' }) : veilHost;
      shadow.appendChild(el('style', {}, ':host{all:initial}.veil{position:fixed;top:0;right:0;bottom:0;left:0;z-index:2147483001;'
        + 'display:flex;align-items:center;justify-content:center;background:rgba(255,255,255,.72)}'
        + '.box{padding:14px 20px;border:1px solid #c5ccd3;border-radius:10px;background:#fff;color:#1f2933;'
        + 'font:15px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;box-shadow:0 4px 18px rgba(0,0,0,.22)}'));
      var veil = el('div', { 'class': 'veil', role: 'status' });
      veil.appendChild(el('div', { 'class': 'box' }, 'Dein Stand wird geladen …'));
      shadow.appendChild(veil);
      document.body.appendChild(veilHost);
    } catch (e) { veilHost = null; }
  }
  function hideVeil() {
    if (veilHost && veilHost.parentNode) veilHost.parentNode.removeChild(veilHost);
    veilHost = null;
  }

  function personalLink() {
    return window.location.origin + window.location.pathname + window.location.search + '#hs=' + code;
  }

  function useCode(input) {
    var wanted = normalizeCode(input.value);
    if (!wanted) { panelMessage = 'Der Code hat 8 Zeichen, zum Beispiel K7MQ-4XTP.'; render(); return; }
    if (wanted === code) { panelMessage = 'Das ist schon dein Code.'; render(); return; }
    call('GET', '/state', undefined, wanted).then(function (res) {
      if (res.ok) {
        if (dirty || code) {
          if (!realConfirm.call(window, 'Deine Eingaben auf diesem Gerät werden durch den gespeicherten Stand ersetzt. Weiter?')) return;
        }
        lsSet(KEY_CODE, wanted);
        lsDel(KEY_PENDING);
        // Den Würfel des gespeicherten Stands gleich mitnehmen — spart ein zweites Neuladen.
        var theirs = parseSeed(res.data && res.data.state && res.data.state.seed !== undefined ? res.data.state.seed : null);
        if (theirs !== null) lsSet(KEY_SEED, String(theirs));
        dirty = false;
        window.location.reload();
      } else if (res.status === 429) {
        panelMessage = 'Zu viele Versuche. Warte ein paar Minuten.';
        render();
      } else if (res.status === 404) {
        panelMessage = 'Diesen Code gibt es nicht.';
        render();
      } else {
        panelMessage = 'Das hat gerade nicht geklappt. Versuch es gleich noch einmal.';
        render();
      }
    });
  }

  // Stand leeren, neu würfeln, Code behalten.
  function startOver() {
    if (!realConfirm.call(window, 'Wirklich von vorn beginnen? Alles, was du auf dieser Seite eingegeben hast, wird gelöscht.')) return;
    var fresh = newSeed();
    lsSet(KEY_SEED, String(fresh));
    state = { v: 1, seed: fresh, fields: {}, clicks: {}, app: null };
    ssDel(KEY_REPLAY);
    if (saveTimer) { cancel(saveTimer); saveTimer = null; }
    blocking = true;
    var go = function () { lsDel(KEY_PENDING); window.location.reload(); };
    if (!code) { go(); return; }
    dirty = true;
    revision++;
    writePending();
    // Ob das Senden klappt oder nicht: der leere Stand liegt in hs:pending
    // und gewinnt beim nächsten Laden.
    flush(false).then(function (saved) { if (saved) go(); else window.location.reload(); });
  }

  function buildPanel() {
    var panel = el('div', { 'class': 'panel', role: 'dialog', 'aria-label': 'Gespeicherte Eingaben' });
    panel.appendChild(el('h2', {}, 'Deine Eingaben werden gespeichert'));
    if (code) {
      panel.appendChild(el('p', {}, 'Dein Code:'));
      panel.appendChild(el('span', { 'class': 'code' }, prettyCode(code)));
      panel.appendChild(el('p', {}, 'Schreib ihn dir auf. Damit kannst du auf einem anderen Gerät weitermachen.'));
      var copy = el('button', { 'class': 'btn plain', type: 'button' }, 'Persönlichen Link kopieren');
      copy.addEventListener('click', function () {
        var link = personalLink();
        var done = function () { panelMessage = 'Link kopiert.'; render(); };
        var fallback = function () { realPrompt.call(window, 'Dein persönlicher Link:', link); };
        if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(link).then(done, fallback);
        else fallback();
      });
      var copyRow = el('div', { 'class': 'row' });
      copyRow.appendChild(copy);
      panel.appendChild(copyRow);
    } else {
      panel.appendChild(el('p', {}, 'Sobald du etwas eingibst, bekommst du einen Code. Damit kannst du auf einem anderen Gerät weitermachen.'));
    }
    panel.appendChild(el('p', {}, code ? 'Anderen Code verwenden:' : 'Du hast schon einen Code?'));
    var row = el('div', { 'class': 'row' });
    var input = el('input', { type: 'text', maxlength: '12', autocomplete: 'off', autocapitalize: 'characters',
      spellcheck: 'false', placeholder: 'K7MQ-4XTP', 'aria-label': 'Code eingeben' });
    var go = el('button', { 'class': 'btn', type: 'button' }, 'Übernehmen');
    go.addEventListener('click', function () { useCode(input); });
    input.addEventListener('keydown', function (e) { if (e.key === 'Enter') { e.preventDefault(); useCode(input); } });
    row.appendChild(input);
    row.appendChild(go);
    panel.appendChild(row);
    panel.appendChild(el('div', { 'class': 'msg', role: 'status' }, panelMessage));
    panel.appendChild(el('p', { 'class': 'note' }, MODE === 'collect'
      ? 'Deine Lehrerin oder dein Lehrer kann deine Eingaben sehen.'
      : 'Deine Lehrerin oder dein Lehrer sieht deine Eingaben nicht.'));
    if (!storageOk) {
      panel.appendChild(el('p', { 'class': 'note' }, 'Dieser Browser merkt sich den Code hier nicht. Benutze deinen persönlichen Link.'));
    }
    var again = el('button', { 'class': 'link', type: 'button' }, 'Von vorn beginnen');
    again.addEventListener('click', startOver);
    panel.appendChild(again);
    return panel;
  }

  function render() {
    if (!root || READONLY) return;
    try {
      while (root.lastChild && root.lastChild.nodeName !== 'STYLE') root.removeChild(root.lastChild);
      var shown = limitHit ? 'limit' : status;
      var wrap = el('div', { 'class': 'wrap' });
      if (panelOpen) wrap.appendChild(buildPanel());
      var pill = el('button', { 'class': 'pill', type: 'button', 'aria-expanded': panelOpen ? 'true' : 'false',
        'aria-label': 'Gespeicherte Eingaben: ' + STATUS_TEXT[shown] });
      pill.appendChild(el('span', { 'class': 'dot ' + shown }));
      pill.appendChild(el('span', {}, STATUS_TEXT[shown]));
      pill.addEventListener('click', function () { panelOpen = !panelOpen; panelMessage = ''; render(); });
      wrap.appendChild(pill);
      root.appendChild(wrap);
    } catch (e) { /* Anzeige ist nie kritisch */ }
  }

  function openPanel(message) {
    panelOpen = true;
    panelMessage = message || '';
    render();
  }

  // Lehrkraft-Ansicht: Leiste über der Seite statt der Marke.
  function mountViewBar() {
    if (!READONLY || host || !document.body) return;
    try {
      var parts = ['Ansicht für die Lehrkraft'];
      if (viewInfo) {
        parts.push('Code ' + prettyCode(viewInfo.code));
        if (viewInfo.updated_at) parts.push('zuletzt geändert ' + new Date(viewInfo.updated_at).toLocaleString('de-DE'));
        if (viewInfo.submitted_at) parts.push('abgegeben ' + new Date(viewInfo.submitted_at).toLocaleString('de-DE'));
        if (viewInfo.page_version && viewInfo.active_version && viewInfo.page_version !== viewInfo.active_version) {
          parts.push('gespeichert mit Version ' + viewInfo.page_version + ', angezeigt wird Version ' + viewInfo.active_version);
        }
        if (replayFailed) parts.push('ein Teil des Stands ließ sich nicht wiederherstellen');
      } else {
        parts.push('Der Stand konnte nicht geladen werden.');
      }
      host = document.createElement('div');
      host.setAttribute('data-hs-ignore', '');
      host.style.cssText = 'position:sticky;top:0;z-index:2147483000;display:block';
      root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;
      root.appendChild(el('style', {}, ':host{all:initial}.bar{padding:8px 14px;background:#fff3cd;color:#3d2f00;'
        + 'border-bottom:1px solid #e0c36a;font:14px/1.4 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}'
        + '@media print{.bar{position:static}}'));
      root.appendChild(el('div', { 'class': 'bar', role: 'status' }, parts.join(' · ')));
      document.body.insertBefore(host, document.body.firstChild);
    } catch (e) { host = null; root = null; }
  }

  function mountBadge() {
    if (READONLY || host || !document.body) return;
    try {
      host = document.createElement('div');
      host.setAttribute('data-hs-ignore', '');
      root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;
      root.appendChild(el('style', {}, CSS));
      document.body.appendChild(host);
      render();
    } catch (e) { host = null; root = null; }
  }

  // --- Start --------------------------------------------------------------

  function metaOff(name) {
    var meta = document.querySelector('meta[name="' + name + '"]');
    return !!(meta && (meta.getAttribute('content') || '').toLowerCase() === 'off');
  }

  // Stand ist da und die Seite steht: Felder füllen → Klicks abspielen →
  // Felder noch einmal (für solche, die erst durch Klicks entstehen).
  function restore() {
    if (halted) return;
    applyFields();
    Promise.resolve().then(replay).catch(function () { replaying = false; hideVeil(); return false; }).then(function () {
      applyFields();
      trackTimers = false;
      pendingTimers = {};
      settled = true;
      if (READONLY) {
        // Sperre bleibt: die Lehrkraft sieht den Stand, ändert ihn aber nicht.
        mountViewBar();
        markReady();
        watchLateFields();
        return;
      }
      blocking = false;
      markReady();
      if (Object.keys(touched).length && autoOn) {
        state.fields[FILE] = collectFields();
        markDirty();
      }
      watchLateFields();
      if (replayFailed) {
        openPanel('Ein Teil deines Stands konnte nicht wiederhergestellt werden.');
      } else if (!clicksOn && !apiUsed && status === 'idle' && !fieldList().length) {
        setStatus('nosave');
      }
    });
  }

  // Von außen erkennbar (Browser-Test): der Stand steht, die Seite ist bedienbar.
  function markReady() {
    try { if (host) host.setAttribute('data-hs-ready', ''); } catch (e) { /* nur ein Merkmal */ }
  }

  function onDomReady() {
    if (!READONLY) mountBadge();
    autoOn = !metaOff('htmlshare-auto');
    if (metaOff('htmlshare-clicks')) clicksOn = false;
    if (code && !READONLY) later(function () { if (blocking && !settled) showVeilWhileLoading(); }, 300);
    // Erst nach den eigenen Start-Routinen der Seite (ihre Listener auf
    // DOMContentLoaded laufen nach diesem hier).
    ready.then(function () { later(restore, 0); });
    if (!READONLY) {
      document.addEventListener('input', onFieldEvent, true);
      document.addEventListener('change', onFieldEvent, true);
    }
  }
  // Langsames Netz: schon während der Stand lädt zeigen, warum nichts reagiert.
  function showVeilWhileLoading() {
    if (replaying) return;
    showVeil();
    var wait = function () {
      if (replaying) return;            // ab hier kümmert sich replay() darum
      if (settled || !blocking) { hideVeil(); return; }
      later(wait, 100);
    };
    wait();
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', onDomReady);
  else onDomReady();

  // Beim Verlassen sofort senden; was nicht mehr ankommt, liegt in
  // hs:pending und wird beim nächsten Öffnen nachgereicht.
  function onLeave() {
    if (!dirty || READONLY) return;
    writePending();
    if (saveTimer) { cancel(saveTimer); saveTimer = null; }
    flush(true);
  }
  window.addEventListener('pagehide', onLeave);
  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'hidden') onLeave();
  });

  // --- Öffentliche Schnittstelle ------------------------------------------

  window.HTMLShare = {
    /** Promise<object|null> — was die Seite zuletzt an save() übergeben hat. */
    load: function () {
      useApi();
      return ready.then(function () { return clone(state.app); });
    },
    /** Merkt den Stand vor und sendet gebündelt. Promise<boolean>: auf dem Server angekommen? */
    save: function (value) {
      useApi();
      var copy;
      try { copy = clone(value); }
      catch (e) { return Promise.reject(new TypeError('HTMLShare.save: Der Stand muss sich als JSON speichern lassen.')); }
      return ready.then(function () {
        if (READONLY) return false;
        state.app = copy;
        markDirty();
        return new Promise(function (resolve) { waiters.push(resolve); });
      });
    },
    /** Meldet „abgegeben“, optional mit Ergebnis. Promise<boolean>. */
    submit: function (result) {
      var body = {};
      if (result && typeof result.score === 'number') body.score = result.score;
      if (result && typeof result.max === 'number') body.max = result.max;
      return ready.then(function () {
        if (READONLY) return false;
        if (saveTimer) { cancel(saveTimer); saveTimer = null; }
        dirty = true;  // auch ohne Änderung: sorgt dafür, dass es einen Code gibt
        return flush(false);
      }).then(function (saved) {
        if (!saved || !code) return false;
        return call('POST', '/submit', body, code).then(function (res) { return res.ok; });
      });
    },
    get code() { return code; },
    get mode() { return MODE; },
    get readOnly() { return READONLY; }
  };
})();
