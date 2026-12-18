"""Dummy-Daten für die Test-Instanz (``python -m app.cli seed-demo``).

Die Test-Instanz
``test`` kann auf einem Schul-Host laufen und bekommt deshalb **nur**
Dummy-Daten — keine Kopie einer echten Instanz, nichts aus der Schule.

Der Seed richtet eine frische Instanz ohne Wizard ein (Hosts, Name, Mail an
Mailpit), legt drei Konten unter ``@demo.example.org`` an (RFC 2606:
reserviert, nimmt keine Mail an; ``.invalid`` lehnt die Prüfung der
E-Mail-Adressen beim Login ab) und gibt
jedem Lehrkraft-Konto zwei Beispielseiten.

Schutz vor einem Lauf auf einer echten Instanz:

- Ohne Umgebungsvariable ``HTMLSHARE_DEMO_SEED=1`` bricht er ab. Die setzt
  nur ``deploy/test-instance/compose.test.yml``.
- Gibt es schon ein Konto außerhalb von ``@demo.example.org``, bricht er ab.

Mehrfach aufrufen ist harmlos: Bestehende Demo-Konten und ihre Seiten
bleiben, nur Fehlendes kommt dazu. Passwörter entstehen zufällig und
erscheinen genau einmal in der Ausgabe (``--reset-passwords`` vergibt neue).
"""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Page, User
from . import audit, groups, hosts, pages as pages_service, settings as settings_repo, storage
from .crypto import hash_password

DEMO_DOMAIN = "demo.example.org"
ENV_FLAG = "HTMLSHARE_DEMO_SEED"


class SeedRefused(Exception):
    """Der Seed verweigert den Lauf; nichts wurde geschrieben."""


@dataclass(frozen=True)
class DemoAccount:
    local: str
    first_name: str
    last_name: str
    role: str

    @property
    def email(self) -> str:
        return f"{self.local}@{DEMO_DOMAIN}"


ACCOUNTS: tuple[DemoAccount, ...] = (
    DemoAccount("admin", "Ada", "Admin", "superadmin"),
    DemoAccount("lehrkraft1", "Lena", "Lehrkraft", "teacher"),
    DemoAccount("lehrkraft2", "Tom", "Test", "teacher"),
)


def _page(title: str, body: str) -> bytes:
    """Kleine, eigenständige HTML-Seite ohne externe Quellen."""
    return (
        "<!doctype html>\n<html lang=\"de\">\n<head>\n<meta charset=\"utf-8\">\n"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
        f"<title>{title}</title>\n"
        "<style>body{font-family:system-ui,sans-serif;max-width:40rem;margin:2rem auto;"
        "padding:0 1rem;line-height:1.5}h1{color:#0d6efd}.hinweis{color:#666;"
        "font-size:.9rem;border-top:1px solid #ddd;margin-top:2rem;padding-top:.5rem}</style>\n"
        "</head>\n<body>\n"
        f"<h1>{title}</h1>\n{body}\n"
        "<p class=\"hinweis\">Beispielseite der Test-Instanz — erfundene Inhalte.</p>\n"
        "</body>\n</html>\n"
    ).encode("utf-8")


# (Titel, Inhalt, öffentlich) je Lehrkraft-Konto
# Für die Hilfe-Screenshots: dieses Arbeitsblatt zeigt den PDF-Knopf
# (services/page_pdf.py). Alle anderen Seiten bleiben ohne.
PDF_SAMPLE_TITLES = {"Bruchrechnen – Übungsblatt"}

SAMPLE_PAGES: dict[str, tuple[tuple[str, bytes, bool], ...]] = {
    "lehrkraft1": (
        (
            "Bruchrechnen – Übungsblatt",
            _page(
                "Bruchrechnen – Übungsblatt",
                "<ol><li>1/2 + 1/4 = ?</li><li>3/5 · 10 = ?</li><li>2/3 : 4 = ?</li></ol>\n"
                "<details><summary>Lösungen</summary><p>3/4 · 6 · 1/6</p></details>",
            ),
            True,
        ),
        (
            "Wochenplan 7b",
            _page(
                "Wochenplan 7b",
                "<table><tr><th>Tag</th><th>Aufgabe</th></tr>"
                "<tr><td>Mo</td><td>Buch S. 12, Nr. 1–3</td></tr>"
                "<tr><td>Mi</td><td>Arbeitsblatt Brüche</td></tr></table>",
            ),
            False,
        ),
    ),
    "lehrkraft2": (
        (
            "Photosynthese – Steckbrief",
            _page(
                "Photosynthese – Steckbrief",
                "<p>Pflanzen bauen aus Kohlenstoffdioxid und Wasser mit Licht Zucker auf.</p>\n"
                "<p><strong>Formel:</strong> 6 CO₂ + 6 H₂O → C₆H₁₂O₆ + 6 O₂</p>",
            ),
            True,
        ),
        (
            "Quiz: Hauptstädte",
            _page(
                "Quiz: Hauptstädte",
                "<p id=\"frage\">Hauptstadt von Frankreich?</p>\n"
                "<button onclick=\"document.getElementById('a').hidden=false\">Lösung</button>\n"
                "<p id=\"a\" hidden>Paris</p>",
            ),
            False,
        ),
    ),
}


