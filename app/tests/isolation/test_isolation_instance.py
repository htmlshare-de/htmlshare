"""Isolation, Bereich 13: Instanzweite Schreibrouten sind Sache des Superadmins.

Die Fälle kommen aus der Einstufung in
``test_isolation_inventory`` (Klasse ``GLOBAL``, alle Methoden außer GET).
Lesende GLOBAL-Routen prüft ``test_isolation_listings`` (Marker-Suche).

Je Fall:

1. Alle Angreifer (Lehrkraft und Admin aus B je mit Sitzung und Token,
   Lehrkraft und Admin ohne Gruppe) → 401/403/404, nie 2xx, 409 oder 422.
   422 hieße: die Rechteprüfung ist durch, erst der Inhalt scheitert.
2. Die Datenbank ist danach unverändert.
3. Kontrolle: Der Superadmin bekommt mit derselben Anfrage weder 401/403 noch
   422; so ist belegt, dass die Anfrage stimmt.

Zwei Routen dürfen Gruppen-Admins nutzen, weil sie nur an sie selbst senden
(Testmail für Wartung und Update-Info). Dort gilt: Mail nur an den Absender,
und eine fremde Gruppe in der Anfrage wird abgewiesen.
"""
from __future__ import annotations

import uuid

import pytest

from app.services import mail
from app.tests.isolation.conftest import MARK, diff, leak_scan, png, snapshot
from app.tests.test_isolation_inventory import GLOBAL, _route_keys, classify

# Testmail an sich selbst; eigener Test unten.
SELF_ONLY = {
    "POST /api/v1/admin/maintenance/broadcast/test",
    "POST /api/v1/admin/maintenance/changelog/test",
}

# Kontrolle entfällt, der Angriff läuft trotzdem.
CONTROL_SKIP: dict[str, str] = {
    "POST /api/v1/admin/settings/iserv-test": "ruft IServ",
    "POST /api/v1/admin/updates": "Updates sind in Tests aus (404 UPDATE_DISABLED)",
    "DELETE /api/v1/admin/updates/{update_uuid}": "Updates sind in Tests aus (404 UPDATE_DISABLED)",
    "PUT /api/v1/admin/updates/auto": "Updates sind in Tests aus (404 UPDATE_DISABLED)",
}

# Kontrolle erreicht den Handler, der Fehler ist fachlich (kein Rechteproblem).
CONTROL_CODES: dict[str, int] = {
    "DELETE /api/v1/permissions/orphans/{key}": 400,   # PERMISSION_STILL_IN_CODE
    "DELETE /api/v1/admin/groups/{group_id}": 409,      # Gruppe ist nicht leer
    "POST /api/v1/admin/groups/enable": 409,            # GROUPS_ALREADY_ENABLED
}


