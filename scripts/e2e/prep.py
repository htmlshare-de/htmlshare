"""Test-Stack für den Browser-Test vorbereiten (siehe README.md daneben).

Läuft im App-Container eines **Test-Stacks**. Setzt für das erste
Admin-Konto ein frisches Zufallspasswort, nimmt die Nutzungsbedingungen an,
schaltet „Eingaben speichern“ ein und gibt die Zugangsdaten als eine Zeile
``E2E {json}`` aus. Weigert sich, wenn ``share_host`` nicht ``localhost`` ist
— so kann es nie eine echte Instanz treffen.
"""
import json
import secrets
import sys
from datetime import datetime, timezone

from sqlalchemy import select

from app.db import SessionLocal
from app.models import User
from app.services import legal, settings as settings_repo, tour
from app.services.crypto import hash_password

with SessionLocal() as db:
    if settings_repo.get_scalar(db, "share_host") != "localhost":
        sys.exit("Abbruch: share_host ist nicht 'localhost' — das ist kein Test-Stack.")
    user = db.execute(
        select(User).where(User.role == "admin", User.deleted_at.is_(None)).order_by(User.id)
    ).scalars().first()
    if user is None:
        sys.exit("Abbruch: kein Admin-Konto — erst den Setup-Wizard durchlaufen.")
    password = secrets.token_urlsafe(12)
    user.password_hash = hash_password(password)
    user.must_change_pw = False
    user.terms_accepted_version = legal.get_current_terms(db).version
    user.terms_accepted_at = datetime.now(timezone.utc)
    user.tour_seen_version = tour.TOUR_VERSION
    settings_repo.set_value(db, "responses_enabled", True)
    db.commit()
    print("E2E " + json.dumps({"email": user.email, "password": password}))
