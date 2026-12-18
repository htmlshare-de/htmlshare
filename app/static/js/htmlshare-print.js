/* HTMLShare: „Als PDF speichern“ für Schüler:innen.
 *
 * Wird von der App beim Ausliefern einer Seite eingefügt, wenn die Lehrkraft
 * den Knopf für diese Seite eingeschaltet hat (services/page_pdf.py). Auf den
 * iPads der Schule ist AirPrint gesperrt: Es gibt keinen Druckdialog und
 * damit auch kein „Als PDF speichern“ des Browsers. Dieses Skript baut die
 * PDF deshalb selbst — im Gerät, aus dem aktuellen Zustand der Seite
 * einschließlich der Eingaben. Es geht nichts an den Server.
 *
 * Läuft in fremdem HTML und darf dort nichts stören: Anzeige im Shadow-DOM,
 * ein globaler Name (`HTMLSharePrint`, von der Seite gesetzt, nicht von
 * hier), Fehler werden geschluckt.
 *
 * Was aufs Blatt kommt, in dieser Reihenfolge:
 *   1. window.HTMLSharePrint()  — die Seite baut ihre Druckfassung selbst
 *      und gibt ein Element zurück (auch ein Promise ist erlaubt). Der Weg
 *      für Seiten, deren Zustand nur im Skript steckt (Quiz mit Knöpfen).
 *   2. [data-hs-print]          — fertiges Element in der Seite
 *   3. document.body            — das sichtbare Dokument; Feldwerte stehen
 *      im DOM, also sind die Eingaben dabei
 * [data-hs-ignore] bleibt immer draußen (die Marken beider HTMLShare-
 * Skripte). Passwortfelder zeigt SnapDOM so maskiert, wie der Browser sie
 * zeigt.
 *
 * Reines @media print der Seite hilft nicht: Der Rasterer sieht die
 * Bildschirm-Stile. Eine Druckfassung muss ein Element sein (Weg 1 oder 2).
 *
 * Bibliotheken (selbst gehostet) werden erst beim Klick geladen:
 *   SnapDOM (MIT)  DOM → Bild, liefert zugeschnittene Teilbilder
 *   jsPDF (MIT)    Bilder → A4-PDF
 *
 * Zwei Schritte, mit Absicht: Das Rendern dauert Sekunden, danach ist die
 * Nutzergeste verbraucht und iOS lehnt navigator.share() ab. Deshalb erst
 * rendern, dann im Panel „Teilen“ bzw. „Herunterladen“ anbieten.
 *
 */
