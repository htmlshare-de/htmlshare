"""Isolation, Bereich 22 (Timing): Verrät die Antwortzeit, dass eine ID in A existiert?

Statistisch, als Hinweis, nicht als harter
Fehler. Status und Fehlercode prüfen schon ``test_isolation_matrix`` und
``test_isolation_body_refs`` (Orakel-Vergleich mit fehlender ID).

Je Route abwechselnd ``ROUNDS``-mal die ID aus A und eine fehlende ID, als
Admin B (Sitzung, „Inhalte anderer“). Gemeldet werden Mediane; auffällig ist
ein Unterschied über ``FACTOR`` **und** über ``MIN_MS``. Der Test schlägt nie
fehl, er gibt eine Tabelle aus (im Lauf mit ``-rA`` oder im Log sichtbar).
Gemessen wird im TestClient ohne Netz; über das Netz verwischt Rauschen
solche Unterschiede eher.
"""
from __future__ import annotations

import statistics
import time
import warnings

ROUNDS = 100
FACTOR = 1.2
MIN_MS = 5.0
MISSING_INT = 999_999_999


def _routes(w) -> list[tuple[str, str, str, dict | None]]:
    a = w.a
    return [
        ("GET", f"/api/v1/pages/{a['page']}", f"/api/v1/pages/{MISSING_INT}", None),
        ("GET", f"/api/v1/pages/{a['page']}/versions", f"/api/v1/pages/{MISSING_INT}/versions", None),
        ("GET", f"/api/v1/page-shares/{a['share']}/responses", f"/api/v1/page-shares/{MISSING_INT}/responses", None),
        ("GET", f"/api/v1/folders/{a['folder']}", f"/api/v1/folders/{MISSING_INT}", None),
        ("POST", f"/api/v1/admin/shares/page/{a['share']}/block", f"/api/v1/admin/shares/page/{MISSING_INT}/block",
         {"reason": "x"}),
        ("PUT", f"/api/v1/admin/users/{w.users['teacher_a1'].id}", f"/api/v1/admin/users/{MISSING_INT}",
         {"first_name": "X"}),
    ]


def _ms(c, method, url, body) -> float:
    t0 = time.perf_counter()
    c.request(method, url, json=body)
    return (time.perf_counter() - t0) * 1000


def test_timing_hint(two_tenants, capsys):
    w = two_tenants
    c = w.sessions["admin_b"]
    rows = []
    for method, url_a, url_missing, body in _routes(w):
        for _ in range(5):  # Aufwärmen
            _ms(c, method, url_a, body), _ms(c, method, url_missing, body)
        ta, tm = [], []
        for i in range(ROUNDS):
            pair = ((url_a, ta), (url_missing, tm)) if i % 2 == 0 else ((url_missing, tm), (url_a, ta))
            for url, bucket in pair:
                bucket.append(_ms(c, method, url, body))
        ma, mm = statistics.median(ta), statistics.median(tm)
        odd = abs(ma - mm) > MIN_MS and max(ma, mm) / max(min(ma, mm), 0.001) > FACTOR
        rows.append((f"{method} {url_a.split('/api/v1/')[-1]}", ma, mm, odd))
        if odd:
            warnings.warn(f"Timing-Hinweis {method} {url_a}: A {ma:.2f} ms, fehlend {mm:.2f} ms")
    with capsys.disabled():
        print("\nTIMING Route | Median A-ID ms | Median fehlende ID ms | auffällig")
        for name, ma, mm, odd in rows:
            print(f"TIMING {name} | {ma:.2f} | {mm:.2f} | {'ja' if odd else 'nein'}")
