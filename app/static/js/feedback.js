/* Feedback-Knopf.
 *
 * Touch zuerst: Die meisten nutzen Safari auf dem iPad.
 * - Bilder: Auswahl (Fotos/Kamera/Dateien), Einfügen, Hineinziehen. Vor dem
 *   Hochladen auf höchstens 2000 px als JPEG verkleinert (auch HEIC vom iPad).
 * - Sprachnachricht: Tippen startet, Tippen stoppt. Safari nimmt audio/mp4
 *   auf, Chrome und Firefox audio/webm. Höchstens 3 Minuten.
 * - Senden über XMLHttpRequest (Fortschritt beim Hochladen). Bei einem
 *   Fehler bleibt alles im Modal stehen.
 */
(function () {
  'use strict';

  var MAX_IMAGES = 5;
  var MAX_SIDE = 2000;
  var JPEG_QUALITY = 0.85;
  var MAX_SECONDS = 180;
  var WARN_SECONDS = 165;
  var MAX_TOTAL = 10 * 1024 * 1024;

  var modalEl = document.getElementById('hs-feedback-modal');
  if (!modalEl) return;

  function $(name) { return modalEl.querySelector('[data-fb="' + name + '"]'); }

  var form = document.getElementById('hs-fb-form');
  var textEl = document.getElementById('hs-fb-text');
  var fileEl = document.getElementById('hs-fb-file');
  var drop = $('drop');
  var thumbs = $('thumbs');
  var recBtn = $('rec');
  var recLabel = $('rec-label');
  var timerEl = $('timer');
  var recHint = $('rec-hint');
  var levelBox = modalEl.querySelector('.hs-fb-level');
  var levelBar = $('level');
  var playback = $('playback');
  var audioEl = $('audio');
  var errorEl = $('error');
  var statusEl = $('status');
  var progress = $('progress');
  var progressBar = progress.querySelector('.progress-bar');
  var sendBtn = $('send');
  var cancelBtn = $('cancel');
  var formPart = $('form-part');
  var donePart = $('done');

  var images = [];        // {blob, url}
  var audioBlob = null;
  var audioSeconds = 0;
  var audioUrl = null;
  var sending = false;
  var done = false;

  var rec = null;         // MediaRecorder
  var stream = null;
  var chunks = [];
  var startedAt = 0;
  var tick = null;
  var audioCtx = null;
  var analyser = null;
  var levelRaf = null;

  // --- Hilfen ---------------------------------------------------------------

  function say(msg) { statusEl.textContent = msg; }

  function showError(msg) {
    errorEl.textContent = msg;
    errorEl.classList.remove('d-none');
    say(msg);
  }

  function clearError() { errorEl.classList.add('d-none'); errorEl.textContent = ''; }

  function fmt(sec) {
    sec = Math.max(0, Math.floor(sec));
    return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0');
  }

  function csrf() {
    if (window.HS && HS.csrfToken) return HS.csrfToken();
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  function hasContent() {
    return textEl.value.trim() !== '' || images.length > 0 || audioBlob !== null || rec !== null;
  }

  function totalBytes() {
    var n = audioBlob ? audioBlob.size : 0;
    images.forEach(function (i) { n += i.blob.size; });
    return n;
  }

  // --- Bilder -----------------------------------------------------------------

  function loadImage(file) {
    if (window.createImageBitmap) {
      return createImageBitmap(file).catch(function () { return loadViaImg(file); });
    }
    return loadViaImg(file);
  }

  function loadViaImg(file) {
    return new Promise(function (resolve, reject) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      img.onload = function () { URL.revokeObjectURL(url); resolve(img); };
      img.onerror = function () { URL.revokeObjectURL(url); reject(new Error('Bild')); };
      img.src = url;
    });
  }

  function shrink(file) {
    return loadImage(file).then(function (src) {
      var w = src.width, h = src.height;
      var scale = Math.min(1, MAX_SIDE / Math.max(w, h));
      var canvas = document.createElement('canvas');
      canvas.width = Math.round(w * scale);
      canvas.height = Math.round(h * scale);
      var ctx = canvas.getContext('2d');
      ctx.fillStyle = '#fff';  // transparente PNGs nicht schwarz werden lassen
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.drawImage(src, 0, 0, canvas.width, canvas.height);
      if (src.close) src.close();
      return new Promise(function (resolve, reject) {
        canvas.toBlob(function (b) { b ? resolve(b) : reject(new Error('Bild')); }, 'image/jpeg', JPEG_QUALITY);
      });
    });
  }

  function addFiles(list) {
    clearError();
    var files = Array.prototype.filter.call(list || [], function (f) {
      return f && f.type && f.type.indexOf('image/') === 0 || /\.(heic|heif|jpe?g|png|webp|gif)$/i.test(f && f.name || '');
    });
    if (!files.length) return;
    var room = MAX_IMAGES - images.length;
    if (room <= 0) { showError('Höchstens ' + MAX_IMAGES + ' Bilder je Feedback.'); return; }
    if (files.length > room) showError('Es passen nur noch ' + room + ' Bild(er) dazu.');
    files.slice(0, room).forEach(function (f) {
      shrink(f).then(function (blob) {
        if (images.length >= MAX_IMAGES) return;
        var item = { blob: blob, url: URL.createObjectURL(blob) };
        images.push(item);
        renderThumbs();
        say('Bild hinzugefügt. ' + images.length + ' von ' + MAX_IMAGES + '.');
      }).catch(function () {
        showError('Ein Bild ließ sich nicht lesen. Bitte als JPEG oder PNG versuchen.');
      });
    });
  }

  function renderThumbs() {
    thumbs.innerHTML = '';
    images.forEach(function (item, idx) {
      var wrap = document.createElement('div');
      wrap.className = 'hs-fb-thumb';
      var img = document.createElement('img');
      img.src = item.url;
      img.alt = 'Screenshot ' + (idx + 1);
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn btn-sm btn-light border shadow-sm';
      btn.setAttribute('aria-label', 'Screenshot ' + (idx + 1) + ' entfernen');
      btn.innerHTML = '<i class="bi bi-x-lg" aria-hidden="true"></i>';
      btn.addEventListener('click', function () {
        URL.revokeObjectURL(item.url);
        images.splice(idx, 1);
        renderThumbs();
        say('Bild entfernt.');
      });
      wrap.appendChild(img);
      wrap.appendChild(btn);
      thumbs.appendChild(wrap);
    });
  }

  fileEl.addEventListener('change', function () {
    addFiles(fileEl.files);
    fileEl.value = '';
  });

  ['dragenter', 'dragover'].forEach(function (ev) {
    drop.addEventListener(ev, function (e) { e.preventDefault(); drop.classList.add('is-over'); });
  });
  ['dragleave', 'drop'].forEach(function (ev) {
    drop.addEventListener(ev, function () { drop.classList.remove('is-over'); });
  });
  drop.addEventListener('drop', function (e) {
    e.preventDefault();
    if (e.dataTransfer) addFiles(e.dataTransfer.files);
  });

  // Einfügen überall im Modal (Strg+V, auf dem iPad: lange tippen › Einfügen).
  modalEl.addEventListener('paste', function (e) {
    var items = (e.clipboardData && e.clipboardData.items) || [];
    var files = [];
    for (var i = 0; i < items.length; i++) {
      if (items[i].kind === 'file') {
        var f = items[i].getAsFile();
        if (f && f.type.indexOf('image/') === 0) files.push(f);
      }
    }
    if (files.length) { e.preventDefault(); addFiles(files); }
  });

  // --- Sprachnachricht --------------------------------------------------------

  function pickMime() {
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) return '';
    var list = ['audio/mp4', 'audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus'];
    for (var i = 0; i < list.length; i++) if (MediaRecorder.isTypeSupported(list[i])) return list[i];
    return '';
  }

  function recorderSupported() {
    return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia && window.MediaRecorder);
  }

  function setRecUi(state) {
    var on = state === 'recording';
    recBtn.classList.toggle('is-recording', on);
    recBtn.setAttribute('aria-pressed', on ? 'true' : 'false');
    recBtn.setAttribute('aria-label', on ? 'Aufnahme stoppen' : 'Aufnahme starten');
    recBtn.innerHTML = on
      ? '<i class="bi bi-stop-fill" aria-hidden="true"></i>'
      : '<i class="bi bi-mic-fill" aria-hidden="true"></i>';
    recLabel.textContent = on ? 'Stopp' : (state === 'starting' ? 'Mikrofon wird geöffnet …' : 'Aufnehmen');
    timerEl.classList.toggle('d-none', !on);
    levelBox.classList.toggle('d-none', !on);
    recBtn.disabled = state === 'starting';
  }

  function showRecorder(visible) {
    $('recorder').classList.toggle('d-none', !visible);
    playback.classList.toggle('d-none', visible);
  }

  function hint(msg) {
    recHint.textContent = msg || '';
    recHint.classList.toggle('d-none', !msg);
  }

  function startLevel() {
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) return;
      audioCtx = new Ctx();
      var srcNode = audioCtx.createMediaStreamSource(stream);
      analyser = audioCtx.createAnalyser();
      analyser.fftSize = 512;
      srcNode.connect(analyser);
      var data = new Uint8Array(analyser.fftSize);
      var draw = function () {
        analyser.getByteTimeDomainData(data);
        var peak = 0;
        for (var i = 0; i < data.length; i++) peak = Math.max(peak, Math.abs(data[i] - 128));
        levelBar.style.width = Math.min(100, Math.round(peak / 128 * 160)) + '%';
        levelRaf = requestAnimationFrame(draw);
      };
      draw();
    } catch (e) { /* Pegel ist nur eine Hilfe */ }
  }

  function stopLevel() {
    if (levelRaf) cancelAnimationFrame(levelRaf);
    levelRaf = null;
    if (audioCtx) { try { audioCtx.close(); } catch (e) {} }
    audioCtx = null;
    analyser = null;
    levelBar.style.width = '0';
  }

  function releaseMic() {
    if (stream) stream.getTracks().forEach(function (t) { t.stop(); });
    stream = null;
  }

  function startRecording() {
    clearError();
    hint('');
    if (!recorderSupported()) {
      hint('Dieser Browser kann keine Sprachnachrichten aufnehmen. Du kannst stattdessen über die Tastatur diktieren.');
      return;
    }
    setRecUi('starting');
    navigator.mediaDevices.getUserMedia({ audio: true }).then(function (s) {
      stream = s;
      chunks = [];
      var mime = pickMime();
      var opts = { audioBitsPerSecond: 64000 };
      if (mime) opts.mimeType = mime;
      try { rec = new MediaRecorder(stream, opts); } catch (e) { rec = new MediaRecorder(stream); }
      rec.ondataavailable = function (e) { if (e.data && e.data.size) chunks.push(e.data); };
      rec.onstop = finishRecording;
      rec.start(1000);
      startedAt = Date.now();
      setRecUi('recording');
      timerEl.textContent = '0:00 / ' + fmt(MAX_SECONDS);
      say('Aufnahme läuft.');
      startLevel();
      tick = setInterval(function () {
        var sec = (Date.now() - startedAt) / 1000;
        timerEl.textContent = fmt(sec) + ' / ' + fmt(MAX_SECONDS);
        if (sec >= WARN_SECONDS && sec < WARN_SECONDS + 1) hint('Noch 15 Sekunden.');
        if (sec >= MAX_SECONDS) stopRecording('Die Höchstdauer von 3 Minuten ist erreicht.');
      }, 250);
    }).catch(function (err) {
      setRecUi('idle');
      releaseMic();
      if (err && (err.name === 'NotAllowedError' || err.name === 'SecurityError')) {
        hint('Das Mikrofon ist nicht erlaubt. Auf dem iPad: Einstellungen › Apps › Safari › Mikrofon › „Fragen“ oder „Erlauben“, dann die Seite neu laden.');
      } else if (err && err.name === 'NotFoundError') {
        hint('Es wurde kein Mikrofon gefunden.');
      } else {
        hint('Die Aufnahme ließ sich nicht starten.');
      }
    });
  }

  function stopRecording(reason) {
    if (!rec) return;
    if (reason) hint(reason);
    audioSeconds = Math.round((Date.now() - startedAt) / 1000);
    clearInterval(tick);
    tick = null;
    try { if (rec.state !== 'inactive') rec.stop(); else finishRecording(); } catch (e) { finishRecording(); }
  }

  function finishRecording() {
    var type = (rec && rec.mimeType) || (chunks[0] && chunks[0].type) || 'audio/mp4';
    rec = null;
    stopLevel();
    releaseMic();
    setRecUi('idle');
    if (!chunks.length) { say('Aufnahme leer.'); return; }
    audioBlob = new Blob(chunks, { type: type.split(';')[0] });
    chunks = [];
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    audioUrl = URL.createObjectURL(audioBlob);
    audioEl.src = audioUrl;
    showRecorder(false);
    say('Aufnahme beendet, ' + audioSeconds + ' Sekunden. Du kannst sie anhören, löschen oder neu aufnehmen.');
  }

  function dropAudio() {
    audioBlob = null;
    audioSeconds = 0;
    if (audioUrl) URL.revokeObjectURL(audioUrl);
    audioUrl = null;
    audioEl.removeAttribute('src');
    showRecorder(true);
    hint('');
  }

  recBtn.addEventListener('click', function () {
    if (rec) stopRecording();
    else startRecording();
  });
  $('audio-delete').addEventListener('click', function () { dropAudio(); say('Sprachnachricht gelöscht.'); });
  $('audio-redo').addEventListener('click', function () { dropAudio(); startRecording(); });

  // iPad gesperrt oder App gewechselt: Safari bricht die Aufnahme ab —
  // wir stoppen selbst und behalten das Bisherige.
  document.addEventListener('visibilitychange', function () {
    if (document.hidden && rec) stopRecording('Die Aufnahme wurde beendet, weil die Seite in den Hintergrund ging. Das Bisherige ist erhalten.');
  });

  // --- Senden ---------------------------------------------------------------

  function setSending(on) {
    sending = on;
    sendBtn.disabled = on;
    cancelBtn.disabled = on;
    recBtn.disabled = on;
    progress.classList.toggle('d-none', !on);
    progressBar.style.width = '0%';
    sendBtn.innerHTML = on
      ? '<span class="spinner-border spinner-border-sm" aria-hidden="true"></span> Wird gesendet …'
      : '<i class="bi bi-send"></i> Senden';
  }

  form.addEventListener('submit', function (e) {
    e.preventDefault();
    if (sending || done) return;
    clearError();
    if (rec) { showError('Bitte zuerst die Aufnahme stoppen.'); return; }
    if (!textEl.value.trim() && !audioBlob) {
      showError('Bitte schreib etwas oder nimm eine Sprachnachricht auf.');
      textEl.focus();
      return;
    }
    if (totalBytes() > MAX_TOTAL) {
      showError('Alles zusammen ist zu groß (höchstens 10 MB). Bitte weniger Bilder anhängen.');
      return;
    }
    var fd = new FormData();
    fd.append('text', textEl.value);
    var kind = form.querySelector('input[name="kind"]:checked');
    if (kind) fd.append('kind', kind.value);
    fd.append('page_path', location.pathname + location.search);
    fd.append('viewport', window.innerWidth + 'x' + window.innerHeight);
    images.forEach(function (item, i) { fd.append('images', item.blob, 'bild-' + (i + 1) + '.jpg'); });
    if (audioBlob) {
      var ext = audioBlob.type.indexOf('webm') >= 0 ? 'webm' : (audioBlob.type.indexOf('ogg') >= 0 ? 'ogg' : 'm4a');
      fd.append('audio', audioBlob, 'sprachnachricht.' + ext);
      fd.append('audio_seconds', String(audioSeconds));
    }

    setSending(true);
    say('Feedback wird gesendet.');
    var xhr = new XMLHttpRequest();
    xhr.open('POST', '/api/v1/feedback');
    xhr.setRequestHeader('X-CSRF-Token', csrf());
    xhr.upload.addEventListener('progress', function (ev) {
      if (ev.lengthComputable) progressBar.style.width = Math.round(ev.loaded / ev.total * 100) + '%';
    });
    xhr.onload = function () {
      setSending(false);
      if (xhr.status >= 200 && xhr.status < 300) {
        done = true;
        formPart.classList.add('d-none');
        donePart.classList.remove('d-none');
        sendBtn.classList.add('d-none');
        cancelBtn.textContent = 'Schließen';
        donePart.focus();
        say('Danke! Dein Feedback ist angekommen.');
        return;
      }
      var msg = 'Das Feedback konnte nicht gesendet werden. Bitte versuche es später noch einmal.';
      try {
        var body = JSON.parse(xhr.responseText);
        if (body && body.error && body.error.message) msg = body.error.message;
      } catch (err) { /* Standardtext */ }
      showError(msg);
    };
    xhr.onerror = function () {
      setSending(false);
      showError('Keine Verbindung zum Server. Dein Text bleibt hier stehen — bitte gleich noch einmal senden.');
    };
    xhr.send(fd);
  });

  // --- Öffnen und Schließen ---------------------------------------------------

  function reset() {
    if (rec) { try { rec.onstop = null; rec.stop(); } catch (e) {} rec = null; }
    clearInterval(tick);
    stopLevel();
    releaseMic();
    form.reset();
    images.forEach(function (i) { URL.revokeObjectURL(i.url); });
    images = [];
    renderThumbs();
    dropAudio();
    setRecUi('idle');
    clearError();
    done = false;
    formPart.classList.remove('d-none');
    donePart.classList.add('d-none');
    sendBtn.classList.remove('d-none');
    cancelBtn.textContent = 'Abbrechen';
  }

  function bsModal() { return window.bootstrap ? bootstrap.Modal.getOrCreateInstance(modalEl) : null; }

  function requestClose() {
    if (sending) return;
    if (!done && hasContent() && !window.confirm('Feedback verwerfen? Text, Bilder und Aufnahme gehen verloren.')) return;
    var m = bsModal();
    if (m) m.hide();
  }

  modalEl.querySelectorAll('.hs-fb-close').forEach(function (b) {
    b.addEventListener('click', requestClose);
  });
  modalEl.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { e.preventDefault(); requestClose(); }
  });
  modalEl.addEventListener('hidden.bs.modal', reset);
  modalEl.addEventListener('shown.bs.modal', function () {
    if (!recorderSupported()) {
      hint('Dieser Browser kann keine Sprachnachrichten aufnehmen. Du kannst stattdessen über die Tastatur diktieren.');
      recBtn.disabled = true;
    }
    // Auf Touch-Geräten nicht sofort fokussieren: Die Bildschirmtastatur
    // würde das halbe Modal verdecken, bevor man etwas gesehen hat.
    if (!window.matchMedia || !matchMedia('(pointer: coarse)').matches) textEl.focus();
  });
})();
