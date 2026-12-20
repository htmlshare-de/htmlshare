"""Startprüfung der Einstellungen (``python -m app.doctor``).

Prüft die ``.env`` (mit ``--env PFAD``) oder die Umgebung des Containers und
nennt jeden Befund mit Schlüssel, Zeile und Vorschlag. Dieselben Regeln laufen
beim Start der App; in diesem Release wird nur gewarnt, die App startet
immer. Werte, besonders Geheimnisse, stehen nie in einem Befund.

Exit 0 ohne Fehler, 1 mit mindestens einem Fehler.
"""
from __future__ import annotations

import argparse
import ipaddress
import logging
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, Mapping

log = logging.getLogger(__name__)

FEHLER = "fehler"
WARNUNG = "warnung"

PLACEHOLDER_KEYS = ("APP_SECRET", "ENCRYPTION_KEY", "POSTGRES_PASSWORD", "RENDERER_TOKEN")
CHECKED_KEYS = (
    "APP_SECRET", "ENCRYPTION_KEY", "POSTGRES_PASSWORD", "RENDERER_TOKEN",
    "TRANSCODER_TOKEN", "TRUSTED_PROXIES", "PREVIEWS_ENABLED", "DATABASE_URL",
    "YTFETCH_TOKEN", "COMPOSE_PROFILES",
)
_PLACEHOLDER = re.compile(r"change[-_]?me", re.IGNORECASE)
_URL_BREAKERS = set("@:/?#%")
_HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)+$")
_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")


@dataclass(frozen=True)
class Finding:
    level: str
    key: str
    message: str
    hint: str
    line: int | None = None

    def as_text(self) -> str:
        where = f" (Zeile {self.line})" if self.line else ""
        return f"{self.level.upper()} {self.key}{where}: {self.message} → {self.hint}"


# Ergebnis der letzten Prüfung beim Start (für Admin → Updates und Wartung).
STARTUP: list[Finding] = []


def _truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in ("1", "true", "yes", "on")


def check_values(values: Mapping[str, str], lines: Mapping[str, int] | None = None) -> list[Finding]:
    """Regeln für die Werte selbst, gleich ob aus Datei oder Umgebung."""
    lines = lines or {}
    out: list[Finding] = []

    def add(level: str, key: str, message: str, hint: str) -> None:
        out.append(Finding(level, key, message, hint, lines.get(key)))

    for key in CHECKED_KEYS:
        value = values.get(key)
        if value and value.lstrip().startswith("#"):
            add(WARNUNG, key, "Der Wert beginnt mit „#“ und ist vermutlich ein Kommentar.",
                "Kommentare in eine eigene Zeile schreiben.")
    for key in PLACEHOLDER_KEYS:
        if _PLACEHOLDER.search(values.get(key) or ""):
            add(FEHLER, key, "Hier steht noch der Platzhalter aus .env.example.",
                "Einen eigenen Wert erzeugen, z. B. mit: openssl rand -hex 32")
    key_hex = values.get("ENCRYPTION_KEY")
    if key_hex is not None and not _PLACEHOLDER.search(key_hex):
        if not re.fullmatch(r"[0-9a-fA-F]{64}", key_hex.strip()):
            add(FEHLER, "ENCRYPTION_KEY", "Der Schlüssel muss genau 64 Hex-Zeichen lang sein.",
                "Mit openssl rand -hex 32 erzeugen. Einen schon benutzten Schlüssel nie ändern, "
                "sonst sind gespeicherte Geheimnisse nicht mehr lesbar.")
    secret = values.get("APP_SECRET")
    if secret is not None and not _PLACEHOLDER.search(secret) and len(secret.strip()) < 32:
        add(WARNUNG, "APP_SECRET", "Das Geheimnis ist kürzer als 32 Zeichen.",
            "Mit openssl rand -hex 32 einen längeren Wert erzeugen.")
    proxies = values.get("TRUSTED_PROXIES")
    if proxies is not None:
        items = [p.strip() for p in proxies.split(",") if p.strip()]
        if "*" in items:
            add(WARNUNG, "TRUSTED_PROXIES", "„*“ vertraut jeder Absenderadresse.",
                "Nur die Adresse des Reverse Proxy eintragen, z. B. 10.0.0.5 oder 10.0.0.0/24.")
        for item in (i for i in items if i != "*"):
            try:
                ipaddress.ip_network(item, strict=False)
            except ValueError:
                add(WARNUNG, "TRUSTED_PROXIES", "Ein Eintrag ist keine IP-Adresse und kein Netz.",
                    "Einträge mit Komma trennen, z. B. 127.0.0.1,10.0.0.5")
                break
    if _truthy(values.get("PREVIEWS_ENABLED", "true")) and "RENDERER_TOKEN" in values \
            and not (values.get("RENDERER_TOKEN") or "").strip():
        add(WARNUNG, "RENDERER_TOKEN", "Vorschaubilder sind an, aber das Token fehlt.",
            "Ein Token setzen (openssl rand -hex 32) oder PREVIEWS_ENABLED=false.")
    # Offline-Kopie von YouTube (ADR 0014): Profil an, aber ytfetch ohne Kennwort.
    profiles = {p.strip() for p in (values.get("COMPOSE_PROFILES") or "").split(",")}
    if "youtube-offline" in profiles and not (values.get("YTFETCH_TOKEN") or "").strip():
        add(WARNUNG, "YTFETCH_TOKEN", "Das Profil youtube-offline ist an, aber das Token fehlt.",
            "Ein Token setzen (openssl rand -hex 32) oder das Profil aus COMPOSE_PROFILES nehmen.")
    return out


