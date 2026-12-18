"""Schemata für Gruppen (ADR 0010)."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class GroupIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=80)
    # Leer = aus dem Namen vorschlagen.
    slug: str | None = Field(default=None, max_length=40)


class GroupEnableIn(BaseModel):
    """Body von ``POST /api/v1/admin/groups/enable``.

    ``name`` ist Pflicht beim ersten Einschalten; beim Wiedereinschalten
    gilt die frühere Standardgruppe weiter.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=80)
    slug: str | None = Field(default=None, max_length=40)


class GroupUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=80)
    slug: str | None = Field(default=None, min_length=3, max_length=40)


class GroupOut(BaseModel):
    id: int
    name: str
    slug: str
    created_at: datetime
    is_default: bool = False
    user_count: int = 0
    invite_count: int = 0
    # Regeln: ``None`` = keine eigene Vorgabe bzw. keine Grenze.
    default_storage_mb: int | None = None
    max_users: int | None = None
    denied_count: int = 0
    # Etappe B: IServ dieser Gruppe ist eingeschaltet und vollständig; Zahl
    # der Konten, die nur darüber hineinkommen (kein Passwort).
    iserv_enabled: bool = False
    iserv_only_count: int = 0
    listed_on_login: bool = False
    # Etappe C: Zahl der Einstellungen, mit denen die Gruppe von der Instanz abweicht.
    settings_count: int = 0
    # Schutz je Gruppe, Etappe A: Notschalter und Speichergrenze.
    # ``lock_mode`` None = nicht gesperrt; ``max_storage_mb`` None = keine Grenze.
    lock_mode: str | None = None
    locked_at: datetime | None = None
    lock_note: str = ""
    max_storage_mb: int | None = None
    storage_used_mb: float = 0
    # Etappe C: heute verschickte Mails an Konten der Gruppe und die
    # wirksame Tagesgrenze (0 = keine).
    mails_today: int = 0
    mail_max_per_day: int = 0


class GroupLockIn(BaseModel):
    """Body von ``POST /api/v1/admin/groups/{id}/lock``."""

    model_config = ConfigDict(extra="forbid")

    mode: str = Field(..., pattern="^(readonly|offline)$")
    note: str = Field(default="", max_length=500)
    # Pflicht ``true`` für die Standardgruppe (E3).
    confirm_default: bool = False


class GroupRuleItem(BaseModel):
    key: str
    group: str
    label: str
    min_role: str
    # In dieser Gruppe erlaubt (kein Eintrag in ``group_denied_permissions``).
    allowed: bool
    # Instanz-Schalter an? Ist er aus, gibt es die Funktion nirgends.
    available: bool


class GroupRulesOut(BaseModel):
    """Regeln einer Gruppe (``GET /api/v1/admin/groups/{id}/rules``)."""

    id: int
    name: str
    default_storage_mb: int | None
    instance_default_storage_mb: int
    max_users: int | None
    user_count: int
    max_storage_mb: int | None = None
    storage_used_mb: float = 0
    denied: list[str]
    items: list[GroupRuleItem]


class GroupRulesIn(BaseModel):
    """Nur gesendete Felder ändern sich; ``null`` entfernt Vorgabe bzw. Grenze."""

    model_config = ConfigDict(extra="forbid")

    denied: list[str] | None = None
    default_storage_mb: int | None = None
    max_users: int | None = None
    max_storage_mb: int | None = None


class GroupSettingChoice(BaseModel):
    value: str
    label: str


class GroupSettingItem(BaseModel):
    key: str
    section: str
    label: str
    # ``bool`` | ``int`` | ``choice`` | ``text`` | ``hosts``
    kind: str
    low: int | None = None
    high: int | None = None
    choices: list[GroupSettingChoice] = []
    max_chars: int | None = None
    hint: str = ""
    # Wert der Instanz, eigener Wert der Gruppe (``None`` = wie Instanz), wirksam.
    instance: Any = None
    value: Any = None
    overridden: bool = False
    effective: Any = None


