"""Protokoll der Zugriffsgrenzen.

``services/throttle.py`` merkt jede erreichte oder fast erreichte Grenze im
Arbeitsspeicher vor. Hier wird daraus:

- ``flush``      — vorgemerkte Treffer gesammelt in ``throttle_events``
  schreiben (Job alle 30 Sekunden und vor jedem Lesen) und Altes löschen;
- ``overview``   — Zeitverlauf, Adressen und betroffene Konten/Freigaben mit
  einer Einordnung in Worten;
- ``add_school_net`` — eine Adresse aus der Liste als Schulnetz eintragen;
- ``run_mail``   — Tagesmail an die Superadmins, wenn es Treffer gab.

Die Adresse steht im Klartext in der Tabelle (anders als im Audit-Log), weil
ein Superadmin sie sonst nicht als Schulnetz eintragen könnte. Dafür bleibt
nichts länger als ``RETENTION_DAYS`` Tage.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from ..exceptions import ValidationError
from ..models import (
    AppSetting,
    FolderShare,
    Group,
    GroupSetting,
    PageShare,
    ThrottleEvent,
    User,
)
from . import group_settings, localtime, mail, mail_limits, throttle
from . import settings as settings_repo

log = logging.getLogger(__name__)

RETENTION_DAYS = 7
PURGE_EVERY_SECONDS = 3600
RANGES = {"24h": (24, 1), "7d": (7 * 24, 6)}  # Name → (Stunden, Stunden je Balken)
TOP = 25

_last_purge = 0.0

HINTS = {
    "mail_group": (
        "Diese Gruppe hat ihre Tagesgrenze für Mails erreicht. Sieh nach, wer so viel "
        "verschickt (Postkorb, Einladungen, Rundmail), bevor du die Zahl erhöhst."
    ),
    "mail_instance": (
        "Die ganze Instanz hat ihre Tagesgrenze für Mails erreicht. Liegt die Grenze deines "
        "Mail-Anbieters höher, kannst du die Zahl anheben."
    ),
    "budget_account": (
        "Dieses Konto ändert ungewöhnlich viel in kurzer Zeit: vermutlich ein Skript mit "
        "einem API-Token oder eine sehr große Mehrfachaktion. Frag nach, bevor du die Zahl erhöhst."
    ),
    "budget_group": (
        "Alle Konten dieser Gruppe zusammen ändern ungewöhnlich viel. Sieh nach, welche "
        "Konten darunter stehen, oder erhöhe den Faktor für Gruppen."
    ),
    "school_known": (
        "Die Adresse gehört zu einem hinterlegten Schulnetz und erreicht trotzdem Grenzen. "
        "Erhöhe den Faktor oder die Zahl dieser Grenze."
    ),
    "school_likely": (
        "Viele verschiedene Vorgänge von einer Adresse: vermutlich eine Schule oder ein Kurs "
        "hinter einem Anschluss. Trage die Adresse als Schulnetz ein."
    ),
    "spray": (
        "Von dieser Adresse kommen falsche Passwörter für viele Konten. Das sieht nach einem "
        "Angriff aus. Nicht als Schulnetz eintragen."
    ),
    "attack_part": (
        "Diese Adresse ist eine von mehreren, die falsche Passwörter für dasselbe Konto "
        "schicken. Nicht als Schulnetz eintragen."
    ),
    "address_typo": "Einzelne Fehlversuche von dieser Adresse, meist Tippfehler.",
    "account_attack": (
        "Falsche Passwörter von mehreren Adressen für dieses Konto: vermutlich ein Angriff. "
        "Die Person sollte ein neues Passwort setzen."
    ),
    "account_typo": (
        "Mehrfach das falsche Passwort von einer Adresse: meist vergessen oder vertippt. "
        "„Sperre aufheben“ hilft sofort, ein Passwort-Reset dauerhaft."
    ),
    "share_guess": (
        "Viele falsche Passwörter oder Codes für diese Freigabe: Eine Lerngruppe vertippt "
        "sich, oder jemand rät."
    ),
    "share_busy": (
        "Sehr viele Zugriffe auf diese Freigabe von einer Adresse. Bei einer großen "
        "Lerngruppe die Zahl erhöhen oder das Schulnetz eintragen."
    ),
    "mfa": "Mehrere falsche Zwei-Faktor-Codes für dieses Konto.",
}


# --- Schreiben ------------------------------------------------------------------


def _group_of(db: Session, kind: str, ref: str, ip: str, cache: dict) -> int | None:
    """Gruppe eines Treffers: die des Kontos bzw. der Freigabe, sonst die des Schulnetzes."""
    if not group_settings.groups_on(db):
        return None
    key = (kind, ref) if kind else ("ip", ip)
    if key in cache:
        return cache[key]
    gid: int | None = None
    if kind == "account":
        gid = db.execute(
            select(User.group_id).where(func.lower(User.email) == ref, User.deleted_at.is_(None))
        ).scalars().first()
    elif kind == "group" and ref.isdigit():
        gid = int(ref)
    elif kind in ("user", "share", "folder") and ref.isdigit():
        if kind == "user":
            stmt = select(User.group_id).where(User.id == int(ref))
        else:
            model = PageShare if kind == "share" else FolderShare
            stmt = (
                select(User.group_id)
                .join(model, model.user_id == User.id)
                .where(model.id == int(ref))
            )
        gid = db.execute(stmt).scalars().first()
    if gid is None and ip:
        gid = throttle.network_group(db, ip)[1]
    cache[key] = gid
    return gid


def flush(db: Session) -> int:
    """Vorgemerkte Treffer schreiben, Altes löschen. Committet. Gibt die Zeilenzahl zurück."""
    global _last_purge
    pending = throttle.drain()
    cache: dict = {}
    for (bucket, name, scope, level, blocked, ip, kind, ref), (count, last) in pending.items():
        values = {
            "bucket": datetime.fromtimestamp(bucket, timezone.utc),
            "limit_name": name[:40],
            "scope": scope,
            "level": level,
            "blocked": blocked,
            "ip": ip[:45],
            "subject_kind": kind,
            "subject_ref": ref[:255],
            "group_id": _group_of(db, kind, ref, ip, cache),
            "count": count,
            "last_at": datetime.fromtimestamp(last, timezone.utc),
        }
        stmt = pg_insert(ThrottleEvent).values(**values)
        db.execute(
            stmt.on_conflict_do_update(
                constraint="uq_throttle_events_bucket",
                set_={
                    "count": ThrottleEvent.count + stmt.excluded.count,
                    "last_at": func.greatest(ThrottleEvent.last_at, stmt.excluded.last_at),
                },
            )
        )
    now = time.monotonic()
    if now - _last_purge > PURGE_EVERY_SECONDS or _last_purge == 0.0:
        purge(db)
        mail_limits.cleanup(db)
        from . import reports as reports_service

        reports_service.cleanup(db)
        _last_purge = now
    db.commit()
    return len(pending)


def purge(db: Session, now: datetime | None = None) -> int:
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
    return db.execute(delete(ThrottleEvent).where(ThrottleEvent.bucket < cutoff)).rowcount or 0


def flush_job() -> None:
    """Job ``throttle_flush`` (alle 30 Sekunden)."""
    from ..db import SessionLocal

    try:
        with SessionLocal() as db:
            flush(db)
    except Exception:  # noqa: BLE001 — der Job darf den Scheduler nicht stoppen
        log.exception("Protokoll der Zugriffsgrenzen: Schreiben fehlgeschlagen")


# --- Lesen ----------------------------------------------------------------------


def _rows(db: Session, since: datetime, gid: int | None, own_only: bool) -> list[ThrottleEvent]:
    stmt = select(ThrottleEvent).where(ThrottleEvent.bucket >= since)
    if own_only:
        stmt = stmt.where(ThrottleEvent.group_id == gid)
    return list(db.execute(stmt.order_by(ThrottleEvent.bucket)).scalars())


def _subject_labels(db: Session, keys: set[tuple[str, str]]) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    ids = {kind: [int(ref) for k, ref in keys if k == kind and ref.isdigit()] for kind in ("user", "share", "folder")}
    if ids["user"]:
        for uid, email in db.execute(select(User.id, User.email).where(User.id.in_(ids["user"]))).all():
            out[("user", str(uid))] = email or f"Konto {uid}"
    for kind, model, word in (("share", PageShare, "Freigabe"), ("folder", FolderShare, "Ordner-Freigabe")):
        if not ids[kind]:
            continue
        rows = db.execute(
            select(model.id, model.name, User.email)
            .join(User, User.id == model.user_id)
            .where(model.id.in_(ids[kind]))
        ).all()
        for sid, name, email in rows:
            out[(kind, str(sid))] = f"{word} „{name}“ ({email or 'ohne E-Mail'})"
    group_ids = [int(ref) for k, ref in keys if k == "group" and ref.isdigit()]
    if group_ids:
        for gid, name in db.execute(select(Group.id, Group.name).where(Group.id.in_(group_ids))).all():
            out[("group", str(gid))] = f"Gruppe „{name}“ (alle Konten zusammen)"
    for kind, ref in keys:
        if kind == "instance":
            out[(kind, ref)] = "Ganze Instanz"
        elif (kind, ref) not in out:
            out[(kind, ref)] = ref if kind == "account" else f"{kind} {ref} (gelöscht)"
    return out


def _address_hint(in_net: bool, limits: set[str], scopes: set[str], subjects: int) -> str:
    if in_net:
        return "school_known"
    if "limit_login_fail" in limits and "out" in scopes:
        return "spray"
    if "wide" in scopes:
        return "attack_part"
    if scopes & {"total", "out"} or subjects >= 3:
        return "school_likely"
    return "address_typo"


def _subject_hint(kind: str, limits: set[str], scopes: set[str], addresses: int) -> str:
    if limits and limits <= set(throttle.MAIL_LIMITS):
        return "mail_instance" if kind == "instance" else "mail_group"
    if kind == "group":
        return "budget_group"
    if limits and limits <= set(throttle.BUDGETS):
        return "budget_account"
    if kind == "user":
        return "mfa"
    if kind == "account":
        return "account_attack" if "wide" in scopes or addresses >= 3 else "account_typo"
    if limits & {"limit_unlock_fail", "limit_responses_fail"}:
        return "share_guess"
    return "share_busy"


def overview(db: Session, *, range_name: str, full: bool, gid: int | None) -> dict[str, Any]:
    """Zeitverlauf und Listen. ``full`` = Superadmin (alles, mit Adressen);
    sonst nur die eigene Gruppe und ohne Adressen."""
    hours, step = RANGES.get(range_name, RANGES["24h"])
    now = datetime.now(timezone.utc)
    end = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    start = end - timedelta(hours=hours)
    rows = _rows(db, start, gid, own_only=not full)

    slots = hours // step
    series = [
        {"t": start + timedelta(hours=i * step), "hits": {}, "near": 0} for i in range(slots)
    ]
    for row in rows:
        index = int((row.bucket - start).total_seconds() // (step * 3600))
        if not 0 <= index < slots:
            continue
        slot = series[index]
        if row.level == "near":
            slot["near"] += row.count
        else:
            slot["hits"][row.limit_name] = slot["hits"].get(row.limit_name, 0) + row.count

    hits = [r for r in rows if r.level == "hit"]
    group_names = dict(db.execute(select(Group.id, Group.name)).all()) if rows else {}

    addresses: dict[str, dict] = {}
    for row in rows:
        if not row.ip:
            continue
        a = addresses.setdefault(
            row.ip,
            {"ip": row.ip, "hits": 0, "near": 0, "limits": set(), "scopes": set(),
             "subjects": set(), "last_at": row.last_at, "groups": set()},
        )
        if row.level == "near":
            a["near"] += row.count
        else:
            a["hits"] += row.count
            a["limits"].add(row.limit_name)
            a["scopes"].add(row.scope)
            if row.subject_kind:
                a["subjects"].add((row.subject_kind, row.subject_ref))
        a["last_at"] = max(a["last_at"], row.last_at)
        if row.group_id in group_names:
            a["groups"].add(group_names[row.group_id])

    subjects: dict[tuple[str, str], dict] = {}
    for row in hits:
        if not row.subject_kind:
            continue
        key = (row.subject_kind, row.subject_ref)
        s = subjects.setdefault(
            key,
            {"kind": key[0], "ref": key[1], "hits": 0, "limits": set(), "scopes": set(),
             "ips": set(), "last_at": row.last_at, "group_id": row.group_id},
        )
        s["hits"] += row.count
        s["limits"].add(row.limit_name)
        s["scopes"].add(row.scope)
        if row.ip:
            s["ips"].add(row.ip)
        s["last_at"] = max(s["last_at"], row.last_at)

    labels = _subject_labels(db, set(subjects))
    subject_out = []
    for key, s in sorted(subjects.items(), key=lambda kv: -kv[1]["hits"])[:TOP]:
        hint = _subject_hint(s["kind"], s["limits"], s["scopes"], len(s["ips"]))
        subject_out.append(
            {
                "kind": s["kind"],
                "ref": s["ref"],
                "label": labels[key],
                "hits": s["hits"],
                "addresses": len(s["ips"]),
                "limits": sorted(throttle.label(n) for n in s["limits"]),
                "last_at": s["last_at"],
                "group": group_names.get(s["group_id"]),
                "hint": hint,
                "hint_text": HINTS[hint],
            }
        )

    address_out = []
    if full:
        ranked = sorted(addresses.values(), key=lambda a: (-a["hits"], -a["near"]))[:TOP]
        for a in ranked:
            in_net, _net_gid = throttle.network_group(db, a["ip"])
            hint = _address_hint(in_net, a["limits"], a["scopes"], len(a["subjects"]))
            if not a["hits"]:
                hint = "school_known" if in_net else "school_likely"
            address_out.append(
                {
                    "ip": a["ip"],
                    "hits": a["hits"],
                    "near": a["near"],
                    "limits": sorted(throttle.label(n) for n in a["limits"]),
                    "subjects": len(a["subjects"]),
                    "last_at": a["last_at"],
                    "groups": sorted(a["groups"]),
                    "in_school_net": in_net,
                    "hint": hint,
                    "hint_text": HINTS[hint],
                }
            )

    names = sorted({name for slot in series for name in slot["hits"]})
    return {
        "range": range_name if range_name in RANGES else "24h",
        "step_hours": step,
        "full": full,
        "observe_only": throttle.observe_only(db),
        "retention_days": RETENTION_DAYS,
        "limits": [{"name": n, "label": throttle.label(n)} for n in names],
        "series": series,
        "total_hits": sum(r.count for r in hits),
        "total_near": sum(r.count for r in rows if r.level == "near"),
        "addresses": address_out,
        "subjects": subject_out,
    }


def hits_since(db: Session, hours: int = 24, *, group_id: int | None = None) -> int:
    """Erreichte Grenzen der letzten ``hours`` Stunden; mit ``group_id`` nur dieser Gruppe."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    q = select(func.coalesce(func.sum(ThrottleEvent.count), 0)).where(
        ThrottleEvent.bucket >= since, ThrottleEvent.level == "hit"
    )
    if group_id is not None:
        q = q.where(ThrottleEvent.group_id == group_id)
    return int(db.execute(q).scalar_one())


