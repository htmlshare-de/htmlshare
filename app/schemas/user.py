"""Schemata für User-Verwaltung (Admin + Self-Service)."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from .api_token import CallerTokenOut

Role = Literal["superadmin", "admin", "teacher"]


class UserOut(BaseModel):
    """Selbst-Stammdaten und Admin-Listenelemente.

    Login-Identifier ist die Email (siehe docs/adr/0002-email-as-username.md).
    ``display_name`` wird aus ``first_name`` + ``last_name`` gebildet und
    fällt auf Email zurück.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    # ``None`` nur bei selbst registrierten Konten ohne Zugangsdaten (ADR 0006).
    email: EmailStr | None = None
    first_name: str
    last_name: str
    display_name: str
    role: Role
    is_active: bool
    is_system: bool
    # True solange Invite-Link noch nicht eingelöst wurde. Wird aus
    # ``User.password_hash IS NULL`` abgeleitet (Property auf dem Model).
    # Das Frontend braucht das, weil ``password_hash`` aus Sicherheits-
    # gründen nicht im Output landet.
    is_pending: bool
    # Selbstregistrierung per Einladungscode (ADR 0006).
    has_credentials: bool = True
    is_credentialless: bool = False
    signup_code_id: int | None = None
    must_change_pw: bool
    # Eigener Wert; None = folgt der app-weiten Vorgabe (Migration 0030).
    storage_mb: int | None = None
    # Nur in Admin-Antworten befüllt: wirksames Kontingent und Belegung.
    storage_effective_mb: int | None = None
    storage_used_bytes: int | None = None
    # Vorgabe, der das Konto ohne eigenen Wert folgt (Gruppe vor Instanz).
    storage_default_mb: int | None = None
    theme_pref: str | None = None
    # IServ-Verknüpfung (ADR 0003). Die UUID selbst bleibt serverseitig —
    # das Frontend braucht nur zu wissen, *ob* und *seit wann*.
    is_iserv_linked: bool = False
    iserv_linked_at: datetime | None = None
    # Befristetes Konto: letzter gültiger Tag.
    valid_until: date | None = None
    # Gruppe des Kontos (ADR 0010); ``None`` ohne Gruppen. Der Name wird nur
    # in Admin-Antworten und ``/me`` befüllt.
    group_id: int | None = None
    group_name: str | None = None
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None


class AdminUserOut(UserOut):
    """Eintrag der Admin-Benutzerliste: zusätzlich der Zwei-Faktor-Stand.

    Das Secret und die Codes verlassen den Server nie; die Liste erfährt
    nur, *ob* eingerichtet und ob 2FA für das Konto Pflicht ist.
    """

    mfa_enabled: bool = False
    mfa_required: bool = False
    # Recht „Updates“ (nur Anzeige): seit Migration 0032 = Rolle Superadmin.
    can_update: bool = False
    # Konto hat Abweichungen von seiner Rolle (user_permissions).
    has_own_permissions: bool = False
    # „Zugang durch“: admin | code | iserv | unknown, dazu der Name dessen,
    # der angelegt bzw. den Einladungscode erstellt hat.
    access_kind: str = "unknown"
    access_by: str | None = None
    # Dieses Konto verwaltet für den Betrachter nur ein Superadmin.
    superadmin_only: bool = False
    # Nur bei gelöschten Konten: ab dann löscht der Nachtlauf endgültig
    # (``deleted_at`` + Papierkorb-Frist, services/user_purge.py).
    purge_at: datetime | None = None
    # Wegen Ablauf gesperrt seit … und Löschung ab … (services/account_expiry.py).
    expired_at: datetime | None = None
    expiry_purge_at: datetime | None = None


class MeOut(UserOut):
    """Antwort von ``GET /api/v1/me``: Profil plus aufrufender Token.

    ``token`` ist nur bei Bearer-Auth gesetzt, bei Cookie-Session ``null``.
    So kann ein externes Werkzeug vorab prüfen, was es darf, statt erst an
    einer 403 zu scheitern.
    """

    token: CallerTokenOut | None = None
    # Wirksame Rechte des Kontos (Rolle + Abweichung, ohne Instanz-Schalter)
    # und Token-Grenzen der Rolle (ADR 0009).
    permissions: list[str] = []
    token_limits: dict[str, int] = {}
    # Standard- oder Expertenmodus und die sichtbaren Anzeige-Punkte.
    # Nur Anzeige — ``permissions`` bleibt maßgeblich.
    ui_mode: Literal["standard", "expert"] = "expert"
    ui_visible: list[str] = []


class UiModeIn(BaseModel):
    """Body von ``POST /api/v1/me/ui-mode``."""

    mode: Literal["standard", "expert"]


