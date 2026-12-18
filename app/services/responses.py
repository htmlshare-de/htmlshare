"""Eingaben der Schüler:innen serverseitig speichern.

Je Freigabe einschaltbar (``page_shares.responses_mode``), global
abschaltbar (``responses_enabled``, Standard aus). Schüler:innen haben kein
Konto: die App vergibt einen persönlichen Code, und wer den Code kennt,
liest und schreibt den Stand.

Die Seiten selbst wissen davon nichts. Beim Ausliefern setzt die App ein
Skript-Tag in den ``<head>`` (``inject_script``); das Skript
``static/js/htmlshare-data.js`` sichert Formularfelder und spricht die
Schnittstelle unter ``/p/{slug}/_hs/`` an (``routers/responses_public.py``).

Siehe ADR 0005.
"""
from __future__ import annotations

import html
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..exceptions import AppError, ValidationError
from ..models import Page, PageShare, ShareResponse, User
from . import group_settings
from . import settings as settings_repo

MODES = ("off", "resume", "collect")

# Reservierter Pfadteil unter /p/{slug}/ — Bündel dürfen ihn nicht belegen.
RESERVED_DIR = "_hs"
SCRIPT_SRC = "/static/js/htmlshare-data.js"

# Ohne I, L, O, 0, 1 — beim Abschreiben nicht verwechselbar. 31^8 ≈ 8,5e11.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 8
_CODE_RE = re.compile(f"^[{CODE_ALPHABET}]{{{CODE_LENGTH}}}$")

# Obergrenze beim Einlesen eines Bodys, bevor die genaue Grenze aus den
# Einstellungen geprüft wird (deren Höchstwert ist 512 KB).
BODY_HARD_CAP = 1024 * 1024


# ---------------------------------------------------------------------------
# Einstellungen
# ---------------------------------------------------------------------------

def _setting_int(db: Session, key: str) -> int:
    default = settings_repo.DEFAULTS[key]
    return int(settings_repo.get_scalar(db, key, default) or default)


def is_enabled(db: Session) -> bool:
    return bool(settings_repo.get_scalar(db, "responses_enabled", False))


def max_state_bytes(db: Session) -> int:
    return _setting_int(db, "responses_max_kb") * 1024


def set_mode(db: Session, share: PageShare, mode: str) -> None:
    """Stufe einer Freigabe setzen — mit ihren Regeln."""
    if mode == share.responses_mode:
        return
    if mode != "off":
        if not is_enabled(db):
            raise AppError(
                403,
                "RESPONSES_DISABLED",
                "Das Speichern von Eingaben ist auf diesem System ausgeschaltet.",
            )
        if not share.is_public:
            raise ValidationError(
                "Eingaben lassen sich nur bei öffentlichen Freigaben speichern.",
                field="responses_mode",
            )
    # Wer unter „Weitermachen“ gespeichert hat, dem wurde zugesagt, dass
    # niemand mitliest — diese Stände dürfen nicht nachträglich sichtbar werden.
    # Gilt auch nach einem Umweg über „Aus“: dort bleiben Stände bis zur Frist liegen.
    if mode == "collect" and count(db, share.id):
        raise AppError(
            409,
            "RESPONSES_EXIST",
            "Es gibt schon gespeicherte Stände. Bitte erst alle löschen, "
            "dann auf „Einsammeln“ umstellen.",
            field="responses_mode",
        )
    share.responses_mode = mode


def active_mode(db: Session, share: PageShare) -> str:
    """Wirksame Stufe einer Freigabe — ``off``, wenn das System aus ist
    oder die Freigabe nicht öffentlich ausgeliefert wird."""
    if share.responses_mode == "off" or not share.is_public:
        return "off"
    # Es zählt der Schalter der Gruppe, zu der das Konto der Freigabe gehört
    # — nicht der eines zufällig angemeldeten Besuchers (C3).
    with group_settings.scope_user_id(db, share.user_id):
        if not is_enabled(db):
            return "off"
    return share.responses_mode


# ---------------------------------------------------------------------------
# Code
# ---------------------------------------------------------------------------

def normalize_code(raw: str | None) -> str | None:
    """Eingabe eines Kindes in die gespeicherte Form bringen (oder ``None``)."""
    if not raw:
        return None
    code = re.sub(r"[\s\-]", "", raw).upper()
    return code if _CODE_RE.match(code) else None