# --- Schulnetz aus der Liste eintragen --------------------------------------------


def add_school_net(
    db: Session, ip: str, group: Group | None, *, actor_id: int | None
) -> dict[str, Any]:
    """Adresse an die Netze der Instanz oder einer Gruppe anhängen. Kein Commit."""
    if throttle._address(ip) is None:
        raise ValidationError("Das ist keine gültige Adresse.", field="ip")
    if group is None:
        row = db.execute(
            select(AppSetting.value).where(AppSetting.key == throttle.NETWORKS_KEY)
        ).scalar_one_or_none()
        old = str(throttle._unwrap(row) or "")
    else:
        row = db.execute(
            select(GroupSetting.value).where(
                GroupSetting.group_id == group.id, GroupSetting.key == throttle.NETWORKS_KEY
            )
        ).scalar_one_or_none()
        old = str(throttle._unwrap(row) or "")
    new = throttle.clean_networks((old + "\n" + ip).strip())
    if group is None:
        settings_repo.set_value(db, throttle.NETWORKS_KEY, new, actor_user_id=actor_id)
    else:
        group_settings.save(db, group, {throttle.NETWORKS_KEY: new}, actor_id=actor_id)
    db.flush()
    throttle.invalidate()
    return {"old": old, "new": new, "changed": old != new}