def _requests(w) -> dict[str, dict]:
    """Anfrage je Route: Pfad-Parameter zeigen auf Schule A bzw. Instanzobjekte."""
    ga = w.groups["a"]
    app_id = w.a["partner_app"]
    return {
        "DELETE /api/v1/admin/groups/{group_id}": {"path": f"/api/v1/admin/groups/{ga}"},
        "DELETE /api/v1/admin/groups/{group_id}/lock": {"path": f"/api/v1/admin/groups/{ga}/lock"},
        "DELETE /api/v1/admin/settings/icon": {"path": "/api/v1/admin/settings/icon"},
        "DELETE /api/v1/admin/updates/{update_uuid}": {"path": f"/api/v1/admin/updates/{uuid.uuid4()}"},
        "DELETE /api/v1/permissions/orphans/{key}": {"path": "/api/v1/permissions/orphans/feature.github"},
        "PATCH /api/v1/admin/groups/{group_id}": {
            "path": f"/api/v1/admin/groups/{ga}", "json": {"name": "Gekapert"}},
        "PATCH /api/v1/admin/partner-apps/{app_id}": {
            "path": f"/api/v1/admin/partner-apps/{app_id}", "json": {"name": "Gekapert"}},
        "POST /api/v1/admin/groups/disable": {"path": "/api/v1/admin/groups/disable"},
        "POST /api/v1/admin/groups/enable": {
            "path": "/api/v1/admin/groups/enable", "json": {"name": "Gekapert"}},
        "POST /api/v1/admin/groups/{group_id}/lock": {
            "path": f"/api/v1/admin/groups/{ga}/lock", "json": {"mode": "readonly"}},
        "POST /api/v1/admin/maintenance/previews/rebuild": {"path": "/api/v1/admin/maintenance/previews/rebuild"},
        "POST /api/v1/admin/partner-apps": {
            "path": "/api/v1/admin/partner-apps", "json": {"name": "Gekapert"}},
        "POST /api/v1/admin/partner-apps/{app_id}/revoke": {"path": f"/api/v1/admin/partner-apps/{app_id}/revoke"},
        "POST /api/v1/admin/partner-apps/{app_id}/rotate": {"path": f"/api/v1/admin/partner-apps/{app_id}/rotate"},
        "POST /api/v1/admin/settings/icon": {
            "path": "/api/v1/admin/settings/icon", "files": {"file": ("icon.png", png(), "image/png")}},
        "POST /api/v1/admin/settings/iserv-test": {"path": "/api/v1/admin/settings/iserv-test"},
        "POST /api/v1/admin/settings/mail-test": {"path": "/api/v1/admin/settings/mail-test", "json": {"test_to": "root@isolation.example"}},
        "POST /api/v1/admin/throttle/school-net": {
            "path": "/api/v1/admin/throttle/school-net", "json": {"ip": "203.0.113.7", "group_id": ga}},
        "POST /api/v1/admin/updates": {"path": "/api/v1/admin/updates", "json": {"target": "v9.9.9"}},
        "PUT /api/v1/admin/updates/auto": {
            "path": "/api/v1/admin/updates/auto", "json": {
                "enabled": True, "days": [0, 1, 2, 3, 4, 5, 6], "time": "16:00",
                "scope": "all", "min_age_days": 0}},
        "PUT /api/v1/admin/groups/{group_id}/rules": {
            "path": f"/api/v1/admin/groups/{ga}/rules", "json": {"denied": ["feature.github"]}},
        "PUT /api/v1/admin/legal/terms": {
            "path": "/api/v1/admin/legal/terms", "json": {"text": f"Gekapert {MARK}", "interval_days": 365}},
        "PUT /api/v1/admin/maintenance/banner": {
            "path": "/api/v1/admin/maintenance/banner", "json": {
                "text": "Gekapert", "start_at": "2027-01-10T18:00:00+01:00",
                "end_at": "2027-01-10T19:00:00+01:00"}},
        "PUT /api/v1/admin/settings": {"path": "/api/v1/admin/settings", "json": {"app_name": "Gekapert"}},
        "PUT /api/v1/permissions/limits": {
            "path": "/api/v1/permissions/limits", "json": {"role": "teacher", "key": "token_max_days", "value": 7}},
        "PUT /api/v1/permissions/matrix": {
            "path": "/api/v1/permissions/matrix", "json": {"role": "teacher", "key": "feature.github", "granted": False}},
        "PUT /api/v1/permissions/ui": {
            "path": "/api/v1/permissions/ui", "json": {"default_mode": "expert", "standard_items": []}},
    }


def _global_writes() -> set[str]:
    return {k for k in _route_keys() if classify(k) == GLOBAL and not k.startswith("GET ")}


CASES = sorted(_global_writes() - SELF_ONLY)


@pytest.fixture
def world(two_tenants):
    w = two_tenants
    r = w.sessions["root"].post("/api/v1/admin/partner-apps", json={"name": "Partner der Instanz"})
    assert r.status_code in (200, 201), r.text
    data = r.json()["data"]
    w.a["partner_app"] = data.get("id") or data["app"]["id"]
    return w


def _send(client, key: str, req: dict):
    method = key.split(" ", 1)[0]
    kw = {k: v for k, v in req.items() if k in ("json", "files")}
    return client.request(method, req["path"], **kw)


