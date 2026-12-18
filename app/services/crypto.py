"""Crypto-Primitiven: Argon2, AES-GCM, HMAC, SHA-256, Tokens, Slugs.

Eine zentrale Stelle für alle Crypto-Operationen (keine
Eigenbau-Crypto, immer ``cryptography``/``argon2-cffi``). Andere Services
und Router rufen nur diese Funktionen auf, statt das Crypto-Material
selbst zusammenzubauen.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHash, VerifyMismatchError
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.hotp import HOTP

from ..config import get_settings

# Konservative Argon2id-Parameter; argon2-cffi-Defaults sind 2026 ausreichend.
_hasher = PasswordHasher()

# sk_-Prefix ist Standards-Konvention — Leak-Scanner greifen darauf.
API_TOKEN_PREFIX = "sk_"


# --- Passwoerter ------------------------------------------------------------

def hash_password(password: str) -> str:
    """Argon2id-Hash einer Passwort-Eingabe."""
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    """Konstant-Zeit-Vergleich, robust gegen ungültige Hashes."""
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHash, Exception):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Argon2-Parameter haben sich evtl. verändert — Caller kann Hash auffrischen."""
    try:
        return _hasher.check_needs_rehash(password_hash)
    except InvalidHash:
        return True


# --- Hashes & HMAC ----------------------------------------------------------

def sha256_hex(value: str) -> str:
    """Hex-codiertes SHA-256 für Token-Speicherung."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def hash_ip(ip: str | None) -> str | None:
    """IP-Hash für Analytics — niemals Klartext-IP speichern."""
    if not ip:
        return None
    salt = get_settings().app_secret
    return hashlib.sha256(f"{salt}:{ip}".encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Konstant-Zeit-Vergleich zweier Strings (UTF-8)."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def hmac_sha256_hex(secret: str, payload: bytes) -> str:
    """HMAC-SHA-256 als Hex (zur Webhook-Signatur-Prüfung)."""
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def verify_github_signature(secret: str, payload: bytes, header_value: str | None) -> bool:
    """Prüft ``X-Hub-Signature-256`` von GitHub. Erwartet ``sha256=<hex>``."""
    if not header_value or not header_value.startswith("sha256="):
        return False
    expected = hmac_sha256_hex(secret, payload)
    provided = header_value.split("=", 1)[1]
    return hmac.compare_digest(expected, provided)


# --- AES-256-GCM ------------------------------------------------------------

def _aes_key() -> bytes:
    """ENCRYPTION_KEY aus .env in 32 Byte dekodieren."""
    key_hex = get_settings().encryption_key
    key = bytes.fromhex(key_hex)
    if len(key) != 32:
        raise RuntimeError("ENCRYPTION_KEY muss 32 Bytes / 64 Hex-Zeichen lang sein")
    return key


def encrypt(plaintext: str) -> str:
    """AES-256-GCM mit zufälliger Nonce; Ausgabe Base64 ``nonce|ciphertext|tag``."""
    if not plaintext:
        return ""
    aes = AESGCM(_aes_key())
    nonce = os.urandom(12)
    ct = aes.encrypt(nonce, plaintext.encode("utf-8"), None)
    return base64.urlsafe_b64encode(nonce + ct).decode("ascii")


def decrypt(blob: str) -> str:
    """Inverse zu ``encrypt``."""
    if not blob:
        return ""
    raw = base64.urlsafe_b64decode(blob.encode("ascii"))
    nonce, ct = raw[:12], raw[12:]
    return AESGCM(_aes_key()).decrypt(nonce, ct, None).decode("utf-8")


# --- TOTP (RFC 6238) für die Zwei-Faktor-Anmeldung -------------------------
#
# HOTP aus ``cryptography`` (RFC 4226), Zeitschritt und Fenster hier. SHA-1,
# 6 Stellen, 30 Sekunden — das, was jede Authenticator-App ohne Rückfrage
# versteht.

TOTP_DIGITS = 6
TOTP_STEP_SECONDS = 30
TOTP_SECRET_BYTES = 20
# Alphabet der Wiederherstellungscodes: Base32 (A–Z, 2–7), 12 Zeichen = 60 Bit.
RECOVERY_CODE_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567"
RECOVERY_CODE_LENGTH = 12


def generate_totp_secret() -> str:
    """Neues TOTP-Secret: 20 Byte Zufall als Base32 ohne Auffüllzeichen."""
    return base64.b32encode(os.urandom(TOTP_SECRET_BYTES)).decode("ascii").rstrip("=")


def _totp_key(secret_b32: str) -> bytes:
    """Base32-Secret (Groß/klein, Leerzeichen, ohne ``=``) in Bytes."""
    clean = secret_b32.replace(" ", "").upper()
    clean += "=" * (-len(clean) % 8)
    return base64.b32decode(clean)


def totp_counter(timestamp: float) -> int:
    """Zeitschritt (RFC 6238 ``T``) zu einem Unix-Zeitstempel."""
    return int(timestamp // TOTP_STEP_SECONDS)


def hotp_code(secret_b32: str, counter: int, digits: int = TOTP_DIGITS) -> str:
    """Code für einen Zähler (RFC 4226), SHA-1."""
    hotp = HOTP(_totp_key(secret_b32), digits, SHA1(), enforce_key_length=False)
    return hotp.generate(counter).decode("ascii")


def verify_totp(
    secret_b32: str,
    code: str,
    last_counter: int,
    timestamp: float,
    *,
    window: int = 1,
    digits: int = TOTP_DIGITS,
) -> int | None:
    """Prüfe einen TOTP-Code; liefert den Zeitschritt des Treffers oder ``None``.

    Angenommen werden der aktuelle Zeitschritt und ``window`` Schritte davor
    und danach (Uhrabweichung). Ein Code gilt nur, wenn sein Zeitschritt
    größer als ``last_counter`` ist — derselbe Code zweimal wird abgewiesen
    (Replay-Schutz). Alle Kandidaten werden in konstanter Zeit verglichen.
    """
    candidate = (code or "").replace(" ", "").strip()
    if len(candidate) != digits or not candidate.isdigit():
        return None
    current = totp_counter(timestamp)
    match: int | None = None
    for counter in range(current - window, current + window + 1):
        if counter < 0:
            continue
        expected = hotp_code(secret_b32, counter, digits)
        if hmac.compare_digest(expected.encode("ascii"), candidate.encode("ascii")):
            if counter > last_counter and match is None:
                match = counter
    return match


def totp_uri(secret_b32: str, account: str, issuer: str) -> str:
    """``otpauth://``-URI für den QR-Code (Key-Uri-Format der Authenticator-Apps)."""
    from urllib.parse import quote, urlencode

    label = quote(f"{issuer}:{account}", safe=":@")
    query = urlencode(
        {
            "secret": secret_b32,
            "issuer": issuer,
            "algorithm": "SHA1",
            "digits": TOTP_DIGITS,
            "period": TOTP_STEP_SECONDS,
        },
        quote_via=quote,
    )
    return f"otpauth://totp/{label}?{query}"


