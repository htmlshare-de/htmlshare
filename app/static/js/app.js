// Gemeinsame Front-End-Utilities (Block 3 — Skelett).
// htmx und Alpine.js werden separat geladen; hier liegt nur leichtgewichtiger
// Glue-Code. In Block 5 kommen Toast-Helper, Modal-Helper, Theme-Toggle dazu.

(function () {
  // Menüs (⋯) in scrollbaren Tabellen: .table-responsive schneidet alles ab,
  // was über ihren Rand hinausgeht — der Eintrag „Löschen“ unten im Menü war
  // in der Benutzerverwaltung so nicht erreichbar. Mit der Popper-Strategie
  // „fixed“ liegt das Menü über der Seite. Das Attribut muss vor Bootstraps
  // eigenem Klick-Handler stehen, daher Capture-Phase; Bootstrap liest es
  // beim Anlegen der Dropdown-Instanz.
  document.addEventListener('click', function (e) {
    var toggle = e.target && e.target.closest && e.target.closest('[data-bs-toggle="dropdown"]');
    if (!toggle || toggle.hasAttribute('data-bs-popper-config')) return;
    if (toggle.closest('.table-responsive')) {
      toggle.setAttribute('data-bs-popper-config', '{"strategy":"fixed"}');
    }
  }, true);

  function csrfToken() {
    var m = document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);
    return m ? decodeURIComponent(m[1]) : '';
  }

  // Globaler fetch-Wrapper, der CSRF-Token automatisch setzt.
  window.HS = {
    fetch: function (url, options) {
      options = options || {};
      var noMfaRedirect = !!options.noMfaRedirect;
      delete options.noMfaRedirect;
      options.credentials = options.credentials || 'same-origin';
      options.headers = Object.assign({}, options.headers || {});
      if (['POST', 'PUT', 'PATCH', 'DELETE'].indexOf((options.method || 'GET').toUpperCase()) >= 0) {
        options.headers['X-CSRF-Token'] = csrfToken();
      }
      if (options.json !== undefined) {
        options.headers['Content-Type'] = 'application/json';
        options.body = JSON.stringify(options.json);
        delete options.json;
      }
      return fetch(url, options).then(function (r) {
        // Zwei-Faktor-Anmeldung für den Admin-Bereich (services/mfa.py):
        // fehlt die Bestätigung, zur Bestätigungsseite bzw. zur Einrichtung
        // im Profil. Die Antwort geht trotzdem an den Aufrufer zurück.
        if (r.status !== 403) return r;
        // Hintergrund-Abfragen (Zähler im Menü) leiten nie um: ``noMfaRedirect``.
        // Und von der Bestätigungsseite aus gibt es nichts umzuleiten — sonst
        // hängt sich die Adresse endlos an sich selbst an.
        if (noMfaRedirect || location.pathname === '/admin/bestaetigen') return r;
        return r.clone().json().then(function (j) {
          var code = j && j.error && j.error.code;
          if (code === 'MFA_REQUIRED') {
            var here = location.pathname + location.search;
            var weiter = (location.pathname === '/admin' || location.pathname.indexOf('/admin/') === 0)
              ? '?weiter=' + encodeURIComponent(here) : '';
            location.href = '/admin/bestaetigen' + weiter;
          } else if (code === 'MFA_ENROLMENT_REQUIRED') {
            location.href = '/profil#zwei-faktor';
          }
          return r;
        }, function () { return r; });
      });
    },
    csrfToken: csrfToken,
    logout: async function () {
      // Auch wenn der Server 404/CSRF zurückwirft: Cookie wird beim Redirect
      // ohnehin von der nächsten Login-Page-Logik nicht mehr akzeptiert.
      try {
        await this.fetch('/api/v1/auth/logout', { method: 'POST' });
      } catch (_) { /* still navigate away */ }
      location.href = '/';
    },
    // Standard- oder Expertenmodus am Konto speichern (POST /api/v1/me/ui-mode)
    // und neu laden — Navigation und Knöpfe rendert der Server je Modus.
    setUiMode: async function (mode, input) {
      if (input) input.disabled = true;
      try {
        var r = await this.fetch('/api/v1/me/ui-mode', { method: 'POST', json: { mode: mode } });
        if (!r.ok) throw new Error('HTTP ' + r.status);
        location.reload();
      } catch (_) {
        if (input) { input.disabled = false; input.checked = !input.checked; }
        alert('Der Modus konnte nicht gespeichert werden. Bitte später erneut versuchen.');
      }
    },
    // Zähler offener Sendungen im Nav-Eintrag "Postkorb" (nur wenn vorhanden).
    refreshInboxBadge: async function () {
      var badge = document.getElementById('hs-inbox-badge');
      if (!badge) return;
      try {
        var r = await this.fetch('/api/v1/transfers/inbox/count');
        if (!r.ok) return;
        var d = (await r.json()).data;
        var n = d.pending || 0, out = d.sent_pending || 0;
        badge.textContent = n;
        badge.classList.toggle('d-none', n === 0);
        // Eigene offene Sendungen nur im Tooltip — zwei Zahlen am Knopf verwirren.
        var link = badge.closest('a');
        if (link) {
          var parts = ['Postkorb'];
          parts.push(n ? n + ' neu' : 'Von Kolleg:innen erhaltenes Material');
          if (out) parts.push(out + ' von dir gesendet, noch nicht abgeholt');
          link.title = parts.join(' · ');
        }
      } catch (_) { /* Badge ist Komfort — still */ }
    },
  };
  // Zähler am Menüpunkt „System“: erreichte Zugriffsgrenzen der letzten 24
  // Stunden (nur Superadmins haben das Element).
  window.HS.refreshLimitsBadge = async function () {
    var badge = document.getElementById('hs-limits-badge');
    if (!badge) return;
    try {
      // Nur ein Hinweis: Fehlt die Zwei-Faktor-Bestätigung, bleibt der Zähler
      // leer. Eine Umleitung von hier aus träfe jede Seite der App.
      var r = await window.HS.fetch('/api/v1/admin/throttle/summary', { noMfaRedirect: true });
      if (!r.ok) return;
      var n = ((await r.json()).data || {}).hits_24h || 0;
      badge.textContent = n > 999 ? '999+' : n;
      badge.classList.toggle('d-none', n === 0);
      var link = badge.closest('a');
      if (link) {
        link.href = n ? '/admin/settings#zugriffsgrenzen' : '/admin/settings';
        link.title = n ? n + ' erreichte Zugriffsgrenzen in den letzten 24 Stunden' : '';
      }
    } catch (e) { /* Zähler ist nur ein Hinweis */ }
  };
  document.addEventListener('DOMContentLoaded', function () {
    window.HS.refreshInboxBadge();
    window.HS.refreshLimitsBadge();
  });
})();
