# Bibliotheken anderer Projekte

HTMLShare selbst steht unter der AGPL-3.0-or-later (siehe `LICENSE`). Es
bringt Bibliotheken anderer Projekte mit, die unter eigenen, freien Lizenzen
stehen.

## In der Oberfläche

Diese Dateien sind nicht im Repo. `scripts/fetch-vendor.sh` lädt sie in genau
diesen Versionen nach `app/static/vendor/`, beim Bauen des Images von selbst,
und legt die Lizenztexte daneben nach `app/static/vendor/licenses/`. Jede
Instanz liefert sie unter `/static/vendor/licenses/` mit aus.

| Bibliothek | Version | Lizenz | Lizenztext | Projekt |
|---|---|---|---|---|
| Bootstrap | 5.3.3 | MIT | `bootstrap.txt` | <https://getbootstrap.com> |
| Bootstrap Icons | 1.11.3 | MIT | `bootstrap-icons.txt` | <https://icons.getbootstrap.com> |
| htmx | 2.0.3 | 0BSD | `htmx.txt` | <https://htmx.org> |
| Alpine.js | 3.14.1 | MIT | `alpine.txt` | <https://alpinejs.dev> |
| Chart.js | 4.4.4 | MIT | `chart.txt` | <https://www.chartjs.org> |
| SortableJS | 1.15.2 | MIT | `sortable.txt` | <https://github.com/SortableJS/Sortable> |
| DragDropTouch | 1.3.1 | MIT | `drag-drop-touch.txt` | <https://github.com/drag-drop-touch-js/dragdroptouch> |
| driver.js | 1.8.0 | MIT | `driver.txt` | <https://driverjs.com> |
| scorm-again | 3.5.0 | MIT | `scorm-again.txt` | <https://github.com/jcputney/scorm-again> |
| SnapDOM | 3.10.0 | MIT | `snapdom.txt` | <https://github.com/zumerlab/snapdom> |
| jsPDF | 4.2.1 | MIT | `jspdf.txt` | <https://github.com/parallax/jsPDF> |

## Im Server und im Renderer

Die Python-Pakete aus `requirements.txt` und `renderer/requirements.txt`
installiert `pip` beim Bauen der Images; ihre Lizenztexte liegen im Image bei
den Paketen (`…/site-packages/<paket>.dist-info/`). Die Images beruhen auf
`python:3.12-slim` (App), `mcr.microsoft.com/playwright/python` (Renderer,
mit Chromium), `postgres:16-alpine` (Datenbank) und, bei Variante A und C,
`caddy` (Reverse Proxy). Für deren Inhalte gelten die Lizenzen dieser Projekte.

## Im Umwandlungsdienst

Das Image `transcoder` beruht auf `python:3.12-slim-trixie` und enthält ein
selbst gebautes **FFmpeg** (Version und SHA-256 der Quelle in
`transcoder/Dockerfile`, Quelle von <https://ffmpeg.org/releases/>). Es ist mit
`--enable-gpl` und **libx264** gebaut und steht damit unter der
**GPL-2.0-or-later**. Die Bibliotheken `libx264` (GPL-2.0-or-later) und
`libzimg` (WTFPL) kommen als Debian-Pakete ins Image; ihre Lizenztexte liegen
unter `/usr/share/doc/<paket>/copyright`. Wer das Image weitergibt, gibt damit
auch diese Programme weiter und muss ihre Quellen anbieten: die FFmpeg-Quelle
der eingetragenen Version und die Debian-Quellpakete (`apt-get source`).
