#!/usr/bin/env bash
# Holt pinned Versionen von Bootstrap, Bootstrap Icons, htmx und Alpine.js
# in app/static/vendor/. Self-Hosting (kein latest, keine CDN).
#
# Einmal nach `git clone` ausfuehren:
#     bash scripts/fetch-vendor.sh

set -euo pipefail

BOOTSTRAP_VERSION="5.3.3"
BOOTSTRAP_ICONS_VERSION="1.11.3"
HTMX_VERSION="2.0.3"
ALPINE_VERSION="3.14.1"
CHARTJS_VERSION="4.4.4"
SORTABLE_VERSION="1.15.2"
# DragDropTouch — Polyfill, der HTML5-DnD auf Touch-Geraeten (iPadOS, Android)
# nutzbar macht. Long-Press startet das Drag, alle dragstart/dragover/drop-
# Events feuern wie auf Desktop. Wird in base.html VOR Alpine geladen, damit
# das Dashboard-DnD (Pages + Ordner) auf iPad funktioniert.
# Quelle: https://www.npmjs.com/package/drag-drop-touch (Bernardo Castilho, MIT)
DRAGDROPTOUCH_VERSION="1.3.1"
# driver.js — gefuehrter Rundgang im Dashboard (static/js/tour.js). MIT.
# Quelle: https://www.npmjs.com/package/driver.js
DRIVERJS_VERSION="1.8.0"
# scorm-again — SCORM-1.2/2004-Schnittstelle der SCORM-Abspielseite
# (static/js/scorm-player.js). MIT. Quelle: https://www.npmjs.com/package/scorm-again
SCORM_AGAIN_VERSION="3.5.0"
# SnapDOM — DOM → Bild für „Als PDF speichern“ (static/js/htmlshare-print.js).
# MIT, aktiv gepflegt. html2canvas kam nicht in Frage: letzter Release 2022,
# damit älter als zwölf Monate.
# Quelle: https://www.npmjs.com/package/@zumer/snapdom
SNAPDOM_VERSION="3.10.0"
# jsPDF — die Teilbilder zu einem A4-PDF zusammensetzen. MIT.
# Quelle: https://www.npmjs.com/package/jspdf
JSPDF_VERSION="4.2.1"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VENDOR="$ROOT/app/static/vendor"

mkdir -p "$VENDOR/bootstrap" "$VENDOR/bootstrap-icons" "$VENDOR/htmx" "$VENDOR/alpine" "$VENDOR/chart" "$VENDOR/sortable" "$VENDOR/drag-drop-touch" "$VENDOR/driver" "$VENDOR/scorm-again" "$VENDOR/snapdom" "$VENDOR/jspdf"

echo "[vendor] Bootstrap $BOOTSTRAP_VERSION ..."
curl -fsSL -o "$VENDOR/bootstrap/bootstrap.min.css" \
  "https://cdn.jsdelivr.net/npm/bootstrap@${BOOTSTRAP_VERSION}/dist/css/bootstrap.min.css"
curl -fsSL -o "$VENDOR/bootstrap/bootstrap.bundle.min.js" \
  "https://cdn.jsdelivr.net/npm/bootstrap@${BOOTSTRAP_VERSION}/dist/js/bootstrap.bundle.min.js"

echo "[vendor] Bootstrap Icons $BOOTSTRAP_ICONS_VERSION ..."
curl -fsSL -o "$VENDOR/bootstrap-icons/bootstrap-icons.css" \
  "https://cdn.jsdelivr.net/npm/bootstrap-icons@${BOOTSTRAP_ICONS_VERSION}/font/bootstrap-icons.min.css"
mkdir -p "$VENDOR/bootstrap-icons/fonts"
curl -fsSL -o "$VENDOR/bootstrap-icons/fonts/bootstrap-icons.woff2" \
  "https://cdn.jsdelivr.net/npm/bootstrap-icons@${BOOTSTRAP_ICONS_VERSION}/font/fonts/bootstrap-icons.woff2"
curl -fsSL -o "$VENDOR/bootstrap-icons/fonts/bootstrap-icons.woff" \
  "https://cdn.jsdelivr.net/npm/bootstrap-icons@${BOOTSTRAP_ICONS_VERSION}/font/fonts/bootstrap-icons.woff"

echo "[vendor] htmx $HTMX_VERSION ..."
curl -fsSL -o "$VENDOR/htmx/htmx.min.js" \
  "https://cdn.jsdelivr.net/npm/htmx.org@${HTMX_VERSION}/dist/htmx.min.js"

echo "[vendor] Alpine.js $ALPINE_VERSION ..."
curl -fsSL -o "$VENDOR/alpine/alpine.min.js" \
  "https://cdn.jsdelivr.net/npm/alpinejs@${ALPINE_VERSION}/dist/cdn.min.js"

