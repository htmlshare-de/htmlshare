// Video-Umwandlung im Dashboard (ADR 0013).
//
// Upload als roher Datenstrom mit Balken (XHR, damit es Fortschritt gibt),
// Dialog „Video umwandeln“ mit drei Stufen und Regler, Streifen „Videos in
// Arbeit“. Die Abfrage läuft alle 3 s, solange ein Auftrag offen ist, und
// hört danach auf. Wird in dashboard() eingemischt: ...hsVideoJobs().

const VJ_EXT = /\.(mov|mp4|m4v)$/i;
const VJ_OPEN = ['fetching', 'uploaded', 'probed', 'queued', 'running'];
// Wie services/video_jobs.py (HEIGHT_LADDER, AUDIO_*, MIN_VIDEO_KBPS, CONTAINER_FACTOR).
const VJ_LADDER = [[2500, 1080], [1200, 720], [600, 480], [0, 360]];
const VJ_MB = 1024 * 1024;

function hsVideoJobs() {
  return {
    vjConfig: Object.assign({ enabled: false, max_input_mb: 500, max_minutes: 20, max_mb: 20 },
                            window.VIDEO_CONVERT || {}),
    vjJobs: Array.isArray(window.VIDEO_JOBS) ? window.VIDEO_JOBS : [],
    vjUploadState: null,            // { name, pct, xhr } während des Hochladens
    vjDialog: { open: false, mode: 'start', job: null, s: null, preset: 'mittel', mb: 1,
                title: '', folder_id: '', notify: false, busy: false, error: '' },
    _vjTimer: null,
    _vjKnownDone: {},

    vjInit() {
      for (const j of this.vjJobs) if (j.status === 'done') this._vjKnownDone[j.id] = true;
      this.vjSchedule();
    },

    // Nimmt die Umwandlung diese Datei? (Schalter an und eine der drei Endungen)
    vjHandles(file) {
      return !!(this.vjConfig.enabled && file && VJ_EXT.test(file.name));
    },

    vjHasOpen() {
      return this.vjJobs.some(j => VJ_OPEN.includes(j.status));
    },

    // Zeilen im Streifen: offen oder beendet und noch nicht ausgeblendet.
    vjRows() {
      return this.vjJobs.filter(j => VJ_OPEN.includes(j.status) || !j.seen);
    },

    vjStripVisible() {
      return !!this.vjUploadState || this.vjRows().length > 0;
    },

    _vjUpsert(job) {
      if (!job) return;
      const i = this.vjJobs.findIndex(j => j.id === job.id);
      if (i >= 0) this.vjJobs.splice(i, 1, job); else this.vjJobs.unshift(job);
    },

    // --- Hochladen ---------------------------------------------------------

    vjUpload(file, target = {}) {
      if (file.size > this.vjConfig.max_input_mb * VJ_MB) {
        alert(`Das Video ist größer als ${this.vjConfig.max_input_mb} MB. Bitte kürze es vorher.`);
        return Promise.resolve();
      }
      if (this.vjHasOpen() || this.vjUploadState) {
        alert('Es wird schon ein Video von dir umgewandelt. Warte, bis es fertig ist, '
              + 'oder brich es oben im Streifen „Videos in Arbeit“ ab.');
        return Promise.resolve();
      }
      const q = new URLSearchParams({ name: file.name, is_public: 'true' });
      if (target.page_id) q.set('page_id', target.page_id);
      else if (target.folder_id !== null && target.folder_id !== undefined) q.set('folder_id', target.folder_id);
      if (target.title) q.set('title', target.title);
      return new Promise(resolve => {
        const xhr = new XMLHttpRequest();
        this.vjUploadState = { name: file.name, pct: 0, xhr };
        // Schließen der Seite bricht den Upload ab — vorher fragen.
        const guard = (e) => { e.preventDefault(); e.returnValue = ''; };
        window.addEventListener('beforeunload', guard);
        const finish = () => {
          window.removeEventListener('beforeunload', guard);
          this.vjUploadState = null;
          resolve();
        };
        xhr.open('PUT', '/api/v1/video-jobs/upload?' + q.toString());
        xhr.setRequestHeader('X-CSRF-Token', HS.csrfToken());
        xhr.setRequestHeader('Content-Type', 'application/octet-stream');
        xhr.upload.onprogress = (e) => {
          if (e.lengthComputable && this.vjUploadState) {
            this.vjUploadState.pct = Math.min(100, Math.round(e.loaded / e.total * 100));
          }
        };
        xhr.onload = () => {
          let j = {};
          try { j = JSON.parse(xhr.responseText || '{}'); } catch (_) { /* z. B. 413 vom Proxy */ }
          if (xhr.status === 201 && j.data) {
            this._vjUpsert(j.data);
            if (j.data.status === 'probed') this.vjOpenDialog(j.data);
            this.vjSchedule();
          } else if (xhr.status === 413 && !(j.error && j.error.message)) {
            alert('Die Datei ist zu groß für den Server.');
          } else {
            alert((j.error && j.error.message) || 'Upload fehlgeschlagen.');
            this.vjRefresh();
          }
          finish();
        };
        xhr.onerror = () => { alert('Netzwerk-Fehler beim Upload.'); finish(); };
        xhr.onabort = finish;
        xhr.send(file);
      });
    },

    vjAbortUpload() {
      if (this.vjUploadState && this.vjUploadState.xhr) this.vjUploadState.xhr.abort();
    },

    // --- Dialog „Video umwandeln“ ---------------------------------------------

    async vjOpenDialog(job, mode = 'start') {
      let full = job;
      if (!full.suggestions) {
        try {
          const r = await HS.fetch(`/api/v1/video-jobs/${job.id}`);
          if (r.ok) full = (await r.json()).data;
        } catch (_) { /* unten Fehlermeldung */ }
      }
      const s = full.suggestions || { items: [], default: null, min_mb: 1, max_mb: 0, fits: false };
      const pick = s.items.find(i => i.preset === s.default) || s.items[s.items.length - 1];
      this.vjDialog = {
        open: true, mode, job: full, s,
        preset: pick ? pick.preset : 'eigen',
        mb: pick ? pick.mb : Math.max(s.min_mb, 1),
        title: full.title || '',
        folder_id: full.target_folder_id === null || full.target_folder_id === undefined ? '' : String(full.target_folder_id),
        notify: !!full.notify_mail,
        busy: false,
        error: s.fits ? '' : 'Für dieses Video ist in deinem Konto nicht genug Platz frei. Lösche alte Seiten oder verwirf das Video.',
      };
    },

    vjCloseDialog() {
      if (this.vjDialog.busy) return;
      this.vjDialog.open = false;
    },

    vjPick(item) {
      this.vjDialog.preset = item.preset;
      this.vjDialog.mb = item.mb;
    },

    vjSlide() {
      const d = this.vjDialog;
      d.mb = Number(d.mb);
      const same = (d.s.items || []).find(i => i.mb === d.mb);
      d.preset = same ? same.preset : 'eigen';
    },

    // Auflösung, die bei ``mb`` herauskommt; null = zu klein für die Länge.
    vjHeightFor(mb) {
      const p = (this.vjDialog.job && this.vjDialog.job.probe) || {};
      const dur = Number(p.duration_s || 0);
      if (!dur) return null;
      const total = Math.floor(mb * 8192 / dur * 0.97);
      const audio = p.audio_codec ? (total < 600 ? 64 : 96) : 0;
      const video = total - audio;
      if (video < 150) return null;
      let h = VJ_LADDER.find(([floor]) => video >= floor)[1];
      const short = Math.min(Number(p.width || 0), Number(p.height || 0)) || 1080;
      const cap = [360, 480, 720, 1080].filter(x => x <= Math.max(short, 360)).pop();
      return Math.min(h, cap);
    },

    vjWarning() {
      const d = this.vjDialog;
      const h = this.vjHeightFor(d.mb);
      if (h !== 360) return '';
      const min = Math.max(1, Math.round(((d.job && d.job.probe && d.job.probe.duration_s) || 0) / 60));
      return `Für ${min} Minute${min === 1 ? '' : 'n'} sind ${d.mb} MB knapp, das Bild wird unscharf. `
           + 'Wähle mehr MB oder kürze das Video.';
    },

    // Sehr kleines Original (Issue #4): das umgewandelte Video wird größer.
    vjAboveOriginal() {
      const d = this.vjDialog;
      const orig = Number((d.job && d.job.original_bytes) || 0);
      if (!orig || !d.mb || d.mb * 1024 * 1024 <= orig) return '';
      return `Das Original ist mit ${this.formatBytes(orig)} schon sehr klein. `
           + `Umgewandelt wird das Video etwa ${d.mb} MB groß, also größer; dafür läuft es in jedem Browser.`;
    },

    vjDuration(job) {
      const s = Math.round(Number((job && job.probe && job.probe.duration_s) || 0));
      return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')} min`;
    },

    async vjSubmit() {
      const d = this.vjDialog;
      if (d.busy || !d.job) return;
      d.busy = true;
      d.error = '';
      const body = d.preset === 'eigen' ? { target_mb: d.mb } : { preset: d.preset };
      let url = `/api/v1/video-jobs/${d.job.id}/retry`;
      if (d.mode === 'start') {
        url = `/api/v1/video-jobs/${d.job.id}/start`;
        body.title = (d.title || '').trim() || d.job.title;
        body.notify_mail = !!d.notify;
        if (!d.job.target_page_id) body.folder_id = d.folder_id === '' ? null : Number(d.folder_id);
      }
      try {
        const r = await HS.fetch(url, { method: 'POST', json: body });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) {
          d.error = (j.error && j.error.message) || 'Das hat nicht geklappt.';
          d.busy = false;
          return;
        }
        this._vjUpsert(j.data);
        d.busy = false;
        d.open = false;
        this.vjSchedule();
      } catch (_) {
        d.error = 'Netzwerk-Fehler.';
        d.busy = false;
      }
    },

    // --- Aktionen im Streifen ------------------------------------------------

    async vjCancel(job) {
      const ask = job.origin === 'youtube'
        ? 'Die Offline-Kopie abbrechen? Das Video bleibt verlinkt.'
        : job.status === 'running'
          ? 'Die Umwandlung abbrechen? Das Original wird gelöscht.'
          : 'Das Video verwerfen? Das Original wird gelöscht.';
      if (!confirm(ask)) return;
      if (this.vjDialog.open && this.vjDialog.job && this.vjDialog.job.id === job.id) this.vjDialog.open = false;
      const r = await HS.fetch(`/api/v1/video-jobs/${job.id}/cancel`, { method: 'POST' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { alert((j.error && j.error.message) || 'Das hat nicht geklappt.'); return this.vjRefresh(); }
      this._vjUpsert(j.data);
      await this.vjSeen(j.data);
    },

    async vjSeen(job) {
      const r = await HS.fetch(`/api/v1/video-jobs/${job.id}/seen`, { method: 'POST' });
      if (r.ok) this._vjUpsert(Object.assign({}, job, { seen: true }));
    },

    vjLabel(j) {
      switch (j.status) {
        case 'fetching':
          if (j.disturbed) return 'Abruf von YouTube zurzeit gestört — es geht von selbst weiter';
          return `Wird von YouTube geholt, ${j.progress} %`;
        case 'uploaded': return j.disturbed ? 'Umwandlung zurzeit gestört — es geht von selbst weiter' : 'Wird geprüft …';
        case 'probed': return 'Wartet auf deine Auswahl';
        case 'queued': return 'In der Warteschlange' + (j.position ? ` (Platz ${j.position})` : '');
        case 'running': {
          if (j.disturbed) return 'Umwandlung zurzeit gestört — es geht von selbst weiter';
          const eta = j.eta_s ? `, noch etwa ${Math.max(1, Math.round(j.eta_s / 60))} min` : '';
          return `Wird umgewandelt, ${j.progress} %${eta}`;
        }
        case 'done':
          if (j.origin === 'youtube') return 'Offline-Kopie fertig' + (j.result_bytes ? ` (${this.formatBytes(j.result_bytes)})` : '') + ' — Schüler:innen sehen das Video jetzt von diesem Server';
          return 'Fertig' + (j.result_bytes ? ` (${this.formatBytes(j.result_bytes)})` : '') + ' — liegt jetzt in deiner Ablage';
        case 'failed': return 'Gescheitert: ' + ((j.error && j.error.message) || 'unbekannter Fehler');
        case 'cancelled': return (j.error && j.error.message) ? 'Verworfen: ' + j.error.message : 'Abgebrochen';
        default: return j.status;
      }
    },

    // --- Abfrage -------------------------------------------------------------

    vjSchedule() {
      clearTimeout(this._vjTimer);
      if (!this.vjHasOpen()) return;
      this._vjTimer = setTimeout(() => this.vjRefresh(), 3000);
    },

    async vjRefresh() {
      try {
        const r = await HS.fetch('/api/v1/video-jobs');
        if (r.ok) {
          const list = (await r.json()).data || [];
          let finished = false;
          for (const j of list) {
            if (j.status === 'done' && !this._vjKnownDone[j.id]) {
              this._vjKnownDone[j.id] = true;
              finished = true;
            }
          }
          this.vjJobs = list;
          if (finished) await this.reload();
        }
      } catch (_) { /* nächster Versuch */ }
      this.vjSchedule();
    },
  };
}