def pretty_code(code: str) -> str:
    """Anzeigeform ``K7MQ-4XTP`` — so sieht das Kind seinen Code."""
    return f"{code[:4]}-{code[4:]}"


def _new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def count(db: Session, share_id: int) -> int:
    return int(
        db.execute(
            select(func.count(ShareResponse.id)).where(ShareResponse.share_id == share_id)
        ).scalar_one()
    )


def counts(db: Session, share_ids: list[int]) -> dict[int, int]:
    if not share_ids:
        return {}
    rows = db.execute(
        select(ShareResponse.share_id, func.count(ShareResponse.id))
        .where(ShareResponse.share_id.in_(share_ids))
        .group_by(ShareResponse.share_id)
    ).all()
    return {share_id: int(n) for share_id, n in rows}


def find(db: Session, share_id: int, code: str) -> ShareResponse | None:
    return db.execute(
        select(ShareResponse).where(
            ShareResponse.share_id == share_id, ShareResponse.code == code
        )
    ).scalar_one_or_none()


def join(db: Session, share: PageShare) -> ShareResponse:
    """Neuen Code für diese Freigabe anlegen (leerer Stand)."""
    if count(db, share.id) >= _setting_int(db, "responses_max_per_share"):
        raise AppError(
            409,
            "RESPONSES_FULL",
            "Für diese Seite können gerade keine weiteren Stände gespeichert werden.",
        )
    code = _new_code()
    while find(db, share.id, code) is not None:
        code = _new_code()
    row = ShareResponse(share_id=share.id, code=code, state={}, size_bytes=0)
    db.add(row)
    db.flush()
    return row


