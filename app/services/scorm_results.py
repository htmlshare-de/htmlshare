"""SCORM-Stände je Code und Lerneinheit.

Die Code-Zeile (``share_responses``) bleibt die Identität des Kindes; je
Lerneinheit liegt der vollständige, flache ``cmi``-Datensatz in
``scorm_attempts``. Beim Speichern werden Status, Erfolg, Punkte und Zeit
abgeleitet und der Gesamtwert in die Code-Zeile geschrieben:

- ``score`` = Durchschnitt von ``score_scaled`` der Einheiten mit Punktzahl,
  ``score_max = 1``
- ``submitted_at`` = Zeitpunkt, an dem alle Einheiten abgeschlossen sind
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..exceptions import AppError, ValidationError
from ..models import ScormAttempt, ShareResponse
from . import scorm

MAX_CMI_BYTES = 256 * 1024
MAX_CMI_KEYS = 5000
MAX_KEY_LEN = 255

_COMPLETED = {"completed", "passed"}


# --- Eingabe prüfen ---------------------------------------------------------

def clean_cmi(raw: object) -> dict:
    """Flachen Datensatz prüfen: nur ``cmi.*``-Schlüssel und einfache Werte."""
    if not isinstance(raw, dict):
        raise ValidationError("Erwartet wird {\"cmi\": {…}}.", field="cmi")
    if len(raw) > MAX_CMI_KEYS:
        raise AppError(413, "STATE_TOO_LARGE", "Der Stand ist zu groß und kann nicht gespeichert werden.")
    out: dict = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not key.startswith("cmi.") or len(key) > MAX_KEY_LEN:
            continue
        if re.search(r"(^|\.)session_time$", key):
            continue
        if value is None or isinstance(value, (str, int, float, bool)):
            out[key] = value
    size = len(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    if size > MAX_CMI_BYTES:
        raise AppError(413, "STATE_TOO_LARGE", "Der Stand ist zu groß und kann nicht gespeichert werden.")
    return out


# --- Ableiten ---------------------------------------------------------------

def _num(value: object) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


_ISO_DURATION = re.compile(
    r"^P(?:(?P<y>\d+(?:\.\d+)?)Y)?(?:(?P<mo>\d+(?:\.\d+)?)M)?(?:(?P<d>\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(?P<h>\d+(?:\.\d+)?)H)?(?:(?P<mi>\d+(?:\.\d+)?)M)?(?:(?P<s>\d+(?:\.\d+)?)S)?)?$"
)


def parse_duration(value: object) -> int | None:
    """``HHHH:MM:SS.SS`` (1.2) oder ISO 8601 ``PT1H2M3S`` (2004) → Sekunden."""
    if not isinstance(value, str) or not value.strip():
        return None
    v = value.strip()
    if ":" in v:
        parts = v.split(":")
        if len(parts) != 3:
            return None
        try:
            h, m, s = int(parts[0]), int(parts[1]), float(parts[2])
        except ValueError:
            return None
        return int(h * 3600 + m * 60 + s)
    match = _ISO_DURATION.match(v)
    if not match or v in ("P", "PT"):
        return None
    f = {k: float(x) if x else 0.0 for k, x in match.groupdict().items()}
    total = f["y"] * 365 * 86400 + f["mo"] * 30 * 86400 + f["d"] * 86400
    total += f["h"] * 3600 + f["mi"] * 60 + f["s"]
    return int(total)


def summarize(standard: str, cmi: dict) -> dict:
    """Übersichtsfelder aus dem flachen Datensatz."""
    if str(standard).startswith("2004"):
        completion = cmi.get("cmi.completion_status") or None
        success = cmi.get("cmi.success_status") or None
        raw = _num(cmi.get("cmi.score.raw"))
        mx = _num(cmi.get("cmi.score.max"))
        scaled = _num(cmi.get("cmi.score.scaled"))
        if scaled is None and raw is not None and mx:
            scaled = raw / mx
        total = parse_duration(cmi.get("cmi.total_time"))
    else:
        status = str(cmi.get("cmi.core.lesson_status") or "")
        completion = {
            "passed": "completed",
            "completed": "completed",
            "failed": "completed",
            "incomplete": "incomplete",
            "browsed": "incomplete",
            "not attempted": "not attempted",
        }.get(status)
        success = status if status in ("passed", "failed") else None
        raw = _num(cmi.get("cmi.core.score.raw"))
        mx = _num(cmi.get("cmi.core.score.max"))
        scaled = None
        if raw is not None:
            if mx:
                scaled = raw / mx
            elif 0 <= raw <= 100:
                scaled = raw / 100
        total = parse_duration(cmi.get("cmi.core.total_time"))
    if scaled is not None:
        scaled = max(-1.0, min(1.0, scaled))
    return {
        "completion": str(completion)[:20] if completion else None,
        "success": str(success)[:10] if success else None,
        "score_scaled": scaled,
        "score_raw": raw,
        "score_max": mx,
        "total_time_s": total,
    }


def is_done(attempt: ScormAttempt) -> bool:
    return attempt.completion == "completed" or attempt.success == "passed"


# --- Lesen und Schreiben ----------------------------------------------------

def attempts(db: Session, response_id: int) -> list[ScormAttempt]:
    return list(
        db.execute(
            select(ScormAttempt).where(ScormAttempt.response_id == response_id)
        ).scalars()
    )


def find(db: Session, response_id: int, sco_key: str) -> ScormAttempt | None:
    return db.execute(
        select(ScormAttempt).where(
            ScormAttempt.response_id == response_id, ScormAttempt.sco_key == sco_key
        )
    ).scalar_one_or_none()


def save(
    db: Session,
    row: ShareResponse,
    *,
    sco_key: str,
    cmi: dict,
    page_version: int,
    manifest: dict,
) -> ScormAttempt:
    """Datensatz einer Einheit ersetzen und den Gesamtwert neu berechnen."""
    now = datetime.now(timezone.utc)
    attempt = find(db, row.id, sco_key)
    if attempt is None:
        attempt = ScormAttempt(response_id=row.id, sco_key=sco_key, page_version=page_version)
        db.add(attempt)
    summary = summarize(manifest.get("standard") or "1.2", cmi)
    attempt.cmi = cmi
    attempt.page_version = page_version
    attempt.size_bytes = len(json.dumps(cmi, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    attempt.updated_at = now
    for key, value in summary.items():
        setattr(attempt, key, value)
    db.flush()
    _update_total(db, row, manifest, page_version, now)
    return attempt


def _update_total(
    db: Session, row: ShareResponse, manifest: dict, page_version: int, now: datetime
) -> None:
    keys = [u["key"] for u in scorm.launchable(manifest)]
    current = {
        a.sco_key: a
        for a in attempts(db, row.id)
        if a.page_version == page_version and a.sco_key in keys
    }
    scores = [a.score_scaled for a in current.values() if a.score_scaled is not None]
    row.score = sum(scores) / len(scores) if scores else None
    row.score_max = 1.0 if scores else None
    all_done = bool(keys) and all(k in current and is_done(current[k]) for k in keys)
    if all_done and row.submitted_at is None:
        row.submitted_at = now
    elif not all_done:
        row.submitted_at = None
    row.page_version = page_version
    row.size_bytes = sum(a.size_bytes for a in current.values())
    row.updated_at = now


def overview(db: Session, row: ShareResponse, page_version: int) -> dict[str, dict]:
    """Je Einheit der aktuellen Version: Status, Erfolg, Punkte (fürs Inhaltsverzeichnis)."""
    out: dict[str, dict] = {}
    for a in attempts(db, row.id):
        if a.page_version != page_version:
            continue
        out[a.sco_key] = {
            "completion": a.completion,
            "success": a.success,
            "score_scaled": a.score_scaled,
        }
    return out


# --- Sicht der Lehrkraft (Etappe 3) -----------------------------------------

MAX_INTERACTIONS = 500


def interactions(standard: str, cmi: dict) -> list[dict]:
    """Einzelantworten (``cmi.interactions.N.*``) in Reihenfolge."""
    is2004 = str(standard).startswith("2004")
    by_index: dict[int, dict] = {}
    pattern = re.compile(r"^cmi\.interactions\.(\d+)\.(.+)$")
    for key, value in cmi.items():
        m = pattern.match(key)
        if not m:
            continue
        idx = int(m.group(1))
        if idx >= MAX_INTERACTIONS:
            continue
        by_index.setdefault(idx, {})[m.group(2)] = value
    out: list[dict] = []
    for idx in sorted(by_index):
        f = by_index[idx]
        out.append(
            {
                "id": str(f.get("id") or ""),
                "type": str(f.get("type") or ""),
                "description": str(f.get("description") or ""),
                "response": str(
                    f.get("learner_response" if is2004 else "student_response") or ""
                ),
                "correct": str(f.get("correct_responses.0.pattern") or ""),
                "result": str(f.get("result") or ""),
                "time": str(f.get("timestamp" if is2004 else "time") or ""),
            }
        )
    return out


def attempts_by_response(db: Session, response_ids: list[int]) -> dict[int, list[ScormAttempt]]:
    out: dict[int, list[ScormAttempt]] = {rid: [] for rid in response_ids}
    if not response_ids:
        return out
    for a in db.execute(
        select(ScormAttempt).where(ScormAttempt.response_id.in_(response_ids))
    ).scalars():
        out.setdefault(a.response_id, []).append(a)
    return out


def row_summary(found: list[ScormAttempt], manifest: dict, page_version: int | None) -> dict:
    """``{completed, units, time_s}`` eines Codes für die Liste."""
    keys = [u["key"] for u in scorm.launchable(manifest)]
    current = {a.sco_key: a for a in found if a.page_version == page_version and a.sco_key in keys}
    return {
        "completed": sum(1 for a in current.values() if is_done(a)),
        "units": len(keys),
        "time_s": sum(a.total_time_s or 0 for a in current.values()),
    }


def unit_details(found: list[ScormAttempt], manifest: dict, page_version: int | None) -> list[dict]:
    """Je Einheit (Manifest-Reihenfolge) Status, Punkte, Zeit und Antworten."""
    standard = manifest.get("standard") or "1.2"
    by_key = {a.sco_key: a for a in found if a.page_version == page_version}
    out: list[dict] = []
    for unit in scorm.launchable(manifest):
        a = by_key.get(unit["key"])
        out.append(
            {
                "key": unit["key"],
                "title": unit.get("title") or unit["key"],
                "completion": a.completion if a else None,
                "success": a.success if a else None,
                "score_scaled": a.score_scaled if a else None,
                "score_raw": a.score_raw if a else None,
                "score_max": a.score_max if a else None,
                "total_time_s": a.total_time_s if a else None,
                "updated_at": a.updated_at if a else None,
                "interactions": interactions(standard, a.cmi or {}) if a else [],
            }
        )
    return out