def test_every_global_write_route_is_a_case():
    routes = _global_writes()
    # Die Anfragen werden ohne Datenbank nur nach ihren Schlüsseln geprüft.
    fake = type("W", (), {"groups": {"a": 1}, "a": {"partner_app": 1}})()
    listed = set(_requests(fake))
    assert listed | SELF_ONLY == routes, (
        f"ohne Anfrage: {sorted(routes - listed - SELF_ONLY)}, veraltet: {sorted(listed - routes)}"
    )
    assert set(CONTROL_SKIP) | set(CONTROL_CODES) <= listed


@pytest.mark.parametrize("key", CASES)
def test_only_superadmin_changes_the_instance(world, key):
    w = world
    req = _requests(w)[key]
    before = snapshot()
    problems = []
    for name, c in w.attackers.items():
        r = _send(c, key, req)
        if r.status_code not in (401, 403, 404):
            problems.append(f"{name}: {r.status_code} {r.text[:200]}")
        problems += [f"{name}: {m}" for m in leak_scan(r)]
    assert not problems, problems
    changes = diff(before, snapshot())
    assert not changes, f"Angriff hat geschrieben: {changes[:10]}"

    if key in CONTROL_SKIP:
        return
    r = _send(w.sessions["root"], key, req)
    allowed = CONTROL_CODES.get(key)
    assert r.status_code == allowed or (r.status_code < 400), (
        f"Kontrolle durch Superadmin: {r.status_code} {r.text[:300]}"
    )


@pytest.fixture
def sent(monkeypatch):
    out: list[list[str]] = []

    async def fake_send(db, *, recipients, **kwargs):
        out.append(list(recipients))

    monkeypatch.setattr(mail, "send", fake_send)
    return out


SELF_BODIES = {
    "POST /api/v1/admin/maintenance/broadcast/test": {
        "subject": "Wartung", "window_start": "2027-01-10T18:00:00+01:00",
        "window_end": "2027-01-10T19:00:00+01:00"},
    "POST /api/v1/admin/maintenance/changelog/test": {"subject": "Neu", "body": "Eine Zeile"},
}


@pytest.mark.parametrize("key", sorted(SELF_ONLY))
def test_test_mail_goes_only_to_the_sender(world, sent, key):
    w = world
    path = key.split(" ", 1)[1]
    emails = {
        "lehrkraft_b": w.users["teacher_b1"].email, "lehrkraft_b_token": w.users["teacher_b1"].email,
        "admin_b": w.users["admin_b"].email, "admin_b_token": w.users["admin_b"].email,
        "lehrkraft_ohne_gruppe": w.users["teacher_nogroup"].email,
        "admin_ohne_gruppe": w.users["admin_nogroup"].email,
    }
    problems = []
    for name, c in w.attackers.items():
        # Ohne Gruppe: höchstens an sich selbst.
        sent.clear()
        r = c.post(path, json=SELF_BODIES[key])
        if r.status_code < 300:
            if any(rcpt != [emails[name]] for rcpt in sent):
                problems.append(f"{name}: Mail an {sent}")
        elif r.status_code not in (401, 403, 404, 409):
            problems.append(f"{name}: {r.status_code} {r.text[:200]}")
        problems += [f"{name}: {m}" for m in leak_scan(r)]
        # Mit fremder Gruppe: abgewiesen oder Gruppe ignoriert, nie Daten von A.
        for group in (str(w.groups["a"]), "all"):
            sent.clear()
            r = c.post(path, json={**SELF_BODIES[key], "group": group})
            if r.status_code < 300 and any(rcpt != [emails[name]] for rcpt in sent):
                problems.append(f"{name} group={group}: Mail an {sent}")
            if r.status_code == 422:
                problems.append(f"{name} group={group}: 422 {r.text[:120]}")
            problems += [f"{name} group={group}: {m}" for m in leak_scan(r)]
    assert not problems, problems
    # Gegenprobe: Admin B schickt sich die Testmail selbst.
    sent.clear()
    r = w.sessions["admin_b"].post(path, json=SELF_BODIES[key])
    assert r.status_code == 200, r.text
    assert sent == [[emails["admin_b"]]]