(function () {
  'use strict';
  if (window.__hsPrintLoaded) return;
  window.__hsPrintLoaded = true;

  var tag = document.currentScript;
  // Die Marke „Eingaben gespeichert“ sitzt unten rechts; ist sie da, rückt
  // dieser Knopf darüber. Die App weiß das beim Ausliefern (data-hs-stack).
  var STACK = !!(tag && tag.getAttribute('data-hs-stack'));
  var SRC = (tag && tag.src) || '/static/js/htmlshare-print.js';

  var LIB_SNAPDOM = new URL('../vendor/snapdom/snapdom.js', SRC).href;
  var LIB_JSPDF = new URL('../vendor/jspdf/jspdf.umd.min.js', SRC).href;

  // A4 hochkant mit 10 mm Rand.
  var PAGE_MM = { w: 210, h: 297 };
  var MARGIN_MM = 10;
  var BOX_MM = { w: PAGE_MM.w - 2 * MARGIN_MM, h: PAGE_MM.h - 2 * MARGIN_MM };
  // 190 mm bei 96 dpi — die Breite, auf die eine eigene Druckfassung
  // gelegt wird, damit Schriftgrößen der Druckgröße entsprechen.
  var SHEET_PX = 718;
  var SCALE = 2;          // Bildpunkte je CSS-Pixel — lesbar, aber handlich
  var QUALITY = 0.95;     // JPEG; PNG wäre für ein Arbeitsblatt zu groß
  var MAX_SHEETS = 30;    // Notbremse gegen endlos lange Seiten

  var busy = false;
  var result = null;      // { blob, url, name, sheets }
  var message = '';
  var host = null, root = null, panelOpen = false;

  // --- Kleinkram ----------------------------------------------------------

  function el(name, attrs, text) {
    var node = document.createElement(name);
    for (var k in attrs || {}) node.setAttribute(k, attrs[k]);
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.src = src;
      s.async = true;
      s.setAttribute('data-hs-ignore', '');
      s.onload = function () { resolve(); };
      s.onerror = function () { reject(new Error('Laden fehlgeschlagen: ' + src)); };
      (document.head || document.documentElement).appendChild(s);
    });
  }

  function fileName() {
    var raw = (document.title || 'Seite').replace(/\s+/g, ' ').trim();
    raw = raw.replace(/[^\wÄÖÜäöüß \-]+/g, '').replace(/\s/g, '-').slice(0, 60);
    var d = new Date();
    var stamp = d.getFullYear() + '-'
      + String(d.getMonth() + 1).padStart(2, '0') + '-'
      + String(d.getDate()).padStart(2, '0');
    return (raw || 'Seite') + '_' + stamp + '.pdf';
  }

  function prettySize(bytes) {
    if (bytes < 1024 * 1024) return Math.max(1, Math.round(bytes / 1024)) + ' KB';
    return (bytes / (1024 * 1024)).toFixed(1).replace('.', ',') + ' MB';
  }

  // --- Was aufs Blatt kommt ----------------------------------------------

  function printTarget() {
    if (typeof window.HTMLSharePrint === 'function') {
      // Die Seite baut ihre Druckfassung selbst. Fehler dort dürfen den
      // Knopf nicht verlieren — dann eben das sichtbare Dokument.
      try {
        return Promise.resolve(window.HTMLSharePrint()).then(function (node) {
          return (node && node.nodeType === 1) ? node : fallbackTarget();
        }, fallbackTarget);
      } catch (e) { /* unten weiter */ }
    }
    return Promise.resolve(fallbackTarget());
  }

  function fallbackTarget() {
    return document.querySelector('[data-hs-print]') || document.body;
  }

  /* Eine Druckfassung ist oft versteckt (display:none) oder wird beim Klick
   * frisch gebaut und hängt noch nicht im Dokument. Beides hat kein Layout,
   * und ohne Layout gibt es kein Bild. Also kurz anhängen und sichtbar
   * machen — abseits des Sichtfelds, damit nichts aufblitzt — und danach
   * alles zurückdrehen. Gibt die Aufräum-Funktion zurück.
   */
  function prepare(node) {
    if (!node || node === document.body || node === document.documentElement) {
      return function () {};
    }
    var style = node.getAttribute('style');
    var added = false;
    try {
      if (!node.isConnected) {
        document.body.appendChild(node);
        added = true;
      }
      var cs = window.getComputedStyle(node);
      var hidden = cs.display === 'none' || cs.visibility === 'hidden';
      if (hidden || added) {
        node.style.display = cs.display === 'none' ? 'block' : cs.display;
        node.style.visibility = 'visible';
        node.style.position = 'absolute';
        node.style.left = '-10000px';
        node.style.top = '0';
        node.style.zIndex = '-1';
        var width = parseFloat(cs.width);
        if (!width || width < 2) node.style.width = SHEET_PX + 'px';
      }
    } catch (e) { /* dann eben ohne */ }
    return function () {
      try {
        if (style === null) node.removeAttribute('style');
        else node.setAttribute('style', style);
        if (added && node.parentNode === document.body) document.body.removeChild(node);
      } catch (e) {}
    };
  }

  // --- PDF bauen ----------------------------------------------------------

  function build() {
    var sheets = 0;
    return (document.fonts && document.fonts.ready ? document.fonts.ready : Promise.resolve())
      .catch(function () {})
      .then(function () {
        return Promise.all([
          window.snapdom ? null : loadScript(LIB_SNAPDOM),
          (window.jspdf && window.jspdf.jsPDF) ? null : loadScript(LIB_JSPDF)
        ]);
      })
      .then(printTarget)
      .then(function (node) {
        var done = prepare(node);
        return window.snapdom(node, {
          exclude: '[data-hs-ignore]',
          excludeMode: 'remove',
          backgroundColor: '#ffffff',
          dpr: 1,
          embedFonts: 'auto'
        }).then(function (capture) {
          // Das Bild steht, die Seite darf zurück in ihren Zustand — die
          // Blätter werden aus dem fertigen Abbild geschnitten.
          done();
          return capture;
        }, function (err) {
          done();
          throw err;
        });
      })
      .then(function (capture) {
        var meta = capture.meta;
        var width = meta.w0;
        var total = meta.h0;
        if (!width || !total) throw new Error('Die Seite ist leer.');
        // Ein Blatt fasst so viele CSS-Pixel Höhe, wie 277 mm bei dieser
        // Breite entsprechen.
        var sheetPx = Math.max(1, Math.floor(width * BOX_MM.h / BOX_MM.w));
        var doc = new window.jspdf.jsPDF({
          unit: 'mm', format: 'a4', orientation: 'portrait', compress: true
        });

        var offsets = [];
        for (var y = 0; y < total && offsets.length < MAX_SHEETS; y += sheetPx) {
          offsets.push(y);
        }

        return offsets.reduce(function (chain, y, index) {
          return chain.then(function () {
            var height = Math.min(sheetPx, total - y);
            setMessage('Blatt ' + (index + 1) + ' von ' + offsets.length + ' …');
            return capture.toCanvas({
              crop: {
                x: meta.contentX,
                y: meta.contentY + y,
                width: width,
                height: height
              },
              scale: SCALE,
              dpr: 1
            });
          }).then(function (canvas) {
            if (index > 0) doc.addPage();
            doc.addImage(
              canvas.toDataURL('image/jpeg', QUALITY),
              'JPEG',
              MARGIN_MM,
              MARGIN_MM,
              BOX_MM.w,
              // Seitenverhältnis des Teilbilds beibehalten
              Math.min(BOX_MM.h, (canvas.height / canvas.width) * BOX_MM.w)
            );
            sheets = index + 1;
          });
        }, Promise.resolve()).then(function () {
          var cut = offsets.length >= MAX_SHEETS && offsets[offsets.length - 1] + sheetPx < total;
          return { blob: doc.output('blob'), sheets: sheets, cut: cut };
        });
      });
  }

  // --- Anzeige ------------------------------------------------------------

  function setMessage(text) {
    message = text || '';
    render();
  }

  function start() {
    if (busy) return;
    busy = true;
    panelOpen = true;
    dropResult();
    setMessage('Wird erstellt …');
    build().then(function (made) {
      result = {
        blob: made.blob,
        url: URL.createObjectURL(made.blob),
        name: fileName(),
        sheets: made.sheets
      };
      busy = false;
      setMessage(
        (made.sheets === 1 ? 'Ein Blatt' : made.sheets + ' Blätter')
        + ' · ' + prettySize(made.blob.size)
        + (made.cut ? ' · die Seite ist länger als ' + MAX_SHEETS + ' Blätter' : '')
      );
    }, function (err) {
      busy = false;
      setMessage('Hat nicht geklappt. ' + ((err && err.message) || ''));
    });
  }

  function dropResult() {
    if (result && result.url) {
      try { URL.revokeObjectURL(result.url); } catch (e) {}
    }
    result = null;
  }

  function share() {
    if (!result) return;
    try {
      var file = new File([result.blob], result.name, { type: 'application/pdf' });
      if (navigator.canShare && navigator.canShare({ files: [file] })) {
        navigator.share({ files: [file], title: document.title || result.name })
          .catch(function () { /* abgebrochen ist kein Fehler */ });
        return;
      }
    } catch (e) { /* unten herunterladen */ }
    download();
  }

  function download() {
    if (!result) return;
    var a = el('a', { href: result.url, download: result.name, 'data-hs-ignore': '' });
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  }

  var CSS = [
    ':host{all:initial}',
    '*{box-sizing:border-box;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}',
    '.wrap{position:fixed;right:12px;bottom:' + (STACK ? '56px' : '12px') + ';z-index:2147483000;',
    'display:flex;flex-direction:column;align-items:flex-end;gap:8px;font-size:14px;line-height:1.4;color:#1f2933}',
    '.pill{display:flex;align-items:center;gap:6px;padding:6px 12px;border:1px solid #c5ccd3;border-radius:999px;',
    'background:#fff;color:#1f2933;font-size:13px;cursor:pointer;box-shadow:0 1px 4px rgba(0,0,0,.18)}',
    '.pill[disabled]{cursor:default;opacity:.75}',
    '.pill:focus-visible,button:focus-visible{outline:2px solid #0b5ed7;outline-offset:2px}',
    '.panel{width:min(300px,calc(100vw - 24px));padding:12px 14px;border:1px solid #c5ccd3;border-radius:10px;',
    'background:#fff;box-shadow:0 4px 18px rgba(0,0,0,.22)}',
    '.panel h2{margin:0 0 6px;font-size:15px;font-weight:600}',
    '.panel p{margin:0 0 8px}',
    '.row{display:flex;flex-wrap:wrap;gap:6px}',
    'button.btn{padding:6px 10px;border:1px solid #0b5ed7;border-radius:6px;background:#0b5ed7;color:#fff;',
    'font:inherit;font-size:13px;cursor:pointer}',
    'button.btn.plain{background:#fff;color:#0b5ed7}',
    '.note{font-size:12.5px;color:#52606d}',
    '@media print{.wrap{display:none}}'
  ].join('');

  function buildPanel() {
    var panel = el('div', { 'class': 'panel', role: 'dialog', 'aria-label': 'Als PDF speichern' });
    panel.appendChild(el('h2', {}, busy ? 'PDF wird erstellt' : (result ? 'PDF ist fertig' : 'Als PDF speichern')));
    if (message) panel.appendChild(el('p', {}, message));
    if (result) {
      var row = el('div', { 'class': 'row' });
      if (navigator.share) {
        var shareBtn = el('button', { 'class': 'btn', type: 'button' }, 'Teilen / in App öffnen');
        shareBtn.addEventListener('click', share);
        row.appendChild(shareBtn);
      }
      var dl = el('button', { 'class': 'btn' + (navigator.share ? ' plain' : ''), type: 'button' }, 'Herunterladen');
      dl.addEventListener('click', download);
      row.appendChild(dl);
      panel.appendChild(row);
      panel.appendChild(el('p', { 'class': 'note' }, 'Deine Eingaben sind auf dem Blatt. Die PDF ist nur auf diesem Gerät.'));
    } else if (!busy) {
      var go = el('button', { 'class': 'btn', type: 'button' }, 'PDF erstellen');
      go.addEventListener('click', start);
      panel.appendChild(go);
      panel.appendChild(el('p', { 'class': 'note' }, 'Mit allem, was du eingetragen hast.'));
    }
    return panel;
  }

  function render() {
    if (!root) return;
    try {
      while (root.lastChild && root.lastChild.nodeName !== 'STYLE') root.removeChild(root.lastChild);
      var wrap = el('div', { 'class': 'wrap' });
      if (panelOpen) wrap.appendChild(buildPanel());
      var pill = el('button', {
        'class': 'pill', type: 'button',
        'aria-expanded': panelOpen ? 'true' : 'false',
        'aria-label': 'Als PDF speichern'
      });
      if (busy) pill.setAttribute('disabled', '');
      pill.appendChild(el('span', {}, busy ? 'PDF …' : 'PDF'));
      pill.addEventListener('click', function () {
        if (busy) return;
        panelOpen = !panelOpen;
        if (panelOpen && !result) { start(); return; }
        render();
      });
      wrap.appendChild(pill);
      root.appendChild(wrap);
    } catch (e) { /* Anzeige ist nie kritisch */ }
  }

  function mount() {
    if (host || !document.body) return;
    try {
      host = document.createElement('div');
      host.setAttribute('data-hs-ignore', '');
      root = host.attachShadow ? host.attachShadow({ mode: 'open' }) : host;
      root.appendChild(el('style', {}, CSS));
      document.body.appendChild(host);
      render();
    } catch (e) { host = null; root = null; }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', mount);
  } else {
    mount();
  }
})();