# --- Tagesmail ---------------------------------------------------------------------


def mail_summary(db: Session) -> dict[str, Any] | None:
    """Zahlen der letzten 24 Stunden für die Mail; ``None`` ohne Treffer."""
    data = overview(db, range_name="24h", full=True, gid=None)
    storage = storage_warnings(db)
    from . import reports

    open_reports = reports.open_count(db, None)
    if not data["total_hits"] and not storage and not open_reports:
        return None
    per_limit: dict[str, int] = {}
    for slot in data["series"]:
        for name, count in slot["hits"].items():
            per_limit[name] = per_limit.get(name, 0) + count
    return {
        "total": data["total_hits"],
        "observe_only": data["observe_only"],
        "limits": sorted(((throttle.label(n), c) for n, c in per_limit.items()), key=lambda x: -x[1]),
        "addresses": data["addresses"][:5],
        "subjects": data["subjects"][:5],
        "storage": storage,
        "open_reports": open_reports,
    }


STORAGE_WARN_SHARE = 0.8


def storage_warnings(db: Session) -> list[dict[str, Any]]:
    """Gruppen, deren Speichergrenze zu 80 % oder mehr belegt ist (Tagesmail)."""
    if not group_settings.groups_on(db):
        return []
    from . import storage

    out = []
    for group in db.execute(
        select(Group).where(Group.max_storage_mb.is_not(None)).order_by(func.lower(Group.name))
    ).scalars():
        used_mb = storage.group_used_bytes(db, group.id) / (1024 * 1024)
        if used_mb >= group.max_storage_mb * STORAGE_WARN_SHARE:
            out.append(
                {
                    "name": group.name,
                    "used_mb": round(used_mb),
                    "max_mb": group.max_storage_mb,
                    "percent": round(used_mb * 100 / group.max_storage_mb),
                }
            )
    return out


