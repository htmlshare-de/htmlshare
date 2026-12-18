"""IServ-Anmeldung: Start, Rückkehr, Verknüpfungs-Bestätigung (ADR 0003).

Hinweis: ``from __future__ import annotations`` ist hier — wie in
``routers/auth.py`` — NICHT aktiv, weil slowapi's ``@limiter.limit``-Wrapper
sonst die Forward-Ref-Auflösung der Pydantic-Schemas bricht.

Die drei Browser-Routen arbeiten mit Weiterleitungen statt JSON: Ein
OIDC-Rundgang ist eine Folge von Top-Level-Navigationen und lässt sich nicht
per fetch() abbilden. Fehler landen deshalb als ``?iserv_error=<code>`` an
der Login- bzw. Profilseite, die daraus einen deutschen Klartext macht.

Die Bestätigung per Passwort ist bewusst ein normaler JSON-Endpunkt unter
``/api/v1/auth/`` — so bleibt sie unter dem CSRF-Schutz, ohne dass die
Ausnahmeliste der Middleware wachsen muss.

Mit Gruppen (ADR 0010) hat jede Gruppe
ihren eigenen IServ. Die Rücksprungadresse bleibt eine für alle; welche
Gruppe gemeint ist, steht verschlüsselt im Flow-Cookie (``gid``). Der
Rücksprung tauscht den Code nur gegen den IServ genau dieser Gruppe.
"""
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import CurrentUser, get_optional_user
from ..exceptions import AppError, Conflict, Forbidden
from ..models import User
from ..schemas import Envelope, envelope
from ..schemas.auth import IservLinkConfirmIn
from ..schemas.user import UserOut
from ..services import audit, groups as groups_service, iserv as iserv_service
from ..services import oidc
from ..services import sessions as session_service
from ..services import throttle
from ..services import settings as settings_repo
from ..services.crypto import verify_password

import logging

router = APIRouter(tags=["auth"], include_in_schema=False)
api_router = APIRouter(prefix="/api/v1/auth/iserv", tags=["auth"])

templates = Jinja2Templates(directory="app/templates")
logger = logging.getLogger(__name__)

# Wohin nach einem Fehler? Der Verknüpfungs-Weg startet im Profil, die
# Anmeldung auf der Startseite — der Fehler soll dort landen, wo die Person
# hergekommen ist.
_FEHLERZIEL = {"link": "/profil", "login": "/"}


def _redirect(ziel: str) -> RedirectResponse:
    """Weiterleitung, die das Flow-Cookie in jedem Fall abräumt.

    Ein liegengebliebenes Flow-Cookie würde beim nächsten Versuch mit einem
    veralteten ``state`` kollidieren — der zweite Anlauf schlüge dann ohne
    erkennbaren Grund fehl.
    """
    response = RedirectResponse(url=ziel, status_code=303)
    response.delete_cookie(
        iserv_service.FLOW_COOKIE, path=iserv_service.FLOW_COOKIE_PATH
    )
    return response


def _fehler(flow: str, code: str) -> RedirectResponse:
    return _redirect(f"{_FEHLERZIEL.get(flow, '/')}?iserv_error={code}")


def remember_group(response: Response, slug: str) -> None:
    """Gewählte Gruppe (Schule) im Browser merken — nur das Kürzel."""
    response.set_cookie(
        iserv_service.GROUP_COOKIE,
        slug,
        httponly=True,
        samesite="lax",
        path="/",
        max_age=iserv_service.GROUP_COOKIE_MAX_AGE,
    )


def _login_group(db: Session, request: Request, g: str):
    """Gruppe für eine Anmeldung: ``(Gruppe, Weiterleitung)``.

    Reihenfolge: ausdrückliche Wahl ``g``, dann die gemerkte Gruppe, dann —
    wenn genau eine Schule gelistet ist — diese. Bei mehreren geht es zur
    Auswahl. Ohne Gruppen bleibt beides leer (ein IServ je Instanz).
    """
    if not groups_service.enabled(db):
        return None, None
    for slug in (g, request.cookies.get(iserv_service.GROUP_COOKIE)):
        group = iserv_service.group_by_slug(db, slug)
        if group is not None and iserv_service.load_config(db, group).login_available:
            return group, None
    listed = iserv_service.listed_groups(db)
    if len(listed) == 1:
        return listed[0], None
    if listed:
        return None, RedirectResponse(url="/anmelden/schule", status_code=303)
    return None, _fehler("login", "disabled")


