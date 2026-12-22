"""Demo-Instanz für Bildschirmfotos und Videos der Hilfe vorbereiten.

Läuft im App-Container eines **eigenen Demo-Stacks** (über die
Standardeingabe, siehe README.md daneben) — nie auf einer echten Instanz:

- bricht ab, wenn ``share_host`` schon auf etwas anderes als die Demo-Adresse
  zeigt oder wenn es ein Konto außerhalb von ``@demo.example.org`` gibt
- richtet die Instanz über ``services/demo_seed`` ein (erfundene Konten und
  Seiten), legt zwei weitere Lehrkräfte an und schaltet alle Funktionen ein,
  die in der Hilfe beschrieben sind
- vergibt allen Demo-Konten frische Zufallspasswörter und gibt sie als eine
  Zeile ``DOKU {json}`` aus (nur für diesen Lauf, nirgends gespeichert)

Für die Hilfe zu befristeten Konten gibt es zwei weitere erfundene Konten mit
je zwei Seiten: „Paul Kramer“ läuft in zehn Tagen ab (rotes Banner), „Greta
Sommer“ ist abgelaufen und gesperrt (Seite „Konto abgelaufen“).

Für die Anleitung „IServ einrichten“ gibt es den Admin „Jonas Winter“; die
Aufnahme-Skripte legen dafür die Gruppe „Realschule Musterstadt“ an und
räumen sie danach wieder ab.

Mit ``DOKU_EXPIRE=<share_id>`` in der Umgebung setzt es zusätzlich den Ablauf
dieser Freigabe in die Vergangenheit (für das Bild „abgelaufen“).
"""
import json
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.db import SessionLocal
from app.models import Page, PageShare, User
from app.services import (
    account_expiry,
    demo_seed,
    legal,
    localtime,
    pages as pages_service,
    settings as settings_repo,
    storage,
    tour,
)
from app.services.crypto import hash_password

SHARE_HOST = "share.demo.example.org"
PAGES_HOST = "pages.demo.example.org"

EXTRA_TEACHERS = (
    ("mira.schulte", "Mira", "Schulte"),
    ("jonas.peters", "Jonas", "Peters"),
    ("paul.kramer", "Paul", "Kramer"),
    ("greta.sommer", "Greta", "Sommer"),
)
# Admin einer Gruppe (Hilfe „IServ einrichten“, Video ``admin-iserv``).
GROUP_ADMIN = ("jonas.winter", "Jonas", "Winter")
# Befristete Konten: läuft bald ab / ist abgelaufen.
EXPIRING = "paul.kramer"
EXPIRED = "greta.sommer"
EXPIRY_PAGES = {
    EXPIRING: (
        ("Wortarten – Übung", "<p>Ordne die Wörter den Wortarten zu.</p>"),
        ("Lesetagebuch – Vorlage", "<p>Notiere nach jedem Kapitel drei Sätze.</p>"),
    ),
    EXPIRED: (
        ("Prozentrechnen – Stationen", "<p>Bearbeite die Stationen 1 bis 4.</p>"),
        ("Geometrie – Dreiecke", "<p>Zeichne die Dreiecke nach den Angaben.</p>"),
    ),
}
NAMES = {
    "admin": ("Ada", "Albrecht"),
    "lehrkraft1": ("Lena", "Berger"),
    "lehrkraft2": ("Tom", "Wiese"),
}
SWITCHES = {
    "transfers_enabled": True,
    "responses_enabled": True,
    "scorm_enabled": True,
    "video_enabled": True,
    "backups_enabled": True,
    "api_tokens_enabled": True,
    "mcp_enabled": True,
    "mcp_skills_enabled": True,
    "partner_apps_enabled": True,
    "signup_codes_enabled": True,
    "updates_ui_enabled": True,
    "privacy_check_enabled": True,
    "expiry_reminders_enabled": True,
    "admin_2fa_policy": "off",
    "superadmin_2fa_policy": "off",
    "theme_color": "#0d6efd",
    "app_name": "HTMLShare",
    "admin_contact_name": "Ada Albrecht",
    # Seit 0.38 aus; die Bilder zeigen die Linksammlung.
    "links_enabled": True,
    # Seit 0.45 aus; die Bilder zeigen Mein Wissen.
    "knowledge_enabled": True,
    # Seit Migration 0052 ohne Vorgabe; im Bild steht eine erfundene Adresse.
    "feedback_recipient": "feedback@demo.example.org",
    "account_expiry_note": "Fragen zu deinem Konto? Wende dich an Ada Albrecht (Administration).",
}

