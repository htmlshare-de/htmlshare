"""Nutzungsbedingungen — Vorlage, Versionierung, Acceptance-Logik.

Diese Schicht hält sich strikt aus dem Request-Pfad heraus: ``needs_acceptance``
wird ausschließlich von der ``enforce_terms_acceptance``-Dep aufgerufen.
Persistenz läuft über ``services.settings`` (``app_settings``-Tabelle); die
User-Spalten werden direkt am ORM-Objekt gesetzt.

Versionierung: SHA-256 über den UTF-8-Text, davon die ersten 8 Hex-Stellen
mit Prefix ``v-`` (z. B. ``v-a3f1c8d2``). Bei *Trivial*-Änderungen bleibt die
Version stehen — Caller setzt dann nur ``terms_text`` und
``terms_last_updated_at``, nicht ``terms_version``.

Der Default-Text ist eine **Vorlage** — keine Rechtsberatung. Das Admin-UI
zeigt einen entsprechenden Hinweis oberhalb des Editors.

Neue Vorlage, Bestand: Beim ersten Lesen wird die Vorlage in die Datenbank
kopiert. Steht dort noch *wörtlich* eine frühere Vorlage
(``PREVIOUS_DEFAULT_VERSIONS``), ersetzt ``get_current_terms`` sie durch die
aktuelle — mit neuer Version, alle bestätigen einmal neu. Vom Admin
angepasste Texte bleiben unberührt.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import NamedTuple

from sqlalchemy.orm import Session

from ..models import User
from . import settings as settings_repo

log = logging.getLogger(__name__)

DEFAULT_INTERVAL_DAYS = 90


DEFAULT_TERMS_TEXT = """Nutzungsbedingungen für HTMLShare

§ 1 Geltungsbereich
Diese Nutzungsbedingungen regeln die Nutzung der Plattform „HTMLShare"
(nachfolgend „die Plattform") durch registrierte Lehrkräfte und
schulisches Personal (nachfolgend „Nutzerinnen und Nutzer"). Mit der
Bestätigung dieser Bedingungen erklärst du dich mit den nachfolgenden
Regeln einverstanden.

§ 2 Verantwortung für Inhalte
Du allein bist verantwortlich für sämtliche Inhalte — insbesondere Texte,
Bilder, HTML-Dateien, Pages, Skripte und Anhänge — die du über die
Plattform hochlädst, erstellst oder veröffentlichst. Der Betreiber der
Plattform übernimmt keine inhaltliche Verantwortung für die von dir
bereitgestellten Inhalte und ist nicht verpflichtet, diese vor der
Veröffentlichung zu prüfen.

Du bist dafür verantwortlich, dass bei deinen Inhalten alle Rechte
eingehalten werden, insbesondere Urheber-, Nutzungs- und Lizenzrechte,
Persönlichkeitsrechte und der Datenschutz. Das gilt auch für fremdes
Material, das du einbindest, verlinkst, an andere weitergibst oder vom
Server abrufen lässt, zum Beispiel ein YouTube-Video, das du offline
vorhältst. Kläre vorher, ob du es so nutzen darfst: weil es dein eigenes
ist, weil du die Erlaubnis der Rechteinhaber hast oder weil eine freie
Lizenz es erlaubt.

§ 3 Unzulässige Inhalte
Du verpflichtest dich, keine Inhalte zu veröffentlichen, die

  a) gegen geltendes Recht verstoßen, insbesondere gegen das Urheber-,
     Marken-, Datenschutz- oder Persönlichkeitsrecht Dritter;
  b) personenbezogene Daten Dritter ohne deren ausdrückliche Einwilligung
     enthalten (z. B. Fotos, Klarnamen, Anschriften oder Noten von
     Schülerinnen, Schülern oder Kolleginnen und Kollegen);
  c) beleidigend, diskriminierend, volksverhetzend, gewaltverherrlichend,
     pornografisch oder jugendgefährdend sind;
  d) zur Begehung von Straftaten oder Ordnungswidrigkeiten anleiten oder
     auffordern;
  e) Schadsoftware, Phishing-Code, Krypto-Miner, Tracking-Skripte fremder
     Anbieter oder andere böswillige bzw. heimlich agierende Skripte
     enthalten;
  f) ausschließlich kommerziellen Werbezwecken dienen oder Spam darstellen.

§ 4 Fremde Skripte
Seiten, die du veröffentlichst, laufen gemeinsam mit den Seiten aller
anderen Nutzerinnen und Nutzer dieser Plattform unter einer Adresse und
teilen sich im Browser der Schülerinnen und Schüler einen gemeinsamen
Speicher. Ein Skript in deiner Seite kann daher Daten lesen oder
verändern, die andere Seiten auf demselben Gerät abgelegt haben, auch
gespeicherte Eingaben. Binde deshalb nur Skripte aus Quellen ein, denen
du vertraust, prüfe heruntergeladenes oder automatisch (z. B. mit KI)
erstelltes Material vor der Veröffentlichung und beachte die Hinweise
des Datenschutz-Checks.

