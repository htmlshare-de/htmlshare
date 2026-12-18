"""Zentrales Limiter-Objekt.

Schlüsselt nach Client-IP. Funktioniert hinter dem NPM, solange Uvicorn
mit `--proxy-headers --forwarded-allow-ips=${TRUSTED_PROXIES}` läuft und
TRUSTED_PROXIES die NPM-VM enthält — sonst sieht der Limiter nur die
Proxy-IP und blockt alle User gemeinsam.

In Tests setzt ``DISABLE_RATE_LIMIT=1``, damit aufeinanderfolgende
Login-Tests sich nicht gegenseitig blocken (Limiter hält einen
In-Memory-Cache, der über Test-Boundaries hinweg überlebt).
"""
from __future__ import annotations

import os

from slowapi import Limiter
from slowapi.util import get_remote_address

_enabled = os.environ.get("DISABLE_RATE_LIMIT", "").lower() not in ("1", "true", "yes")

limiter = Limiter(key_func=get_remote_address, enabled=_enabled)