with SessionLocal() as db:
    current = settings_repo.get_scalar(db, "share_host", "") or ""
    if current not in ("", SHARE_HOST):
        sys.exit(f"Abbruch: share_host ist '{current}' — das ist kein Demo-Stack.")
    env = {demo_seed.ENV_FLAG: "1"}
    try:
        demo_seed.seed(
            db, share_host=SHARE_HOST, pages_host=PAGES_HOST, app_name="HTMLShare", environ=env
        )
    except demo_seed.SeedRefused as exc:
        sys.exit(f"Abbruch: {exc}")

    for local, first, last in (*EXTRA_TEACHERS, GROUP_ADMIN):
        email = f"{local}@{demo_seed.DEMO_DOMAIN}"
        exists = db.execute(
            select(User).where(func.lower(User.email) == email)
        ).scalar_one_or_none()
        if exists is None:
            db.add(
                User(
                    email=email,
                    first_name=first,
                    last_name=last,
                    password_hash=hash_password(secrets.token_urlsafe(12)),
                    role="admin" if local == GROUP_ADMIN[0] else "teacher",
                    is_active=True,
                    must_change_pw=False,
                )
            )
    db.flush()

    for key, value in SWITCHES.items():
        settings_repo.set_value(db, key, value)

    terms = legal.get_current_terms(db)
    accounts = {}
    users = db.execute(
        select(User).where(func.lower(User.email).like(f"%@{demo_seed.DEMO_DOMAIN}"))
    ).scalars()
    for user in users:
        local = user.email.split("@", 1)[0]
        if local in NAMES:
            user.first_name, user.last_name = NAMES[local]
        password = secrets.token_urlsafe(12)
        user.password_hash = hash_password(password)
        user.must_change_pw = False
        user.terms_accepted_version = terms.version
        user.terms_accepted_at = datetime.now(timezone.utc)
        user.tour_seen_version = tour.TOUR_VERSION
        accounts[local] = {"id": user.id, "email": user.email, "password": password}

    # Befristete Konten: je zwei Seiten, dann Datum setzen bzw. sperren.
    today = localtime.today()
    for local, samples in EXPIRY_PAGES.items():
        user = db.execute(
            select(User).where(func.lower(User.email) == f"{local}@{demo_seed.DEMO_DOMAIN}")
        ).scalar_one()
        has_pages = db.execute(
            select(func.count(Page.id)).where(Page.user_id == user.id)
        ).scalar_one()
        if not has_pages:
            quota = storage.effective_quota_mb(db, user)
            for title, body in samples:
                pages_service.create_page(
                    db,
                    user_id=user.id,
                    quota_mb=quota,
                    title=title,
                    content=demo_seed._page(title, body),
                    upload_filename="index.html",
                    is_public=True,
                    note="seed-demo",
                )
        if local == EXPIRING:
            user.valid_until = today + timedelta(days=10)
            # Hat der Ablauf-Dienst das Konto seit dem letzten Lauf gesperrt,
            # wieder freigeben: Es soll nur das rote Banner zeigen.
            user.expired_at = None
            user.is_active = True
        elif user.expired_at is None:
            user.valid_until = today - timedelta(days=3)
            db.flush()
            account_expiry.lock(db, user)

    expire = os.environ.get("DOKU_EXPIRE")
    if expire:
        share = db.get(PageShare, int(expire))
        if share is not None:
            share.expires_at = datetime.now(timezone.utc) - timedelta(days=3)

    # Verlauf der Zugriffsgrenzen (Bild konfiguration-5): erfundene Einträge
    # der letzten 24 Stunden. Im Demo-Stack sind die Grenzen selbst aus.
    from app.models import ThrottleEvent

    db.execute(ThrottleEvent.__table__.delete())
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    demo_events = [
        # (Stunden zurück, Grenze, Art, Stufe, Adresse, Art der Sache, Sache, Zahl)
        (21, "limit_login_ip", "total", "near", "203.0.113.40", "", "", 6),
        (20, "limit_login_ip", "total", "hit", "203.0.113.40", "", "", 14),
        (20, "limit_unlock_ip", "total", "near", "203.0.113.40", "", "", 9),
        (19, "limit_login_ip", "total", "hit", "203.0.113.40", "", "", 5),
        (16, "limit_login_fail", "in", "hit", "198.51.100.23", "account", "m.beispiel@demo.example.org", 4),
        (9, "limit_login_fail", "wide", "hit", "192.0.2.14", "account", "t.muster@demo.example.org", 7),
        (9, "limit_login_fail", "wide", "hit", "192.0.2.77", "account", "t.muster@demo.example.org", 5),
        (8, "limit_login_fail", "wide", "hit", "192.0.2.131", "account", "t.muster@demo.example.org", 6),
        (3, "limit_login_ip", "total", "hit", "203.0.113.40", "", "", 8),
        (2, "limit_login_ip", "total", "near", "203.0.113.40", "", "", 11),
    ]
    for hours, name, scope, level, ip, kind, ref, count in demo_events:
        at = now - timedelta(hours=hours) + timedelta(minutes=10)
        db.add(ThrottleEvent(
            bucket=at, limit_name=name, scope=scope, level=level, blocked=level == "hit",
            ip=ip, subject_kind=kind, subject_ref=ref, count=count, last_at=at,
        ))

    db.commit()
    print("DOKU " + json.dumps({"accounts": accounts}))
