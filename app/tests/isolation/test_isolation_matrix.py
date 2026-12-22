"""Isolation, Ebene B: Angreifer aus B gegen jede ID-Route mit Objekten aus A.

Die
Fälle werden aus der Einstufung in ``test_isolation_inventory`` erzeugt,
nicht von Hand gewählt. Jede Route mit Pfad-Parameter, die ``SCOPED`` oder
``OWN`` ist, steht entweder in ``CASES`` oder mit Grund in ``EXCLUDED``.

Je Fall:

1. Alle Angreifer (``Tenants.attackers``: Lehrkraft und Admin aus B je mit
   Sitzung und Token, Lehrkraft und Admin ohne Gruppe) rufen die Route mit
   der ID des Objekts aus A auf → 401/403/404 (HTML-Seiten: Weiterleitung),
   kein Marker in der Antwort.
2. Die Datenbank ist danach unverändert.
3. Kontrolle: Wer in A darf (Besitzerin, bei ``SCOPED`` der Admin von A mit
   ``admin.content_others``), bekommt mit derselben Anfrage weder 403/404
   noch 422. So ist belegt, dass Objekt und Anfrage stimmen und die
   Abweisung an der Gruppe liegt.
"""
from __future__ import annotations

import pytest

from app.tests.isolation.conftest import MARK, diff, html_file, is_hidden, leak_scan, png_file, snapshot
from app.tests.test_isolation_inventory import OWN, SCOPED, _route_keys, classify

# --- Fälle ------------------------------------------------------------------------

EXCLUDED: dict[str, str] = {
    "GET /api/v1/account-expired/backup/{backup_uuid}/download":
        "nur für Sitzungen abgelaufener Konten (get_expired_user); die Angreifer sind nicht abgelaufen",
    "GET /api/v1/me/backups/import/{backup_uuid}/preview": "wartender Import; test_isolation_backup_import",
    "GET /api/v1/me/backups/import/{backup_uuid}/links.csv": "wartender Import; test_isolation_backup_import",
    "POST /api/v1/me/backups/import/{backup_uuid}/apply": "wartender Import; test_isolation_backup_import",
    "POST /api/v1/oauth/connections/{grant_id}/revoke": "OAuth-Grant; Bereich 9, test_isolation_mcp",
    "GET /api/v1/partner/links/{ref}": "Partner-App-Token; test_isolation_partner",
    "DELETE /api/v1/partner/links/{ref}": "Partner-App-Token; test_isolation_partner",
    "POST /api/v1/partner/pages/{page_id}/versions": "Partner-App-Token; test_isolation_partner",
    "POST /api/v1/me/partner-links/{link_id}/disconnect": "Partner-Verknüpfung; test_isolation_partner",
    "POST /api/v1/admin/partner-links/{link_id}/confirm": "Partner-Verknüpfung; test_isolation_partner",
    "POST /api/v1/admin/partner-links/{link_id}/reject": "Partner-Verknüpfung; test_isolation_partner",
    "POST /api/v1/admin/partner-links/{link_id}/disconnect": "Partner-Verknüpfung; test_isolation_partner",
}

# Kontrolle entfällt, weil sie einen fremden Dienst riefe; der Angriff läuft trotzdem.
CONTROL_SKIP: dict[str, str] = {
    "POST /api/v1/pages/{page_id}/github": "ruft GitHub",
    "POST /api/v1/pages/{page_id}/github/sync": "ruft GitHub",
    "POST /api/v1/admin/groups/{group_id}/iserv-test": "ruft IServ",
}


# Erfasste, noch nicht behobene Befunde (Kennung wie B-01). ``strict``:
# Ist der Befund behoben, wird der Test grün und meldet, dass der Eintrag weg muss.
# B-01 (Sperren/Entsperren einer Freigabe) ist behoben.
KNOWN: dict[str, str] = {}


def _candidates() -> set[str]:
    return {
        k for k in _route_keys()
        if "{" in k and classify(k) in (SCOPED, OWN)
    }


CASES = [
    pytest.param(k, marks=pytest.mark.xfail(strict=True, reason=KNOWN[k])) if k in KNOWN else k
    for k in sorted(_candidates() - set(EXCLUDED))
]
CASE_KEYS = {p.values[0] if hasattr(p, "values") else p for p in CASES}


# --- Anfrage je Fall ---------------------------------------------------------------


def _params(path: str, w) -> dict:
    a, uid = w.a, w.users["teacher_a1"].id
    share = a["folder_share"] if "folder-shares" in path else a["share"]
    fid = a["link_folder"] if "/link-folders/" in path else a["folder"]
    tid = a["api_token"] if "/api-tokens/" in path else a["tag"]
    return {
        "page_id": a["page"], "share_id": share, "folder_id": a["folder"], "fid": fid,
        "lid": a["link"], "tid": tid, "response_id": a["response"], "version": 1,
        "subpath:path": "index.html", "transfer_id": a["transfer"], "backup_uuid": a["backup"],
        "uid": uid, "invite_id": a["invite"], "code_id": a["code"], "report_id": a["report"],
        "group_id": w.groups["a"], "kind": "page", "job_uuid": a["video_job"],
        "entry_id": a["knowledge"],
    }


