// Abspielseite einer YouTube-Seite (templates/pages/youtube_player.html).
//
// Zwei-Klick: Der Player von youtube-nocookie.com lädt erst nach dem Klick
// auf „Abspielen“. Mit „Auf diesem Gerät immer erlauben“ merkt sich der
// Browser die Wahl (localStorage dieser Seiten-Adresse, nicht der Server);
// dann lädt der Player sofort. „Erlaubnis zurücknehmen“ löscht die Wahl.
(function () {
  "use strict";
  var KEY = "hs-youtube-ok";
  var root = document.getElementById("hs-yt");
  if (!root) { return; }
  var stage = document.getElementById("hs-yt-stage");
  var consent = document.getElementById("hs-yt-consent");
  var play = document.getElementById("hs-yt-play");
  var remember = document.getElementById("hs-yt-remember");
  var revoke = document.getElementById("hs-yt-revoke");
  var revoked = document.getElementById("hs-yt-revoked");

  function store() {
    // Ohne eigene Seiten-Adresse (Sandbox) oder bei gesperrtem Speicher wirft
    // der Zugriff — dann wird eben jedes Mal gefragt.
    try { return window.localStorage; } catch (e) { return null; }
  }
  function remembered() {
    var s = store();
    try { return !!s && s.getItem(KEY) === "1"; } catch (e) { return false; }
  }
  function showRevoke() {
    if (revoke) { revoke.hidden = !remembered(); }
  }
  function load() {
    if (!consent || !stage) { return; }
    var frame = document.createElement("iframe");
    frame.src = root.getAttribute("data-embed");
    frame.title = root.getAttribute("data-frame-title") || "YouTube-Video";
    frame.setAttribute("allow", "autoplay; fullscreen; picture-in-picture; encrypted-media");
    frame.setAttribute("allowfullscreen", "");
    // YouTube verlangt seit 2025 eine Herkunftsangabe; mehr als die Adresse
    // dieses Servers geht nicht mit.
    frame.setAttribute("referrerpolicy", "strict-origin");
    stage.replaceChild(frame, consent);
    consent = null;
    showRevoke();
  }

  if (play) {
    play.addEventListener("click", function () {
      if (remember && remember.checked) {
        var s = store();
        try { if (s) { s.setItem(KEY, "1"); } } catch (e) { /* nicht merkbar */ }
      }
      load();
    });
  }
  if (revoke) {
    revoke.addEventListener("click", function () {
      var s = store();
      try { if (s) { s.removeItem(KEY); } } catch (e) { /* nichts gemerkt */ }
      revoke.hidden = true;
      if (revoked) { revoked.hidden = false; }
    });
  }
  if (remembered()) {
    load();
  } else {
    showRevoke();
  }
})();
