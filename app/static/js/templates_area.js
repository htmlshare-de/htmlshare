// Vorlagen aus „Mein Wissen“ im Dashboard (ADR 0015, W4).
//
// Wie links.js kein eigenes Alpine-Component: dashboard() mischt dieses
// Objekt ein (`...hsTemplates()`). Alles beginnt mit `tp`. Den Bereich
// schaltet `setArea('templates')` aus links.js um.
//
// Eine Vorlage hat keine Freigabe. Neue Versionen gehen über
// PUT /api/v1/knowledge/{id} (im Browser gelten sie sofort), Löschen über
// DELETE /api/v1/knowledge/{id} (Vorlagenseite in den Papierkorb).

async function tpJson(r) {
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error((j.error && j.error.message) || 'Aktion fehlgeschlagen.');
  return j;
}

function hsTemplates() {
  return {
    tpEnabled: !!window.TEMPLATES_AREA,
    tpLoading: false,
    tpError: '',
    tpItems: [],           // Einträge aus /api/v1/knowledge?kind=template
    tpPages: {},           // page_id → Seite (Vorschaubild)
    tpUploadFor: null,     // Eintrag, für den gerade eine Datei gewählt wird
    tpAsForm: { open: false, page: null, key: '', title: '', use_when: '', busy: false, error: '', done: null },

    async tpLoad() {
      if (!this.tpEnabled) return;
      this.tpLoading = true;
      this.tpError = '';
      try {
        const [k, p] = await Promise.all([
          HS.fetch('/api/v1/knowledge?kind=template&limit=200').then(tpJson),
          HS.fetch('/api/v1/pages?templates=only&limit=200').then(tpJson),
        ]);
        this.tpItems = k.data.items;
        const pages = {};
        for (const page of (p.data || [])) pages[page.id] = page;
        this.tpPages = pages;
      } catch (e) {
        this.tpError = e.message;
      } finally {
        this.tpLoading = false;
      }
    },

    tpTitle(it) {
      return (it.active || it.pending || {}).title || it.key;
    },

    tpWhen(it) {
      return (it.active || it.pending || {}).use_when || '';
    },

    tpPreviewUrl(it) {
      const page = this.tpPages[it.page_id];
      if (!page || page.preview_state !== 'ready') return null;
      return `/api/v1/pages/${page.id}/preview?v=${encodeURIComponent(page.preview_updated_at || '')}`;
    },

    tpPickFile(it) {
      this.tpUploadFor = it;
      const input = this.$refs.tpFile;
      if (input) { input.value = ''; input.click(); }
    },

    async tpUpload(evt) {
      const file = evt.target.files && evt.target.files[0];
      const it = this.tpUploadFor;
      this.tpUploadFor = null;
      if (!file || !it) return;
      if (!/\.html?$/i.test(file.name)) {
        alert('Eine Vorlage ist eine einzelne HTML-Datei (.html).');
        return;
      }
      try {
        const html = await file.text();
        await tpJson(await HS.fetch(`/api/v1/knowledge/${it.id}`, {
          method: 'PUT', json: { expected_version: it.latest_version, html },
        }));
        await this.tpLoad();
      } catch (e) {
        alert(e.message);
      }
    },

    async tpTrash(it) {
      if (!confirm(`Vorlage „${this.tpTitle(it)}“ in den Papierkorb legen? Von dort lässt sie sich zurückholen.`)) return;
      try {
        await tpJson(await HS.fetch(`/api/v1/knowledge/${it.id}`, { method: 'DELETE' }));
        await this.tpLoad();
        if (typeof this.reload === 'function') this.reload();
      } catch (e) {
        alert(e.message);
      }
    },

    // --- „Als Vorlage verwenden“ an einer HTML-Seite ----------------------

    tpCanCopy(p) {
      return this.tpEnabled && p && !p.is_template && (p.kind || 'html') === 'html' && !this.showTrash;
    },

    tpOpenAs(p) {
      const key = (p.title || 'vorlage').toLowerCase()
        .normalize('NFKD').replace(/[̀-ͯ]/g, '')
        .replace(/ß/g, 'ss').replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);
      this.tpAsForm = { open: true, page: p, key: key || 'vorlage', title: p.title || '', use_when: '', busy: false, error: '', done: null };
    },

    tpCloseAs() {
      this.tpAsForm = { ...this.tpAsForm, open: false };
    },

    async tpSaveAs() {
      const f = this.tpAsForm;
      f.busy = true;
      f.error = '';
      try {
        const j = await tpJson(await HS.fetch(`/api/v1/pages/${f.page.id}/as-template`, {
          method: 'POST', json: { key: f.key, title: f.title || null, use_when: f.use_when },
        }));
        f.done = j.data.entry;
      } catch (e) {
        f.error = e.message;
      } finally {
        f.busy = false;
      }
    },
  };
}
