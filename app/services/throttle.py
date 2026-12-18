"""Zugriffsgrenzen an einer Stelle.

Eine ganze Schule kommt von **einer** Adresse (Schul-NAT). Deshalb zählt hier
nichts Enges nur je Adresse:

- ``hit_total``    — alle Vorgänge einer Adresse (großzügig);
- ``hit_scoped`` / ``check_fails`` / ``note_fail`` — Adresse + Sache
  (Freigabe, Konto), dazu ein äußerer Zähler je Adresse mit dem
  ``OUTER``-Fachen, damit niemand die enge Grenze durch Wechseln der Sache
  umgeht;
- ``hit_key``      — Sache allein (Code, Konto), ohne Adresse.

Adressen aus einem hinterlegten Schulnetz (``school_networks``, Instanz und
je Gruppe) bekommen bei allen Zählern je Adresse den Faktor
``school_net_factor``. Die engen Zähler wachsen nicht mit.

Jede erreichte Grenze wird vorgemerkt und von ``services/throttle_log.py``
gesammelt in die Tabelle ``throttle_events`` geschrieben — dort
entstehen Diagramm, Einordnung und Tagesmail. ``limits_observe_only``
protokolliert nur, ohne zu sperren.

Gezählt wird im Arbeitsspeicher des einen App-Prozesses (wie zuvor slowapi).
Werte und Netze hält der Prozess ``CACHE_SECONDS`` vor; ``invalidate()``
leert den Vorrat nach dem Speichern.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any

from limits import RateLimitItemPerSecond
from limits.storage import MemoryStorage
from limits.strategies import MovingWindowRateLimiter
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..exceptions import AppError, ValidationError
from ..models import AppSetting, GroupSetting

logger = logging.getLogger(__name__)

# Tests setzen ``DISABLE_RATE_LIMIT=1`` und schalten gezielt wieder ein.
enabled = os.environ.get("DISABLE_RATE_LIMIT", "").lower() not in ("1", "true", "yes")

OUTER = 5
CACHE_SECONDS = 30.0
NETWORKS_KEY = "school_networks"
FACTOR_KEY = "school_net_factor"
NETWORKS_MAX = 20
MIN_PREFIX_V4 = 16
MIN_PREFIX_V6 = 32


@dataclass(frozen=True)
class Limit:
    default: int
    window: int  # Sekunden
    low: int
    high: int
    label: str


# Schlüssel = Name der Einstellung. Reihenfolge = Reihenfolge in der Maske.
LIMITS: dict[str, Limit] = {
    "limit_login_ip": Limit(300, 300, 10, 10000, "Anmeldungen je Adresse in 5 Minuten"),
    "limit_login_fail": Limit(
        10, 300, 3, 100, "Falsche Passwörter je Konto und Adresse in 5 Minuten"
    ),
    "limit_iserv_ip": Limit(120, 300, 10, 10000, "IServ-Anmeldungen je Adresse in 5 Minuten"),
    "limit_join_ip": Limit(100, 600, 10, 10000, "Eingelöste Einladungen je Adresse in 10 Minuten"),
    "limit_unlock_ip": Limit(
        600, 300, 20, 20000, "Passwort-Eingaben für Freigaben je Adresse in 5 Minuten"
    ),
    "limit_unlock_fail": Limit(
        20, 300, 3, 200, "Falsche Passwörter je Freigabe und Adresse in 5 Minuten"
    ),
    "limit_responses_join": Limit(
        300, 3600, 10, 5000, "Eingaben: neue Codes je Freigabe und Adresse pro Stunde"
    ),
    "limit_responses_read": Limit(
        300, 300, 30, 5000, "Eingaben: Lesezugriffe je Code in 5 Minuten"
    ),
    "limit_responses_fail": Limit(
        20, 300, 3, 200, "Eingaben: falsche Codes je Freigabe und Adresse in 5 Minuten"
    ),
    "limit_report_ip": Limit(5, 3600, 1, 1000, "Meldungen „Seite melden“ je Adresse pro Stunde"),
}
FACTOR = Limit(10, 0, 1, 100, "Faktor für Adressen aus einem Schulnetz")

# Budget je Konto: ändernde Zugriffe
# angemeldeter Konten, gleich ob Browser, API-Token, MCP oder Partner-App.
# Schlüssel ist das Konto — mehrere Tokens teilen sich ein Budget. Dazu ein
# Zähler je Gruppe mit dem ``budget_group_factor``-Fachen. Die drei Zahlen
# lassen sich je Gruppe überschreiben (``group_settings.SPECS``).
BUDGETS: dict[str, Limit] = {
    "budget_writes": Limit(1500, 300, 100, 50000, "Änderungen je Konto in 5 Minuten"),
    "budget_uploads": Limit(300, 3600, 20, 10000, "Uploads je Konto pro Stunde"),
    "budget_transfers": Limit(30, 3600, 5, 1000, "Sendungen im Postkorb je Konto pro Stunde"),
    # Linksammlung: jeder neue Link kostet einen Durchgang im Renderer.
    "budget_links": Limit(60, 3600, 5, 5000, "Neue Links je Konto pro Stunde"),
}
BUDGET_FACTOR_KEY = "budget_group_factor"
BUDGET_FACTOR = Limit(20, 0, 2, 1000, "Faktor für alle Konten einer Gruppe zusammen")
# Eigener Schalter, Vorgabe an: Nach dem Update schreiben die Budgets nur mit.
# Derselbe Schalter gilt für die Tagesgrenze der Mails.
BUDGET_OBSERVE_KEY = "budgets_observe_only"

# Tagesgrenze für Mails (services/mail_limits.py): Empfänger je
# Kalendertag; 0 = keine Grenze. Die Zahl je Gruppe lässt sich je Gruppe
# überschreiben (``group_settings.SPECS``).
MAIL_LIMITS: dict[str, Limit] = {
    "mail_max_per_day": Limit(5000, 86400, 0, 100000, "Mails je Tag, ganze Instanz"),
    "mail_max_per_day_group": Limit(1000, 86400, 0, 100000, "Mails je Tag, je Gruppe"),
}
# Was eine Gruppe überschreiben kann.
GROUP_OVERRIDES = (*BUDGETS, "mail_max_per_day_group")

# Schalter: nur beobachten = protokollieren, aber nicht sperren;
# Tagesmail an die Superadmins, wenn es Treffer gab.
OBSERVE_KEY = "limits_observe_only"
MAIL_KEY = "limits_mail_enabled"
BOOL_KEYS = (OBSERVE_KEY, MAIL_KEY, BUDGET_OBSERVE_KEY)
BOOL_DEFAULTS = {OBSERVE_KEY: False, MAIL_KEY: False, BUDGET_OBSERVE_KEY: True}

SETTING_KEYS = (
    *LIMITS, FACTOR_KEY, NETWORKS_KEY, *BUDGETS, BUDGET_FACTOR_KEY, *MAIL_LIMITS, *BOOL_KEYS
)

# Worum es bei einer Grenze geht — fürs Protokoll (services/throttle_log.py).
SUBJECT_KINDS = {
    "limit_login_fail": "account",
    "limit_unlock_fail": "share",
    "limit_responses_join": "share",
    "limit_responses_read": "share",
    "limit_responses_fail": "share",
}
BUDGET_MESSAGES = {
    "key": "Du hast in kurzer Zeit sehr viel geändert. Bitte warte ein paar Minuten.",
    "group": "An deiner Schule wird gerade sehr viel geändert. Bitte warte ein paar Minuten.",
}
# Feste Grenzen ohne Einstellung: Name → Bezeichnung.
CONST_LABELS = {
    "mfa-setup": "Zwei-Faktor einrichten je Konto",
    "mfa-confirm": "Zwei-Faktor bestätigen je Konto",
    "mfa-recovery": "Wiederherstellungscodes je Konto",
    "mfa-disable": "Zwei-Faktor abschalten je Konto",
    "mfa-verify": "Zwei-Faktor-Abfrage je Konto",
    "responses-write": "Eingaben: Schreibzugriffe je Code",
}
NEAR_SHARE = 0.8  # „fast erreicht“ ab 80 % einer Grenze je Adresse
PENDING_MAX = 2000

_storage = MemoryStorage()
_window = MovingWindowRateLimiter(_storage)
_cache: dict[str, Any] | None = None
_cache_at = 0.0
# Protokoll-Puffer: (bucket, name, scope, level, blocked, ip, kind, ref) → [Zahl, zuletzt]
_pending: dict[tuple, list] = {}
_pending_lock = threading.Lock()
# „Sperre aufheben“: Mit jeder Aufhebung bekommt die Adresse oder die Sache
# eine neue Generation und damit frische Zähler.
_generation: dict[str, int] = {}


# --- Vorrat -------------------------------------------------------------------


def reset() -> None:
    """Zähler, Protokoll-Puffer und Vorrat leeren (Tests)."""
    _storage.reset()
    _generation.clear()
    with _pending_lock:
        _pending.clear()
    invalidate()


def invalidate() -> None:
    global _cache
    _cache = None


def _unwrap(value: Any) -> Any:
    return value["v"] if isinstance(value, dict) and "v" in value else value


def _as_int(value: Any, spec: Limit) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return spec.default
    return min(max(number, spec.low), spec.high)


def parse_networks(raw: Any) -> list[Any]:
    """Zeilen zu Netzen; Ungültiges wird übersprungen (geprüft wird beim Speichern)."""
    out = []
    for line in str(raw or "").splitlines():
        entry = line.strip()
        if not entry:
            continue
        try:
            out.append(ipaddress.ip_network(entry, strict=False))
        except ValueError:
            continue
    return out


def clean_networks(raw: Any, field: str = NETWORKS_KEY) -> str:
    """Eingabe prüfen und normalisieren (eine Adresse oder ein Netz je Zeile); 422."""
    if not isinstance(raw, str):
        raise ValidationError("Schulnetz: bitte Text eingeben.", field=field)
    out: list[str] = []
    for line in raw.replace(",", "\n").splitlines():
        entry = line.strip()
        if not entry:
            continue
        try:
            net = ipaddress.ip_network(entry, strict=False)
        except ValueError as exc:
            raise ValidationError(
                f"„{entry[:60]}“ ist keine gültige Adresse und kein gültiges Netz. "
                "Beispiele: 203.0.113.7 oder 203.0.113.0/24.",
                field=field,
            ) from exc
        smallest = MIN_PREFIX_V4 if net.version == 4 else MIN_PREFIX_V6
        if net.prefixlen < smallest:
            raise ValidationError(
                f"„{entry[:60]}“ ist zu groß. Erlaubt sind Netze bis /{smallest}.",
                field=field,
            )
        text = str(net.network_address) if net.num_addresses == 1 else str(net)
        if text not in out:
            out.append(text)
    if len(out) > NETWORKS_MAX:
        raise ValidationError(f"Höchstens {NETWORKS_MAX} Adressen oder Netze.", field=field)
    return "\n".join(out)


def _load(db: Session) -> dict[str, Any]:
    """Werte der Instanz und alle Schulnetze, ohne Abweichung einer Gruppe."""
    global _cache, _cache_at
    now = time.monotonic()
    if _cache is not None and now - _cache_at < CACHE_SECONDS:
        return _cache
    rows = dict(
        db.execute(
            select(AppSetting.key, AppSetting.value).where(
                AppSetting.key.in_([*SETTING_KEYS, "groups_enabled"])
            )
        ).all()
    )
    values = {key: _as_int(_unwrap(rows.get(key, spec.default)), spec) for key, spec in LIMITS.items()}
    values[FACTOR_KEY] = _as_int(_unwrap(rows.get(FACTOR_KEY, FACTOR.default)), FACTOR)
    for key, spec in BUDGETS.items():
        values[key] = _as_int(_unwrap(rows.get(key, spec.default)), spec)
    values[BUDGET_FACTOR_KEY] = _as_int(
        _unwrap(rows.get(BUDGET_FACTOR_KEY, BUDGET_FACTOR.default)), BUDGET_FACTOR
    )
    for key, spec in MAIL_LIMITS.items():
        values[key] = _as_int(_unwrap(rows.get(key, spec.default)), spec)
    for key in BOOL_KEYS:
        values[key] = bool(_unwrap(rows[key])) if key in rows else BOOL_DEFAULTS[key]
    groups_on = bool(_unwrap(rows.get("groups_enabled")))
    values["_groups_on"] = groups_on
    # Budgets, mit denen eine Gruppe von der Instanz abweicht: {gid: {key: zahl}}
    group_budgets: dict[int, dict[str, int]] = {}
    if groups_on:
        for gid, key, raw in db.execute(
            select(GroupSetting.group_id, GroupSetting.key, GroupSetting.value).where(
                GroupSetting.key.in_(list(GROUP_OVERRIDES))
            )
        ).all():
            spec = BUDGETS.get(key) or MAIL_LIMITS[key]
            group_budgets.setdefault(gid, {})[key] = _as_int(_unwrap(raw), spec)
    values["_group_budgets"] = group_budgets
    # (Gruppe oder None für die Instanz, Netz)
    networks = [(None, net) for net in parse_networks(_unwrap(rows.get(NETWORKS_KEY)))]
    if groups_on:
        for gid, raw in db.execute(
            select(GroupSetting.group_id, GroupSetting.value).where(
                GroupSetting.key == NETWORKS_KEY
            )
        ).all():
            networks.extend((gid, net) for net in parse_networks(_unwrap(raw)))
    values["_networks"] = networks
    _cache, _cache_at = values, now
    return values


def values(db: Session) -> dict[str, Any]:
    """Für die Maske: Zahlen, Faktor, Schalter und die Netze der Instanz als Text."""
    invalidate()
    cfg = _load(db)
    out = {
        key: cfg[key]
        for key in (
            *LIMITS, FACTOR_KEY, *BUDGETS, BUDGET_FACTOR_KEY, *MAIL_LIMITS, *BOOL_KEYS
        )
    }
    row = db.execute(
        select(AppSetting.value).where(AppSetting.key == NETWORKS_KEY)
    ).scalar_one_or_none()
    out[NETWORKS_KEY] = str(_unwrap(row) or "")
    return out


def check_setting(field: str, value: Any) -> Any:
    """Wert einer Einstellung aus ``SETTING_KEYS`` prüfen; 422 bei Fehlern."""
    if field == NETWORKS_KEY:
        return clean_networks(value, field)
    if field in BOOL_KEYS:
        if not isinstance(value, bool):
            raise ValidationError("Bitte „ein“ oder „aus“ wählen.", field=field)
        return value
    if field == FACTOR_KEY:
        spec = FACTOR
    elif field == BUDGET_FACTOR_KEY:
        spec = BUDGET_FACTOR
    else:
        spec = LIMITS.get(field) or BUDGETS.get(field) or MAIL_LIMITS[field]
    if isinstance(value, bool) or not isinstance(value, int) or not (spec.low <= value <= spec.high):
        raise ValidationError(
            f"{spec.label}: bitte einen Wert zwischen {spec.low} und {spec.high} eingeben.",
            field=field,
        )
    return value


def observe_only(db: Session) -> bool:
    return bool(_load(db)[OBSERVE_KEY])


def label(name: str) -> str:
    if name in LIMITS:
        return LIMITS[name].label
    if name in BUDGETS:
        return BUDGETS[name].label
    if name in MAIL_LIMITS:
        return MAIL_LIMITS[name].label
    return CONST_LABELS.get(name, name)


# --- Adresse ------------------------------------------------------------------


def client_ip(request) -> str:
    client = getattr(request, "client", None)
    return (client.host if client and client.host else "") or "unknown"


def _address(ip: str):
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def network_group(db: Session, ip: str) -> tuple[bool, int | None]:
    """``(im Schulnetz?, Gruppe des Netzes oder None für die Instanz)``."""
    networks = _load(db)["_networks"]
    address = _address(ip) if networks else None
    if address is None:
        return False, None
    for gid, net in networks:
        if address.version == net.version and address in net:
            return True, gid
    return False, None


def in_school_net(db: Session, ip: str) -> bool:
    return network_group(db, ip)[0]


def _factor(db: Session, ip: str) -> int:
    return _load(db)[FACTOR_KEY] if in_school_net(db, ip) else 1


# --- Protokoll-Puffer -----------------------------------------------------------


def _subject(name: str, sub: tuple[str, ...]) -> tuple[str, str]:
    kind = SUBJECT_KINDS.get(name, "")
    if not kind or not sub:
        return "", ""
    if name == "limit_unlock_fail":
        return ("share" if sub[0] == "s" else "folder"), str(sub[1] if len(sub) > 1 else "")
    return kind, str(sub[0])[:255]


def _record(
    name: str, scope: str, level: str, blocked: bool, ip: str, subject: tuple[str, str]
) -> None:
    """Treffer vormerken; ``throttle_log.flush`` schreibt sie gesammelt in die DB."""
    now = time.time()
    key = (int(now) // 300 * 300, name, scope, level, blocked, ip or "", subject[0], subject[1])
    with _pending_lock:
        entry = _pending.get(key)
        if entry is None:
            if len(_pending) >= PENDING_MAX:
                return  # unter Flut lieber Einträge verlieren als Speicher
            _pending[key] = [1, now]
        else:
            entry[0] += 1
            entry[1] = now


def drain() -> dict[tuple, list]:
    """Vorgemerkte Treffer entnehmen (``throttle_log.flush``)."""
    global _pending
    with _pending_lock:
        out, _pending = _pending, {}
    return out


def reset_counters(ip: str | None = None, subject: tuple[str, str] | None = None) -> None:
    """Sperre aufheben: frische Zähler für eine Adresse und/oder eine Sache."""
    if ip:
        _generation["ip:" + ip] = _generation.get("ip:" + ip, 0) + 1
    if subject and subject[0] and subject[1]:
        key = f"{subject[0]}:{subject[1]}"
        _generation[key] = _generation.get(key, 0) + 1


def _gip(ip: str) -> str:
    n = _generation.get("ip:" + ip)
    return f"{ip}#{n}" if n else ip


def _gsub(subject: tuple[str, str]) -> str:
    return str(_generation.get(f"{subject[0]}:{subject[1]}", 0)) if subject[0] else "0"


# --- Zählen -------------------------------------------------------------------


def too_many() -> AppError:
    return AppError(
        429,
        "RATE_LIMITED",
        "Zu viele Versuche. Bitte einen Moment warten und erneut probieren.",
    )


def _item(amount: int, window: int) -> RateLimitItemPerSecond:
    return RateLimitItemPerSecond(max(1, amount), window)


def _reached(
    db: Session | None, name: str, scope: str, ip: str, subject: tuple[str, str]
) -> None:
    """Grenze erreicht: protokollieren und sperren — oder nur beobachten."""
    observe = db is not None and observe_only(db)
    _record(name, scope, "hit", not observe, ip, subject)
    logger.warning(
        "Zugriffsgrenze %s (%s) erreicht: %s %s%s",
        name, scope, ip or "-", ":".join(subject), " — nur beobachtet" if observe else "",
    )
    if not observe:
        raise too_many()


def _near(name: str, scope: str, amount: int, window: int, ident: tuple[str, ...], ip: str) -> None:
    """Zähler je Adresse zu ≥ 80 % verbraucht → „fast erreicht“ vormerken."""
    remaining = _window.get_window_stats(_item(amount, window), name, *ident).remaining
    # Ganzzahlig rechnen: 10 * (1 - 0.8) wäre 1,9999… und verfehlte die 8 von 10.
    if amount >= 5 and remaining <= amount - int(amount * NEAR_SHARE):
        _record(name, scope, "near", False, ip, ("", ""))


def _spec(db: Session, name: str) -> tuple[int, int]:
    return _load(db)[name], LIMITS[name].window


def hit_const(
    amount: int, window: int, name: str, *key: str, subject: tuple[str, str] = ("", "")
) -> None:
    """Feste Grenze ohne Einstellung; 429, wenn erreicht. Sperrt immer."""
    if not enabled:
        return
    if not _window.hit(_item(amount, window), name, *key, _gsub(subject)):
        _reached(None, name, "const", "", subject)


def hit_key(db: Session, name: str, *key: str) -> None:
    """Je Sache (Code, Konto), ohne Adresse."""
    if not enabled:
        return
    amount, window = _spec(db, name)
    subject = _subject(name, key)
    if not _window.hit(_item(amount, window), name, "k", *key, _gsub(subject)):
        _reached(db, name, "key", "", subject)


def budget_error(scope: str, window: int) -> AppError:
    err = AppError(429, "BUDGET_EXCEEDED", BUDGET_MESSAGES[scope])
    err.headers = {"Retry-After": str(window)}
    return err


def _budget_reached(db: Session, name: str, scope: str, subject: tuple[str, str]) -> None:
    """Budget erreicht: protokollieren und sperren — oder nur beobachten."""
    cfg = _load(db)
    observe = bool(cfg[BUDGET_OBSERVE_KEY]) or bool(cfg[OBSERVE_KEY])
    _record(name, scope, "hit", not observe, "", subject)
    logger.warning(
        "Budget %s (%s) erreicht: %s%s",
        name, scope, ":".join(subject), " — nur beobachtet" if observe else "",
    )
    if not observe:
        raise budget_error(scope, BUDGETS[name].window)


def groups_on(db: Session) -> bool:
    return bool(_load(db)["_groups_on"])


def budgets_observed(db: Session) -> bool:
    """Budgets und Mail-Grenze schreiben nur mit (eigener oder allgemeiner Schalter)."""
    cfg = _load(db)
    return bool(cfg[BUDGET_OBSERVE_KEY]) or bool(cfg[OBSERVE_KEY])


def mail_limit(db: Session, name: str, gid: int | None) -> int:
    """Tagesgrenze für Mails: Abweichung der Gruppe vor dem Wert der Instanz."""
    cfg = _load(db)
    if gid is not None and cfg["_groups_on"]:
        own = cfg["_group_budgets"].get(gid, {})
        if name in own:
            return own[name]
    return cfg[name]


def record_hit(name: str, scope: str, blocked: bool, subject: tuple[str, str]) -> None:
    """Treffer einer Grenze ohne Adresse vormerken (Mail-Grenze)."""
    _record(name, scope, "hit", blocked, "", subject)


def budget_amount(db: Session, name: str, gid: int | None) -> int:
    """Wirksame Zahl je Konto: Abweichung der Gruppe vor dem Wert der Instanz."""
    cfg = _load(db)
    if gid is not None and cfg["_groups_on"]:
        own = cfg["_group_budgets"].get(gid, {})
        if name in own:
            return own[name]
    return cfg[name]


def hit_budget(db: Session, name: str, user) -> None:
    """Budget eines Kontos und seiner Gruppe zählen; 429 ``BUDGET_EXCEEDED``.

    ``user`` ist das ``User``-Objekt. Superadmins sind ausgenommen: Sie
    müssen eine Sperre aufheben können. Ohne Gruppen gibt es nur den Zähler
    je Konto.
    """
    if not enabled or user is None or getattr(user, "role", None) == "superadmin":
        return
    cfg = _load(db)
    gid = user.group_id if cfg["_groups_on"] else None
    amount = budget_amount(db, name, gid)
    window = BUDGETS[name].window
    email = (user.email or "").strip().lower()
    subject = ("account", email) if email else ("user", str(user.id))
    if not _window.hit(_item(amount, window), name, "u", str(user.id), _gsub(subject)):
        _budget_reached(db, name, "key", subject)
        return
    if gid is None:
        return
    group_subject = ("group", str(gid))
    total = amount * cfg[BUDGET_FACTOR_KEY]
    if not _window.hit(_item(total, window), name, "g", str(gid), _gsub(group_subject)):
        _budget_reached(db, name, "group", group_subject)


def hit_total(db: Session, name: str, ip: str) -> None:
    """Alle Vorgänge einer Adresse; Schulnetze bekommen den Faktor."""
    if not enabled:
        return
    amount, window = _spec(db, name)
    amount *= _factor(db, ip)
    ident = ("ip", _gip(ip))
    if not _window.hit(_item(amount, window), name, *ident):
        _reached(db, name, "total", ip, ("", ""))
        return
    _near(name, "total", amount, window, ident, ip)


def _scoped_keys(
    db: Session, name: str, ip: str, sub: tuple[str, ...], wide: str | None
) -> list[tuple[str, int, tuple[str, ...]]]:
    """``(Art, Zahl, Schlüssel)`` — eng, außen je Adresse, optional je Konto."""
    amount, _window_s = _spec(db, name)
    gen = _gsub(_subject(name, sub))
    keys = [
        ("in", amount, ("in", _gip(ip), *sub, gen)),
        ("out", amount * OUTER * _factor(db, ip), ("out", _gip(ip))),
    ]
    if wide is not None:
        keys.append(("wide", amount * OUTER, ("wide", wide, gen)))
    return keys


def _first_full(name: str, window: int, keys) -> str | None:
    for scope, amount, key in keys:
        if not _window.test(_item(amount, window), name, *key):
            return scope
    return None


def _count(name: str, window: int, keys, ip: str) -> None:
    for scope, amount, key in keys:
        _window.hit(_item(amount, window), name, *key)
        if scope == "out":
            _near(name, "out", amount, window, key, ip)


def hit_scoped(db: Session, name: str, ip: str, *sub: str) -> None:
    """Adresse + Sache, dazu der äußere Zähler je Adresse. Zählt jeden Vorgang."""
    if not enabled:
        return
    window = LIMITS[name].window
    keys = _scoped_keys(db, name, ip, sub, None)
    full = _first_full(name, window, keys)
    if full is not None:
        _reached(db, name, full, ip, _subject(name, sub))
        return
    _count(name, window, keys, ip)


def check_fails(db: Session, name: str, ip: str, *sub: str, wide: str | None = None) -> None:
    """429, wenn schon zu viele Fehlversuche gezählt sind. Zählt selbst nicht.

    ``wide`` ist die Sache ohne Adresse (das Konto): Fehlversuche von vielen
    Adressen auf dasselbe Konto fallen so auf.
    """
    if not enabled:
        return
    full = _first_full(name, LIMITS[name].window, _scoped_keys(db, name, ip, sub, wide))
    if full is not None:
        _reached(db, name, full, ip, _subject(name, sub))


def note_fail(db: Session, name: str, ip: str, *sub: str, wide: str | None = None) -> None:
    if not enabled:
        return
    _count(name, LIMITS[name].window, _scoped_keys(db, name, ip, sub, wide), ip)
