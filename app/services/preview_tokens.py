"""Signierte, kurzlebige Vorschau-URLs für private Seiten.

Private Seiten (Owner-Vorschau ``/preview/p/{id}`` und Freigaben mit
``is_public=false``) werden **nicht** auf ``share.X`` ausgeliefert — dort
liegt das Session-Cookie, und fremdes HTML (z. B. aus dem Postkorb) könnte
sonst mit der Sitzung des Betrachters ``/api/v1/...`` aufrufen.

Stattdessen prüft ``share.X`` die Sitzung und leitet auf
``pages.X/pv/{token}/`` um. Der Token trägt Page-ID, User-ID und Ablauf,
signiert per HMAC-SHA256 mit ``APP_SECRET``. ``pages.X`` kennt keine Sitzung
(dort liegt nur das CSRF-Cookie);
relative Asset-Pfade in Bündeln lösen sich gegen ``/pv/{token}/`` auf.

Format: ``{page_id}.{user_id}.{exp}.{sig}`` — rein URL-sicher (Ziffern,
Punkte, Hex).
"""
from __future__ import annotations

import hmac
import time

from ..config import get_settings
from .crypto import hmac_sha256_hex

TTL_SECONDS = 3600
_DOMAIN = b"htmlshare-preview-v1:"


def _sign(payload: str) -> str:
    return hmac_sha256_hex(get_settings().app_secret, _DOMAIN + payload.encode("ascii"))[:32]


def issue(page_id: int, user_id: int, *, ttl: int = TTL_SECONDS, now: float | None = None) -> str:
    exp = int((now if now is not None else time.time()) + ttl)
    payload = f"{page_id}.{user_id}.{exp}"
    return f"{payload}.{_sign(payload)}"


def verify(token: str, *, now: float | None = None) -> tuple[int, int] | None:
    """``(page_id, user_id)`` bei gültigem, nicht abgelaufenem Token, sonst ``None``."""
    parts = token.split(".")
    if len(parts) != 4 or not all(p.isdigit() for p in parts[:3]):
        return None
    page_id, user_id, exp, sig = parts
    if not hmac.compare_digest(sig, _sign(f"{page_id}.{user_id}.{exp}")):
        return None
    if int(exp) < (now if now is not None else time.time()):
        return None
    return int(page_id), int(user_id)


# --- Ansicht eines gespeicherten Stands (``/rv/{token}/``) -------------------
#
# Eigene Signatur-Domäne: ein Vorschau-Token öffnet nie einen Stand und
# umgekehrt. Format: ``{share_id}.{response_id}.{user_id}.{exp}.{sig}``.

_RESPONSE_DOMAIN = b"htmlshare-response-view-v1:"


def _sign_response(payload: str) -> str:
    return hmac_sha256_hex(
        get_settings().app_secret, _RESPONSE_DOMAIN + payload.encode("ascii")
    )[:32]


def issue_response(
    share_id: int,
    response_id: int,
    user_id: int,
    *,
    ttl: int = TTL_SECONDS,
    now: float | None = None,
) -> str:
    exp = int((now if now is not None else time.time()) + ttl)
    payload = f"{share_id}.{response_id}.{user_id}.{exp}"
    return f"{payload}.{_sign_response(payload)}"


def verify_response(token: str, *, now: float | None = None) -> tuple[int, int, int] | None:
    """``(share_id, response_id, user_id)`` bei gültigem Token, sonst ``None``."""
    parts = token.split(".")
    if len(parts) != 5 or not all(p.isdigit() for p in parts[:4]):
        return None
    share_id, response_id, user_id, exp, sig = parts
    if not hmac.compare_digest(
        sig, _sign_response(f"{share_id}.{response_id}.{user_id}.{exp}")
    ):
        return None
    if int(exp) < (now if now is not None else time.time()):
        return None
    return int(share_id), int(response_id), int(user_id)
