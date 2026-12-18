"""„Als PDF speichern“ auf der Seite — Schalter je Seite und Skript-Tag.


Hintergrund: Auf den iPads der Schule ist AirPrint gesperrt, also gibt es
keinen Druckdialog und damit auch kein „Als PDF speichern“ des Browsers.
Deshalb baut HTMLShare die PDF selbst — im Gerät des Kindes, aus dem
aktuellen Zustand der Seite einschließlich der Eingaben
(``static/js/htmlshare-print.js``). Es geht dabei nichts an den Server; der
Vorschau-Renderer ist daran nicht beteiligt.

Der Schalter sitzt an der **Seite** (``pages.pdf_enabled``, Migration 0050),
nicht an der Freigabe: Eine Seite ergibt dasselbe Blatt, auch wenn sie
mehrfach freigegeben ist. Vorgabe aus — die Lehrkraft schaltet ihn im
Eigenschaften-Modal ein. Ordner-Freigaben brauchen nichts: deren Index
verlinkt auf ``/p/…``, es gilt also der Schalter der jeweiligen Seite.

Nicht eingesetzt wird das Skript in SCORM-Paketen (eigene Abspielseite),
bei Video-Seiten und im Vorschau-Renderer (``services/previews.py`` liest die
Dateien direkt von der Platte) — sonst klebte der Knopf im Vorschaubild der
Kachel.
"""
from __future__ import annotations

from ..models.content import Page

# Liegt unter /static/js/ und wird vom Browser nicht gecacht (app/main.py),
# darum ohne Versions-Anhang.
SCRIPT_SRC = "/static/js/htmlshare-print.js"

_TAG = f'<script src="{SCRIPT_SRC}" defer></script>'.encode("ascii")
# Mit Eingaben-Skript sitzt dessen Marke unten rechts; dann rückt der
# PDF-Knopf darüber, statt sie zu verdecken.
_TAG_STACKED = (
    f'<script src="{SCRIPT_SRC}" data-hs-stack="1" defer></script>'
).encode("ascii")


def enabled(page: Page) -> bool:
    """Soll diese Seite den PDF-Knopf zeigen?

    Nur HTML-Seiten: SCORM hat seine eigene Abspielseite, und ein Video
    ergibt kein Blatt.
    """
    return bool(page.pdf_enabled) and (page.kind or "html") == "html"


def script_tag(page: Page, *, stacked: bool = False) -> bytes | None:
    """Das Tag für ``inject_script`` — oder ``None``, wenn der Knopf aus ist.

    ``stacked``: Die Seite bekommt auch das Eingaben-Skript, dessen Marke
    unten rechts steht.
    """
    if not enabled(page):
        return None
    return _TAG_STACKED if stacked else _TAG
