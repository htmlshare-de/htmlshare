"""Kommandozeile für den Betrieb (Notzugang).

Aufruf im Container::

    docker compose exec app python -m app.cli reset-2fa <email>
    docker compose exec app python -m app.cli grant-superadmin <email>
    docker compose exec app python -m app.cli revoke-superadmin <email>
    docker compose exec app python -m app.cli seed-demo --share-host … --pages-host …

``reset-2fa`` setzt die Zwei-Faktor-Anmeldung eines Kontos zurück (Secret und
Wiederherstellungscodes gelöscht, Bestätigung aller Sitzungen aufgehoben) —
für den Fall, dass der einzige Superadmin sein Handy und seine Codes verloren
hat (Notzugang). Audit
``user.2fa.reset`` mit ``via: "cli"``.

``grant-superadmin`` / ``revoke-superadmin`` machen ein Konto zum Superadmin
bzw. stufen es zum Admin herab (ADR 0009). Der letzte aktive
Superadmin lässt sich nicht herabstufen. Audit ``user.role_changed`` mit
``via: "cli"``. Die früheren Befehle ``grant-updates``/``revoke-updates``
verweisen darauf — das Recht „Updates“ hat seit Migration 0032 jeder
Superadmin.

``seed-demo`` füllt die Test-Instanz mit Dummy-Konten und Beispielseiten und
richtet sie ohne Wizard ein (``services/demo_seed.py``). Er läuft nur mit
``HTMLSHARE_DEMO_SEED=1`` und nur, solange es keine echten Konten gibt.
"""
from __future__ import annotations

import argparse
import sys


def _reset_2fa(email: str) -> int:
    from .db import SessionLocal
    from .services import mfa

    with SessionLocal() as db:
        user, existed = mfa.reset_by_email(db, email)
        if user is None:
            print(f"Kein aktives Konto mit der E-Mail {email!r} gefunden.", file=sys.stderr)
            return 1
        db.commit()
    if existed:
        print(
            f"Zwei-Faktor-Anmeldung für {email} zurückgesetzt. "
            "Das Konto kann sie im Profil neu einrichten."
        )
    else:
        print(f"Für {email} war keine Zwei-Faktor-Anmeldung eingerichtet. Nichts geändert.")
    return 0


def _set_superadmin(email: str, grant: bool) -> int:
    from sqlalchemy import func, select

    from .db import SessionLocal
    from .models import User
    from .services import audit, permissions

    with SessionLocal() as db:
        user = db.execute(
            select(User).where(
                func.lower(User.email) == email.strip().lower(), User.deleted_at.is_(None)
            )
        ).scalar_one_or_none()
        if user is None or user.is_system:
            print(f"Kein Konto mit der E-Mail {email!r} gefunden.", file=sys.stderr)
            return 1
        if grant and user.role == "superadmin":
            print(f"{email} ist schon Superadmin. Nichts geändert.")
            return 0
        if not grant and user.role != "superadmin":
            print(f"{email} ist kein Superadmin. Nichts geändert.")
            return 0
        if not grant:
            others = db.execute(
                select(func.count(User.id)).where(
                    User.role == "superadmin",
                    User.is_active.is_(True),
                    User.deleted_at.is_(None),
                    User.id != user.id,
                )
            ).scalar_one()
            if others < 1:
                print(
                    f"{email} ist der letzte aktive Superadmin und bleibt es. "
                    "Ernenne zuerst ein anderes Konto.",
                    file=sys.stderr,
                )
                return 1
        old = user.role
        user.role = "superadmin" if grant else "admin"
        dropped = permissions.drop_overrides_above_role(db, user)
        audit.write(
            db,
            action="user.role_changed",
            actor_user_id=None,
            target_type="user",
            target_id=user.id,
            payload={"old": old, "new": user.role, "via": "cli", **(
                {"dropped_permissions": dropped} if dropped else {}
            )},
        )
        db.commit()
        permissions.invalidate_cache()
    if grant:
        print(f"{email} ist jetzt Superadmin.")
    else:
        print(f"{email} ist jetzt Admin.")
    return 0


def _seed_demo(args: argparse.Namespace) -> int:
    from .db import SessionLocal
    from .services import demo_seed

    with SessionLocal() as db:
        try:
            result = demo_seed.seed(
                db,
                share_host=args.share_host,
                pages_host=args.pages_host,
                mail_host=args.mail_host,
                mail_port=args.mail_port,
                reset_passwords=args.reset_passwords,
            )
        except demo_seed.SeedRefused as exc:
            db.rollback()
            print(f"Abgebrochen: {exc}", file=sys.stderr)
            return 1
        db.commit()
    if result.configured:
        print(
            f"Instanz eingerichtet: {args.share_host} (Oberfläche), "
            f"{args.pages_host} (Seiten), Mail an {args.mail_host}:{args.mail_port}."
        )
    for email in result.created_users:
        print(f"Konto angelegt: {email}")
    for title in result.created_pages:
        print(f"Seite angelegt: {title}")
    if result.passwords:
        print("\nPasswörter (nur jetzt sichtbar, nur Test-Instanz):")
        for email, pw in result.passwords.items():
            print(f"  {email}  {pw}")
    if not (result.configured or result.created_users or result.created_pages or result.passwords):
        print("Demo-Daten sind schon vollständig. Nichts geändert.")
    return 0


def _updates_moved(_email: str) -> int:
    print(
        "Das Recht „Updates“ hat seit Version 0.8 jeder Superadmin. "
        "Bitte python -m app.cli grant-superadmin <E-Mail> bzw. revoke-superadmin nutzen.",
        file=sys.stderr,
    )
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser(
        "reset-2fa", help="Zwei-Faktor-Anmeldung eines Kontos zurücksetzen (Notzugang)"
    )
    reset.add_argument("email", help="E-Mail-Adresse des Kontos")
    grant = sub.add_parser("grant-superadmin", help="Konto zum Superadmin machen")
    grant.add_argument("email", help="E-Mail-Adresse des Kontos")
    revoke = sub.add_parser("revoke-superadmin", help="Superadmin zum Admin herabstufen")
    revoke.add_argument("email", help="E-Mail-Adresse des Kontos")
    demo = sub.add_parser(
        "seed-demo", help="Test-Instanz mit Dummy-Konten und Beispielseiten füllen"
    )
    demo.add_argument("--share-host", required=True, help="Adresse der Oberfläche")
    demo.add_argument("--pages-host", required=True, help="Adresse der Seiten")
    demo.add_argument("--mail-host", default="mailpit", help="SMTP ohne Anmeldung (Mailpit)")
    demo.add_argument("--mail-port", type=int, default=1025)
    demo.add_argument(
        "--reset-passwords", action="store_true", help="neue Passwörter für die Demo-Konten"
    )
    for old in ("grant-updates", "revoke-updates"):
        moved = sub.add_parser(old, help="ersetzt durch grant-/revoke-superadmin")
        moved.add_argument("email")
    args = parser.parse_args(argv)
    if args.command == "reset-2fa":
        return _reset_2fa(args.email)
    if args.command == "grant-superadmin":
        return _set_superadmin(args.email, True)
    if args.command == "revoke-superadmin":
        return _set_superadmin(args.email, False)
    if args.command == "seed-demo":
        return _seed_demo(args)
    if args.command in ("grant-updates", "revoke-updates"):
        return _updates_moved(args.email)
    return 2  # pragma: no cover — argparse verhindert das


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