class GroupSettingSection(BaseModel):
    key: str
    label: str


class GroupSettingsOut(BaseModel):
    """Einstellungen einer Gruppe (``GET /api/v1/admin/groups/{id}/settings``)."""

    group_id: int
    name: str
    sections: list[GroupSettingSection]
    items: list[GroupSettingItem]
    overridden_count: int
    can_edit: bool = False


class GroupSettingsIn(BaseModel):
    """Nur genannte Schlüssel ändern sich; ``null`` = wieder wie die Instanz."""

    model_config = ConfigDict(extra="forbid")

    values: dict[str, Any]


class GroupListOut(BaseModel):
    """Antwort von ``GET /api/v1/admin/groups``."""

    enabled: bool
    # Darf das Konto alle Gruppen sehen und verwalten (``system.groups``)?
    can_manage: bool
    own_group_id: int | None = None
    groups: list[GroupOut] = []
    # Gruppen waren schon einmal an: Name der früheren Standardgruppe, mit
    # der ein Wiedereinschalten weitermacht (nur für ``system.groups``).
    previous_default_name: str | None = None


class GroupIservOut(BaseModel):
    """IServ einer Gruppe (``GET /api/v1/admin/groups/{id}/iserv``).

    Das Secret selbst kommt nie zurück, nur ``iserv_client_secret_set``.
    """

    id: int
    name: str
    slug: str
    # Standardgruppe: Ihr IServ ist der der Instanz (gleiche Werte wie in
    # den System-Einstellungen).
    is_default: bool
    iserv_enabled: bool
    iserv_issuer: str
    iserv_client_id: str
    iserv_client_secret_set: bool
    iserv_configured: bool
    iserv_autocreate: bool
    iserv_teacher_markers: str
    contact_name: str
    contact_email: str
    listed_on_login: bool
    iserv_scopes: str
    iserv_groups_scope: str = "iserv:groups"
    # In IServ einzutragen — für alle Gruppen dieselbe Adresse.
    redirect_uri: str
    # Anmeldeadresse der Gruppe (``/g/<kürzel>``).
    group_url: str
    # Darf das Konto Adresse, Zugangsdaten und das Einschalten ändern?
    # Superadmin immer; Admin der Gruppe mit ``admin_may_connect``.
    can_edit_connection: bool
    # Sichtbarkeit in „Schule wählen“ und die Freigabe selbst: nur Superadmin.
    can_edit_listing: bool = False
    # Freigabe: Der Admin der Gruppe darf den IServ selbst einrichten.
    admin_may_connect: bool = False
    # Konten der Gruppe mit IServ-Verknüpfung — eine neue Adresse löst sie.
    linked_accounts: int = 0
    linked_without_password: int = 0


class GroupIservIn(BaseModel):
    """Nur gesendete Felder ändern sich.

    Leer gelassene Adresse, Client-ID, Secret und Kennzeichen bleiben
    unverändert. Adresse, Zugangsdaten und Einschalten verlangen
    ``system.groups`` oder die Freigabe ``admin_may_connect`` der Gruppe;
    ``listed_on_login`` und ``admin_may_connect`` nur ``system.groups``.
    """

    model_config = ConfigDict(extra="forbid")

    iserv_enabled: bool | None = None
    iserv_issuer: str | None = Field(default=None, max_length=300)
    iserv_client_id: str | None = Field(default=None, max_length=300)
    iserv_client_secret: str | None = Field(default=None, max_length=500)
    iserv_groups_scope: str | None = Field(default=None, max_length=40)
    listed_on_login: bool | None = None
    admin_may_connect: bool | None = None
    iserv_autocreate: bool | None = None
    iserv_teacher_markers: str | None = Field(default=None, max_length=2000)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: str | None = Field(default=None, max_length=300)
