// Dashboard-Logik (Alpine.js).
// HS.fetch wrappt fetch mit CSRF + JSON; siehe static/js/app.js.

// Persistenter Sidebar-Klapp-Zustand pro Browser.
// Default: alle Ordner eingeklappt. Aktiver Ordner-Pfad wird automatisch geöffnet.
const FOLDER_UI_KEY = 'htmlshare.folderUI.v1';

function _loadFolderUI() {
  try {
    const raw = localStorage.getItem(FOLDER_UI_KEY);
    if (!raw) return { expanded: {} };
    const obj = JSON.parse(raw);
    return { expanded: (obj && typeof obj.expanded === 'object') ? obj.expanded : {} };
  } catch {
    return { expanded: {} };
  }
}

function _saveFolderUI(state) {
  try {
    localStorage.setItem(FOLDER_UI_KEY, JSON.stringify({ expanded: state.expanded || {} }));
  } catch { /* QuotaExceeded o.ae. — leise */ }
}

function dashboard() {
  return {
    // Linksammlung (static/js/links.js): Bereich, Zustand und Aktionen `lk…`.
    ...hsLinks(),
    // Video-Umwandlung (static/js/video_jobs.js): Upload, Dialog, Streifen `vj…`.
    ...hsVideoJobs(),
    // Vorlagen aus Mein Wissen (static/js/templates_area.js): Bereich und Dialog `tp…`.
    ...hsTemplates(),
    // --- Listen-State ---
    loading: true,
    uploading: false,
    uploadStatus: '',
    dragging: false,
    // Touch-Gerät? Auf Touch werden Kacheln/Ordner nur über einen sichtbaren
    // Griff (⠿) gezogen, nicht über die ganze Fläche — sonst wird jedes
    // Scrollwischen als "Verschieben" interpretiert. Desktop (Maus) bleibt
    // unverändert: dort ist die ganze Karte/Zeile ziehbar.
    isTouch: window.matchMedia('(pointer: coarse)').matches,
    folders: [],
    tags: [],
    pages: [],
    folderTree: [],         // nested tree für Sidebar
    folderUI: _loadFolderUI(),   // { expanded: { '<id>': true } }
    folderPaths: {},        // { '<id>': 'Klasse 5 / Mathe' } für die Kacheln
    // Belegung des Kontingents (Balken in der Seitenleiste)
    storage: Object.assign({ used_bytes: 0, quota_bytes: 0 }, window.STORAGE || {}),
    breadcrumb: [],         // Segmente Root -> aktiver Ordner
    folderDragOver: null,   // ID des Folders, über dem gerade gedragt wird
    selected: [],           // page-IDs für Bulk-Aktionen
    selectedFolders: [],    // folder-IDs für Bulk-Aktionen auf Ordner
    filter: {
      folder_id: null,
      tag_id: null,
      search: '',
      // Sortier-Pref kommt aus dem Template-Kontext (users.dashboard_sort),
      // Fallback auf Backend-Default 'title_asc'. Persistenz via
      // POST /api/v1/me/dashboard-sort in changeSort().
      sort: window.DASHBOARD_SORT || 'title_asc',
    },
    // Seitenleiste ab lg eingeklappt? Kommt aus users.sidebar_collapsed,
    // Persistenz via POST /api/v1/me/sidebar in toggleSidebar().
    sidebarCollapsed: window.SIDEBAR_COLLAPSED === true,
    // Kachelbilder anzeigen? Kommt aus users.show_previews, Persistenz via
    // POST /api/v1/me/previews in togglePreviews(). previewsEnabled: erzeugt
    // die Instanz automatische Vorschauen (sonst nur Titelbilder von Hand).
    showPreviews: window.SHOW_PREVIEWS !== false,
    previewsEnabled: window.PREVIEWS_ENABLED === true,
    _previewPoll: null,
    _previewPollUntil: 0,
    // Geführter Rundgang (static/js/tour.js): Beispielkachel, ihr ⋮-Menü und
    // die Mehrfachauswahl-Leiste werden nur während des Rundgangs gezeigt.
    tour: { demo: false, menu: false, bulk: false },
    showTrash: false,       // true = Papierkorb-Ansicht
    trashCount: 0,          // Zähler im Sidebar-Badge
    pagesBase: window.PAGES_BASE || '',
    shareHost: window.SHARE_HOST || '',
    pagesHost: window.PAGES_HOST || '',
    maxVersions: window.MAX_VERSIONS || 10,

    // --- Ordner-Löschen-Modal (selektiv, mit Tri-State) ---
    folderDel: {
      open: false,
      loading: false,
      submitting: false,
      error: '',
      rootId: null,
      rootName: '',
      // Hierarchischer Baum (Original-Struktur) — für Submit-Sammlung.
      tree: null,
      // Linearisierte Liste für die Render-Schleife im Template.
      flat: [],
      summary: { folders: 0, pages: 0 },
    },

    // --- Ordner-Eigenschaften-Modal ---
    folderPropsOpen: false,
    folderTab: 'general',
    folderPropsSaving: false,
    folderPropsError: '',
    folderProps: {
      id: 0, name: '',
      parent_id: null, _origParentId: null,
      share_count: 0, public_share_count: 0,
    },

    // --- Page-Eigenschaften-Modal ---
    propsOpen: false,
    propsTab: 'general',
    propsSaving: false,
    propsError: '',
    props: {
      id: 0, title: '', folder_id: null,
      tag_ids: [], has_cover: false,
      share_count: 0, public_share_count: 0,
    },
    _origTagIds: [],
    coverUploading: false,
    coverBuster: 0,

    // --- Versionen-Modal ---
    versionsOpen: false,
    versions: { id: 0, title: '', list: [], active: 0 },

    // --- Datenschutz-Check (Bericht je Version, Hinweis nach dem Upload) ---
    // Inhalte des Berichts stammen aus hochgeladenen Dateien: nur per x-text.
    privacyModal: { open: false, loading: false, error: '', id: 0, title: '', version: 0, report: null },
    privacyToast: { items: [] },

    // --- Neue-Version-/Update-Modal ---
    // Backend: POST /api/v1/pages/{id}/upload legt v+1 an; Link/Tags/Shares
    // bleiben stabil. UI-Semantik bewusst "nur neue Version".
    updateModal: { open: false, page: null, file: null, busy: false, error: '' },
    fileDragPageId: null,   // Kachel, über der eine externe Datei schwebt (Highlight)
    _updateTargetPage: null, // Merker zwischen Datei-Auswahl-Klick und change-Event

    // --- HTML-Code-einfügen-Modal ---
    // mode 'create' = neue Seite (POST /api/v1/pages), 'version' = neue
    // Version einer bestehenden Seite (POST /api/v1/pages/{id}/upload).
    // Der Code wird clientseitig zu einer index.html-Datei — Backend,
    // Limits und Quota sind dieselben wie beim Datei-Upload.
    pasteModal: {
      open: false, mode: 'create', page: null,
      code: '', title: '', titleTouched: false,
      folder_id: '', is_public: true, wrap: true,
      tab: 'code', previewDoc: '', busy: false, error: '',
    },
    maxUploadBytes: (window.MAX_UPLOAD_MB || 10) * 1024 * 1024,

    // --- YouTube-Video teilen (services/youtube.py) ---
    // page = null: neue Seite (POST /api/v1/youtube); sonst neuer Ausschnitt
    // (PUT /api/v1/youtube/{id}). Titel und Kanal holt der Server (Vorschau).
    // offlineMode: Dialog „Offline vorhalten“ an einer Kachel (ADR 0014);
    // offline: Kästchen beim Anlegen. Grundlage und Bestätigung sind Pflicht.
    ytModal: {
      open: false, page: null, url: '', title: '', titleTouched: false,
      start: '', end: '', folder_id: '', is_public: true,
      found: null, looking: false, busy: false, error: '', _lookedUp: '',
      offline: false, offlineMode: false, preset: 'mittel', rights: '', confirm: false, notify: false,
    },
    YOUTUBE_OFFLINE_ON: !!window.YOUTUBE_OFFLINE,

    // --- GitHub-Modal ---
    ghOpen: false,
    gh: {
      id: 0, title: '', exists: false, has_token: false,
      webhook_url: null, last_synced_at: null, saving: false, error: '',
      form: { repo: '', branch: 'main', file_path: 'index.html', gh_token: '', auto_sync: false },
    },

    // --- Statistik-Modal ---
    statsOpen: false,
    stats: { id: 0, title: '', total: 0, days: 30, range: 30, series: [] },
    _statsChart: null,

    // --- Embed-Modal ---
    embedOpen: false,
    embed: { title: '', url: '', snippet: '' },

    // --- QR-Modal (liegt über Eigenschaften-Modals, „Zurück“ schließt nur es) ---
    qr: { open: false, title: '', src: '', url: '' },
    // „Links reparieren“
    relinkModal: { open: false, imported: false, label: '', count: 0, external: 0,
                   body: null, busy: false, result: '', warn: '', error: '', later: false },

    // --- Standard- und Expertenmodus ---
    // Der Server liefert die sichtbaren Anzeige-Punkte (permissions.UI_ITEMS);
    // das Dashboard fragt nur diese ab. Nur Anzeige, kein Recht.
    ui: Object.assign({ mode: 'expert', show: [] }, window.UI || {}),
    // Hinweis „Es gibt weitere Funktionen“: Ausblenden merkt sich der Browser.
    uiHintHidden: (() => {
      try { return localStorage.getItem('hs.uiModeHintHidden') === '1'; } catch (_) { return false; }
    })(),

    // --- Export + An-Kolleg:in-senden (Postkorb) ---
    // Beides baut serverseitig dasselbe Paket (services/packages.py).
    transfersEnabled: window.TRANSFERS_ENABLED === true,
    // „Eingaben speichern“ im Freigaben-Manager (Admin-Schalter)
    responsesEnabled: window.RESPONSES_ENABLED === true,
    exporting: false,
    sendModal: {
      open: false, pages: [], folders: [],
      q: '', results: [], searched: false, recipients: [],
      listOpen: false, active: -1,
      note: '', busy: false, error: '', done: '',
      sent: [], sentPending: 0, undoing: false, undone: '',
      // Wie in openSend(); ohne Startwert warf das Template beim Laden
      // „sendModal.videos is undefined“ in die Konsole.
      videos: [], withVideos: true,
    },

    // --- Freigaben-Manager (in beiden Eigenschaften-Modals) ---
    shareMgr: {
      kind: null,          // 'page' | 'folder'
      itemId: null,
      itemTitle: '',
      urlPrefix: 'p',      // 'p' | 'f'
      listBase: '',        // /api/v1/{pages|folders}/{id}/shares
      itemBase: '',        // /api/v1/{page-shares|folder-shares}
      list: [],
      loading: false,
      error: '',
      limit: 20,
      editorOpen: false,
      mode: 'create',      // 'create' | 'edit'
      saving: false,
      editorError: '',
      teacherConfirm: false,  // Rückfrage „Material für Lehrkräfte“ sichtbar
      form: {
        id: null, name: '', custom_slug: '', is_public: true,
        password: '', remove_password: false, has_password: false,
        expires_at_local: '', unlimited: false,
        responses_mode: 'off', responses_count: 0,
      },
    },

    // ---------------------------------------------------------------
    // Init
    // ---------------------------------------------------------------

    init() {
      this._bindPostkorbDrop();
    },

    async loadAll() {
      await Promise.all([this.loadFolders(), this.loadTags()]);
      await this.reload();
      this.lkInit();
      this.vjInit();
    },

    async loadFolders() {
      try {
        const r = await HS.fetch('/api/v1/folders');
        const j = await r.json();
        this.folderTree = this._buildTree(j.data, 0);
        // Flacher Reflex für Modale, Move-Dropdowns etc.
        this.folders = this._flatten(j.data, 0);
        this.folderPaths = this._buildFolderPaths(j.data);
      } catch (e) { console.error(e); }
    },

    _buildFolderPaths(nodes) {
      const paths = {};
      const walk = (list, prefix) => {
        for (const n of (list || [])) {
          const path = prefix ? `${prefix} / ${n.name}` : n.name;
          paths[n.id] = path;
          walk(n.children, path);
        }
      };
      walk(nodes, '');
      return paths;
    },

    folderPath(p) {
      // Pfad des Ordners einer Seite; leer, wenn sie in keinem Ordner liegt.
      if (!p || p.folder_id == null) return '';
      return this.folderPaths[p.folder_id] || '';
    },

    // --- Balken „Speicher“ ---
    storagePercent() {
      const s = this.storage;
      if (!(s.quota_bytes > 0)) return s.used_bytes > 0 ? 100 : 0;
      return Math.floor(s.used_bytes * 100 / s.quota_bytes);
    },

    storageLevel() {
      const p = this.storagePercent();
      return p >= 95 ? 'full' : (p >= 80 ? 'warn' : 'ok');
    },

    async loadStorage() {
      try {
        const r = await HS.fetch('/api/v1/me/storage');
        if (r.ok) this.storage = (await r.json()).data;
      } catch (e) { /* Balken bleibt beim letzten Stand */ }
    },

    _buildTree(nodes, depth) {
      return (nodes || []).map(n => ({
        id: n.id,
        name: n.name,
        depth,
        original_name: n.name,
        share_count: n.share_count || 0,
        public_share_count: n.public_share_count || 0,
        primary_share_slug: n.primary_share_slug || null,
        primary_share_id: n.primary_share_id || null,
        children: this._buildTree(n.children || [], depth + 1),
        // Persistierter Klapp-Zustand. Default: eingeklappt.
        expanded: !!this.folderUI.expanded[n.id],
      }));
    },

    toggleExpanded(f) {
      f.expanded = !f.expanded;
      if (f.expanded) {
        this.folderUI.expanded[f.id] = true;
      } else {
        delete this.folderUI.expanded[f.id];
      }
      _saveFolderUI(this.folderUI);
    },

    _findFolderInTree(nodes, id) {
      for (const n of (nodes || [])) {
        if (n.id === id) return n;
        const hit = this._findFolderInTree(n.children, id);
        if (hit) return hit;
      }
      return null;
    },

    _ancestorIdsOf(id) {
      // Liefert die IDs aller Vorfahren von ``id`` (ohne id selbst).
      // Wir nutzen die Flach-Repräsentation, weil sie depth + Reihenfolge
      // bewahrt: vorgänger in der DFS-Liste mit kleinerer depth = Vorfahre.
      const flat = [];
      const walk = (list, depth, parents) => {
        for (const n of (list || [])) {
          flat.push({ id: n.id, depth, parents: [...parents] });
          walk(n.children, depth + 1, [...parents, n.id]);
        }
      };
      walk(this.folderTree, 0, []);
      const hit = flat.find(x => x.id === id);
      return hit ? hit.parents : [];
    },

    async setActiveFolder(id) {
      // Setzt aktiven Ordner, expandiert alle Vorfahren, laedt Breadcrumb.
      this.filter.folder_id = id;
      if (id === null) {
        this.breadcrumb = [];
      } else {
        // Vorfahren in der Sidebar auf "expanded" zwingen, damit der aktive
        // Knoten sichtbar wird.
        const ancestors = this._ancestorIdsOf(id);
        let changed = false;
        for (const aid of ancestors) {
          if (!this.folderUI.expanded[aid]) {
            this.folderUI.expanded[aid] = true;
            changed = true;
          }
          const node = this._findFolderInTree(this.folderTree, aid);
          if (node) node.expanded = true;
        }
        if (changed) _saveFolderUI(this.folderUI);
        // Breadcrumb laden
        try {
          const r = await HS.fetch(`/api/v1/folders/${id}/breadcrumb`);
          if (r.ok) {
            const j = await r.json();
            this.breadcrumb = j.data || [];
          } else {
            this.breadcrumb = [];
          }
        } catch (e) {
          console.error(e);
          this.breadcrumb = [];
        }
      }
      await this.reload();
    },

    closeSidebar() {
      // Schließt die Seitenleisten-Schublade nach einer Auswahl, damit das
      // Ergebnis sofort sichtbar ist. Ab lg ist die Seitenleiste eine normale
      // Spalte — dann nichts tun.
      if (!window.matchMedia('(max-width: 991.98px)').matches) return;
      const el = document.getElementById('hl-sidebar');
      if (el && window.bootstrap) bootstrap.Offcanvas.getInstance(el)?.hide();
    },

    currentViewLabel() {
      // Text neben dem Schubladen-Button: aktuelle Ansicht (+ aktiver Tag).
      let label = 'Alle Seiten';
      if (this.showTrash) {
        label = 'Papierkorb';
      } else if (this.area === 'links') {
        return this.lkFolderId === null ? 'Linksammlung' : this.lkFolderName(this.lkFolderId);
      } else if (this.area === 'templates') {
        return 'Vorlagen';
      } else if (this.filter.folder_id !== null) {
        const f = this.folders.find(x => x.id === this.filter.folder_id);
        if (f) label = f.name;
      }
      const t = this.filter.tag_id !== null && this.tags.find(x => x.id === this.filter.tag_id);
      if (t) label += ` · Tag: ${t.name}`;
      return label;
    },

    _walkTree(nodes) {
      // Linearisiert den Tree für das x-for in der Sidebar, respektiert `expanded`.
      const out = [];
      const walk = (list) => {
        for (const n of (list || [])) {
          out.push(n);
          if (n.expanded && n.children?.length) walk(n.children);
        }
      };
      walk(nodes);
      return out;
    },

    _flatten(nodes, depth) {
      const out = [];
      for (const n of (nodes || [])) {
        out.push({
          id: n.id,
          name: '— '.repeat(depth) + n.name,
          original_name: n.name,
          share_count: n.share_count || 0,
          public_share_count: n.public_share_count || 0,
          primary_share_slug: n.primary_share_slug || null,
          primary_share_id: n.primary_share_id || null,
        });
        if (n.children) out.push(...this._flatten(n.children, depth + 1));
      }
      return out;
    },

    async loadTags() {
      try {
        const r = await HS.fetch('/api/v1/tags');
        const j = await r.json();
        this.tags = j.data;
      } catch (e) { console.error(e); }
    },

    async reload() {
      // Liegen schon Kacheln da, bleiben sie beim Nachladen stehen und
      // gleiten danach an ihren neuen Platz (static/js/tile-motion.js).
      // Dauert das Laden länger, kommt wie bisher der Ladekreis.
      const grid = this.$refs.pageGrid;
      const smooth = !this.loading && this.pages.length > 0 && window.HSMotion && HSMotion.enabled();
      let slow = null;
      if (smooth) slow = setTimeout(() => { this.loading = true; }, 400);
      else this.loading = true;
      try {
        const params = new URLSearchParams();
        if (this.filter.folder_id !== null) params.set('folder_id', this.filter.folder_id);
        if (this.filter.tag_id !== null)    params.set('tag_id', this.filter.tag_id);
        if (this.filter.search)             params.set('search', this.filter.search);
        if (this.showTrash)                 params.set('deleted', 'true');
        // Trash ignoriert order_by serverseitig (deleted_at DESC fix) — also
        // sparen wir uns den Roundtrip-Lärm und schicken's nur außerhalb Trash.
        if (!this.showTrash && this.filter.sort) params.set('order_by', this.filter.sort);
        const r = await HS.fetch('/api/v1/pages?' + params.toString());
        const j = await r.json();
        const pages = j.data || [];
        clearTimeout(slow);
        if (this.loading) {
          this.pages = pages;
        } else {
          await HSMotion.swap(grid, async () => { this.pages = pages; await this.$nextTick(); });
        }
        // Trash-Count parallel updaten (nur wenn nicht selbst im Trash-View)
        if (!this.showTrash) {
          const t = await HS.fetch('/api/v1/pages?deleted=true&limit=1');
          if (t.ok) {
            const tj = await t.json();
            this.trashCount = tj.meta?.pagination?.total ?? 0;
          }
        } else {
          this.trashCount = this.pages.length;
        }
      } catch (e) {
        console.error(e);
      } finally {
        clearTimeout(slow);
        if (this.loading) {
          this.loading = false;
          // Nach dem Ladekreis steigen die Kacheln auf. Alpine blendet das
          // Raster erst kurz nach $nextTick ein, darum ein Bild später (noch
          // vor dem Zeichnen, also ohne Aufblitzen).
          if (window.HSMotion) this.$nextTick(() => requestAnimationFrame(() => HSMotion.rise(grid)));
        }
      }
      // Nach Hochladen, Löschen, Wiederherstellen ändert sich die Belegung.
      this.loadStorage();
      this.schedulePreviewPoll();
    },

    // ---------------------------------------------------------------
    // Vorschaubilder auf den Kacheln
    // ---------------------------------------------------------------

    tileImageVisible(p) {
      return this.showPreviews && (p.has_cover || this.previewsEnabled);
    },

    // Titelbild von Hand hat Vorrang; sonst die automatische Vorschau.
    // null = Platzhalter zeigen.
    tileImageUrl(p) {
      if (p._imgFailed) return null;
      if (p.has_cover) return `/api/v1/pages/${p.id}/cover?v=${encodeURIComponent(p.updated_at)}`;
      if (p.preview_state === 'ready') {
        return `/api/v1/pages/${p.id}/preview?v=${encodeURIComponent(p.preview_updated_at || '')}`;
      }
      return null;
    },

    _pendingPreviewIds() {
      return this.pages
        .filter(p => p.preview_state === 'pending' && !p.has_cover)
        .map(p => p.id)
        .slice(0, 100);
    },

    // Nach einem Upload entsteht das Bild im Hintergrund. Solange sichtbare
    // Kacheln darauf warten, alle 4 s nachfragen — höchstens 2 Minuten.
    schedulePreviewPoll() {
      clearTimeout(this._previewPoll);
      if (!this.showPreviews || !this.previewsEnabled) return;
      if (!this._pendingPreviewIds().length) return;
      this._previewPollUntil = Date.now() + 120000;
      this._previewPoll = setTimeout(() => this.pollPreviews(), 4000);
    },

    async pollPreviews() {
      const ids = this._pendingPreviewIds();
      if (!ids.length || !this.showPreviews) return;
      try {
        const r = await HS.fetch('/api/v1/pages/preview-status?ids=' + ids.join(','));
        if (r.ok) {
          const j = await r.json();
          for (const s of (j.data || [])) {
            const p = this.pages.find(x => x.id === s.id);
            if (p && p.preview_state !== s.preview_state) {
              p.preview_state = s.preview_state;
              p.preview_updated_at = s.preview_updated_at;
              p._imgFailed = false;
            }
          }
        }
      } catch (e) { /* leise — nächster Versuch oder nächstes Laden */ }
      if (Date.now() < this._previewPollUntil && this._pendingPreviewIds().length) {
        this._previewPoll = setTimeout(() => this.pollPreviews(), 4000);
      }
    },

    async togglePreviews() {
      this.showPreviews = !this.showPreviews;
      this.schedulePreviewPoll();
      // Wie toggleSidebar(): Fehlschlag still hinnehmen, die UI hat schon umgeschaltet.
      try {
        const fd = new FormData();
        fd.append('show', this.showPreviews ? 'true' : 'false');
        await HS.fetch('/api/v1/me/previews', { method: 'POST', body: fd });
      } catch (e) { /* leise */ }
    },

    async changeSort() {
      // Server-Pref aktualisieren (Form-encoded, cookie-only — siehe me.py).
      // Bei Fehlschlag/403 still bleiben: der lokale Reload sortiert ohnehin
      // direkt um, Persistenz ist nice-to-have.
      try {
        const fd = new FormData();
        fd.append('pref', this.filter.sort);
        await HS.fetch('/api/v1/me/dashboard-sort', { method: 'POST', body: fd });
      } catch (e) { /* leise */ }
      await this.reload();
    },

    async toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed;
      // Wie changeSort(): Fehlschlag still hinnehmen, die UI hat schon umgeschaltet.
      try {
        const fd = new FormData();
        fd.append('collapsed', this.sidebarCollapsed ? 'true' : 'false');
        await HS.fetch('/api/v1/me/sidebar', { method: 'POST', body: fd });
      } catch (e) { /* leise */ }
    },

    // ---------------------------------------------------------------
    // Upload
    // ---------------------------------------------------------------

    handleFiles(files) {
      if (!files || files.length === 0) return;
      this.uploadOne(files[0]);
    },

    handleDrop(evt) {
      this.handleFiles(evt.dataTransfer.files);
    },

    // SCORM-Knopf: dasselbe wie uploadOne, aber das Paket MUSS ein
    // SCORM-Paket sein (kind=scorm). Die Dropzone schickt kind=auto.
    async uploadScorm(file) {
      if (!file) return;
      if (!/\.zip$/i.test(file.name)) {
        alert('Bitte die ZIP-Datei des SCORM-Pakets auswählen.');
        return;
      }
      return this.uploadOne(file, 'scorm');
    },

    async uploadOne(file, kind) {
      // Videos gehen bei eingeschalteter Umwandlung als Auftrag mit Dialog.
      if (!kind && this.vjHandles(file)) {
        return this.vjUpload(file, { folder_id: this.filter.folder_id });
      }
      this.uploading = true;
      this.uploadStatus = file.name;
      try {
        const fd = new FormData();
        fd.append('file', file);
        fd.append('kind', kind || 'auto');
        fd.append('title', file.name.replace(/\.[^.]+$/, ''));
        if (this.filter.folder_id !== null) fd.append('folder_id', this.filter.folder_id);
        fd.append('is_public', 'true');
        const r = await HS.fetch('/api/v1/pages', { method: 'POST', body: fd });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          alert(j.error?.message || 'Upload fehlgeschlagen.');
        } else {
          const j = await r.json().catch(() => ({}));
          this._notePrivacyFromPage(j.data);
          await this.reload();
        }
      } catch (e) {
        alert('Netzwerk-Fehler beim Upload.');
      } finally {
        this.uploading = false;
        this.uploadStatus = '';
      }
    },

    // ---------------------------------------------------------------
    // Neue Version einer bestehenden Seite (Update)
    // Drei Wege (Dropdown, Versionen-Modal, DnD auf Kachel) münden alle
    // in promptUpdate() -> Bestätigungs-Dialog -> confirmUpdate().
    // ---------------------------------------------------------------

    // Externe Datei vs. internes Verschieben unterscheiden: interne Drags
    // tragen eigene MIME-Typen (siehe onPageDragStart/onFolderDragStart),
    // ein Datei-Drop vom Desktop bringt 'Files' mit.
    _isExternalFileDrag(evt) {
      const t = evt.dataTransfer && evt.dataTransfer.types;
      if (!t) return false;
      const has = (x) => Array.prototype.indexOf.call(t, x) >= 0;
      if (has('text/x-htmlshare-pages') || has('text/x-htmlshare-folder')) return false;
      return has('Files');
    },

    onTileFileDragOver(evt, p) {
      if (this.showTrash) return;
      if (!this._isExternalFileDrag(evt)) return;  // internes Verschieben nicht stören
      evt.preventDefault();
      evt.dataTransfer.dropEffect = 'copy';
      this.fileDragPageId = p.id;
    },

    onTileFileDragLeave(evt, p) {
      if (this.fileDragPageId === p.id) this.fileDragPageId = null;
    },

    onTileFileDrop(evt, p) {
      if (this.showTrash) return;
      if (!this._isExternalFileDrag(evt)) return;
      evt.preventDefault();
      evt.stopPropagation();  // Grid-/Zone-Upload (neue Seite) nicht zusätzlich auslösen
      this.fileDragPageId = null;
      const f = evt.dataTransfer.files && evt.dataTransfer.files[0];
      if (f) this.promptUpdate(p, f);
    },

    // Weg A (Dropdown) und B (Versionen-Modal): verstecktes Input auslösen.
    pickUpdateFile(p) {
      this._updateTargetPage = p;
      this.$refs.updateInput.value = '';
      this.$refs.updateInput.click();
    },

    onUpdateInputChange(evt) {
      const f = evt.target.files && evt.target.files[0];
      const p = this._updateTargetPage;
      this._updateTargetPage = null;
      if (f && p) this.promptUpdate(p, f);
    },

    promptUpdate(p, file) {
      this.updateModal = { open: true, page: p, file, busy: false, error: '' };
    },

    cancelUpdate() {
      this.updateModal = { open: false, page: null, file: null, busy: false, error: '' };
    },

    async confirmUpdate() {
      const m = this.updateModal;
      if (!m.page || !m.file || m.busy) return;
      // Neue Version eines Videos: ebenfalls als Auftrag mit Dialog.
      if (m.page.kind === 'video' && this.vjHandles(m.file)) {
        const page = m.page, file = m.file;
        this.cancelUpdate();
        return this.vjUpload(file, { page_id: page.id, title: page.title });
      }
      m.busy = true;
      m.error = '';
      try {
        const fd = new FormData();
        fd.append('file', m.file);
        const r = await HS.fetch(`/api/v1/pages/${m.page.id}/upload`, { method: 'POST', body: fd });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          m.error = (j.error && j.error.message) || 'Upload fehlgeschlagen.';
          m.busy = false;
          return;
        }
        const pid = m.page.id;
        const title = m.page.title;
        const j = await r.json().catch(() => ({}));
        this.cancelUpdate();
        this._notePrivacyFromVersion(pid, title, j.data);
        await this._afterVersionUpload(pid);
      } catch (e) {
        m.error = 'Netzwerk-Fehler beim Upload.';
        m.busy = false;
      }
    },

    async _afterVersionUpload(pid) {
      await this.reload();
      // Versionen-Modal derselben Seite offen? Liste + aktive Version mitziehen.
      if (this.versionsOpen && this.versions.id === pid) {
        const pr = await HS.fetch(`/api/v1/pages/${pid}`);
        if (pr.ok) { const j = await pr.json(); this.versions.active = j.data.active_version; }
        const vr = await HS.fetch(`/api/v1/pages/${pid}/versions`);
        if (vr.ok) { const j = await vr.json(); this.versions.list = j.data || []; }
      }
    },

    // ---------------------------------------------------------------
    // HTML-Code einfügen (Paste statt Datei)
    // Einstiege: Button "Code einfügen", Strg+V im Dashboard, Link in der
    // Ablagezone, "Neue Version aus Code" im Kachel-Dropdown.
    // ---------------------------------------------------------------

    openPaste(page = null, code = '') {
      this.pasteModal = {
        open: true,
        mode: page ? 'version' : 'create',
        page,
        code: '',
        title: '',
        titleTouched: false,
        folder_id: this.filter.folder_id === null ? '' : String(this.filter.folder_id),
        is_public: true,
        wrap: true,
        tab: 'code',
        previewDoc: '',
        busy: false,
        error: '',
      };
      this.onPasteCodeInput(code);
      this.$nextTick(() => this.$refs.pasteCode && this.$refs.pasteCode.focus());
    },

    closePaste(force = false) {
      const m = this.pasteModal;
      if (m.busy) return;
      if (!force && m.code.trim() && !confirm('Eingefügten Code verwerfen?')) return;
      this.pasteModal = { ...m, open: false, code: '', previewDoc: '' };
    },

    // Strg+V irgendwo im Dashboard (nicht in Eingabefeldern, nicht bei
    // offenem Modal): sieht der Text nach HTML aus, öffnet das Modal.
    onGlobalPaste(evt) {
      if (this.showTrash || this._anyModalOpen()) return;
      const t = evt.target;
      if (t && (t.closest('input, textarea, select, [contenteditable=""], [contenteditable="true"]'))) return;
      const text = evt.clipboardData ? evt.clipboardData.getData('text/plain') : '';
      // In der Linksammlung öffnet eine eingefügte Adresse den Dialog „Link hinzufügen“.
      if (this.area === 'links') return this.lkPaste(evt, text);
      // Eine YouTube-Adresse schlägt „YouTube-Video teilen“ vor.
      if (window.YOUTUBE_CREATE && this._looksLikeYoutube(text)) {
        evt.preventDefault();
        return this.openYoutube(null, text.trim());
      }
      if (!text || !this._looksLikeHtml(text)) return;
      evt.preventDefault();
      this.openPaste(null, text);
    },

    _anyModalOpen() {
      return this.lkForm.open || this.pasteModal.open || this.ytModal.open || this.updateModal.open || this.propsOpen
        || this.folderPropsOpen || this.versionsOpen || this.ghOpen
        || this.statsOpen || this.embedOpen || this.qr.open || this.folderDel.open
        || this.privacyModal.open
        || !!document.querySelector('.modal.show');
    },

    _looksLikeYoutube(text) {
      const t = (text || '').trim();
      if (!t || t.length > 2000 || /\s/.test(t)) return false;
      return /^(https?:\/\/)?(www\.|m\.|music\.)?(youtube\.com|youtube-nocookie\.com|youtu\.be)\//i.test(t);
    },

    // --- YouTube-Seiten -------------------------------------------------
    youtubeClip(p) {
      const y = p && p.youtube;
      if (!y || !(y.start_s || y.end_s)) return '';
      const fmt = (s) => {
        s = Math.max(0, Math.floor(s || 0));
        const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
        const pad = (n) => String(n).padStart(2, '0');
        return h ? `${h}:${pad(m)}:${pad(sec)}` : `${m}:${pad(sec)}`;
      };
      return `${fmt(y.start_s)}–${y.end_s ? fmt(y.end_s) : 'Ende'}`;
    },

    youtubeBadgeTitle(p) {
      const y = p.youtube || {};
      let t = this.youtubeOffline(p)
        ? 'YouTube-Video, offline vorgehalten – Schüler:innen sehen das Video von diesem Server, YouTube lädt nie.'
        : 'YouTube-Video – Schüler:innen sehen zuerst eine Seite dieses Servers, YouTube lädt erst nach dem Klick.';
      if (y.title) t += `\nVideo: ${y.title}`;
      if (y.channel) t += ` (${y.channel})`;
      const clip = this.youtubeClip(p);
      if (clip) t += `\nAusschnitt: ${clip}`;
      return t;
    },

    youtubeOffline(p) {
      return !!(p && p.kind === 'youtube' && p.youtube && p.youtube.mode === 'offline');
    },

    ytOfflineVisible() {
      const m = this.ytModal;
      return this.YOUTUBE_OFFLINE_ON && (!m.page || m.offlineMode) && (m.looking || (m.found && m.found.offline));
    },

    // Sekunden aus „m:ss“, „h:mm:ss“ oder einer Zahl; leer → null.
    _ytSecs(v) {
      const t = String(v || '').trim();
      if (!t) return null;
      if (!/^\d+(:\d{1,2}){0,2}$/.test(t)) return NaN;
      return t.split(':').reduce((acc, part) => acc * 60 + Number(part), 0);
    },

    // Grenze in Minuten, wenn der gewählte Ausschnitt für die Offline-Kopie
    // zu lang ist (Umwandlung nimmt höchstens max_clip_s), sonst 0.
    ytOfflineClipTooLong() {
      const m = this.ytModal;
      const o = m.found && m.found.offline;
      if (!o || !o.allowed || !o.max_clip_s || !o.duration_s) return 0;
      const start = this._ytSecs(m.start) || 0;
      const endRaw = this._ytSecs(m.end);
      if (Number.isNaN(start) || Number.isNaN(endRaw)) return 0;  // meldet der Server
      const end = endRaw ? Math.min(endRaw, o.duration_s) : o.duration_s;
      return end - start > o.max_clip_s ? Math.floor(o.max_clip_s / 60) : 0;
    },

    ytOfflineWanted() {
      const m = this.ytModal;
      return !!(m.found && m.found.offline && m.found.offline.allowed && (m.offlineMode || m.offline));
    },

    openYoutubeOffline(p) {
      this.openYoutube(p);
      const y = p.youtube || {};
      this.ytModal.offlineMode = true;
      this.ytModal.url = `https://www.youtube.com/watch?v=${y.video_id || ''}`;
      this.ytLookup();
    },

    async removeYoutubeOffline(p) {
      if (!confirm('Die Offline-Kopie löschen? Danach lädt das Video wieder von YouTube, wenn jemand auf „Abspielen“ klickt. Der Link bleibt gleich.')) return;
      const r = await HS.fetch(`/api/v1/youtube/${p.id}/offline`, { method: 'DELETE' });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) { alert((j.error && j.error.message) || 'Das hat nicht geklappt.'); return; }
      await this._afterVersionUpload(p.id);
    },

    // Offline vorhalten beauftragen; liefert eine Fehlermeldung oder ''.
    async _ytStartOffline(pageId) {
      const m = this.ytModal;
      const r = await HS.fetch(`/api/v1/youtube/${pageId}/offline`, {
        method: 'POST',
        json: { preset: m.preset, rights_basis: m.rights, confirm: !!m.confirm, notify_mail: !!m.notify },
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) return (j.error && j.error.message) || 'Offline vorhalten hat nicht geklappt.';
      if (this._vjUpsert) { this._vjUpsert(j.data); this.vjSchedule(); }
      return '';
    },

    openYoutube(p = null, url = '') {
      const y = (p && p.youtube) || {};
      const clipStr = (s) => (s ? this.youtubeClip({ youtube: { start_s: s, end_s: null } }).split('–')[0] : '');
      this.ytModal = {
        open: true, page: p, url: url || '', title: '', titleTouched: false,
        start: p ? clipStr(y.start_s) : '', end: p ? clipStr(y.end_s) : '',
        folder_id: p ? '' : (this.filter.folder_id !== null && this.filter.folder_id !== undefined ? String(this.filter.folder_id) : ''),
        is_public: true, found: null, looking: false, busy: false, error: '', _lookedUp: '',
        offline: false, offlineMode: false, preset: 'mittel', rights: '', confirm: false, notify: false,
      };
      if (!p) {
        this.$nextTick(() => { if (this.$refs.ytUrl) this.$refs.ytUrl.focus(); });
        if (url) this.ytLookup();
      }
    },

    closeYoutube() {
      if (this.ytModal.busy) return;
      this.ytModal = { ...this.ytModal, open: false };
    },

    async ytLookup() {
      const m = this.ytModal;
      const url = (m.url || '').trim();
      if (!url || url === m._lookedUp) return;
      m._lookedUp = url;
      m.looking = true;
      m.error = '';
      m.found = null;
      try {
        const r = await HS.fetch('/api/v1/youtube/preview', { method: 'POST', json: { url } });
        const j = await r.json().catch(() => ({}));
        if (url !== (this.ytModal.url || '').trim()) return;
        if (!r.ok) {
          m.error = (j.error && j.error.message) || 'Das Video wurde nicht gefunden.';
          return;
        }
        m.found = j.data;
        if (j.data.offline && j.data.offline.license === 'cc-by' && !m.rights) m.rights = 'license';
        if (!m.titleTouched && j.data.title) m.title = j.data.title;
        if (!m.start && j.data.start_s) m.start = this.youtubeClip({ youtube: { start_s: j.data.start_s } }).split('–')[0];
      } catch (e) {
        m.error = 'Netzwerk-Fehler bei der Suche nach dem Video.';
      } finally {
        m.looking = false;
      }
    },

    async submitYoutube() {
      const m = this.ytModal;
      if (m.busy) return;
      if (!m.page && !(m.url || '').trim()) { m.error = 'Bitte die Adresse des Videos einfügen.'; return; }
      const offline = this.ytOfflineWanted();
      if (m.offlineMode && !offline) { m.error = 'Offline vorhalten geht für dieses Video gerade nicht.'; return; }
      if (offline && !m.rights) { m.error = 'Bitte wähle, worauf du dich stützt.'; return; }
      if (offline && !m.confirm) { m.error = 'Bitte bestätige, dass du das Video so nutzen darfst.'; return; }
      const limit = offline ? this.ytOfflineClipTooLong() : 0;
      if (limit) {
        m.error = m.offlineMode
          ? `Offline vorhalten geht bis ${limit} Minuten. Ändere vorher den Ausschnitt (⋮ → Ausschnitt ändern).`
          : `Offline vorhalten geht bis ${limit} Minuten. Wähle oben Start und Ende für einen kürzeren Ausschnitt.`;
        return;
      }
      m.busy = true;
      m.error = '';
      try {
        if (m.offlineMode) {
          const err = await this._ytStartOffline(m.page.id);
          m.busy = false;
          if (err) { m.error = err; return; }
          this.closeYoutube();
          return;
        }
        let r;
        if (m.page) {
          r = await HS.fetch(`/api/v1/youtube/${m.page.id}`, {
            method: 'PUT', json: { start: m.start || null, end: m.end || null },
          });
        } else {
          r = await HS.fetch('/api/v1/youtube', {
            method: 'POST',
            json: {
              url: m.url.trim(), title: (m.title || '').trim() || null,
              start: m.start || null, end: m.end || null,
              folder_id: m.folder_id !== '' ? Number(m.folder_id) : null,
              is_public: !!m.is_public,
            },
          });
        }
        const j = await r.json().catch(() => ({}));
        m.busy = false;
        if (!r.ok) {
          m.error = (j.error && j.error.message) || 'Speichern fehlgeschlagen.';
          return;
        }
        const pid = m.page && m.page.id;
        let offlineError = '';
        if (!pid && offline && j.data && j.data.id) offlineError = await this._ytStartOffline(j.data.id);
        this.closeYoutube();
        if (pid) await this._afterVersionUpload(pid);
        else await this.reload();
        if (offlineError) alert('Die Seite ist angelegt; sie verweist auf YouTube. Offline vorhalten hat nicht geklappt: ' + offlineError);
      } catch (e) {
        m.busy = false;
        m.error = 'Netzwerk-Fehler beim Speichern.';
      }
    },

    _looksLikeHtml(text) {
      const head = text.slice(0, 4000);
      if (/<!doctype\s+html|<html[\s>]|<head[\s>]|<body[\s>]/i.test(head)) return true;
      // Fragment: beginnt mit einem Tag und endet mit einem schließenden Tag.
      return /^\s*<[a-z!]/i.test(text) && /<\/[a-z][a-z0-9-]*>\s*$/i.test(text);
    },

    _isFragment(code) {
      return !/<!doctype\s+html|<html[\s>]/i.test(code);
    },

    _extractTitle(code) {
      const m = code.match(/<title[^>]*>([\s\S]*?)<\/title>/i)
             || code.match(/<h1[^>]*>([\s\S]*?)<\/h1>/i);
      if (!m) return '';
      const doc = new DOMParser().parseFromString(m[1], 'text/html');
      return (doc.body.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 200);
    },

    onPasteCodeInput(code) {
      const m = this.pasteModal;
      m.code = code;
      m.error = '';
      if (m.mode === 'create' && !m.titleTouched) m.title = this._extractTitle(code);
    },

    // Endgültiges Dokument: Fragmente optional in ein Grundgerüst mit
    // UTF-8 + viewport einbetten (sonst Umlaut-/Mobil-Probleme).
    pasteDocument() {
      const m = this.pasteModal;
      if (!(m.wrap && this.pasteIsFragment())) return m.code;
      const esc = (s) => s.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
      const title = esc(m.title.trim() || (m.page && m.page.title) || 'Seite');
      return '<!DOCTYPE html>\n<html lang="de">\n<head>\n'
        + '<meta charset="utf-8">\n'
        + '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        + `<title>${title}</title>\n</head>\n<body>\n${m.code}\n</body>\n</html>\n`;
    },

    pasteIsFragment() {
      return this.pasteModal.code.trim() !== '' && this._isFragment(this.pasteModal.code);
    },

    pasteBytes() {
      return new Blob([this.pasteDocument()]).size;
    },

    showPastePreview() {
      this.pasteModal.previewDoc = this.pasteDocument();
      this.pasteModal.tab = 'preview';
    },

    async submitPaste() {
      const m = this.pasteModal;
      if (m.busy) return;
      if (!m.code.trim()) { m.error = 'Bitte HTML-Code einfügen.'; return; }
      if (m.mode === 'create' && !m.title.trim()) { m.error = 'Bitte einen Titel angeben.'; return; }
      const doc = this.pasteDocument();
      const file = new File([doc], 'index.html', { type: 'text/html' });
      if (file.size > this.maxUploadBytes) {
        m.error = `Code ist zu groß (${this.formatBytes(file.size)}, max. ${this.formatBytes(this.maxUploadBytes)}).`;
        return;
      }
      m.busy = true;
      m.error = '';
      try {
        const fd = new FormData();
        fd.append('file', file);
        let url = '/api/v1/pages';
        if (m.mode === 'version') {
          url = `/api/v1/pages/${m.page.id}/upload`;
        } else {
          fd.append('title', m.title.trim());
          if (m.folder_id !== '') fd.append('folder_id', m.folder_id);
          fd.append('is_public', m.is_public ? 'true' : 'false');
        }
        const r = await HS.fetch(url, { method: 'POST', body: fd });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          m.error = (j.error && j.error.message) || 'Veröffentlichen fehlgeschlagen.';
          m.busy = false;
          return;
        }
        m.busy = false;
        const pid = m.page && m.page.id;
        const j = await r.json().catch(() => ({}));
        if (pid) this._notePrivacyFromVersion(pid, m.page.title, j.data);
        else this._notePrivacyFromPage(j.data);
        this.closePaste(true);
        if (pid) await this._afterVersionUpload(pid);
        else await this.reload();
      } catch (e) {
        m.error = 'Netzwerk-Fehler beim Veröffentlichen.';
        m.busy = false;
      }
    },

    // Struktur-Import: ZIP mit Ordnern/Unterordnern → virtuelle Ordner,
    // jede HTML-Datei wird eine eigene Seite. Importiert in den aktuell
    // gewählten Ordner (filter.folder_id) bzw. in die Wurzel.
    async importZip(file) {
      if (!file) return;
      if (!/\.zip$/i.test(file.name)) {
        return alert('Bitte eine ZIP-Datei auswählen.');
      }
      this.uploading = true;
      this.uploadStatus = 'Import: ' + file.name;
      try {
        const fd = new FormData();
        fd.append('file', file);
        if (this.filter.folder_id !== null) fd.append('target_folder_id', this.filter.folder_id);
        const r = await HS.fetch('/api/v1/imports/zip', { method: 'POST', body: fd });
        const j = await r.json().catch(() => ({}));
        if (!r.ok && j.error?.code === 'IS_BACKUP') {
          // Sicherung je Konto: wird im Profil eingespielt, nicht hier.
          if (confirm('Das ist eine Sicherung deines Kontos. Sie wird im Profil unter '
              + '„Sicherung einspielen“ eingespielt. Jetzt dorthin wechseln?')) {
            window.location.href = '/profil#sicherung';
          }
        } else if (!r.ok) {
          alert(j.error?.message || 'Import fehlgeschlagen.');
        } else {
          const d = j.data || {};
          let msg = `Import abgeschlossen: ${d.pages_created} Seite(n) in ${d.folders_created} Ordner(n) angelegt.`;
          if (d.mode === 'package') {
            msg = `Paket importiert: ${d.pages_created} Seite(n)` +
              (d.folders_created ? ` in ${d.folders_created} Ordner(n)` : '') +
              '. Jede Seite hat einen eigenen, öffentlichen Link.';
            if (d.videos_linked) {
              msg += `\n${d.videos_linked} Video-Einbettung(en) zeigen jetzt auf deine eigene Kopie.`;
            }
          }
          if (d.skipped && d.skipped.length) {
            msg += `\n${d.skipped.length} Eintrag/Einträge übersprungen (keine HTML-Datei).`;
          }
          await this.loadFolders();
          await this.reload();
          if (d.links && d.links.repairable > 0) {
            // Statt alert: kleines Modal mit Angebot zum Reparieren.
            this.openRelink({ links: d.links });
          } else {
            alert(msg);
          }
        }
      } catch (e) {
        alert('Netzwerk-Fehler beim Import.');
      } finally {
        this.uploading = false;
        this.uploadStatus = '';
      }
    },

    // ---------------------------------------------------------------
    // Sidebar: Ordner + Tags
    // ---------------------------------------------------------------

    async newFolder() {
      const name = prompt('Name des neuen Ordners:');
      if (!name) return;
      const r = await HS.fetch('/api/v1/folders', { method: 'POST', json: { name } });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        return alert(j.error?.message || 'Anlegen fehlgeschlagen.');
      }
      await this.loadFolders();
    },

    async newSubFolder(parent) {
      const name = prompt(`Name des Unterordners in "${parent.original_name || parent.name}":`);
      if (!name) return;
      const r = await HS.fetch('/api/v1/folders', {
        method: 'POST', json: { name, parent_id: parent.id }
      });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        return alert(j.error?.message || 'Anlegen fehlgeschlagen.');
      }
      // Eltern-Ordner persistent aufklappen, damit der neue Knoten sichtbar wird.
      this.folderUI.expanded[parent.id] = true;
      _saveFolderUI(this.folderUI);
      await this.loadFolders();
    },

    // -- Selektives Löschen: Modal-Lifecycle --------------------------------

    async deleteFolder(f) {
      // Modal initialisieren + Tree-Preview laden.
      this.folderDel = {
        open: true,
        loading: true,
        submitting: false,
        error: '',
        rootId: f.id,
        rootName: f.original_name || f.name,
        tree: null,
        flat: [],
        summary: { folders: 0, pages: 0 },
      };
      try {
        const r = await HS.fetch(`/api/v1/folders/${f.id}/tree-preview`);
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          this.folderDel.error = j.error?.message || 'Inhalte konnten nicht geladen werden.';
          return;
        }
        const j = await r.json();
        const tree = this._buildDelTree(j.data.root, 0);
        this.folderDel.tree = tree;
        this._refreshFolderDelFlat();
      } catch (e) {
        this.folderDel.error = 'Netzwerk-Fehler.';
      } finally {
        this.folderDel.loading = false;
      }
    },

    _buildDelTree(node, depth) {
      // Wandelt Server-Antwort in das interne Tri-State-Format um.
      // Default: Wurzel-Ordner vorgewählt (Löschen ist die Hauptintention).
      const isRoot = depth === 0;
      const pages = (node.pages || []).map(p => ({
        type: 'page', id: p.id, title: p.title, public_share_count: p.public_share_count || 0,
        checked: isRoot, depth: depth + 1,
      }));
      const children = (node.children || []).map(c => this._buildDelTree(c, depth + 1));
      return {
        type: 'folder',
        id: node.id, name: node.name, depth,
        checked: isRoot, indeterminate: false,
        childFolders: children.length,
        childPages: pages.length,
        children, pages,
      };
    },

    _refreshFolderDelFlat() {
      // Linearisiert den Tree für die Template-Render-Schleife.
      const flat = [];
      const walk = (node) => {
        flat.push(node);
        // Pages eines Folders kommen vor seinen Unterordnern (intuitivere Reihenfolge).
        for (const p of node.pages) flat.push(p);
        for (const c of node.children) walk(c);
      };
      if (this.folderDel.tree) walk(this.folderDel.tree);
      this.folderDel.flat = flat;
      this._refreshFolderDelSummary();
    },

    _refreshFolderDelSummary() {
      let folders = 0, pages = 0;
      const walk = (node) => {
        if (node.checked) folders += 1;
        for (const p of node.pages) if (p.checked) pages += 1;
        for (const c of node.children) walk(c);
      };
      if (this.folderDel.tree) walk(this.folderDel.tree);
      this.folderDel.summary = { folders, pages };
    },

    onFolderDelToggle(item, val) {
      if (item.type === 'page') {
        item.checked = !!val;
      } else {
        // Folder: propagiere nach unten + Re-berechne Eltern.
        this._propagateDown(item, !!val);
      }
      this._recomputeAllStates();
      this._refreshFolderDelSummary();
    },

    _propagateDown(node, val) {
      node.checked = val;
      node.indeterminate = false;
      for (const p of node.pages) p.checked = val;
      for (const c of node.children) this._propagateDown(c, val);
    },

    _recomputeAllStates() {
      // Bottom-up: jeder Folder bekommt checked/indeterminate aus seinen
      // direkten Kindern (Pages + Sub-Folders).
      const visit = (node) => {
        for (const c of node.children) visit(c);
        const allKids = [
          ...node.children.map(c => ({ checked: c.checked, indet: c.indeterminate })),
          ...node.pages.map(p => ({ checked: p.checked, indet: false })),
        ];
        if (allKids.length === 0) {
          // Blatt-Folder: indeterminate ist immer false; checked bleibt wie gesetzt.
          node.indeterminate = false;
          return;
        }
        const allOn = allKids.every(k => k.checked && !k.indet);
        const allOff = allKids.every(k => !k.checked && !k.indet);
        if (allOn) {
          node.checked = true; node.indeterminate = false;
        } else if (allOff) {
          node.checked = false; node.indeterminate = false;
        } else {
          // Wurzel-Sonderfall: bleibt "checked" sichtbar, damit der User merkt,
          // dass der Ordner selbst gelöscht wird; visuelle Mischung via
          // indeterminate. Tatsächlicher Wert beim Submit zählt das Flag.
          node.indeterminate = true;
        }
      };
      if (this.folderDel.tree) visit(this.folderDel.tree);
    },

    folderDelCountLabel(node) {
      const f = node.childFolders, p = node.childPages;
      const parts = [];
      if (f > 0) parts.push(`${f} Unterordner`);
      if (p > 0) parts.push(`${p} Seite${p === 1 ? '' : 'n'}`);
      return parts.join(', ');
    },

    closeFolderDelete() {
      this.folderDel.open = false;
    },

    async submitFolderDelete() {
      // Sammlung: alle Folder-IDs mit checked=true (indeterminate ist nur
      // UI-Mischzustand — der explizite Haken am Folder bestimmt, ob er
      // selbst gelöscht wird; die Kinder steuern ihr Schicksal separat).
      const delFolders = [];
      const delPages = [];
      const walk = (node) => {
        if (node.checked) delFolders.push(node.id);
        for (const p of node.pages) if (p.checked) delPages.push(p.id);
        for (const c of node.children) walk(c);
      };
      if (this.folderDel.tree) walk(this.folderDel.tree);

      // Sicherheitsnetz: Root muss enthalten sein (sonst würde der Klick
      // auf "Löschen" nichts löschen, was verwirrend ist).
      if (!delFolders.includes(this.folderDel.rootId)) {
        this.folderDel.error =
          'Der ausgewählte Ordner muss zum Löschen markiert sein. Setze den Haken am obersten Knoten.';
        return;
      }

      this.folderDel.submitting = true;
      this.folderDel.error = '';
      try {
        const r = await HS.fetch(`/api/v1/folders/${this.folderDel.rootId}`, {
          method: 'DELETE',
          json: { delete_folder_ids: delFolders, delete_page_ids: delPages },
        });
        if (!r.ok && r.status !== 204) {
          const j = await r.json().catch(() => ({}));
          this.folderDel.error = j.error?.message || 'Löschen fehlgeschlagen.';
          return;
        }
        // Aktiven Filter zurücksetzen, falls der gelöschte Ordner aktiv war.
        if (this.filter.folder_id === this.folderDel.rootId
            || delFolders.includes(this.filter.folder_id)) {
          this.filter.folder_id = null;
          this.breadcrumb = [];
        }
        this.closeFolderDelete();
        await this.loadFolders();
        await this.reload();
      } catch (e) {
        this.folderDel.error = 'Netzwerk-Fehler.';
      } finally {
        this.folderDel.submitting = false;
      }
    },

    // ---------------------------------------------------------------
    // Ordner-Eigenschaften
    // ---------------------------------------------------------------

    openFolderProps(f) {
      // parent_id ist im flachen `folders`-Reflex nicht enthalten — wir holen
      // ihn aus dem ursprünglichen Tree (in dem die Hierarchie noch lebt).
      const parentId = this._parentIdOf(f.id);
      this.folderProps = {
        id: f.id,
        name: f.original_name || f.name.replace(/^—+\s*/, ''),
        parent_id: parentId,
        _origParentId: parentId,
        share_count: f.share_count || 0,
        public_share_count: f.public_share_count || 0,
      };
      this.folderTab = 'general';
      this.folderPropsError = '';
      this.folderPropsOpen = true;
      this.loadShareManager('folder', this.folderProps.id, this.folderProps.name);
    },

    _parentIdOf(id) {
      // DFS durch den Original-Tree, liefert die parent-ID oder null (Root).
      const walk = (nodes, parent) => {
        for (const n of (nodes || [])) {
          if (n.id === id) return parent;
          const hit = walk(n.children, n.id);
          if (hit !== undefined) return hit;
        }
        return undefined;
      };
      const r = walk(this.folderTree, null);
      return r === undefined ? null : r;
    },

    _subtreeIds(id) {
      // Liefert ein Set mit ``id`` und allen Nachfahren — Basis für den
      // Zyklus-Schutz beim Parent-Picker.
      const out = new Set();
      const node = this._findFolderInTree(this.folderTree, id);
      if (!node) return out;
      const walk = (n) => {
        out.add(n.id);
        for (const c of (n.children || [])) walk(c);
      };
      walk(node);
      return out;
    },

    folderParentOptions() {
      // Optionen für den Parent-Picker im Properties-Modal: alle Ordner
      // außer dem aktuellen + seinem Subtree (Zyklus). "Root" wird im
      // Template als feste erste <option> gerendert.
      const blocked = this.folderProps.id ? this._subtreeIds(this.folderProps.id) : new Set();
      return this.folders.filter(f => !blocked.has(f.id));
    },

    closeFolderProps() { this.folderPropsOpen = false; },

    async saveFolderProps() {
      this.folderPropsSaving = true;
      this.folderPropsError = '';
      try {
        const body = {
          name: this.folderProps.name.trim(),
        };
        // parent_id nur senden, wenn geändert. Sonst würde der Backend-
        // ``model_fields_set``-Check immer "Move" sehen und Audit-Rauschen
        // produzieren. Vergleich Number==Number; null==null gilt.
        const newParent = this.folderProps.parent_id;
        const oldParent = this.folderProps._origParentId;
        const normalize = (v) => (v === '' || v === undefined ? null : v);
        if (normalize(newParent) !== normalize(oldParent)) {
          body.parent_id = normalize(newParent);
        }
        const r = await HS.fetch(`/api/v1/folders/${this.folderProps.id}`, {
          method: 'PUT', json: body,
        });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          this.folderPropsError = j.error?.message || 'Speichern fehlgeschlagen.';
          return;
        }
        this.closeFolderProps();
        await this.loadFolders();
      } catch (e) {
        this.folderPropsError = 'Netzwerk-Fehler.';
      } finally {
        this.folderPropsSaving = false;
      }
    },

    copyFolderLink(f) {
      if (!this.folderIsPublic(f) || !f.primary_share_slug) {
        return alert('Ordner ist nicht öffentlich. Erst freigeben.');
      }
      const host = this.pagesHost ? `https://${this.pagesHost}` : (location.protocol + '//' + location.host);
      const url = `${host}/f/${f.primary_share_slug}`;
      navigator.clipboard.writeText(url).then(
        () => alert('Link kopiert:\n' + url),
        () => prompt('Link:', url)
      );
    },

    async newTag() {
      const name = prompt('Name des neuen Tags:');
      if (!name) return;
      const color = '#0d6efd';
      const r = await HS.fetch('/api/v1/tags', { method: 'POST', json: { name, color } });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        return alert(j.error?.message || 'Anlegen fehlgeschlagen.');
      }
      await this.loadTags();
    },

    // ---------------------------------------------------------------
    // Page: einfache Aktionen
    // ---------------------------------------------------------------

    async deletePage(p) {
      if (!confirm(`Seite "${p.title}" in den Papierkorb verschieben?\nWird nach ${window.TRASH_DAYS || 30} Tagen endgültig gelöscht.`)) return;
      await HS.fetch(`/api/v1/pages/${p.id}`, { method: 'DELETE' });
      await this.reload();
    },

    async restorePage(p) {
      await HS.fetch(`/api/v1/pages/${p.id}/restore`, { method: 'POST' });
      await this.reload();
    },

    async purgePage(p) {
      if (!confirm(`"${p.title}" ENDGUELTIG löschen? Kann nicht rückgängig gemacht werden.`)) return;
      await HS.fetch(`/api/v1/pages/${p.id}?purge=true`, { method: 'DELETE' });
      await this.reload();
    },

    // ---------------------------------------------------------------
    // Drag-and-Drop Pages auf Ordner
    // ---------------------------------------------------------------

    onPageDragStart(evt, p) {
      // Wenn die Karte ausgewählt ist, schiebe alle ausgewählten Pages.
      // Sonst nur die gegriffene.
      const ids = this.selected.includes(p.id)
        ? this._selectedPages().map(x => x.id)
        : [p.id];
      evt.dataTransfer.setData('text/x-htmlshare-pages', ids.join(','));
      // copyMove: Verschieben auf Ordner (move) und Senden über den Postkorb (copy).
      evt.dataTransfer.effectAllowed = 'copyMove';
      this._markItemDrag();
    },

    onFolderDragStart(evt, f) {
      // Wenn die Zeile selektiert ist, ziehen wir die "Top-Level"-IDs der
      // Auswahl (Eltern-Ordner ziehen ihren Subtree mit). Sonst nur die
      // gegriffene Folder-ID. Eigener MIME-Typ hält das von Page-Drops
      // separiert.
      const ids = this.selectedFolders.includes(f.id)
        ? this._topLevelSelectedFolders()
        : [f.id];
      evt.dataTransfer.setData('text/x-htmlshare-folder', ids.join(','));
      evt.dataTransfer.effectAllowed = 'copyMove';
      this._markItemDrag();
    },

    // ---------------------------------------------------------------
    // Postkorb-Knopf als Ablagefläche: Kacheln/Ordner draufziehen öffnet
    // das Senden-Modal. Der Link liegt in der Navbar außerhalb dieser
    // Alpine-Komponente, deshalb klassische Listener. Desktop-Dateien
    // bekommen kein preventDefault und lassen sich hier nicht ablegen.
    // ---------------------------------------------------------------

    uiShow(key) {
      return Array.isArray(this.ui.show) && this.ui.show.includes(key);
    },

    hideUiHint() {
      this.uiHintHidden = true;
      try { localStorage.setItem('hs.uiModeHintHidden', '1'); } catch (_) { /* nur Komfort */ }
    },

    _markItemDrag() {
      if (!this.transfersEnabled || this.showTrash) return;
      document.body.classList.add('hs-dragging-items');
    },

    _isItemDrag(evt) {
      const t = evt.dataTransfer && evt.dataTransfer.types;
      if (!t) return false;
      const has = (x) => Array.prototype.indexOf.call(t, x) >= 0;
      return has('text/x-htmlshare-pages') || has('text/x-htmlshare-folder');
    },

    _bindPostkorbDrop() {
      const link = document.querySelector('[data-hs-drop="postkorb"]');
      const clear = () => {
        document.body.classList.remove('hs-dragging-items');
        link && link.classList.remove('hs-drop-over');
      };
      document.addEventListener('dragend', clear);
      document.addEventListener('drop', clear);
      if (!link || !this.transfersEnabled) return;

      const accept = (evt) => {
        if (this.showTrash || !this._isItemDrag(evt)) return false;
        evt.preventDefault();
        evt.dataTransfer.dropEffect = 'copy';
        link.classList.add('hs-drop-over');
        return true;
      };
      link.addEventListener('dragenter', accept);
      link.addEventListener('dragover', accept);
      link.addEventListener('dragleave', (evt) => {
        if (!link.contains(evt.relatedTarget)) link.classList.remove('hs-drop-over');
      });
      link.addEventListener('drop', (evt) => {
        if (!accept(evt)) return;
        evt.stopPropagation();
        clear();
        const ids = (type) => (evt.dataTransfer.getData(type) || '')
          .split(',').map(x => parseInt(x, 10)).filter(Number.isInteger);
        const pageIds = ids('text/x-htmlshare-pages');
        const folderIds = ids('text/x-htmlshare-folder');
        const pages = this.pages.filter(p => pageIds.includes(p.id));
        const folders = this.folders.filter(f => folderIds.includes(f.id));
        if (pages.length + folders.length) this.openSend({ pages, folders });
      });
    },

    _topLevelSelectedFolders() {
      // Wurzeln der Auswahl: ein selektierter Ordner ist "top-level", wenn
      // keiner seiner Vorfahren ebenfalls selektiert ist. Dadurch wird die
      // Hierarchie der Auswahl beim Move bewahrt (Kinder wandern als Subtree
      // mit, nicht einzeln).
      const sel = new Set(this.selectedFolders);
      const out = [];
      for (const id of sel) {
        const ancestors = this._ancestorIdsOf(id);
        if (ancestors.some(a => sel.has(a))) continue;
        out.push(id);
      }
      return out;
    },

    async _moveFolder(folderId, newParentId) {
      // Backend prüft Zyklus/Tiefe nochmal — der Client-Pre-Check existiert
      // nur, um typische Fehlbedienungen ohne Round-Trip abzufangen.
      const blocked = this._subtreeIds(folderId);
      if (newParentId !== null && blocked.has(newParentId)) return false;
      if (folderId === newParentId) return false;
      if (this._parentIdOf(folderId) === newParentId) return true;  // no-op
      try {
        const r = await HS.fetch(`/api/v1/folders/${folderId}`, {
          method: 'PUT', json: { parent_id: newParentId },
        });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          alert(j.error?.message || 'Verschieben fehlgeschlagen.');
          return false;
        }
        return true;
      } catch (e) {
        alert('Netzwerk-Fehler beim Verschieben.');
        return false;
      }
    },

    async onDropFolder(evt, folderId) {
      this.folderDragOver = null;
      // Folder-Drop hat Vorrang vor Page-Drop (unterschiedliche MIME-Typen).
      const folderRaw = evt.dataTransfer.getData('text/x-htmlshare-folder');
      if (folderRaw) {
        const ids = folderRaw.split(',').map(s => parseInt(s, 10)).filter(Number.isInteger);
        if (ids.length === 0) return;
        // Auch beim Multi-Move: alle Sources dürfen nicht in eigenen Subtree.
        let movedAny = false;
        for (const sourceId of ids) {
          const ok = await this._moveFolder(sourceId, folderId);
          if (ok) movedAny = true;
        }
        if (movedAny) {
          this.selectedFolders = [];
          await this.loadFolders();
          if (this.filter.folder_id && ids.includes(this.filter.folder_id)) {
            await this.setActiveFolder(this.filter.folder_id);
          }
        }
        return;
      }
      // Page-Drop (bestehender Pfad).
      const raw = evt.dataTransfer.getData('text/x-htmlshare-pages');
      if (!raw) return;
      const ids = raw.split(',').map(s => parseInt(s, 10)).filter(Number.isInteger);
      if (ids.length === 0) return;
      const target = folderId === null ? null : folderId;
      const responses = await Promise.all(ids.map(id => HS.fetch(`/api/v1/pages/${id}`, {
        method: 'PUT', json: { folder_id: target }
      })));
      this.selected = [];
      await this.reload();
      await this._bulkReport(responses, 'verschoben');
    },

    // -- Bulk-Select für Ordner ----------------------------------------

    toggleFolderSelected(folderId) {
      const idx = this.selectedFolders.indexOf(folderId);
      if (idx >= 0) this.selectedFolders.splice(idx, 1);
      else this.selectedFolders.push(folderId);
    },

    folderBulkMoveOptions() {
      // Optionen für den "Verschieben nach …"-Picker der Bulk-Bar:
      // alle Ordner außer der Selektion + den Subtrees der Selektion.
      // (Sonst könnte man einen Ordner in sich selbst oder ein Kind
      // verschieben — Backend lehnt zwar ab, aber der Picker wäre irreführend.)
      const blocked = new Set();
      for (const id of this.selectedFolders) {
        for (const x of this._subtreeIds(id)) blocked.add(x);
      }
      return this.folders.filter(f => !blocked.has(f.id));
    },

    async bulkMoveFolders(targetVal) {
      if (this.selectedFolders.length === 0) return;
      const newParent = targetVal === '__root__' ? null : parseInt(targetVal, 10);
      const ids = this._topLevelSelectedFolders();
      if (!confirm(`${ids.length} Ordner verschieben? (Unterordner ziehen mit.)`)) return;
      let movedAny = false;
      for (const id of ids) {
        const ok = await this._moveFolder(id, newParent);
        if (ok) movedAny = true;
      }
      this.selectedFolders = [];
      if (movedAny) await this.loadFolders();
    },

    // ---------------------------------------------------------------
    // Bulk-Aktionen
    // ---------------------------------------------------------------

    _selectedPages() {
      return this.pages.filter(p => this.selected.includes(p.id));
    },

    // Mehrfachaktionen schicken eine Anfrage je Seite. Scheitert ein Teil —
    // etwa am Budget je Konto (429) oder am Lesemodus (423) —, gibt es EINE
    // Meldung statt stillem Scheitern. ``responses`` darf Lücken haben
    // (Seiten, für die nichts zu tun war).
    async _bulkReport(responses, done) {
      const sent = responses.filter(r => r);
      const failed = sent.filter(r => !r.ok);
      if (failed.length === 0) return;
      let reason = '';
      if (failed.some(r => r.status === 429)) {
        reason = ' Du hast in kurzer Zeit sehr viel geändert. Bitte versuche es in ein paar Minuten noch einmal.';
      } else {
        const j = await failed[0].clone().json().catch(() => ({}));
        if (j.error?.message) reason = ' ' + j.error.message;
      }
      alert(`${failed.length} von ${sent.length} Seiten wurden nicht ${done}.` + reason);
    },

    async bulkMove(folderValue) {
      const ids = [...this.selected];
      if (ids.length === 0) return;
      const folder_id = folderValue === '__root__' ? null : parseInt(folderValue, 10);
      if (!confirm(`${ids.length} Seite(n) verschieben?`)) return;
      const pages = this._selectedPages();
      const responses = await Promise.all(pages.map(p => HS.fetch(`/api/v1/pages/${p.id}`, {
        method: 'PUT', json: { folder_id }
      })));
      this.selected = [];
      await this.reload();
      await this._bulkReport(responses, 'verschoben');
    },

    async bulkAddTag(tagIdValue) {
      const tagId = parseInt(tagIdValue, 10);
      const ids = [...this.selected];
      if (ids.length === 0 || isNaN(tagId)) return;
      const pages = this._selectedPages();
      // Pro Page: bestehende Tags + neuer Tag, dann PUT
      const responses = await Promise.all(pages.map(p => {
        const current = (p.tags || []).map(t => t.id);
        if (current.includes(tagId)) return Promise.resolve();
        const next = [...current, tagId];
        return HS.fetch(`/api/v1/pages/${p.id}/tags`, {
          method: 'PUT', json: { tag_ids: next }
        });
      }));
      this.selected = [];
      await this.reload();
      await this._bulkReport(responses, 'verschlagwortet');
    },

    async bulkDelete() {
      const ids = [...this.selected];
      if (ids.length === 0) return;
      if (!confirm(`${ids.length} Seite(n) in den Papierkorb verschieben?\nWerden nach ${window.TRASH_DAYS || 30} Tagen endgültig gelöscht.`)) return;
      const pages = this._selectedPages();
      const responses = await Promise.all(pages.map(p => HS.fetch(`/api/v1/pages/${p.id}`, { method: 'DELETE' })));
      this.selected = [];
      await this.reload();
      await this._bulkReport(responses, 'gelöscht');
    },

    // ---------------------------------------------------------------
    // Multi-Share-Helfer: Quick-Actions arbeiten auf der "primaeren"
    // Freigabe (public-first). public_share_count > 0 ⇒ primaere ist
    // öffentlich; sonst älteste private Freigabe.
    // ---------------------------------------------------------------

    pageIsPublic(p) { return (p.public_share_count || 0) > 0; },

    folderIsPublic(f) { return (f.public_share_count || 0) > 0; },

    pageOpenUrl(p) {
      // Public → pages.X (cookie-frei), privat → relative /p (share.X, eingeloggt).
      // Leerer String, wenn die Seite (noch) keine Freigabe hat.
      const slug = p.primary_share_slug;
      if (!slug) return '';
      return this.pageIsPublic(p) ? `${this.pagesBase}/p/${slug}` : `/p/${slug}`;
    },

    copyLink(p) {
      if (!p.primary_share_slug) {
        return alert('Diese Seite hat noch keine Freigabe.');
      }
      const url = this.pageIsPublic(p)
        ? `${this.pagesBase}/p/${p.primary_share_slug}`
        : `${this.shareHost ? 'https://' + this.shareHost : location.origin}/p/${p.primary_share_slug}`;
      navigator.clipboard.writeText(url).then(
        () => alert('Link kopiert:\n' + url),
        () => prompt('Link:', url)
      );
    },

    // Video-Seiten (services/video.py): fertige Zeile für die eigene HTML-Seite.
    // Laden kann der Browser ein eingebettetes Video nur aus einer
    // öffentlichen Freigabe ohne Passwort — sonst erklärt der Dialog, warum.
    videoEmbedCode(p) {
      return `<video src="${p.embed_url}" controls preload="metadata" style="max-width:100%"></video>`;
    },

    copyEmbedCode(p) {
      if (p.embed_state !== 'ok' || !p.embed_url) {
        const why = p.embed_state === 'password'
          ? 'Die Freigabe dieses Videos hat ein Passwort.'
          : 'Dieses Video hat keine öffentliche Freigabe.';
        alert(why + '\n\nEin eingebettetes Video lädt nur aus einer öffentlichen Freigabe ohne Passwort. '
          + 'Bitte die Freigabe öffnen und danach den Einbettcode kopieren.');
        return this.openShares(p);
      }
      const code = this.videoEmbedCode(p);
      navigator.clipboard.writeText(code).then(
        () => alert('Einbettcode kopiert. Füge diese Zeile in deine HTML-Seite ein:\n\n' + code),
        () => prompt('Einbettcode:', code)
      );
    },

    // ---------------------------------------------------------------
    // Eigenschaften-Modal
    // ---------------------------------------------------------------

    // Direkt auf den Reiter „Freigaben“ (aus „Privat – erst freigeben …“).
    async openShares(p) {
      await this.openProperties(p);
      this.propsTab = 'publish';
    },

    openProperties(p) {
      this.props = {
        id: p.id,
        title: p.title,
        folder_id: p.folder_id,
        tag_ids: (p.tags || []).map(t => t.id),
        has_cover: !!p.has_cover,
        kind: p.kind || 'html',
        pdf_enabled: !!p.pdf_enabled,
        share_count: p.share_count || 0,
        public_share_count: p.public_share_count || 0,
        active_version: p.active_version,
        privacy_level: p.privacy_level || null,
        privacy_hosts: p.privacy_hosts || [],
        privacy_signals: p.privacy_signals || [],
      };
      this._origTagIds = [...this.props.tag_ids];
      this.coverBuster = Date.now();
      this.propsTab = 'general';
      this.propsError = '';
      this.propsOpen = true;
      this.loadShareManager('page', p.id, p.title);
    },

    async uploadCover() {
      const f = this.$refs.coverFile.files[0];
      if (!f) { this.propsError = 'Bitte erst ein Bild auswählen.'; return; }
      this.propsError = '';
      this.coverUploading = true;
      try {
        const fd = new FormData();
        fd.append('file', f);
        const r = await HS.fetch(`/api/v1/pages/${this.props.id}/cover`, { method: 'POST', body: fd });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          this.propsError = j.error?.message || 'Upload fehlgeschlagen.';
          return;
        }
        this.props.has_cover = true;
        this.coverBuster = Date.now();
        this.$refs.coverFile.value = '';
        await this.reload();
      } finally {
        this.coverUploading = false;
      }
    },

    async removeCover() {
      if (!confirm('Vorschau-Bild entfernen?')) return;
      await HS.fetch(`/api/v1/pages/${this.props.id}/cover`, { method: 'DELETE' });
      this.props.has_cover = false;
      this.coverBuster = Date.now();
      await this.reload();
    },

    closeProps() { this.propsOpen = false; },

    toggleTag(tid) {
      if (this.props.tag_ids.includes(tid)) {
        this.props.tag_ids = this.props.tag_ids.filter(x => x !== tid);
      } else {
        this.props.tag_ids = [...this.props.tag_ids, tid];
      }
    },

    async saveProperties() {
      this.propsSaving = true;
      this.propsError = '';
      try {
        const body = {
          title: this.props.title.trim(),
          folder_id: this.props.folder_id === '' ? null : (this.props.folder_id ?? null),
          pdf_enabled: !!this.props.pdf_enabled,
        };
        const r = await HS.fetch(`/api/v1/pages/${this.props.id}`, { method: 'PUT', json: body });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          this.propsError = j.error?.message || 'Speichern fehlgeschlagen.';
          return;
        }

        // Tags nur senden wenn geändert
        const a = [...this.props.tag_ids].sort();
        const b = [...this._origTagIds].sort();
        if (JSON.stringify(a) !== JSON.stringify(b)) {
          const rt = await HS.fetch(`/api/v1/pages/${this.props.id}/tags`, {
            method: 'PUT', json: { tag_ids: this.props.tag_ids }
          });
          if (!rt.ok) {
            const j = await rt.json().catch(() => ({}));
            this.propsError = j.error?.message || 'Tags-Speichern fehlgeschlagen.';
            return;
          }
        }
        this.closeProps();
        await this.reload();
      } catch (e) {
        this.propsError = 'Netzwerk-Fehler.';
      } finally {
        this.propsSaving = false;
      }
    },

    // ---------------------------------------------------------------
    // Versionen-Modal
    // ---------------------------------------------------------------

    async openVersions(p) {
      this.versions = { id: p.id, title: p.title, list: [], active: p.active_version };
      this.versionsOpen = true;
      try {
        const r = await HS.fetch(`/api/v1/pages/${p.id}/versions`);
        const j = await r.json();
        this.versions.list = j.data || [];
      } catch (e) {
        console.error(e);
      }
    },

    closeVersions() { this.versionsOpen = false; },

    // ---------------------------------------------------------------
    // Datenschutz-Check
    // Nach dem Upload: bei gelb/rot ein nicht-modaler Hinweis (sammelt
    // Mehrfach-Uploads), bei grün nichts. Der Bericht selbst kommt aus
    // GET /api/v1/pages/{id}/versions/{v}/privacy.
    // ---------------------------------------------------------------

    _notePrivacy(item) {
      if (item.level !== 'warn' && item.level !== 'alert') return;
      const items = this.privacyToast.items.filter(x => x.id !== item.id);
      items.push(item);
      this.privacyToast.items = items.slice(-5);
    },

    _notePrivacyFromPage(p) {
      if (!p || !p.privacy_level) return;
      this._notePrivacy({
        id: p.id, title: p.title, version: p.active_version,
        level: p.privacy_level, hosts: (p.privacy_hosts || []).length,
        signals: p.privacy_signals || [], isPublic: (p.public_share_count || 0) > 0,
      });
    },

    _notePrivacyFromVersion(pid, title, v) {
      if (!v || !v.privacy_level) return;
      const hosts = ((v.privacy && v.privacy.hosts) || []).filter(h => !h.in_js).length;
      const storage = (v.privacy && v.privacy.storage_total) || 0;
      const signals = (v.privacy && v.privacy.signals) || [];
      const page = (this.pages || []).find(x => x.id === pid);
      const isPublic = !!page && (page.public_share_count || 0) > 0;
      this._notePrivacy({
        id: pid, title, version: v.version, level: v.privacy_level, hosts, storage, signals, isPublic,
      });
    },

    dismissPrivacyToast() { this.privacyToast.items = []; },

    async openPrivacy(id, title, version) {
      this.privacyModal = { open: true, loading: true, error: '', id, title, version, report: null };
      try {
        const r = await HS.fetch(`/api/v1/pages/${id}/versions/${version}/privacy`);
        const j = await r.json().catch(() => ({}));
        if (!r.ok) {
          this.privacyModal.error = (j.error && j.error.message) || 'Bericht konnte nicht geladen werden.';
        } else {
          this.privacyModal.report = j.data;
        }
      } catch (e) {
        this.privacyModal.error = 'Netzwerk-Fehler beim Laden des Berichts.';
      } finally {
        this.privacyModal.loading = false;
      }
    },

    closePrivacy() { this.privacyModal.open = false; },

    privacyLevelLabel(level) {
      return { ok: 'unauffällig', warn: 'Hinweise', alert: 'Achtung', error: 'nicht geprüft' }[level] || '';
    },

    privacyBadgeClass(level) {
      return {
        ok: 'text-bg-success', warn: 'text-bg-warning', alert: 'text-bg-danger', error: 'text-bg-secondary',
      }[level] || 'text-bg-secondary';
    },

    privacyAlertClass(level) {
      return { ok: 'alert-success', warn: 'alert-warning', alert: 'alert-danger' }[level] || 'alert-secondary';
    },

    _privacyFetched(report) {
      return ((report && report.hosts) || []).filter(h => !h.in_js);
    },

    privacyHeadline(report) {
      if (!report) return '';
      if (report.level === 'error') {
        return 'Die Seite konnte nicht geprüft werden. Hochgeladen ist sie trotzdem.';
      }
      const signals = report.signals || [];
      if (signals.includes('teacher')) {
        return 'Diese Seite enthält vermutlich Material für Lehrkräfte. Gib sie nicht an die Klasse weiter.';
      }
      const n = this._privacyFetched(report).length;
      const tracker = this._privacyFetched(report).some(h => h.category === 'tracker');
      if (!tracker && signals.includes('submission')) {
        return 'Diese Seite verpackt Antworten in einen eigenen Abgabe-Code. Der ist nicht verschlüsselt.';
      }
      if (!tracker && signals.includes('teacher_maybe')) {
        return 'Diese Seite enthält möglicherweise Material für Lehrkräfte. Bitte prüfen.';
      }
      if (n > 0) {
        const who = n === 1 ? 'einem fremden Anbieter' : `${n} fremden Anbietern`;
        return `Diese Seite lädt Inhalte von ${who}. Beim Öffnen erfahren diese die IP-Adresse der Schüler:innen.`;
      }
      if (report.level === 'ok') return 'Keine fremden Abrufe und keine fehlenden Dateien gefunden.';
      if ((report.storage || []).length) {
        return 'Keine fremden Abrufe gefunden, aber die Seite speichert Daten im Browser.';
      }
      return 'Keine sicheren Abrufe fremder Anbieter gefunden, aber Hinweise zur Seite.';
    },

    privacyHostGroups(report) {
      const hosts = (report && report.hosts) || [];
      const groups = [
        { key: 'tracker', icon: 'bi-eye text-danger', label: 'Tracker und Werbung',
          note: 'Solche Dienste werten Besuche aus. In Schulseiten haben sie nichts verloren.',
          items: hosts.filter(h => !h.in_js && h.category === 'tracker') },
        { key: 'media', icon: 'bi-collection-play text-warning-emphasis', label: 'Schriften, Medien und CDN',
          note: '',
          items: hosts.filter(h => !h.in_js && ['fonts', 'video', 'cdn'].includes(h.category)) },
        { key: 'other', icon: 'bi-globe text-warning-emphasis', label: 'Sonstige fremde Adressen',
          note: '',
          items: hosts.filter(h => !h.in_js && (!h.category || h.category === 'other')) },
        { key: 'js', icon: 'bi-filetype-js text-muted', label: 'Im Skript erwähnt, wird evtl. abgerufen',
          note: 'Diese Adressen stehen in einem Skript. Ob sie wirklich geladen werden, lässt sich ohne Ausführen nicht sagen.',
          items: hosts.filter(h => h.in_js) },
        { key: 'http', icon: 'bi-slash-circle text-muted', label: 'Wird blockiert (kein https)',
          note: 'Adressen mit http:// lädt der Browser auf dieser Seite nicht. Was davon kommt, fehlt.',
          items: (report && report.http_blocked) || [] },
      ];
      return groups.filter(g => g.items.length);
    },

    privacyHasFonts(report) {
      return ((report && report.hosts) || []).some(h => h.category === 'fonts');
    },

    privacyMissingHint(hint) {
      if (hint === 'leading_slash') return 'Beginnt mit „/“ und zeigt damit ins Leere. Den Pfad ohne „/“ am Anfang schreiben.';
      if (hint === 'case') return 'Die Datei gibt es, aber mit anderer Groß-/Kleinschreibung.';
      return '';
    },

    privacyStorageLabel(api) {
      return api === 'cookie' ? 'document.cookie' : api;
    },

    // --- Inhalts-Signale ---

    privacyContentGroups(report) {
      const content = (report && report.content) || [];
      const signals = (report && report.signals) || [];
      const withSubmission = signals.includes('submission');
      const texts = {
        teacher: {
          icon: 'bi-person-lock text-danger', label: 'Material für Lehrkräfte',
          note: 'Diese Seite enthält vermutlich Material für Lehrkräfte (z. B. Lösungen, Notenschlüssel). '
            + 'Alles in einer Seite ist für jede:n lesbar, der den Link hat, auch über den Quelltext. '
            + 'Gib sie nicht an die Klasse weiter. Halte sie privat oder schütze sie mit einem Passwort, '
            + 'das die Klasse nicht kennt.',
        },
        teacher_maybe: {
          icon: 'bi-person-lock text-warning-emphasis', label: 'Möglicherweise Material für Lehrkräfte',
          note: 'Diese Begriffe kommen oft in Material für Lehrkräfte vor. Prüfe, ob die Seite für die Klasse '
            + 'gedacht ist. Alles in einer Seite ist für jede:n lesbar, der den Link hat, auch über den Quelltext.',
        },
        submission: {
          icon: 'bi-envelope-exclamation text-warning-emphasis', label: 'Eigener Abgabe-Code',
          note: 'Diese Seite verpackt Antworten in einen eigenen Abgabe-Code. Der ist nicht verschlüsselt: '
            + 'Wer ihn bekommt, kann ihn lesen.'
            + (this.responsesEnabled ? ' Nutze stattdessen „Eingaben speichern“ in der Stufe Einsammeln.' : ''),
        },
        name: {
          icon: withSubmission ? 'bi-person-vcard text-warning-emphasis' : 'bi-person-vcard text-muted',
          label: 'Fragt nach dem Namen',
          note: withSubmission
            ? 'Die Seite fragt nach dem Namen und verpackt Antworten in einen Abgabe-Code. '
              + 'Name und Antworten stehen dann zusammen lesbar im Code.'
            : 'Die Seite fragt nach dem Namen. Für ein Arbeitsblatt zum Ausdrucken ist das in Ordnung, '
              + 'solange der Name die Seite nicht verlässt.',
        },
      };
      return signals.filter(s => texts[s]).map(s => ({
        key: s, ...texts[s], items: content.filter(c => c.signal === s),
      }));
    },

    privacyContentTerm(c) {
      if (c.signal === 'name') return c.term === 'Feldkennung' ? 'Eingabefeld für einen Namen' : 'Beschriftung „Name“';
      if (c.signal === 'submission') return c.term.replace('+', ' mit ');
      return c.weight === 'title' ? `„${c.term}“ im Titel` : `„${c.term}“`;
    },

    privacyTileTitle(p) {
      return (p.privacy_signals || []).includes('teacher')
        ? 'Datenschutz-Check: Die Seite enthält vermutlich Material für Lehrkräfte'
        : 'Datenschutz-Check: Die Seite bindet einen Tracker ein';
    },

    privacyToastText(it) {
      const signals = it.signals || [];
      if (signals.includes('teacher')) {
        return 'Enthält vermutlich Material für Lehrkräfte.'
          + (it.isPublic
            ? ' Die Seite ist öffentlich freigegeben.'
            : ' Die Seite ist nicht öffentlich freigegeben; das änderst du unter Eigenschaften → Freigaben.');
      }
      if (it.level !== 'alert' && signals.includes('submission')) {
        return 'Verpackt Antworten in einen eigenen Abgabe-Code, der nicht verschlüsselt ist.';
      }
      if (it.level !== 'alert' && signals.includes('teacher_maybe')) {
        return 'Enthält möglicherweise Material für Lehrkräfte.';
      }
      if (it.hosts > 0) {
        const who = it.hosts === 1 ? 'einem fremden Anbieter' : `${it.hosts} fremden Anbietern`;
        return `Lädt Inhalte von ${who}.`;
      }
      if (it.storage > 0) return 'Speichert Daten im Browser.';
      return 'Hinweise zur Seite (z. B. fehlende Dateien oder Browser-Speicher).';
    },

    privacyShareNote(p) {
      const n = (p.privacy_hosts || []).length;
      const signals = p.privacy_signals || [];
      if (signals.includes('teacher')) {
        return 'Diese Seite enthält vermutlich Material für Lehrkräfte. Gib sie nicht an die Klasse weiter.';
      }
      if (p.privacy_level !== 'alert' && signals.includes('submission')) {
        return 'Diese Seite verpackt Antworten in einen eigenen Abgabe-Code, der nicht verschlüsselt ist.';
      }
      if (p.privacy_level !== 'alert' && signals.includes('teacher_maybe')) {
        return 'Diese Seite enthält möglicherweise Material für Lehrkräfte.';
      }
      if (p.privacy_level === 'alert') {
        return 'Diese Seite bindet einen Tracker ein. Wer sie öffnet, wird von fremden Anbietern erfasst.';
      }
      if (n > 0) {
        const who = n === 1 ? 'einem fremden Anbieter' : `${n} fremden Anbietern`;
        return `Diese Seite lädt Inhalte von ${who}; sie erfahren die IP-Adresse der Schüler:innen.`;
      }
      return 'Der Datenschutz-Check hat Hinweise zu dieser Seite (z. B. Speichern im Browser).';
    },

    async rollback(v) {
      if (!confirm(`Auf v${v.version} zurückrollen?\nEine neue Audit-Version wird angelegt.`)) return;
      const r = await HS.fetch(`/api/v1/pages/${this.versions.id}/rollback`, {
        method: 'POST', json: { version: v.version }
      });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        return alert(j.error?.message || 'Rollback fehlgeschlagen.');
      }
      // Page neu laden, um neue active_version zu bekommen
      const pr = await HS.fetch(`/api/v1/pages/${this.versions.id}`);
      if (pr.ok) {
        const j = await pr.json();
        this.versions.active = j.data.active_version;
      }
      // Versionen-Liste neu laden
      const lr = await HS.fetch(`/api/v1/pages/${this.versions.id}/versions`);
      if (lr.ok) {
        const j = await lr.json();
        this.versions.list = j.data || [];
      }
      await this.reload();
    },

    // ---------------------------------------------------------------
    // GitHub-Modal
    // ---------------------------------------------------------------

    async openGithub(p) {
      this.gh = {
        id: p.id, title: p.title, exists: false, has_token: false,
        webhook_url: null, last_synced_at: null, saving: false, error: '',
        form: { repo: '', branch: 'main', file_path: 'index.html', gh_token: '', auto_sync: false },
      };
      this.ghOpen = true;
      // Bestehende Verknüpfung laden
      const r = await HS.fetch(`/api/v1/pages/${p.id}/github`);
      if (r.ok) {
        const j = await r.json();
        const link = j.data;
        this.gh.exists = true;
        this.gh.has_token = !!link.has_token;
        this.gh.webhook_url = link.webhook_url;
        this.gh.last_synced_at = link.last_synced_at;
        Object.assign(this.gh.form, {
          repo: link.repo, branch: link.branch, file_path: link.file_path,
          gh_token: '', auto_sync: !!link.auto_sync,
        });
      }
    },

    closeGithub() { this.ghOpen = false; },

    async saveGithub() {
      this.gh.saving = true;
      this.gh.error = '';
      try {
        const body = {
          repo: this.gh.form.repo.trim(),
          branch: (this.gh.form.branch || 'main').trim(),
          file_path: (this.gh.form.file_path || 'index.html').trim(),
          auto_sync: !!this.gh.form.auto_sync,
        };
        if (this.gh.form.gh_token) body.gh_token = this.gh.form.gh_token;
        const r = await HS.fetch(`/api/v1/pages/${this.gh.id}/github`, { method: 'POST', json: body });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          this.gh.error = j.error?.message || 'Speichern fehlgeschlagen.';
          return;
        }
        const j = await r.json();
        this.gh.exists = true;
        this.gh.has_token = !!j.data.has_token;
        this.gh.webhook_url = j.data.webhook_url;
        this.gh.last_synced_at = j.data.last_synced_at;
        this.gh.form.gh_token = '';
      } catch (e) {
        this.gh.error = 'Netzwerk-Fehler.';
      } finally {
        this.gh.saving = false;
      }
    },

    async unlinkGithub() {
      if (!confirm('GitHub-Verknüpfung dieser Seite lösen? Webhook-Secret wird ungültig.')) return;
      const r = await HS.fetch(`/api/v1/pages/${this.gh.id}/github`, { method: 'DELETE' });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        return alert(j.error?.message || 'Lösen fehlgeschlagen.');
      }
      this.closeGithub();
    },

    async syncGithub() {
      this.gh.saving = true;
      this.gh.error = '';
      try {
        const r = await HS.fetch(`/api/v1/pages/${this.gh.id}/github/sync`, { method: 'POST' });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          this.gh.error = j.error?.message || 'Sync fehlgeschlagen.';
          return;
        }
        const j = await r.json();
        this.gh.last_synced_at = j.data.last_synced_at;
        await this.reload();
      } finally {
        this.gh.saving = false;
      }
    },

    copyWebhook() {
      navigator.clipboard.writeText(this.gh.webhook_url || '').then(
        () => { /* leise */ },
        () => prompt('Webhook-URL:', this.gh.webhook_url || '')
      );
    },

    // ---------------------------------------------------------------
    // Statistik-Modal
    // ---------------------------------------------------------------

    async openStats(p) {
      this.stats = { id: p.id, title: p.title, total: 0, days: 30, range: 30, series: [] };
      this.statsOpen = true;
      await this.loadStats(p.id);
    },

    async loadStats(id) {
      const r = await HS.fetch(`/api/v1/pages/${id}/stats?days=${this.stats.range}`);
      const j = await r.json();
      this.stats.total = j.data.total;
      this.stats.days = j.data.days;
      this.stats.series = j.data.series || [];
      // Chart erst rendern, wenn Alpine die Modal-Sichtbarkeit gesetzt hat
      this.$nextTick(() => this._renderChart());
    },

    _renderChart() {
      if (typeof Chart === 'undefined') return;
      if (this._statsChart) { this._statsChart.destroy(); this._statsChart = null; }
      const canvas = this.$refs.statsChart;
      if (!canvas) return;
      this._statsChart = new Chart(canvas.getContext('2d'), {
        type: 'line',
        data: {
          labels: this.stats.series.map(s => s.date),
          datasets: [{
            label: 'Aufrufe',
            data: this.stats.series.map(s => s.count),
            borderColor: '#0d6efd',
            backgroundColor: 'rgba(13,110,253,0.15)',
            tension: 0.3,
            fill: true,
          }],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: {
            y: { beginAtZero: true, ticks: { precision: 0 } },
            x: { ticks: { maxRotation: 0, autoSkip: true } },
          },
        },
      });
    },

    closeStats() {
      this.statsOpen = false;
      if (this._statsChart) { this._statsChart.destroy(); this._statsChart = null; }
    },

    // ---------------------------------------------------------------
    // Embed-Modal
    // ---------------------------------------------------------------

    async openEmbed(p) {
      this.embed = { title: p.title, url: '', snippet: '' };
      this.embedOpen = true;
      if (!p.primary_share_id) {
        this.embed.snippet = 'Diese Seite hat noch keine Freigabe zum Einbetten.';
        return;
      }
      const r = await HS.fetch(`/api/v1/page-shares/${p.primary_share_id}/embed`);
      if (r.ok) {
        const j = await r.json();
        this.embed.url = j.data.url;
        this.embed.snippet = j.data.snippet;
      }
    },
    closeEmbed() { this.embedOpen = false; },
    copyEmbed() {
      navigator.clipboard.writeText(this.embed.snippet || '').then(
        () => alert('Snippet kopiert.'),
        () => prompt('Snippet:', this.embed.snippet)
      );
    },
    copyEmbedUrl() {
      navigator.clipboard.writeText(this.embed.url || '').then(
        () => alert('Link kopiert: ' + this.embed.url),
        () => prompt('Link:', this.embed.url)
      );
    },

    // ---------------------------------------------------------------
    // QR-Modal
    // ---------------------------------------------------------------

    // src = QR-PNG-Endpoint (/api/v1/{page,folder}-shares/{id}/qr).
    // Der angezeigte Link kommt vom /embed-Endpoint derselben Freigabe — der
    // baut exakt die URL, die auch im QR-Code steckt.
    relinkCountText(n) { return `${n} Link${n === 1 ? '' : 's'}`; },
    relinkExternalText(n) {
      return `${n} Link${n === 1 ? ' zeigt' : 's zeigen'} auf Seiten, die nicht mitgeschickt wurden — die bleiben unverändert.`;
    },
    openRelink({ page = null, folder = null, links = null } = {}) {
      const base = { open: true, busy: false, result: '', warn: '', error: '', later: false, external: 0 };
      if (links) {
        this.relinkModal = { ...base, imported: true, label: '', count: links.repairable,
                             external: links.external, body: { page_ids: links.page_ids } };
      } else if (folder) {
        this.relinkModal = { ...base, imported: false, label: `Im Ordner „${folder.name}“`,
                             count: folder.relink_pending, body: { folder_id: folder.id } };
      } else if (page) {
        this.relinkModal = { ...base, imported: false, label: `In „${page.title}“`,
                             count: page.relink_pending, body: { page_ids: [page.id] } };
      }
    },
    relinkLater() { this.relinkModal.later = true; },
    closeRelink() { this.relinkModal.open = false; },
    async runRelink() {
      const m = this.relinkModal;
      if (m.busy || !m.body) return;
      m.busy = true;
      m.error = '';
      try {
        const r = await HS.fetch('/api/v1/pages/relink', { method: 'POST', json: m.body });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { m.error = j.error?.message || 'Reparieren fehlgeschlagen.'; return; }
        const d = j.data;
        m.result = `✓ ${this.relinkCountText(d.links_rewritten)} in ${d.pages_changed} ` +
          `Seite${d.pages_changed === 1 ? '' : 'n'} repariert.`;
        m.warn = d.private_targets
          ? `${d.private_targets} Link${d.private_targets === 1 ? ' zeigt' : 's zeigen'} auf deine Seiten ohne ` +
            'öffentliche Freigabe. Gib sie frei und repariere dann erneut.'
          : '';
        await this.loadFolders();
        await this.reload();
      } catch (e) {
        m.error = 'Netzwerk-Fehler beim Reparieren.';
      } finally {
        m.busy = false;
      }
    },

    async openQr(title, src) {
      this.qr = { open: true, title: title || '', src, url: '' };
      try {
        const r = await HS.fetch(src.replace(/\/qr$/, '/embed'));
        if (r.ok && this.qr.src === src) this.qr.url = (await r.json()).data.url;
      } catch (e) { /* Link ist Zusatz — QR bleibt nutzbar */ }
    },
    closeQr() { this.qr.open = false; },
    copyQrUrl() {
      navigator.clipboard.writeText(this.qr.url || '').then(
        () => alert('Link kopiert:\n' + this.qr.url),
        () => prompt('Link:', this.qr.url)
      );
    },

    // ---------------------------------------------------------------
    // Export (Paket-Download) + An Kolleg:in senden
    // ---------------------------------------------------------------

    // Aktuelle Mehrfachauswahl beider Leisten (Seiten + Ordner).
    _selection() {
      const pages = this._selectedPages();
      const folders = this.folders.filter(f => this.selectedFolders.includes(f.id));
      return { pages, folders };
    },

    // Eigene Videos, die die Auswahl einbettet und die nicht dabei sind
    //. Scheitert die Frage, wird ohne
    // Nachfrage weitergemacht — Senden und Export dürfen daran nicht hängen.
    async _embeddedVideos(pages, folders) {
      try {
        const r = await HS.fetch('/api/v1/pages/embedded-videos', {
          method: 'POST',
          json: { page_ids: pages.map(p => p.id), folder_ids: folders.map(f => f.id) },
        });
        if (!r.ok) return [];
        return (await r.json()).data || [];
      } catch (_) {
        return [];
      }
    },
    videoListText(videos) {
      return videos.map(v => `· ${v.title} (${this.formatBytes(v.size_bytes)})`).join('\n');
    },

    async downloadPackage({ pages = [], folders = [] }) {
      if (this.exporting) return;
      const videos = await this._embeddedVideos(pages, folders);
      if (videos.length) {
        const one = videos.length === 1;
        const ask = (one ? 'Die Auswahl bettet ein Video ein, das nicht dabei ist:' : 'Die Auswahl bettet Videos ein, die nicht dabei sind:')
          + '\n\n' + this.videoListText(videos) + '\n\n'
          + (one ? 'Das Video mit ins Paket nehmen?' : 'Die Videos mit ins Paket nehmen?')
          + '\n\nOK = mit Video, Abbrechen = ohne Video (die Seite lädt es dann weiter von dir).';
        if (confirm(ask)) pages = [...pages, ...videos];
      }
      let url = '/api/v1/exports', opts = {
        method: 'POST',
        json: { page_ids: pages.map(p => p.id), folder_ids: folders.map(f => f.id) },
      };
      if (pages.length + folders.length === 1) {
        url = pages.length ? `/api/v1/pages/${pages[0].id}/export` : `/api/v1/folders/${folders[0].id}/export`;
        opts = {};
      }
      this.exporting = true;
      this.uploading = true;
      this.uploadStatus = 'Paket wird erstellt …';
      try {
        const r = await HS.fetch(url, opts);
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          return alert(j.error?.message || 'Export fehlgeschlagen.');
        }
        const blob = await r.blob();
        const cd = r.headers.get('content-disposition') || '';
        const m = cd.match(/filename\*=utf-8''([^;]+)/i) || cd.match(/filename="?([^";]+)"?/i);
        const name = m ? decodeURIComponent(m[1]) : 'export.htmlshare.zip';
        const a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = name;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
      } catch (e) {
        alert('Netzwerk-Fehler beim Export.');
      } finally {
        this.exporting = false;
        this.uploading = false;
        this.uploadStatus = '';
      }
    },

    bulkExport() { return this.downloadPackage(this._selection()); },
    bulkSend() { return this.openSend(this._selection()); },

    openSend({ pages = [], folders = [] }) {
      this.sendModal = {
        open: true, pages: [...pages], folders: [...folders],
        q: '', results: [], searched: false, recipients: [],
        listOpen: false, active: -1,
        note: '', busy: false, error: '', done: '',
        sent: [], sentPending: 0, undoing: false, undone: '',
        videos: [], withVideos: true,
      };
      this._embeddedVideos(pages, folders).then(v => { this.sendModal.videos = v; });
      this.searchPeople();
      this.loadSentPending();
      this.$nextTick(() => this.$refs.sendSearch && this.$refs.sendSearch.focus());
    },
    async loadSentPending() {
      try {
        const r = await HS.fetch('/api/v1/transfers/inbox/count');
        if (r.ok) this.sendModal.sentPending = (await r.json()).data.sent_pending || 0;
      } catch (_) { /* Hinweis ist Komfort */ }
    },
    closeSend() {
      const wasDone = !!this.sendModal.done;
      this.sendModal.open = false;
      if (wasDone) { this.selected = []; this.selectedFolders = []; }
    },

    async searchPeople() {
      const q = this.sendModal.q.trim();
      try {
        const r = await HS.fetch('/api/v1/users/directory?q=' + encodeURIComponent(q));
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { this.sendModal.error = j.error?.message || 'Personensuche fehlgeschlagen.'; return; }
        if (this.sendModal.q.trim() !== q) return;  // veraltete Antwort
        this.sendModal.results = j.data || [];
        this.sendModal.searched = true;
        this.sendModal.active = -1;
      } catch (_) {
        this.sendModal.error = 'Netzwerk-Fehler bei der Personensuche.';
      }
    },
    sendCandidates() {
      const chosen = new Set(this.sendModal.recipients.map(r => r.id));
      return this.sendModal.results.filter(p => !chosen.has(p.id));
    },
    addRecipient(person) {
      if (!this.sendModal.recipients.some(r => r.id === person.id)) this.sendModal.recipients.push(person);
      this.sendModal.q = '';
      this.searchPeople();
      this.$refs.sendSearch && this.$refs.sendSearch.focus();
    },
    // Combobox: Liste beim Fokussieren, Pfeiltasten, Enter, Esc.
    openPeopleList() {
      this.sendModal.listOpen = true;
      if (!this.sendModal.searched) this.searchPeople();
    },
    closePeopleList() {
      this.sendModal.listOpen = false;
      this.sendModal.active = -1;
    },
    movePerson(delta) {
      if (!this.sendModal.listOpen) { this.openPeopleList(); return; }
      const n = this.sendCandidates().length;
      if (n === 0) return;
      this.sendModal.active = (this.sendModal.active + delta + n) % n;
      this.$nextTick(() => {
        const el = document.getElementById('send-person-' + this.sendModal.active);
        el && el.scrollIntoView({ block: 'nearest' });
      });
    },
    onPeopleEscape(evt) {
      if (!this.sendModal.listOpen) return;  // zweites Esc schließt das Modal
      evt.stopPropagation();
      this.closePeopleList();
    },
    removeRecipient(person) {
      this.sendModal.recipients = this.sendModal.recipients.filter(r => r.id !== person.id);
    },
    pickActivePerson() {
      const list = this.sendCandidates();
      const person = list[this.sendModal.active] || (this.sendModal.q.trim() ? list[0] : null);
      if (person) this.addRecipient(person);
    },

    async submitSend() {
      const m = this.sendModal;
      if (!m.recipients.length || m.busy) return;
      m.busy = true;
      m.error = '';
      try {
        const r = await HS.fetch('/api/v1/transfers', {
          method: 'POST',
          json: {
            page_ids: [...m.pages, ...(m.withVideos ? m.videos : [])].map(p => p.id),
            folder_ids: m.folders.map(f => f.id),
            recipient_ids: m.recipients.map(p => p.id),
            note: m.note.trim() || null,
          },
        });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) { m.error = j.error?.message || 'Senden fehlgeschlagen.'; return; }
        m.sent = j.data || [];
        m.done = m.recipients.map(p => p.display_name).join(', ');
        m.listOpen = false;
        HS.refreshInboxBadge();
      } catch (_) {
        m.error = 'Netzwerk-Fehler beim Senden.';
      } finally {
        m.busy = false;
      }
    },

    // „Rückgängig“ in der Erfolgsansicht: jede eben angelegte Sendung
    // einzeln zurückziehen. Scheitert es (409), hat die Person inzwischen
    // angenommen oder abgelehnt.
    async undoSend() {
      const m = this.sendModal;
      if (m.undoing || !m.sent.length) return;
      m.undoing = true;
      try {
        const results = await Promise.all(m.sent.map(async (t) => {
          try {
            const r = await HS.fetch(`/api/v1/transfers/${t.id}/withdraw`, { method: 'POST' });
            return { t, ok: r.ok };
          } catch (_) {
            return { t, ok: false };
          }
        }));
        const ok = results.filter(x => x.ok).map(x => x.t.recipient.display_name);
        const failed = results.filter(x => !x.ok).map(x => x.t.recipient.display_name);
        m.sent = results.filter(x => !x.ok).map(x => x.t);
        m.undone = failed.length === 0
          ? 'Zurückgezogen. Niemand hat etwas bekommen.'
          : (ok.length ? `Zurückgezogen bei ${ok.join(', ')}. ` : '')
            + `Nicht mehr möglich bei ${failed.join(', ')} (bereits angenommen oder abgelehnt).`;
        HS.refreshInboxBadge();
      } finally {
        m.undoing = false;
      }
    },

    // ---------------------------------------------------------------
    // Freigaben-Manager (Seiten + Ordner, in den Eigenschaften-Modals)
    // ---------------------------------------------------------------

    async loadShareManager(kind, itemId, itemTitle) {
      const m = this.shareMgr;
      m.kind = kind;
      m.itemId = itemId;
      m.itemTitle = itemTitle;
      m.urlPrefix = kind === 'folder' ? 'f' : 'p';
      m.listBase = kind === 'folder'
        ? `/api/v1/folders/${itemId}/shares`
        : `/api/v1/pages/${itemId}/shares`;
      m.itemBase = kind === 'folder' ? '/api/v1/folder-shares' : '/api/v1/page-shares';
      m.list = [];
      m.error = '';
      m.editorOpen = false;
      m.editorError = '';
      m.loading = true;
      try {
        const r = await HS.fetch(m.listBase);
        const j = await r.json();
        m.list = j.data || [];
      } catch (e) {
        m.error = 'Freigaben konnten nicht geladen werden.';
      } finally {
        m.loading = false;
      }
    },

    openShareEditor(share) {
      const m = this.shareMgr;
      m.editorError = '';
      if (share) {
        m.mode = 'edit';
        m.form = {
          id: share.id,
          name: share.name,
          custom_slug: share.custom_slug || '',
          is_public: !!share.is_public,
          password: '',
          remove_password: false,
          has_password: !!share.has_password,
          expires_at_local: this._toLocalInput(share.expires_at),
          unlimited: !share.expires_at,
          responses_mode: share.responses_mode || 'off',
          // Stufe, wie sie gespeichert ist (für den Link „Ergebnisse“)
          saved_mode: share.responses_mode || 'off',
          responses_count: share.responses_count || 0,
          // War die Freigabe schon öffentlich ohne Passwort? Dann keine Rückfrage.
          was_open: !!share.is_public && !share.has_password,
        };
      } else {
        m.mode = 'create';
        // Neue Freigabe: Ablauf auf Default (heute + 365 Tage) vorbelegen,
        // damit das Verhalten sichtbar/änderbar ist statt implizit.
        const inOneYear = new Date(Date.now() + 365 * 86400 * 1000);
        m.form = {
          id: null, name: '', custom_slug: '', is_public: true,
          password: '', remove_password: false, has_password: false,
          expires_at_local: this._toLocalInput(inOneYear.toISOString()),
          unlimited: false,
          responses_mode: 'off', responses_count: 0,
          was_open: false,
        };
      }
      m.teacherConfirm = false;
      m.editorOpen = true;
    },

    closeShareEditor() {
      this.shareMgr.editorOpen = false;
      this.shareMgr.editorError = '';
      this.shareMgr.teacherConfirm = false;
    },

    // Rückfrage (keine Sperre): Die Seite enthält vermutlich Material für
    // Lehrkräfte und würde mit dieser Änderung neu öffentlich ohne Passwort.
    _shareNeedsTeacherConfirm() {
      const m = this.shareMgr;
      const f = m.form;
      if (m.kind !== 'page' || !this.props || this.props.id !== m.itemId) return false;
      if (!(this.props.privacy_signals || []).includes('teacher')) return false;
      const hasPassword = !!f.password || (!!f.has_password && !f.remove_password);
      return !!f.is_public && !hasPassword && !f.was_open;
    },

    _shareExpiry(f) {
      // unbegrenzt → null; sonst gesetztes Datum; leeres Datum (nicht
      // unbegrenzt) → ebenfalls null (interpretiert als "kein Ablauf").
      if (f.unlimited) return null;
      return this._fromLocalInput(f.expires_at_local);
    },

    async saveShare(confirmed) {
      const m = this.shareMgr;
      const f = m.form;
      if (!f.name.trim()) { m.editorError = 'Bitte einen Namen vergeben.'; return; }
      if (!confirmed && this._shareNeedsTeacherConfirm()) { m.teacherConfirm = true; return; }
      m.teacherConfirm = false;
      m.saving = true;
      m.editorError = '';
      try {
        const body = {
          name: f.name.trim(),
          custom_slug: f.custom_slug.trim() || null,
          is_public: !!f.is_public,
          expires_at: this._shareExpiry(f),
        };
        // Nur Seiten kennen die Stufe; private Freigaben speichern nie.
        if (m.kind === 'page') {
          const mode = f.is_public ? f.responses_mode : 'off';
          if (this.responsesEnabled || mode === 'off') body.responses_mode = mode;
        }
        if (m.mode === 'edit' && f.remove_password) {
          body.password = '';
        } else if (f.password) {
          body.password = f.password;
        }
        const url = m.mode === 'create' ? m.listBase : `${m.itemBase}/${f.id}`;
        const method = m.mode === 'create' ? 'POST' : 'PUT';
        const r = await HS.fetch(url, { method, json: body });
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          m.editorError = j.error?.message || 'Speichern fehlgeschlagen.';
          return;
        }
        m.editorOpen = false;
        await this._reloadSharesAndDashboard();
      } catch (e) {
        m.editorError = 'Netzwerk-Fehler.';
      } finally {
        m.saving = false;
      }
    },

    async deleteShare(share) {
      const m = this.shareMgr;
      if (!confirm(`Freigabe "${share.name}" löschen?\nDer Link funktioniert danach nicht mehr.`)) return;
      m.error = '';
      try {
        const r = await HS.fetch(`${m.itemBase}/${share.id}`, { method: 'DELETE' });
        if (!r.ok && r.status !== 204) {
          const j = await r.json().catch(() => ({}));
          m.error = j.error?.message || 'Löschen fehlgeschlagen.';
          return;
        }
        await this._reloadSharesAndDashboard();
      } catch (e) {
        m.error = 'Netzwerk-Fehler.';
      }
    },

    async deleteShareResponses() {
      const m = this.shareMgr;
      const n = m.form.responses_count;
      if (!confirm(`${n} gespeicherte ${n === 1 ? 'Stand' : 'Stände'} endgültig löschen?\n`
          + 'Die Schüler:innen können danach nicht mehr mit ihrem Code weitermachen.')) return;
      m.editorError = '';
      try {
        const r = await HS.fetch(`${m.itemBase}/${m.form.id}/responses`, { method: 'DELETE' });
        if (!r.ok && r.status !== 204) {
          const j = await r.json().catch(() => ({}));
          m.editorError = j.error?.message || 'Löschen fehlgeschlagen.';
          return;
        }
        m.form.responses_count = 0;
        const row = m.list.find(s => s.id === m.form.id);
        if (row) row.responses_count = 0;
      } catch (e) {
        m.editorError = 'Netzwerk-Fehler.';
      }
    },

    async _reloadSharesAndDashboard() {
      const m = this.shareMgr;
      // Freigaben-Liste im offenen Modal frisch laden …
      await this.loadShareManager(m.kind, m.itemId, m.itemTitle);
      // … und die Dashboard-Aggregate (Karten-Badges / primaere Freigabe,
      // Sidebar-Share-Icons) aktualisieren.
      if (m.kind === 'folder') await this.loadFolders();
      else await this.reload();
    },

    copyShareLink(s) {
      const prefix = this.shareMgr.urlPrefix;
      const slug = s.custom_slug || s.slug;
      const url = s.is_public
        ? `${this.pagesBase || (this.pagesHost ? 'https://' + this.pagesHost : location.origin)}/${prefix}/${slug}`
        : `${this.shareHost ? 'https://' + this.shareHost : location.origin}/${prefix}/${slug}`;
      navigator.clipboard.writeText(url).then(
        () => alert('Link kopiert:\n' + url),
        () => prompt('Link:', url)
      );
    },

    // ---------------------------------------------------------------
    // Helpers
    // ---------------------------------------------------------------

    _toLocalInput(iso) {
      if (!iso) return '';
      const d = new Date(iso);
      if (isNaN(d)) return '';
      const pad = n => String(n).padStart(2, '0');
      return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    },

    _fromLocalInput(local) {
      if (!local) return null;
      const d = new Date(local);
      if (isNaN(d)) return null;
      return d.toISOString();
    },

    formatBytes(b) {
      if (!b) return '0 B';
      const u = ['B', 'KB', 'MB', 'GB'];
      const i = Math.min(u.length - 1, Math.floor(Math.log(b) / Math.log(1024)));
      return (b / Math.pow(1024, i)).toFixed(i ? 1 : 0) + ' ' + u[i];
    },

    formatDate(iso) {
      if (!iso) return '';
      try { return new Date(iso).toLocaleDateString('de-DE'); } catch { return iso; }
    },

    formatDateTime(iso) {
      if (!iso) return '';
      try { return new Date(iso).toLocaleString('de-DE'); } catch { return iso; }
    },
  };
}
