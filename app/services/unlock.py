"""Passwort-Gate öffentlicher Freigaben: das Unlock-Cookie.

Die Fehlversuche zählt ``services/throttle.py`` (``limit_unlock_fail``).

Wer das Passwort einer Freigabe richtig eingibt, bekommt ein Cookie, das
genau diese Freigabe für ``TTL_SECONDS`` öffnet. Der Wert ist — wie die
Vorschau-Tokens in ``preview_tokens`` — per HMAC-SHA256 mit ``APP_SECRET``
signiert und ohne das Geheimnis nicht herstellbar.

Format: ``{exp}.{sig}``. In die Signatur gehen Art (``s`` = Seite, ``fs`` =
Ordner), Freigabe-ID, Ablauf und der **volle** Passwort-Hash ein:

- Das Cookie einer Freigabe öffnet keine andere, auch nicht bei gleicher ID
  in der jeweils anderen Tabelle.
- Ein neues Passwort bedeutet einen neuen Hash (neuer Salt) — alle alten
  Cookies sind damit sofort ungültig.
- Der Ablauf wird auf dem Server geprüft; ``max_age`` des Cookies allein
  ließe sich vom Client beliebig verlängern.

Früher war der Cookie-Wert ``password_hash[:32]`` — bei Argon2id bis auf ein
Salt-Zeichen konstant und damit in höchstens 64 Versuchen zu erraten.
"""
from __future__ import annotations

import hmac
import time

from ..config import get_settings
from .crypto import hmac_sha256_hex

TTL_SECONDS = 24 * 3600
_DOMAIN = b"htmlshare-unlock-v1:"

KIND_PAGE = "s"
KIND_FOLDER = "fs"


def _sign(kind: str, share_id: int, password_hash: str, exp: int) -> str:
    payload = f"{kind}.{share_id}.{exp}.{password_hash}".encode("utf-8")
    return hmac_sha256_hex(get_settings().app_secret, _DOMAIN + payload)


def issue(
    kind: str,
    share_id: int,
    password_hash: str,
    *,
    ttl: int = TTL_SECONDS,
    now: float | None = None,
) -> str:
    exp = int((now if now is not None else time.time()) + ttl)
    return f"{exp}.{_sign(kind, share_id, password_hash, exp)}"


def verify(
    value: str | None,
    kind: str,
    share_id: int,
    password_hash: str | None,
    *,
    now: float | None = None,
) -> bool:
    """``True`` nur für ein unverändertes, nicht abgelaufenes Cookie dieser Freigabe."""
    if not value or not password_hash:
        return False
    exp, sep, sig = value.partition(".")
    # Nur ASCII-Ziffern: ``str.isdigit`` ließe auch andere Unicode-Ziffern durch.
    if not sep or not exp.isascii() or not exp.isdigit() or len(exp) > 12:
        return False
    expected = _sign(kind, share_id, password_hash, int(exp))
    if not hmac.compare_digest(sig.encode("utf-8"), expected.encode("ascii")):
        return False
    return int(exp) >= (now if now is not None else time.time())
