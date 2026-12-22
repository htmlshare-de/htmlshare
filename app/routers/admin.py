"""Admin-API (`/api/v1/admin/...`) — User-Mgmt, Stats, Audit, Settings.

Pflicht-Garantien (Service-Layer-Checks, kein UI-Disable):
- Mindestens 1 aktiver Admin
- Self-Aktion-Schutz (Admin kann eigenen Account nicht deaktivieren/löschen)
- System-User (Flag ``is_system=True``) werden in Listen ausgefiltert
- Pending-Login-Sperre wird automatisch durch ``users.password_hash IS NULL`` erfüllt

Login-Identifier ist die Email (siehe docs/adr/0002-email-as-username.md).
"""
from __future__ import annotations

from dataclasses import asdict
import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Query,
    Request,
    Response,
    UploadFile,
)
from email_validator import EmailNotValidError, validate_email
from pydantic import BaseModel
from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import (
    CurrentUser,
    _effective_scopes,
    ensure_browser,
    require_admin,
    require_permission,
)
from ..exceptions import AppError, Conflict, NotFound, ValidationError
from ..models import AuditLog, Page, SignupCode, User, UserToken
from ..schemas import Envelope, ListEnvelope, envelope, page_meta
from ..schemas.admin import (
    AdminStats,
    AppSettingsOut,
    AppSettingsUpdate,
    AuditLogOut,
    IservTestResult,
    PurgeConfirm,
    PurgePreview,
    PurgeResultOut,
    StorageDefaultPreview,
)
from ..schemas.user import (
    AdminUserCreate,
    AdminUserOut,
    AdminUserUpdate,
    InviteIssued,
    ResetIssued,
    UserOut,
)
from ..schemas.legal import TermsAdminOut, TermsAdminUpdate
from ..schemas.maintenance import (
    ChangelogBroadcastIn,
    ChangelogBroadcastPreview,
    ChangelogBroadcastResult,
    ChangelogBroadcastStatus,
    ChangelogTemplateOut,
    MaintenanceBannerIn,
    MaintenanceBannerOut,
    MaintenanceBroadcastIn,
    MaintenanceBroadcastPreview,
    MaintenanceBroadcastResult,
    MaintenanceBroadcastStatus,
    PreviewAdminStatus,
    PreviewRebuildResult,
)
from ..schemas.setup import MailTestResult
from ..services import (
    account_expiry,
    throttle,
    usage_limits,
    api_tokens as api_tokens_service,
    audit,
    backups as backups_service,
    privacy_check,
    reminders,
    branding,
    group_settings,
    groups as groups_service,
    help as help_svc,
    hosts,
    iserv as iserv_service,
    safe_fetch,
    knowledge as knowledge_service,
    landing,
    legal,
    links as links_service,
    localtime,
    mail,
    mail_limits,
    mcp_tools,
    mfa,
    oidc,
    previews,
    scorm as scorm_service,
    video as video_service,
    video_jobs as video_jobs_service,
    youtube as youtube_service,
    ytfetch as ytfetch_service,
    shares as shares_service,
    permissions as permissions_service,
    settings as settings_repo,
    storage,
    tokens as user_tokens,
    update_mails,
    updates as updates_service,
    user_purge,
)
from ..services.crypto import hash_password

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

# Rechte je Endpunkt (ADR 0009).
# Mit ``scope`` erreichen auch Tokens den Endpunkt (admin_api_enabled).
USERS = require_permission("admin.users", scope="users:admin")
AUDIT = require_permission("admin.audit", scope="audit:read")
CONTENT_OTHERS = require_permission("admin.content_others")
SETTINGS_ANY = require_permission(
    ("admin.settings", "system.settings"), scope=("settings:admin", "system:admin")
)
INSTANCE_SETTINGS = require_permission("admin.settings", scope="settings:admin")
SYSTEM_SETTINGS = require_permission("system.settings", scope="system:admin")
NOTICES = require_permission("admin.communication", scope="notices:admin")
MAINTENANCE = require_permission("system.maintenance", scope="system:admin")


# --- helpers ---------------------------------------------------------------

def _active_superadmin_count(db: Session, exclude_id: int | None = None) -> int:
    q = select(func.count(User.id)).where(
        User.role == "superadmin",
        User.is_active.is_(True),
        User.deleted_at.is_(None),
    )
    if exclude_id is not None:
        q = q.where(User.id != exclude_id)
    return int(db.execute(q).scalar_one())


def _ensure_admin_safety(db: Session, target: User, change: dict) -> None:
    """Verhindert, dass kein aktiver Superadmin übrig bleibt (409 ``LAST_SUPERADMIN``).

    Wird vor jeder Mutation aufgerufen, die ``target`` als Superadmin
    entfernen könnte (Rollenwechsel, Sperren, Löschen) — für jeden Weg
    gleich, Oberfläche wie API.
    """
    if target.role != "superadmin":
        return
    leaves = (
        (change.get("role") and change["role"] != "superadmin")
        or change.get("is_active") is False
        or change.get("delete")
    )
    if not leaves:
        return
    if _active_superadmin_count(db, exclude_id=target.id) < 1:
        raise Conflict(
            "LAST_SUPERADMIN",
            "Mindestens ein aktiver Superadmin muss erhalten bleiben.",
        )


def _ensure_may_manage(actor: CurrentUser, target: User) -> None:
    """Superadmin-Konten verwaltet nur ein Superadmin, und nie per Token.

    Ein Token ändert außerdem nie das eigene Konto.
    """
    if target.role == "superadmin":
        if not actor.is_superadmin:
            raise AppError(
                403,
                "SUPERADMIN_REQUIRED",
                "Superadmin-Konten verwaltet nur ein Superadmin.",
            )
        ensure_browser(actor)
    # Admin-Konten verwaltet nur ein Superadmin. Das eigene
    # Konto bleibt bearbeitbar; die Rolle schützt ``_ensure_admin_role_change``.
    if target.role == "admin" and not actor.is_superadmin and target.id != actor.id:
        raise AppError(
            403,
            "SUPERADMIN_REQUIRED",
            "Admin-Konten verwaltet nur ein Superadmin.",
        )
    if actor.auth_method == "bearer" and target.id == actor.id:
        raise Conflict(
            "SELF_FORBIDDEN",
            "Ein API-Token kann das eigene Konto nicht ändern.",
        )


def _check_fresh_totp(db: Session, actor: CurrentUser, code: str | None, request: Request) -> None:
    """Frischer TOTP-Code des Handelnden (Superadmin ernennen/entziehen)."""
    totp = mfa.confirmed_totp(db, actor.id)
    if totp is None:
        raise AppError(
            403,
            "MFA_ENROLMENT_REQUIRED",
            "Dafür ist die Zwei-Faktor-Anmeldung Pflicht. Bitte richte sie im Profil ein.",
        )
    if not (code or "").strip():
        raise ValidationError(
            "Bitte den Code aus der Authenticator-App eingeben.", field="mfa_code"
        )
    mfa.check_totp(db, actor.user, totp, code.strip(), request)


def _ensure_superadmin_change(
    db: Session, actor: CurrentUser, request: Request, code: str | None
) -> None:
    """Rolle Superadmin vergeben/entziehen: nur Superadmin, Browser, frischer Code."""
    ensure_browser(actor)
    if not actor.is_superadmin:
        raise AppError(
            403, "SUPERADMIN_REQUIRED", "Superadmins ernennt und entlässt nur ein Superadmin."
        )
    _check_fresh_totp(db, actor, code, request)


def admin_contact_hint(db: Session) -> str:
    """„… wende dich an <Kontakt>“ — Kontakt der Instanz, nie der einer Gruppe."""
    name = str(settings_repo.get_scalar(db, "admin_contact_name", "") or "").strip()
    email = str(settings_repo.get_scalar(db, "admin_contact_email", "") or "").strip()
    if name and email:
        return f"{name} ({email})"
    return email or name or "den Betreiber dieser Instanz"


def _ensure_admin_role_change(db: Session, actor: CurrentUser) -> None:
    """Rolle Admin vergeben oder entziehen: nur ein Superadmin (403)."""
    if not actor.is_superadmin:
        raise AppError(
            403,
            "SUPERADMIN_REQUIRED",
            "Admins ernennt und entlässt nur ein Superadmin. Soll jemand Admin "
            f"werden, wende dich an {admin_contact_hint(db)}.",
            field="role",
        )


# Audit-Einträge, die zeigen, wer wem Zugang gegeben oder genommen hat
# (Schnellfilter „Zugänge“ im Audit-Log und CSV-Export).
ACCESS_ACTIONS = (
    "user.created",
    "signup.redeemed",
    "user.iserv.self_provisioned",
    "user.role_changed",
    "user.group_changed",
    "user.restored",
    "user.deleted",
    "signup.invite.created",
)
ACCESS_LABELS = {
    "user.created": "Konto angelegt",
    "signup.redeemed": "Einladungscode eingelöst",
    "user.iserv.self_provisioned": "Konto über IServ entstanden",
    "user.role_changed": "Rolle geändert",
    "user.group_changed": "Gruppe gewechselt",
    "user.restored": "Konto wiederhergestellt",
    "user.deleted": "Konto gesperrt (Papierkorb)",
    "signup.invite.created": "Einladungscode erstellt",
}


def _load_managed(db: Session, actor: CurrentUser, uid: int) -> User:
    target = _load_user(db, uid, actor)
    _ensure_may_manage(actor, target)
    return target


def _ensure_not_self(actor: CurrentUser, target_id: int, action: str) -> None:
    if actor.id == target_id:
        raise Conflict(
            "SELF_ACTION_BLOCKED",
            f"Du kannst dein eigenes Konto nicht {action}.",
        )


def _load_user(db: Session, uid: int, actor: CurrentUser) -> User:
    """Konto laden; Konten fremder Gruppen sind 404 (ADR 0010, G1).

    Jeder ``/users/{uid}/…``-Endpunkt lädt hierüber — so ist die Eingrenzung
    auf die eigene Gruppe an einer Stelle erzwungen.
    """
    user = db.get(User, uid)
    if user is None:
        raise NotFound("user", "User nicht gefunden.")
    groups_service.ensure_visible(db, actor.user, user)
    return user


def _access_by(db: Session, actor: User | None, users: list[User]) -> dict[int, tuple[str, str | None]]:
    """„Zugang durch“ je Konto: ``(Art, Name)``.

    Arten: ``admin`` (angelegt oder eingeladen), ``code`` (Einladungscode,
    Name = wer den Code erstellt hat), ``iserv`` (beim ersten Anmelden über
    IServ entstanden), ``unknown`` (nicht erfasst, etwa das erste Konto).
    Namen von Konten, die der Betrachter nicht sehen darf, bleiben verdeckt.
    """
    inviter_ids = {u.invited_by for u in users if u.invited_by}
    inviters = {
        row.id: row
        for row in db.execute(select(User).where(User.id.in_(inviter_ids))).scalars()
    } if inviter_ids else {}

    def name_of(uid: int | None) -> str | None:
        who = inviters.get(uid) if uid else None
        if who is None:
            return "gelöschtes Konto" if uid else None
        if actor is not None and not groups_service.is_visible(db, actor, who):
            return "ein Superadmin" if who.role == "superadmin" else "ein anderes Konto"
        return who.display_name

    out: dict[int, tuple[str, str | None]] = {}
    for u in users:
        if u.signup_code_id is not None:
            out[u.id] = ("code", name_of(u.invited_by))
        elif u.invited_by:
            out[u.id] = ("admin", name_of(u.invited_by))
        elif (
            u.iserv_linked_at is not None
            and abs((u.iserv_linked_at - u.created_at).total_seconds()) < 120
        ):
            out[u.id] = ("iserv", None)
        else:
            out[u.id] = ("unknown", None)
    return out


def _admin_user_out(
    db: Session, users: list[User], actor: CurrentUser | None = None
) -> list[AdminUserOut]:
    """Listenelemente mit Zwei-Faktor-Stand, belegtem Speicher und wirksamem
    Kontingent (je eine Abfrage für alle)."""
    ids = [u.id for u in users]
    access = _access_by(db, actor.user if actor else None, users)
    enabled = mfa.enabled_user_ids(db, ids)
    default_mb = storage.default_quota_mb(db)
    used = storage.storage_used_by_users(db, ids)
    own_perms = permissions_service.users_with_overrides(db, ids)
    group_names = groups_service.names(db, [u.group_id for u in users])
    out = []
    for u in users:
        item = AdminUserOut.model_validate(u)
        item.group_name = group_names.get(u.group_id)
        item.mfa_enabled = u.id in enabled
        item.mfa_required = bool(u.mfa_required)
        item.storage_effective_mb = storage.effective_quota_mb(db, u, default_mb)
        item.storage_default_mb = storage.account_default_mb(db, u, default_mb)
        item.storage_used_bytes = used.get(u.id, 0)
        item.purge_at = user_purge.purge_at(db, u)
        item.expiry_purge_at = account_expiry.purge_at(db, u)
        item.can_update = u.role == "superadmin"
        item.has_own_permissions = u.id in own_perms
        item.access_kind, item.access_by = access[u.id]
        # Admin-Konten verwaltet nur ein Superadmin (Knöpfe in der Liste).
        item.superadmin_only = u.role == "superadmin" or (
            u.role == "admin" and actor is not None and not actor.is_superadmin and u.id != actor.id
        )
        out.append(item)
    return out