def check_file(path: Path) -> list[Finding]:
    """Die .env als Datei: Zeilenenden, Kommentare hinter Werten, dann die Werte."""
    raw = path.read_bytes()
    out: list[Finding] = []
    if b"\r\n" in raw:
        first = raw.split(b"\r\n", 1)[0].count(b"\n") + 1
        out.append(Finding(FEHLER, "Datei", "Die Datei hat Windows-Zeilenenden.",
                           "Mit dos2unix .env umwandeln oder im Editor auf LF stellen.", first))
    values: dict[str, str] = {}
    lines: dict[str, int] = {}
    for no, line in enumerate(raw.decode("utf-8", errors="replace").splitlines(), start=1):
        m = _LINE.match(line.rstrip("\r"))
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        quoted = len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'"
        if not quoted and re.search(r"\s#", value) and key in CHECKED_KEYS:
            out.append(Finding(WARNUNG, key, "Hinter dem Wert steht ein Kommentar.",
                               "Kommentar in eine eigene Zeile; nicht jedes Werkzeug liest ihn gleich.",
                               no))
        values[key] = value[1:-1] if quoted else value
        lines[key] = no
    out += check_values(values, lines)
    pw = values.get("POSTGRES_PASSWORD")
    if pw and not _PLACEHOLDER.search(pw) and _URL_BREAKERS & set(pw):
        out.append(Finding(FEHLER, "POSTGRES_PASSWORD",
                           "Das Passwort enthält eines der Zeichen @ : / ? # %.",
                           "Diese Zeichen zerbrechen die DATABASE_URL. Ein Passwort nur aus "
                           "Buchstaben und Ziffern wählen (openssl rand -hex 24).",
                           lines.get("POSTGRES_PASSWORD")))
    return out


def check_environment(environ: Mapping[str, str]) -> list[Finding]:
    """Die Umgebung des Containers (ohne Datei, ohne Zeilennummern)."""
    values = {k: environ[k] for k in CHECKED_KEYS if k in environ}
    out = check_values(values)
    url = values.get("DATABASE_URL")
    if url:
        from sqlalchemy.engine import make_url

        try:
            parsed = make_url(url)
            if not parsed.host or not parsed.database:
                raise ValueError
        except Exception:  # noqa: BLE001 — jede Form von unlesbar
            out.append(Finding(FEHLER, "DATABASE_URL", "Die Adresse der Datenbank ist nicht lesbar.",
                               "Meist enthält POSTGRES_PASSWORD eines der Zeichen @ : / ? # %."))
    return out