def generate_recovery_code() -> str:
    """Wiederherstellungscode: 12 Zeichen Base32 in Dreiergruppen (``ABC-DEF-GHJ-KLM``)."""
    raw = "".join(secrets.choice(RECOVERY_CODE_ALPHABET) for _ in range(RECOVERY_CODE_LENGTH))
    return "-".join(raw[i : i + 3] for i in range(0, RECOVERY_CODE_LENGTH, 3))


def normalize_recovery_code(code: str) -> str:
    """Eingabe vereinheitlichen: Groß, ohne Bindestriche und Leerzeichen."""
    return "".join(ch for ch in (code or "").upper() if ch.isalnum())


def hash_recovery_code(code: str) -> str:
    """SHA-256 eines Wiederherstellungscodes, unabhängig von Schreibweise."""
    return sha256_hex(normalize_recovery_code(code))


# --- Token-Erzeugung --------------------------------------------------------

def generate_api_token() -> tuple[str, str, str]:
    """Erzeuge einen frischen API-Token.

    Returns:
        (plaintext, prefix, sha256_hex):
        - ``plaintext`` wird einmalig dem User gezeigt
        - ``prefix`` (8 chars) wandert als Listen-Anzeige in die DB
        - ``sha256_hex`` ist der einzige Wert, der dauerhaft persistiert wird.
    """
    body = secrets.token_urlsafe(32)
    plaintext = f"{API_TOKEN_PREFIX}{body}"
    prefix = body[:8]
    return plaintext, prefix, sha256_hex(plaintext)


def generate_user_token() -> tuple[str, str]:
    """Plain-Token + SHA-256-Hex für Invite/Reset."""
    plain = secrets.token_urlsafe(32)
    return plain, sha256_hex(plain)


def generate_session_token() -> str:
    """48-Byte-urlsafe-Random für Cookie-Sessions."""
    return secrets.token_urlsafe(48)


def generate_webhook_secret() -> str:
    """Per-Page-Geheimnis für GitHub-Webhook-Signaturen."""
    return secrets.token_urlsafe(24)


def random_slug(length: int = 8) -> str:
    """URL-safer Random-Slug für Shared-Links."""
    return secrets.token_urlsafe(length)[:length]
