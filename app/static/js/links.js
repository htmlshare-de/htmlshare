// Linksammlung im Dashboard.
//
// Kein eigenes Alpine-Component: Seitenleiste und Hauptbereich liegen in
// verschiedenen Teilen des DOM, teilen sich aber den Zustand. Deshalb mischt
// dashboard() dieses Objekt ein (`...hsLinks()`). Alles hier beginnt mit
// `lk`, damit sich nichts mit dem Dashboard überschneidet; nur `area` und
// `setArea` sind bewusst ohne Vorsatz.

// Aufklapp-Zustand der Link-Ordner, je Browser. Vorgabe: alles eingeklappt.
// Anders als im Seiten-Baum klappt hier nichts von selbst auf.
const LINK_FOLDER_UI_KEY = 'hs.linkFolderUI';
const LINK_DRAG_TYPE = 'application/x-hs-link';
const LINK_FOLDER_DRAG_TYPE = 'application/x-hs-link-folder';

function _loadLinkFolderUI() {
  try {
    const obj = JSON.parse(localStorage.getItem(LINK_FOLDER_UI_KEY) || '{}');
    return { expanded: (obj && typeof obj.expanded === 'object' && obj.expanded) || {} };
  } catch {
    return { expanded: {} };
  }
}

function _saveLinkFolderUI(state) {
  try {
    localStorage.setItem(LINK_FOLDER_UI_KEY, JSON.stringify({ expanded: state.expanded || {} }));
  } catch { /* voller Speicher o. Ä. — nur Komfort */ }
}

