"""Wissensspeicher „Mein Wissen“ (ADR 0015).

Jede Lehrkraft legt hier Wissen über den Bau ihrer Seiten ab, damit jede per
MCP verbundene KI es lesen und ergänzen kann, nicht nur der Anbieter, bei
dem es entstanden ist. Drei Arten von Einträgen:

- ``rule``: Hausregel, gilt für jede Seite. Von einer KI geschrieben, ist sie
  immer erst ein Vorschlag, den die Lehrkraft im Browser bestätigt.
- ``topic``: Wissen zu einer Seitenart (Quiz, Vokabelabfrage …), wird nur
  beim passenden Thema geladen.
- ``template``: Vorlage; der Inhalt ist eine Seite mit ``is_template``.

Derselbe Schlüssel bündelt Wissen und Vorlage zu einem Thema.

Wirksam ist der Speicher nur, wenn Instanz bzw. Gruppe (``knowledge_enabled``,
über ``group_settings`` schon gruppenbezogen gelesen), Recht
``feature.knowledge`` und der Schalter des Kontos an sind. REST, MCP und Web
benutzen nur diese Schicht; sie committet nicht.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..exceptions import AppError, NotFound, ValidationError
from ..models import ApiToken, KnowledgeEntry, KnowledgeVersion, Page, User
from ..models.oauth import OAuthClient
from . import permissions as permissions_service
from . import settings as settings_repo

KINDS = ("rule", "topic", "template")
FEATURE = "feature.knowledge"
DISABLED = "KNOWLEDGE_DISABLED"

KEY_MAX = 60
KEY_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TITLE_MAX = 120
USE_WHEN_MAX = 300
# Obergrenze einer Liste in einem Aufruf (Inhaltsverzeichnis seitenweise).
MAX_LIST = 200

# Grenzen der Einstellungen: (kleinster, größter, Vorgabe).
LIMITS: dict[str, tuple[int, int, int]] = {
    "knowledge_max_entries": (10, 5000, 500),
    "knowledge_max_kb": (1, 256, 32),
    "knowledge_max_versions": (5, 200, 20),
}


def _limit(db: Session, key: str) -> int:
    low, high, default = LIMITS[key]
    try:
        value = int(settings_repo.get_scalar(db, key, default))
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def setting_on(db: Session) -> bool:
    """Schalter ``knowledge_enabled`` (Instanz, je Gruppe abweichend; Vorgabe aus)."""
    return bool(settings_repo.get_scalar(db, "knowledge_enabled", False))


def max_entries(db: Session) -> int:
    return _limit(db, "knowledge_max_entries")


def max_body_bytes(db: Session) -> int:
    return _limit(db, "knowledge_max_kb") * 1024


def max_versions(db: Session) -> int:
    return _limit(db, "knowledge_max_versions")


def check_setting(field: str, value: object) -> int:
    """Prüft eine Grenze aus den Admin-Einstellungen."""
    low, high, _ = LIMITS[field]
    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        number = low - 1
    if not (low <= number <= high):
        raise ValidationError(f"Der Wert muss zwischen {low} und {high} liegen.", field=field)
    return number


# ---------------------------------------------------------------------------
# Wann der Speicher wirkt
# ---------------------------------------------------------------------------

def is_on(db: Session, user: User) -> bool:
    """Instanz bzw. Gruppe, Recht und Schalter des Kontos."""
    return permissions_service.feature_on(db, user, FEATURE) and bool(user.knowledge_enabled)


def ensure_on(db: Session, user: User) -> None:
    """403 ``KNOWLEDGE_DISABLED`` mit dem Grund, warum der Speicher nicht wirkt."""
    if not setting_on(db):
        raise AppError(403, DISABLED, "Mein Wissen ist auf dieser Instanz ausgeschaltet.")
    if not permissions_service.has(db, user, FEATURE):
        raise AppError(403, "PERMISSION_DENIED", "Mein Wissen ist für dein Konto nicht freigegeben.")
    if not user.knowledge_enabled:
        raise AppError(
            403, DISABLED, "Du hast Mein Wissen im Profil ausgeschaltet. Dort lässt es sich wieder einschalten."
        )


# ---------------------------------------------------------------------------
# Herkunft
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Origin:
    source: str  # browser | mcp | api | import | backup
    token_id: int | None = None
    label: str = ""


BROWSER = Origin("browser", None, "Browser")


def origin_for(db: Session, auth_method: str, token_id: int | None, *, source: str = "api") -> Origin:
    """Herkunft einer Änderung: Browser oder Token (Name des OAuth-Clients bzw. Tokens)."""
    if auth_method == "session" or token_id is None:
        return BROWSER
    token = db.get(ApiToken, token_id)
    label = ""
    if token is not None:
        label = token.name or ""
        if token.oauth_client_id is not None:
            client = db.get(OAuthClient, token.oauth_client_id)
            if client is not None and client.client_name:
                label = client.client_name
    return Origin(source, token_id, (label or "Token")[:120])


# ---------------------------------------------------------------------------
# Prüfregel (W2, K3): wann eine Fassung erst ein Vorschlag ist
# ---------------------------------------------------------------------------

# Absolute Adresse: mit Schema oder protokollrelativ (``//host.tld``).
_ADDRESS = re.compile(
    r"(?:\bhttps?:)?//(?=[a-z0-9])[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}", re.IGNORECASE
)
_TEXT_SCRIPT = re.compile(r"<\s*(?:script|iframe|object|embed)\b|\son[a-z]+\s*=", re.IGNORECASE)
# In Vorlagen nur Adressen, die der Browser von selbst lädt oder anspringt.
_TEMPLATE_ADDRESS = re.compile(
    r"\b(?:src|href|action|formaction|poster|data|srcset|xlink:href)\s*=\s*[\"']?\s*(?:https?:)?//"
    r"|url\(\s*[\"']?\s*(?:https?:)?//"
    r"|@import\s+(?:url\()?\s*[\"']?\s*(?:https?:)?//",
    re.IGNORECASE,
)
_TEMPLATE_NETWORK = re.compile(
    r"\bfetch\s*\(|\bXMLHttpRequest\b|\bsendBeacon\b|\bWebSocket\b|\bEventSource\b|\bimport\s*\(",
)


def classify(kind: str, text: str, source: str) -> str | None:
    """Grund für einen Vorschlag (``rule``, ``external``, ``script``, ``network``) oder ``None``.

    Eigene Eingaben im Browser gelten immer. Hausregeln einer KI sind immer ein
    Vorschlag. Sonst machen Adressen nach außen und Skripte (bei Vorlagen:
    Netzaufrufe) aus einer Fassung einen Vorschlag. Das ist eine Hürde, keine
    Garantie: Verschleierte Adressen erkennt kein Muster.
    """
    if source in ("browser", "backup"):
        return None
    if kind == "template":
        if _TEMPLATE_ADDRESS.search(text):
            return "external"
        if _TEMPLATE_NETWORK.search(text):
            return "network"
        return None
    if kind == "rule" and source in ("mcp", "api"):
        return "rule"
    if _ADDRESS.search(text):
        return "external"
    if _TEXT_SCRIPT.search(text):
        return "script"
    return None


FLAG_TEXT = {
    "rule": "Neue oder geänderte Hausregel einer KI",
    "external": "Enthält eine Adresse nach außen",
    "script": "Enthält ein Skript oder eingebettete Inhalte",
    "network": "Die Vorlage ruft Daten aus dem Netz ab",
}


# ---------------------------------------------------------------------------
# Prüfen der Eingaben
# ---------------------------------------------------------------------------

def _invalid(message: str, field: str) -> ValidationError:
    return ValidationError(message, field=field)


def clean_key(value: object) -> str:
    key = value.strip().lower() if isinstance(value, str) else ""
    if not key or len(key) > KEY_MAX or not KEY_RE.match(key):
        raise _invalid(
            "Der Schlüssel besteht aus Kleinbuchstaben, Ziffern und Bindestrichen, z. B. quiz "
            f"oder vokabel-abfrage (höchstens {KEY_MAX} Zeichen).",
            "key",
        )
    return key


def clean_kind(value: object, *, allow_template: bool = False) -> str:
    if value not in KINDS:
        raise _invalid("Die Art ist rule (Hausregel), topic (Thema) oder template (Vorlage).", "kind")
    if value == "template" and not allow_template:
        raise _invalid("Vorlagen werden über die Vorlagenseite angelegt.", "kind")
    return str(value)


def clean_title(value: object) -> str:
    title = value.strip() if isinstance(value, str) else ""
    if not title or len(title) > TITLE_MAX:
        raise _invalid(f"Der Titel fehlt oder ist länger als {TITLE_MAX} Zeichen.", "title")
    return title


def clean_use_when(value: object) -> str:
    if value is None:
        return ""
    text_ = value.strip() if isinstance(value, str) else None
    if text_ is None or len(text_) > USE_WHEN_MAX:
        raise _invalid(f"„Wann passt es“ darf höchstens {USE_WHEN_MAX} Zeichen haben.", "use_when")
    return text_


def clean_body(db: Session, value: object) -> str:
    body = value.strip() if isinstance(value, str) else ""
    if not body:
        raise _invalid("Der Text fehlt.", "body")
    if "\x00" in body:
        raise _invalid("Der Text enthält ungültige Zeichen.", "body")
    limit = max_body_bytes(db)
    if len(body.encode("utf-8")) > limit:
        raise AppError(
            422, "TEXT_TOO_LARGE", f"Der Text ist größer als {limit // 1024} KB.", "body"
        )
    return body


# ---------------------------------------------------------------------------
# Lesen
# ---------------------------------------------------------------------------

def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_entry(db: Session, user_id: int, entry_id: object, *, lock: bool = False) -> KnowledgeEntry:
    """Eigener Eintrag oder 404 — fremde IDs sehen aus wie nicht vorhandene."""
    if not isinstance(entry_id, int) or isinstance(entry_id, bool):
        raise NotFound("knowledge", "Diesen Eintrag gibt es nicht.")
    q = select(KnowledgeEntry).where(
        KnowledgeEntry.id == entry_id, KnowledgeEntry.user_id == user_id
    )
    if lock:
        q = q.with_for_update()
    entry = db.execute(q).scalar_one_or_none()
    if entry is None or _template_hidden(db, entry):
        raise NotFound("knowledge", "Diesen Eintrag gibt es nicht.")
    return entry


def _template_hidden(db: Session, entry: KnowledgeEntry) -> bool:
    """Vorlage, deren Seite im Papierkorb liegt."""
    if entry.page_id is None:
        return False
    page = db.get(Page, entry.page_id)
    return page is None or page.deleted_at is not None


def version_row(db: Session, entry: KnowledgeEntry, version: int | None) -> KnowledgeVersion | None:
    if version is None:
        return None
    return db.execute(
        select(KnowledgeVersion).where(
            KnowledgeVersion.entry_id == entry.id, KnowledgeVersion.version == version
        )
    ).scalar_one_or_none()


def latest_version(db: Session, entry: KnowledgeEntry) -> int:
    return int(
        db.execute(
            select(func.max(KnowledgeVersion.version)).where(KnowledgeVersion.entry_id == entry.id)
        ).scalar_one()
        or 0
    )


def versions(db: Session, entry: KnowledgeEntry) -> list[KnowledgeVersion]:
    return list(
        db.execute(
            select(KnowledgeVersion)
            .where(KnowledgeVersion.entry_id == entry.id)
            .order_by(KnowledgeVersion.version.desc())
        ).scalars()
    )


def _live_entries(user_id: int):
    """Einträge eines Kontos ohne Vorlagen im Papierkorb."""
    return (
        select(KnowledgeEntry)
        .outerjoin(Page, Page.id == KnowledgeEntry.page_id)
        .where(
            KnowledgeEntry.user_id == user_id,
            or_(KnowledgeEntry.page_id.is_(None), Page.deleted_at.is_(None)),
        )
    )


def count_entries(db: Session, user_id: int) -> int:
    sub = _live_entries(user_id).subquery()
    return int(db.execute(select(func.count()).select_from(sub)).scalar_one())


def pending_count(db: Session, user_id: int) -> int:
    sub = _live_entries(user_id).where(KnowledgeEntry.pending_version.is_not(None)).subquery()
    return int(db.execute(select(func.count()).select_from(sub)).scalar_one())


@dataclass
class Item:
    """Eintrag mit gültiger und vorgeschlagener Fassung."""

    entry: KnowledgeEntry
    active: KnowledgeVersion | None
    pending: KnowledgeVersion | None


def item(db: Session, entry: KnowledgeEntry) -> Item:
    return Item(entry, version_row(db, entry, entry.active_version),
                version_row(db, entry, entry.pending_version))


def list_items(
    db: Session,
    user_id: int,
    *,
    kind: str | None = None,
    only_active: bool = True,
    offset: int = 0,
    limit: int = 100,
) -> tuple[list[Item], int]:
    """Einträge (sortiert nach Art und Schlüssel) und die Gesamtzahl."""
    q = _live_entries(user_id)
    if kind is not None:
        q = q.where(KnowledgeEntry.kind == kind)
    if only_active:
        q = q.where(KnowledgeEntry.active_version.is_not(None))
    total = int(db.execute(select(func.count()).select_from(q.subquery())).scalar_one())
    order = case({"rule": 0, "topic": 1, "template": 2}, value=KnowledgeEntry.kind)
    rows = db.execute(
        q.order_by(order, KnowledgeEntry.key, KnowledgeEntry.id).offset(offset).limit(limit)
    ).scalars().all()
    return [item(db, e) for e in rows], total


def rules(db: Session, user_id: int) -> list[Item]:
    """Alle gültigen Hausregeln."""
    items, _ = list_items(db, user_id, kind="rule", limit=MAX_LIST)
    return items


def by_key(db: Session, user_id: int, key: str) -> list[Item]:
    """Gültige Einträge zu einem Schlüssel: Thema, Vorlage, Hausregel."""
    q = _live_entries(user_id).where(
        KnowledgeEntry.key == key, KnowledgeEntry.active_version.is_not(None)
    )
    order = case({"rule": 0, "topic": 1, "template": 2}, value=KnowledgeEntry.kind)
    return [item(db, e) for e in db.execute(q.order_by(order)).scalars()]


# ---------------------------------------------------------------------------
# Schreiben
# ---------------------------------------------------------------------------

@dataclass
class Written:
    entry: KnowledgeEntry
    version: KnowledgeVersion
    status: str  # active | proposed

    @property
    def flag(self) -> str | None:
        return self.version.flag


def _add_version(
    db: Session,
    entry: KnowledgeEntry,
    number: int,
    *,
    title: str,
    use_when: str,
    body: str | None,
    origin: Origin,
    flag: str | None,
    page_version: int | None = None,
    size_bytes: int | None = None,
) -> KnowledgeVersion:
    row = KnowledgeVersion(
        entry_id=entry.id,
        version=number,
        title=title,
        use_when=use_when,
        body=body,
        page_version=page_version,
        size_bytes=size_bytes if size_bytes is not None else len((body or "").encode("utf-8")),
        source=origin.source,
        token_id=origin.token_id,
        origin_label=origin.label,
        flag=flag,
    )
    db.add(row)
    db.flush()
    return row


def _drop_page_version(db: Session, entry: KnowledgeEntry, page_version: int | None,
                       *, keep: int | None = None) -> None:
    """Seitenversion eines verworfenen Vorlagen-Vorschlags löschen, wenn sie
    weder aktiv ist noch von einer anderen Fassung genutzt wird."""
    from . import storage

    if entry.kind != "template" or page_version is None or page_version == keep:
        return
    page = template_page(db, entry)
    if page_version == page.active_version:
        return
    db.flush()  # autoflush ist aus: Entscheidungen erst schreiben, dann zählen
    used = db.execute(
        select(func.count(KnowledgeVersion.id)).where(
            KnowledgeVersion.entry_id == entry.id,
            KnowledgeVersion.page_version == page_version,
            or_(KnowledgeVersion.decision.is_(None), KnowledgeVersion.decision == "accepted"),
            KnowledgeVersion.version != entry.pending_version,
        )
    ).scalar_one()
    if not used:
        storage.drop_version(db, page, page_version)


def _supersede_pending(db: Session, entry: KnowledgeEntry, *, keep: int | None = None) -> None:
    """Ein offener Vorschlag fällt weg, sobald eine neuere Fassung kommt (K1)."""
    old = version_row(db, entry, entry.pending_version)
    if old is not None and old.decision is None:
        old.decision = "rejected"
        old.decided_at = _now()
        _drop_page_version(db, entry, old.page_version, keep=keep)
    entry.pending_version = None


def _activate_page(db: Session, entry: KnowledgeEntry, row: KnowledgeVersion) -> None:
    """Vorlage: Seite auf die Seitenversion der gültigen Fassung stellen."""
    from . import storage

    if entry.kind != "template" or row.page_version is None:
        return
    page = template_page(db, entry)
    page.title = row.title
    if page.active_version != row.page_version:
        storage.activate_version(db, page, row.page_version)


def _place(db: Session, entry: KnowledgeEntry, row: KnowledgeVersion) -> str:
    _supersede_pending(db, entry, keep=row.page_version)
    if row.flag is not None:
        entry.pending_version = row.version
        status = "proposed"
    else:
        entry.active_version = row.version
        _activate_page(db, entry, row)
        status = "active"
    entry.updated_at = _now()
    db.flush()
    _prune(db, entry)
    return status


def _prune(db: Session, entry: KnowledgeEntry) -> None:
    """Höchstens ``knowledge_max_versions`` Fassungen; nie die gültige, nie den Vorschlag."""
    keep = max_versions(db)
    rows = versions(db, entry)
    protected = {entry.active_version, entry.pending_version}
    extra = len(rows) - keep
    for row in reversed(rows):  # älteste zuerst
        if extra <= 0:
            break
        if row.version in protected:
            continue
        db.delete(row)
        extra -= 1
    db.flush()


def _ensure_room(db: Session, user_id: int) -> None:
    limit = max_entries(db)
    if count_entries(db, user_id) >= limit:
        raise AppError(
            409,
            "KNOWLEDGE_LIMIT",
            f"Mein Wissen ist voll ({limit} Einträge). Bitte alte Einträge löschen.",
        )


def create(
    db: Session,
    user: User,
    *,
    kind: object,
    key: object,
    title: object,
    use_when: object = None,
    body: object = None,
    origin: Origin,
) -> Written:
    """Neuer Eintrag (Hausregel oder Thema). Vorlagen: ``templates.create``."""
    kind_ = clean_kind(kind)
    key_ = clean_key(key)
    title_ = clean_title(title)
    when = clean_use_when(use_when)
    text_ = clean_body(db, body)
    exists = db.execute(
        select(KnowledgeEntry.id).where(
            KnowledgeEntry.user_id == user.id,
            KnowledgeEntry.kind == kind_,
            KnowledgeEntry.key == key_,
        )
    ).first()
    if exists is not None:
        raise AppError(
            409,
            "KEY_TAKEN",
            f"Diesen Schlüssel gibt es bei dieser Art schon (Eintrag {exists[0]}). "
            "Bitte den Eintrag ändern statt neu anlegen.",
            "key",
        )
    _ensure_room(db, user.id)
    flag = classify(kind_, f"{title_}\n{when}\n{text_}", origin.source)
    entry = KnowledgeEntry(
        user_id=user.id,
        kind=kind_,
        key=key_,
        active_version=None if flag else 1,
        pending_version=1 if flag else None,
    )
    db.add(entry)
    db.flush()
    row = _add_version(db, entry, 1, title=title_, use_when=when, body=text_, origin=origin, flag=flag)
    return Written(entry, row, "proposed" if flag else "active")


def update(
    db: Session,
    user: User,
    entry: KnowledgeEntry,
    *,
    expected_version: object,
    title: object = None,
    use_when: object = None,
    body: object = None,
    origin: Origin,
) -> Written:
    """Neue Fassung. Fehlende Felder kommen aus der neuesten Fassung."""
    if entry.kind == "template":
        raise _invalid("Vorlagen bekommen neues HTML über update_template.", "kind")
    latest = _check_expected(db, entry, expected_version)
    base = version_row(db, entry, latest)
    assert base is not None
    title_ = clean_title(title) if title is not None else base.title
    when = clean_use_when(use_when) if use_when is not None else base.use_when
    text_ = clean_body(db, body) if body is not None else (base.body or "")
    flag = classify(entry.kind, f"{title_}\n{when}\n{text_}", origin.source)
    row = _add_version(
        db, entry, latest + 1, title=title_, use_when=when, body=text_, origin=origin, flag=flag
    )
    status = _place(db, entry, row)
    return Written(entry, row, status)


def _check_expected(db: Session, entry: KnowledgeEntry, expected_version: object) -> int:
    """``expected_version`` muss die neueste Fassung sein (gültig oder Vorschlag)."""
    latest = latest_version(db, entry)
    if (
        not isinstance(expected_version, int)
        or isinstance(expected_version, bool)
        or expected_version != latest
    ):
        raise AppError(
            409,
            "VERSION_CHANGED",
            f"Der Eintrag hat sich inzwischen geändert (neueste Version {latest}). "
            "Bitte neu laden und die Änderung noch einmal machen.",
            "expected_version",
        )
    return latest


def accept(db: Session, entry: KnowledgeEntry) -> KnowledgeVersion:
    """Vorschlag übernehmen (nur Browser)."""
    row = version_row(db, entry, entry.pending_version)
    if row is None:
        raise AppError(409, "NO_PENDING", "Zu diesem Eintrag gibt es keinen offenen Vorschlag.")
    row.decision = "accepted"
    row.decided_at = _now()
    entry.active_version = row.version
    entry.pending_version = None
    _activate_page(db, entry, row)
    entry.updated_at = _now()
    db.flush()
    _prune(db, entry)
    return row


def reject(db: Session, entry: KnowledgeEntry) -> bool:
    """Vorschlag verwerfen (nur Browser). ``True``: Eintrag gab es nur als Vorschlag, er ist weg."""
    row = version_row(db, entry, entry.pending_version)
    if row is None:
        raise AppError(409, "NO_PENDING", "Zu diesem Eintrag gibt es keinen offenen Vorschlag.")
    if entry.active_version is None:
        if entry.kind == "template":
            # Nie gültig gewesen: Seite samt Dateien weg, der Eintrag mit ihr.
            from . import storage

            page = template_page(db, entry)
            storage.delete_page_files(page)
            db.delete(page)
            db.flush()
            return True
        delete(db, entry)
        return True
    row.decision = "rejected"
    row.decided_at = _now()
    entry.pending_version = None
    _drop_page_version(db, entry, row.page_version)
    entry.updated_at = _now()
    db.flush()
    return False


def was_valid(row: KnowledgeVersion) -> bool:
    """Galt diese Fassung schon einmal?"""
    return row.flag is None or row.decision == "accepted"


def rollback(db: Session, entry: KnowledgeEntry, version: object, *, origin: Origin) -> Written:
    """Eine früher gültige Fassung als neue gültige Fassung zurückholen.

    Vorlagen: Die Seitenversion wird wie bei „Zurückrollen“ einer Seite als
    neue Version kopiert.
    """
    target = version_row(db, entry, version) if isinstance(version, int) else None
    if target is None:
        raise AppError(404, "VERSION_NOT_FOUND", "Diese Version gibt es nicht (mehr).")
    if not was_valid(target):
        raise AppError(
            409,
            "ROLLBACK_NOT_ALLOWED",
            "Zurückrollen geht nur auf Fassungen, die schon einmal gegolten haben.",
        )
    if target.version == entry.active_version and entry.pending_version is None:
        raise AppError(409, "ROLLBACK_NOT_ALLOWED", "Das ist schon die gültige Fassung.")
    latest = latest_version(db, entry)
    page_version, size = None, None
    if entry.kind == "template":
        from . import storage

        page = template_page(db, entry)
        if target.page_version is None or storage._version_dir(  # noqa: SLF001
            page.uuid, target.page_version
        ).is_dir() is False:
            raise AppError(404, "VERSION_NOT_FOUND", "Diese Version gibt es nicht (mehr).")
        written = storage.rollback_to_version(db, page, target.page_version)
        page_version, size = written.version, written.size_bytes
    row = _add_version(
        db, entry, latest + 1, title=target.title, use_when=target.use_when, body=target.body,
        origin=origin, flag=None, page_version=page_version, size_bytes=size,
    )
    status = _place(db, entry, row)
    return Written(entry, row, status)


def delete(db: Session, entry: KnowledgeEntry) -> None:
    """Eintrag mit allen Fassungen löschen (W3). Vorlagenseiten: ``templates.delete``."""
    db.delete(entry)
    db.flush()


# ---------------------------------------------------------------------------
# Sicherung (``account.json``, Abschnitt ``knowledge``)
# ---------------------------------------------------------------------------
#
# Nur die gültige Fassung und ein offener Vorschlag, keine ältere Geschichte
# (K6). Vorlagen kommen mit ihrer Seite (Etappe 2, Paket-Manifest).

def _fassung(row: KnowledgeVersion | None, *, with_flag: bool = False) -> dict | None:
    if row is None:
        return None
    out = {"title": row.title, "use_when": row.use_when, "body": row.body or ""}
    if with_flag:
        out["flag"] = row.flag
    return out


def export_data(db: Session, user_id: int) -> dict:
    """Hausregeln und Themen für die Sicherung, ohne Vorlagen."""
    entries = db.execute(
        select(KnowledgeEntry)
        .where(KnowledgeEntry.user_id == user_id, KnowledgeEntry.kind != "template")
        .order_by(KnowledgeEntry.kind, KnowledgeEntry.key)
    ).scalars().all()
    out = []
    for entry in entries:
        it = item(db, entry)
        # Ohne IDs und UUIDs, wie der Rest von ``account.json``.
        out.append({
            "kind": entry.kind,
            "key": entry.key,
            "active": _fassung(it.active),
            "pending": _fassung(it.pending, with_flag=True),
        })
    return {"entries": out}


def import_data(db: Session, user: User, entries: list[dict]) -> tuple[int, int]:
    """Gesicherte Einträge anlegen → ``(angelegt, übersprungen)``. Kein Commit.

    Ein Eintrag mit gleicher Art und gleichem Schlüssel bleibt, wie er ist;
    der gesicherte wird übersprungen. Ungültige Einträge ebenso. Die
    Obergrenze je Konto hält das Einspielen nicht auf (wie bei Links).
    Status wie in der Sicherung: gültig bleibt gültig, ein Vorschlag bleibt
    ein Vorschlag.
    """
    origin = Origin("backup", None, "Sicherung")
    existing = {
        (k, key) for k, key in db.execute(
            select(KnowledgeEntry.kind, KnowledgeEntry.key).where(KnowledgeEntry.user_id == user.id)
        ).all()
    }
    created = skipped = 0
    for raw in entries:
        try:
            kind = clean_kind(raw.get("kind"))
            key = clean_key(raw.get("key"))
            active = raw.get("active")
            pending = raw.get("pending")
            if (kind, key) in existing or not (active or pending):
                raise ValidationError("übersprungen")
            fassungen = []
            for data, is_pending in ((active, False), (pending, True)):
                if not data:
                    continue
                flag = data.get("flag") if is_pending else None
                if is_pending and flag not in FLAG_TEXT:
                    flag = "rule"  # Ein Vorschlag bleibt ein Vorschlag.
                fassungen.append((
                    clean_title(data.get("title")),
                    clean_use_when(data.get("use_when")),
                    clean_body(db, data.get("body")),
                    flag,
                ))
        except (ValidationError, AppError):
            skipped += 1
            continue
        has_active = active is not None and bool(active)
        entry = KnowledgeEntry(
            user_id=user.id, kind=kind, key=key,
            active_version=1 if has_active else None,
            pending_version=(2 if has_active else 1) if len(fassungen) > (1 if has_active else 0) else None,
        )
        db.add(entry)
        db.flush()
        for number, (title_, when, body_, flag) in enumerate(fassungen, start=1):
            _add_version(db, entry, number, title=title_, use_when=when, body=body_,
                         origin=origin, flag=flag)
        existing.add((kind, key))
        created += 1
    return created, skipped


def count_all(db: Session, user_id: int) -> int:
    """Alle Einträge eines Kontos, auch Vorschläge und Vorlagen im Papierkorb."""
    return int(
        db.execute(
            select(func.count(KnowledgeEntry.id)).where(KnowledgeEntry.user_id == user_id)
        ).scalar_one()
    )


# ---------------------------------------------------------------------------
# Vorlagen (``kind = template``, K2, K4, K7)
# ---------------------------------------------------------------------------
#
# Der Inhalt einer Vorlage ist eine eigene Seite mit ``is_template``: ohne
# Freigabe, ohne Ordner. Jede Fassung des Eintrags zeigt mit
# ``page_version`` auf eine Seitenversion. Ein Vorschlag ist eine
# Seitenversion oberhalb der aktiven (``storage.write_new_version(activate=
# False)``); erst Bestätigen stellt die Seite um.

TEMPLATE_NOTE = "Vorlage (Mein Wissen)"


def _page_source(origin: Origin) -> str:
    """Quelle der Seitenversion (``page_versions.source``) zur Herkunft."""
    return {"mcp": "mcp", "import": "import", "backup": "import"}.get(origin.source, "upload")


def _html_limit() -> int:
    from .mcp_tools import html_limit_bytes

    return html_limit_bytes()


def clean_html(value: object) -> bytes:
    html = value if isinstance(value, str) else ""
    if not html.strip():
        raise _invalid("Das HTML der Vorlage fehlt.", "html")
    data = html.encode("utf-8")
    limit = _html_limit()
    if len(data) > limit:
        raise AppError(
            413, "FILE_TOO_LARGE", f"Das HTML ist größer als {limit // 1024} KB.", "html"
        )
    return data


def template_page(db: Session, entry: KnowledgeEntry) -> Page:
    page = db.get(Page, entry.page_id) if entry.page_id is not None else None
    if page is None:
        raise NotFound("knowledge", "Diesen Eintrag gibt es nicht.")
    return page


def page_version_html(page: Page, version: int | None) -> str:
    """Startdatei einer Seitenversion als Text (für die Prüfregel)."""
    from . import storage

    if version is None:
        return ""
    pv_dir = storage._version_dir(page.uuid, version)  # noqa: SLF001
    entry = page.entry_file if version == page.active_version else None
    candidates = [entry] if entry else []
    candidates.append("index.html")
    for name in candidates:
        path = pv_dir / name
        if path.is_file():
            return path.read_bytes()[: _html_limit()].decode("utf-8", "replace")
    return ""


def _key_free(db: Session, user_id: int, kind: str, key: str) -> None:
    exists = db.execute(
        select(KnowledgeEntry.id).where(
            KnowledgeEntry.user_id == user_id,
            KnowledgeEntry.kind == kind,
            KnowledgeEntry.key == key,
        )
    ).first()
    if exists is not None:
        raise AppError(
            409,
            "KEY_TAKEN",
            f"Diesen Schlüssel gibt es bei dieser Art schon (Eintrag {exists[0]}). "
            "Bitte den Eintrag ändern statt neu anlegen.",
            "key",
        )


def _new_template_page(db: Session, user: User, title: str) -> Page:
    page = Page(user_id=user.id, folder_id=None, title=title, is_template=True)
    db.add(page)
    db.flush()
    return page


def create_template(
    db: Session,
    user: User,
    *,
    key: object,
    title: object,
    use_when: object = None,
    html: object,
    origin: Origin,
) -> Written:
    """Neue Vorlage aus HTML: eigene Seite ohne Freigabe (K2)."""
    from . import storage

    key_ = clean_key(key)
    title_ = clean_title(title)
    when = clean_use_when(use_when)
    data = clean_html(html)
    _key_free(db, user.id, "template", key_)
    _ensure_room(db, user.id)
    storage.check_quota(db, user.id, storage.effective_quota_mb(db, user), len(data))
    flag = classify("template", data.decode("utf-8", "replace"), origin.source)
    page = _new_template_page(db, user, title_)
    written = storage.write_new_version(
        db, page, content=data, upload_filename="index.html", source=_page_source(origin),
        note=TEMPLATE_NOTE,
    )
    entry = KnowledgeEntry(
        user_id=user.id, kind="template", key=key_, page_id=page.id,
        active_version=None if flag else 1, pending_version=1 if flag else None,
    )
    db.add(entry)
    db.flush()
    row = _add_version(
        db, entry, 1, title=title_, use_when=when, body=None, origin=origin, flag=flag,
        page_version=written.version, size_bytes=written.size_bytes,
    )
    return Written(entry, row, "proposed" if flag else "active")


def create_template_from_page(
    db: Session,
    user: User,
    page: Page,
    *,
    key: object,
    title: object,
    use_when: object = None,
    origin: Origin,
) -> Written:
    """Kopie der aktiven Version einer eigenen HTML-Seite als Vorlage (K2).

    Das Original, seine Freigaben und Adressen bleiben unberührt. Eine Kopie
    aus dem Browser gilt sofort; per Token gilt die Prüfregel.
    """
    import shutil

    from . import storage

    if page.user_id != user.id or page.deleted_at is not None:
        raise NotFound("page", "Diese Seite gibt es nicht.")
    if (page.kind or "html") != "html" or page.is_template:
        raise _invalid("Nur eigene HTML-Seiten lassen sich als Vorlage verwenden.", "page_id")
    key_ = clean_key(key)
    title_ = clean_title(title if title is not None else page.title)
    when = clean_use_when(use_when)
    _key_free(db, user.id, "template", key_)
    _ensure_room(db, user.id)
    src = storage.active_version_dir(page)
    if not src.is_dir():
        raise AppError(409, "PAGE_FILES_MISSING", "Die Dateien dieser Seite fehlen.")
    size = sum(p.stat().st_size for p in src.rglob("*") if p.is_file())
    storage.check_quota(db, user.id, storage.effective_quota_mb(db, user), size)
    flag = classify("template", page_version_html(page, page.active_version), origin.source)
    copy = _new_template_page(db, user, title_)
    vdir = storage.first_version_dir(copy)
    shutil.copytree(src, vdir, dirs_exist_ok=True)
    size = storage.register_first_version(
        db, copy, entry_file=page.entry_file or "index.html", source=_page_source(origin),
        note=TEMPLATE_NOTE,
    )
    entry = KnowledgeEntry(
        user_id=user.id, kind="template", key=key_, page_id=copy.id,
        active_version=None if flag else 1, pending_version=1 if flag else None,
    )
    db.add(entry)
    db.flush()
    row = _add_version(
        db, entry, 1, title=title_, use_when=when, body=None, origin=origin, flag=flag,
        page_version=1, size_bytes=size,
    )
    return Written(entry, row, "proposed" if flag else "active")


def update_template(
    db: Session,
    user: User,
    entry: KnowledgeEntry,
    *,
    expected_version: object,
    title: object = None,
    use_when: object = None,
    html: object = None,
    origin: Origin,
) -> Written:
    """Neue Fassung einer Vorlage. Ohne ``html`` bleibt die Seitenversion der
    neuesten Fassung; die Prüfregel liest dann deren HTML."""
    from . import storage

    page = template_page(db, entry)
    latest = _check_expected(db, entry, expected_version)
    base = version_row(db, entry, latest)
    assert base is not None
    title_ = clean_title(title) if title is not None else base.title
    when = clean_use_when(use_when) if use_when is not None else base.use_when
    if html is not None:
        data = clean_html(html)
        flag = classify("template", data.decode("utf-8", "replace"), origin.source)
        storage.check_quota(db, user.id, storage.effective_quota_mb(db, user), len(data))
        written = storage.write_new_version(
            db, page, content=data, upload_filename="index.html", source=_page_source(origin),
            note=TEMPLATE_NOTE, activate=flag is None,
        )
        page_version, size = written.version, written.size_bytes
    else:
        page_version, size = base.page_version, base.size_bytes
        flag = classify("template", page_version_html(page, page_version), origin.source)
    if title is not None and flag is None:
        page.title = title_
    row = _add_version(
        db, entry, latest + 1, title=title_, use_when=when, body=None, origin=origin, flag=flag,
        page_version=page_version, size_bytes=size,
    )
    status = _place(db, entry, row)
    return Written(entry, row, status)


def trash_template(db: Session, entry: KnowledgeEntry) -> Page:
    """Vorlage löschen = ihre Seite in den Papierkorb. Wiederherstellen holt sie
    zurück, Papierkorb leeren löscht Eintrag und Fassungen mit (Fremdschlüssel)."""
    page = template_page(db, entry)
    page.deleted_at = _now()
    db.flush()
    return page


# ---------------------------------------------------------------------------
# Schutz der Vorlagenseiten (§9.7)
# ---------------------------------------------------------------------------

def ensure_not_template(page: Page) -> None:
    """409 ``TEMPLATE_USE_KNOWLEDGE``: Fassungen einer Vorlage ändert nur Mein Wissen."""
    if page.is_template:
        raise AppError(
            409,
            "TEMPLATE_USE_KNOWLEDGE",
            "Diese Seite ist eine Vorlage aus Mein Wissen. Ändern geht dort.",
        )


def ensure_shareable(page: Page) -> None:
    """409 ``TEMPLATE_NO_SHARE``: Eine Vorlage hat nie eine Freigabe."""
    if page.is_template:
        raise AppError(
            409,
            "TEMPLATE_NO_SHARE",
            "Eine Vorlage aus Mein Wissen lässt sich nicht freigeben und in keinen Ordner legen. "
            "Für eine Seite zum Teilen baut die KI aus der Vorlage eine neue Seite.",
        )


# ---------------------------------------------------------------------------
# Vorlagen in Paketen und Sicherungen (§9.8)
# ---------------------------------------------------------------------------

def template_manifest(db: Session | None, page: Page) -> dict | None:
    """Vermerk ``template`` im Paket-Manifest: Schlüssel, Titel, „Wann verwenden“
    der gültigen Fassung. Ohne gültige Fassung kein Vermerk (wird normale Seite)."""
    if db is None:
        return None
    entry = db.execute(
        select(KnowledgeEntry).where(
            KnowledgeEntry.page_id == page.id, KnowledgeEntry.kind == "template"
        )
    ).scalar_one_or_none()
    if entry is None or entry.active_version is None:
        return None
    row = version_row(db, entry, entry.active_version)
    if row is None:
        return None
    return {"key": entry.key, "title": row.title, "use_when": row.use_when}


def template_key_free(db: Session, user_id: int, key: object) -> bool:
    """Darf eine gesicherte Vorlage mit diesem Schlüssel zurückkommen?"""
    try:
        key_ = clean_key(key)
    except AppError:
        return False
    return db.execute(
        select(KnowledgeEntry.id).where(
            KnowledgeEntry.user_id == user_id,
            KnowledgeEntry.kind == "template",
            KnowledgeEntry.key == key_,
        )
    ).first() is None


def register_template(db: Session, user: User, page: Page, meta: dict) -> KnowledgeEntry:
    """Eintrag zu einer eben eingespielten Vorlagenseite (Sicherung). Die Seite
    hat genau Version 1; die Fassung gilt, wie in der Sicherung."""
    key_ = clean_key(meta.get("key"))
    try:
        title_ = clean_title(meta.get("title") or page.title)
    except AppError:
        title_ = (page.title or "Vorlage")[:TITLE_MAX]
    try:
        when = clean_use_when(meta.get("use_when"))
    except AppError:
        when = ""
    page.title = title_
    entry = KnowledgeEntry(
        user_id=user.id, kind="template", key=key_, page_id=page.id,
        active_version=1, pending_version=None,
    )
    db.add(entry)
    db.flush()
    _add_version(
        db, entry, 1, title=title_, use_when=when, body=None, flag=None,
        origin=Origin("backup", None, "Sicherung"), page_version=page.active_version or 1,
        size_bytes=page.storage_bytes or 0,
    )
    db.flush()
    return entry


# ---------------------------------------------------------------------------
# Wissensblöcke einfügen (K9, §9.8) und Markdown-Export (§9.9)
# ---------------------------------------------------------------------------

BLOCK_MAX = 50
BLOCK_TEXT_MAX = 256 * 1024
_BLOCK_RE = re.compile(r"```htmlshare-wissen[ \t]*\r?\n(.*?)\r?\n[ \t]*```", re.DOTALL)
_BLOCK_KINDS = {"hausregel": "rule", "thema": "topic"}
IMPORT_ORIGIN = Origin("import", None, "Wissensblock")


@dataclass
class Block:
    index: int
    kind: str | None = None
    key: str | None = None
    title: str | None = None
    use_when: str = ""
    body: str = ""
    error: str | None = None


def parse_blocks(text: object) -> list[Block]:
    """Wissensblöcke aus eingefügtem Text. Fehler stehen am Block, nicht als Ausnahme."""
    raw = text if isinstance(text, str) else ""
    if len(raw.encode("utf-8")) > BLOCK_TEXT_MAX:
        raise AppError(413, "TEXT_TOO_LARGE",
                       f"Höchstens {BLOCK_TEXT_MAX // 1024} KB auf einmal einfügen.", "text")
    found = _BLOCK_RE.findall(raw)
    if not found:
        raise _invalid("Kein Wissensblock gefunden. Ein Block beginnt mit ```htmlshare-wissen.",
                       "text")
    if len(found) > BLOCK_MAX:
        raise _invalid(f"Höchstens {BLOCK_MAX} Wissensblöcke auf einmal.", "text")
    blocks = []
    for n, inner in enumerate(found, start=1):
        block = Block(index=n)
        head, sep, body = inner.partition("\n---")
        if not sep:
            block.error = "Die Trennlinie --- zwischen Kopf und Text fehlt."
            blocks.append(block)
            continue
        fields: dict[str, str] = {}
        for line in head.splitlines():
            name, colon, value = line.partition(":")
            if colon:
                fields[name.strip().lower()] = value.strip()
        try:
            kind = _BLOCK_KINDS.get(fields.get("art", "").lower())
            if kind is None:
                raise _invalid("art muss hausregel oder thema sein.", "art")
            block.kind = kind
            block.key = clean_key(fields.get("schluessel") or fields.get("schlüssel"))
            block.title = clean_title(fields.get("titel"))
            block.use_when = clean_use_when(fields.get("wann"))
            block.body = body.lstrip("-").strip("\r\n")
            if not block.body.strip():
                raise _invalid("Der Text fehlt.", "body")
        except AppError as exc:
            detail = exc.detail if isinstance(exc.detail, dict) else {}
            block.error = detail.get("message") or str(exc.detail)
        blocks.append(block)
    return blocks


def import_blocks(db: Session, user: User, blocks: list[Block], *, dry_run: bool) -> list[dict]:
    """Je Block „neu“, „ändert“ oder „Fehler“; ohne ``dry_run`` gespeichert
    (``source = import``, die Prüfregel gilt). Kein Commit."""
    out = []
    for block in blocks:
        row = {"index": block.index, "kind": block.kind, "key": block.key,
               "title": block.title, "action": "error", "message": block.error, "status": None}
        if block.error:
            out.append(row)
            continue
        existing = db.execute(
            select(KnowledgeEntry).where(
                KnowledgeEntry.user_id == user.id,
                KnowledgeEntry.kind == block.kind,
                KnowledgeEntry.key == block.key,
            )
        ).scalar_one_or_none()
        row["action"] = "update" if existing is not None else "new"
        if not dry_run:
            nested = db.begin_nested()
            try:
                if existing is not None:
                    w = update(
                        db, user, existing, expected_version=latest_version(db, existing),
                        title=block.title, use_when=block.use_when, body=block.body,
                        origin=IMPORT_ORIGIN,
                    )
                else:
                    w = create(
                        db, user, kind=block.kind, key=block.key, title=block.title,
                        use_when=block.use_when, body=block.body, origin=IMPORT_ORIGIN,
                    )
                nested.commit()
                row["status"] = w.status
                row["id"] = w.entry.id
            except AppError as exc:
                nested.rollback()
                detail = exc.detail if isinstance(exc.detail, dict) else {}
                row["action"] = "error"
                row["message"] = detail.get("message") or str(exc.detail)
        out.append(row)
    return out


def _yaml(value: object) -> str:
    import json

    return json.dumps(value, ensure_ascii=False)


def _md_head(entry: KnowledgeEntry, row: KnowledgeVersion) -> str:
    return (
        "---\n"
        f"art: {_yaml({'rule': 'hausregel', 'topic': 'thema', 'template': 'vorlage'}[entry.kind])}\n"
        f"schluessel: {_yaml(entry.key)}\n"
        f"titel: {_yaml(row.title)}\n"
        f"wann: {_yaml(row.use_when or '')}\n"
        f"version: {row.version}\n"
        f"geaendert: {_yaml(row.created_at.date().isoformat() if row.created_at else '')}\n"
        f"herkunft: {_yaml(row.origin_label or row.source)}\n"
        "---\n"
    )


EXPORT_README = """# Mein Wissen

