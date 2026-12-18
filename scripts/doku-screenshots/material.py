"""Erfundene Beispielinhalte für die Demo-Instanz (Bildschirmfotos, Videos).

Alles hier ist ausgedacht: keine echten Namen, Klassen oder Schuldaten. Die
Seiten kommen ohne fremde Quellen aus, damit der Datenschutz-Check „ok“ meldet.
"""
from __future__ import annotations

import io
import zipfile

_STYLE = (
    "body{font-family:system-ui,sans-serif;max-width:44rem;margin:2rem auto;padding:0 1rem;"
    "line-height:1.55;color:#1f2933}h1{color:#0b5ed7}label{display:block;margin:.9rem 0 .25rem;"
    "font-weight:600}input[type=text]{width:100%;padding:.5rem;border:1px solid #9aa5b1;"
    "border-radius:.4rem;font-size:1rem}.karte{background:#eef4ff;border-radius:.6rem;"
    "padding:1rem;margin:1rem 0}table{border-collapse:collapse}td,th{border:1px solid #cbd2d9;"
    "padding:.35rem .7rem}a.knopf{display:inline-block;background:#0b5ed7;color:#fff;"
    "padding:.5rem .9rem;border-radius:.4rem;text-decoration:none}"
)


def _page(title: str, body: str) -> bytes:
    return (
        '<!doctype html>\n<html lang="de">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{title}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
        f"<h1>{title}</h1>\n{body}\n</body>\n</html>\n"
    ).encode("utf-8")


_QUIZ = (
    "<p>Trage die Hauptstadt ein. Deine Eingaben bleiben gespeichert.</p>\n"
    "<form>\n"
    '<label for="frankreich">1. Hauptstadt von Frankreich</label>'
    '<input type="text" id="frankreich" name="frankreich">\n'
    '<label for="italien">2. Hauptstadt von Italien</label>'
    '<input type="text" id="italien" name="italien">\n'
    '<label for="spanien">3. Hauptstadt von Spanien</label>'
    '<input type="text" id="spanien" name="spanien">\n'
    "{extra}</form>\n"
)

HAUPTSTAEDTE_V1 = _page("Hauptstädte Europas", _QUIZ.format(extra=""))
HAUPTSTAEDTE_V2 = _page(
    "Hauptstädte Europas",
    '<div class="karte">Tipp: Schau in den Atlas, Seite 24.</div>\n' + _QUIZ.format(extra=""),
)
HAUPTSTAEDTE_V3 = _page(
    "Hauptstädte Europas",
    '<div class="karte">Tipp: Schau in den Atlas, Seite 24.</div>\n'
    + _QUIZ.format(
        extra='<label for="polen">4. Hauptstadt von Polen</label>'
        '<input type="text" id="polen" name="polen">\n'
    ),
)

FLUESSE = _page(
    "Flüsse in Deutschland",
    "<table><tr><th>Fluss</th><th>Länge</th><th>Mündung</th></tr>"
    "<tr><td>Rhein</td><td>1233 km</td><td>Nordsee</td></tr>"
    "<tr><td>Elbe</td><td>1094 km</td><td>Nordsee</td></tr>"
    "<tr><td>Donau</td><td>2857 km</td><td>Schwarzes Meer</td></tr></table>",
)

# Erfundene Lehrkraft-Fassung: löst im Datenschutz-Check das Signal
# „Material für Lehrkräfte“ aus (Titel, Erwartungshorizont).
KLASSENARBEIT_LEHRKRAFT = _page(
    "Klassenarbeit Europa – Lehrkraft",
    '<div class="karte"><h2>Erwartungshorizont</h2>'
    "<table><tr><th>Aufgabe</th><th>Erwartete Antwort</th><th>Punkte</th></tr>"
    "<tr><td>1</td><td>Paris, Rom, Madrid</td><td>6</td></tr>"
    "<tr><td>2</td><td>Rhein, Elbe, Donau</td><td>6</td></tr>"
    "<tr><td>3</td><td>Begründung mit zwei Beispielen</td><td>8</td></tr></table></div>"
    "<h2>Notenschlüssel</h2>"
    "<table><tr><th>Note</th><td>1</td><td>2</td><td>3</td><td>4</td><td>5</td><td>6</td></tr>"
    "<tr><th>ab Punkten</th><td>18</td><td>15</td><td>12</td><td>9</td><td>4</td><td>0</td></tr></table>",
)

KLIMAZONEN = _page(
    "Klimazonen der Erde",
    "<ol><li>Polare Zone</li><li>Gemäßigte Zone</li><li>Subtropen</li><li>Tropen</li></ol>"
    '<div class="karte">Aufgabe: Ordne jeder Zone ein Land zu.</div>',
)

KONTINENTE_UEBERBLICK = _page(
    "Kontinente – Überblick",
    "<p>Es gibt sieben Kontinente: Afrika, Antarktika, Asien, Australien, Europa, "
    "Nordamerika und Südamerika.</p>",
)


def kontinente_quiz(overview_url: str) -> bytes:
    """Seite, die auf die Überblicksseite verlinkt (für „Links reparieren“)."""
    return _page(
        "Kontinente – Quiz",
        "<p>Welcher Kontinent ist der größte?</p>\n"
        f'<p><a class="knopf" href="{overview_url}">Zurück zum Überblick</a></p>',
    )


_SCOS = (
    ("wetter", "Was ist Wetter?", "Wetter beschreibt den Zustand der Luft an einem Ort zu einer bestimmten Zeit."),
    ("klima", "Was ist Klima?", "Klima ist das durchschnittliche Wetter über viele Jahre."),
    ("messen", "Wetter messen", "Mit Thermometer, Regenmesser und Windfahne sammelst du Daten."),
    ("quiz", "Teste dich", "Ist „Heute regnet es“ Wetter oder Klima?"),
)


def scorm_package() -> bytes:
    """Kleines SCORM-1.2-Paket mit vier Lerneinheiten."""
    items = "".join(
        f'<item identifier="i_{key}" identifierref="r_{key}"><title>{title}</title></item>'
        for key, title, _ in _SCOS
    )
    resources = "".join(
        f'<resource identifier="r_{key}" type="webcontent" adlcp:scormtype="sco" href="{key}.html">'
        f'<file href="{key}.html"/></resource>'
        for key, _, _ in _SCOS
    )
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<manifest identifier="wetter-und-klima" version="1.0" '
        'xmlns="http://www.imsproject.org/xsd/imscp_rootv1p1p2" '
        'xmlns:adlcp="http://www.adlnet.org/xsd/adlcp_rootv1p2">'
        "<metadata><schema>ADL SCORM</schema><schemaversion>1.2</schemaversion></metadata>"
        '<organizations default="org"><organization identifier="org">'
        f"<title>Wetter und Klima (Lernpaket)</title>{items}</organization></organizations>"
        f"<resources>{resources}</resources></manifest>\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("imsmanifest.xml", manifest)
        for key, title, text in _SCOS:
            zf.writestr(f"{key}.html", _page(title, f'<div class="karte">{text}</div>'))
    return buf.getvalue()
