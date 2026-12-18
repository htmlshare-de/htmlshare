// dnd-touch-config.js — Touch-Verhalten des DragDropTouch-Polyfills justieren.
//
// Geschichte: Früher waren Ordnerzeilen und Kacheln als Ganzes `draggable`.
// Auf dem Handy startete das Polyfill dann schon beim Wischen ein Drag — Scrollen
// ging nicht. Workaround war der Press-Hold-Modus (Drag erst nach 400 ms Halten).
//
// Heute: Auf Touch ist nur noch ein sichtbarer Griff (⠿) draggable, der Body der
// Karte/Zeile nicht (siehe :draggable="!isTouch" im dashboard.html). Damit scrollt
// der Body nativ und es gibt keine Scroll-Entführung mehr — der Press-Hold-Hack
// ist überflüssig. Schlimmer noch: Er würde den bewusst gegriffenen Griff erst
// nach 400 ms scharf schalten. Deshalb Sofort-Drag: Griff anfassen = sofort ziehen.
//
// Warum von hier statt in der Vendor-Datei: DragDropTouch.js wird per
// scripts/fetch-vendor.sh vom CDN gezogen — Edits dort wären beim Re-Vendoring weg.
// Die Konstanten sind statische Felder der DragDropTouch-Klasse, die das Polyfill
// bei JEDEM Touch live ausliest. Setzen nach dem Laden (der Singleton existiert da
// schon) wirkt deshalb trotzdem. Muss NACH DragDropTouch.js geladen werden.
(function () {
  var ns = window.DragDropTouch;
  var DDT = ns && ns.DragDropTouch;
  if (!DDT) return;

  DDT._ISPRESSHOLDMODE = false; // Sofort-Drag: nur Griffe sind draggable, kein Halten nötig
})();