@dataclass
class SeedResult:
    created_users: list[str] = field(default_factory=list)
    passwords: dict[str, str] = field(default_factory=dict)
    created_pages: list[str] = field(default_factory=list)
    configured: bool = False


def check_allowed(db: Session, environ: dict[str, str] | None = None) -> None:
    """Wirft ``SeedRefused``, wenn das keine Test-Instanz ist."""
    env = os.environ if environ is None else environ
    if env.get(ENV_FLAG) != "1":
        raise SeedRefused(
            f"seed-demo läuft nur auf der Test-Instanz ({ENV_FLAG}=1 fehlt, "
            "gesetzt von deploy/test-instance/compose.test.yml)."
        )
    foreign = db.execute(
        select(func.count(User.id)).where(
            User.is_system.is_(False),
            User.email.is_not(None),
            func.lower(User.email).not_like(f"%@{DEMO_DOMAIN}"),
        )
    ).scalar_one()
    anonymous = db.execute(
        select(func.count(User.id)).where(User.is_system.is_(False), User.email.is_(None))
    ).scalar_one()
    if foreign or anonymous:
        raise SeedRefused(
            f"In der Datenbank gibt es {foreign + anonymous} Konto/Konten außerhalb von "
            f"@{DEMO_DOMAIN}. seed-demo schreibt nur in eine Instanz mit Dummy-Daten."
        )


def _configure(
    db: Session,
    *,
    share_host: str,
    pages_host: str,
    mail_host: str,
    mail_port: int,
    app_name: str,
) -> None:
    """Was sonst der Wizard setzt — Mail ohne Anmeldung an Mailpit."""
    settings_repo.set_value(db, "share_host", hosts.normalize_host(share_host, "share_host"))
    settings_repo.set_value(db, "pages_host", hosts.normalize_host(pages_host, "pages_host"))
    settings_repo.set_value(db, "app_name", app_name)
    settings_repo.set_value(db, "theme_color", "#6f42c1")
    settings_repo.set_value(db, "mail_host", mail_host)
    settings_repo.set_value(db, "mail_port", mail_port)
    settings_repo.delete(db, "mail_user")
    settings_repo.delete(db, "mail_password")
    settings_repo.set_value(db, "mail_from", f"htmlshare-test@{DEMO_DOMAIN}")
    settings_repo.set_value(db, "mail_security", "none")
    settings_repo.set_value(db, "mail_starttls", False)
    settings_repo.set_value(db, "mail_configured", True)
    settings_repo.set_value(db, "setup_step", 6)
    settings_repo.mark_setup_complete(db)


def seed(
    db: Session,
    *,
    share_host: str,
    pages_host: str,
    mail_host: str = "mailpit",
    mail_port: int = 1025,
    app_name: str = "HTMLShare Test",
    reset_passwords: bool = False,
    environ: dict[str, str] | None = None,
) -> SeedResult:
    """Dummy-Daten anlegen. Der Caller commitet."""
    check_allowed(db, environ)
    result = SeedResult()

    if not settings_repo.is_setup_complete(db):
        _configure(
            db,
            share_host=share_host,
            pages_host=pages_host,
            mail_host=mail_host,
            mail_port=mail_port,
            app_name=app_name,
        )
        result.configured = True

    users: dict[str, User] = {}
    for acc in ACCOUNTS:
        user = db.execute(
            select(User).where(func.lower(User.email) == acc.email, User.deleted_at.is_(None))
        ).scalar_one_or_none()
        if user is None:
            password = secrets.token_urlsafe(12)
            user = User(
                email=acc.email,
                first_name=acc.first_name,
                last_name=acc.last_name,
                password_hash=hash_password(password),
                role=acc.role,
                is_active=True,
                must_change_pw=False,
                group_id=groups.default_id(db),
            )
            db.add(user)
            db.flush()
            audit.write(
                db,
                action="user.created",
                target_type="user",
                target_id=user.id,
                payload={"email": acc.email, "role": acc.role, "via": "seed-demo"},
            )
            result.created_users.append(acc.email)
            result.passwords[acc.email] = password
        elif reset_passwords:
            password = secrets.token_urlsafe(12)
            user.password_hash = hash_password(password)
            result.passwords[acc.email] = password
        users[acc.local] = user

    for local, samples in SAMPLE_PAGES.items():
        user = users[local]
        has_pages = db.execute(
            select(func.count(Page.id)).where(Page.user_id == user.id)
        ).scalar_one()
        if has_pages:
            continue
        quota = storage.effective_quota_mb(db, user)
        for title, content, public in samples:
            created = pages_service.create_page(
                db,
                user_id=user.id,
                quota_mb=quota,
                title=title,
                content=content,
                upload_filename="index.html",
                is_public=public,
                note="seed-demo",
            )
            if title in PDF_SAMPLE_TITLES:
                created.page.pdf_enabled = True
            audit.write(
                db,
                action="page.created",
                actor_user_id=user.id,
                target_type="page",
                target_id=created.page.id,
                payload={"title": title, "via": "seed-demo"},
            )
            result.created_pages.append(f"{user.email}: {title}")
    return result
