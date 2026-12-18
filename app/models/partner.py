"""Partner-Apps: Fremd-Apps senden SCORM-Pakete in bestätigte Konten.

ADR 0008, Migration 0033.

- ``PartnerApp``: eine verbundene Fremd-App (z. B. Scormit). Der Schlüssel
  ``sk_partner_…`` liegt nur als SHA-256-Hex in der DB. Nie hart gelöscht —
  Widerruf setzt ``revoked_at``.
- ``PartnerLink``: Zuordnung Partner ↔ HTMLShare-Konto. Der Partner schlägt
  per E-Mail vor (``pending``); erst die Bestätigung durch die Verwaltung
  setzt ``user_id`` (``confirmed``).
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class PartnerApp(Base):
    __tablename__ = "partner_apps"
    __table_args__ = (
        CheckConstraint("length(name) > 0", name="name_nonempty"),
        Index(
            "ux_partner_apps_name_active",
            text("lower(name)"),
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    key_hash: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    key_prefix: Mapped[str] = mapped_column(String, nullable=False)
    # Teilmenge von ``services.partner_apps.ACTIONS``.
    actions: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    key_rotated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    use_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0", default=0
    )
    # Ablauf, zu dem zuletzt erinnert wurde (services/reminders.py).
    reminder_sent_for: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class PartnerLink(Base):
    __tablename__ = "partner_links"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','confirmed','rejected','disconnected')", name="status"
        ),
        CheckConstraint(
            "disconnected_by IS NULL OR disconnected_by IN ('user','admin','partner')",
            name="disconnected_by",
        ),
        # Eine gültige Verbindung je Person und Partner.
        Index(
            "ux_partner_links_confirmed",
            "partner_app_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'confirmed'"),
        ),
        # Wiederholter Vorschlag liefert dieselbe ``ref``.
        Index(
            "ux_partner_links_pending",
            "partner_app_id",
            "proposed_email",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_partner_links_user_id", "user_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    partner_app_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("partner_apps.id", ondelete="CASCADE"), nullable=False
    )
    ref: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    status: Mapped[str] = mapped_column(String, nullable=False, default="pending")
    # Nur solange ``pending``; beim Entscheiden geleert (G2).
    proposed_email: Mapped[str | None] = mapped_column(String, nullable=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="CASCADE"), nullable=True
    )
    proposed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decided_by: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    disconnected_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    disconnected_by: Mapped[str | None] = mapped_column(String, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