@router.get("/auth/iserv/start", name="iserv_start")
def iserv_start(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    flow: str = "login",
    g: str = "",
    user: Annotated[Optional[CurrentUser], Depends(get_optional_user)] = None,
):
    """Rundgang starten: PKCE erzeugen, Zustand ins Cookie, ab zu IServ."""
    flow = "link" if flow == "link" else "login"
    group = None
    if flow == "link":
        if user is None:
            # Sitzung abgelaufen, bevor der Rundgang startete.
            return _fehler("login", "session")
        # Verknüpft wird immer mit dem IServ der eigenen Gruppe — ``g`` und
        # das Cookie zählen hier nicht.
        cfg = iserv_service.config_for_user(db, user.user)
        gid = iserv_service.gid_for_user(db, user.user)
    else:
        group, weiter = _login_group(db, request, g)
        if weiter is not None:
            return weiter
        cfg = iserv_service.load_config(db, group)
        gid = iserv_service.flow_gid(db, group)

    if not cfg.login_available:
        return _fehler(flow, "disabled")

    try:
        url, state, verifier = oidc.authorization_url(
            cfg.issuer, cfg.client_id, iserv_service.redirect_uri(db, request),
            cfg.groups_scope,
        )
    except oidc.OidcError as exc:
        logger.warning("IServ-Anmeldung nicht startbar: %s", exc)
        return _fehler(flow, "unavailable")

    response = RedirectResponse(url=url, status_code=303)
    response.set_cookie(
        iserv_service.FLOW_COOKIE,
        iserv_service.pack(
            {
                "state": state,
                "verifier": verifier,
                "flow": flow,
                "uid": user.id if user is not None else None,
                "gid": gid,
            }
        ),
        httponly=True,
        samesite="lax",
        path=iserv_service.FLOW_COOKIE_PATH,
        max_age=iserv_service.COOKIE_TTL_SECONDS,
    )
    if group is not None:
        remember_group(response, group.slug)
    return response


@router.get("/auth/iserv/callback", name="iserv_callback")
def iserv_callback(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    code: str = "",
    state: str = "",
    error: str = "",
    error_description: str = "",
    user: Annotated[Optional[CurrentUser], Depends(get_optional_user)] = None,
):
    """Rückkehr von IServ — die Entscheidungskette aus ADR 0003 §2.3."""
    # Nur die Gesamtzahl je Adresse: Hier lässt sich nichts erraten, und ein
    # ganzes Kollegium kommt von einer Adresse.
    throttle.hit_total(db, "limit_iserv_ip", throttle.client_ip(request))
    daten = iserv_service.unpack(request.cookies.get(iserv_service.FLOW_COOKIE))
    flow = (daten or {}).get("flow", "login")

    if daten is None:
        return _fehler("login", "state")
    # Gruppe des IServ, über den die Person kam. Fehlversuche bekommen sie
    # im Audit — so sieht der Admin der Gruppe, dass jemand vor der Tür stand.
    gid = daten.get("gid")
    gueltig, group = iserv_service.group_of_gid(db, gid)
    if not gueltig:
        return _fehler(flow, "state")
    gid = iserv_service.flow_gid(db, group)
    if error:
        if iserv_service.is_client_denial(error_description):
            # IServ lässt dieses Konto nicht an den Client (Rolle/Gruppe dort
            # nicht freigegeben). Wer es war, erfährt die App nicht — der
            # Eintrag zeigt dem Admin aber, dass jemand vor der Tür stand.
            logger.warning("IServ verweigert den Client für ein Konto (%s).", error[:40])
            audit.write(
                db,
                action="login.failed",
                payload={"reason": "iserv_client_denied", "flow": flow},
                request=request,
                group_id=gid,
            )
            db.commit()
            return _fehler(flow, "client_denied")
        if iserv_service.is_scope_rejection(error, error_description):
            # Der IServ-Client hat einen angeforderten Scope nicht — meist den
            # für die Gruppen (alt/neu, Einstellung ``iserv_groups_scope``).
            logger.warning(
                "IServ lehnt einen Scope ab (%s): %s", error[:40], error_description[:200]
            )
            audit.write(
                db,
                action="login.failed",
                payload={"reason": "iserv_scope_rejected", "flow": flow},
                request=request,
                group_id=gid,
            )
            db.commit()
            return _fehler(flow, "scope")
        # Abbruch durch die Person selbst.
        return _fehler(flow, "denied")
    if not code or not state or state != daten.get("state"):
        return _fehler(flow, "state")

    cfg = iserv_service.load_config(db, group)
    if not cfg.login_available:
        return _fehler(flow, "disabled")

    try:
        claims = oidc.exchange_code(
            issuer=cfg.issuer,
            client_id=cfg.client_id,
            client_secret=cfg.client_secret,
            redirect_uri=iserv_service.redirect_uri(db, request),
            code=code,
            verifier=daten.get("verifier", ""),
        )
    except oidc.OidcError as exc:
        logger.warning("IServ-Anmeldung fehlgeschlagen: %s", exc)
        audit.write(
            db,
            action="login.failed",
            payload={"reason": "iserv_token"},
            request=request,
            group_id=gid,
        )
        db.commit()
        return _fehler(flow, "token")

    uuid = oidc.subject_of(claims)
    if not uuid:
        logger.warning(
            "IServ liefert keine Kennung. Gelieferte Claims: %s",
            oidc.claim_keys(claims),
        )
        return _fehler(flow, "token")

    if flow == "link":
        return _verknuepfen(request, db, user, uuid, gid)
    return _anmelden(request, db, cfg, claims, uuid, gid)


