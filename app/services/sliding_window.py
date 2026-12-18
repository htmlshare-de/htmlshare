"""Gleitendes Zeitfenster je Schlüssel für Rate-Limits im Prozessspeicher.

Gemeinsam genutzt vom MCP-Endpunkt (je Token) und von den Partner-Endpunkten
(je Partner-App, ADR 0008). Wie ``slowapi`` gilt es je Worker-Prozess; für
die Größenordnung hier (ein Uvicorn-Prozess je Instanz) reicht das.
"""
from __future__ import annotations

import os
import threading
import time
from collections import defaultdict, deque
from typing import Any

# Tests setzen ``DISABLE_RATE_LIMIT=1`` (wie ``rate_limit.py``).
ENABLED = os.environ.get("DISABLE_RATE_LIMIT", "").lower() not in ("1", "true", "yes")


class SlidingWindow:
    """Höchstens ``limit`` Treffer je Schlüssel in ``window_seconds``."""

    def __init__(self, limit: int, window_seconds: float = 60.0) -> None:
        self.limit = limit
        self.window = window_seconds
        self._hits: dict[Any, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: Any) -> int | None:
        """Treffer zählen. ``None`` = erlaubt, sonst Sekunden bis zum nächsten Versuch."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return max(1, int(hits[0] + self.window - now) + 1)
            hits.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