echo "[vendor] Chart.js $CHARTJS_VERSION ..."
curl -fsSL -o "$VENDOR/chart/chart.umd.min.js" \
  "https://cdn.jsdelivr.net/npm/chart.js@${CHARTJS_VERSION}/dist/chart.umd.min.js"

echo "[vendor] SortableJS $SORTABLE_VERSION ..."
curl -fsSL -o "$VENDOR/sortable/Sortable.min.js" \
  "https://cdn.jsdelivr.net/npm/sortablejs@${SORTABLE_VERSION}/Sortable.min.js"

echo "[vendor] DragDropTouch $DRAGDROPTOUCH_VERSION ..."
curl -fsSL -o "$VENDOR/drag-drop-touch/DragDropTouch.js" \
  "https://cdn.jsdelivr.net/npm/drag-drop-touch@${DRAGDROPTOUCH_VERSION}/DragDropTouch.js"

echo "[vendor] driver.js $DRIVERJS_VERSION ..."
curl -fsSL -o "$VENDOR/driver/driver.js.iife.js" \
  "https://cdn.jsdelivr.net/npm/driver.js@${DRIVERJS_VERSION}/dist/driver.js.iife.js"
curl -fsSL -o "$VENDOR/driver/driver.css" \
  "https://cdn.jsdelivr.net/npm/driver.js@${DRIVERJS_VERSION}/dist/driver.css"

echo "[vendor] scorm-again $SCORM_AGAIN_VERSION ..."
curl -fsSL -o "$VENDOR/scorm-again/scorm12.min.js" \
  "https://cdn.jsdelivr.net/npm/scorm-again@${SCORM_AGAIN_VERSION}/dist/scorm12.min.js"
curl -fsSL -o "$VENDOR/scorm-again/scorm2004.min.js" \
  "https://cdn.jsdelivr.net/npm/scorm-again@${SCORM_AGAIN_VERSION}/dist/scorm2004.min.js"

echo "[vendor] SnapDOM $SNAPDOM_VERSION ..."
curl -fsSL -o "$VENDOR/snapdom/snapdom.js" \
  "https://cdn.jsdelivr.net/npm/@zumer/snapdom@${SNAPDOM_VERSION}/dist/snapdom.js"

echo "[vendor] jsPDF $JSPDF_VERSION ..."
curl -fsSL -o "$VENDOR/jspdf/jspdf.umd.min.js" \
  "https://cdn.jsdelivr.net/npm/jspdf@${JSPDF_VERSION}/dist/jspdf.umd.min.js"

# Lizenztexte der gepinnten Versionen, siehe THIRD_PARTY_LICENSES.md. Alpine.js
# hat im npm-Paket keine Lizenzdatei; sie kommt aus dem Git-Tag derselben Version.
LICENSES="$VENDOR/licenses"
mkdir -p "$LICENSES"
lic() { curl -fsSL -o "$LICENSES/$1" "$2"; }
echo "[vendor] Lizenztexte ..."
lic bootstrap.txt       "https://cdn.jsdelivr.net/npm/bootstrap@${BOOTSTRAP_VERSION}/LICENSE"
lic bootstrap-icons.txt "https://cdn.jsdelivr.net/npm/bootstrap-icons@${BOOTSTRAP_ICONS_VERSION}/LICENSE"
lic htmx.txt            "https://cdn.jsdelivr.net/npm/htmx.org@${HTMX_VERSION}/LICENSE"
lic alpine.txt          "https://cdn.jsdelivr.net/gh/alpinejs/alpine@v${ALPINE_VERSION}/LICENSE.md"
lic chart.txt           "https://cdn.jsdelivr.net/npm/chart.js@${CHARTJS_VERSION}/LICENSE.md"
lic sortable.txt        "https://cdn.jsdelivr.net/npm/sortablejs@${SORTABLE_VERSION}/LICENSE"
lic drag-drop-touch.txt "https://cdn.jsdelivr.net/npm/drag-drop-touch@${DRAGDROPTOUCH_VERSION}/LICENSE"
lic driver.txt          "https://cdn.jsdelivr.net/npm/driver.js@${DRIVERJS_VERSION}/license"
lic scorm-again.txt     "https://cdn.jsdelivr.net/npm/scorm-again@${SCORM_AGAIN_VERSION}/LICENSE"
lic snapdom.txt         "https://cdn.jsdelivr.net/npm/@zumer/snapdom@${SNAPDOM_VERSION}/LICENSE"
lic jspdf.txt           "https://cdn.jsdelivr.net/npm/jspdf@${JSPDF_VERSION}/LICENSE"

echo "[vendor] Fertig — Dateien liegen in app/static/vendor/."
