// Postkorb (Alpine.js): Eingang annehmen/ablehnen, Gesendetes zurückziehen.
// API: /api/v1/transfers — siehe app/routers/transfers.py.

function postkorb() {
  return {
    tab: new URLSearchParams(location.search).get('tab') === 'sent' ? 'sent' : 'inbox',
    loading: true,
    error: '',
    flash: '',
    flashLink: false,
    busy: null,             // Transfer-ID, deren Aktion gerade läuft
    inbox: [],              // offene Sendungen
    history: [],            // erledigte Sendungen im Eingang
    sent: [],
    trees: {},              // transferId -> flache Zeilen der Inhaltsansicht
    targets: {},            // transferId -> Ziel-Ordner-ID (String, '' = oberste Ebene)
    folderOptions: [],
    // Hinweis „Links reparieren“ nach dem Annehmen
    relink: null,           // { links, sender, busy, result, later }

    get pendingCount() { return this.inbox.length; },
    get sentPendingCount() { return this.sent.filter(t => t.status === 'pending').length; },

    async init() {
      await Promise.all([this.load(), this.loadFolders()]);
    },

    async _json(r) {
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error?.message || 'Aktion fehlgeschlagen.');
      return j.data;
    },

    async load() {
      this.loading = true;
      this.error = '';
      try {
        const [all, sent] = await Promise.all([
          HS.fetch('/api/v1/transfers/inbox?status=').then(r => this._json(r)),
          HS.fetch('/api/v1/transfers/sent').then(r => this._json(r)),
        ]);
        this.inbox = all.filter(t => t.status === 'pending');
        this.history = all.filter(t => t.status !== 'pending');
        this.sent = sent;
        this.inbox.forEach(t => { if (!(t.id in this.targets)) this.targets[t.id] = ''; });
      } catch (e) {
        this.error = e.message;
      } finally {
        this.loading = false;
        HS.refreshInboxBadge();
      }
    },

    async loadFolders() {
      try {
        const tree = await HS.fetch('/api/v1/folders').then(r => this._json(r));
        const out = [];
        const walk = (nodes, depth) => (nodes || []).forEach(n => {
          out.push({ id: n.id, label: '  '.repeat(depth) + n.name });
          walk(n.children, depth + 1);
        });
        walk(tree, 0);
        this.folderOptions = out;
      } catch (_) { /* Auswahl bleibt "oberste Ebene" */ }
    },

    async toggleTree(t) {
      if (this.trees[t.id]) { this.trees[t.id] = null; return; }
      try {
        const nodes = await HS.fetch(`/api/v1/transfers/${t.id}/manifest`).then(r => this._json(r));
        const rows = [];
        let k = 0;
        const walk = (list, depth) => list.forEach(n => {
          rows.push({ key: k++, depth, type: n.type, name: n.name, kind: n.kind || null, size: n.size_bytes });
          walk(n.children || [], depth + 1);
        });
        walk(nodes, 0);
        this.trees[t.id] = rows;
      } catch (e) {
        this.error = e.message;
      }
    },

    async accept(t) {
      this.busy = t.id;
      this.error = '';
      try {
        const target = this.targets[t.id];
        const d = await HS.fetch(`/api/v1/transfers/${t.id}/accept`, {
          method: 'POST',
          json: { target_folder_id: target ? parseInt(target, 10) : null },
        }).then(r => this._json(r));
        this.flash = `„${t.title}“ übernommen: ${d.pages_created} Seite(n)` +
          (d.folders_created ? ` in ${d.folders_created} Ordner(n)` : '') +
          '. Die Kopie gehört dir und hat einen eigenen, öffentlichen Link.' +
          (d.videos_linked ? ' Eingebettete Videos aus der Sendung laufen jetzt aus deiner eigenen Kopie.' : '');
        this.flashLink = true;
        this.relink = (d.links && d.links.repairable > 0)
          ? { links: d.links, sender: t.sender.display_name, busy: false, result: '', warn: '', later: false }
          : null;
        await this.load();
      } catch (e) {
        this.error = e.message;
      } finally {
        this.busy = null;
      }
    },

    async repairLinks() {
      const r = this.relink;
      if (!r || r.busy) return;
      r.busy = true;
      this.error = '';
      try {
        const d = await HS.fetch('/api/v1/pages/relink', {
          method: 'POST', json: { page_ids: r.links.page_ids },
        }).then(res => this._json(res));
        r.result = `✓ ${d.links_rewritten} Link${d.links_rewritten === 1 ? '' : 's'} in ` +
          `${d.pages_changed} Seite${d.pages_changed === 1 ? '' : 'n'} repariert.`;
        r.warn = d.private_targets
          ? `${d.private_targets} Link${d.private_targets === 1 ? ' zeigt' : 's zeigen'} auf deine Seiten ohne ` +
            'öffentliche Freigabe. Gib sie frei und repariere dann erneut.'
          : '';
      } catch (e) {
        this.error = e.message;
      } finally {
        r.busy = false;
      }
    },

    async decline(t) {
      if (!confirm(`„${t.title}“ von ${t.sender.display_name} ablehnen?`)) return;
      await this._simple(t, 'decline', 'Sendung abgelehnt.');
    },

    async withdraw(t) {
      if (!confirm(`Sendung „${t.title}“ an ${t.recipient.display_name} zurückziehen?`)) return;
      await this._simple(t, 'withdraw', 'Sendung zurückgezogen.');
    },

    async _simple(t, action, message) {
      this.busy = t.id;
      this.error = '';
      try {
        await HS.fetch(`/api/v1/transfers/${t.id}/${action}`, { method: 'POST' }).then(r => this._json(r));
        this.flash = message;
        this.flashLink = false;
        await this.load();
      } catch (e) {
        this.error = e.message;
      } finally {
        this.busy = null;
      }
    },

    summary(t) {
      const pages = `${t.page_count} Seite${t.page_count === 1 ? '' : 'n'}`;
      return t.folder_count ? `${pages} in ${t.folder_count} Ordner${t.folder_count === 1 ? '' : 'n'}` : pages;
    },
    formatDate(iso) {
      return iso ? new Date(iso).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' }) : '';
    },
    formatSize(bytes) {
      if (bytes < 1024) return `${bytes} B`;
      if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
      return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
    },
    statusLabel(s) {
      return { pending: 'offen', accepted: 'angenommen', declined: 'abgelehnt',
               withdrawn: 'zurückgezogen', expired: 'abgelaufen' }[s] || s;
    },
    statusClass(s) {
      return { pending: 'text-bg-primary', accepted: 'text-bg-success', declined: 'text-bg-secondary',
               withdrawn: 'text-bg-secondary', expired: 'text-bg-warning' }[s] || 'text-bg-light';
    },
  };
}
