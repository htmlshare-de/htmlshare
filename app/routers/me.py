"""Self-Service-Endpunkte für den eingeloggten User.

Diese Routen sind bewusst von der Default-Deny-Regel ausgenommen:

- ``GET /api/v1/me`` ist der kanonische Identitäts-Probe-Endpoint —
  ein Bearer-Token muss seinen Owner abfragen können (z. B. zur
  Verifikation, dass der Token funktioniert). Bei Bearer-Auth nennt die
  Antwort zusätzlich den Token und seine wirksamen Scopes (``data.token``).
- ``PUT /api/v1/me`` ist Profil-Edit (Self-Service); ``cookie_only`` ist
  hier Pflicht — Namensänderungen sollen nicht von M2M-Tokens initiiert
  werden können, sonst kann ein gestohlener Token den Display-Namen
  manipulieren.
- ``POST /api/v1/me/theme`` ist UI-Präferenz; ``cookie_only`` analog (ebenso
  ``/sidebar``, ``/dashboard-sort``, ``/previews``, ``/tour``, ``/ui-mode``).
- ``/api/v1/me/terms*`` — Anzeige + Accept + Reject der Nutzungsbedingungen.
  Reject invalidiert die Session und löscht das Session-Cookie.
- ``POST /api/v1/me/iserv/unlink`` — eigene IServ-Verknüpfung lösen
  (ADR 0003); ``cookie_only``, weil es eine Anmelde-Einstellung ist.
- ``/api/v1/me/versions/*`` — ältere Versionen zählen und aufräumen;
  nur Browser, Recht wie Hochladen
  (``pages:write``). Seit 2026-12-03 auf Wunsch
  samt gespeicherter Eingaben und mit Ausnahmen (Datum, Seiten).
- ``GET /api/v1/me/storage`` — Belegung des eigenen Kontingents für den
  Balken in der Übersicht; nur Browser, ``pages:read``.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, Request, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import (
    CurrentUser,
    _effective_scopes,
    cookie_only,
    ensure_scope,
    get_current_user,
    require_feature,
)
from ..exceptions import AppError, Conflict, ValidationError
from ..models import ApiToken, UserSession
from ..schemas import Envelope, envelope
from ..schemas.api_token import CallerTokenOut
from ..schemas.legal import TermsAcceptIn, TermsForUserOut, TermsRejectIn
from ..schemas.user import (
    MeOut,
    ProfileUpdate,
    ResponsesCountOut,
    StorageOut,
    UiModeIn,
    UserOut,
    VersionsCleanupIn,
    VersionsCountOut,
)
from ..schemas.signup import CredentialsIn
from ..services import groups as groups_service
from ..services import permissions as permissions_service
from ..services import audit, backups as backups_service, iserv as iserv_service, legal, tour
from ..services import localtime
from ..services import responses as responses_service
from ..services import signup as signup_service
from ..services import storage as storage_service

router = APIRouter(prefix="/api/v1/me", tags=["me"])


@router.get("", response_model=Envelope[MeOut])
def me(
    user: Annotated[CurrentUser, Depends(get_current_user)],
    db: Annotated[Session, Depends(get_db)],
):
    """Identitäts-Probe — beide Auth-Methoden erlaubt (siehe Modul-Docstring).

    Bei Bearer-Auth kommt ``token`` dazu: ``scopes`` sind die wirksamen
    Rechte (dieselbe Rechnung wie ``require_scope``), ``granted_scopes``
    die am Token gespeicherte Liste. Bei Cookie-Session ist ``token`` null.
    """
    out = MeOut.model_validate(user.user)
    out.permissions = sorted(permissions_service.effective(db, user.user))
    out.token_limits = permissions_service.token_limits(db, user.user.role)
    out.ui_mode = permissions_service.user_ui_mode(user.user)
    out.ui_visible = sorted(permissions_service.visible_items(db, user.user))
    out.group_name = groups_service.name_of(db, user.user.group_id)
    if user.auth_method == "bearer":
        row = db.get(ApiToken, user.token_id)
        if row is not None:
            out.token = CallerTokenOut(
                id=row.id,
                name=row.name,
                prefix=row.prefix,
                scopes=sorted(_effective_scopes(db, user)),
                granted_scopes=list(row.scopes or []),
                expires_at=row.expires_at,
            )
    return envelope(out)


@router.put("", response_model=Envelope[UserOut])
def update_profile(
    payload: ProfileUpdate,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Self-Service-Update der eigenen Stammdaten (Vor-/Nachname).

    Email bleibt Admin-Recht (ADR 0002).
    """
    first_name = payload.first_name.strip()
    last_name = payload.last_name.strip()
    changes: dict = {}
    if first_name != user.user.first_name:
        changes["first_name"] = {"old": user.user.first_name, "new": first_name}
        user.user.first_name = first_name
    if last_name != user.user.last_name:
        changes["last_name"] = {"old": user.user.last_name, "new": last_name}
        user.user.last_name = last_name
    if changes:
        user.user.updated_at = datetime.now(timezone.utc)
        audit.write(
            db,
            action="user.profile_updated",
            actor_user_id=user.user.id,
            target_type="user",
            target_id=user.user.id,
            payload={"self_service": True, "changes": list(changes.keys())},
            request=request,
        )
    db.commit()
    db.refresh(user.user)
    return envelope(UserOut.model_validate(user.user))


