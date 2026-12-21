// Mein Wissen (Alpine.js, ADR 0015): Liste, Anlegen, Bearbeiten, Versionen,
// Vorschläge entscheiden. API: /api/v1/knowledge (app/routers/knowledge.py).

async function wissenJson(r) {
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((j.error && j.error.message) || 'Aktion fehlgeschlagen.');
  return j;
}

function wissen() {
  const params = new URLSearchParams(location.search);
  return {
    tab: { thema: 'topic', vorlage: 'template' }[params.get('art')] || 'rule',
    loading: true,
    busy: false,
    error: '',
    items: [],
    total: 0,
    pendingCount: 0,
    form: { open: false, key: '', title: '', use_when: '', body: '', error: '' },

    async init() { await this.load(); },

    setTab(tab) {
      this.tab = tab;
      this.form.open = false;
      const art = { topic: '?art=thema', template: '?art=vorlage' }[tab];
      history.replaceState(null, '', art || location.pathname);
      this.load();
    },

    async load(offset = 0) {
      this.loading = true;
      this.error = '';
      try {
        const j = await wissenJson(await HS.fetch(
          `/api/v1/knowledge?kind=${this.tab}&offset=${offset}&limit=100`));
        this.items = offset ? this.items.concat(j.data.items) : j.data.items;
        this.total = j.meta.pagination.total;
        this.pendingCount = j.data.pending_count;
      } catch (e) {
        this.error = e.message;
      } finally {
        this.loading = false;
      }
    },

    more() { this.load(this.items.length); },

    openNew() {
      this.form = { open: true, key: '', title: '', use_when: '', body: '', error: '' };
    },

    async save() {
      this.busy = true;
      this.form.error = '';
      try {
        const j = await wissenJson(await HS.fetch('/api/v1/knowledge', {
          method: 'POST',
          json: {
            kind: this.tab, key: this.form.key, title: this.form.title,
            use_when: this.form.use_when, body: this.form.body,
          },
        }));
        location.href = '/wissen/' + j.data.entry.id;
      } catch (e) {
        this.form.error = e.message;
      } finally {
        this.busy = false;
      }
    },
  };
}

function wissenEintrag(id, latest) {
  return {
    id: id,
    latest: latest,
    editing: false,
    busy: false,
    error: '',
    form: { title: '', use_when: '', body: '' },

    startEdit(title, useWhen, body) {
      this.form = { title: title, use_when: useWhen, body: body };
      this.editing = true;
    },

    async _do(url, options) {
      this.busy = true;
      this.error = '';
      try {
        await wissenJson(await HS.fetch(url, options));
        return true;
      } catch (e) {
        this.error = e.message;
        return false;
      } finally {
        this.busy = false;
      }
    },

    async save() {
      const ok = await this._do(`/api/v1/knowledge/${this.id}`, {
        method: 'PUT',
        json: { expected_version: this.latest, ...this.form },
      });
      if (ok) location.reload();
    },

    async rollback(version) {
      if (!confirm(`Version ${version} wieder als gültige Fassung übernehmen?`)) return;
      const ok = await this._do(`/api/v1/knowledge/${this.id}/rollback`, {
        method: 'POST', json: { version: version },
      });
      if (ok) location.reload();
    },

    async remove(template = false) {
      const ask = template
        ? 'Diese Vorlage in den Papierkorb legen? Von dort lässt sie sich zurückholen.'
        : 'Diesen Eintrag mit allen Versionen endgültig löschen?';
      if (!confirm(ask)) return;
      this.busy = true;
      const r = await HS.fetch(`/api/v1/knowledge/${this.id}`, { method: 'DELETE' });
      this.busy = false;
      if (r.ok) location.href = template ? '/wissen?art=vorlage' : '/wissen';
      else this.error = 'Löschen fehlgeschlagen.';
    },
  };
}

function wissenVorschlaege() {
  return {
    busy: null,
    error: '',
    done: {},

    async decide(id, action) {
      this.busy = id;
      this.error = '';
      try {
        const r = await HS.fetch(`/api/v1/knowledge/${id}/${action}`, { method: 'POST' });
        if (!r.ok) await wissenJson(r);
        this.done[id] = action === 'accept' ? 'Übernommen.' : 'Verworfen.';
      } catch (e) {
        this.error = e.message;
      } finally {
        this.busy = null;
      }
    },
  };
}

function wissenEinfuegen() {
  return {
    text: '',
    busy: false,
    error: '',
    rows: [],
    saved: null,
    previewed: '',

    canSave() {
      return this.previewed === this.text && this.rows.some(r => r.action !== 'error');
    },

    async _send(dryRun) {
      this.busy = true;
      this.error = '';
      try {
        const j = await wissenJson(await HS.fetch('/api/v1/knowledge/import-block', {
          method: 'POST', json: { text: this.text, dry_run: dryRun },
        }));
        this.rows = j.data.blocks;
        return j.data;
      } catch (e) {
        this.error = e.message;
        this.rows = [];
        return null;
      } finally {
        this.busy = false;
      }
    },

    async preview() {
      this.saved = null;
      const d = await this._send(true);
      this.previewed = d ? this.text : '';
    },

    async save() {
      const d = await this._send(false);
      if (d) { this.saved = d.saved; this.previewed = ''; }
    },
  };
}
