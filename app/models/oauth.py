"""OAuth 2.1 für den MCP-Endpunkt (ADR 0007, Phase 2, Migration 0024).

Die App ist ihr eigener Authorization Server. Ein Zugriffstoken ist eine
Zeile in ``api_tokens`` mit gesetztem ``oauth_client_id`` (die „Verbindung“);
so laufen Bearer-Auflösung, Scopes, ``use_count`` und Audit unverändert.
Hier liegen nur die OAuth-eigenen Teile: registrierte Clients, einmalige
Autorisierungscodes und Refresh-Tokens. Codes, Refresh-Tokens und
Client-Secrets liegen ausschließlich als SHA-256-Hex in der DB.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class OAuthClient(Base):
    """Per Dynamic Client Registration (RFC 7591) angelegter Client."""

    __tablename__ = "oauth_clients"
    __table_args__ = (
        CheckConstraint(
            "token_endpoint_auth_method IN ('none','client_secret_post','client_secret_basic')",
            name="auth_method",
        ),
        CheckConstraint("length(client_name) > 0", name="client_name_nonempty"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    client_id: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    client_name: Mapped[str] = mapped_column(String, nullable=False)
    redirect_uris: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    token_endpoint_auth_method: Mapped[str] = mapped_column(String, nullable=False)
    # Nur bei vertraulichen Clients; nur der Hash.
    client_secret_hash: Mapped[str | None] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Letzte Einwilligung oder Token-Ausgabe — Aufräumen ungenutzter Clients.
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OAuthAuthorizationCode(Base):
    """Einmaliger Autorisierungscode (kurzlebig, PKCE S256 Pflicht)."""

    __tablename__ = "oauth_authorization_codes"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    code_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    client_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("oauth_clients.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    redirect_uri: Mapped[str] = mapped_column(String, nullable=False)
    scopes: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    code_challenge: Mapped[str] = mapped_column(String, nullable=False)
    resource: Mapped[str] = mapped_column(String, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Verbindung, die beim Einlösen entstand — wird bei erneutem Einlösen
    # widerrufen (OAuth 2.1, Abschnitt 4.1.3).
    api_token_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("api_tokens.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OAuthRefreshToken(Base):
    """Refresh-Token einer Verbindung; wird bei jeder Nutzung rotiert."""

    __tablename__ = "oauth_refresh_tokens"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    api_token_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("api_tokens.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # Gesetzt, sobald rotiert — eine zweite Nutzung widerruft die Verbindung.
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