MISSING_INT = 999_999_999
MISSING_UUID = "00000000-0000-0000-0000-000000000000"
_KEEP = {"version", "subpath:path", "kind"}


def _url(key: str, w, *, missing: bool = False) -> str:
    """URL mit den IDs aus A; ``missing`` setzt IDs ein, die es nirgends gibt."""
    path = key.split(" ", 1)[1]
    for name, value in _params(path, w).items():
        if missing and name not in _KEEP:
            value = MISSING_UUID if name in ("backup_uuid", "job_uuid") else MISSING_INT
        path = path.replace("{" + name + "}", str(value))
    assert "{" not in path, path
    return path


def outcome(r) -> tuple:
    """Was ein Angreifer sieht: Status und Fehlercode (bei Weiterleitung das Ziel)."""
    code = None
    if r.headers.get("content-type", "").startswith("application/json"):
        try:
            code = (r.json().get("error") or {}).get("code")
        except ValueError:
            pass
    return r.status_code, code, r.headers.get("location")


# Anfrage-Inhalt je Route (neu erzeugt je Aufruf, Dateien sind Ströme).
BODIES = {
    "PUT /api/v1/pages/{page_id}": lambda w: {"json": {"title": "Gekapert"}},
    "POST /api/v1/pages/{page_id}/upload": lambda w: {"files": html_file("Gekapert")},
    "POST /api/v1/pages/{page_id}/cover": lambda w: {"files": png_file()},
    "POST /api/v1/pages/{page_id}/rollback": lambda w: {"json": {"version": 1}},
    "POST /api/v1/pages/{page_id}/as-template": lambda w: {"json": {"key": "gekapert"}},
    "PUT /api/v1/pages/{page_id}/tags": lambda w: {"json": {"tag_ids": [w.a["tag"]]}},
    "POST /api/v1/pages/{page_id}/github": lambda w: {"json": {"repo": "x/y"}},
    "POST /api/v1/pages/{page_id}/shares": lambda w: {"json": {"name": "Gekapert"}},
    "PUT /api/v1/page-shares/{share_id}": lambda w: {"json": {"name": "Gekapert"}},
    "POST /api/v1/folders/{folder_id}/shares": lambda w: {"json": {"name": "Gekapert"}},
    "PUT /api/v1/folder-shares/{share_id}": lambda w: {"json": {"name": "Gekapert"}},
    "PUT /api/v1/folders/{fid}": lambda w: {"json": {"name": "Gekapert"}},
    "PUT /api/v1/link-folders/{fid}": lambda w: {"json": {"name": "Gekapert"}},
    "PUT /api/v1/links/{lid}": lambda w: {"json": {"title": "Gekapert"}},
    "POST /api/v1/links/{lid}/image": lambda w: {"files": png_file()},
    "PUT /api/v1/knowledge/{entry_id}": lambda w: {"json": {"expected_version": 1, "body": "Gekapert"}},
    # Kontrolle endet mit 409 (Version 1 ist schon gültig), also am Objekt.
    "POST /api/v1/knowledge/{entry_id}/rollback": lambda w: {"json": {"version": 1}},
    "POST /api/v1/transfers/{transfer_id}/accept": lambda w: {"json": {}},
    "POST /api/v1/admin/reports/{report_id}/block": lambda w: {"json": {"reason": "other"}},
    "POST /api/v1/admin/reports/{report_id}/dismiss": lambda w: {"json": {}},
    "POST /api/v1/admin/shares/{kind}/{share_id}/block": lambda w: {"json": {"reason": "other"}},
    "POST /api/v1/admin/users/{uid}/purge": lambda w: {"json": {"confirm": w.users["teacher_a1"].email}},
    "PUT /api/v1/admin/users/{uid}": lambda w: {"json": {"first_name": "Gekapert"}},
    "PUT /api/v1/admin/users/{uid}/permissions": lambda w: {"json": {"key": "feature.github", "granted": False}},
    "PUT /api/v1/admin/groups/{group_id}/iserv": lambda w: {"json": {"listed_on_login": True}},
    "PUT /api/v1/admin/groups/{group_id}/settings": lambda w: {"json": {"values": {}}},
    "DELETE /api/v1/folders/{fid}": lambda w: {"json": {}},
    # Die Seite in A ist HTML: Die Kontrolle endet mit 409 KIND_MISMATCH, also am Objekt.
    "PUT /api/v1/youtube/{page_id}": lambda w: {"json": {"start": 5}},
    "POST /api/v1/youtube/{page_id}/offline": lambda w: {"json": {"rights_basis": "own", "confirm": True}},
}