Dieser Ordner enthält dein Wissen aus HTMLShare, jeweils die gültige Fassung:

- `hausregeln/` – Vorgaben für jede Seite
- `themen/` – Wissen zu einer Seitenart
- `vorlagen/` – Grundgerüste: `<schluessel>.html` ist die Startdatei, `<schluessel>.md` die Angaben dazu

Jede `.md`-Datei beginnt mit einem Kopf (Titel, „wann“, Version, Datum, Herkunft).
Offene Vorschläge und ältere Versionen sind nicht dabei. Eine vollständige
Sicherung mit Vorlagenseiten gibt es im Profil unter „Sicherung“.
"""


def export_markdown_zip(db: Session, user_id: int) -> bytes:
    """ZIP mit ``hausregeln/``, ``themen/``, ``vorlagen/`` und ``LIESMICH.md``.
    Nur gültige Fassungen; Vorlagen im Papierkorb fehlen."""
    import io
    import zipfile

    folders = {"rule": "hausregeln", "topic": "themen", "template": "vorlagen"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("LIESMICH.md", EXPORT_README)
        items, _ = list_items(db, user_id, only_active=True, limit=10_000)
        for it in items:
            entry, row = it.entry, it.active
            base = f"{folders[entry.kind]}/{entry.key}"
            if entry.kind == "template":
                page = template_page(db, entry)
                zf.writestr(f"{base}.html", page_version_html(page, row.page_version))
                zf.writestr(f"{base}.md", _md_head(entry, row))
            else:
                zf.writestr(f"{base}.md", _md_head(entry, row) + "\n" + (row.body or "") + "\n")
    return buf.getvalue()
