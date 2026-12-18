"""Inhalts-Signale des Datenschutz-Checks über alle aktiven Seiten zählen.


Rechnet ``privacy_check.analyse`` für die aktive Version jeder lebenden Seite
und gibt nur Zahlen aus: je Signal die Seiten, je Konto die Seiten je Signal.
**Schreibt nichts** (kein Bericht, kein Commit) und gibt weder Titel noch
Inhalte aus. Gedacht für den Betreiber nach einem Update: Wen sollte ich
ansprechen, und wie viele Fehlalarme sind zu erwarten?

Aufruf im App-Container, über die Standardeingabe:

    docker compose exec -T -e PYTHONPATH=/app app python - < scripts/inhalts_auswertung.py
"""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import select

from app.db import SessionLocal
from app.models import Page, PageShare, User
from app.services import privacy_check, storage

SIGNALS = privacy_check.SIGNALS


def main() -> None:
    pages = 0
    per_signal: Counter[str] = Counter()
    per_signal_open: Counter[str] = Counter()
    per_user: dict[int, Counter[str]] = defaultdict(Counter)
    errors = 0

    with SessionLocal() as db:
        own = privacy_check.own_hosts(db)
        # Öffentlich ohne Passwort erreichbar — der Fall, auf den es ankommt.
        open_pages = {
            s.page_id
            for s in db.execute(
                select(PageShare).where(
                    PageShare.deleted_at.is_(None), PageShare.is_public.is_(True)
                )
            ).scalars()
            if not s.password_hash
        }
        for page in db.execute(select(Page).where(Page.deleted_at.is_(None))).scalars():
            vdir = Path(storage._version_dir(page.uuid, page.active_version))
            if not vdir.is_dir():
                continue
            report = privacy_check.analyse(vdir, page.entry_file, own)
            if report.get("level") == "error":
                errors += 1
                continue
            pages += 1
            for signal in report.get("signals") or []:
                per_signal[signal] += 1
                per_user[page.user_id][signal] += 1
                if page.id in open_pages:
                    per_signal_open[signal] += 1
        names = {
            u.id: f"{u.first_name} {u.last_name}".strip() or f"Konto {u.id}"
            for u in db.execute(select(User).where(User.id.in_(list(per_user)))).scalars()
        }

    print(f"Seiten geprüft: {pages} (nicht prüfbar: {errors})")
    print()
    print("Signal | Seiten | davon öffentlich ohne Passwort")
    for signal in SIGNALS:
        print(f"{signal} | {per_signal[signal]} | {per_signal_open[signal]}")
    print()
    print("Konto | " + " | ".join(SIGNALS))
    # „name“ allein ist kein Anlass, jemanden anzusprechen.
    rows = [
        (uid, counts)
        for uid, counts in per_user.items()
        if any(counts[s] for s in SIGNALS if s != "name")
    ]
    rows.sort(key=lambda r: (-r[1]["teacher"], -r[1]["submission"], -r[1]["teacher_maybe"], r[0]))
    for uid, counts in rows:
        print(f"{names.get(uid, uid)} (ID {uid}) | " + " | ".join(str(counts[s]) for s in SIGNALS))
    if not rows:
        print("(kein Konto mit Lehrermaterial oder Abgabe-Code)")


main()