def _verknuepfen(
    request: Request, db: Session, user: CurrentUser | None, uuid: str, gid: int | None
) -> RedirectResponse:
    """Weg 2: Die angemeldete Person bindet ihr IServ-Konto an ihr Konto."""
    if user is None:
        return _fehler("login", "session")
    if iserv_service.gid_for_user(db, user.user) != gid:
        # Zwischen Start und Rückkehr in eine andere Gruppe gehängt: Die
        # Antwort stammt vom IServ der alten Gruppe.
        return _fehler("link", "state")

    if iserv_service.uuid_taken_by_other(db, uuid, user.id, gid):
        audit.write(
            db,
            action="user.iserv.link_failed",
            actor_user_id=user.id,
            target_type="user",
            target_id=user.id,
            payload={"reason": "already_linked"},
            request=request,
        )
        db.commit()
        return _fehler("link", "already_linked")

    iserv_service.link(user.user, uuid)
    iserv_service.touch_login(user.user)
    audit.write(
        db,
        action="user.iserv.linked",
        actor_user_id=user.id,
        target_type="user",
        target_id=user.id,
        payload={"via": "profil"},
        request=request,
    )
    db.commit()
    return _redirect("/profil?iserv=ok")


def _anmelden(
    request: Request, db: Session, cfg, claims: dict, uuid: str, gid: int | None
) -> RedirectResponse:
    """Wege 3 und 4: anmelden, bestätigen lassen oder Konto anlegen."""
    ergebnis = iserv_service.resolve_login(db, claims, cfg, gid)

    if ergebnis.status == iserv_service.NEEDS_PASSWORD and ergebnis.user is not None:
        # Konto vorhanden, aber noch nicht verknüpft: einmalig das bisherige
        # Passwort bestätigen lassen. Automatisch zu verbinden hieße, dass
        # ein IServ-Konto mit passender E-Mail fremde Konten übernimmt.
        response = _redirect("/auth/iserv/verknuepfen")
        response.set_cookie(
            iserv_service.PENDING_COOKIE,
            iserv_service.pack({"uuid": uuid, "uid": ergebnis.user.id, "gid": gid}),
            httponly=True,
            samesite="lax",
            path=iserv_service.PENDING_COOKIE_PATH,
            max_age=iserv_service.COOKIE_TTL_SECONDS,
        )
        return response

    if ergebnis.status in (iserv_service.OK, iserv_service.PROVISIONED):
        konto = ergebnis.user
        assert konto is not None
        if ergebnis.status == iserv_service.PROVISIONED:
            audit.write(
                db,
                action="user.iserv.self_provisioned",
                actor_user_id=konto.id,
                target_type="user",
                target_id=konto.id,
                payload={"email": konto.email, "role": konto.role},
                request=request,
            )
        iserv_service.touch_login(konto)
        token = session_service.create(db, konto, request)
        audit.write(
            db,
            action="login.success",
            actor_user_id=konto.id,
            payload={"method": "iserv"},
            request=request,
        )
        db.commit()
        response = _redirect("/dashboard")
        session_service.set_cookie(response, token)
        return response

    # Alle verbleibenden Fälle sind Ablehnungen.
    gruende = {
        iserv_service.INACTIVE: ("iserv_inactive", "inactive"),
        iserv_service.NOT_LINKED: ("iserv_not_linked", "not_linked"),
        iserv_service.NO_TEACHER_ROLE: ("iserv_no_teacher_role", "no_teacher_role"),
        iserv_service.NO_EMAIL: ("iserv_no_email", "no_email"),
        iserv_service.OTHER_GROUP: ("iserv_other_group", "other_group"),
        iserv_service.GROUP_FULL: ("iserv_group_full", "group_full"),
    }
    grund, code = gruende.get(ergebnis.status, ("iserv_unknown", "token"))
    if ergebnis.status == iserv_service.NO_TEACHER_ROLE:
        # Häufigste Ursache ist ein fehlender Scope, nicht eine fehlende
        # Rolle. Die Claim-*Namen* zeigen das, ohne Personenbezug zu loggen.
        logger.warning(
            "IServ-Anmeldung ohne Lehrkraft-Kennzeichen. Gelieferte Claims: %s",
            oidc.claim_keys(claims),
        )
    audit.write(
        db, action="login.failed", payload={"reason": grund}, request=request, group_id=gid
    )
    db.commit()
    return _fehler("login", code)