§ 5 Bildungs- und Schulkontext
Die Plattform dient ausschließlich der schulischen und bildungsbezogenen
Nutzung. Inhalte, die nicht im Zusammenhang mit deiner schulischen
Tätigkeit stehen, sind nicht gestattet.

§ 6 Recht zur Entfernung und Sperrung
Der Betreiber ist berechtigt, einzelne Inhalte ohne Vorankündigung zu
entfernen oder unsichtbar zu schalten, wenn ein begründeter Verdacht auf
einen Verstoß gegen diese Bedingungen oder gegen geltendes Recht besteht.
Bei wiederholten oder schwerwiegenden Verstößen kann dein Konto
deaktiviert oder gelöscht werden.

§ 7 Haftungsfreistellung
Du stellst den Betreiber von sämtlichen Ansprüchen Dritter frei, die
diese aufgrund von dir veröffentlichter Inhalte gegen den Betreiber
geltend machen. Diese Freistellung umfasst auch die zur Rechtsverteidigung
notwendigen Kosten in angemessener Höhe.

§ 8 Datenschutz
Für die Verarbeitung deiner personenbezogenen Daten gilt die separate
Datenschutzerklärung.

§ 9 Änderungen der Bedingungen
Diese Nutzungsbedingungen können vom Betreiber angepasst werden. Bei
inhaltlichen Änderungen wirst du beim nächsten Login um erneute
Zustimmung gebeten. Unabhängig davon wird in regelmäßigen Abständen
(Standard: alle 90 Tage) eine Bestätigung dieser Bedingungen
eingeholt, damit beide Seiten verlässlich wissen, woran sie sind.

§ 10 Schlussbestimmungen
Sollten einzelne Bestimmungen dieser Nutzungsbedingungen unwirksam sein
oder werden, bleibt die Wirksamkeit der übrigen Bestimmungen unberührt.
Es gilt deutsches Recht.
"""

# Versionen (``compute_version``) früherer Vorlagen. Steht eine davon noch
# wörtlich in der Datenbank, ersetzt ``get_current_terms`` sie durch
# ``DEFAULT_TERMS_TEXT``. Bei jeder inhaltlichen Änderung der Vorlage die
# Version des bisherigen Texts hier ergänzen.
PREVIOUS_DEFAULT_VERSIONS = frozenset({
    "v-27209275",  # bis v0.11.0: ohne § 4 „Fremde Skripte“
    "v-3d23eec3",  # bis v0.43.0: § 2 ohne Absatz zur Einhaltung aller Rechte
})


class TermsState(NamedTuple):
    text: str
    version: str
    interval_days: int
    last_updated_at: datetime


def compute_version(text: str) -> str:
    """SHA-256-basierte Kurz-Version (8 Hex-Stellen, prefixed ``v-``)."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"v-{digest[:8]}"


def get_current_terms(db: Session) -> TermsState:
    """Liefere aktuellen Stand der Nutzungsbedingungen.

    Lazy-Seed: ist ``terms_text`` leer — oder steht dort wörtlich eine
    frühere Vorlage (``PREVIOUS_DEFAULT_VERSIONS``) —, wird die aktuelle
    Vorlage gesetzt und sofort auch ``terms_version`` und
    ``terms_last_updated_at``. Der Caller commit'et die Session.
    """
    rows = settings_repo.get_many(
        db,
        ["terms_text", "terms_version", "terms_interval_days", "terms_last_updated_at"],
    )

    def _scalar(v):
        return v.get("v") if isinstance(v, dict) and "v" in v else v

    text = _scalar(rows.get("terms_text")) or ""
    version = _scalar(rows.get("terms_version")) or ""
    interval_raw = _scalar(rows.get("terms_interval_days"))
    last_raw = _scalar(rows.get("terms_last_updated_at"))

    if not text or compute_version(text) in PREVIOUS_DEFAULT_VERSIONS:
        # Leer → Vorlage säen; unveränderte alte Vorlage → aktuelle Vorlage.
        if text:
            log.info("terms: replacing unchanged previous default with current template")
        text = DEFAULT_TERMS_TEXT
        version = compute_version(text)
        now = datetime.now(timezone.utc)
        settings_repo.set_value(db, "terms_text", text)
        settings_repo.set_value(db, "terms_version", version)
        settings_repo.set_value(db, "terms_last_updated_at", now.isoformat())
        last_updated_at = now
    else:
        if not version:
            version = compute_version(text)
            settings_repo.set_value(db, "terms_version", version)
        last_updated_at = _parse_iso(last_raw) or datetime.now(timezone.utc)

    interval_days = DEFAULT_INTERVAL_DAYS if interval_raw is None else int(interval_raw)
    return TermsState(
        text=text,
        version=version,
        interval_days=interval_days,
        last_updated_at=last_updated_at,
    )


def needs_acceptance(user: User, state: TermsState) -> bool:
    """True, wenn der User vor dem Weiterarbeiten zustimmen muss."""
    if user.terms_accepted_version != state.version:
        return True
    if state.interval_days > 0 and user.terms_accepted_at is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=state.interval_days)
        if user.terms_accepted_at < cutoff:
            return True
    return False


def _parse_iso(value) -> datetime | None:
    """Best-effort ISO-Parse; ungültige Werte → None."""
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt
