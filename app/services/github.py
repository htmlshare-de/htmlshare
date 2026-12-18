"""GitHub-Integration: Pull aus REST-API + Push-Webhook-Verifikation.

- ``fetch_file`` holt eine einzelne Datei via Contents-API (base64-encoded).
- ``verify_webhook`` prüft ``X-Hub-Signature-256`` per HMAC-SHA-256 mit
  constant-time-Vergleich.
- Replay-Schutz: Caller speichert ``X-GitHub-Delivery`` in
  ``github_links.last_event_id`` und ignoriert bekannte IDs.
"""
from __future__ import annotations

import base64
from dataclasses import dataclass

import httpx

from ..exceptions import AppError
from .crypto import decrypt, verify_github_signature

GITHUB_API = "https://api.github.com"


@dataclass
class GitHubFile:
    content: bytes
    filename: str
    size_bytes: int


async def fetch_file(
    *,
    repo: str,
    branch: str,
    file_path: str,
    encrypted_token: str | None,
) -> GitHubFile:
    """Hole eine Datei aus einem GitHub-Repo.

    ``encrypted_token`` ist der AES-GCM-Blob aus ``github_links.gh_token_enc``
    (leer/None für Public Repos).
    """
    if "/" not in repo:
        raise AppError(400, "GITHUB_REPO_INVALID", "Repo muss als 'owner/name' angegeben werden.")

    url = f"{GITHUB_API}/repos/{repo}/contents/{file_path.lstrip('/')}"
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "HTMLShare"}
    if encrypted_token:
        try:
            headers["Authorization"] = f"Bearer {decrypt(encrypted_token)}"
        except Exception as exc:
            raise AppError(
                500,
                "GITHUB_TOKEN_DECRYPT",
                "GitHub-Token konnte nicht entschlüsselt werden.",
            ) from exc

    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.get(url, params={"ref": branch}, headers=headers)

    if resp.status_code == 404:
        raise AppError(404, "GITHUB_FILE_NOT_FOUND", "Datei nicht im Repository gefunden.")
    if resp.status_code == 401:
        raise AppError(401, "GITHUB_AUTH_FAILED", "GitHub-Token ist ungültig.")
    if resp.status_code >= 400:
        raise AppError(
            resp.status_code,
            "GITHUB_API_ERROR",
            f"GitHub-API-Fehler: {resp.text[:200]}",
        )

    data = resp.json()
    if data.get("encoding") != "base64" or "content" not in data:
        raise AppError(502, "GITHUB_UNEXPECTED", "Unerwartete Antwort von GitHub.")

    content = base64.b64decode(data["content"])
    filename = file_path.split("/")[-1] or "index.html"
    return GitHubFile(content=content, filename=filename, size_bytes=len(content))


def verify_webhook(secret: str, payload: bytes, signature_header: str | None) -> bool:
    """Wrapper, damit Router nicht aus services.crypto importiert."""
    return verify_github_signature(secret, payload, signature_header)