# Vorbereitung durch die Besitzerin, damit der Fall etwas beweist
# (Wiederherstellen geht nur aus dem Papierkorb).
PREPARE = {
    "POST /api/v1/pages/{page_id}/restore": ("DELETE", "/api/v1/pages/{page}"),
    "POST /api/v1/links/{lid}/restore": ("DELETE", "/api/v1/links/{link}"),
    "POST /api/v1/link-folders/{fid}/restore": ("DELETE", "/api/v1/link-folders/{link_folder}"),
}

# Fehlercode, mit dem die Kontrolle trotzdem belegt, dass das Objekt erreicht
# wurde (der Angreifer bekommt einen anderen Code, siehe Orakel-Prüfung).
CONTROL_CODES = {
    "GET /api/v1/pages/{page_id}/preview": "PREVIEW_NOT_READY",  # im Test kein Renderer
}

# Wer in A die Kontrolle macht; ohne Eintrag: Besitzerin (OWN), Admin A (SCOPED).
CONTROL_ACTOR = {
    "POST /api/v1/transfers/{transfer_id}/accept": "teacher_a2",
    "POST /api/v1/transfers/{transfer_id}/decline": "teacher_a2",
    "GET /api/v1/transfers/{transfer_id}/manifest": "teacher_a2",
    "PUT /api/v1/admin/groups/{group_id}/iserv": "root",
    "PUT /api/v1/admin/groups/{group_id}/settings": "root",
}


def _control_actor(key: str) -> str:
    if key in CONTROL_ACTOR:
        return CONTROL_ACTOR[key]
    path = key.split(" ", 1)[1]
    if path.startswith("/api/v1/admin/") or path.startswith("/admin/"):
        return "admin_a"
    return "admin_a" if classify(key) == SCOPED else "teacher_a1"


def _send(c, key: str, w, *, missing: bool = False):
    method = key.split(" ", 1)[0]
    kwargs = BODIES[key](w) if key in BODIES else {}
    return c.request(method, _url(key, w, missing=missing), follow_redirects=False, **kwargs)


# --- Tests --------------------------------------------------------------------------


def test_every_id_route_is_a_case_or_excluded():
    candidates = _candidates()
    listed = (set(EXCLUDED) | set(BODIES) | set(CONTROL_ACTOR) | set(CONTROL_SKIP) | set(PREPARE)
              | set(CONTROL_CODES) | set(KNOWN))
    stale = sorted(listed - candidates)
    assert not stale, f"Eintrag ohne passende Route: {stale}"
    assert CASE_KEYS | set(EXCLUDED) == candidates


@pytest.mark.parametrize("key", CASES)
def test_b_cannot_reach_a(key, two_tenants):
    w = two_tenants
    if key in PREPARE:
        method, template = PREPARE[key]
        r = w.sessions["teacher_a1"].request(method, template.format(**w.a))
        assert r.status_code < 400, (key, "Vorbereitung", r.status_code, r.text[:200])
    url = _url(key, w)
    before = snapshot()
    problems, oracle = [], []
    for name, c in w.attackers.items():
        r = _send(c, key, w)
        if not is_hidden(r, url):
            problems.append(f"{name}: {r.status_code} {r.text[:160]}")
        if leak_scan(r):
            problems.append(f"{name}: Marker in der Antwort ({r.status_code})")
        # Bereich 22: Antwort für „gibt es in A“ = Antwort für „gibt es nicht“.
        seen, missing = outcome(r), outcome(_send(c, key, w, missing=True))
        if seen != missing:
            oracle.append(f"{name}: A-ID {seen} ≠ fehlende ID {missing}")
    changes = diff(before, snapshot())
    assert not problems, problems
    assert not changes, f"Daten verändert durch abgewiesene Angriffe: {changes}"
    assert not oracle, f"Existenz-Orakel: {oracle}"

    if key in CONTROL_SKIP:
        return
    actor = _control_actor(key)
    r = _send(w.sessions[actor], key, w)
    if key in CONTROL_CODES and outcome(r)[1] == CONTROL_CODES[key]:
        return
    assert r.status_code not in (401, 403, 404, 422), (
        f"Kontrolle ({actor}) gescheitert — Fall prüft nichts", r.status_code, r.text[:300]
    )


def test_marker_reaches_the_owner(two_tenants):
    """Gegenprobe für den Leak-Scanner: Der Marker steht in den Daten von A."""
    w = two_tenants
    r = w.sessions["teacher_a1"].get(f"/api/v1/pages/{w.a['page']}")
    assert r.status_code == 200 and MARK in r.text
