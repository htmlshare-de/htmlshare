"""Updates aus dem Admin-Bereich — App-Seite des Queue-Protokolls.

Die App hat keinen Docker-Zugriff. Sie spricht mit dem Update-Dienst auf dem
Host nur über ein Verzeichnis (``UPDATE_QUEUE_DIR``, Standard
``/app/update-queue``, Bind-Mount vom Host):

- ``releases.json`` schreibt der Host (Instanz, Kanal, Sperre, laufende
  Version, erlaubte Ziele mit Release-Text). Die App liest es nur. Fehlt das
  Verzeichnis oder die Datei, gilt „kein Update-Dienst eingerichtet“.
- ``request.json`` schreibt die App, atomar (``request.json.tmp`` und
  ``os.replace``). Liegt schon eine, schreibt sie keine zweite. Der Host
  verschiebt die Datei nach der Übernahme weg.
- ``status.json`` schreibt der Host. Der Job ``updates_tick`` überträgt den
  Stand in die Zeile mit derselben ``request_id`` — ein Endergebnis genau
  einmal (eine Zeile im Endzustand wird nie wieder angefasst), auch nach
  einem Neustart. ``auto-…`` ist ein nächtlicher Lauf ohne Zeile in der App;
  dafür legt die App eine Zeile ohne Auslöser an.

Maßgeblich ist immer der Host (Vertrauensgrenze): Die App prüft das Ziel
gegen ``releases.json`` nur, damit die Oberfläche klare Meldungen geben kann.

Zeitpunkte liegen in der Datenbank in UTC; ``at`` aus dem Formular ist
Ortszeit (``services/localtime.py``).

Zeitplan (``plan_auto``): Ist die Automatik an, legt der Takt selbst einen
geplanten Auftrag (``kind='plan'``) für den nächsten gewählten Termin an,
sobald ein passendes Release reif ist. Danach läuft er wie ein geplanter
Auftrag per Knopf. Der Host bleibt unverändert.
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid as uuid_mod
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..exceptions import AppError, ValidationError
from ..models import AppUpdate, User
from . import audit, localtime, mail
from . import settings as settings_repo

log = logging.getLogger(__name__)

FORMAT = 1
DEFAULT_QUEUE_DIR = "/app/update-queue"
RELEASES_FILE = "releases.json"
REQUEST_FILE = "request.json"
STATUS_FILE = "status.json"

TAG_RE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?$")
REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")

ACTIVE_STATUSES = ("scheduled", "queued", "running")
FINAL_STATUSES = ("succeeded", "failed", "rolled_back", "rejected", "cancelled")
# Zustand im status.json → Status der Zeile.
HOST_STATES = {
    "accepted": "running",
    "running": "running",
    "succeeded": "succeeded",
    "failed": "failed",
    "rolled_back": "rolled_back",
    "rejected": "rejected",
}

# Geplanter Auftrag: frühestens 5 Minuten, spätestens 14 Tage im Voraus.
MIN_LEAD = timedelta(minutes=5)
MAX_LEAD = timedelta(days=14)
# War die App zum Termin aus, holt der nächste Tick das höchstens so lange nach.
CATCH_UP = timedelta(minutes=30)
# Ohne jede Rückmeldung des Hosts gilt ein offener Auftrag danach als gescheitert
# — sonst sperrte er jedes weitere Update.
STALE_AFTER = timedelta(hours=6)
# Der Banner bleibt nach dem Termin noch so lange stehen (sofern ihn kein
# Ergebnis vorher abräumt).
BANNER_TAIL = timedelta(hours=1)
HISTORY_LIMIT = 20
NOTES_MAX = 20000
LOG_TAIL_MAX = 4000
JSON_MAX_BYTES = 2 * 1024 * 1024

# Schlüssel für ``pg_try_advisory_lock`` ("HSUP" als Zahl), siehe reminders.py.
ADVISORY_LOCK_KEY = 0x48535550

MSG_UPDATER_MISSING = (
    "Kein Update-Dienst eingerichtet. Updates lassen sich auf dieser Instanz nur "
    "auf dem Server einspielen."
)
MSG_IN_PROGRESS = "Es ist schon ein Update geplant oder in Arbeit."


def now() -> datetime:
    """Aktuelle Zeit (UTC) — eine Stelle, damit Tests die Uhr anhalten können."""
    return datetime.now(timezone.utc)


def is_enabled(db: Session) -> bool:
    """Admin-Schalter ``updates_ui_enabled`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "updates_ui_enabled", False))


def queue_dir() -> Path:
    return Path(os.environ.get("UPDATE_QUEUE_DIR") or DEFAULT_QUEUE_DIR)


# --- Versionen ----------------------------------------------------------------


def parse_tag(tag: Any) -> tuple[int, int, int, int] | None:
    """``v0.6.0-rc2`` → ``(0, 6, 0, 2)``; ohne Zusatz ordnet sich die Version
    nach allen Vorabversionen ein. Ungültige Namen → ``None``."""
    if not isinstance(tag, str):
        return None
    m = TAG_RE.fullmatch(tag)
    if m is None:
        return None
    rc = m.group(4)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(rc) if rc else 10**9)


def valid_tag(tag: Any) -> bool:
    return parse_tag(tag) is not None


def plain_version(tag: str | None) -> str | None:
    """``v0.6.1`` → ``0.6.1`` (für Banner und Mail)."""
    if not tag:
        return tag
    return tag[1:] if tag.startswith("v") else tag


def _short(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    value = str(value).strip()
    return value[:limit] if value else None


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


# --- Queue-Verzeichnis --------------------------------------------------------


def _read_json(path: Path) -> dict | None:
    try:
        if not path.is_file() or path.stat().st_size > JSON_MAX_BYTES:
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


@dataclass
class Releases:
    instance: str | None
    channel: str | None
    pinned: str | None
    current: str | None
    generated_at: datetime | None
    releases: list[dict] = field(default_factory=list)

    def find(self, tag: str) -> dict | None:
        return next((r for r in self.releases if r["tag"] == tag), None)


def _release_item(raw: Any) -> dict | None:
    if not isinstance(raw, dict) or not valid_tag(raw.get("tag")):
        return None
    reason = _short(raw.get("blocked_reason"), 200)
    step = None
    if reason and reason.startswith("step_required:"):
        candidate = reason.split(":", 1)[1].strip()
        step = candidate if valid_tag(candidate) else None
    notes = raw.get("notes")
    return {
        "tag": raw["tag"],
        "version": _short(raw.get("version"), 40) or plain_version(raw["tag"]),
        "date": _short(raw.get("date"), 40),
        "prerelease": bool(raw.get("prerelease")) or "-rc" in raw["tag"],
        "min_from": _short(raw.get("min_from"), 40),
        "allowed": raw.get("allowed") is True,
        "blocked_reason": reason,
        "step_required": step,
        "notes": notes[:NOTES_MAX] if isinstance(notes, str) else "",
    }


def load_releases() -> Releases | None:
    """``releases.json`` lesen; ``None`` = kein Update-Dienst eingerichtet."""
    directory = queue_dir()
    if not directory.is_dir():
        return None
    data = _read_json(directory / RELEASES_FILE)
    if data is None or data.get("format") != FORMAT:
        return None
    items = [item for item in map(_release_item, data.get("releases") or []) if item]
    items.sort(key=lambda r: parse_tag(r["tag"]), reverse=True)
    return Releases(
        instance=_short(data.get("instance"), 60),
        channel=_short(data.get("channel"), 20),
        pinned=_short(data.get("pinned"), 40),
        current=_short(data.get("current"), 40),
        generated_at=_parse_iso(data.get("generated_at")),
        releases=items,
    )


def read_status() -> dict | None:
    directory = queue_dir()
    if not directory.is_dir():
        return None
    data = _read_json(directory / STATUS_FILE)
    if data is None or data.get("format") != FORMAT:
        return None
    return data


def request_pending() -> bool:
    """Liegt noch ein Auftrag im Verzeichnis, den der Host nicht übernommen hat?"""
    try:
        return (queue_dir() / REQUEST_FILE).exists()
    except OSError:
        return False


def _pending_request_id() -> str | None:
    data = _read_json(queue_dir() / REQUEST_FILE)
    return str(data.get("request_id")) if data and data.get("request_id") else None


def write_request(row: AppUpdate, requested_by: str | None) -> None:
    """``request.json`` atomar schreiben; nie über einen vorhandenen Auftrag."""
    if not valid_tag(row.target_version):  # pragma: no cover — vorher geprüft
        raise AppError(422, "UPDATE_TARGET_UNKNOWN", "Ungültiger Versionsname.", field="target")
    directory = queue_dir()
    target = directory / REQUEST_FILE
    tmp = directory / (REQUEST_FILE + ".tmp")
    if not directory.is_dir():
        raise AppError(409, "UPDATER_MISSING", MSG_UPDATER_MISSING)
    if target.exists():
        raise AppError(409, "UPDATE_IN_PROGRESS", MSG_IN_PROGRESS)
    payload = {
        "format": FORMAT,
        "request_id": row.request_id,
        "target": row.target_version,
        "requested_by": requested_by,
        "requested_at": (row.requested_at or now()).isoformat(),
    }
    try:
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(tmp, target)
    except OSError as exc:
        log.warning("Update: request.json nicht geschrieben: %s", exc)
        raise AppError(
            409,
            "UPDATER_MISSING",
            "Das Verzeichnis des Update-Dienstes ist nicht beschreibbar.",
        ) from exc


def _remove_own_request(row: AppUpdate) -> None:
    """Eigenen, noch nicht übernommenen Auftrag zurückziehen (nur diesen)."""
    if _pending_request_id() == row.request_id:
        try:
            (queue_dir() / REQUEST_FILE).unlink()
        except OSError:
            pass


# --- Prüfungen vor dem Anlegen ------------------------------------------------


def parse_local_at(raw: str | None, at: datetime | None = None) -> datetime:
    """``at`` (Ortszeit) → UTC; 5 Minuten bis 14 Tage in der Zukunft, sonst 422."""
    value = (raw or "").strip()
    if not value:
        raise ValidationError("Bitte Datum und Uhrzeit angeben.", field="at")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        raise ValidationError("Datum und Uhrzeit sind ungültig.", field="at")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=localtime.TZ)
    dt = dt.astimezone(timezone.utc)
    current = at or now()
    if dt < current + MIN_LEAD:
        raise ValidationError(
            "Der Zeitpunkt muss mindestens 5 Minuten in der Zukunft liegen.", field="at"
        )
    if dt > current + MAX_LEAD:
        raise ValidationError(
            "Ein Update lässt sich höchstens 14 Tage im Voraus planen.", field="at"
        )
    return dt


def active_row(db: Session) -> AppUpdate | None:
    return db.execute(
        select(AppUpdate)
        .where(AppUpdate.status.in_(ACTIVE_STATUSES))
        .order_by(AppUpdate.requested_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def ensure_idle(db: Session) -> None:
    """409 ``UPDATE_IN_PROGRESS``: offener Auftrag oder unübernommene request.json."""
    if active_row(db) is not None or request_pending():
        raise AppError(409, "UPDATE_IN_PROGRESS", MSG_IN_PROGRESS)


def check_target(rel: Releases, target: str) -> dict:
    """Ziel gegen ``releases.json`` prüfen (nur für die Anzeige; maßgeblich ist der Host)."""
    if rel.pinned:
        raise AppError(
            409,
            "UPDATE_PINNED",
            f"Diese Instanz ist auf {rel.pinned} festgesetzt. Aufheben nur auf dem Server.",
        )
    item = rel.find(target)
    if item is None:
        raise AppError(
            422,
            "UPDATE_TARGET_UNKNOWN",
            f"{target} steht nicht in der Liste der möglichen Versionen.",
            field="target",
        )
    if item["allowed"]:
        return item
    if item["step_required"]:
        raise AppError(
            409,
            "UPDATE_STEP_REQUIRED",
            f"Für {target} ist ein Zwischenstopp nötig: erst {item['step_required']}.",
            field="target",
        )
    if item["blocked_reason"] == "pinned":
        raise AppError(
            409,
            "UPDATE_PINNED",
            "Diese Instanz ist festgesetzt. Aufheben nur auf dem Server.",
        )
    raise AppError(
        422,
        "UPDATE_TARGET_UNKNOWN",
        f"{target} ist auf dieser Instanz nicht erlaubt"
        + (f" ({item['blocked_reason']})." if item["blocked_reason"] else "."),
        field="target",
    )


# --- Banner -------------------------------------------------------------------


BANNER_KEYS = ("maintenance_banner_text", "maintenance_banner_start", "maintenance_banner_end")


def banner_text_for(row: AppUpdate) -> str:
    version = plain_version(row.target_version)
    if row.scheduled_for is None:
        return f"Update auf {version} läuft, kurze Unterbrechung."
    local = localtime.to_local(row.scheduled_for)
    return (
        f"Update auf {version} am {local.strftime('%d.%m.%Y')} um "
        f"{local.strftime('%H:%M')} Uhr, kurze Unterbrechung."
    )


def _set_banner(db: Session, row: AppUpdate, actor_user_id: int | None) -> None:
    text_value = banner_text_for(row)
    start = now()
    end = (row.scheduled_for or start) + BANNER_TAIL
    settings_repo.set_value(db, "maintenance_banner_text", text_value, actor_user_id=actor_user_id)
    settings_repo.set_value(
        db, "maintenance_banner_start", start.isoformat(), actor_user_id=actor_user_id
    )
    settings_repo.set_value(
        db, "maintenance_banner_end", end.isoformat(), actor_user_id=actor_user_id
    )
    row.banner_text = text_value


def _clear_banner(db: Session, row: AppUpdate) -> bool:
    """Banner abräumen, wenn er noch genau der dieses Auftrags ist."""
    if not row.banner_text:
        return False
    current = (settings_repo.get_scalar(db, "maintenance_banner_text", "") or "").strip()
    if current != row.banner_text:
        return False
    for key in BANNER_KEYS:
        settings_repo.set_value(db, key, "")
    return True


# --- Audit und Benachrichtigung -----------------------------------------------


@dataclass
class Event:
    """Mail an alle Admins: ``scheduled``, ``started`` oder ``result``."""

    kind: str
    update_id: int


def _audit(
    db: Session,
    action: str,
    row: AppUpdate,
    *,
    actor_user_id: int | None = None,
    request=None,
    extra: dict | None = None,
) -> None:
    payload: dict[str, Any] = {
        "from": row.from_version,
        "to": row.target_version,
        "request_id": row.request_id,
    }
    if row.host_message:
        payload["message"] = row.host_message
    if extra:
        payload.update(extra)
    audit.write(
        db,
        action=action,
        actor_user_id=actor_user_id,
        target_type="app_update",
        target_id=row.id,
        payload=payload,
        request=request,
    )


def _user_email(db: Session, user_id: int | None) -> str | None:
    if user_id is None:
        return None
    user = db.get(User, user_id)
    return user.email if user is not None else None


def _hand_over(db: Session, row: AppUpdate) -> None:
    """``request.json`` schreiben und die Zeile auf ``queued`` setzen (ohne Commit)."""
    write_request(row, _user_email(db, row.requested_by_user_id))
    row.status = "queued"
    row.queued_at = now()
    row.updated_at = now()


def create(
    db: Session,
    *,
    user: User,
    target: str,
    scheduled_for: datetime | None,
    banner: bool,
    rel: Releases,
    request=None,
) -> tuple[AppUpdate, list[Event]]:
    """Auftrag anlegen (sofort: ``queued`` + request.json; geplant: ``scheduled``).

    Kein Commit; bei einem Fehler beim Schreiben bleibt nichts liegen, weil
    die Zeile erst danach committet wird.
    """
    row_uuid = uuid_mod.uuid4()
    row = AppUpdate(
        uuid=row_uuid,
        request_id=str(row_uuid),
        kind="manual",
        target_version=target,
        from_version=rel.current,
        requested_by_user_id=user.id,
        requested_at=now(),
        scheduled_for=scheduled_for,
        status="queued" if scheduled_for is None else "scheduled",
        updated_at=now(),
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise AppError(409, "UPDATE_IN_PROGRESS", MSG_IN_PROGRESS)
    if banner:
        _set_banner(db, row, user.id)
    _audit(
        db,
        "update.requested",
        row,
        actor_user_id=user.id,
        request=request,
        extra={"when": "now" if scheduled_for is None else "at"},
    )
    events: list[Event] = []
    if scheduled_for is None:
        _hand_over(db, row)
        _audit(db, "update.started", row, actor_user_id=user.id, request=request)
        events.append(Event("started", row.id))
    else:
        _audit(
            db,
            "update.scheduled",
            row,
            actor_user_id=user.id,
            request=request,
            extra={"scheduled_for": scheduled_for.isoformat()},
        )
        events.append(Event("scheduled", row.id))
    return row, events


def cancel(db: Session, row: AppUpdate, *, actor_user_id: int | None, request=None) -> list[Event]:
    """Geplanten Auftrag abbrechen (nur ``scheduled``); kein Commit."""
    if row.status != "scheduled":
        raise AppError(
            409,
            "UPDATE_NOT_CANCELLABLE",
            "Abbrechen geht nur, solange das Update noch geplant ist.",
        )
    row.status = "cancelled"
    row.host_message = "Vor dem Start abgebrochen."
    row.finished_at = now()
    row.updated_at = now()
    _clear_banner(db, row)
    _audit(
        db,
        "update.cancelled",
        row,
        actor_user_id=actor_user_id,
        request=request,
        extra={"reason": "user"},
    )
    return [Event("result", row.id)]


# --- Zeitplan (automatische Updates) -----------------------------------------

AUTO_SCOPES = ("patch", "all")
AUTO_MAX_AGE_DAYS = 30
TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
# Das Banner eines automatisch geplanten Updates erscheint erst so lange vor
# dem Termin, damit ein Sonntagstermin nicht die ganze Woche oben steht.
AUTO_BANNER_LEAD = timedelta(hours=24)
# Ergebnisse, nach denen der Zeitplan eine Version nicht noch einmal plant.
SKIP_STATUSES = ("failed", "rolled_back", "rejected", "cancelled")
# Abbrüche ohne Überspringen: Die Version wird beim nächsten Takt neu geplant.
PLAN_DISABLED = "Automatik ausgeschaltet; nicht gestartet."
PLAN_RESCHEDULED = "Zeitplan geändert; wird neu geplant."
PLAN_MISSED = "Termin verpasst (App war nicht erreichbar); wird neu geplant."
NOT_SKIPPING = (PLAN_DISABLED, PLAN_RESCHEDULED, PLAN_MISSED)


@dataclass(frozen=True)
class AutoConfig:
    enabled: bool
    days: tuple[int, ...]
    time: str
    scope: str
    min_age_days: int

    def as_dict(self) -> dict:
        return {
            "enabled": self.enabled,
            "days": list(self.days),
            "time": self.time,
            "scope": self.scope,
            "min_age_days": self.min_age_days,
        }


def _default(key: str) -> Any:
    return settings_repo.DEFAULTS[key]


def validate_auto(raw: dict) -> AutoConfig:
    """Eingaben der Karte prüfen; ``ValidationError`` mit dem Feld."""
    days = raw.get("days")
    if not isinstance(days, (list, tuple)) or not days:
        raise ValidationError("Bitte mindestens einen Wochentag wählen.", field="days")
    if any(not isinstance(d, int) or isinstance(d, bool) or not 0 <= d <= 6 for d in days):
        raise ValidationError("Wochentage sind 0 (Montag) bis 6 (Sonntag).", field="days")
    clock = str(raw.get("time") or "").strip()
    if not TIME_RE.fullmatch(clock):
        raise ValidationError("Bitte eine Uhrzeit wie 16:00 angeben.", field="time")
    scope = raw.get("scope")
    if scope not in AUTO_SCOPES:
        raise ValidationError("Unbekannter Umfang.", field="scope")
    age = raw.get("min_age_days")
    if not isinstance(age, int) or isinstance(age, bool) or not 0 <= age <= AUTO_MAX_AGE_DAYS:
        raise ValidationError(
            f"Die Reifezeit muss zwischen 0 und {AUTO_MAX_AGE_DAYS} Tagen liegen.",
            field="min_age_days",
        )
    return AutoConfig(
        enabled=bool(raw.get("enabled")),
        days=tuple(sorted(set(days))),
        time=clock,
        scope=scope,
        min_age_days=age,
    )


def auto_config(db: Session) -> AutoConfig:
    """Gespeicherter Zeitplan; kaputte Werte fallen auf die Vorgaben zurück."""
    raw = {
        "enabled": settings_repo.get_scalar(db, "auto_update_enabled", False),
        "days": settings_repo.get_scalar(db, "auto_update_days", _default("auto_update_days")),
        "time": settings_repo.get_scalar(db, "auto_update_time", _default("auto_update_time")),
        "scope": settings_repo.get_scalar(db, "auto_update_scope", _default("auto_update_scope")),
        "min_age_days": settings_repo.get_scalar(
            db, "auto_update_min_age_days", _default("auto_update_min_age_days")
        ),
    }
    try:
        return validate_auto(raw)
    except ValidationError:
        log.warning("Zeitplan für Updates ungültig gespeichert, Automatik gilt als aus.")
        return validate_auto({
            "enabled": False,
            "days": _default("auto_update_days"),
            "time": _default("auto_update_time"),
            "scope": _default("auto_update_scope"),
            "min_age_days": _default("auto_update_min_age_days"),
        })


def next_slot(cfg: AutoConfig, at: datetime) -> datetime | None:
    """Nächster gewählter Wochentag zur gewählten Uhrzeit (Ortszeit), in UTC.

    Mindestens ``MIN_LEAD`` nach ``at``. Zählt die Uhrzeit der Wanduhr, auch
    über die Zeitumstellung.
    """
    earliest = at + MIN_LEAD
    hour, minute = (int(x) for x in cfg.time.split(":"))
    first = localtime.to_local(earliest).date()
    for offset in range(8):
        day = first + timedelta(days=offset)
        if day.weekday() not in cfg.days:
            continue
        slot = datetime.combine(day, time(hour, minute), tzinfo=localtime.TZ).astimezone(timezone.utc)
        if slot >= earliest:
            return slot
    return None


def skipped_tags(db: Session) -> dict[str, dict]:
    """Versionen, die der Zeitplan nicht noch einmal plant (Pause nach Fehlschlag)."""
    rows = db.execute(
        select(AppUpdate)
        .where(AppUpdate.kind.in_(("plan", "auto")), AppUpdate.status.in_(SKIP_STATUSES))
        .order_by(AppUpdate.requested_at)
    ).scalars().all()
    out: dict[str, dict] = {}
    for row in rows:
        if row.status == "cancelled" and row.host_message in NOT_SKIPPING:
            continue
        out[row.target_version] = {
            "tag": row.target_version,
            "status": row.status,
            "at": row.finished_at or row.updated_at,
        }
    return out


def _mature_at(item: dict, cfg: AutoConfig) -> datetime | None:
    released = _parse_iso(item.get("date"))
    if released is None:
        return None
    return released + timedelta(days=cfg.min_age_days)


def auto_candidate(
    db: Session, rel: Releases, cfg: AutoConfig, slot: datetime
) -> tuple[dict | None, str, datetime | None]:
    """Was beim Termin ``slot`` käme: ``(release, grund, reif_ab)``.

    Grund: ``ok``, ``nothing`` (nichts Passendes), ``maturing`` (reift noch,
    ``reif_ab`` sagt bis wann) oder ``current_unknown``.
    """
    current = parse_tag(rel.current)
    if current is None:
        return None, "current_unknown", None
    # Nach einem Update kann releases.json kurz noch den alten Stand nennen:
    # die laufende Version zählt mit, damit nichts doppelt geplant wird.
    from ..version import APP_VERSION

    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)(?:-rc(\d+))?$", APP_VERSION or "")
    if m:
        running = (int(m.group(1)), int(m.group(2)), int(m.group(3)),
                   int(m.group(4)) if m.group(4) else 10**9)
        current = max(current, running)
    skipped = skipped_tags(db)
    waiting: list[datetime] = []
    for item in sorted(rel.releases, key=lambda r: parse_tag(r["tag"]) or (0,), reverse=True):
        tag = parse_tag(item["tag"])
        if not item["allowed"] or tag is None or tag <= current:
            continue
        if cfg.scope == "patch" and (item["prerelease"] or tag[:2] != current[:2]):
            continue
        if item["tag"] in skipped:
            continue
        mature = _mature_at(item, cfg)
        if mature is None and cfg.min_age_days > 0:
            continue  # ohne Datum keine Reifezeit: nie automatisch
        if mature is not None and mature > slot:
            waiting.append(mature)
            continue
        return item, "ok", None
    if waiting:
        return None, "maturing", min(waiting)
    return None, "nothing", None


def _open_plan_row(db: Session) -> AppUpdate | None:
    return db.execute(
        select(AppUpdate)
        .where(AppUpdate.kind == "plan", AppUpdate.status == "scheduled")
        .with_for_update()
    ).scalar_one_or_none()


def plan_auto(db: Session, at: datetime) -> list[Event]:
    """Takt-Schritt: reifes Release für den nächsten Termin einplanen."""
    cfg = auto_config(db)
    if not cfg.enabled or active_row(db) is not None or request_pending():
        return []
    rel = load_releases()
    if rel is None:
        return []
    slot = next_slot(cfg, at)
    if slot is None:
        return []
    item, _reason, _mature = auto_candidate(db, rel, cfg, slot)
    if item is None:
        return []
    row_uuid = uuid_mod.uuid4()
    row = AppUpdate(
        uuid=row_uuid,
        request_id=str(row_uuid),
        kind="plan",
        target_version=item["tag"],
        from_version=rel.current,
        requested_by_user_id=None,
        requested_at=at,
        scheduled_for=slot,
        status="scheduled",
        updated_at=at,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        return []
    _audit(db, "update.requested", row, extra={"when": "at", "via": "zeitplan"})
    _audit(db, "update.scheduled", row,
           extra={"scheduled_for": slot.isoformat(), "via": "zeitplan"})
    db.commit()
    return [Event("scheduled", row.id)]


def _plan_banners(db: Session, at: datetime) -> None:
    """Banner automatisch geplanter Updates ab 24 Stunden vor dem Termin setzen."""
    rows = db.execute(
        select(AppUpdate)
        .where(
            AppUpdate.kind == "plan",
            AppUpdate.status == "scheduled",
            AppUpdate.banner_text.is_(None),
            AppUpdate.scheduled_for <= at + AUTO_BANNER_LEAD,
        )
        .with_for_update(skip_locked=True)
    ).scalars().all()
    for row in rows:
        _set_banner(db, row, None)
        row.updated_at = at
        db.commit()


def _withdraw_plan(db: Session, message: str, *, actor_user_id: int | None, request=None) -> list[Event]:
    """Offenen Zeitplan-Auftrag zurücknehmen, ohne die Version zu überspringen."""
    row = _open_plan_row(db)
    if row is None:
        return []
    row.status = "cancelled"
    row.host_message = message
    row.finished_at = now()
    row.updated_at = now()
    _clear_banner(db, row)
    _audit(db, "update.cancelled", row, actor_user_id=actor_user_id, request=request,
           extra={"reason": "disabled" if message == PLAN_DISABLED else "rescheduled"})
    return [Event("result", row.id)]


def save_auto(db: Session, cfg: AutoConfig, *, actor_user_id: int, request=None) -> list[Event]:
    """Zeitplan speichern (ohne Commit). Ein offener Zeitplan-Auftrag wird bei
    jeder Änderung zurückgenommen; der nächste Takt plant neu."""
    old = auto_config(db)
    settings_repo.set_value(db, "auto_update_enabled", cfg.enabled, actor_user_id=actor_user_id)
    settings_repo.set_value(db, "auto_update_days", list(cfg.days), actor_user_id=actor_user_id)
    settings_repo.set_value(db, "auto_update_time", cfg.time, actor_user_id=actor_user_id)
    settings_repo.set_value(db, "auto_update_scope", cfg.scope, actor_user_id=actor_user_id)
    settings_repo.set_value(
        db, "auto_update_min_age_days", cfg.min_age_days, actor_user_id=actor_user_id
    )
    audit.write(
        db,
        action="updates.auto.updated",
        actor_user_id=actor_user_id,
        target_type="app_settings",
        target_id=None,
        payload={"old": old.as_dict(), "new": cfg.as_dict()},
        request=request,
    )
    if old == cfg:
        return []
    message = PLAN_DISABLED if not cfg.enabled else PLAN_RESCHEDULED
    return _withdraw_plan(db, message, actor_user_id=actor_user_id, request=request)


def auto_overview(db: Session, rel: Releases | None, at: datetime) -> dict:
    """Block ``auto`` für ``GET /api/v1/admin/updates``."""
    cfg = auto_config(db)
    out: dict[str, Any] = {
        **cfg.as_dict(),
        "available": rel is not None,
        "next_slot": None,
        "next_target": None,
        "waiting": "disabled" if not cfg.enabled else None,
        "mature_at": None,
        "skipped": sorted(skipped_tags(db).values(), key=lambda x: x["at"], reverse=True)[:10],
    }
    if rel is None:
        out["waiting"] = "updater_missing"
        return out
    slot = next_slot(cfg, at)
    out["next_slot"] = slot
    if not cfg.enabled or slot is None:
        return out
    item, reason, mature = auto_candidate(db, rel, cfg, slot)
    out["next_target"] = item["tag"] if item else None
    out["waiting"] = None if item else reason
    out["mature_at"] = mature
    return out


# --- Tick ---------------------------------------------------------------------


def _dispatch_due(db: Session, at: datetime) -> list[Event]:
    """Fällige geplante Aufträge übergeben bzw. nach 30 min Nachlauf abbrechen."""
    events: list[Event] = []
    rows = db.execute(
        select(AppUpdate)
        .where(AppUpdate.status == "scheduled", AppUpdate.scheduled_for <= at)
        .order_by(AppUpdate.scheduled_for)
        .with_for_update(skip_locked=True)
    ).scalars().all()
    for row in rows:
        if at - row.scheduled_for > CATCH_UP:
            row.status = "cancelled"
            row.host_message = (
                PLAN_MISSED if row.kind == "plan" else
                "Nicht gestartet: Der Termin lag mehr als 30 Minuten zurück "
                "(App oder Update-Dienst war nicht erreichbar). Bitte neu planen."
            )
            row.finished_at = at
            row.updated_at = at
            _clear_banner(db, row)
            _audit(db, "update.cancelled", row, extra={"reason": "missed"})
            db.commit()
            events.append(Event("result", row.id))
            continue
        if load_releases() is None or request_pending():
            # Dienst fehlt oder ist belegt: beim nächsten Tick erneut versuchen.
            continue
        try:
            _hand_over(db, row)
        except AppError as exc:
            log.warning("Update %s: Übergabe gescheitert: %s", row.request_id, exc.detail)
            db.rollback()
            continue
        _audit(db, "update.started", row, actor_user_id=row.requested_by_user_id)
        db.commit()
        events.append(Event("started", row.id))
    return events


def sync_status(db: Session) -> list[Event]:
    """``status.json`` in die passende Zeile übertragen (Endergebnis genau einmal)."""
    st = read_status()
    if st is None:
        return []
    rid = st.get("request_id")
    state = st.get("state")
    if not isinstance(rid, str) or not REQUEST_ID_RE.fullmatch(rid) or state not in HOST_STATES:
        return []
    # Erst ohne Sperre nachsehen: Ein schon gebuchtes Ergebnis (der Normalfall
    # bei jedem Tick) soll keine Zeilensperre halten.
    status_now = db.execute(
        select(AppUpdate.status).where(AppUpdate.request_id == rid)
    ).scalar_one_or_none()
    if status_now in FINAL_STATUSES:
        db.rollback()
        return []
    row = db.execute(
        select(AppUpdate).where(AppUpdate.request_id == rid).with_for_update()
    ).scalar_one_or_none()
    if row is None:
        if not rid.startswith("auto-") or not valid_tag(st.get("to")):
            db.rollback()
            return []
        row = AppUpdate(
            uuid=uuid_mod.uuid4(),
            request_id=rid,
            kind="auto",
            target_version=st["to"],
            from_version=_short(st.get("from"), 40),
            requested_by_user_id=None,
            requested_at=_parse_iso(st.get("updated_at")) or now(),
            status="queued",
            updated_at=now(),
        )
        db.add(row)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            return []
    if row.status in FINAL_STATUSES:
        db.rollback()
        return []
    new_status = HOST_STATES[state]
    fields = {
        "host_state": state,
        "host_step": _short(st.get("step"), 200),
        "host_message": _short(st.get("message"), 2000),
        "backup_path": _short(st.get("backup"), 500) or row.backup_path,
    }
    if row.status == new_status and all(getattr(row, k) == v for k, v in fields.items()):
        db.rollback()
        return []
    for key, value in fields.items():
        setattr(row, key, value)
    if not row.from_version:
        row.from_version = _short(st.get("from"), 40)
    row.updated_at = now()
    events: list[Event] = []
    if new_status == "running":
        if row.status != "running" and row.kind == "auto":
            # Aufträge aus der App sind schon bei der Übergabe „gestartet“.
            _audit(db, "update.started", row)
        row.status = "running"
    else:
        row.status = new_status
        row.finished_at = now()
        _clear_banner(db, row)
        _audit(db, f"update.{new_status}", row)
        events.append(Event("result", row.id))
    db.commit()
    return events


def _expire_stale(db: Session, at: datetime) -> list[Event]:
    """Offene Aufträge ohne Rückmeldung seit 6 Stunden als gescheitert buchen."""
    events: list[Event] = []
    rows = db.execute(
        select(AppUpdate)
        .where(
            AppUpdate.status.in_(("queued", "running")),
            AppUpdate.updated_at < at - STALE_AFTER,
        )
        .with_for_update(skip_locked=True)
    ).scalars().all()
    for row in rows:
        _remove_own_request(row)
        row.status = "failed"
        row.host_message = (
            "Keine Rückmeldung des Update-Dienstes seit 6 Stunden. Bitte auf dem "
            "Server nachsehen (Status des Update-Dienstes, /healthz)."
        )
        row.finished_at = at
        row.updated_at = at
        _clear_banner(db, row)
        _audit(db, "update.failed", row, extra={"reason": "stale"})
        db.commit()
        events.append(Event("result", row.id))
    return events


def run_once(db: Session, at: datetime | None = None) -> list[Event]:
    """Ein Tick: Status übernehmen, Hänger abräumen, Fälliges übergeben."""
    if not is_enabled(db):
        return []
    at = at or now()
    events = sync_status(db)
    events += _expire_stale(db, at)
    events += plan_auto(db, at)
    _plan_banners(db, at)
    events += _dispatch_due(db, at)
    # Übersprungene Zeilen (Dienst belegt) nicht gesperrt lassen.
    db.commit()
    return events


async def tick() -> list[Event]:
    """Job ``updates_tick`` (jede Minute und einmal beim Start)."""
    from ..db import SessionLocal, engine

    events: list[Event] = []
    with engine.connect() as lock_conn:
        locked = lock_conn.execute(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY}
        ).scalar()
        lock_conn.commit()
        if not locked:
            return events
        try:
            with SessionLocal() as db:
                events = run_once(db)
        except Exception:  # noqa: BLE001 — der Job darf den Scheduler nicht stoppen
            log.exception("Update-Tick fehlgeschlagen")
        finally:
            lock_conn.execute(
                text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY}
            )
            lock_conn.commit()
    await send_events(events)
    return events


# --- Mail an alle Admins ------------------------------------------------------


def admin_recipients(db: Session) -> list[str]:
    rows = db.execute(
        select(User.email).where(
            User.role == "superadmin",
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            User.is_system.is_(False),
            User.email.is_not(None),
        )
    ).all()
    return [r[0] for r in rows if r[0]]


RESULT_SUBJECTS = {
    "succeeded": "erfolgreich",
    "failed": "fehlgeschlagen",
    "rolled_back": "zurückgenommen",
    "rejected": "abgelehnt",
    "cancelled": "abgebrochen",
}


def _display_name(user: User | None) -> str | None:
    if user is None:
        return None
    name = " ".join(p for p in (user.first_name, user.last_name) if p).strip()
    return f"{name} ({user.email})" if name and user.email else (name or user.email)


def render_mail(db: Session, row: AppUpdate, kind: str) -> tuple[str, str, str]:
    """Betreff, HTML und Text der Mail an die Admins."""
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    version = plain_version(row.target_version)
    if kind == "scheduled":
        subject = f"{app_name}: Update auf {version} geplant"
    elif kind == "started":
        subject = f"{app_name}: Update auf {version} gestartet"
    else:
        subject = f"{app_name}: Update auf {version} {RESULT_SUBJECTS.get(row.status, row.status)}"
    requester = _display_name(db.get(User, row.requested_by_user_id)) if row.requested_by_user_id else None
    facts: list[tuple[str, str]] = [
        ("Ausgelöst von", requester or {
            "auto": "Update-Dienst (automatisch)",
            "plan": "Zeitplan (automatisch)",
        }.get(row.kind, "–")),
        ("Ziel", row.target_version),
        ("Bisher", row.from_version or "–"),
    ]
    if row.scheduled_for is not None:
        facts.append(("Geplant für", localtime.fmt_datetime(row.scheduled_for)))
    else:
        facts.append(("Angefordert", localtime.fmt_datetime(row.requested_at)))
    if kind == "result":
        facts.append(("Ergebnis", RESULT_SUBJECTS.get(row.status, row.status)))
        if row.finished_at is not None:
            facts.append(("Ende", localtime.fmt_datetime(row.finished_at)))
        if row.backup_path:
            facts.append(("Sicherung", row.backup_path))
    share_host = settings_repo.get_scalar(db, "share_host", "") or ""
    ctx = {
        "subject": subject,
        "app_name": app_name,
        "kind": kind,
        "status": row.status,
        "facts": facts,
        "message": row.host_message if kind == "result" else None,
        "admin_url": f"https://{share_host}/admin/wartung#updates" if share_host else None,
    }
    env = mail._mail_templates.env
    html = env.get_template("mail/update.html").render(**ctx)
    body_text = env.get_template("mail/update.txt").render(**ctx)
    return subject, html, body_text


async def send_events(events: list[Event]) -> None:
    """Mails zu den Ereignissen verschicken; Fehler nur ins Log."""
    if not events:
        return
    from ..db import SessionLocal

    with SessionLocal() as db:
        if not mail.is_configured(mail.load_settings(db)):
            return
        recipients = admin_recipients(db)
        for event in events:
            row = db.get(AppUpdate, event.update_id)
            if row is None:
                continue
            subject, html, body_text = render_mail(db, row, event.kind)
            for address in recipients:
                try:
                    await mail.send(
                        db,
                        subject=subject,
                        recipients=[address],
                        body_html=html,
                        body_text=body_text,
                        kind="system",
                    )
                except Exception as exc:  # noqa: BLE001 — eine Adresse stoppt nichts
                    log.warning("Update-Mail an %s fehlgeschlagen: %s", address, exc)


# --- Ausgabe ------------------------------------------------------------------


def row_out(db: Session, row: AppUpdate, *, with_log: bool = False) -> dict:
    requester = db.get(User, row.requested_by_user_id) if row.requested_by_user_id else None
    out = {
        "uuid": str(row.uuid),
        "request_id": row.request_id,
        "kind": row.kind,
        "target_version": row.target_version,
        "from_version": row.from_version,
        "requested_by": _display_name(requester),
        "requested_at": row.requested_at,
        "scheduled_for": row.scheduled_for,
        "status": row.status,
        "host_state": row.host_state,
        "host_step": row.host_step,
        "host_message": row.host_message,
        "backup_path": row.backup_path,
        "finished_at": row.finished_at,
        "cancellable": row.status == "scheduled",
        "log_tail": None,
    }
    if with_log:
        st = read_status()
        if st and st.get("request_id") == row.request_id and isinstance(st.get("log_tail"), str):
            out["log_tail"] = st["log_tail"][-LOG_TAIL_MAX:]
    return out


def history(db: Session, limit: int = HISTORY_LIMIT) -> list[AppUpdate]:
    return list(
        db.execute(
            select(AppUpdate).order_by(AppUpdate.requested_at.desc(), AppUpdate.id.desc()).limit(limit)
        ).scalars()
    )


def find(db: Session, value: str, *, lock: bool = False) -> AppUpdate | None:
    try:
        key = uuid_mod.UUID(value)
    except (ValueError, TypeError):
        return None
    query = select(AppUpdate).where(AppUpdate.uuid == key)
    if lock:
        query = query.with_for_update()
    return db.execute(query).scalar_one_or_none()


def overview(db: Session, user: User, *, mfa_ready: bool) -> dict:
    from ..version import APP_VERSION, git_commit

    rel = load_releases()
    active = active_row(db)
    has_right = user.role == "superadmin"
    out: dict[str, Any] = {
        "running_version": APP_VERSION,
        "commit": git_commit(),
        "updater": rel is not None,
        "targets": [],
        "active": row_out(db, active) if active else None,
        "history": [row_out(db, r) for r in history(db)],
        "has_update_right": has_right,
        "mfa_ready": mfa_ready,
        "can_update": has_right and mfa_ready,
        "request_pending": request_pending(),
        "auto": auto_overview(db, rel, now()),
    }
    if rel is not None:
        age = None
        if rel.generated_at is not None:
            age = max(0, int((now() - rel.generated_at).total_seconds() // 60))
        out.update(
            instance=rel.instance,
            channel=rel.channel,
            pinned=rel.pinned,
            current=rel.current,
            generated_at=rel.generated_at,
            age_minutes=age,
            targets=rel.releases,
        )
    return out