@router.get("/auth/iserv/verknuepfen", response_class=HTMLResponse)
def iserv_link_form(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Zwischenseite: bisheriges Passwort bestätigen, dann verknüpfen."""
    daten = iserv_service.unpack(request.cookies.get(iserv_service.PENDING_COOKIE))
    if daten is None:
        return RedirectResponse(url="/?iserv_error=state", status_code=303)

    konto = db.get(User, int(daten.get("uid", 0)))
    if konto is None or konto.deleted_at is not None:
        return RedirectResponse(url="/?iserv_error=not_linked", status_code=303)

    return templates.TemplateResponse(
        "auth/iserv_link.html",
        {
            "request": request,
            "settings": get_settings(),
            "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare"),
            "theme_color": settings_repo.get_scalar(db, "theme_color", "#0d6efd"),
            "csrf_token": request.cookies.get("csrftoken", ""),
            "konto": konto,
        },
    )


@api_router.post("/link-confirm", response_model=Envelope[UserOut])
def iserv_link_confirm(
    request: Request,
    payload: IservLinkConfirmIn,
    response: Response,
    db: Annotated[Session, Depends(get_db)],
):
    """Verknüpfung bestätigen und in einem Zug anmelden.

    Doppelt autorisiert wie der Weg über das Profil: Wer hier ankommt, hat
    sich gerade bei IServ ausgewiesen **und** kennt das bisherige Passwort.
    """
    daten = iserv_service.unpack(request.cookies.get(iserv_service.PENDING_COOKIE))
    if daten is None:
        raise AppError(
            410,
            "ISERV_STATE_INVALID",
            "Die Bestätigung ist abgelaufen. Bitte die Anmeldung über IServ "
            "neu starten.",
        )

    konto = db.get(User, int(daten.get("uid", 0)))
    uuid = str(daten.get("uuid", ""))
    gid = daten.get("gid")
    if konto is None or konto.deleted_at is not None or not uuid:
        raise AppError(
            410, "ISERV_STATE_INVALID", "Das Konto ist nicht mehr verfügbar."
        )
    gueltig, group = iserv_service.group_of_gid(db, gid)
    gid = iserv_service.flow_gid(db, group)
    if not gueltig or not iserv_service.in_realm(db, konto, gid):
        # Gruppen umgeschaltet oder Konto umgehängt, während die Seite offen war.
        raise AppError(
            410,
            "ISERV_STATE_INVALID",
            "Die Bestätigung ist abgelaufen. Bitte die Anmeldung über IServ "
            "neu starten.",
        )
    if not konto.is_active:
        raise Forbidden("Dieses Konto ist deaktiviert. Bitte an die Administration wenden.")
    if konto.password_hash is None:
        raise Conflict(
            "ISERV_LINK_NO_PASSWORD",
            "Für dieses Konto ist noch kein Passwort gesetzt. Bitte zuerst die "
            "Einladung per E-Mail annehmen.",
        )
    # Falsche Passwörter zählen wie bei der Anmeldung, auf denselben Zähler.
    ip = throttle.client_ip(request)
    account = (konto.email or f"#{konto.id}").lower()[:254]
    throttle.check_fails(db, "limit_login_fail", ip, account, wide=account)
    if not verify_password(payload.password, konto.password_hash):
        audit.write(
            db,
            action="login.failed",
            payload={"reason": "iserv_link_password"},
            request=request,
            group_id=gid,
        )
        db.commit()
        throttle.note_fail(db, "limit_login_fail", ip, account, wide=account)
        raise AppError(
            401, "ISERV_LINK_PASSWORD_WRONG", "Das Passwort ist falsch."
        )
    if iserv_service.uuid_taken_by_other(db, uuid, konto.id, gid):
        raise Conflict(
            "ISERV_ALREADY_LINKED",
            "Dieses IServ-Konto ist bereits mit einem anderen Konto verknüpft. "
            "Bitte dort zuerst die Verknüpfung lösen.",
        )

    iserv_service.link(konto, uuid)
    iserv_service.touch_login(konto)
    token = session_service.create(db, konto, request)
    audit.write(
        db,
        action="user.iserv.linked",
        actor_user_id=konto.id,
        target_type="user",
        target_id=konto.id,
        payload={"via": "email_match"},
        request=request,
    )
    audit.write(
        db,
        action="login.success",
        actor_user_id=konto.id,
        payload={"method": "iserv"},
        request=request,
    )
    db.commit()

    session_service.set_cookie(response, token)
    response.delete_cookie(
        iserv_service.PENDING_COOKIE, path=iserv_service.PENDING_COOKIE_PATH
    )
    return envelope(UserOut.model_validate(konto))