def check_hosts(db) -> list[Finding]:
    """share- und pages-Host aus der Datenbank, erst nach dem Einrichten."""
    from .services import settings as settings_repo

    if not settings_repo.is_setup_complete(db):
        return []
    share = (settings_repo.get_scalar(db, "share_host", "") or "").strip().lower()
    pages = (settings_repo.get_scalar(db, "pages_host", "") or "").strip().lower()
    out: list[Finding] = []
    for key, host in (("share_host", share), ("pages_host", pages)):
        if not host:
            out.append(Finding(FEHLER, key, "Der Host fehlt.",
                               "Unter Admin → Einstellungen → Allgemein eintragen."))
        elif not _HOSTNAME.match(host):
            out.append(Finding(FEHLER, key, "Der Host ist kein gültiger Name.",
                               "Nur den Namen eintragen, ohne https:// und ohne Pfad."))
    if share and share == pages:
        out.append(Finding(FEHLER, "pages_host", "share- und pages-Host sind gleich.",
                           "Für freigegebene Seiten einen eigenen Namen nehmen, z. B. pages.<domain>."))
    return out


def summary(db) -> str:
    """Eine Zeile für das Protokoll beim Start, ohne Geheimnisse."""
    from .services import settings as settings_repo
    from .services.storage import UPLOAD_ROOT
    from .version import APP_VERSION, git_commit

    def onoff(flag: bool) -> str:
        return "an" if flag else "aus"

    get = settings_repo.get_scalar
    return (
        f"Start: HTMLShare {APP_VERSION} ({git_commit()}), "
        f"share={get(db, 'share_host', '') or '–'}, pages={get(db, 'pages_host', '') or '–'}, "
        f"Speicher={UPLOAD_ROOT}, Mail={onoff(bool(get(db, 'mail_configured', False)))}, "
        f"IServ={onoff(bool(get(db, 'iserv_enabled', False)))}, "
        f"Gruppen={onoff(bool(get(db, 'groups_enabled', False)))}"
    )


def run_startup(db, environ: Mapping[str, str] | None = None) -> list[Finding]:
    """Beim Start: prüfen, protokollieren, für die Admin-Karte merken. Wirft nie."""
    findings: list[Finding] = []
    try:
        findings = check_environment(os.environ if environ is None else environ)
        findings += check_hosts(db)
        log.info(summary(db))
    except Exception:  # noqa: BLE001 — die Prüfung darf den Start nie aufhalten
        db.rollback()
        log.warning("Startprüfung konnte nicht vollständig laufen", exc_info=True)
    for f in findings:
        log.warning("Startprüfung: %s", f.as_text())
    STARTUP[:] = findings
    return findings


def as_dicts(findings: Iterable[Finding]) -> list[dict]:
    return [asdict(f) for f in findings]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.doctor", description=__doc__.split("\n")[0])
    parser.add_argument(
        "--env", type=Path,
        help="Pfad zur .env, auch /dev/stdin (sonst: Umgebung des Containers)",
    )
    args = parser.parse_args(argv)
    if args.env:
        if not args.env.exists():  # auch /dev/stdin
            print(f"Datei nicht gefunden: {args.env}", file=sys.stderr)
            return 1
        findings = check_file(args.env)
    else:
        findings = check_environment(os.environ)
        try:
            from .db import SessionLocal

            with SessionLocal() as db:
                findings += check_hosts(db)
        except Exception:  # noqa: BLE001 — ohne DB nur die Umgebung
            print("Hinweis: Datenbank nicht erreichbar, Hosts nicht geprüft.", file=sys.stderr)
    for f in findings:
        print(f.as_text())
    if not findings:
        print("Keine Befunde.")
    return 1 if any(f.level == FEHLER for f in findings) else 0


if __name__ == "__main__":
    sys.exit(main())
