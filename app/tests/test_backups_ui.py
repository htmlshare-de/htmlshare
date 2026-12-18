"""Sicherung je Konto, Etappe 2: Karte „Sicherung“ im Profil.

Geprüft wird das ausgelieferte HTML; das Verhalten im Browser (Polling,
Download) hängt an der API, die ``test_backups.py`` abdeckt.
"""
from __future__ import annotations

import re

from app.services import settings as settings_repo


def _enable(db, **extra):
    settings_repo.set_value(db, "backups_enabled", True)
    for key, value in extra.items():
        settings_repo.set_value(db, key, value)
    db.commit()


def _card(html: str) -> str:
    start = html.index('id="sicherung"')
    end = html.index("<!-- Theme-Präferenz", start)
    return html[start:end]


def test_card_absent_when_switched_off(client, completed_setup):
    r = client.get("/profil")
    assert r.status_code == 200
    assert 'id="sicherung"' not in r.text
    assert 'data-hs="backup-card"' not in r.text
    assert "backupCard" not in r.text


def test_card_present_when_switched_on(client, completed_setup, db):
    _enable(db, backup_retention_days=5)
    r = client.get("/profil")
    assert r.status_code == 200
    html = r.text
    assert 'id="sicherung"' in html
    assert 'data-hs="backup-card"' in html
    assert "function backupCard()" in html
    card = _card(html)
    assert "Sicherung erstellen" in card
    assert 'data-hs="backup-create"' in card
    assert 'data-hs="backup-download"' in card
    assert 'data-hs="backup-delete"' in card
    # Aufbewahrung aus der Einstellung, nicht fest 7
    assert "5&nbsp;Tage" in card
    # Erklärt Umfang und Grenzen
    assert "aktive Version" in card
    assert "Eingaben der Schüler:innen" in card
    assert "API-Tokens" in card


def test_retention_singular(client, completed_setup, db):
    _enable(db, backup_retention_days=1)
    assert re.search(r"1&nbsp;Tag\s", _card(client.get("/profil").text))


def test_profile_has_no_x_html(client, completed_setup, db):
    _enable(db)
    html = client.get("/profil").text
    assert "x-html" not in html
    # Fehlertexte und Fehlermeldungen des Servers nur per x-text
    assert 'x-text="error"' in _card(html)
    assert "x-text=\"b.error ||" in _card(html)


def test_profile_works_without_backups(client, completed_setup, db):
    """Profil lädt mit Schalter an, auch wenn es noch keine Sicherung gibt."""
    _enable(db)
    r = client.get("/profil")
    assert r.status_code == 200
    assert client.get("/api/v1/me/backups").json()["data"] == []
    assert "Noch keine Sicherung vorhanden." in _card(r.text)


def test_profile_for_teacher_without_backups(client, completed_setup, db, make_teacher):
    """Lehrkraft ohne Sicherung (und ohne Seiten): Profil lädt mit und ohne Schalter."""
    teacher, _ = make_teacher()
    r = teacher.get("/profil")
    assert r.status_code == 200
    assert 'data-hs="backup-card"' not in r.text
    _enable(db)
    r = teacher.get("/profil")
    assert r.status_code == 200
    assert 'data-hs="backup-card"' in r.text
    assert teacher.get("/api/v1/me/backups").json()["data"] == []


def test_hilfe_mentions_backup_only_when_enabled(client, completed_setup, db):
    assert 'id="hilfe-sicherung"' not in client.get("/hilfe").text
    _enable(db)
    html = client.get("/hilfe").text
    assert 'id="hilfe-sicherung"' in html
    assert "/profil#sicherung" in html