function hsLinks() {
  const enabled = !!(window.UI && Array.isArray(window.UI.show) && window.UI.show.includes('ui.links'));
  // Der Bereich steht in der Adresse (?bereich=links) — gleich beim Aufbau
  // lesen, damit beim Neuladen nicht erst die Seiten aufblitzen.
  const wanted = new URLSearchParams(window.location.search).get('bereich');
  return {
    // 'pages' = Seiten wie bisher, 'links' = Linksammlung,
    // 'templates' = Vorlagen aus Mein Wissen (static/js/templates_area.js).
    area: (enabled && wanted === 'links') ? 'links'
      : (window.TEMPLATES_AREA && wanted === 'vorlagen') ? 'templates' : 'pages',
    lkEnabled: enabled,
    lkLoading: false,
    lkTree: [],            // Baum der Link-Ordner für die Seitenleiste
    lkFolders: [],         // flach: { id, name, parent_id, depth, link_count }
    lkUI: _loadLinkFolderUI(),
    lkFolderId: null,      // aktiver Link-Ordner, null = oberste Ebene
    lkLinks: [],
    lkSearch: '',
    lkUsage: { count: 0, limit: 0 },
    lkDragOver: null,      // Ordner-ID, 'root' oder 'link:<id>'
    lkTrashLinks: [],
    lkTrashFolders: [],
    lkForm: {
      open: false, mode: 'new', id: null, urls: '', url: '', title: '', note: '',
      folder_id: '', image_mode: 'auto', variants: [], internal: false,
      saving: false, error: '', placeholder: '',
    },

    // --- Bereich ---------------------------------------------------------

    lkInit() {
      if (this.area === 'links') this.lkLoad();
      if (this.area === 'templates' && typeof this.tpLoad === 'function') this.tpLoad();
    },

    setArea(area) {
      if (area === 'links' && !this.lkEnabled) area = 'pages';
      if (area === 'templates' && !this.tpEnabled) area = 'pages';
      this.area = area;
      this.showTrash = false;
      // Der Bereich steht in der Adresse, damit Neuladen dort bleibt.
      const url = new URL(window.location.href);
      if (area === 'links') url.searchParams.set('bereich', 'links');
      else if (area === 'templates') url.searchParams.set('bereich', 'vorlagen');
      else url.searchParams.delete('bereich');
      window.history.replaceState(null, '', url);
      if (area === 'links') this.lkLoad();
      if (area === 'templates') this.tpLoad();
    },

    async lkLoad() {
      await Promise.all([this.lkLoadFolders(), this.lkLoadLinks(), this.lkLoadUsage()]);
    },

    async _lkError(r, fallback) {
      const j = await r.json().catch(() => ({}));
      alert(j.error?.message || fallback);
    },

    // --- Ordner ----------------------------------------------------------

    async lkLoadFolders() {
      try {
        const r = await HS.fetch('/api/v1/link-folders');
        if (!r.ok) return;
        const j = await r.json();
        const flat = [];
        const build = (nodes, depth, parentId) => (nodes || []).map(n => {
          flat.push({ id: n.id, name: n.name, parent_id: parentId, depth, link_count: n.link_count || 0 });
          return {
            id: n.id, name: n.name, parent_id: parentId, depth,
            link_count: n.link_count || 0,
            children: build(n.children || [], depth + 1, n.id),
            expanded: !!this.lkUI.expanded[n.id],
          };
        });
        this.lkTree = build(j.data, 0, null);
        this.lkFolders = flat;
        if (this.lkFolderId !== null && !flat.some(f => f.id === this.lkFolderId)) {
          this.lkFolderId = null;
        }
      } catch (e) { console.error(e); }
    },

    lkWalk() {
      const out = [];
      const walk = (list) => {
        for (const n of (list || [])) {
          out.push(n);
          if (n.expanded && n.children.length) walk(n.children);
        }
      };
      walk(this.lkTree);
      return out;
    },

    lkToggle(f) {
      f.expanded = !f.expanded;
      if (f.expanded) this.lkUI.expanded[f.id] = true;
      else delete this.lkUI.expanded[f.id];
      _saveLinkFolderUI(this.lkUI);
    },

    lkOpenFolder(id) {
      this.lkFolderId = id;
      this.lkSearch = '';
      this.lkLoadLinks();
    },

    lkBreadcrumb() {
      const out = [];
      let cur = this.lkFolders.find(f => f.id === this.lkFolderId);
      while (cur) {
        out.unshift(cur);
        cur = this.lkFolders.find(f => f.id === cur.parent_id);
      }
      return out;
    },

    lkSubfolders() {
      if (this.lkSearch.trim()) return [];
      return this.lkFolders.filter(f => f.parent_id === this.lkFolderId);
    },

    lkFolderName(id) {
      const f = this.lkFolders.find(x => x.id === id);
      return f ? f.name : '';
    },

    lkFolderOptions() {
      // Für das Auswahlfeld „Ordner“: eingerückt nach Tiefe.
      return this.lkFolders.map(f => ({ id: f.id, label: '  '.repeat(f.depth) + f.name }));
    },

    async lkNewFolder(parent) {
      const name = prompt(parent ? `Name des Unterordners in "${parent.name}":` : 'Name des neuen Link-Ordners:');
      if (!name || !name.trim()) return;
      const r = await HS.fetch('/api/v1/link-folders', {
        method: 'POST', json: { name: name.trim(), parent_id: parent ? parent.id : null },
      });
      if (!r.ok) return this._lkError(r, 'Anlegen fehlgeschlagen.');
      if (parent) {
        // Von Hand angelegt: den Elternordner öffnen, damit der neue sichtbar ist.
        this.lkUI.expanded[parent.id] = true;
        _saveLinkFolderUI(this.lkUI);
      }
      await this.lkLoadFolders();
    },

    async lkRenameFolder(f) {
      const name = prompt('Neuer Name des Ordners:', f.name);
      if (!name || !name.trim() || name.trim() === f.name) return;
      const r = await HS.fetch(`/api/v1/link-folders/${f.id}`, { method: 'PUT', json: { name: name.trim() } });
      if (!r.ok) return this._lkError(r, 'Umbenennen fehlgeschlagen.');
      await this.lkLoadFolders();
    },

    async lkDeleteFolder(f) {
      if (!confirm(`Ordner "${f.name}" mit allen Unterordnern und Links in den Papierkorb legen?`)) return;
      const r = await HS.fetch(`/api/v1/link-folders/${f.id}`, { method: 'DELETE' });
      if (!r.ok) return this._lkError(r, 'Löschen fehlgeschlagen.');
      if (this.lkFolderId === f.id || this.lkBreadcrumb().some(x => x.id === f.id)) this.lkFolderId = null;
      await this.lkLoad();
    },

    async lkMoveFolder(folderId, parentId) {
      if (folderId === parentId) return;
      const r = await HS.fetch(`/api/v1/link-folders/${folderId}`, { method: 'PUT', json: { parent_id: parentId } });
      if (!r.ok) return this._lkError(r, 'Verschieben fehlgeschlagen.');
      await this.lkLoadFolders();
    },

    // --- Links -----------------------------------------------------------

    async lkLoadLinks() {
      this.lkLoading = true;
      try {
        const params = new URLSearchParams();
        const q = this.lkSearch.trim();
        if (q) params.set('q', q);
        else if (this.lkFolderId !== null) params.set('folder_id', this.lkFolderId);
        else params.set('root', 'true');
        const r = await HS.fetch('/api/v1/links?' + params.toString());
        if (r.ok) {
          const j = await r.json();
          const links = (j.data || []).map(l => ({ ...l, _imgFailed: false }));
          // Kacheln gleiten an ihren neuen Platz (static/js/tile-motion.js).
          if (window.HSMotion) {
            await HSMotion.swap(this.$refs.linkGrid, async () => { this.lkLinks = links; await this.$nextTick(); });
          } else {
            this.lkLinks = links;
          }
        }
      } catch (e) { console.error(e); }
      this.lkLoading = false;
      this.lkSchedulePoll();
    },

    async lkLoadUsage() {
      try {
        const r = await HS.fetch('/api/v1/links/usage');
        if (r.ok) this.lkUsage = (await r.json()).data;
      } catch (e) { /* nur Anzeige */ }
    },

    lkImageVisible(l) {
      return this.showPreviews && l.has_image && !l._imgFailed;
    },

    lkImageSrc(l) {
      const v = encodeURIComponent((l.preview_updated_at || '') + l.image_mode + l.updated_at);
      return `/api/v1/links/${l.id}/image?v=${v}`;
    },

    lkImageIsIcon(l) {
      // Das Favicon ist klein: mittig zeigen statt die Fläche zu füllen.
      if (l.image_mode === 'icon') return true;
      return l.image_mode === 'auto' && !l.internal
        && !l.variants.includes('shot') && !l.variants.includes('site') && l.variants.includes('icon');
    },

    _lkPending() {
      return this.lkLinks.filter(l => l.preview_state === 'pending').map(l => l.id).slice(0, 100);
    },

    lkSchedulePoll() {
      clearTimeout(this._lkPoll);
      if (this.area !== 'links' || !this._lkPending().length) return;
      this._lkPollUntil = Date.now() + 180000;
      this._lkPoll = setTimeout(() => this.lkPoll(), 4000);
    },

    async lkPoll() {
      const ids = this._lkPending();
      if (!ids.length || this.area !== 'links') return;
      try {
        const r = await HS.fetch('/api/v1/links/preview-status?ids=' + ids.join(','));
        if (r.ok) {
          for (const s of ((await r.json()).data || [])) {
            const l = this.lkLinks.find(x => x.id === s.id);
            if (!l) continue;
            const changed = l.preview_state !== s.preview_state
              || l.preview_updated_at !== s.preview_updated_at;
            l.preview_state = s.preview_state;
            l.preview_updated_at = s.preview_updated_at;
            l.has_image = s.has_image;
            l.display_title = s.display_title;
            if (changed) {
              l._imgFailed = false;
              // Die Liste der Varianten kommt nur mit dem ganzen Link.
              this._lkRefreshOne(l.id);
            }
          }
        }
      } catch (e) { /* leise — nächster Versuch */ }
      if (Date.now() < this._lkPollUntil && this._lkPending().length) {
        this._lkPoll = setTimeout(() => this.lkPoll(), 4000);
      }
    },

    async _lkRefreshOne(id) {
      try {
        const r = await HS.fetch(`/api/v1/links/${id}`);
        if (r.ok) this._lkReplace((await r.json()).data);
      } catch (e) { /* leise */ }
    },

    _lkReplace(data) {
      const i = this.lkLinks.findIndex(x => x.id === data.id);
      if (i >= 0) this.lkLinks.splice(i, 1, { ...data, _imgFailed: false });
    },

    // --- Dialog „Link hinzufügen / bearbeiten“ ------------------------------

    lkOpenAdd() {
      this.lkForm = {
        open: true, mode: 'new', id: null, urls: '', url: '', title: '', note: '',
        folder_id: this.lkFolderId ?? '', image_mode: 'auto', variants: [], internal: false,
        saving: false, error: '', placeholder: '',
      };
      this.$nextTick(() => document.getElementById('lk-urls')?.focus());
    },

    lkPaste(evt, text) {
      const lines = (text || '').split(/\r?\n/).map(x => x.trim())
        .filter(x => /^https?:\/\/\S+$/i.test(x));
      if (!lines.length) return;
      evt.preventDefault();
      this.lkOpenAdd();
      this.lkForm.urls = lines.slice(0, 20).join('\n');
    },

    lkOpenEdit(l) {
      this.lkForm = {
        open: true, mode: 'edit', id: l.id, urls: '', url: l.url, title: l.title || '',
        note: l.note || '', folder_id: l.folder_id ?? '', image_mode: l.image_mode,
        variants: [...l.variants], internal: l.internal, saving: false, error: '',
        placeholder: l.fetched_title || l.host,
      };
    },

    lkFormLines() {
      return this.lkForm.urls.split(/\r?\n/).map(s => s.trim()).filter(Boolean);
    },

    async lkSave() {
      const f = this.lkForm;
      if (f.saving) return;
      f.error = '';
      f.saving = true;
      try {
        let r;
        if (f.mode === 'edit') {
          r = await HS.fetch(`/api/v1/links/${f.id}`, {
            method: 'PUT',
            json: {
              url: f.url, title: f.title, note: f.note,
              folder_id: f.folder_id === '' ? null : f.folder_id,
              image_mode: f.image_mode,
            },
          });
        } else {
          const lines = this.lkFormLines();
          if (!lines.length) { f.error = 'Bitte eine Adresse eingeben.'; return; }
          if (lines.length > 20) { f.error = 'Höchstens 20 Adressen auf einmal.'; return; }
          const folder_id = f.folder_id === '' ? null : f.folder_id;
          r = lines.length === 1
            ? await HS.fetch('/api/v1/links', {
                method: 'POST', json: { url: lines[0], title: f.title, note: f.note, folder_id },
              })
            : await HS.fetch('/api/v1/links/bulk', { method: 'POST', json: { urls: lines, folder_id } });
        }
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { f.error = j.error?.message || 'Speichern fehlgeschlagen.'; return; }
        const skipped = j.data?.skipped || [];
        f.open = false;
        await this.lkLoad();
        if (skipped.length) {
          alert('Nicht gespeichert:\n' + skipped.map(s => `${s.url} — ${s.message}`).join('\n'));
        }
      } finally {
        f.saving = false;
      }
    },

    async lkUploadImage(ev) {
      const file = ev.target.files && ev.target.files[0];
      ev.target.value = '';
      if (!file || !this.lkForm.id) return;
      const body = new FormData();
      body.append('file', file);
      const r = await HS.fetch(`/api/v1/links/${this.lkForm.id}/image`, { method: 'POST', body });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { this.lkForm.error = j.error?.message || 'Hochladen fehlgeschlagen.'; return; }
      this.lkForm.image_mode = j.data.image_mode;
      this.lkForm.variants = [...j.data.variants];
      this._lkReplace(j.data);
    },

    async lkRemoveImage() {
      const r = await HS.fetch(`/api/v1/links/${this.lkForm.id}/image`, { method: 'DELETE' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { this.lkForm.error = j.error?.message || 'Entfernen fehlgeschlagen.'; return; }
      this.lkForm.image_mode = j.data.image_mode;
      this.lkForm.variants = [...j.data.variants];
      this._lkReplace(j.data);
    },

    async lkRefresh(l) {
      const r = await HS.fetch(`/api/v1/links/${l.id}/refresh`, { method: 'POST' });
      if (!r.ok) return this._lkError(r, 'Das hat nicht geklappt.');
      this._lkReplace((await r.json()).data);
      this.lkSchedulePoll();
    },

    async lkCopy(l) {
      try { await navigator.clipboard.writeText(l.url); } catch { prompt('Adresse kopieren:', l.url); }
    },

    async lkDelete(l) {
      const r = await HS.fetch(`/api/v1/links/${l.id}`, { method: 'DELETE' });
      if (!r.ok) return this._lkError(r, 'Löschen fehlgeschlagen.');
      this.lkLinks = this.lkLinks.filter(x => x.id !== l.id);
      this.lkLoadFolders();
      this.lkLoadUsage();
    },

    // --- Ziehen ------------------------------------------------------------

    lkLinkDragStart(ev, l) {
      ev.dataTransfer.setData(LINK_DRAG_TYPE, String(l.id));
      ev.dataTransfer.effectAllowed = 'move';
    },

    lkFolderDragStart(ev, f) {
      ev.dataTransfer.setData(LINK_FOLDER_DRAG_TYPE, String(f.id));
      ev.dataTransfer.effectAllowed = 'move';
    },

    // Ablegen auf einem Ordner (Seitenleiste oder Ordner-Knopf); null = oberste Ebene.
    async lkDropOnFolder(ev, folderId) {
      this.lkDragOver = null;
      const linkId = parseInt(ev.dataTransfer.getData(LINK_DRAG_TYPE), 10);
      const draggedFolder = parseInt(ev.dataTransfer.getData(LINK_FOLDER_DRAG_TYPE), 10);
      if (linkId) {
        const r = await HS.fetch('/api/v1/links/move', { method: 'POST', json: { ids: [linkId], folder_id: folderId } });
        if (!r.ok) return this._lkError(r, 'Verschieben fehlgeschlagen.');
        await Promise.all([this.lkLoadFolders(), this.lkLoadLinks()]);
      } else if (draggedFolder) {
        await this.lkMoveFolder(draggedFolder, folderId);
      }
    },

    // Ablegen auf einer anderen Kachel: davor einsortieren.
    async lkDropOnLink(ev, target) {
      this.lkDragOver = null;
      const linkId = parseInt(ev.dataTransfer.getData(LINK_DRAG_TYPE), 10);
      if (!linkId || linkId === target.id || this.lkSearch.trim()) return;
      const ids = this.lkLinks.map(l => l.id).filter(id => id !== linkId);
      const at = ids.indexOf(target.id);
      if (at < 0 || !this.lkLinks.some(l => l.id === linkId)) return;
      ids.splice(at, 0, linkId);
      // Sofort umsortieren, dann speichern.
      this.lkLinks = ids.map(id => this.lkLinks.find(l => l.id === id));
      const r = await HS.fetch('/api/v1/links/reorder', {
        method: 'POST', json: { folder_id: this.lkFolderId, ids },
      });
      if (!r.ok) { await this._lkError(r, 'Sortieren fehlgeschlagen.'); await this.lkLoadLinks(); }
    },

    // --- Papierkorb ----------------------------------------------------------

    async lkLoadTrash() {
      if (!this.lkEnabled) return;
      try {
        const [rl, rf] = await Promise.all([
          HS.fetch('/api/v1/links?trash=true'), HS.fetch('/api/v1/link-folders?trash=true'),
        ]);
        this.lkTrashLinks = rl.ok ? (await rl.json()).data : [];
        this.lkTrashFolders = rf.ok ? (await rf.json()).data : [];
      } catch (e) { console.error(e); }
    },

    async lkRestore(kind, item) {
      const base = kind === 'folder' ? '/api/v1/link-folders' : '/api/v1/links';
      const r = await HS.fetch(`${base}/${item.id}/restore`, { method: 'POST' });
      if (!r.ok) return this._lkError(r, 'Wiederherstellen fehlgeschlagen.');
      await this.lkLoadTrash();
    },

    async lkPurge(kind, item) {
      const what = kind === 'folder'
        ? `Ordner "${item.name}" mit allen Links darin`
        : `Link "${item.display_title}"`;
      if (!confirm(`${what} endgültig löschen? Das lässt sich nicht rückgängig machen.`)) return;
      const base = kind === 'folder' ? '/api/v1/link-folders' : '/api/v1/links';
      const r = await HS.fetch(`${base}/${item.id}?permanent=true`, { method: 'DELETE' });
      if (!r.ok) return this._lkError(r, 'Löschen fehlgeschlagen.');
      await this.lkLoadTrash();
    },
  };
}