def save_state(
    db: Session, row: ShareResponse, state: dict, page_version: int | None
) -> None:
    """Stand ersetzen. 413, wenn er die eingestellte Größe überschreitet."""
    size = len(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if size > max_state_bytes(db):
        raise AppError(
            413,
            "STATE_TOO_LARGE",
            "Der Stand ist zu groß und kann nicht gespeichert werden.",
        )
    row.state = state
    row.size_bytes = size
    row.page_version = page_version
    row.updated_at = datetime.now(timezone.utc)


def delete_all(db: Session, share_id: int) -> int:
    result = db.execute(delete(ShareResponse).where(ShareResponse.share_id == share_id))
    return int(result.rowcount or 0)


# ---------------------------------------------------------------------------
# Aufräumen im Profil
# ---------------------------------------------------------------------------

def _user_shares(user_id: int, exclude_page_ids: frozenset[int] | set[int]):
    """Nicht gelöschte Freigaben der lebenden Seiten eines Kontos."""
    stmt = (
        select(PageShare.id)
        .join(Page, Page.id == PageShare.page_id)
        .where(
            Page.user_id == user_id,
            Page.deleted_at.is_(None),
            PageShare.deleted_at.is_(None),
        )
    )
    if exclude_page_ids:
        stmt = stmt.where(Page.id.not_in(sorted(exclude_page_ids)))
    return stmt


def _user_responses_filter(
    user_id: int,
    older_than: datetime | None,
    exclude_page_ids: frozenset[int] | set[int],
) -> list:
    clauses = [ShareResponse.share_id.in_(_user_shares(user_id, exclude_page_ids))]
    if older_than is not None:
        clauses.append(ShareResponse.updated_at < older_than)
    return clauses


def user_responses_summary(
    db: Session,
    user_id: int,
    *,
    older_than: datetime | None = None,
    exclude_page_ids: frozenset[int] | set[int] = frozenset(),
) -> dict:
    """Gespeicherte Eingaben eines Kontos: ``{pages, count, bytes}``.

    Dieselbe Auswahl wie ``purge_user_responses``: Stände zu nicht
    gelöschten Freigaben lebender Seiten. Seiten im Papierkorb bleiben
    außen vor. ``older_than`` zählt nur Stände, die seither unverändert sind.
    """
    pages, count, size = db.execute(
        select(
            func.count(func.distinct(PageShare.page_id)),
            func.count(ShareResponse.id),
            func.coalesce(func.sum(ShareResponse.size_bytes), 0),
        )
        .join(PageShare, PageShare.id == ShareResponse.share_id)
        .where(*_user_responses_filter(user_id, older_than, exclude_page_ids))
    ).one()
    return {"pages": int(pages), "count": int(count), "bytes": int(size)}


def purge_user_responses(
    db: Session,
    user_id: int,
    *,
    older_than: datetime | None = None,
    exclude_page_ids: frozenset[int] | set[int] = frozenset(),
) -> dict:
    """Eingaben eines Kontos endgültig löschen. Caller commitet.

    Freigaben und ihre Adressen bleiben, es gehen nur die Stände.
    SCORM-Datensätze hängen an der Code-Zeile (``ON DELETE CASCADE``).
    Gibt die Zahlen wie ``user_responses_summary`` zurück.
    """
    summary = user_responses_summary(
        db, user_id, older_than=older_than, exclude_page_ids=exclude_page_ids
    )
    if summary["count"]:
        db.execute(
            delete(ShareResponse)
            .where(*_user_responses_filter(user_id, older_than, exclude_page_ids))
            .execution_options(synchronize_session=False)
        )
    return summary


def cleanup(db: Session) -> dict:
    """Stände löschen, die länger als die Aufbewahrungsfrist unverändert sind."""
    # Je Gruppe mit eigener Frist ein Durchgang: Maßgeblich ist
    # die Gruppe des Kontos, dem die Freigabe gehört.
    total = 0
    for gid, excluded in group_settings.partitions(db, "responses_retention_days"):
        with group_settings.scope(db, gid):
            days = _setting_int(db, "responses_retention_days")
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        stmt = delete(ShareResponse).where(ShareResponse.updated_at < cutoff)
        owners = group_settings.user_filter(gid, excluded)
        if owners is not None:
            stmt = stmt.where(
                ShareResponse.share_id.in_(
                    select(PageShare.id).join(User, User.id == PageShare.user_id).where(owners)
                )
            )
        result = db.execute(stmt.execution_options(synchronize_session=False))
        total += int(result.rowcount or 0)
    return {"expired_share_responses": total}


# ---------------------------------------------------------------------------
# Skript einfügen
# ---------------------------------------------------------------------------

_SEARCH_WINDOW = 64 * 1024
_HEAD_RE = re.compile(rb"<head(\s[^>]*)?>", re.IGNORECASE)
_HTML_RE = re.compile(rb"<html(\s[^>]*)?>", re.IGNORECASE)
_DOCTYPE_RE = re.compile(rb"<!doctype[^>]*>", re.IGNORECASE)


def script_tag(
    share: PageShare, mode: str, subpath: str | None, *, base: str | None = None
) -> bytes:
    """Das Tag, das ``inject_script`` einsetzt. Reines ASCII, alles escaped.

    ``base``: Adresse der Schnittstelle, falls nicht die der Freigabe
    (Lehrkraft-Ansicht unter ``/rv/{token}/_hs``).
    """
    base = base or f"/p/{share.custom_slug or share.slug}/{RESERVED_DIR}"
    attrs = {
        "src": SCRIPT_SRC,
        "data-hs-base": base,
        "data-hs-mode": mode,
        "data-hs-share": str(share.id),
        "data-hs-file": subpath or "",
    }
    rendered = " ".join(
        f'{name}="{html.escape(value, quote=True)}"' for name, value in attrs.items()
    )
    return f"<script {rendered}></script>".encode("ascii", "xmlcharrefreplace")


def inject_script(content: bytes, tag: bytes) -> bytes:
    """Setzt ``tag`` als erstes Element in den ``<head>``.

    Fehlt ``<head>``: hinter ``<html …>``, sonst hinter den Doctype, sonst
    an den Anfang. Das Skript muss vor den Skripten der Seite laufen, damit
    ``window.HTMLShare`` für sie schon da ist. Gesucht wird nur am Anfang
    der Datei; die Datei auf der Platte bleibt unverändert.
    """
    window = content[:_SEARCH_WINDOW]
    for pattern in (_HEAD_RE, _HTML_RE, _DOCTYPE_RE):
        match = pattern.search(window)
        if match:
            return content[: match.end()] + tag + content[match.end():]
    return tag + content


# ---------------------------------------------------------------------------
# Grenzen
# ---------------------------------------------------------------------------
#
# Gezählt wird in ``services/throttle.py``:
# beitreten je Adresse + Freigabe, lesen je Code, falsche Codes je Adresse +
# Freigabe. Fest bleibt nur das Schreiben je Freigabe + Code.

WRITES_PER_MINUTE = 30