def render_mail(db: Session, summary: dict[str, Any]) -> tuple[str, str, str]:
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    share_host = settings_repo.get_scalar(db, "share_host", "") or ""
    if summary["total"]:
        subject = f"{app_name}: {summary['total']} erreichte Zugriffsgrenzen in 24 Stunden"
    elif summary.get("open_reports"):
        subject = f"{app_name}: {summary['open_reports']} gemeldete Freigaben warten"
    else:
        subject = f"{app_name}: Speicher einer Gruppe wird knapp"
    ctx = {
        "subject": subject,
        "app_name": app_name,
        "summary": summary,
        "day": localtime.fmt_datetime(datetime.now(timezone.utc)),
        "admin_url": f"https://{share_host}/admin/settings#zugriffsgrenzen" if share_host else None,
        "reports_url": f"https://{share_host}/admin/meldungen" if share_host else None,
    }
    env = mail._mail_templates.env
    return (
        subject,
        env.get_template("mail/limits.html").render(**ctx),
        env.get_template("mail/limits.txt").render(**ctx),
    )


async def run_mail() -> dict[str, int]:
    """Täglicher Job: Zusammenfassung an die Superadmins, wenn es Treffer gab."""
    from ..db import SessionLocal
    from . import updates as updates_service

    result = {"sent": 0, "failed": 0}
    with SessionLocal() as db:
        flush(db)
        if not bool(settings_repo.get_scalar(db, throttle.MAIL_KEY, False)):
            return result
        if not mail.is_configured(mail.load_settings(db)):
            return result
        summary = mail_summary(db)
        if summary is None:
            return result
        subject, html, text = render_mail(db, summary)
        for address in updates_service.admin_recipients(db):
            try:
                await mail.send(
                    db, subject=subject, recipients=[address], body_html=html, body_text=text,
                    kind="system",
                )
                result["sent"] += 1
            except Exception as exc:  # noqa: BLE001 — eine Adresse stoppt nichts
                result["failed"] += 1
                log.warning("Mail zu den Zugriffsgrenzen an %s fehlgeschlagen: %s", address, exc)
    if result["sent"] or result["failed"]:
        log.info("Mail zu den Zugriffsgrenzen: %s", result)
    return result
