"""FastAPI-Dependencies: Auth (Cookie + Bearer), Scope, Admin, DB-Session.

Auth-Priorität pro Request:
1. ``Authorization: Bearer sk_…`` — für M2M-Clients
2. Cookie ``session=<token>`` — für Browser-Sessions

Beide ergeben einen ``CurrentUser``. Cookie-Sessions haben implizit alle
Scopes der User-Rolle (``token_scopes=None``); Bearer-Tokens tragen ihre
``scopes`` aus ``api_tokens.scopes`` — die effektiven Rechte ergeben sich
aus ``token_scopes ∩ ROLE_SCOPES[user.role]`` („Bounded by Role").
Wildcard ``["*"]`` in einem Token zählt als Pass-Through, wird aber
ebenfalls durch die Role-Matrix gefiltert.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated

from fastapi import Cookie, Depends, Header, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from .db import get_db
from .exceptions import AppError, Forbidden, Unauthorized
from .models import User, UserSession
from .services import api_tokens as api_token_service
from .services import audit as audit_service
from .services import group_lock, group_settings
from .services import groups as groups_service
from .services import mfa as mfa_service
from .services import permissions as permissions_service
from .services import sessions as session_service
from .services import throttle


@dataclass
class CurrentUser:
    """Authentifizierter Caller pro Request."""

    user: User
    auth_method: str                               # 'session' oder 'bearer'
    token_scopes: list[str] | None = None          # Nur für 'bearer' gesetzt
    token_id: int | None = None                    # Für Audit-Events
    session_token: str | None = None               # Nur für 'session' (2FA-Bestätigung)

    @property
    def id(self) -> int:
        return self.user.id

    @property
    def is_admin(self) -> bool:
        """Verwaltende Rolle: Admin oder Superadmin."""
        return self.user.role in permissions_service.STAFF_ROLES

    @property
    def is_superadmin(self) -> bool:
        return self.user.role == "superadmin"


def _from_bearer(
    db: Session, header_value: str | None, request: Request | None
) -> CurrentUser | None:
    """Löse ein Bearer-Token zu CurrentUser auf, oder ``None``.

    Bei abgelaufenem Token wird ``token.expired`` als Audit-Event geschrieben.
    Bei widerrufenem Token kein eigenes Audit-Event — Revoke
    wurde schon zum Zeitpunkt des Setzens geloggt.
    """
    if not header_value or not header_value.lower().startswith("bearer "):
        return None
    # Partner-Schlüssel (ADR 0008) gelten nur unter /api/v1/partner und
    # werden dort eigens aufgelöst (routers/partner.py). Überall sonst sind
    # sie kein Benutzer — ohne Nachschlagen, ohne Audit, ohne use_count.
    if header_value.split(" ", 1)[1].strip().startswith("sk_partner_"):
        return None
    # Instanzweit abgeschaltet: jedes Bearer-Token abweisen, ohne es
    # nachzuschlagen. Die Tokens bleiben in der DB und gelten wieder, sobald
    # der Admin den Schalter einschaltet.
    # Mit Gruppen genügt hier, dass Tokens für die Instanz oder irgendeine
    # Gruppe an sind; der Schalter der Gruppe des Kontos folgt unten.
    if not group_settings.scoped_or_any(db, api_token_service.is_enabled):
        api_token_service.ensure_enabled(db)
    token = header_value.split(" ", 1)[1].strip()
    api_token, reason = api_token_service.lookup_with_diagnostics(db, token)
    if api_token is not None and api_token.resource is not None:
        # OAuth-Zugriffstoken (ADR 0007, Phase 2): nur für die Ressource,
        # für die es ausgestellt wurde (RFC 8707). Auf der übrigen REST-API
        # zählt es als ungültig — ohne Audit und ohne use_count. Kurzlebige
        # Zugriffstokens laufen stündlich ab; das ist kein Audit-Ereignis.
        if request is None or not api_token_service.resource_matches(
            api_token.resource, request.url.path
        ):
            return None
        if reason != "ok":
            return None
    if reason == "expired" and api_token is not None:
        audit_service.write(
            db,
            action="token.expired",
            actor_user_id=api_token.user_id,
            target_type="api_token",
            target_id=api_token.id,
            payload={
                "token_id": api_token.id,
                "expired_at": api_token.expires_at.isoformat()
                if api_token.expires_at
                else None,
            },
            request=request,
        )
        db.commit()
        return None
    if reason != "ok" or api_token is None:
        return None
    user = db.get(User, api_token.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        return None
    # Ab hier gelten die Einstellungen der Gruppe dieses Kontos.
    group_settings.apply_user(db, user)
    api_token_service.ensure_enabled(db)
    api_token_service.increment_use(db, api_token)
    # Eigenes Commit: bei reinen Lese-Endpoints (GET /pages etc.) würde
    # der use_count-Update sonst beim Session-Close verloren gehen, weil
    # get_db nicht autocommittet.
    db.commit()
    if request is not None:
        request.state.hs_auth_via = "api"
        request.state.hs_token_id = api_token.id
    return CurrentUser(
        user=user,
        auth_method="bearer",
        token_scopes=list(api_token.scopes or []),
        token_id=api_token.id,
    )


def _from_session(db: Session, session_token: str | None) -> CurrentUser | None:
    """Löse einen Session-Cookie zu CurrentUser auf, oder ``None``."""
    if not session_token:
        return None
    now = datetime.now(timezone.utc)
    sess = db.execute(
        select(UserSession).where(UserSession.token == session_token)
    ).scalar_one_or_none()
    if sess is None or sess.expires_at <= now:
        return None
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        return None
    if session_service.maybe_extend(sess, user, now):
        db.commit()
    # Ab hier gelten die Einstellungen der Gruppe dieses Kontos.
    group_settings.apply_user(db, user)
    return CurrentUser(
        user=user, auth_method="session", token_scopes=None, session_token=session_token
    )


def get_expired_user_optional(
    db: Annotated[Session, Depends(get_db)],
    session: Annotated[str | None, Cookie()] = None,
) -> CurrentUser | None:
    """Sitzung eines wegen Ablauf gesperrten Kontos, sonst ``None``.

    Der einzige Zugang, den ein abgelaufenes Konto noch hat: nur Cookie, nie Bearer, und nur für die
    Abschiedsseite und ihre Sicherungs-Routen (``routers/account_expired``).
    ``_from_session`` bleibt unverändert und weist diese Konten weiter ab —
    damit ist jede andere Route gesperrt. Von Hand gesperrte Konten
    (``expired_at`` leer) kommen hier nicht durch.
    """
    if not session:
        return None
    now = datetime.now(timezone.utc)
    sess = db.execute(
        select(UserSession).where(UserSession.token == session)
    ).scalar_one_or_none()
    if sess is None or sess.expires_at <= now:
        return None
    user = db.get(User, sess.user_id)
    if user is None or user.deleted_at is not None or user.is_active or user.expired_at is None:
        return None
    if session_service.maybe_extend(sess, user, now):
        db.commit()
    group_settings.apply_user(db, user)
    return CurrentUser(user=user, auth_method="session", session_token=session)


def get_expired_user(
    user: Annotated[CurrentUser | None, Depends(get_expired_user_optional)],
) -> CurrentUser:
    """Pflicht-Variante von ``get_expired_user_optional`` — sonst 401."""
    if user is None:
        raise Unauthorized()
    return user


def get_optional_user(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    authorization: Annotated[str | None, Header()] = None,
    session: Annotated[str | None, Cookie()] = None,
) -> CurrentUser | None:
    """User wenn vorhanden, sonst ``None`` (z. B. für Public-Page-Routen)."""
    user = _from_bearer(db, authorization, request) or _from_session(db, session)
    if user is not None:
        ensure_group_writable(db, user, request)
    return user


# Notschalter „Gruppe sperren“: Ist
# die Gruppe des Kontos gesperrt, scheitert jede ändernde Anfrage mit 423.
# Ausgenommen bleibt, was zum Anmelden und Lesen nötig ist — An- und
# Abmelden, Zwei-Faktor, Nutzungsbedingungen — und die Merker der
# Oberfläche (Farbschema, Seitenleiste, Sortierung), die sonst bei jedem
# Klick eine Fehlermeldung auslösen würden.
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_LOCK_EXEMPT_PREFIXES = (
    "/api/v1/auth/",
    "/api/v1/me/2fa",
    "/api/v1/me/theme",
    "/api/v1/me/ui-mode",
    "/api/v1/me/dashboard-sort",
    "/api/v1/me/sidebar",
    "/api/v1/me/tour",
    "/api/v1/me/accept-terms",
    "/api/v1/me/reject-terms",
)


def ensure_group_writable(db: Session, user: CurrentUser, request: Request | None) -> None:
    """Darf dieses Konto gerade etwas ändern?

    423 ``GROUP_LOCKED`` aus einer gesperrten Gruppe; sonst zählt die Anfrage
    gegen das Budget ``budget_writes`` des Kontos und seiner Gruppe (429
    ``BUDGET_EXCEEDED``). Lesende
    Anfragen und die Ausnahmen oben zählen nicht.
    """
    if request is None or request.method in _SAFE_METHODS:
        return
    path = request.url.path
    if any(path.startswith(prefix) for prefix in _LOCK_EXEMPT_PREFIXES):
        return
    if group_lock.blocks_writes(db, user.user):
        raise group_lock.locked_error()
    throttle.hit_budget(db, "budget_writes", user.user)


def get_current_user(
    user: Annotated[CurrentUser | None, Depends(get_optional_user)],
) -> CurrentUser:
    """Pflicht-Auth — wirft 401, wenn nichts greift."""
    if user is None:
        raise Unauthorized()
    return user


def require_admin_role(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    """Rolle Admin oder Superadmin per Cookie-Sitzung, **ohne** 2FA-Prüfung.

    Nur für die Bestätigungsseite ``/admin/bestaetigen`` — sie muss
    erreichbar sein, solange die Bestätigung fehlt.
    """
    if user.auth_method != "session":
        raise Forbidden("Admin-Aktionen erfordern Cookie-Authentifizierung.")
    if not user.is_admin:
        raise Forbidden("Diese Aktion ist Administrator:innen vorbehalten.")
    return user


require_staff = require_admin_role


def require_admin(
    user: Annotated[CurrentUser, Depends(require_admin_role)],
    db: Annotated[Session, Depends(get_db)],
) -> CurrentUser:
    """Admin-Bereich betreten (Admin oder Superadmin, Cookie, 2FA-Step-up).

    Prüft **kein** bestimmtes Recht — dafür ``require_permission``. Bleibt für
    Seiten, die jede verwaltende Person sehen darf (z. B. Kennzahlen).

    Zwei-Faktor-Anmeldung (Step-up): Gilt für das
    Konto 2FA, muss die Sitzung bestätigt sein (403 ``MFA_REQUIRED``) bzw.
    2FA erst eingerichtet werden (403 ``MFA_ENROLMENT_REQUIRED``).
    """
    mfa_service.enforce(db, user.user, user.session_token)
    return user


def _as_tuple(value: str | tuple[str, ...] | None) -> tuple[str, ...]:
    if value is None:
        return ()
    return (value,) if isinstance(value, str) else tuple(value)


def ensure_permission(
    db: Session,
    user: CurrentUser,
    keys: str | tuple[str, ...],
    request: Request | None,
    *,
    scope: str | tuple[str, ...] | None = None,
) -> None:
    """Verwaltungsrecht prüfen — Cookie oder Token mit Admin-Scope.

    - Cookie: Rolle Admin/Superadmin, 2FA-Step-up, eines der Rechte ``keys``.
    - Token: nur mit ``scope`` (sonst 403 wie früher), ``admin_api_enabled``
      (403 ``ADMIN_API_DISABLED``), Scope am Token (403 ``SCOPE_DENIED``) und
      Recht des Kontos (403 ``PERMISSION_DENIED``).
    """
    key_list = _as_tuple(keys)
    scope_list = _as_tuple(scope)
    if user.auth_method == "bearer":
        if not scope_list:
            raise Forbidden("Admin-Aktionen erfordern Cookie-Authentifizierung.")
        if not user.is_admin:
            raise Forbidden("Diese Aktion ist Administrator:innen vorbehalten.")
        if not permissions_service.admin_api_enabled(db):
            raise AppError(
                403,
                "ADMIN_API_DISABLED",
                "Verwaltung per API ist auf dieser Instanz ausgeschaltet.",
            )
        effective_scopes = _effective_scopes(db, user)
        if not any(s in effective_scopes for s in scope_list):
            ensure_scope(db, user, scope_list[0], request)
    else:
        if not user.is_admin:
            raise Forbidden("Diese Aktion ist Administrator:innen vorbehalten.")
        mfa_service.enforce(db, user.user, user.session_token)
    effective = permissions_service.effective(db, user.user)
    if not any(k in effective for k in key_list):
        raise AppError(
            403,
            "PERMISSION_DENIED",
            "Dafür fehlt deinem Konto das Recht. Wende dich an eine Person mit "
            "Superadmin-Rechten.",
        )


def require_permission(
    keys: str | tuple[str, ...], *, scope: str | tuple[str, ...] | None = None
):
    """Dependency-Factory für Verwaltungs-Endpunkte (ersetzt ``require_admin``).

    ``keys``: Recht(e) aus ``services/permissions``, eines genügt.
    ``scope``: Admin-Scope, mit dem auch ein Token den Endpunkt erreicht;
    ``None`` = nur Browser.
    """

    def _dep(
        request: Request,
        user: Annotated[CurrentUser, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CurrentUser:
        ensure_permission(db, user, keys, request, scope=scope)
        return user

    return _dep


def ensure_browser(user: CurrentUser) -> None:
    """403 ``SESSION_REQUIRED`` für Aktionen, die es nie per Token gibt."""
    if user.auth_method != "session":
        raise AppError(
            403, "SESSION_REQUIRED", "Diese Aktion ist nur im Browser möglich, nicht per API."
        )


def ensure_feature(db: Session, user: CurrentUser, key: str) -> None:
    """403 ``PERMISSION_DENIED``, wenn das Konto die Funktion nicht nutzen darf.

    Ist der Instanz-Schalter aus, greift weiter die bisherige Meldung der
    Funktion (sie kommt aus dem jeweiligen Service) — so bleibt unterscheidbar,
    ob die Funktion auf der Instanz aus ist oder nur für dieses Konto.
    """
    if not permissions_service.available(db, key):
        return
    if not permissions_service.has(db, user.user, key):
        raise AppError(
            403,
            "PERMISSION_DENIED",
            "Diese Funktion ist für dein Konto nicht freigegeben.",
        )


def require_feature(key: str):
    """Dependency-Factory für Funktionsrechte (``feature.*``, ``tokens.*``)."""

    def _dep(
        user: Annotated[CurrentUser, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CurrentUser:
        ensure_feature(db, user, key)
        return user

    return _dep


def can_see_others(db: Session, user: CurrentUser, owner_id: int | None = None) -> bool:
    """Darf das Konto fremde Inhalte sehen/ändern? Nur im Browser.

    Gruppen (ADR 0010): nur Inhalte von Konten der eigenen Gruppe, außer das
    Konto darf alle Gruppen sehen. ``owner_id`` ist das Konto, dem der Inhalt
    gehört; fehlt es, gilt bei eingeschalteten Gruppen „nein“ für alle, die
    an ihre Gruppe gebunden sind.
    """
    if user.auth_method != "session":
        return False
    if not permissions_service.has(db, user.user, "admin.content_others"):
        return False
    return groups_service.same_group(db, user.user, owner_id)


def others_for(db: Session, user: CurrentUser):
    """``can_see_others`` als Funktion des Eigentümers — für Lader, die den
    Eigentümer erst nach dem Nachschlagen kennen (``services/shares``)."""
    return lambda owner_id: can_see_others(db, user, owner_id)


def require_updates_enabled(
    user: Annotated[CurrentUser, Depends(require_permission("system.updates"))],
    db: Annotated[Session, Depends(get_db)],
) -> CurrentUser:
    """404 ``UPDATE_DISABLED``, solange ``updates_ui_enabled`` aus ist.

    Hängt am Recht „Updates“ (nur Superadmin): Lehrkräfte, Admins und
    Tokens bekommen 403, nicht 404.
    """
    from .services import updates as updates_service

    if not updates_service.is_enabled(db):
        raise AppError(
            404,
            "UPDATE_DISABLED",
            "Updates aus dem Admin-Bereich sind auf dieser Instanz ausgeschaltet.",
        )
    return user


def require_update_right(
    user: Annotated[CurrentUser, Depends(require_updates_enabled)],
    db: Annotated[Session, Depends(get_db)],
) -> CurrentUser:
    """Recht „Updates“: Superadmin mit bestätigter TOTP-Einrichtung.

    Seit Migration 0032 geht das frühere Einzelrecht ``can_update`` im
    Superadmin auf. Die TOTP-Pflicht bleibt unabhängig von der Richtlinie
    (sonst 403 ``MFA_ENROLMENT_REQUIRED``); den frischen Code prüft der
    Endpunkt selbst.
    """
    if mfa_service.confirmed_totp(db, user.id) is None:
        raise AppError(
            403,
            "MFA_ENROLMENT_REQUIRED",
            "Für Updates ist die Zwei-Faktor-Anmeldung Pflicht. Bitte richte sie im "
            "Profil ein.",
        )
    return user


def require_browser_session(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    """HTML-Routen akzeptieren KEINE Bearer-Tokens.

    Verhindert, dass jemand versehentlich per API-Token im Browser eingeloggt
    wird — und schließt die Tür für CSRF-Angriffe über gestohlene Tokens.
    """
    if user.auth_method != "session":
        raise Forbidden("HTML-Routen erfordern Cookie-Authentifizierung.")
    return user


def cookie_only(
    user: Annotated[CurrentUser, Depends(get_current_user)],
) -> CurrentUser:
    """Marker für Endpoints, die explizit kein Bearer-Token annehmen.

    Identisch zu ``require_browser_session``, aber semantischer Name — für Endpoints, die keinen ``require_scope`` haben und
    deshalb nicht aus Versehen von Tokens erreicht werden dürfen.
    """
    if user.auth_method != "session":
        raise Forbidden("Diese Aktion ist nur per Browser-Login möglich.")
    return user


def _effective_scopes(db: Session, user: CurrentUser) -> set[str]:
    """Effektive Rechte pro Request.

    - Cookie-Session: alle wirksamen Rechte des Kontos (Rolle + Abweichung)
    - Bearer: ``token.scopes ∩ Konto``; Wildcard ``*`` umfasst keine
      Admin-Scopes (``permissions.token_scopes``)
    """
    if user.auth_method == "session":
        return permissions_service.effective(db, user.user)
    return permissions_service.token_scopes(db, user.user, user.token_scopes or [])


def ensure_scope(
    db: Session, user: CurrentUser, required: str, request: Request | None
) -> None:
    """403 ``SCOPE_DENIED``, wenn der Caller den Scope nicht hat.

    Bei Bearer-Ablehnung wird ``token.scope.denied`` ins Audit-Log
    geschrieben und sofort committet — der Eintrag bleibt auch dann, wenn
    der Caller seine Transaktion danach zurückrollt (MCP-Endpunkt).
    """
    effective = _effective_scopes(db, user)
    if required in effective:
        return
    if user.auth_method == "bearer":
        audit_service.write(
            db,
            action="token.scope.denied",
            actor_user_id=user.user.id,
            target_type="api_token",
            target_id=user.token_id,
            payload={
                "token_id": user.token_id,
                "required": required,
                "had": sorted(effective),
            },
            request=request,
        )
        db.commit()
    raise AppError(
        403,
        "SCOPE_DENIED",
        f"Scope '{required}' erforderlich für diese Aktion.",
    )


def require_scope(required: str):
    """Dependency-Factory: stellt sicher, dass der Caller den Scope hat.

    Cookie-Sessions bekommen die Scopes der Rolle direkt;
    Bearer-Tokens werden durch ``Bounded by Role`` gefiltert. Bei
    Bearer-Ablehnung wird ``token.scope.denied`` ins Audit-Log geschrieben.
    """

    def _dep(
        request: Request,
        user: Annotated[CurrentUser, Depends(get_current_user)],
        db: Annotated[Session, Depends(get_db)],
    ) -> CurrentUser:
        ensure_scope(db, user, required, request)
        return user

    return _dep