@router.post("/theme", status_code=204)
def set_theme(
    pref: Annotated[str, Form()],
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Theme-Präferenz persistieren. Cookie-only."""
    if pref not in ("light", "dark"):
        return Response(status_code=204)  # silently ignore bogus values
    user.user.theme_pref = pref
    db.commit()
    return Response(status_code=204)


@router.post("/ui-mode", status_code=204)
def set_ui_mode(
    payload: UiModeIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Standard- oder Expertenmodus am Konto speichern. Cookie-only.

    Gilt geräteübergreifend und nach neuer Anmeldung weiter. Nur Anzeige:
    Rechte und Scopes ändern sich nicht.
    """
    old = permissions_service.user_ui_mode(user.user)
    if payload.mode != old:
        user.user.ui_mode = payload.mode
        audit.write(
            db,
            action="user.ui_mode_changed",
            actor_user_id=user.id,
            target_type="user",
            target_id=user.id,
            payload={"old": old, "new": payload.mode},
            request=request,
        )
    db.commit()
    return Response(status_code=204)


@router.post("/dashboard-sort", status_code=204)
def set_dashboard_sort(
    pref: Annotated[str, Form()],
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Sortier-Präferenz für die Dashboard-Kacheln persistieren. Cookie-only."""
    if pref not in ("title_asc", "title_desc", "updated_desc", "updated_asc"):
        return Response(status_code=204)  # silently ignore bogus values
    user.user.dashboard_sort = pref
    db.commit()
    return Response(status_code=204)


@router.post("/sidebar", status_code=204)
def set_sidebar_collapsed(
    collapsed: Annotated[bool, Form()],
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Eingeklappt-Zustand der Dashboard-Seitenleiste persistieren. Cookie-only."""
    user.user.sidebar_collapsed = collapsed
    db.commit()
    return Response(status_code=204)


@router.post("/previews", status_code=204, dependencies=[Depends(require_feature("feature.previews"))])
def set_show_previews(
    show: Annotated[bool, Form()],
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Kachelbilder im Dashboard an/aus persistieren. Cookie-only.

    Betrifft nur die Anzeige — erzeugt werden die Vorschaubilder immer.
    """
    user.user.show_previews = show
    db.commit()
    return Response(status_code=204)


@router.post("/tour", status_code=204)
def set_tour_seen(
    version: Annotated[int, Form()],
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Rundgang bis ``version`` gesehen (beendet oder übersprungen). Cookie-only.

    Stuft nie zurück: Wer „Was ist neu?“ schon gesehen hat und danach einen
    alten Tab schließt, soll den Rundgang nicht erneut aufgedrängt bekommen.
    """
    if not 1 <= version <= tour.TOUR_VERSION:
        raise ValidationError(
            f"Rundgang-Version muss zwischen 1 und {tour.TOUR_VERSION} liegen.", "version"
        )
    user.user.tour_seen_version = max(user.user.tour_seen_version or 0, version)
    db.commit()
    return Response(status_code=204)


@router.post("/notifications", status_code=204)
def set_notifications(
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
    notify_transfers: Annotated[bool | None, Form()] = None,
    notify_expiry: Annotated[bool | None, Form()] = None,
    backup_mode: Annotated[Literal["off", "create"] | None, Form()] = None,
    backup_auto_versions: Annotated[bool | None, Form()] = None,
    knowledge_enabled: Annotated[bool | None, Form()] = None,
):
    """Mail-Benachrichtigungen und automatische Sicherung an/aus. Cookie-only.

    Jeder Schalter speichert einzeln: Ein fehlendes Feld bleibt unverändert.
    - ``notify_transfers``: neue Sendung im Postkorb
    - ``notify_expiry``: Freigaben oder API-Tokens laufen bald ab
    - ``backup_mode``: ``create`` = automatische Sicherung (Häufigkeit global
      im Admin), ``off`` = aus. Einschalten nur, solange der Admin
      Sicherungen und die Automatik erlaubt (sonst 404); ausschalten geht immer.
    - ``backup_auto_versions``: automatische Sicherungen nehmen ältere
      Versionen mit; Eingaben nimmt die Automatik nie mit.
    - ``knowledge_enabled``: „Mein Wissen“ für dieses Konto (ADR 0015); aus heißt,
      keine KI liest oder schreibt es, die Einträge bleiben.
    """
    if (
        notify_transfers is None
        and notify_expiry is None
        and backup_mode is None
        and backup_auto_versions is None
        and knowledge_enabled is None
    ):
        raise ValidationError(
            "Bitte notify_transfers, notify_expiry, backup_mode, "
            "backup_auto_versions oder knowledge_enabled angeben.",
            "notify_transfers",
        )
    if backup_mode == "create" and not backups_service.autobackup_active(db):
        raise AppError(
            404,
            "AUTOBACKUP_DISABLED",
            "Die automatische Sicherung ist auf diesem System ausgeschaltet.",
            "backup_mode",
        )
    if notify_transfers is not None:
        user.user.notify_transfers = notify_transfers
    if notify_expiry is not None:
        user.user.notify_expiry = notify_expiry
    if backup_auto_versions is not None:
        user.user.backup_auto_versions = backup_auto_versions
    if knowledge_enabled is not None and knowledge_enabled != user.user.knowledge_enabled:
        user.user.knowledge_enabled = knowledge_enabled
        audit.write(
            db,
            action="knowledge.toggle",
            actor_user_id=user.id,
            target_type="user",
            target_id=user.id,
            payload={"enabled": knowledge_enabled},
        )
    if backup_mode is not None and backup_mode != user.user.backup_mode:
        user.user.backup_mode = backup_mode
        audit.write(
            db,
            action="backup.auto_enabled" if backup_mode == "create" else "backup.auto_disabled",
            actor_user_id=user.id,
            target_type="user",
            target_id=user.id,
        )
    db.commit()
    return Response(status_code=204)


# --- Ältere Versionen aufräumen ------
#
# Nur Browser (``cookie_only``), Recht wie Hochladen (``pages:write``). Ältere
# Versionen zählen nicht zum Kontingent; Aufräumen schafft Platz auf dem
# Server, nicht im Kontingent (Entscheidung H).


def _pages_write(request: Request, db: Session, user: CurrentUser) -> None:
    ensure_scope(db, user, "pages:write", request)


def _cleanup_scope(payload: VersionsCleanupIn) -> dict:
    """Ausnahmen aus dem Body als Argumente für die Dienste."""
    return {
        "older_than": localtime.day_start(payload.older_than) if payload.older_than else None,
        "exclude_page_ids": frozenset(payload.exclude_page_ids),
    }


@router.get("/storage", response_model=Envelope[StorageOut])
def storage(
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Belegter Speicher und Kontingent, gezählt wie beim Hochladen."""
    ensure_scope(db, user, "pages:read", request)
    return envelope(
        StorageOut(
            used_bytes=storage_service.storage_used_bytes(db, user.id),
            quota_bytes=storage_service.effective_quota_mb(db, user.user) * 1024 * 1024,
        )
    )


@router.get("/versions/summary", response_model=Envelope[VersionsCountOut])
def versions_summary(
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Alle älteren Versionen und alle gespeicherten Eingaben der eigenen lebenden Seiten."""
    _pages_write(request, db, user)
    return envelope(
        VersionsCountOut(
            **storage_service.versions_summary(db, user.id),
            responses=ResponsesCountOut(
                **responses_service.user_responses_summary(db, user.id)
            ),
        )
    )


@router.post("/versions/cleanup-preview", response_model=Envelope[VersionsCountOut])
def versions_cleanup_preview(
    payload: VersionsCleanupIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Was „Aufräumen“ jetzt löschen würde (Schätzung; gilt beim Ausführen neu).

    Gleicher Body wie beim Löschen, damit Vorschau und Ausführung dieselbe
    Auswahl treffen. Ändert nichts.
    """
    _pages_write(request, db, user)
    scope = _cleanup_scope(payload)
    responses = (
        responses_service.user_responses_summary(db, user.id, **scope)
        if payload.include_responses
        else {}
    )
    return envelope(
        VersionsCountOut(
            **storage_service.cleanup_preview(db, user.id, payload.keep_previous, **scope),
            responses=ResponsesCountOut(**responses),
        )
    )


@router.post("/versions/cleanup", response_model=Envelope[VersionsCountOut])
def versions_cleanup(
    payload: VersionsCleanupIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Ältere Versionen endgültig löschen; die aktive bleibt immer.

    Mit ``include_responses`` gehen auch die gespeicherten Eingaben der
    Schüler:innen. Freigaben und ihre Adressen bleiben unverändert.
    """
    _pages_write(request, db, user)
    scope = _cleanup_scope(payload)
    result = storage_service.purge_old_versions(
        db, user.user, payload.keep_previous, **scope
    )
    responses = (
        responses_service.purge_user_responses(db, user.id, **scope)
        if payload.include_responses
        else {}
    )
    audit.write(
        db,
        action="page.versions_purged",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        # Zahlen und Auswahl, keine Titel und keine Seiten-IDs.
        payload={
            **result.as_dict(),
            "keep_previous": payload.keep_previous,
            "include_responses": payload.include_responses,
            "responses_count": int(responses.get("count", 0)),
            "older_than": payload.older_than.isoformat() if payload.older_than else None,
            "excluded_pages": len(scope["exclude_page_ids"]),
        },
        request=request,
    )
    db.commit()
    # Erst nach dem Commit: Verzeichnisse der gelöschten Zeilen.
    storage_service.remove_version_dirs(result.dirs)
    return envelope(
        VersionsCountOut(**result.as_dict(), responses=ResponsesCountOut(**responses))
    )


# --- Zugangsdaten nachtragen (ADR 0006) ----------------------------------

@router.post("/credentials", response_model=Envelope[UserOut])
def set_credentials(
    payload: CredentialsIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """E-Mail + Passwort für ein selbst registriertes Konto ohne Zugangsdaten.

    Danach ist es ein normales Konto (Login per E-Mail/Passwort). Wer schon
    Zugangsdaten hat, ändert sein Passwort über ``/auth/password-change``.
    """
    if not user.user.is_credentialless:
        raise Conflict(
            "CREDENTIALS_PRESENT",
            "Für dieses Konto sind schon Zugangsdaten hinterlegt.",
        )
    signup_service.set_credentials(
        db, user.user, payload.email, payload.password, payload.password_repeat
    )
    user.user.updated_at = datetime.now(timezone.utc)
    audit.write(
        db,
        action="user.credentials.set",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        request=request,
    )
    db.commit()
    db.refresh(user.user)
    return envelope(UserOut.model_validate(user.user))


# --- IServ-Verknüpfung ------------------------------------------------------

@router.post("/iserv/unlink", status_code=204)
def unlink_iserv(
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Eigene IServ-Verknüpfung lösen (ADR 0003).

    Wer per Selbstanlage entstanden ist, hat kein Passwort — für den wäre die
    Verknüpfung der einzige Zugang. Statt ihn auszusperren, erklärt die
    Antwort den Weg: erst ein Passwort setzen lassen, dann lösen.
    """
    if not user.user.is_iserv_linked:
        return Response(status_code=204)
    if not iserv_service.can_unlink(user.user):
        raise Conflict(
            "ISERV_UNLINK_LOCKOUT",
            "Für dieses Konto ist kein Passwort hinterlegt — ohne die "
            "IServ-Verknüpfung gäbe es keinen Weg mehr hinein. Bitte zuerst "
            "über die Administration ein Passwort setzen lassen.",
        )
    iserv_service.unlink(user.user)
    audit.write(
        db,
        action="user.iserv.unlinked",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"by_admin": False},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


# --- Nutzungsbedingungen ----------------------------------------------------

@router.get("/terms", response_model=Envelope[TermsForUserOut])
def get_terms_for_user(
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Aktueller Text + ob der User noch zustimmen muss.

    Wird vom Modal beim Reload abgefragt, falls die Frontend-State-Variablen
    veraltet sein könnten (z. B. nach Versionswechsel während der Sitzung).
    """
    state = legal.get_current_terms(db)
    db.commit()  # Lazy-Seed-Persistenz
    return envelope(
        TermsForUserOut(
            text=state.text,
            version=state.version,
            needs_acceptance=legal.needs_acceptance(user.user, state),
        )
    )


@router.post("/accept-terms", status_code=204)
def accept_terms(
    payload: TermsAcceptIn,
    request: Request,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """User-seitige Bestätigung der aktuellen Fassung.

    Race-Schutz: die ``version`` im Payload muss der serverseitig aktuellen
    Version entsprechen — sonst hat der User eine veraltete Fassung
    bestätigt und wir antworten 409 STALE_TERMS_VERSION. Frontend laedt
    daraufhin das Modal neu.
    """
    state = legal.get_current_terms(db)
    if payload.version != state.version:
        db.commit()
        raise Conflict(
            "STALE_TERMS_VERSION",
            "Die Nutzungsbedingungen wurden zwischenzeitlich aktualisiert. "
            "Bitte die Seite neu laden und erneut zustimmen.",
        )
    user.user.terms_accepted_at = datetime.now(timezone.utc)
    user.user.terms_accepted_version = state.version
    audit.write(
        db,
        action="terms.accepted",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"version": state.version},
        request=request,
    )
    db.commit()
    return Response(status_code=204)


@router.post("/reject-terms", status_code=204)
def reject_terms(
    payload: TermsRejectIn,
    request: Request,
    response: Response,
    user: Annotated[CurrentUser, Depends(cookie_only)],
    db: Annotated[Session, Depends(get_db)],
):
    """Reject = Session sofort invalidieren und Cookie löschen.

    Kein Versionsprüfen — selbst wenn der User eine veraltete Fassung
    ablehnt, ist die Ablehnung gültig. Audit-Log hält die Version fest,
    die der User gesehen hat (laut Payload).
    """
    audit.write(
        db,
        action="terms.rejected",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"version": payload.version},
        request=request,
    )
    token = request.cookies.get("session")
    if token:
        db.execute(
            UserSession.__table__.delete().where(UserSession.token == token)
        )
    db.commit()
    response.delete_cookie("session", path="/")
    return Response(status_code=204)