class VersionsCleanupIn(BaseModel):
    """Body von ``POST /api/v1/me/versions/cleanup``."""

    model_config = ConfigDict(extra="forbid")

    # Je Seite die letzte Vorversion behalten (Standard an, Entscheidung G).
    keep_previous: bool = True
    # Ab hier Aufräumen mit Eingaben (0.29.0). Ohne Angaben: wie bisher.
    # Gespeicherte Eingaben der Schüler:innen mit löschen (Standard aus).
    include_responses: bool = False
    # Nur löschen, was vor diesem Tag liegt (0 Uhr Ortszeit): Versionen nach
    # Hochladedatum, Eingaben nach letzter Änderung.
    older_than: date | None = None
    # Diese Seiten bleiben unberührt. Unbekannte und fremde IDs zählen nicht.
    exclude_page_ids: list[int] = Field(default_factory=list, max_length=1000)


class ResponsesCountOut(BaseModel):
    """Gespeicherte Eingaben: Seiten, Stände (Codes), Bytes."""

    pages: int = 0
    count: int = 0
    bytes: int = 0


class VersionsCountOut(BaseModel):
    """Ältere Versionen: Seiten, Versionen, Bytes (zählen nicht zum Kontingent).

    ``responses`` nennt die gespeicherten Eingaben; in Vorschau und Ergebnis
    des Aufräumens nur dann ungleich 0, wenn sie mit gelöscht werden.
    """

    pages: int
    versions: int
    bytes: int
    responses: ResponsesCountOut = Field(default_factory=ResponsesCountOut)


class StorageOut(BaseModel):
    """Belegung des eigenen Kontingents (``GET /api/v1/me/storage``)."""

    used_bytes: int
    quota_bytes: int


class AdminUserCreate(BaseModel):
    """Admin legt neuen User an. Zwei Modi.

    Vor- und Nachname sind Pflicht, damit jeder User einen anzeigbaren
    Namen hat (siehe ADR 0002).
    """

    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
    email: EmailStr
    role: Role = "teacher"
    mode: Literal["invite", "initial"] = "invite"
    # Nur für mode='initial' relevant — Klartext-Initial-Passwort.
    initial_password: str | None = Field(default=None, min_length=10, max_length=200)
    # Frischer TOTP-Code des Handelnden, nur bei Rolle ``superadmin``.
    mfa_code: str | None = Field(default=None, max_length=12)
    # Gruppe des neuen Kontos (ADR 0010). Leer = Gruppe des Handelnden; eine
    # andere Gruppe nur mit dem Recht ``system.groups``.
    group_id: int | None = None


class AdminUserUpdate(BaseModel):
    """Partial-Update auf einen User (alle Felder optional).

    ``first_name``/``last_name``/``email`` können vom Admin geändert werden
    (ADR 0002 — Email bleibt Admin-Recht). Email wird case-insensitive auf
    Duplikate geprüft.
    """

    first_name: str | None = Field(default=None, min_length=1, max_length=80)
    last_name: str | None = Field(default=None, min_length=1, max_length=80)
    email: EmailStr | None = None
    role: Role | None = None
    is_active: bool | None = None
    must_change_pw: bool | None = None
    storage_mb: int | None = Field(default=None, ge=0, le=10240)
    # True = eigenen Wert löschen, Konto folgt wieder der Vorgabe.
    storage_default: bool | None = None
    # Ablaufdatum des Kontos; ``valid_until_clear`` = True entfernt es. Ein
    # neues Datum holt ein abgelaufenes Konto zurück.
    valid_until: date | None = None
    valid_until_clear: bool | None = None
    # Zwei-Faktor-Pflicht nur für dieses Konto.
    mfa_required: bool | None = None
    # Frischer TOTP-Code des Handelnden, wenn die Rolle Superadmin dazukommt
    # oder wegfällt (ADR 0009).
    mfa_code: str | None = Field(default=None, max_length=12)
    # Konto in eine andere Gruppe hängen (ADR 0010, nur ``system.groups``).
    group_id: int | None = None


class InviteIssued(BaseModel):
    """Antwort beim Anlegen / Neusenden einer Einladung."""

    user: UserOut
    mail_sent: bool
    # Tagesgrenze für Mails erreicht: Die Mail ging nicht raus, der Link steht
    # in ``invite_link`` zum Weitergeben.
    mail_held: bool = False
    invite_link: str | None = None  # Fallback bei SMTP-Fehler
    expires_at: datetime


class ResetIssued(BaseModel):
    """Antwort beim Ausloesen eines Passwort-Resets."""

    mail_sent: bool
    mail_held: bool = False
    reset_link: str | None = None
    # Konto ohne E-Mail (ADR 0006): Link als QR zum Abscannen (data:-URI).
    reset_qr: str | None = None
    expires_at: datetime


class ThemeIn(BaseModel):
    pref: Literal["light", "dark"]


class ProfileUpdate(BaseModel):
    """Self-Service-Update der eigenen Stammdaten.

    Nur first_name + last_name änderbar. Email bleibt Admin-Recht
    (ADR 0002), Rolle/Storage sind ebenfalls Admin-Felder.
    """

    first_name: str = Field(..., min_length=1, max_length=80)
    last_name: str = Field(..., min_length=1, max_length=80)