def _public_base(db: Session, request: Request) -> str:
    share_host = settings_repo.get_scalar(db, "share_host")
    if share_host:
        return f"https://{share_host}"
    return str(request.base_url).rstrip("/")


# --- users -----------------------------------------------------------------

@router.get("/users", response_model=ListEnvelope[list[AdminUserOut]])
def list_users(
    _admin: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
    status: Annotated[
        Literal[
            "all", "active", "inactive", "pending", "credentialless", "deleted", "expired"
        ],
        Query(),
    ] = "all",
    signup_invite_id: Annotated[int | None, Query()] = None,
    # Gruppen (ADR 0010): ohne Angabe die eigene Gruppe; ``all`` oder eine ID
    # nur mit dem Recht ``system.groups``.
    group: Annotated[str | None, Query(max_length=20)] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    clauses = [User.is_system.is_(False)]
    clauses += groups_service.user_clauses(groups_service.scope(db, _admin, group))
    no_credentials = and_(User.password_hash.is_(None), User.iserv_uuid.is_(None))
    if status == "active":
        clauses += [
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            or_(not_(no_credentials), User.signup_code_id.is_not(None)),
        ]
    elif status == "inactive":
        # Von Hand gesperrt — wegen Ablauf gesperrte Konten stehen unter „expired“.
        clauses += [
            User.is_active.is_(False),
            User.expired_at.is_(None),
            User.deleted_at.is_(None),
        ]
    elif status == "expired":
        clauses += [User.expired_at.is_not(None), User.deleted_at.is_(None)]
    elif status == "pending":
        clauses += [no_credentials, User.signup_code_id.is_(None), User.deleted_at.is_(None)]
    elif status == "credentialless":
        clauses += [no_credentials, User.signup_code_id.is_not(None), User.deleted_at.is_(None)]
    elif status == "deleted":
        clauses += [User.deleted_at.is_not(None)]
    if signup_invite_id is not None:
        clauses.append(
            User.signup_code_id.in_(
                select(SignupCode.id).where(SignupCode.invite_id == signup_invite_id)
            )
        )

    total = db.execute(
        select(func.count()).select_from(
            select(User.id).where(and_(*clauses)).subquery()
        )
    ).scalar_one()
    rows = db.execute(
        select(User).where(and_(*clauses)).order_by(User.created_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    return ListEnvelope(
        data=_admin_user_out(db, list(rows), _admin),
        meta=page_meta(total=total, limit=limit, offset=offset),
    )


@router.post("/users", response_model=Envelope[InviteIssued], status_code=201)
async def create_user(
    payload: AdminUserCreate,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Lege einen neuen User an. Zwei Modi."""
    email_lc = payload.email.lower()
    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()

    # Email darf unter aktiven Usern noch nicht vergeben sein.
    existing = db.execute(
        select(User.id).where(
            func.lower(User.email) == email_lc,
            User.deleted_at.is_(None),
        )
    ).first()
    if existing:
        raise Conflict("USER_TAKEN", "E-Mail bereits vergeben.")

    if payload.role == "superadmin":
        _ensure_superadmin_change(db, admin_user, request, payload.mfa_code)
    elif payload.role == "admin":
        _ensure_admin_role_change(db, admin_user)

    if payload.mode == "initial" and not payload.initial_password:
        raise ValidationError(
            "Initial-Passwort erforderlich.", field="initial_password"
        )

    # Gruppe: die eigene; wer alle Gruppen sieht, darf wählen (ADR 0010).
    group_id = groups_service.for_new_account(db, admin_user, payload.group_id)
    groups_service.ensure_capacity(db, group_id)
    # Modus neuer Konten: Vorgabe der Gruppe, in der das Konto entsteht.
    with group_settings.scope(db, group_id):
        ui_mode = permissions_service.new_account_ui_mode(db)

    user = User(
        group_id=group_id,
        email=payload.email,
        first_name=first_name,
        last_name=last_name,
        password_hash=hash_password(payload.initial_password) if payload.mode == "initial" else None,
        role=payload.role,
        is_active=True,
        must_change_pw=payload.mode == "initial",
        invited_by=admin_user.id,
        ui_mode=ui_mode,
    )
    db.add(user)
    db.flush()

    audit.write(
        db,
        action="user.created",
        actor_user_id=admin_user.id,
        target_type="user",
        target_id=user.id,
        payload={"email": user.email, "role": user.role, "mode": payload.mode},
        request=request,
    )

    invite_link: str | None = None
    mail_sent = False
    mail_held = False
    expires_at = datetime.now(timezone.utc)

    if payload.mode == "invite":
        plain, expires_at = user_tokens.issue(
            db, user_id=user.id, kind="invite", created_by=admin_user.id
        )
        base = _public_base(db, request)
        url = f"{base}/auth/invite/{plain}"
        audit.write(
            db,
            action="token.invite.issued",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=user.id,
            request=request,
        )
        # Mailversand mit Fallback — bei Fehlern Link im UI anzeigen.
        try:
            await mail.send_invite(
                db, recipient=user.email, first_name=user.first_name, invite_url=url,
                group_id=user.group_id, skip_group_limit=admin_user.is_superadmin,
            )
            mail_sent = True
        except mail.MailNotConfigured:
            invite_link = url
        except mail.MailHeld:
            invite_link = url
            mail_held = True
        except Exception:
            invite_link = url

    db.commit()
    db.refresh(user)
    return envelope(
        InviteIssued(
            user=UserOut.model_validate(user),
            mail_sent=mail_sent,
            mail_held=mail_held,
            invite_link=invite_link,
            expires_at=expires_at,
        )
    )


@router.put("/users/{uid}", response_model=Envelope[AdminUserOut])
def update_user(
    uid: int,
    payload: AdminUserUpdate,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    target = _load_managed(db, admin_user, uid)
    changes: dict = {}
    profile_fields_changed: list[str] = []

    if payload.first_name is not None:
        new_first = payload.first_name.strip()
        if new_first != target.first_name:
            target.first_name = new_first
            profile_fields_changed.append("first_name")
    if payload.last_name is not None:
        new_last = payload.last_name.strip()
        if new_last != target.last_name:
            target.last_name = new_last
            profile_fields_changed.append("last_name")
    if payload.email is not None:
        new_email_lc = payload.email.lower()
        if new_email_lc != (target.email or "").lower():
            # Duplikat-Check unter aktiven Usern (case-insensitive)
            conflict = db.execute(
                select(User.id).where(
                    func.lower(User.email) == new_email_lc,
                    User.deleted_at.is_(None),
                    User.id != target.id,
                )
            ).first()
            if conflict:
                raise Conflict(
                    "EMAIL_TAKEN", "Diese E-Mail ist bereits vergeben.", field="email"
                )
            changes["email"] = (target.email, payload.email)
            target.email = payload.email
    if payload.role is not None and payload.role != target.role:
        # Erst „letzter Superadmin?“, dann nach dem Code fragen.
        _ensure_admin_safety(db, target, {"role": payload.role})
        if payload.role == "superadmin" or target.role == "superadmin":
            _ensure_superadmin_change(db, admin_user, request, payload.mfa_code)
        elif "admin" in (payload.role, target.role):
            _ensure_admin_role_change(db, admin_user)
        changes["role"] = (target.role, payload.role)
        target.role = payload.role
        # Herabstufen: Abweichungen über der neuen Rolle fallen weg.
        dropped = permissions_service.drop_overrides_above_role(db, target)
        if dropped:
            changes["dropped_permissions"] = dropped
        permissions_service.invalidate_cache()
        if target.role == "superadmin" and target.valid_until is not None:
            # Superadmins laufen nie ab.
            account_expiry.set_valid_until(
                db, target, None, actor_id=admin_user.id, request=request
            )
    # Ablaufdatum: setzen, ändern, entfernen. Ein neues Datum (oder das
    # Entfernen) holt ein wegen Ablauf gesperrtes Konto zurück.
    if payload.valid_until_clear and payload.valid_until is not None:
        raise ValidationError(
            "Entweder ein Datum oder „unbefristet“, nicht beides.", field="valid_until"
        )
    if payload.valid_until_clear or payload.valid_until is not None:
        account_expiry.set_valid_until(
            db,
            target,
            None if payload.valid_until_clear else payload.valid_until,
            actor_id=admin_user.id,
            request=request,
        )
    elif payload.is_active and target.expired_at is not None:
        raise Conflict(
            "ACCOUNT_EXPIRED",
            "Dieses Konto ist abgelaufen. Ändere zuerst das Ablaufdatum, "
            "dann ist es wieder aktiv.",
            field="valid_until",
        )
    if payload.is_active is not None and payload.is_active != target.is_active:
        if not payload.is_active:
            _ensure_not_self(admin_user, target.id, "deaktivieren")
            _ensure_admin_safety(db, target, {"is_active": False})
        changes["is_active"] = (target.is_active, payload.is_active)
        target.is_active = payload.is_active
        if not payload.is_active:
            # F6: gesperrtes Konto veröffentlicht nichts mehr und ist abgemeldet.
            user_purge.deactivate_access(db, target.id)
    if payload.must_change_pw is not None:
        target.must_change_pw = payload.must_change_pw
        changes["must_change_pw"] = payload.must_change_pw
    # Kontingent: ``storage_default`` setzt auf die Vorgabe zurück (NULL),
    # ``storage_mb`` setzt einen eigenen Wert. Beides zugleich ist ein Fehler.
    if payload.storage_default and payload.storage_mb is not None:
        raise ValidationError(
            "Entweder Vorgabe oder eigener Wert, nicht beides.", field="storage_mb"
        )
    new_storage = (
        None if payload.storage_default
        else payload.storage_mb if payload.storage_mb is not None
        else target.storage_mb
    )
    if new_storage != target.storage_mb:
        changes["storage_mb"] = (target.storage_mb, new_storage)
        target.storage_mb = new_storage
    if payload.mfa_required is not None and payload.mfa_required != target.mfa_required:
        # Pflicht fürs eigene Konto nur, wenn man selbst eingerichtet und
        # bestätigt hat — sonst sperrt man sich mit dem nächsten Klick aus.
        if payload.mfa_required:
            mfa.ensure_policy_on(db, target.role)
        if payload.mfa_required and target.id == admin_user.id:
            mfa.ensure_self_ready(db, admin_user.user, admin_user.session_token)
        changes["mfa_required"] = payload.mfa_required
        target.mfa_required = payload.mfa_required
    # Umhängen in eine andere Gruppe: nur mit ``system.groups`` (ADR 0010).
    if payload.group_id is not None and payload.group_id != target.group_id:
        if not groups_service.enabled(db):
            raise AppError(
                404, "FEATURE_DISABLED", "Gruppen sind auf dieser Instanz ausgeschaltet."
            )
        if not permissions_service.has(db, admin_user.user, "system.groups"):
            raise AppError(
                403, "GROUP_FORBIDDEN", "Konten hängt nur ein Superadmin in eine andere Gruppe."
            )
        new_group = groups_service.get(db, payload.group_id)
        old_gid, new_gid, iserv_unlinked = groups_service.move_user(db, target, new_group)
        changes["group"] = (old_gid, new_gid)
        if iserv_unlinked:
            audit.write(
                db,
                action="user.iserv.unlinked",
                actor_user_id=admin_user.id,
                target_type="user",
                target_id=target.id,
                payload={"via": "group_changed"},
                request=request,
            )

    if "group" in changes:
        audit.write(
            db,
            action="user.group_changed",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            payload={
                "old": changes["group"][0],
                "new": changes["group"][1],
                "old_name": groups_service.name_of(db, changes["group"][0]),
                "new_name": groups_service.name_of(db, changes["group"][1]),
            },
            request=request,
        )
    if profile_fields_changed:
        audit.write(
            db,
            action="user.profile_updated",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            payload={"by_admin": True, "changes": profile_fields_changed},
            request=request,
        )
    if "email" in changes:
        audit.write(
            db,
            action="user.email_changed",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            payload={
                "old": changes["email"][0].lower(),
                "new": changes["email"][1].lower(),
            },
            request=request,
        )
    if "role" in changes:
        audit.write(
            db,
            action="user.role_changed",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            payload={
                "old": changes["role"][0],
                "new": changes["role"][1],
                **(
                    {"dropped_permissions": changes["dropped_permissions"]}
                    if changes.get("dropped_permissions")
                    else {}
                ),
            },
            request=request,
        )
    if "storage_mb" in changes:
        audit.write(
            db,
            action="user.storage_changed",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            # None = folgt der Vorgabe.
            payload={"old_mb": changes["storage_mb"][0], "new_mb": changes["storage_mb"][1]},
            request=request,
        )
    if "is_active" in changes:
        action = "user.deactivated" if not changes["is_active"][1] else "user.activated"
        audit.write(
            db,
            action=action,
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            request=request,
        )
    if "mfa_required" in changes:
        audit.write(
            db,
            action="user.2fa.required_changed",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            payload={"required": changes["mfa_required"]},
            request=request,
        )
    db.commit()
    db.refresh(target)
    return envelope(_admin_user_out(db, [target], admin_user)[0])


@router.delete("/users/{uid}/2fa", status_code=204)
def reset_user_2fa(
    uid: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Zwei-Faktor-Anmeldung eines anderen Kontos zurücksetzen.

    Löscht Secret und Wiederherstellungscodes und hebt die Bestätigung
    aller Sitzungen des Kontos auf. Fürs eigene Konto gesperrt (409) — dafür
    gibt es „Abschalten“ im Profil bzw. den Notzugang per CLI.
    """
    if admin_user.id == uid:
        raise Conflict(
            "SELF_ACTION_BLOCKED",
            "Die eigene Zwei-Faktor-Anmeldung lässt sich hier nicht zurücksetzen. "
            "Abschalten geht im Profil.",
        )
    target = _load_managed(db, admin_user, uid)
    if mfa.remove(db, target.id):
        audit.write(
            db,
            action="user.2fa.reset",
            actor_user_id=admin_user.id,
            target_type="user",
            target_id=target.id,
            payload={"via": "admin"},
            request=request,
        )
    db.commit()
    return Response(status_code=204)


@router.post("/users/{uid}/reset", response_model=Envelope[ResetIssued])
async def reset_password(
    uid: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    target = _load_managed(db, admin_user, uid)
    if target.deleted_at is not None:
        raise NotFound("user", "User nicht gefunden.")
    plain, expires_at = user_tokens.issue(
        db, user_id=target.id, kind="password_reset", created_by=admin_user.id
    )
    audit.write(
        db,
        action="token.reset.issued",
        actor_user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        request=request,
    )

    base = _public_base(db, request)
    url = f"{base}/auth/reset/{plain}"
    mail_sent = False
    mail_held = False
    reset_link: str | None = None
    reset_qr: str | None = None
    if not target.email:
        # Konto ohne Zugangsdaten (ADR 0006): Link nur zum Weitergeben, als
        # Anzeige/QR im Admin-UI — es gibt keine Adresse für eine Mail.
        import base64
        import io

        import qrcode

        reset_link = url
        buf = io.BytesIO()
        qrcode.make(url, border=2).save(buf, format="PNG")
        reset_qr = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    else:
        try:
            await mail.send_reset(
                db, recipient=target.email, first_name=target.first_name, reset_url=url,
                group_id=target.group_id, skip_group_limit=admin_user.is_superadmin,
            )
            mail_sent = True
        except mail.MailNotConfigured:
            reset_link = url
        except mail.MailHeld:
            reset_link = url
            mail_held = True
        except Exception:
            reset_link = url

    db.commit()
    return envelope(
        ResetIssued(
            mail_sent=mail_sent, mail_held=mail_held, reset_link=reset_link,
            reset_qr=reset_qr, expires_at=expires_at,
        )
    )


@router.post("/users/{uid}/invite/resend", response_model=Envelope[InviteIssued])
async def resend_invite(
    uid: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    target = _load_managed(db, admin_user, uid)
    if target.password_hash is not None or target.signup_code_id is not None:
        raise Conflict(
            "ALREADY_ACTIVATED",
            "Dieser User hat sein Konto bereits aktiviert.",
        )
    plain, expires_at = user_tokens.issue(
        db, user_id=target.id, kind="invite", created_by=admin_user.id
    )
    audit.write(
        db,
        action="token.invite.issued",
        actor_user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        payload={"resent": True},
        request=request,
    )
    base = _public_base(db, request)
    url = f"{base}/auth/invite/{plain}"
    mail_sent = False
    mail_held = False
    invite_link: str | None = None
    try:
        await mail.send_invite(
            db, recipient=target.email, first_name=target.first_name, invite_url=url,
            group_id=target.group_id, skip_group_limit=admin_user.is_superadmin,
        )
        mail_sent = True
    except mail.MailNotConfigured:
        invite_link = url
    except mail.MailHeld:
        invite_link = url
        mail_held = True
    except Exception:
        invite_link = url

    db.commit()
    return envelope(
        InviteIssued(
            user=UserOut.model_validate(target),
            mail_sent=mail_sent,
            mail_held=mail_held,
            invite_link=invite_link,
            expires_at=expires_at,
        )
    )


@router.delete("/users/{uid}", status_code=204)
def delete_user(
    uid: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Stufe 1: Konto sperren und in den Papierkorb legen.

    Freigaben werden ab sofort nicht mehr ausgeliefert, Sitzungen und
    API-Tokens enden, offene Sendungen werden geschlossen. Nach der
    Papierkorb-Frist löscht der Nachtlauf endgültig (``user_purge``).
    """
    target = _load_managed(db, admin_user, uid)
    if target.deleted_at is not None:
        return Response(status_code=204)
    _ensure_not_self(admin_user, target.id, "löschen")
    _ensure_admin_safety(db, target, {"delete": True})
    target.deleted_at = datetime.now(timezone.utc)
    target.is_active = False
    effects = user_purge.deactivate_access(db, target.id)
    audit.write(
        db,
        action="user.deleted",
        actor_user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        payload=effects,
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/users/{uid}/restore", response_model=Envelope[AdminUserOut])
def restore_user(
    uid: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Gelöschtes Konto aus dem Papierkorb zurückholen.

    Seiten, Freigaben und Eingaben sind sofort wieder da; Sitzungen und
    API-Tokens bleiben beendet.
    """
    target = _load_managed(db, admin_user, uid)
    user_purge.restore(db, target)
    audit.write(
        db,
        action="user.restored",
        actor_user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        request=request,
    )
    db.commit()
    db.refresh(target)
    return envelope(_admin_user_out(db, [target], admin_user)[0])


@router.get("/users/{uid}/purge-preview", response_model=Envelope[PurgePreview])
def purge_preview(
    uid: int,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Zahlen für den Dialog „Endgültig löschen“."""
    target = _load_user(db, uid, admin_user)
    user_purge.check_purgeable(target, actor_id=admin_user.id)
    counts = user_purge.counts(db, target.id)
    return envelope(
        PurgePreview(
            user_id=target.id,
            display_name=target.display_name,
            confirm_label=user_purge.confirm_label(target),
            deleted_at=target.deleted_at,
            purge_at=user_purge.purge_at(db, target),
            **asdict(counts),
        )
    )


@router.post("/users/{uid}/purge", response_model=Envelope[PurgeResultOut])
def purge_user(
    uid: int,
    payload: PurgeConfirm,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Stufe 2: Konto mit allen Seiten, Dateien und Resten endgültig löschen.

    Nur für Konten im Papierkorb; Bestätigung per abgetippter E-Mail.
    """
    target = _load_managed(db, admin_user, uid)
    user_purge.check_purgeable(target, actor_id=admin_user.id)
    user_purge.check_confirmation(target, payload.confirm)
    result = user_purge.purge(db, target, actor_id=admin_user.id, trigger="manual")
    db.commit()
    user_purge.remove_files(result)
    return envelope(
        PurgeResultOut(
            user_id=result.user_id,
            files_removed=result.files_removed,
            audit_rows_anonymized=result.audit_rows_anonymized,
            **asdict(result.counts),
        )
    )


@router.delete("/users/{uid}/iserv", status_code=204)
def unlink_user_iserv(
    uid: int,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Fremde IServ-Verknüpfung lösen (ADR 0003).

    Gedacht für den Fall, dass eine Verknüpfung am falschen Konto hängt.
    Die Aussperr-Prüfung gilt auch hier: Ein Konto ohne Passwort verliert
    mit der Verknüpfung seinen einzigen Zugang — dann erst einen
    Passwort-Reset auslösen.
    """
    target = _load_managed(db, admin_user, uid)
    if not target.is_iserv_linked:
        return Response(status_code=204)
    if not iserv_service.can_unlink(target):
        raise Conflict(
            "ISERV_UNLINK_LOCKOUT",
            "Dieses Konto hat kein Passwort — ohne die IServ-Verknüpfung "
            "käme niemand mehr hinein. Bitte zuerst einen Passwort-Reset "
            "auslösen.",
        )
    iserv_service.unlink(target)
    audit.write(
        db,
        action="user.iserv.unlinked",
        actor_user_id=admin_user.id,
        target_type="user",
        target_id=target.id,
        payload={"by_admin": True},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# --- audit + stats ---------------------------------------------------------

@router.get("/users/{uid}/audit", response_model=Envelope[list[AuditLogOut]])
def user_audit(
    uid: int,
    _admin: Annotated[CurrentUser, Depends(USERS)],
    db: Annotated[Session, Depends(get_db)],
    limit: int = Query(20, ge=1, le=200),
):
    _load_user(db, uid, _admin)
    rows = db.execute(
        select(AuditLog).where(
            or_(AuditLog.actor_user_id == uid, AuditLog.target_id == uid)
        ).order_by(AuditLog.occurred_at.desc()).limit(limit)
    ).scalars().all()
    return envelope([AuditLogOut.model_validate(r) for r in rows])


@router.get("/audit-log", response_model=ListEnvelope[list[AuditLogOut]])
def audit_log(
    _admin: Annotated[CurrentUser, Depends(AUDIT)],
    db: Annotated[Session, Depends(get_db)],
    action: Optional[str] = Query(None),
    actor: Optional[int] = Query(None),
    target_type: Optional[str] = Query(None),
    group: Annotated[str | None, Query(max_length=20)] = None,
    preset: Annotated[str | None, Query(max_length=20)] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    # Gruppen (ADR 0010): Einträge der eigenen Gruppe; Einträge ohne Gruppe
    # (Systemläufe, Anmeldung ohne Konto) nur mit ``group=all``.
    clauses = groups_service.audit_clauses(groups_service.scope(db, _admin, group))
    # „Zugänge“: wer wem ein Konto gegeben, die Rolle geändert oder es gesperrt hat.
    if preset == "access":
        clauses.append(AuditLog.action.in_(ACCESS_ACTIONS))
    if action:
        clauses.append(AuditLog.action == action)
    if actor:
        clauses.append(AuditLog.actor_user_id == actor)
    if target_type:
        clauses.append(AuditLog.target_type == target_type)
    base = select(AuditLog)
    if clauses:
        base = base.where(and_(*clauses))
    total = db.execute(
        select(func.count()).select_from(base.subquery())
    ).scalar_one()
    rows = db.execute(
        base.order_by(AuditLog.occurred_at.desc()).limit(limit).offset(offset)
    ).scalars().all()
    return ListEnvelope(
        data=_audit_out(db, rows),
        meta=page_meta(total=total, limit=limit, offset=offset),
    )


def _audit_out(db: Session, rows) -> list[AuditLogOut]:
    """Einträge mit den Namen des handelnden und des betroffenen Kontos."""
    ids = {r.actor_user_id for r in rows if r.actor_user_id} | {
        r.target_id for r in rows if r.target_type == "user" and r.target_id
    }
    names = {
        u.id: u.display_name
        for u in db.execute(select(User).where(User.id.in_(ids))).scalars()
    } if ids else {}
    out = []
    for r in rows:
        item = AuditLogOut.model_validate(r)
        item.actor_name = names.get(r.actor_user_id) if r.actor_user_id else None
        if r.target_type == "user" and r.target_id:
            item.target_name = names.get(r.target_id)
        item.action_label = ACCESS_LABELS.get(r.action)
        out.append(item)
    return out


@router.get("/audit-log/zugaenge.csv", include_in_schema=False)
def audit_access_csv(
    actor: Annotated[CurrentUser, Depends(AUDIT)],
    db: Annotated[Session, Depends(get_db)],
):
    """Zugänge als CSV — nur Superadmins (Entscheidung D), höchstens 5000 Zeilen."""
    if not actor.is_superadmin:
        raise AppError(403, "SUPERADMIN_REQUIRED", "Den Export der Zugänge gibt es nur für Superadmins.")
    ensure_browser(actor)
    rows = db.execute(
        select(AuditLog)
        .where(AuditLog.action.in_(ACCESS_ACTIONS))
        .order_by(AuditLog.occurred_at.desc())
        .limit(5000)
    ).scalars().all()
    group_names = groups_service.names(db, [r.group_id for r in rows])
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerow(["Zeit", "Vorgang", "Durch", "Konto", "E-Mail", "Rolle", "Gruppe"])
    for item, r in zip(_audit_out(db, rows), rows):
        payload = r.payload or {}
        role = payload.get("role")
        if isinstance(role, (list, tuple)):
            role = " → ".join(str(x) for x in role)
        writer.writerow([
            localtime.fmt_datetime(r.occurred_at),
            item.action_label or r.action,
            item.actor_name or ("–" if not r.actor_user_id else f"Konto {r.actor_user_id}"),
            item.target_name or (f"Konto {r.target_id}" if r.target_id else "–"),
            payload.get("email") or "",
            role or "",
            group_names.get(r.group_id) or "",
        ])
    return Response(
        content="\ufeff" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="zugaenge.csv"'},
    )


@router.get("/stats", response_model=Envelope[AdminStats])
def stats(
    _admin: Annotated[CurrentUser, Depends(require_admin)],
    db: Annotated[Session, Depends(get_db)],
    group: Annotated[str | None, Query(max_length=20)] = None,
):
    # Gruppen (ADR 0010): Zahlen der eigenen Gruppe, mit ``group=all`` alle.
    gid = groups_service.scope(db, _admin, group)
    page_clauses = [Page.deleted_at.is_(None)]
    if gid is not None:
        page_clauses.append(Page.user_id.in_(groups_service.user_ids_subquery(gid)))
    user_count = db.execute(
        select(func.count(User.id)).where(
            User.deleted_at.is_(None),
            User.is_system.is_(False),
            *groups_service.user_clauses(gid),
        )
    ).scalar_one()
    page_count = db.execute(
        select(func.count(Page.id)).where(*page_clauses)
    ).scalar_one()
    total_storage = db.execute(
        select(func.coalesce(func.sum(Page.storage_bytes), 0)).where(*page_clauses)
    ).scalar_one()
    # Gespeicherte Sicherungen nur, wenn sie gegen das Kontingent zählen.
    if gid is None:
        total_storage = int(total_storage) + backups_service.counted_bytes(db, None)
    else:
        member_ids = list(db.execute(groups_service.user_ids_subquery(gid)).scalars())
        total_storage = int(total_storage) + sum(
            backups_service.counted_bytes_by_user(db, member_ids).values()
        )
    return envelope(
        AdminStats(
            user_count=int(user_count),
            page_count=int(page_count),
            total_storage_bytes=int(total_storage),
        )
    )


class AdminPageOut(BaseModel):
    """Schmale Sicht für Admin-Page-Tabelle (kein vollwertiger Page-Endpoint)."""

    id: int
    # Adresse der ersten Freigabe (öffentlich vor privat); ``None`` ohne Freigabe.
    primary_share_slug: str | None = None
    share_count: int = 0
    title: str
    owner_display_name: str
    # ``None`` bei Konten ohne Zugangsdaten (ADR 0006).
    owner_email: str | None = None
    downloads: int
    storage_bytes: int
    created_at: datetime
    updated_at: datetime


@router.get("/pages", response_model=Envelope[list[AdminPageOut]])
def all_pages(
    _admin: Annotated[CurrentUser, Depends(CONTENT_OTHERS)],
    db: Annotated[Session, Depends(get_db)],
    group: Annotated[str | None, Query(max_length=20)] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    rows = db.execute(
        select(Page, User)
        .join(User, Page.user_id == User.id)
        .where(
            Page.deleted_at.is_(None),
            *groups_service.user_clauses(groups_service.scope(db, _admin, group)),
        )
        .order_by(Page.updated_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    # Adressen hängen seit dem Multi-Share-Umbau (Migration 0011) an den
    # Freigaben, nicht mehr an der Seite.
    shares = shares_service.page_share_aggregates(db, [p.id for p, _u in rows])
    out = [
        AdminPageOut(
            id=p.id,
            primary_share_slug=(shares.get(p.id) or {}).get("primary_share_slug"),
            share_count=(shares.get(p.id) or {}).get("share_count", 0),
            title=p.title,
            owner_display_name=u.display_name,
            owner_email=u.email,
            downloads=p.downloads,
            storage_bytes=p.storage_bytes,
            created_at=p.created_at,
            updated_at=p.updated_at,
        )
        for p, u in rows
    ]
    return envelope(out)


# --- settings --------------------------------------------------------------

# Grenzen der Postkorb-Einstellungen (services/transfers.py).
TRANSFER_LIMITS = {
    "transfer_ttl_days": (1, 365, "Die Abholfrist (Tage)"),
    "transfer_max_pending_per_recipient": (1, 500, "Die Zahl offener Sendungen pro Person"),
    "transfer_max_recipients": (1, 50, "Die Zahl der Empfänger:innen pro Sendung"),
}

# Obergrenze für die einstellbare SCORM-Paketgröße (services/scorm.py).
SCORM_MAX_UPLOAD_MB = 500

# Grenzen für „Eingaben speichern“ (services/responses.py).
RESPONSES_LIMITS = {
    "responses_retention_days": (1, 730, "Die Aufbewahrung (Tage)"),
    "responses_max_per_share": (1, 2000, "Die Zahl der Stände je Freigabe"),
    "responses_max_kb": (1, 512, "Die Größe eines Stands (KB)"),
}

# Grenzen der Sicherung je Konto (services/backups.py).
BACKUP_LIMITS = {
    "backup_retention_days": (
        backups_service.RETENTION_MIN, backups_service.RETENTION_MAX,
        "Die Aufbewahrung der Sicherungen (Tage)",
    ),
    "backup_max_mb": (
        backups_service.MAX_MB_MIN, backups_service.MAX_MB_MAX,
        "Die Größe einer Sicherung (MB, 0 = Kontingent)",
    ),
    "backup_max_per_day": (
        backups_service.MAX_PER_DAY_MIN, backups_service.MAX_PER_DAY_MAX,
        "Die Zahl der Sicherungen je Person in 24 Stunden",
    ),
    "autobackup_interval_days": (
        backups_service.AUTO_INTERVAL_MIN, backups_service.AUTO_INTERVAL_MAX,
        "Die Häufigkeit der automatischen Sicherung (Tage)",
    ),
}

# Video-Umwandlung (services/video_jobs.py, ADR 0013)
_VJ = video_jobs_service.LIMITS
VIDEO_CONVERT_LIMITS = {
    "video_convert_max_input_mb": (*_VJ["video_convert_max_input_mb"], "Die Größe eines Originals (MB)"),
    "video_convert_max_minutes": (*_VJ["video_convert_max_minutes"], "Die Länge eines Videos (Minuten)"),
    "video_convert_parallel": (*_VJ["video_convert_parallel"], "Die Zahl gleichzeitiger Umwandlungen"),
    "video_convert_threads": (*_VJ["video_convert_threads"], "Die Zahl der Threads je Umwandlung"),
    "video_convert_work_max_mb": (*_VJ["video_convert_work_max_mb"], "Der Platz für Originale (MB)"),
}

# Offline-Kopie von YouTube (services/youtube.py, ADR 0014)
YOUTUBE_LIMITS = {
    "youtube_max_source_minutes": (*youtube_service.LIMITS["youtube_max_source_minutes"],
                                   "Die Länge eines YouTube-Videos (Minuten)"),
    "youtube_max_download_mb": (*youtube_service.LIMITS["youtube_max_download_mb"],
                                "Die Größe eines Downloads von YouTube (MB)"),
}


def _allowed_setting_owners(db: Session, user: CurrentUser) -> set[str]:
    """Welche Eigentümer-Rechte das Konto für Einstellungen hat.

    Per Token zusätzlich begrenzt durch die Scopes ``settings:admin``
    (Instanz) bzw. ``system:admin`` (System).
    """
    effective = permissions_service.effective(db, user.user)
    owners = {k for k in ("admin.settings", "system.settings") if k in effective}
    if user.auth_method == "bearer":
        scopes = _effective_scopes(db, user)
        if "settings:admin" not in scopes:
            owners.discard("admin.settings")
        if "system:admin" not in scopes:
            owners.discard("system.settings")
    return owners


@router.get("/settings", response_model=Envelope[dict])
def get_settings_view(
    request: Request,
    _admin: Annotated[CurrentUser, Depends(SETTINGS_ANY)],
    db: Annotated[Session, Depends(get_db)],
):
    # Maske der Instanz: ohne die Abweichungen der eigenen Gruppe.
    group_settings.apply(db, None)
    keys = [
        "share_host",
        "pages_host",
        "app_name",
        "theme_color",
        "mail_configured",
        "mail_host",
        "mail_port",
        "mail_user",
        "mail_from",
        "mail_starttls",
        "mail_security",
        "user_token_invite_ttl_hours",
        "user_token_reset_ttl_hours",
        "api_token_default_ttl_days",
        "setup_complete",
        "iserv_enabled",
        "iserv_issuer",
        "iserv_client_id",
        "iserv_autocreate",
        "iserv_teacher_markers",
        "iserv_groups_scope",
        "admin_contact_name",
        "admin_contact_email",
        "default_storage_mb",
        "transfers_enabled",
        "transfer_ttl_days",
        "transfer_max_pending_per_recipient",
        "transfer_max_recipients",
        "responses_enabled",
        "responses_retention_days",
        "responses_max_per_share",
        "responses_max_kb",
        "signup_codes_enabled",
        "signup_default_quota_mb",
        "landing_enabled",
        "landing_share_id",
        "imprint_text",
        "privacy_text",
        "audit_retention_days",
        "privacy_check_extra_hosts",
    ]
    values = {k: settings_repo.get_scalar(db, k) for k in keys}
    # mail_configured leitet sich aus den tatsächlichen Werten ab. Sonst
    # bleibt der Bool nach versehentlichem Wipe auf True und verheimlicht,
    # dass Mail nicht funktioniert.
    iserv_cfg = iserv_service.load_config(db)
    mail_values = mail.load_settings(db)
    mail_really_ready = mail.is_configured(mail_values)
    backup_stats = backups_service.stats(db)
    out = (
        AppSettingsOut(
            share_host=values.get("share_host"),
            pages_host=values.get("pages_host"),
            app_name=values.get("app_name"),
            theme_color=values.get("theme_color"),
            mail_configured=mail_really_ready,
            mails_today=mail_limits.sent_today(instance=True),
            mail_host=values.get("mail_host"),
            mail_port=int(values["mail_port"]) if values.get("mail_port") else None,
            mail_user=values.get("mail_user"),
            mail_from=values.get("mail_from"),
            mail_starttls=bool(values.get("mail_starttls") if values.get("mail_starttls") is not None else True),
            mail_security=mail_values["security"],
            mail_auth=bool(mail_values["user"] and mail_values["password"]),
            user_token_invite_ttl_hours=int(values.get("user_token_invite_ttl_hours") or 168),
            user_token_reset_ttl_hours=int(values.get("user_token_reset_ttl_hours") or 168),
            api_token_default_ttl_days=int(values.get("api_token_default_ttl_days") or 365),
            setup_complete=bool(values.get("setup_complete") or False),
            iserv_enabled=bool(values.get("iserv_enabled") or False),
            iserv_issuer=values.get("iserv_issuer") or "",
            iserv_client_id=values.get("iserv_client_id") or "",
            iserv_client_secret_set=bool(iserv_cfg.client_secret),
            iserv_autocreate=bool(values.get("iserv_autocreate") or False),
            iserv_internal_hosts=settings_repo.get_scalar(db, "iserv_internal_hosts", "") or "",
            iserv_teacher_markers=values.get("iserv_teacher_markers")
            or "lehrer,teacher,kollegium",
            admin_contact_name=values.get("admin_contact_name") or "",
            admin_contact_email=values.get("admin_contact_email") or "",
            iserv_configured=iserv_cfg.configured,
            iserv_redirect_uri=iserv_service.redirect_uri(db, request),
            iserv_groups_scope=iserv_cfg.groups_scope,
            iserv_scopes=oidc.scope_string(iserv_cfg.groups_scope),
            default_storage_mb=storage.default_quota_mb(db),
            transfers_enabled=bool(values.get("transfers_enabled")),
            transfer_ttl_days=int(values.get("transfer_ttl_days") or 30),
            transfer_max_pending_per_recipient=int(
                values.get("transfer_max_pending_per_recipient") or 50
            ),
            transfer_max_recipients=int(values.get("transfer_max_recipients") or 20),
            responses_enabled=bool(values.get("responses_enabled")),
            responses_retention_days=int(values.get("responses_retention_days") or 90),
            responses_max_per_share=int(values.get("responses_max_per_share") or 300),
            responses_max_kb=int(values.get("responses_max_kb") or 64),
            signup_codes_enabled=bool(values.get("signup_codes_enabled")),
            signup_default_quota_mb=int(values.get("signup_default_quota_mb") or 25),
            landing_enabled=bool(values.get("landing_enabled")),
            landing_share_id=values.get("landing_share_id") or None,
            imprint_text=values.get("imprint_text") or "",
            privacy_text=values.get("privacy_text") or "",
            audit_retention_days=audit.retention_days(db),
            cleanup_soft_delete_days=user_purge.trash_days(db),
            api_tokens_enabled=api_tokens_service.is_enabled(db),
            mcp_enabled=mcp_tools.setting_on(db),
            mcp_skills_enabled=mcp_tools.skills_on(db),
            partner_apps_enabled=bool(settings_repo.get_scalar(db, "partner_apps_enabled")),
            scorm_enabled=scorm_service.is_enabled(db),
            scorm_max_upload_mb=scorm_service.max_upload_bytes(db) // (1024 * 1024),
            video_enabled=video_service.is_enabled(db),
            video_max_upload_mb=video_service.max_upload_bytes(db) // (1024 * 1024),
            video_convert_enabled=bool(settings_repo.get_scalar(db, "video_convert_enabled", False)),
            video_convert_max_input_mb=video_jobs_service.max_input_bytes(db) // (1024 * 1024),
            video_convert_max_minutes=video_jobs_service.max_seconds(db) // 60,
            video_convert_parallel=video_jobs_service.parallel(db),
            video_convert_threads=video_jobs_service.threads(db),
            video_convert_work_max_mb=video_jobs_service.work_max_bytes(db) // (1024 * 1024),
            youtube_enabled=youtube_service.is_enabled(db),
            youtube_offline_enabled=bool(settings_repo.get_scalar(db, "youtube_offline_enabled", False)),
            youtube_max_source_minutes=youtube_service.max_source_seconds(db) // 60,
            youtube_max_download_mb=youtube_service.max_download_bytes(db) // (1024 * 1024),
            links_enabled=links_service.is_enabled(db),
            links_max_per_account=links_service.max_per_account(db),
            knowledge_enabled=knowledge_service.setting_on(db),
            knowledge_max_entries=knowledge_service.max_entries(db),
            knowledge_max_kb=knowledge_service.max_body_bytes(db) // 1024,
            knowledge_max_versions=knowledge_service.max_versions(db),
            privacy_check_enabled=privacy_check.is_enabled(db),
            help_video_public=bool(settings_repo.get_scalar(db, "help_video_public", False)),
            help_public=bool(settings_repo.get_scalar(db, "help_public", False)),
            help_public_active=help_svc.public_active(db),
            feedback_enabled=bool(settings_repo.get_scalar(db, "feedback_enabled", False)),
            feedback_recipient=settings_repo.get_scalar(db, "feedback_recipient", "") or "",
            source_url=str(settings_repo.get_scalar(db, "source_url", "") or ""),
            privacy_check_extra_hosts=values.get("privacy_check_extra_hosts") or "",
            expiry_reminders_enabled=reminders.is_enabled(db),
            expiry_reminder_days=reminders.lead_days(db),
            account_expiry_notice_days=account_expiry.notice_days(db),
            account_expiry_purge_days=account_expiry.purge_days(db),
            account_expiry_note=account_expiry.note(db),
            backups_enabled=backups_service.is_enabled(db),
            backup_retention_days=backups_service.retention_days(db),
            backup_max_mb=backups_service.max_mb(db),
            backup_max_per_day=backups_service.max_per_day(db),
            backup_reminders_enabled=backups_service.ready_mail_enabled(db),
            autobackup_enabled=backups_service.autobackup_enabled(db),
            autobackup_interval_days=backups_service.autobackup_interval_days(db),
            backup_mail_download_link=backups_service.mail_download_link_enabled(db),
            backup_responses_allowed=backups_service.responses_allowed_setting(db),
            backups_count_toward_quota=backups_service.counts_toward_quota(db),
            backup_used_bytes=backup_stats["used_bytes"],
            backup_open_jobs=backup_stats["open_jobs"],
            admin_2fa_policy=mfa.policy(db),
            admin_2fa_window_minutes=mfa.window_minutes(db),
            admin_2fa_self_ready=mfa.is_self_verified(
                db, _admin.user, _admin.session_token
            ),
            updates_ui_enabled=updates_service.is_enabled(db),
            superadmin_2fa_policy=mfa.policy(db, "superadmin"),
            admin_api_enabled=bool(settings_repo.get_scalar(db, "admin_api_enabled")),
            admin_token_max_days=permissions_service.admin_token_max_days(db),
            **throttle.values(db),
            **usage_limits.values(db),
        )
    ).model_dump()
    # Nur Felder, die das Konto ändern darf; Instanz-Schalter
    # lesend für alle Verwaltenden.
    owners = _allowed_setting_owners(db, _admin)
    data = {
        k: v
        for k, v in out.items()
        if k in ("features", "editable")
        or permissions_service.setting_owner(k) is None
        or permissions_service.setting_owner(k) in owners
    }
    data["features"] = {
        k: bool(settings_repo.get_scalar(db, k)) for k in permissions_service.FEATURE_SWITCHES
    }
    data["editable"] = sorted(
        k for k, owner in permissions_service.SETTING_OWNER.items() if owner in owners
    )
    return envelope(data)


@router.get("/storage-default-preview", response_model=Envelope[StorageDefaultPreview])
def storage_default_preview(
    _admin: Annotated[CurrentUser, Depends(INSTANCE_SETTINGS)],
    db: Annotated[Session, Depends(get_db)],
    mb: Annotated[int | None, Query(ge=0, le=10240)] = None,
):
    """Wie viele Konten folgen der Vorgabe, und wie viele lägen bei ``mb``
    über ihrem Kontingent? Ohne ``mb`` gilt die aktuelle Vorgabe."""
    target_mb = storage.default_quota_mb(db) if mb is None else mb
    active = [User.is_system.is_(False), User.deleted_at.is_(None)]
    following_ids = list(
        db.execute(select(User.id).where(*active, User.storage_mb.is_(None))).scalars()
    )
    custom_count = db.execute(
        select(func.count()).select_from(User).where(*active, User.storage_mb.is_not(None))
    ).scalar_one()
    used = storage.storage_used_by_users(db, following_ids)
    limit_bytes = target_mb * 1024 * 1024
    return envelope(
        StorageDefaultPreview(
            default_storage_mb=target_mb,
            following_count=len(following_ids),
            over_count=sum(1 for b in used.values() if b > limit_bytes),
            custom_count=int(custom_count),
        )
    )


@router.post("/settings/icon", response_model=Envelope[dict])
async def upload_icon(
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(INSTANCE_SETTINGS)],
    db: Annotated[Session, Depends(get_db)],
    file: UploadFile = File(...),
):
    """Lade ein eigenes Quell-PNG hoch; daraus werden die 4 PWA-Größen
    generiert und überleben Container-Rebuilds (im uploads-Volume)."""
    content = await file.read()
    if not content:
        raise ValidationError("Leere Datei.", field="file")
    written = branding.save_custom_icons(content)
    audit.write(
        db,
        action="branding.icon_uploaded",
        actor_user_id=admin_user.id,
        target_type="app",
        payload={"files": list(written.keys())},
        request=request,
    )
    db.commit()
    return envelope({"sizes": list(written.keys()), "has_custom": True})


@router.delete("/settings/icon", status_code=204)
def delete_custom_icon(
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(INSTANCE_SETTINGS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Entfernt Custom-Icons; danach greifen die Build-Defaults wieder."""
    count = branding.clear_custom_icons()
    audit.write(
        db,
        action="branding.icon_removed",
        actor_user_id=admin_user.id,
        target_type="app",
        payload={"removed_count": count},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/settings/mail-test", response_model=Envelope[MailTestResult])
async def mail_test(
    payload: dict,
    _admin: Annotated[CurrentUser, Depends(SYSTEM_SETTINGS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sende eine Test-Mail mit den AKTUELL GESPEICHERTEN SMTP-Werten.

    Erfordert, dass die Settings vorher per PUT gespeichert wurden — wir
    verwenden bewusst den DB-Stand und nicht die im Browser eingetippten
    aber noch nicht gespeicherten Werte (sonst könnte ein Test-Erfolg
    irreführen).
    """
    test_to = (payload.get("test_to") or "").strip()
    if not test_to or "@" not in test_to:
        raise ValidationError(
            "Bitte eine gültige Empfängeradresse eingeben.", field="test_to"
        )
    try:
        await mail.send_test(db, recipient=test_to)
        return envelope(MailTestResult(sent=True))
    except mail.MailNotConfigured:
        return envelope(
            MailTestResult(
                sent=False,
                error="SMTP-Daten unvollständig. Bitte erst alle Felder ausfüllen und speichern.",
            )
        )
    except mail.MailSendFailed as exc:
        return envelope(MailTestResult(sent=False, error=str(exc)))
    except Exception as exc:  # pragma: no cover — Fallback
        return envelope(MailTestResult(sent=False, error=f"Unerwarteter Fehler: {exc}"))


@router.post("/settings/iserv-test", response_model=Envelope[IservTestResult])
def iserv_test(
    _admin: Annotated[CurrentUser, Depends(SYSTEM_SETTINGS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Erreichbarkeit von IServ prüfen — ohne Anmeldeversuch.

    Geholt wird nur die Discovery. Ein echter Token-Austausch bräuchte einen
    Browser-Login, und den kann eine Prüfschaltfläche nicht leisten. Geprüft
    werden damit: Adresse erreichbar, Antwort ist eine gültige Discovery,
    JWKS-Endpunkt vorhanden, kritischer Scope angeboten.
    """
    cfg = iserv_service.load_config(db)
    oidc.reset_cache()
    ok, message, details = oidc.test_connection(cfg.issuer, cfg.missing)
    return envelope(
        IservTestResult(
            ok=ok,
            message=message,
            authorization_endpoint=details.get("authorization_endpoint"),
            userinfo_endpoint=details.get("userinfo_endpoint"),
            jwks_ok=bool(details.get("jwks_ok")),
            scope_warning=details.get("scope_warning"),
        )
    )


PRIVACY_EXTRA_HOSTS_MAX = 50


def _normalize_extra_hosts(raw: str) -> str:
    """Zusatz-Hosts für den Datenschutz-Check prüfen; 422 beim ersten ungültigen."""
    field = "privacy_check_extra_hosts"
    entries = privacy_check.parse_extra_hosts(raw)
    if len(entries) > PRIVACY_EXTRA_HOSTS_MAX:
        raise ValidationError(
            f"Höchstens {PRIVACY_EXTRA_HOSTS_MAX} Zusatz-Hosts.", field=field
        )
    out = []
    for entry in entries:
        try:
            out.append(hosts.normalize_host(entry, field))
        except ValidationError as exc:
            raise ValidationError(
                f"„{entry[:80]}“ ist kein gültiger Host. Bitte je Zeile nur einen "
                "Hostnamen eintragen, ohne https://, Pfad oder Port "
                "(z. B. schule.example.org).",
                field=field,
            ) from exc
    return "\n".join(out)


@router.put("/settings", status_code=204)
def update_settings(
    payload: AppSettingsUpdate,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(SETTINGS_ANY)],
    db: Annotated[Session, Depends(get_db)],
):
    """Partial-Update der App-Settings. Sensible Werte werden verschlüsselt.

    Jedes Feld gehört der Instanz (``admin.settings``) oder dem System
    (``system.settings``, nur Superadmin). Ein Feld
    ohne Recht → 403 ``SETTING_FORBIDDEN``, nichts wird gespeichert.
    """
    # Maske der Instanz: ohne die Abweichungen der eigenen Gruppe.
    group_settings.apply(db, None)
    data = payload.model_dump(exclude_unset=True)
    owners = _allowed_setting_owners(db, admin_user)
    forbidden = sorted(
        k for k in data if permissions_service.setting_owner(k) not in owners
    )
    if forbidden:
        raise AppError(
            403,
            "SETTING_FORBIDDEN",
            "Diese Einstellung darf nur ein Superadmin ändern.",
            field=forbidden[0],
        )
    # Hosts: Ein leeres Feld heißt "unverändert" — etwa wenn das Formular
    # nicht geladen hat und mit seinen leeren Vorgaben gespeichert wird.
    # Ein leerer share_host in der DB macht jeden Host zum fremden Host,
    # und HostDispatchMiddleware sperrt dann /static/* (421).
    confirm_host_mismatch = bool(data.pop("confirm_host_mismatch", None))
    # Zwei-Faktor-Anmeldung: ``required`` nur, wenn der handelnde Admin sich
    # damit nicht selbst aussperrt.
    mfa_changed = {
        k: data[k]
        for k in ("admin_2fa_policy", "superadmin_2fa_policy", "admin_2fa_window_minutes")
        if data.get(k) is not None
    }
    for role, key in (("admin", "admin_2fa_policy"), ("superadmin", "superadmin_2fa_policy")):
        if (
            data.get(key) == "required"
            and mfa.policy(db, role) != "required"
            and admin_user.user.role == role
        ):
            mfa.ensure_self_ready(db, admin_user.user, admin_user.session_token)
    for host_field in ("share_host", "pages_host"):
        if host_field not in data:
            continue
        value = data[host_field]
        if value is None or not str(value).strip():
            data.pop(host_field)
        else:
            data[host_field] = hosts.normalize_host(str(value), host_field)
    if "share_host" in data:
        current_share = str(settings_repo.get_scalar(db, "share_host", "") or "").lower()
        if data["share_host"] != current_share:
            hosts.ensure_matches_request(
                request, data["share_host"], confirmed=confirm_host_mismatch
            )
    # Datenschutz-Check: Zusatz-Hosts einzeln wie share_host prüfen und
    # normalisiert speichern (ein Host pro Zeile).
    if data.get("privacy_check_extra_hosts") is not None:
        data["privacy_check_extra_hosts"] = _normalize_extra_hosts(
            data["privacy_check_extra_hosts"]
        )
    # Mail: ``mail_auth`` ist kein Setting, sondern der Schalter "mit/ohne
    # Anmeldung". ``mail_starttls`` (alt) und ``mail_security`` (neu) werden
    # gemeinsam gepflegt, damit beide Lesarten dasselbe ergeben.
    mail_auth = data.pop("mail_auth", None)
    if data.get("mail_security") is None and data.get("mail_starttls") is not None:
        data["mail_security"] = "starttls" if data["mail_starttls"] else "ssl"
    if data.get("mail_security") is not None:
        data["mail_starttls"] = data["mail_security"] == "starttls"
    if mail_auth is False:
        data.pop("mail_user", None)
        data.pop("mail_password", None)
    help_public_before = bool(settings_repo.get_scalar(db, "help_public", False))
    for field, value in data.items():
        if value is None:
            continue
        # Defensive: leere Strings auf SMTP-Feldern überschreiben sonst echte
        # Werte. Wenn der User nichts geändert hat, soll der DB-Wert bleiben.
        if (
            field
            in {
                "mail_host",
                "mail_user",
                "mail_from",
                "mail_password",
                # Gleiche Logik für IServ: Ein leer gelassenes Feld heißt
                # "unverändert", nicht "löschen". Sonst räumt ein Speichern
                # der Schalter die Zugangsdaten ab, ohne dass es jemand merkt.
                "iserv_issuer",
                "iserv_client_id",
                "iserv_client_secret",
                "iserv_teacher_markers",
                # Ein leerer App-Name ließe Titel und Navigation leer.
                "app_name",
            }
            and isinstance(value, str)
            and value.strip() == ""
        ):
            continue
        # TTL-Validation
        if field == "user_token_invite_ttl_hours":
            if not (1 <= int(value) <= 24 * 30):
                raise ValidationError("Invite-TTL muss zwischen 1 und 720 Stunden liegen.", field=field)
        if field == "user_token_reset_ttl_hours":
            if not (1 <= int(value) <= 24 * 30):
                raise ValidationError("Reset-TTL muss zwischen 1 und 720 Stunden liegen.", field=field)
        if field == "api_token_default_ttl_days":
            if not (1 <= int(value) <= 3650):
                raise ValidationError(
                    "API-Token-Default-TTL muss zwischen 1 und 3650 Tagen liegen.",
                    field=field,
                )
        if field == "iserv_issuer":
            adresse = str(value).strip().rstrip("/")
            if not (
                adresse.startswith("https://")
                or adresse.startswith("http://localhost")
            ):
                raise ValidationError(
                    "Die IServ-Adresse muss mit https:// beginnen, "
                    "z. B. https://schule.example.org.",
                    field=field,
                )
            value = adresse
            if value != (settings_repo.get_scalar(db, "iserv_issuer", "") or ""):
                # Die Kennungen der Konten gehören zum alten IServ.
                iserv_service.unlink_instance_accounts(db)
        if field == "iserv_internal_hosts":
            try:
                value = safe_fetch.clean_hosts(value)
            except ValueError as exc:
                raise ValidationError(str(exc), field=field) from exc
            safe_fetch.reset()
        if field == "default_storage_mb":
            if not (0 <= int(value) <= 10240):
                raise ValidationError(
                    "Das Speicherkontingent muss zwischen 0 und 10240 MB liegen.",
                    field=field,
                )
        if field in throttle.SETTING_KEYS:
            value = throttle.check_setting(field, value)
        if field in usage_limits.SETTING_KEYS:
            value = usage_limits.check_setting(field, value)
        if field in TRANSFER_LIMITS:
            low, high, label = TRANSFER_LIMITS[field]
            if not (low <= int(value) <= high):
                raise ValidationError(f"{label} muss zwischen {low} und {high} liegen.", field=field)
        if field == "scorm_max_upload_mb":
            if not (1 <= int(value) <= SCORM_MAX_UPLOAD_MB):
                raise ValidationError(
                    f"Die Größe eines SCORM-Pakets muss zwischen 1 und {SCORM_MAX_UPLOAD_MB} MB liegen.",
                    field=field,
                )
        if field == "video_max_upload_mb":
            if not (1 <= int(value) <= video_service.MAX_UPLOAD_MB_LIMIT):
                raise ValidationError(
                    "Die Größe eines Videos muss zwischen 1 und "
                    f"{video_service.MAX_UPLOAD_MB_LIMIT} MB liegen.",
                    field=field,
                )
        if field == "links_max_per_account":
            low, high = links_service.MAX_PER_ACCOUNT_MIN, links_service.MAX_PER_ACCOUNT_MAX
            if not (low <= int(value) <= high):
                raise ValidationError(
                    f"Die Zahl der Links je Konto muss zwischen {low} und {high} liegen.",
                    field=field,
                )
        if field in knowledge_service.LIMITS:
            value = knowledge_service.check_setting(field, value)
        if field in BACKUP_LIMITS:
            low, high, label = BACKUP_LIMITS[field]
            if not (low <= int(value) <= high):
                raise ValidationError(f"{label} muss zwischen {low} und {high} liegen.", field=field)
        if field in VIDEO_CONVERT_LIMITS or field in YOUTUBE_LIMITS:
            low, high, label = (VIDEO_CONVERT_LIMITS | YOUTUBE_LIMITS)[field]
            if not (low <= int(value) <= high):
                raise ValidationError(f"{label} muss zwischen {low} und {high} liegen.", field=field)
        if field in RESPONSES_LIMITS:
            low, high, label = RESPONSES_LIMITS[field]
            if not (low <= int(value) <= high):
                raise ValidationError(f"{label} muss zwischen {low} und {high} liegen.", field=field)
        if field == "audit_retention_days":
            if not (0 <= int(value) <= audit.RETENTION_MAX_DAYS):
                raise ValidationError(
                    "Die Löschfrist muss zwischen 0 (nie löschen) und "
                    f"{audit.RETENTION_MAX_DAYS} Tagen liegen.",
                    field=field,
                )
        if field == "cleanup_soft_delete_days":
            low, high = user_purge.TRASH_DAYS_MIN, user_purge.TRASH_DAYS_MAX
            if not (low <= int(value) <= high):
                raise ValidationError(
                    f"Die Papierkorb-Frist muss zwischen {low} und {high} Tagen liegen.",
                    field=field,
                )
        if field == "admin_2fa_window_minutes":
            if not (mfa.WINDOW_MIN <= int(value) <= mfa.WINDOW_MAX):
                raise ValidationError(
                    f"Die Gültigkeit der Bestätigung muss zwischen {mfa.WINDOW_MIN} "
                    f"und {mfa.WINDOW_MAX} Minuten liegen.",
                    field=field,
                )
        if field == "expiry_reminder_days":
            low, high = reminders.LEAD_DAYS_MIN, reminders.LEAD_DAYS_MAX
            if not (low <= int(value) <= high):
                raise ValidationError(
                    f"Der Vorlauf muss zwischen {low} und {high} Tagen liegen.",
                    field=field,
                )
        if field == "account_expiry_notice_days":
            low, high = account_expiry.NOTICE_DAYS_MIN, account_expiry.NOTICE_DAYS_MAX
            if not (low <= int(value) <= high):
                raise ValidationError(
                    f"Der Vorlauf muss zwischen {low} und {high} Tagen liegen.",
                    field=field,
                )
        if field == "account_expiry_purge_days":
            low, high = account_expiry.PURGE_DAYS_MIN, account_expiry.PURGE_DAYS_MAX
            if not (low <= int(value) <= high):
                raise ValidationError(
                    f"Die Löschfrist muss zwischen {low} und {high} Tagen liegen.",
                    field=field,
                )
        if field == "account_expiry_note":
            value = "\n".join(str(value).splitlines()).strip()
            if len(value) > account_expiry.NOTE_MAX_CHARS:
                raise ValidationError(
                    f"Der Zusatztext ist zu lang (höchstens {account_expiry.NOTE_MAX_CHARS} Zeichen).",
                    field=field,
                )
        if field == "signup_default_quota_mb":
            if not (1 <= int(value) <= 10000):
                raise ValidationError(
                    "Das Kontingent muss zwischen 1 und 10000 MB liegen.", field=field
                )
        if field == "landing_share_id":
            if int(value) == 0:
                value = None
            elif landing.load_share(db, int(value)) is None:
                raise ValidationError(
                    "Als Infoseite eignet sich nur eine öffentliche Freigabe "
                    "ohne Passwort, die nicht abgelaufen ist.",
                    field=field,
                )
        if field in {"imprint_text", "privacy_text"}:
            value = str(value).strip()
            if len(value) > 20000:
                raise ValidationError("Der Text ist zu lang (höchstens 20 000 Zeichen).", field=field)
        if field == "iserv_groups_scope":
            value = iserv_service.validate_groups_scope(value)
        if field == "iserv_teacher_markers":
            try:
                value = iserv_service.normalize_markers(str(value))
            except ValueError as exc:
                raise ValidationError(str(exc), field=field) from exc
        if field == "admin_contact_name":
            value = " ".join(str(value).split())
            if len(value) > iserv_service.CONTACT_NAME_MAX:
                raise ValidationError(
                    f"Der Name darf höchstens {iserv_service.CONTACT_NAME_MAX} "
                    "Zeichen haben.",
                    field=field,
                )
        if field == "feedback_recipient":
            value = str(value).strip()
            try:
                if not value or len(value) > 254:
                    raise EmailNotValidError("leer oder zu lang")
                validate_email(value, check_deliverability=False)
            except EmailNotValidError as exc:
                raise ValidationError(
                    "Bitte eine gültige E-Mail-Adresse für das Feedback angeben.",
                    field=field,
                ) from exc
        if field == "source_url":
            try:
                value = settings_repo.normalize_source_url(value)
            except ValueError as exc:
                raise ValidationError(str(exc), field=field) from exc
        if field == "admin_contact_email":
            value = str(value).strip()
            if value:
                # Dieselbe Bibliothek wie hinter ``EmailStr`` — ein leeres
                # Feld muss aber erlaubt bleiben, deshalb nicht im Schema.
                try:
                    if len(value) > iserv_service.CONTACT_EMAIL_MAX:
                        raise EmailNotValidError("zu lang")
                    validate_email(value, check_deliverability=False)
                except EmailNotValidError as exc:
                    raise ValidationError(
                        "Bitte eine gültige E-Mail-Adresse angeben oder das "
                        "Feld leer lassen.",
                        field=field,
                    ) from exc
        if field in {"iserv_client_id", "iserv_client_secret"}:
            # Beim Kopieren aus IServ kommt gern ein Leerzeichen mit; das
            # Ergebnis wäre ein "invalid_client" ohne erkennbare Ursache.
            value = str(value).strip()
        settings_repo.set_value(db, field, value, actor_user_id=admin_user.id)

    if mail_auth is False:
        settings_repo.delete(db, "mail_user")
        settings_repo.delete(db, "mail_password")

    # Hilfe ohne Anmeldung: einschalten nur, wenn Impressum und Datenschutz
    # nach diesem Speichern gefüllt sind. Später geleerte Texte fängt
    # ``help_svc.public_active`` ab.
    if data.get("help_public") is not None:
        db.flush()
        missing = help_svc.missing_legal_texts(db)
        if data["help_public"] and missing:
            db.rollback()
            raise AppError(
                409,
                "HELP_PUBLIC_NEEDS_LEGAL",
                "Die Hilfe kann erst öffentlich gezeigt werden, wenn Impressum und "
                "Datenschutz gefüllt sind. Es fehlt: " + " und ".join(missing) + ".",
                field="help_public",
            )
        if bool(data["help_public"]) != help_public_before:
            audit.write(
                db,
                action="settings.help_public.updated",
                actor_user_id=admin_user.id,
                target_type="app",
                payload={"help_public": bool(data["help_public"])},
                request=request,
            )

    if any(k in throttle.SETTING_KEYS for k in data):
        db.flush()
        throttle.invalidate()
        audit.write(
            db,
            action="settings.limits.updated",
            actor_user_id=admin_user.id,
            target_type="app",
            payload={k: data[k] for k in data if k in throttle.SETTING_KEYS},
            request=request,
        )

    # mail_configured folgt den tatsächlichen Werten. Benutzer und Passwort
    # gibt es nur gemeinsam — oder gar nicht (Relay ohne Anmeldung).
    if mail_auth is not None or any(k.startswith("mail_") for k in data):
        mail_values = mail.load_settings(db)
        if not mail.credentials_complete(mail_values["user"], mail_values["password"]):
            db.rollback()
            missing = "mail_password" if mail_values["user"] else "mail_user"
            raise ValidationError(
                "Benutzer und Passwort bitte entweder beide angeben oder "
                "„ohne Anmeldung“ wählen.",
                field=missing,
            )
        settings_repo.set_value(
            db,
            "mail_configured",
            mail.is_configured(mail_values),
            actor_user_id=admin_user.id,
        )

    if mfa_changed:
        audit.write(
            db,
            action="settings.2fa.updated",
            actor_user_id=admin_user.id,
            target_type="app",
            payload=mfa_changed,
            request=request,
        )

    iserv_fields = [k for k in data if k.startswith("iserv_")]
    if iserv_fields:
        # Der Anmelde-Knopf darf nicht erscheinen, solange Zugangsdaten
        # fehlen — sonst endet jeder Klick in einer Fehlerseite.
        cfg = iserv_service.load_config(db)
        if cfg.enabled and not cfg.configured:
            db.rollback()
            raise ValidationError(
                "Die IServ-Anmeldung lässt sich erst einschalten, wenn die "
                "Zugangsdaten vollständig sind. Es fehlt noch: "
                + ", ".join(cfg.missing)
                + ".",
                field="iserv_enabled",
            )
        # Adresse geändert? Dann sind die zwischengespeicherten Endpunkte
        # von gestern.
        oidc.reset_cache()
        audit.write(
            db,
            action="settings.iserv.updated",
            actor_user_id=admin_user.id,
            payload={"fields": iserv_fields},
            request=None,
        )

    db.commit()
    return Response(status_code=204)


# --- legal / Nutzungsbedingungen -------------------------------------------

@router.get("/legal/terms", response_model=Envelope[TermsAdminOut])
def get_terms_admin(
    _admin: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Aktuelle Nutzungsbedingungen für die Admin-Edit-Seite."""
    state = legal.get_current_terms(db)
    db.commit()  # falls Lazy-Seed gelaufen ist
    return envelope(
        TermsAdminOut(
            text=state.text,
            version=state.version,
            interval_days=state.interval_days,
            last_updated_at=state.last_updated_at,
        )
    )


@router.put("/legal/terms", status_code=204)
def update_terms_admin(
    payload: TermsAdminUpdate,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Setze Text und/oder Intervall. Mit Gruppen nur Superadmins (ADR 0010).

    Bei ``trivial=True`` bleibt die Version unverändert — der Audit-Eintrag
    bekommt ``terms.updated_trivial``. Sonst wird die Version aus dem neuen
    Text berechnet; gleicht der neuen Hash dem alten (z. B. weil nur das
    Intervall geändert wurde), ist es ebenfalls eine Trivial-Aktion.
    """
    groups_service.ensure_instance_wide(db, admin_user.user)
    state = legal.get_current_terms(db)
    new_text = payload.text
    new_interval = payload.interval_days
    new_version = legal.compute_version(new_text)
    text_changed = new_text != state.text
    interval_changed = new_interval != state.interval_days

    if not text_changed and not interval_changed:
        # Idempotent — nichts zu tun, aber kein Fehler.
        db.commit()
        return Response(status_code=204)

    now = datetime.now(timezone.utc)
    settings_repo.set_value(
        db, "terms_interval_days", new_interval, actor_user_id=admin_user.id
    )
    if text_changed:
        settings_repo.set_value(
            db, "terms_text", new_text, actor_user_id=admin_user.id
        )
        settings_repo.set_value(
            db, "terms_last_updated_at", now.isoformat(), actor_user_id=admin_user.id
        )

    if payload.trivial and text_changed:
        # Version bleibt, kein Re-Trigger für User.
        audit.write(
            db,
            action="terms.updated_trivial",
            actor_user_id=admin_user.id,
            payload={
                "version": state.version,
                "old_text_length": len(state.text),
                "new_text_length": len(new_text),
                "interval_changed": interval_changed,
            },
            request=request,
        )
    elif text_changed and new_version != state.version:
        settings_repo.set_value(
            db, "terms_version", new_version, actor_user_id=admin_user.id
        )
        audit.write(
            db,
            action="terms.updated",
            actor_user_id=admin_user.id,
            payload={
                "old_version": state.version,
                "new_version": new_version,
                "interval_days": new_interval,
            },
            request=request,
        )
    else:
        # Nur Intervall geändert (oder Text wurde geändert, Hash blieb).
        audit.write(
            db,
            action="terms.updated_trivial",
            actor_user_id=admin_user.id,
            payload={
                "version": state.version,
                "old_text_length": len(state.text),
                "new_text_length": len(new_text),
                "interval_changed": interval_changed,
            },
            request=request,
        )

    db.commit()
    return Response(status_code=204)


# --- maintenance / Banner + Mail-Broadcast ---------------------------------

def _banner_active(start_at, end_at, now) -> bool:
    """Banner ist aktiv, wenn ``start_at <= now <= end_at``."""
    if start_at is None or end_at is None:
        return False
    return start_at <= now <= end_at


def _load_banner(db: Session) -> tuple[str, datetime | None, datetime | None]:
    """Lade Banner-Settings; gibt (text, start_at, end_at) zurück."""
    rows = settings_repo.get_many(
        db,
        [
            "maintenance_banner_text",
            "maintenance_banner_start",
            "maintenance_banner_end",
        ],
    )

    def _scalar(v):
        return v.get("v") if isinstance(v, dict) and "v" in v else v

    text = _scalar(rows.get("maintenance_banner_text")) or ""
    start_raw = _scalar(rows.get("maintenance_banner_start"))
    end_raw = _scalar(rows.get("maintenance_banner_end"))

    def _parse(raw):
        if not raw or not isinstance(raw, str):
            return None
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt

    return text, _parse(start_raw), _parse(end_raw)


@router.get("/maintenance/banner", response_model=Envelope[MaintenanceBannerOut])
def get_banner(
    _admin: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    text, start_at, end_at = _load_banner(db)
    now = datetime.now(timezone.utc)
    active = bool(text.strip()) and _banner_active(start_at, end_at, now)
    return envelope(
        MaintenanceBannerOut(
            text=text,
            start_at=start_at,
            end_at=end_at,
            active_now=active,
        )
    )


@router.put("/maintenance/banner", status_code=204)
def update_banner(
    payload: MaintenanceBannerIn,
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Setze oder lösche den Wartungs-Banner. Mit Gruppen nur Superadmins."""
    groups_service.ensure_instance_wide(db, admin_user.user)
    is_clear = not payload.text.strip()
    settings_repo.set_value(
        db, "maintenance_banner_text", payload.text.strip(),
        actor_user_id=admin_user.id,
    )
    settings_repo.set_value(
        db,
        "maintenance_banner_start",
        payload.start_at.isoformat() if payload.start_at else "",
        actor_user_id=admin_user.id,
    )
    settings_repo.set_value(
        db,
        "maintenance_banner_end",
        payload.end_at.isoformat() if payload.end_at else "",
        actor_user_id=admin_user.id,
    )
    audit.write(
        db,
        action="maintenance.banner_cleared" if is_clear else "maintenance.banner_updated",
        actor_user_id=admin_user.id,
        payload={
            "start_at": payload.start_at.isoformat() if payload.start_at else None,
            "end_at": payload.end_at.isoformat() if payload.end_at else None,
            "text_length": len(payload.text.strip()),
        },
        request=request,
    )
    db.commit()
    return Response(status_code=204)


def _broadcast_recipients(
    db: Session, actor: CurrentUser, group: str | None = None
) -> list[str]:
    """Empfänger-Email-Liste für Wartungs- und Update-Info-Broadcasts.

    Nur aktivierte, aktive, nicht-gelöschte Nicht-System-User. "Aktiviert"
    heißt: Passwort gesetzt **oder** mit IServ verknüpft — per IServ
    angelegte Konten haben kein Passwort, sind aber nicht "pending".

    Gruppen (ADR 0010): nur die eigene Gruppe; mit ``system.groups`` wählt
    ``group`` eine andere oder ``all``.
    """
    return list(_broadcast_recipient_groups(db, actor, group))


def _broadcast_recipient_groups(
    db: Session, actor: CurrentUser, group: str | None = None
) -> dict[str, int | None]:
    """Wie ``_broadcast_recipients``, mit der Gruppe je Adresse (Tageszähler)."""
    rows = db.execute(
        select(User.email, User.group_id).where(
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            or_(User.password_hash.is_not(None), User.iserv_uuid.is_not(None)),
            User.is_system.is_(False),
            *groups_service.user_clauses(groups_service.scope(db, actor, group)),
        )
    ).all()
    on = groups_service.enabled(db)
    return {email: (gid if on else None) for email, gid in rows if email}


def _broadcast_remaining(db: Session, actor: CurrentUser) -> int | None:
    """Wie viele Empfänger eine Rundmail dieses Kontos heute noch haben darf.

    Admins einer Gruppe: Grenze der eigenen Gruppe und der Instanz.
    Superadmins: nur die der Instanz (C4).
    ``None`` = keine Grenze. Im Beobachtungsmodus bremst nichts.
    """
    if throttle.budgets_observed(db):
        return None
    return mail_limits.remaining(
        db, actor.user.group_id, skip_group=actor.is_superadmin
    )


def _ensure_broadcast_fits(db: Session, actor: CurrentUser, count: int) -> None:
    """Eine Rundmail über dem Rest wird ganz abgelehnt, nicht halb verschickt."""
    which = mail_limits.exceeded(
        db, actor.user.group_id, count, skip_group=actor.is_superadmin
    )
    if which is None:
        return
    observe = throttle.budgets_observed(db)
    if which == "group":
        throttle.record_hit(
            mail_limits.GROUP_KEY, "group", not observe, ("group", str(actor.user.group_id))
        )
    else:
        throttle.record_hit(mail_limits.INSTANCE_KEY, "total", not observe, ("instance", "mail"))
    if observe:
        return
    rest = mail_limits.remaining(db, actor.user.group_id, skip_group=actor.is_superadmin) or 0
    raise AppError(
        429,
        "MAIL_LIMIT",
        f"Die Tagesgrenze für Mails ist erreicht: Heute gehen noch {rest} Mails, "
        f"diese Rundmail hätte {count} Empfänger. Sie wurde nicht verschickt. "
        "Bitte versuche es morgen noch einmal oder wende dich an einen Superadmin.",
    )


def _format_local(dt: datetime) -> str:
    """Mail-freundliches Datumsformat in deutscher Zeit (services/localtime.py)."""
    from ..services.localtime import to_local

    return to_local(dt).strftime("%d.%m.%Y %H:%M Uhr")


@router.post(
    "/maintenance/broadcast/preview",
    response_model=Envelope[MaintenanceBroadcastPreview],
)
def broadcast_preview(
    payload: MaintenanceBroadcastIn,
    _admin: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Rendere die Wartungs-Mail ohne sie zu verschicken."""
    html, text = mail.render_maintenance(
        db,
        subject=payload.subject,
        window_start_local=_format_local(payload.window_start),
        window_end_local=_format_local(payload.window_end),
        note=payload.note,
    )
    emails = _broadcast_recipients(db, _admin, payload.group)
    return envelope(
        MaintenanceBroadcastPreview(
            subject=payload.subject,
            html=html,
            text=text,
            recipient_count=len(emails),
            remaining_today=_broadcast_remaining(db, _admin),
        )
    )


@router.post(
    "/maintenance/broadcast/test",
    response_model=Envelope[MailTestResult],
)
async def broadcast_test(
    payload: MaintenanceBroadcastIn,
    admin_user: Annotated[CurrentUser, Depends(NOTICES)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Sende die Wartungs-Mail nur an den ausführenden Admin."""
    html, _ = mail.render_maintenance(
        db,
        subject=payload.subject,
        window_start_local=_format_local(payload.window_start),
        window_end_local=_format_local(payload.window_end),
        note=payload.note,
    )
    try:
        await mail.send(
            db,
            subject=f"[TEST] {payload.subject}",
            recipients=[admin_user.user.email],
            body_html=html,
            kind="system",
        )
        audit.write(
            db,
            action="maintenance.broadcast_test",
            actor_user_id=admin_user.id,
            payload={"to": admin_user.user.email, "subject": payload.subject},
            request=request,
        )
        db.commit()
        return envelope(MailTestResult(sent=True))
    except mail.MailNotConfigured:
        return envelope(
            MailTestResult(
                sent=False,
                error="SMTP ist nicht konfiguriert. Bitte zuerst unter Einstellungen einrichten.",
            )
        )
    except mail.MailSendFailed as exc:
        return envelope(MailTestResult(sent=False, error=str(exc)))


def _run_broadcast(
    subject: str,
    body_html: str,
    recipient_emails: list[str],
    actor_user_id: int,
    status_key: str = "last_maintenance_broadcast",
    audit_prefix: str = "maintenance",
    recipient_groups: dict[str, int | None] | None = None,
    inline: list[mail.Attachment] | None = None,
    template: str | None = None,
) -> None:
    """Background-Task: Versand + Audit + last_broadcast-Settings.

    Eigene DB-Session, weil FastAPI's Request-Scope nach Antwort beendet ist.
    Das ``asyncio.run`` startet eine fresh Event-Loop für den Background-Job.

    ``status_key`` und ``audit_prefix`` trennen Wartungs- und Changelog-Versand
    voneinander (eigene Status-Anzeige, eigene Audit-Actions).
    """
    import asyncio as _aio
    from ..db import SessionLocal as _SessionLocal

    async def _go():
        with _SessionLocal() as session:
            started = datetime.now(timezone.utc)
            audit.write(
                session,
                action=f"{audit_prefix}.broadcast_started",
                actor_user_id=actor_user_id,
                payload={
                    "recipient_count": len(recipient_emails),
                    "subject": subject,
                    **({"template": template} if audit_prefix == "changelog" else {}),
                },
            )
            session.commit()
            try:
                result = await mail.send_broadcast(
                    session,
                    subject=subject,
                    recipients=recipient_emails,
                    body_html=body_html,
                    recipient_groups=recipient_groups,
                    inline=inline,
                )
            except mail.MailNotConfigured:
                result = {
                    "sent": 0,
                    "failed": len(recipient_emails),
                    "errors": ["SMTP nicht konfiguriert."],
                }
            except Exception as exc:  # noqa: BLE001
                result = {
                    "sent": 0,
                    "failed": len(recipient_emails),
                    "errors": [str(exc)[:200]],
                }
            finished = datetime.now(timezone.utc)
            summary = {
                "started_at": started.isoformat(),
                "finished_at": finished.isoformat(),
                "subject": subject,
                "recipient_count": len(recipient_emails),
                "sent_count": result["sent"],
                "failed_count": result["failed"],
                "errors": result["errors"],
                "by_admin_id": actor_user_id,
                **({"template": template} if audit_prefix == "changelog" else {}),
            }
            settings_repo.set_value(
                session, status_key, summary,
                actor_user_id=actor_user_id,
            )
            audit.write(
                session,
                action=f"{audit_prefix}.broadcast_finished",
                actor_user_id=actor_user_id,
                payload={
                    "sent_count": result["sent"],
                    "failed_count": result["failed"],
                    "recipient_count": len(recipient_emails),
                },
            )
            session.commit()

    _aio.run(_go())


@router.post(
    "/maintenance/broadcast/send",
    response_model=Envelope[MaintenanceBroadcastResult],
)
def broadcast_send(
    payload: MaintenanceBroadcastIn,
    background: BackgroundTasks,
    admin_user: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Stoße den asynchronen Versand an alle aktiven User an."""
    html, _ = mail.render_maintenance(
        db,
        subject=payload.subject,
        window_start_local=_format_local(payload.window_start),
        window_end_local=_format_local(payload.window_end),
        note=payload.note,
    )
    groups_by_mail = _broadcast_recipient_groups(db, admin_user, payload.group)
    emails = list(groups_by_mail)
    _ensure_broadcast_fits(db, admin_user, len(emails))
    batches = max(1, (len(emails) + 29) // 30)
    estimate = batches * 3
    background.add_task(
        _run_broadcast,
        payload.subject,
        html,
        emails,
        admin_user.id,
        recipient_groups=groups_by_mail,
    )
    return envelope(
        MaintenanceBroadcastResult(
            accepted=True,
            recipient_count=len(emails),
            estimated_seconds=estimate,
        )
    )


@router.get(
    "/maintenance/broadcast/status",
    response_model=Envelope[MaintenanceBroadcastStatus],
)
def broadcast_status(
    _admin: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Spiegelt ``last_maintenance_broadcast`` aus den Settings."""
    last = settings_repo.get(db, "last_maintenance_broadcast", None)
    if isinstance(last, dict) and set(last.keys()) == {"v"}:
        last = last["v"]
    return envelope(
        MaintenanceBroadcastStatus(last=last if isinstance(last, dict) else None)
    )


# --- Changelog / Update-Info-Mail ------------------------------------------
#
# Reicht dieselbe Empfängerwahl und denselben Versand-Motor wie der
# Wartungs-Broadcast nach, aber ohne Wartungsfenster: Die Mail beschreibt neue
# Funktionen seit dem letzten Update. Eigener Status-Key + Audit-Präfix.


def _changelog_mail(
    db: Session, actor: CurrentUser, payload: ChangelogBroadcastIn, *, preview: bool
) -> tuple[str, str, list[mail.Attachment]]:
    """HTML, Klartext und eingebettete Bilder der Update-Info.

    Mit ``template`` die gestaltete Vorlage (services/update_mails.py), sonst
    der Freitext wie bisher. Die Schalter gelten für die gewählte Gruppe bzw.
    die Instanz („Alle Gruppen“).
    """
    if payload.template is None:
        html, text = mail.render_changelog(db, subject=payload.subject, body=payload.body)
        return html, text, []
    gid = groups_service.scope(db, actor, payload.group) or None
    rendered = update_mails.render(
        db, payload.template, payload.subject, gid, preview=preview
    )
    return rendered.html, "", rendered.inline


@router.get(
    "/maintenance/changelog/templates",
    response_model=Envelope[list[ChangelogTemplateOut]],
)
def changelog_templates(
    _admin: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
    group: str | None = None,
):
    """Gestaltete Vorlagen, die diese Instanz (bzw. Gruppe) anbieten darf."""
    gid = groups_service.scope(db, _admin, group) or None
    return envelope([ChangelogTemplateOut(**t) for t in update_mails.available(db, gid)])


@router.post(
    "/maintenance/changelog/preview",
    response_model=Envelope[ChangelogBroadcastPreview],
)
def changelog_preview(
    payload: ChangelogBroadcastIn,
    _admin: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Rendere die Update-Info-Mail ohne sie zu verschicken."""
    html, text, _ = _changelog_mail(db, _admin, payload, preview=True)
    emails = _broadcast_recipients(db, _admin, payload.group)
    return envelope(
        ChangelogBroadcastPreview(
            subject=payload.subject,
            html=html,
            text=text,
            recipient_count=len(emails),
            remaining_today=_broadcast_remaining(db, _admin),
        )
    )


@router.post(
    "/maintenance/changelog/test",
    response_model=Envelope[MailTestResult],
)
async def changelog_test(
    payload: ChangelogBroadcastIn,
    admin_user: Annotated[CurrentUser, Depends(NOTICES)],
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Sende die Update-Info-Mail nur an den ausführenden Admin."""
    html, _, inline = _changelog_mail(db, admin_user, payload, preview=False)
    try:
        await mail.send(
            db,
            subject=f"[TEST] {payload.subject}",
            recipients=[admin_user.user.email],
            body_html=html,
            kind="system",
            inline=inline or None,
        )
        audit.write(
            db,
            action="changelog.broadcast_test",
            actor_user_id=admin_user.id,
            payload={
                "to": admin_user.user.email,
                "subject": payload.subject,
                "template": payload.template,
            },
            request=request,
        )
        db.commit()
        return envelope(MailTestResult(sent=True))
    except mail.MailNotConfigured:
        return envelope(
            MailTestResult(
                sent=False,
                error="SMTP ist nicht konfiguriert. Bitte zuerst unter Einstellungen einrichten.",
            )
        )
    except mail.MailSendFailed as exc:
        return envelope(MailTestResult(sent=False, error=str(exc)))


@router.post(
    "/maintenance/changelog/send",
    response_model=Envelope[ChangelogBroadcastResult],
)
def changelog_send(
    payload: ChangelogBroadcastIn,
    background: BackgroundTasks,
    admin_user: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Stoße den asynchronen Versand der Update-Info an alle aktiven User an."""
    html, _, inline = _changelog_mail(db, admin_user, payload, preview=False)
    groups_by_mail = _broadcast_recipient_groups(db, admin_user, payload.group)
    emails = list(groups_by_mail)
    _ensure_broadcast_fits(db, admin_user, len(emails))
    batches = max(1, (len(emails) + 29) // 30)
    estimate = batches * 3
    background.add_task(
        _run_broadcast,
        payload.subject,
        html,
        emails,
        admin_user.id,
        "last_changelog_broadcast",
        "changelog",
        recipient_groups=groups_by_mail,
        inline=inline or None,
        template=payload.template,
    )
    return envelope(
        ChangelogBroadcastResult(
            accepted=True,
            recipient_count=len(emails),
            estimated_seconds=estimate,
        )
    )


@router.get(
    "/maintenance/changelog/status",
    response_model=Envelope[ChangelogBroadcastStatus],
)
def changelog_status(
    _admin: Annotated[CurrentUser, Depends(NOTICES)],
    db: Annotated[Session, Depends(get_db)],
):
    """Spiegelt ``last_changelog_broadcast`` aus den Settings."""
    last = settings_repo.get(db, "last_changelog_broadcast", None)
    if isinstance(last, dict) and set(last.keys()) == {"v"}:
        last = last["v"]
    return envelope(
        ChangelogBroadcastStatus(last=last if isinstance(last, dict) else None)
    )


# ---------------------------------------------------------------------------
# Vorschaubilder (services/previews.py)
# ---------------------------------------------------------------------------

@router.get("/maintenance/previews", response_model=Envelope[PreviewAdminStatus])
def previews_status(
    _admin: Annotated[CurrentUser, Depends(MAINTENANCE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Zähler der Vorschaubilder + ob der Renderer antwortet."""
    return envelope(
        PreviewAdminStatus(
            enabled=previews.enabled(),
            renderer_ok=previews.renderer_ok(),
            **previews.counts(db),
        )
    )


@router.get("/video-jobs/status", response_model=Envelope[dict])
def video_jobs_status(
    _admin: Annotated[CurrentUser, Depends(SYSTEM_SETTINGS)],
    db: Annotated[Session, Depends(get_db)],
):
    """Zustand der Video-Umwandlung für die Karte „Videos“ (ADR 0013).

    Nur Zahlen, keine Titel oder Namen: Superadmins sehen, ob der Dienst
    antwortet und wie voll die Schlange ist.
    """
    health = video_jobs_service.service_status() if video_jobs_service.configured() else None
    return envelope(
        {
            "configured": video_jobs_service.configured(),
            "service_ok": health is not None and health.get("status") == "ok",
            "service_max_parallel": (health or {}).get("max_parallel"),
            **video_jobs_service.stats(db),
            "work_max_mb": video_jobs_service.work_max_bytes(db) // (1024 * 1024),
            "service_features": (health or {}).get("features") or [],
            # Abrufdienst der Offline-Kopie von YouTube (ADR 0014)
            "ytfetch": ytfetch_service.status(),
        }
    )


@router.post("/maintenance/previews/rebuild", response_model=Envelope[PreviewRebuildResult])
def previews_rebuild(
    request: Request,
    admin_user: Annotated[CurrentUser, Depends(MAINTENANCE)],
    db: Annotated[Session, Depends(get_db)],
):
    """Alle Vorschaubilder neu einreihen (z. B. nach einem Renderer-Update).

    Vorhandene Bilder bleiben sichtbar, bis das neue fertig ist.
    """
    queued = previews.rebuild_all(db)
    audit.write(
        db,
        action="previews.rebuild",
        actor_user_id=admin_user.id,
        payload={"queued": queued},
        request=request,
    )
    db.commit()
    return envelope(PreviewRebuildResult(queued=queued))
