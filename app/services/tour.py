"""Geführter Rundgang durchs Dashboard — die eine Quelle für alle Schritte.

Aus ``STEPS`` entstehen der Rundgang im Browser (``window.TOUR`` →
``static/js/tour.js`` + driver.js), die Textfassung ``/hilfe`` und die Tests.

Neue Schritte: ``TOUR_VERSION`` hochzählen und den Schritt mit
``since=<neue Version>`` anlegen — „Was ist neu?“ zeigt dann genau diese.
Ziele werden ausschließlich über ``data-tour="<target>"`` im Template
gefunden, nie über CSS-Klassen.

Feature-Schalter: ``requires`` blendet einen Schritt aus, wenn das Feature
abgeschaltet ist. Erwähnt ein Schritt ein Feature nur nebenbei, bleibt er
und bekommt über ``text_without`` eine zweite Textfassung für den Fall,
dass das Feature aus ist.

Standard- und Expertenmodus: ``ui`` nennt den
Anzeige-Punkt (``permissions.UI_ITEMS``), den der Schritt braucht. Ist er
ausgeblendet, fällt der Schritt weg. ``text_without`` nimmt auch
Anzeige-Punkte (``"ui.tags"``) als Schlüssel.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace

TOUR_VERSION = 10


@dataclass(frozen=True)
class TourStep:
    id: str
    target: str | None  # Wert von data-tour; None = zentrierte Sprechblase
    title: str
    text: str  # Klartext, kein HTML
    since: int = 1
    prepare: str | None = None  # Schlüssel der Vorbereitung in tour.js
    requires: str | None = None  # Feature-Schalter, siehe FEATURES
    # Textfassung je abgeschaltetem Feature: (("transfers", "…"),). Klartext.
    text_without: tuple[tuple[str, str], ...] = ()
    frame: bool = False  # Begrüßung/Abschluss, läuft auch bei „Was ist neu“
    ui: str | None = None  # Anzeige-Punkt, siehe permissions.UI_ITEMS


STEPS: tuple[TourStep, ...] = (
    TourStep(
        id="welcome",
        target=None,
        title="Willkommen!",
        text=(
            "Dieser kurze Rundgang zeigt dir in zwei Minuten, wo was ist. "
            "Du kannst ihn jederzeit abbrechen und später wieder starten."
        ),
        frame=True,
    ),
    TourStep(
        id="sidebar",
        target="sidebar",
        title="Ordner & Filter",
        text=(
            "Hier legst du Ordner und Unterordner an. Seiten ziehst du einfach "
            "auf einen Ordner. Darunter filterst du nach Tags und findest den "
            "Papierkorb."
        ),
        text_without=(
            (
                "ui.tags",
                "Hier legst du Ordner und Unterordner an. Seiten ziehst du einfach "
                "auf einen Ordner. Darunter findest du den Papierkorb.",
            ),
        ),
        prepare="openSidebar",
    ),
    TourStep(
        id="upload",
        target="upload",
        title="Hochladen",
        text=(
            "Lade eine HTML-Datei, ein PDF, ein Bild oder ein ZIP mit index.html hoch. "
            "Daraus wird eine eigene Seite."
        ),
    ),
    TourStep(
        id="upload-menu",
        target="upload-menu",
        title="Weitere Wege",
        text=(
            "Über den Pfeil neben „Hochladen“ fügst du HTML-Code direkt ein "
            "(auch mit Strg+V) oder importierst ein Paket bzw. eine ZIP mit "
            "ganzer Ordnerstruktur."
        ),
        text_without=(
            (
                "ui.export_import",
                "Über den Pfeil neben „Hochladen“ fügst du HTML-Code direkt ein "
                "(auch mit Strg+V).",
            ),
        ),
        prepare="openUploadMenu",
    ),
    TourStep(
        id="dropzone",
        target="dropzone",
        title="Ablegen statt suchen",
        text=(
            "Du kannst Dateien auch einfach hierher ziehen. Ziehst du eine "
            "Datei auf eine vorhandene Kachel, wird sie deren neue Version."
        ),
    ),
    TourStep(
        id="tile",
        target="tile",
        title="Deine Seiten",
        text=(
            "Jede Seite erscheint als Kachel. Das Häkchen wählt sie für "
            "Mehrfach-Aktionen aus."
        ),
        prepare="showDemoTile",
    ),
    TourStep(
        id="tile-menu",
        target="tile-menu",
        title="Das ⋮-Menü",
        text=(
            "Hier öffnest du die Seite, kopierst den Link, zeigst einen QR-Code, "
            "bettest sie ein, lädst eine neue Version hoch oder holst eine "
            "ältere zurück."
        ),
        prepare="openDemoMenu",
    ),
    TourStep(
        id="shares",
        target="tile-props",
        title="Freigaben",
        text=(
            "Unter „Eigenschaften“ → „Freigaben“ legst du fest, wer die Seite "
            "sehen darf: öffentlich, mit Passwort oder nur du, auf Wunsch mit "
            "Ablaufdatum. Eine Seite kann mehrere Links haben, etwa einen pro "
            "Klasse."
        ),
        prepare="openDemoMenu",
        ui="ui.shares",
    ),
    TourStep(
        id="bulk",
        target="bulk-bar",
        title="Mehrere auf einmal",
        text=(
            "Sobald du Kacheln angehakt hast, erscheint diese Leiste: "
            "verschieben, Tags vergeben, als Paket exportieren, an "
            "Kolleg:innen senden oder löschen."
        ),
        text_without=(
            (
                "ui.tags",
                "Sobald du Kacheln angehakt hast, erscheint diese Leiste mit "
                "Aktionen für alle ausgewählten Seiten, zum Beispiel verschieben "
                "oder löschen.",
            ),
            (
                "ui.export_import",
                "Sobald du Kacheln angehakt hast, erscheint diese Leiste mit "
                "Aktionen für alle ausgewählten Seiten, zum Beispiel verschieben "
                "oder löschen.",
            ),
            (
                "ui.transfers_send",
                "Sobald du Kacheln angehakt hast, erscheint diese Leiste: "
                "verschieben, Tags vergeben, als Paket exportieren oder löschen.",
            ),
            (
                "transfers",
                "Sobald du Kacheln angehakt hast, erscheint diese Leiste: "
                "verschieben, Tags vergeben, als Paket exportieren oder löschen.",
            ),
        ),
        prepare="showDemoBulk",
    ),
    TourStep(
        id="postkorb",
        target="postkorb",
        title="Postkorb",
        text=(
            "Was dir Kolleg:innen schicken, landet im Postkorb. Mit „Annehmen“ "
            "legst du eine Kopie in einem Ordner deiner Wahl ab."
        ),
        prepare="openNav",
        requires="transfers",
        ui="ui.transfers_send",
    ),
    TourStep(
        id="postkorb-drop",
        target="postkorb",
        title="Senden per Ziehen",
        text=(
            "Zieh eine Kachel oder einen Ordner einfach auf den Postkorb, um sie "
            "an Kolleg:innen zu senden. Danach wählst du die Empfänger:innen aus "
            "der Liste. Vertan? Solange niemand angenommen hat, holst du die "
            "Sendung mit „Rückgängig“ oder unter Postkorb → Gesendet zurück."
        ),
        since=2,
        prepare="showPostkorbDrop",
        requires="transfers",
        ui="ui.transfers_send",
    ),
    TourStep(
        id="previews",
        target="previews-toggle",
        title="Vorschaubilder",
        text=(
            "Jede Kachel zeigt jetzt automatisch ein Bild der Seite. Mit diesem "
            "Knopf blendest du die Bilder aus, wenn du lieber die kompakte "
            "Ansicht magst. Ein eigenes Titelbild setzt du weiterhin unter "
            "„Eigenschaften“."
        ),
        since=3,
        prepare="showDemoTile",
        requires="previews",
        ui="ui.previews",
    ),
    TourStep(
        id="privacy-check",
        target=None,
        title="Datenschutz-Check",
        text=(
            "Nach jedem Hochladen prüft HTMLShare, welche fremden Server die "
            "Seite beim Öffnen anfragt (z. B. Google Fonts, CDNs, Tracker). "
            "Jede dieser Anfragen verrät die IP-Adresse der Schüler:innen. Gibt "
            "es etwas zu sehen, erscheint ein Hinweis mit „Details“. Bindet eine "
            "Seite einen Tracker ein, trägt ihre Kachel ein Schild-Symbol, und "
            "unter „Versionen“ zeigt die Spalte „Check“ das Ergebnis je Version. "
            "Hochladen wird dadurch nie verhindert."
        ),
        since=4,
        requires="privacy_check",
    ),
    TourStep(
        id="expiry-reminders",
        target=None,
        title="Erinnerung vor dem Ablauf",
        text=(
            "Läuft ein öffentlicher Link bald ab, bekommst du rechtzeitig eine "
            "E-Mail mit allen betroffenen Freigaben. Unter „Freigaben“ verlängerst "
            "du einen Link dann mit „+1 Jahr“. Die Mail kannst du im Profil unter "
            "„Benachrichtigungen“ abschalten."
        ),
        since=4,
        requires="reminders",
    ),
    TourStep(
        id="mcp",
        target=None,
        title="KI-Assistenten verbinden",
        text=(
            "Claude, ChatGPT oder Claude Code können deine Seiten auf deinen "
            "Wunsch auflisten, veröffentlichen und ändern. Jede Änderung wird "
            "eine neue Version, die du zurückholen kannst. Verbinden kannst du "
            "sie oben im Menü unter „KI & Verbindungen“, in drei Schritten; "
            "dort siehst und trennst du auch deine verbundenen Apps."
        ),
        since=4,
        requires="mcp",
        ui="ui.mcp",
    ),
    TourStep(
        id="scorm",
        target="scorm",
        title="SCORM-Pakete",
        text=(
            "Lernmodule aus Storyline, iSpring, Captivate oder Lumi lädst du als "
            "SCORM-Paket (ZIP) hier hoch — oder ziehst die ZIP einfach in die "
            "Ablage. Die Seite zeigt dann ein Inhaltsverzeichnis mit allen "
            "Lerneinheiten. Schaltest du an der Freigabe „Eingaben speichern“ ein, "
            "machen Schüler:innen mit ihrem Code weiter; bei „Einsammeln“ siehst "
            "du unter „Ergebnisse“ Fortschritt, Punkte und Antworten."
        ),
        since=5,
        requires="scorm",
        ui="ui.scorm_upload",
    ),
    TourStep(
        id="ui-mode",
        target="account",
        title="Standard- und Expertenmodus",
        text=(
            "Im Konto-Menü oben rechts schaltest du den Expertenmodus ein oder "
            "aus. Er zeigt zusätzliche Funktionen, soweit sie für dein Konto "
            "freigeschaltet sind. Der Standardmodus blendet sie aus, damit der "
            "Einstieg leichter fällt. Deine Wahl bleibt gespeichert, auch auf "
            "anderen Geräten."
        ),
        since=6,
        prepare="openNav",
    ),
    TourStep(
        id="links",
        target="links",
        title="Linksammlung",
        text=(
            "Hier merkst du dir Adressen beliebiger Webseiten, mit eigenen "
            "Ordnern, Notiz und Vorschaubild. Kopier eine Adresse und drück in "
            "der Linksammlung Strg + V, schon ist sie abgelegt. Die Sammlung "
            "gehört nur dir und zählt nicht zu deinen Seiten."
        ),
        since=7,
        requires="links",
        ui="ui.links",
    ),
    TourStep(
        id="video",
        target="dropzone",
        title="Videos einbauen",
        text=(
            "Kurze Videos legst du als .mp4 hier ab. An der Kachel kopierst du "
            "mit ⋮ → „Einbettcode kopieren“ eine Zeile, die du in deine Seite "
            "einfügst. Das Video liegt auf diesem Server und nicht bei YouTube. "
            "Sendest du eine Seite mit Video an Kolleg:innen, reist es auf "
            "Wunsch mit."
        ),
        since=7,
        requires="video",
        ui="ui.video_upload",
    ),
    TourStep(
        id="video-convert",
        target="dropzone",
        title="Videos vom iPad umwandeln",
        text=(
            "Ein Video vom iPad oder iPhone (.mov) legst du einfach hier ab. "
            "Danach wählst du die Größe, und der Server wandelt es um. Oben "
            "zeigt ein Streifen den Fortschritt; du kannst in der Zeit "
            "weiterarbeiten oder dich abmelden. Das Original wird danach "
            "gelöscht."
        ),
        since=8,
        requires="video_convert",
        ui="ui.video_convert",
    ),
    TourStep(
        id="youtube",
        target="youtube",
        title="YouTube-Videos teilen",
        text=(
            "Mit diesem Knopf machst du aus einer YouTube-Adresse eine eigene "
            "Seite, auf Wunsch nur mit einem Ausschnitt. Deine Schüler:innen "
            "sehen zuerst Titel und Startbild von diesem Server. YouTube lädt "
            "erst, wenn sie auf „Abspielen“ klicken. Darfst du das Video "
            "nutzen, kann der Server es auch offline vorhalten: dann kommt es "
            "ganz ohne YouTube. Eine kopierte Adresse fügst du auch einfach "
            "mit Strg + V ein."
        ),
        text_without=(
            ("youtube_offline", (
                "Mit diesem Knopf machst du aus einer YouTube-Adresse eine eigene "
                "Seite, auf Wunsch nur mit einem Ausschnitt. Deine Schüler:innen "
                "sehen zuerst Titel und Startbild von diesem Server. YouTube lädt "
                "erst, wenn sie auf „Abspielen“ klicken. Eine kopierte Adresse "
                "fügst du auch einfach mit Strg + V ein."
            )),
        ),
        since=9,
        requires="youtube",
        ui="ui.youtube",
    ),
    TourStep(
        id="knowledge",
        target="knowledge",
        title="Vorlagen und Mein Wissen",
        text=(
            "Hier liegen deine Vorlagen: Grundgerüste für neue Seiten, ohne "
            "Freigabe. An jeder Seite machst du mit ⋮ → „Als Vorlage verwenden“ "
            "eine Kopie zur Vorlage. Unter deinem Namen oben → „Mein Wissen“ "
            "stehen dazu deine Hausregeln und Themen. Eine verbundene KI liest "
            "das alles und baut deine Seiten so, wie du sie haben willst."
        ),
        since=10,
        requires="knowledge",
        ui="ui.knowledge",
    ),
    TourStep(
        id="help",
        target="help",
        title="Hilfe",
        text=(
            "Hier findest du die Hilfe zur Seite, auf der du gerade bist, alle "
            "Hilfethemen mit Videos, den Rundgang zum erneuten Starten und nach "
            "Updates, was neu ist."
        ),
        prepare="openNav",
    ),
    TourStep(
        id="done",
        target=None,
        title="Fertig!",
        text=(
            "Das war’s. Du findest den Rundgang jederzeit unter dem Fragezeichen "
            "oben → „Rundgang starten“."
        ),
        frame=True,
    ),
)


FEATURES = (
    "transfers", "previews", "privacy_check", "reminders", "mcp", "scorm", "links", "video",
    "video_convert", "youtube", "youtube_offline", "knowledge",
)


def steps_for(
    *,
    transfers_enabled: bool,
    previews_enabled: bool,
    privacy_check_enabled: bool = False,
    reminders_enabled: bool = False,
    mcp_enabled: bool = False,
    scorm_enabled: bool = False,
    links_enabled: bool = False,
    video_enabled: bool = False,
    video_convert_enabled: bool = False,
    youtube_enabled: bool = False,
    youtube_offline_enabled: bool = False,
    knowledge_enabled: bool = False,
    ui_visible: set[str] | frozenset[str] | None = None,
) -> list[TourStep]:
    """Schritte, deren Feature-Schalter aktiv ist — mit passender Textfassung.

    Die Schalter ermittelt ``features_from_db`` (Dashboard und ``/hilfe``);
    nicht übergebene gelten als aus. ``ui_visible`` sind die sichtbaren
    Anzeige-Punkte (``permissions.visible_items``); ``None`` = keine
    Einschränkung durch den Modus.
    """
    features = {
        "transfers": transfers_enabled,
        "previews": previews_enabled,
        "privacy_check": privacy_check_enabled,
        "reminders": reminders_enabled,
        "mcp": mcp_enabled,
        "scorm": scorm_enabled,
        "links": links_enabled,
        "video": video_enabled,
        "video_convert": video_convert_enabled,
        "youtube": youtube_enabled,
        "youtube_offline": youtube_offline_enabled,
        "knowledge": knowledge_enabled,
    }
    def on(key: str) -> bool:
        if key.startswith("ui."):
            return ui_visible is None or key in ui_visible
        return features.get(key, False)

    out: list[TourStep] = []
    for step in STEPS:
        if step.requires is not None and not features.get(step.requires, False):
            continue
        if step.ui is not None and not on(step.ui):
            continue
        for feature, text in step.text_without:
            if not on(feature):
                step = replace(step, text=text)
                break
        out.append(step)
    return out


def features_from_db(db, user=None) -> dict[str, bool]:
    """Die Schalter der Schritte seit Version 4, so wie sie wirklich wirken.

    - Datenschutz-Check: ``privacy_check_enabled``
    - Erinnerungen: ``expiry_reminders_enabled`` *und* SMTP eingerichtet
      (ohne Mailversand verschickt der Job nichts)
    - MCP: ``api_tokens_enabled`` *und* ``mcp_enabled``
    - SCORM: ``scorm_enabled``
    - Linksammlung: ``links_enabled``
    - Videos: ``video_enabled``
    - Video-Umwandlung: mit ``user`` ``video_jobs.allowed`` (Dienst
      eingerichtet, Schalter der Gruppe, Rechte des Kontos), sonst nur der
      Schalter und der Dienst
    - YouTube-Seiten: mit ``user`` ``youtube.allowed``, sonst ``youtube_enabled``
    - Offline-Kopie: mit ``user`` ``youtube.offline_permitted``, sonst der Schalter
    - Mein Wissen: mit ``user`` ``knowledge.is_on`` (auch der Schalter am Konto),
      sonst der Schalter der Instanz
    """
    from . import knowledge, links, mail, mcp_tools, privacy_check, reminders, scorm, video, video_jobs, youtube

    if user is not None:
        convert = video_jobs.allowed(db, user)
        yt = youtube.allowed(db, user)
        yt_offline = yt and youtube.offline_permitted(db, user)
        kn = knowledge.is_on(db, user)
    else:
        convert = video_jobs.configured() and video_jobs.is_enabled(db)
        yt = youtube.is_enabled(db)
        yt_offline = yt and youtube.offline_enabled(db)
        kn = knowledge.setting_on(db)

    return {
        "privacy_check_enabled": privacy_check.is_enabled(db),
        "reminders_enabled": reminders.is_enabled(db)
        and mail.is_configured(mail.load_settings(db)),
        "mcp_enabled": mcp_tools.is_enabled(db),
        "scorm_enabled": scorm.is_enabled(db),
        "links_enabled": links.is_enabled(db),
        "video_enabled": video.is_enabled(db),
        "video_convert_enabled": convert,
        "youtube_enabled": yt,
        "youtube_offline_enabled": yt_offline,
        "knowledge_enabled": kn,
    }


def autostart_mode(seen: int | None, *, terms_pending: bool) -> str | None:
    """``"full"`` beim ersten Mal, ``"new"`` nach einem Update, sonst ``None``.

    Solange das Nutzungsbedingungen-Modal offen ist, startet nichts — nach
    der Zustimmung lädt die Seite neu, dann greift der Auto-Start.
    """
    if terms_pending:
        return None
    if seen is None:
        return "full"
    if seen < TOUR_VERSION:
        return "new"
    return None


def client_config(
    seen: int | None,
    *,
    transfers_enabled: bool,
    previews_enabled: bool,
    terms_pending: bool,
    privacy_check_enabled: bool = False,
    reminders_enabled: bool = False,
    mcp_enabled: bool = False,
    scorm_enabled: bool = False,
    links_enabled: bool = False,
    video_enabled: bool = False,
    video_convert_enabled: bool = False,
    youtube_enabled: bool = False,
    youtube_offline_enabled: bool = False,
    knowledge_enabled: bool = False,
    ui_visible: set[str] | frozenset[str] | None = None,
) -> dict:
    """Payload für ``window.TOUR`` im Dashboard."""
    steps = steps_for(
        transfers_enabled=transfers_enabled,
        previews_enabled=previews_enabled,
        privacy_check_enabled=privacy_check_enabled,
        reminders_enabled=reminders_enabled,
        mcp_enabled=mcp_enabled,
        scorm_enabled=scorm_enabled,
        links_enabled=links_enabled,
        video_enabled=video_enabled,
        video_convert_enabled=video_convert_enabled,
        youtube_enabled=youtube_enabled,
        youtube_offline_enabled=youtube_offline_enabled,
        knowledge_enabled=knowledge_enabled,
        ui_visible=ui_visible,
    )
    payload = []
    for s in steps:
        item = asdict(s)
        item.pop("text_without")  # Der Browser bekommt nur die gültige Fassung.
        payload.append(item)
    return {
        "seen": seen,
        "current": TOUR_VERSION,
        "autostart": autostart_mode(seen, terms_pending=terms_pending),
        "steps": payload,
    }
