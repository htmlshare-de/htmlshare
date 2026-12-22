"""HTML-Routen (Cookie-only). Rendert Login, Wizard, Dashboard (Stub für Block 5)."""
from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
)
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..deps import (
    CurrentUser,
    get_expired_user_optional,
    get_optional_user,
    require_admin,
    require_admin_role,
    require_permission,
)
from ..exceptions import AppError, NotFound
from ..models import Group, User
from .. import doctor as doctor_svc
from ..services import admin_nav as admin_nav_svc
from ..services import admin_overview as admin_overview_svc
from ..services import account_expiry as account_expiry_svc
from ..services import api_tokens as api_tokens_svc
from ..services import backups as backups_svc
from ..services import branding as branding_svc
from ..services import group_lock as group_lock_svc
from ..services import groups as groups_svc
from ..services import help as help_svc
from ..services import iserv as iserv_svc
from ..services import landing as landing_svc
from ..services import ki_prompt as ki_prompt_svc
from ..services import knowledge as knowledge_svc
from .. import version as version_info
from ..services import localtime
from ..services import user_purge as user_purge_svc
from ..services import api_tokens as api_tokens_svc
from ..services import mcp_tools as mcp_svc
from ..services import oauth as oauth_svc
from ..services import hosts as hosts_svc
from ..services import legal
from ..services import mail as mail_svc
from ..services import mfa as mfa_svc
from ..services import permissions as permissions_svc
from ..services import previews as previews_svc
from ..services import privacy_check as privacy_check_svc
from ..services import reminders as reminders_svc
from ..services import reports as reports_svc
from ..services import responses as responses_svc
from ..services import scorm as scorm_svc
from ..services import video as video_svc
from ..services import video_jobs as video_jobs_svc
from ..services import youtube as youtube_svc
from ..services import sessions as session_svc
from ..services import storage as storage_svc
from ..services import settings as settings_repo
from ..services import signup as signup_svc
from ..services import tour as tour_svc
from ..services import updates as updates_svc
from ..services import transfers as transfers_svc, visibility

router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory="app/templates")


def _ctx(
    request: Request,
    db: Session,
    user: User | None = None,
    *,
    suppress_terms_modal: bool = False,
) -> dict:
    """Gemeinsame Template-Kontext-Variablen — Branding, Settings, CSRF-Token.

    Wenn ein ``user`` übergeben und das Modal nicht unterdrückt ist, wird
    ``terms_modal_required`` und der zugehörige Text in den Kontext
    gehängt — ``base.html`` zeigt dann das Modal-Partial.
    """
    from datetime import datetime, timezone

    pages_host = settings_repo.get_scalar(db, "pages_host", "")
    ctx: dict = {
        "request": request,
        "settings": get_settings(),
        "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare"),
        "theme_color": settings_repo.get_scalar(db, "theme_color", "#0d6efd"),
        "share_host": settings_repo.get_scalar(db, "share_host", ""),
        "pages_host": pages_host,
        "pages_base": f"https://{pages_host}" if pages_host else "",
        "setup_complete": settings_repo.is_setup_complete(db),
        "csrf_token": request.cookies.get("csrftoken", ""),
        # Postkorb-Eintrag in der Navigation + Senden-Aktionen im Dashboard
        "transfers_enabled": transfers_svc.is_enabled(db),
        # API-Tokens: Navigation, Dashboard-Karte, /einstellungen
        "api_tokens_enabled": api_tokens_svc.is_enabled(db),
        # MCP-Endpunkt: Kasten „Mit KI-Assistenten verbinden“ auf /einstellungen
        "mcp_enabled": mcp_svc.is_enabled(db),
        # SCORM-Pakete: eigener Knopf im Dashboard, Hinweis in der Dropzone
        "scorm_enabled": scorm_svc.is_enabled(db),
        "scorm_max_mb": scorm_svc.max_upload_bytes(db) // (1024 * 1024),
        # Videos als eigene Seiten: .mp4 in der Ablage, „Einbettcode kopieren“
        "video_enabled": video_svc.is_enabled(db),
        "video_max_mb": video_svc.max_upload_bytes(db) // (1024 * 1024),
        # Hilfe-Menü in _nav.html: „Was ist neu?“ nur, wenn es Neues gibt.
        "tour_version": tour_svc.TOUR_VERSION,
        # Impressum/Datenschutz (ADR 0006): Links nur bei gefülltem Text.
        "has_imprint": bool(landing_svc.legal_text(db, "imprint_text")),
        "has_privacy": bool(landing_svc.legal_text(db, "privacy_text")),
        # Hilfe-Menü: „Quellcode (AGPL)“ (AGPL §13), leer = kein Eintrag.
        "source_url": settings_repo.source_url(db),
    }

    # Wartungs-Banner: nur einblenden, wenn Text gesetzt und `start <= now <= end`.
    banner_text = settings_repo.get_scalar(db, "maintenance_banner_text", "") or ""
    if banner_text.strip():
        start_raw = settings_repo.get_scalar(db, "maintenance_banner_start", "")
        end_raw = settings_repo.get_scalar(db, "maintenance_banner_end", "")
        try:
            start_at = datetime.fromisoformat(start_raw) if start_raw else None
            end_at = datetime.fromisoformat(end_raw) if end_raw else None
        except ValueError:
            start_at, end_at = None, None
        if start_at and start_at.tzinfo is None:
            start_at = start_at.replace(tzinfo=timezone.utc)
        if end_at and end_at.tzinfo is None:
            end_at = end_at.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        if start_at and end_at and start_at <= now <= end_at:
            ctx["maintenance_banner_active"] = True
            ctx["maintenance_banner_text"] = banner_text.strip()
    # Rechte (ADR 0009): ``can("…")``
    # für Navigation und Knöpfe; Funktions-Schalter zusätzlich je Konto.
    perm_set: set[str] = set()
    visible: set[str] = set()
    if user is not None and group_lock_svc.blocks_writes(db, user):
        # Band „Lesemodus“ in base.html
        ctx["group_locked"] = group_lock_svc.mode(db, user.group_id)
    if user is not None:
        perm_set = permissions_svc.effective(db, user)
        for flag, key in (
            ("transfers_enabled", "feature.transfers"),
            ("api_tokens_enabled", "tokens.create"),
            ("mcp_enabled", "tokens.mcp"),
            ("scorm_enabled", "feature.scorm"),
            ("video_enabled", "feature.video"),
        ):
            ctx[flag] = bool(ctx[flag]) and key in perm_set
        # Standard- und Expertenmodus: ``show("ui.…")``
        # ist die Anzeige, ``can("…")`` das Recht. Server-Prüfungen bleiben
        # bei ``can`` und den Abhängigkeiten.
        visible = permissions_svc.visible_items(db, user)
    ctx["perms"] = perm_set
    # Zähler „Meldungen“ im Menü: Freigaben mit offenen Meldungen.
    if user is not None and "admin.reports" in perm_set:
        gid = None
        if groups_svc.enabled(db) and not groups_svc.can_see_all(db, user):
            gid = user.group_id if user.group_id is not None else groups_svc.NO_GROUP
        ctx["reports_open"] = reports_svc.open_count(db, gid)
    ctx["can"] = lambda key: key in perm_set
    ctx["ui_mode"] = permissions_svc.user_ui_mode(user) if user is not None else "expert"
    ctx["ui_visible"] = visible
    ctx["show"] = lambda key: key in visible
    if user is not None:
        ctx.update(_ui_flags(db, user, ctx, visible))
    ctx["role_labels"] = permissions_svc.ROLE_LABELS
    ctx.update(_groups_ctx(db, user))
    # Admin-Menü und Startseite /admin: dieselbe Gliederung (services/admin_nav.py).
    ctx["admin_sections"] = []
    if user is not None and permissions_svc.is_staff(user.role):
        ctx["admin_sections"] = admin_nav_svc.sections(
            perm_set,
            groups_on=ctx["groups_enabled"],
            instance_wide=ctx["instance_wide"],
            updates_on=updates_svc.is_enabled(db),
        )
    # Rote Markierung „Sicherung abholen“ in der Navigation:
    # fertige automatische Sicherung, noch nicht heruntergeladen.
    ctx["backup_pickup"] = backups_svc.unfetched_backup(db, user) is not None
    # Rotes Banner „Dein Konto läuft am … ab“ im Vorlauf.
    ctx["account_expiry"] = account_expiry_svc.banner(db, user)
    if user is not None and not suppress_terms_modal:
        state = legal.get_current_terms(db)
        db.commit()  # Lazy-Seed-Persistenz
        if legal.needs_acceptance(user, state):
            ctx["terms_modal_required"] = True
            ctx["terms_modal_text"] = state.text
            ctx["terms_modal_version"] = state.version
    return ctx


def _groups_ctx(db: Session, user: User | None) -> dict:
    """Gruppen (ADR 0010) für die Vorlagen.

    ``groups_can_all``: das Konto sieht alle Gruppen (Filter, Auswahl);
    ``groups_list`` ist dann gefüllt. Ohne Gruppen ist alles leer.
    """
    out: dict = {
        "groups_enabled": False,
        "groups_can_all": False,
        "own_group_id": None,
        "own_group_name": None,
        "groups_list": [],
        # Instanzweites (Nutzungsbedingungen, Banner) darf das Konto ändern.
        "instance_wide": True,
    }
    if user is None or not groups_svc.enabled(db):
        return out
    out["groups_enabled"] = True
    out["instance_wide"] = groups_svc.can_see_all(db, user)
    out["own_group_id"] = user.group_id
    out["own_group_name"] = groups_svc.name_of(db, user.group_id)
    if permissions_svc.is_staff(user.role) and groups_svc.can_see_all(db, user):
        out["groups_can_all"] = True
        out["groups_list"] = groups_svc.listing(db, None)
    return out


def _ui_flags(db: Session, user: User, ctx: dict, visible: set[str]) -> dict:
    """Abgeleitete Anzeige-Schalter für Navigation und Dashboard.

    ``transfers_enabled`` usw. bleiben das Recht samt Instanz-Schalter
    (Postkorb-Seite, Eingang). Die Anzeige-Varianten hängen zusätzlich am
    Modus. Vorhandenes bleibt sichtbar („Immer sichtbar“): ein
    wartender Postkorb-Eingang, vorhandene Tokens oder Partner-Verbindungen.
    """
    flags: dict = {
        "transfers_send": "ui.transfers_send" in visible,
        "nav_postkorb": bool(ctx["transfers_enabled"]),
        "nav_api_tokens": bool(ctx["api_tokens_enabled"]),
        "scorm_upload": "ui.scorm_upload" in visible,
        "video_upload": "ui.video_upload" in visible,
        # Video-Umwandlung (ADR 0013): .mov/.m4v/.mp4
        # gehen dann über /api/v1/video-jobs mit Dialog und Streifen.
        "video_convert": (
            "ui.video_upload" in visible and "ui.video_convert" in visible
            and video_jobs_svc.allowed(db, user)
        ),
        # YouTube-Seiten (services/youtube.py): Knopf „YouTube“ und Dialog.
        "youtube_create": "ui.youtube" in visible and youtube_svc.allowed(db, user),
    }
    # Mein Wissen (ADR 0015): Eintrag im Menü des Kontos, Zähler bei Vorschlägen.
    flags["nav_knowledge"] = "ui.knowledge" in visible
    flags["knowledge_pending"] = (
        knowledge_svc.pending_count(db, user.id)
        if flags["nav_knowledge"] and user.knowledge_enabled else 0
    )
    # Bereich „Vorlagen“ im Dashboard und „Als Vorlage verwenden“: nur, wenn
    # Mein Wissen für dieses Konto an ist (sonst lehnt die API ab).
    flags["templates_area"] = bool(flags["nav_knowledge"] and user.knowledge_enabled)
    # Offline-Kopie (ADR 0014): Menüpunkte an YouTube-Kacheln und im Dialog.
    flags["youtube_offline"] = flags["youtube_create"] and youtube_svc.offline_permitted(db, user)
    if ctx["transfers_enabled"] and not flags["transfers_send"]:
        flags["nav_postkorb"] = transfers_svc.pending_count(db, user.id) > 0
    # „KI & Verbindungen“: die KI-Karte zählt nur, wenn MCP für das Konto an
    # ist — sonst wäre die Seite im Standardmodus leer.
    shown = {"ui.tokens", "ui.partner"} & visible
    if "ui.mcp" in visible and ctx["mcp_enabled"]:
        shown.add("ui.mcp")
    if not shown:
        flags["nav_api_tokens"] = _has_api_connections(db, user)
    return flags


# Kurznamen für den Hinweis im Standardmodus, wichtigste zuerst.
_UI_HINT_NAMES = (
    ("ui.tags", "Tags"),
    ("ui.stats", "Statistik"),
    ("ui.transfers_send", "Postkorb"),
    ("ui.scorm_upload", "SCORM"),
    ("ui.youtube", "YouTube"),
    ("ui.export_import", "Export"),
    ("ui.github", "GitHub"),
    ("ui.responses", "Eingaben speichern"),
    ("ui.custom_slug", "eigene Adressen"),
    ("ui.mcp", "KI-Assistenten"),
    ("ui.tokens", "API-Tokens"),
    ("ui.partner", "Partner-Apps"),
    ("ui.folders", "Ordner"),
    ("ui.shares", "Freigaben"),
    ("ui.backups", "Sicherung"),
    ("ui.ki_prompt", "KI-Prompt"),
    ("ui.previews", "Vorschaubilder"),
    ("ui.links", "Linksammlung"),
    ("ui.knowledge", "Mein Wissen"),
)


def _ui_names(keys: set[str], limit: int = 4) -> str:
    """„Tags, Statistik, Postkorb und SCORM“ aus Anzeige-Punkten."""
    names = [name for key, name in _UI_HINT_NAMES if key in keys][:limit]
    if len(names) < 2:
        return "".join(names)
    return ", ".join(names[:-1]) + " und " + names[-1]


def _ui_hidden_hint(db: Session, user: User, ctx: dict) -> str:
    """Was erst der Expertenmodus zeigt (Hinweis im Dashboard)."""
    if ctx["ui_mode"] != "standard":
        return ""
    extra = permissions_svc.visible_items(db, user, mode="expert") - ctx["ui_visible"]
    return _ui_names(extra)


def _has_api_connections(db: Session, user: User) -> bool:
    """Gibt es schon Tokens oder Partner-Verbindungen (auch offene Anfragen)?"""
    from datetime import datetime, timezone

    from sqlalchemy import or_, select

    from ..models import ApiToken, PartnerLink

    now = datetime.now(timezone.utc)
    token = db.execute(
        select(ApiToken.id)
        .where(
            ApiToken.user_id == user.id,
            ApiToken.revoked_at.is_(None),
            or_(ApiToken.expires_at.is_(None), ApiToken.expires_at > now),
        )
        .limit(1)
    ).first()
    if token is not None:
        return True
    conds = [(PartnerLink.user_id == user.id) & (PartnerLink.status == "confirmed")]
    if user.email:
        conds.append(
            (PartnerLink.status == "pending")
            & (PartnerLink.proposed_email == user.email.strip().lower())
        )
    return db.execute(select(PartnerLink.id).where(or_(*conds)).limit(1)).first() is not None


@router.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
    expired: Annotated[CurrentUser | None, Depends(get_expired_user_optional)] = None,
):
    """Infoseite bzw. Login-Seite oder Redirect zum Wizard/Dashboard.

    Mit Hinweis-Parametern (z. B. logged_out, iserv_error) immer die
    Anmeldeseite — die Meldung gehört dorthin, nicht unter die Infoseite.
    """
    if not settings_repo.is_setup_complete(db):
        return RedirectResponse(url="/setup", status_code=303)
    if user is not None:
        return RedirectResponse(url="/dashboard", status_code=303)
    # Abgelaufenes Konto: Jede Seite der App leitet ohne gültige Anmeldung
    # hierher — von hier geht es zur Abschiedsseite mit der Sicherung.
    if expired is not None:
        return RedirectResponse(url=account_expiry_svc.EXPIRED_PATH, status_code=303)
    if not request.query_params:
        url = landing_svc.landing_url(db)
        if url:
            return templates.TemplateResponse(
                "landing.html",
                {
                    **_ctx(request, db),
                    "landing_url": url,
                    "signup_enabled": signup_svc.enabled(db),
                    # Knopf „Hilfe“ im Kopf, nur bei öffentlicher Hilfe
                    "help_public_active": help_svc.public_active(db),
                },
            )
    return _login_page(request, db)


@router.get("/anmelden", response_class=HTMLResponse)
def anmelden(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
    expired: Annotated[CurrentUser | None, Depends(get_expired_user_optional)] = None,
):
    """Anmeldeseite — immer erreichbar, auch wenn "/" die Infoseite zeigt."""
    if not settings_repo.is_setup_complete(db):
        return RedirectResponse(url="/setup", status_code=303)
    if user is not None:
        return RedirectResponse(url="/dashboard", status_code=303)
    if expired is not None:
        return RedirectResponse(url=account_expiry_svc.EXPIRED_PATH, status_code=303)
    return _login_page(request, db)


def _legal_page(request: Request, db: Session, key: str, title: str):
    text = landing_svc.legal_text(db, key)
    if not text:
        return HTMLResponse("Nicht gefunden.", status_code=404)
    return templates.TemplateResponse(
        "legal_page.html", {**_ctx(request, db), "legal_title": title, "legal_text": text}
    )


@router.get("/impressum", response_class=HTMLResponse)
def impressum(request: Request, db: Annotated[Session, Depends(get_db)]):
    return _legal_page(request, db, "imprint_text", "Impressum")


@router.get("/datenschutz", response_class=HTMLResponse)
def datenschutz(request: Request, db: Annotated[Session, Depends(get_db)]):
    return _legal_page(request, db, "privacy_text", "Datenschutz")


@router.get("/g/{slug}", include_in_schema=False)
def group_entry(slug: str, db: Annotated[Session, Depends(get_db)]):
    """Anmeldeadresse einer Gruppe: Schule merken, weiter zur Anmeldung.

    Ein unbekanntes Kürzel führt genauso zur Anmeldeseite — ohne Hinweis
    darauf, welche Gruppen es gibt (ADR 0010).
    """
    from .auth_iserv import remember_group

    response = RedirectResponse(url="/anmelden", status_code=303)
    group = iserv_svc.group_by_slug(db, slug)
    if group is not None:
        remember_group(response, group.slug)
    return response


@router.get("/anmelden/schule", response_class=HTMLResponse)
def anmelden_schule(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Auswahl „Schule wählen“ für die Anmeldung über IServ.

    Zeigt nur Gruppen, die der Superadmin dafür freigegeben hat und deren
    IServ eingeschaltet ist. Gruppen ohne IServ (z. B. Fortbildungen)
    erscheinen nie.
    """
    if not settings_repo.is_setup_complete(db):
        return RedirectResponse(url="/setup", status_code=303)
    if user is not None:
        return RedirectResponse(url="/dashboard", status_code=303)
    listed = iserv_svc.listed_groups(db)
    if not listed:
        return RedirectResponse(url="/anmelden", status_code=303)
    return templates.TemplateResponse(
        "auth/schule.html",
        {**_ctx(request, db), "schulen": [{"name": g.name, "slug": g.slug} for g in listed]},
    )


def _login_page(request: Request, db: Session) -> HTMLResponse:
    # Gemerkte Gruppe (Cookie von ``/g/<kürzel>`` oder der Auswahl): Sie
    # bestimmt, welcher IServ hinter dem Knopf steht und wen ein
    # Ablehnungstext als Ansprechperson nennt.
    slug = request.cookies.get(iserv_svc.GROUP_COOKIE)
    wahl = iserv_svc.login_choice(db, slug)
    return templates.TemplateResponse(
        "auth/login.html",
        {
            **_ctx(request, db),
            "iserv_group_name": wahl["group"].name if wahl["group"] is not None else None,
            "iserv_can_switch": wahl["can_switch"],
            "reset_ok": "reset" in request.query_params,
            "logged_out_reason": request.query_params.get("logged_out"),
            # Der IServ-Knopf erscheint nur, wenn die Anbindung eingeschaltet
            # UND vollständig konfiguriert ist (ADR 0003).
            "iserv_available": wahl["available"],
            "iserv_error": request.query_params.get("iserv_error"),
            "admin_contact": iserv_svc.admin_contact(db, iserv_svc.group_by_slug(db, slug)),
            "signup_enabled": signup_svc.enabled(db),
            # Verweis „Hilfe“ im Fuß, nur bei öffentlicher Hilfe
            "help_public_active": help_svc.public_active(db),
            # Anmeldung, um danach eine App zu verbinden (routers/oauth.py)
            "oauth_pending": "oauth" in request.query_params,
        },
    )


@router.get("/setup", response_class=HTMLResponse)
def setup_page(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    """Wizard-Hauptseite. JS/htmx steuert die Schritte."""
    if settings_repo.is_setup_complete(db):
        return RedirectResponse(url="/dashboard", status_code=303)
    # Vorbelegung der App-Subdomain: was schon gespeichert ist, sonst der
    # Host, unter dem der Wizard läuft. Nie eine feste Instanz-Adresse —
    # dieselbe Codebasis läuft unter mehreren Domains.
    ctx = _ctx(request, db)
    ctx["wizard_share_host"] = ctx["share_host"] or hosts_svc.suggested_share_host(request)
    return templates.TemplateResponse("setup/wizard.html", ctx)


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Hauptansicht — Ordnerbaum + Page-Kacheln + Upload + Sidebar-Block "Freigaben"."""
    if not settings_repo.is_setup_complete(db):
        return RedirectResponse(url="/setup", status_code=303)
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    # OAuth (ADR 0007, Phase 2): Wer zum Verbinden einer App angemeldet
    # wurde, landet nach jedem Anmeldeweg (Passwort, IServ, Verknüpfung)
    # hier — und geht zurück zur Einwilligung.
    resume = oauth_svc.unpack(request.cookies.get(oauth_svc.RESUME_COOKIE))
    if resume and isinstance(resume.get("q"), str) and user.auth_method == "session":
        back = RedirectResponse(url="/oauth/authorize?" + resume["q"], status_code=303)
        back.delete_cookie(oauth_svc.RESUME_COOKIE, path="/")
        return back
    from datetime import datetime, timezone
    expiring_soon = visibility.get_expiring_soon(db, user.id, days=14, limit=5)
    expiring_tokens = api_tokens_svc.get_expiring_soon(db, user.id, days=14, limit=5)
    ctx = _ctx(request, db, user.user)
    response = templates.TemplateResponse(
        "dashboard.html",
        {
            **ctx,
            "user": user.user,
            "expiring_soon": expiring_soon,
            "expiring_tokens": expiring_tokens,
            "now_utc_for_sidebar": datetime.now(timezone.utc),
            # Papierkorb-Frist für Banner und Rückfragen (einstellbar).
            "trash_days": user_purge_svc.trash_days(db),
            # Sortier-Präferenz (NULL -> Default im Frontend = 'title_asc').
            "dashboard_sort": user.user.dashboard_sort or "title_asc",
            "sidebar_collapsed": bool(user.user.sidebar_collapsed),
            # Balken „Speicher“ in der Seitenleiste → window.STORAGE
            #; danach /api/v1/me/storage.
            "storage_bar": storage_svc.usage_bar(
                storage_svc.storage_used_bytes(db, user.id),
                storage_svc.effective_quota_mb(db, user.user) * 1024 * 1024,
            ),
            # Kachelbilder: Wahl der Person + ob die Instanz automatische
            # Vorschauen erzeugt (services/previews.py).
            "show_previews": bool(user.user.show_previews),
            "previews_enabled": previews_svc.enabled() and ctx["show"]("ui.previews"),
            # „Eingaben speichern“ im Freigaben-Manager (services/responses.py).
            # Recht, Schalter und Modus; eine Freigabe mit Eingaben zeigt die
            # Auswahl trotzdem (_share_manager.html).
            "responses_enabled": ctx["show"]("ui.responses"),
            # Standard- und Expertenmodus → window.UI (dashboard.js)
            "ui_config": {
                "mode": ctx["ui_mode"],
                "show": sorted(ctx["ui_visible"]),
            },
            # Hinweis im Standardmodus: was der Expertenmodus zusätzlich zeigt.
            "ui_hidden_hint": _ui_hidden_hint(db, user.user, ctx),
            # Video-Umwandlung → window.VIDEO_CONVERT und window.VIDEO_JOBS
            # (Streifen „Videos in Arbeit“ steht nach dem Anmelden sofort).
            "video_convert_config": {
                "enabled": bool(ctx.get("video_convert")),
                "max_input_mb": video_jobs_svc.max_input_bytes(db) // (1024 * 1024),
                "max_minutes": video_jobs_svc.max_seconds(db) // 60,
                "max_mb": ctx["video_max_mb"],
            },
            "video_jobs_initial": [
                video_jobs_svc.view(db, j) for j in video_jobs_svc.list_own(db, user.user)
            ],
            # Geführter Rundgang (services/tour.py) → window.TOUR
            "tour_config": tour_svc.client_config(
                user.user.tour_seen_version,
                transfers_enabled=ctx["transfers_enabled"],
                previews_enabled=previews_svc.enabled(),
                terms_pending=bool(ctx.get("terms_modal_required")),
                ui_visible=ctx["ui_visible"],
                **tour_svc.features_from_db(db, user.user),
            ),
        },
    )
    # Konten ohne Zugangsdaten: Cookie-Laufzeit mit der gleitend verlängerten
    # Sitzung mitziehen (ADR 0006) — sonst verfällt das Cookie nach 30 Tagen
    # trotz Nutzung.
    if user.user.is_credentialless and user.auth_method == "session":
        token = request.cookies.get(session_svc.COOKIE_NAME)
        if token:
            session_svc.set_cookie(response, token, user.user)
    return response


@router.get("/hilfe", response_class=HTMLResponse)
def hilfe(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Rundgang als Text — aus derselben Schrittliste wie der Rundgang selbst."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    ctx = _ctx(request, db, user.user)
    previews_enabled = previews_svc.enabled()
    # Die Anleitung beschreibt alles, wofür das Konto das Recht hat. Was erst
    # im Expertenmodus erscheint, bekommt im Template den Zusatz
    # „im Expertenmodus“ (``show`` = aktuelle Anzeige).
    expert_visible = permissions_svc.visible_items(db, user.user, mode="expert")
    steps = [
        s
        for s in tour_svc.steps_for(
            transfers_enabled=ctx["transfers_enabled"],
            previews_enabled=previews_enabled,
            ui_visible=expert_visible,
            **tour_svc.features_from_db(db, user.user),
        )
        if not s.frame
    ]
    return templates.TemplateResponse(
        "hilfe.html",
        {
            **ctx,
            "user": user.user,
            "steps": steps,
            "expert_visible": expert_visible,
            # Beispiele im Abschnitt „Standard- und Expertenmodus“: nur, was
            # das Konto wirklich bekommen kann.
            "ui_expert_examples": _ui_names(
                expert_visible - set(permissions_svc.ui_standard_items(db)), limit=6
            ),
            "previews_enabled": previews_enabled,
            "privacy_check_enabled": privacy_check_svc.is_enabled(db),
            "expiry_reminders_enabled": reminders_svc.is_enabled(db),
            "expiry_reminder_days": reminders_svc.lead_days(db),
            "backups_enabled": backups_svc.is_enabled(db)
            and permissions_svc.has(db, user.user, "feature.backups"),
            "backup_retention_days": backups_svc.retention_days(db),
            "autobackup_active": backups_svc.autobackup_active(db),
            "autobackup_interval_days": backups_svc.autobackup_interval_days(db),
            "backup_mail_link": backups_svc.ready_mail_enabled(db)
            and backups_svc.mail_download_link_enabled(db),
            "backup_responses_allowed": backups_svc.responses_allowed(db, user.user),
        },
    )


def _prompt_options(
    db: Session, user: User, wissen: str | None, themen: str | None, *, default: bool
) -> ki_prompt_svc.KnowledgeOptions | None:
    """``?wissen=1&themen=quiz,vokabeln`` → Optionen; nur wenn Mein Wissen gilt."""
    if not knowledge_svc.is_on(db, user):
        return None
    include = default if wissen is None else wissen in ("1", "true", "ja")
    keys: list[str] = []
    for raw in (themen or "").split(",")[:20]:
        try:
            keys.append(knowledge_svc.clean_key(raw.strip()))
        except AppError:
            continue
    return ki_prompt_svc.KnowledgeOptions(include=include, topics=keys)


@router.get("/hilfe/ki-prompt", response_class=HTMLResponse)
def hilfe_ki_prompt(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
    wissen: str | None = None,
    themen: str | None = None,
):
    """Kontextprompt zum Kopieren — Seiten von einer KI bauen lassen.

    Gilt Mein Wissen für das Konto, ist „Mein Wissen einbeziehen“ vorgewählt
    (Hausregeln); Themen wählt die Lehrkraft dazu (ADR 0015, W6).
    """
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    if not permissions_svc.has(db, user.user, "feature.ki_prompt"):
        return RedirectResponse(url="/hilfe", status_code=303)
    options = _prompt_options(db, user.user, wissen, themen, default=True)
    topics = []
    if options is not None:
        items, _ = knowledge_svc.list_items(db, user.id, kind="topic", limit=knowledge_svc.MAX_LIST)
        topics = [{"key": it.entry.key, "title": it.active.title} for it in items]
    return templates.TemplateResponse(
        "hilfe_ki_prompt.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "prompt_text": ki_prompt_svc.render(db, user.user, options),
            "knowledge_on": options is not None,
            "knowledge_include": bool(options and options.include),
            "knowledge_topics": topics,
            "knowledge_chosen": list(options.topics) if options else [],
            "prompt_version": ki_prompt_svc.PROMPT_VERSION,
            "responses_enabled": responses_svc.is_enabled(db),
            "mcp_enabled": mcp_svc.is_enabled(db),
        },
    )


@router.get("/hilfe/ki-prompt.txt")
def hilfe_ki_prompt_txt(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
    wissen: str | None = None,
    themen: str | None = None,
):
    """Derselbe Text als Datei. Ohne ``wissen=1`` der allgemeine Text."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    if not permissions_svc.has(db, user.user, "feature.ki_prompt"):
        return RedirectResponse(url="/hilfe", status_code=303)
    options = _prompt_options(db, user.user, wissen, themen, default=False)
    return PlainTextResponse(
        ki_prompt_svc.render(db, user.user, options),
        headers={
            "Content-Disposition": f'attachment; filename="{ki_prompt_svc.FILENAME}"'
        },
    )


@router.get("/postkorb", response_class=HTMLResponse)
def postkorb(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Eingang (von Kolleg:innen erhalten) und Gesendet — Daten per ``/api/v1/transfers``."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        "postkorb.html", {**_ctx(request, db, user.user), "user": user.user}
    )


# --- Mein Wissen (ADR 0015) ---------------------------------------------------
#
# Die Seiten lesen und schreiben über ``/api/v1/knowledge``; hier entsteht nur,
# was serverseitig besser geht: Markdown ohne rohes HTML und der Textvergleich
# der Vorschläge.

def _knowledge_md():
    from markdown_it import MarkdownIt

    return MarkdownIt("commonmark", {"html": False}).enable("table")


def _knowledge_ctx(request: Request, db: Session, user: User) -> dict | None:
    """``None``: Menüpunkt nicht sichtbar (Instanz, Gruppe, Recht oder Modus)."""
    ctx = _ctx(request, db, user)
    if not ctx.get("nav_knowledge"):
        return None
    ctx["user"] = user
    ctx["knowledge_account_on"] = bool(user.knowledge_enabled)
    ctx["knowledge_limits"] = {
        "entries": knowledge_svc.max_entries(db),
        "kb": knowledge_svc.max_body_bytes(db) // 1024,
    }
    # Zeitpunkte stehen in UTC in der Datenbank; angezeigt wird Ortszeit.
    ctx["local_dt"] = localtime.to_local
    return ctx


@router.get("/wissen", response_class=HTMLResponse)
def wissen(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """„Mein Wissen“: Hausregeln, Themen (und ab Etappe 2 Vorlagen)."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    ctx = _knowledge_ctx(request, db, user.user)
    if ctx is None:
        return RedirectResponse(url="/dashboard", status_code=303)
    ctx["knowledge_count"] = knowledge_svc.count_entries(db, user.id)
    return templates.TemplateResponse("wissen/index.html", ctx)


def _diff_lines(old: str, new: str) -> list[tuple[str, str]]:
    """Zeilenvergleich als ``(art, zeile)`` mit art ``same``/``add``/``del``."""
    import difflib

    out: list[tuple[str, str]] = []
    for line in difflib.ndiff(old.splitlines(), new.splitlines()):
        tag, text = line[:2], line[2:]
        if tag == "  ":
            out.append(("same", text))
        elif tag == "+ ":
            out.append(("add", text))
        elif tag == "- ":
            out.append(("del", text))
    return out


@router.get("/wissen/einfuegen", response_class=HTMLResponse)
def wissen_einfuegen(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Wissensblöcke aus einem KI-Chat einfügen: Vorschau, dann Speichern."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    ctx = _knowledge_ctx(request, db, user.user)
    if ctx is None:
        return RedirectResponse(url="/dashboard", status_code=303)
    if not user.user.knowledge_enabled:
        return RedirectResponse(url="/wissen", status_code=303)
    ctx["block_max"] = knowledge_svc.BLOCK_MAX
    return templates.TemplateResponse("wissen/einfuegen.html", ctx)


@router.get("/wissen/vorschlaege", response_class=HTMLResponse)
def wissen_vorschlaege(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Offene Vorschläge: gültige und neue Fassung im Vergleich, Grund in Klartext."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    ctx = _knowledge_ctx(request, db, user.user)
    if ctx is None:
        return RedirectResponse(url="/dashboard", status_code=303)
    proposals = []
    if user.user.knowledge_enabled:
        items, _ = knowledge_svc.list_items(
            db, user.id, only_active=False, limit=knowledge_svc.MAX_LIST
        )
        for it in items:
            if it.pending is None:
                continue
            old = it.active
            old_text, new_text = (old.body or "") if old else "", it.pending.body or ""
            if it.entry.kind == "template":
                # Bei Vorlagen zählt das HTML: Dort stehen Adressen und Netzaufrufe.
                page = knowledge_svc.template_page(db, it.entry)
                old_text = knowledge_svc.page_version_html(page, old.page_version) if old else ""
                new_text = knowledge_svc.page_version_html(page, it.pending.page_version)
            proposals.append({
                "entry": it.entry,
                "active": old,
                "pending": it.pending,
                "reason": knowledge_svc.FLAG_TEXT.get(it.pending.flag or "", ""),
                "diff": _diff_lines(
                    f"{old.title}\n{old.use_when}\n\n{old_text}" if old else "",
                    f"{it.pending.title}\n{it.pending.use_when}\n\n{new_text}",
                ),
            })
    ctx["proposals"] = proposals
    return templates.TemplateResponse("wissen/vorschlaege.html", ctx)


@router.get("/wissen/{entry_id}", response_class=HTMLResponse)
def wissen_eintrag(
    entry_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Ein Eintrag: gültige Fassung gerendert, Bearbeiten, Versionen.

    Erst der Eintrag, dann der Kontext: Eine fremde ID endet mit 404, bevor
    ``_ctx`` irgendetwas anlegt.
    """
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    entry = knowledge_svc.get_entry(db, user.id, entry_id)
    ctx = _knowledge_ctx(request, db, user.user)
    if ctx is None:
        return RedirectResponse(url="/dashboard", status_code=303)
    if not user.user.knowledge_enabled:
        return RedirectResponse(url="/wissen", status_code=303)
    item = knowledge_svc.item(db, entry)
    shown = item.active or item.pending
    md = _knowledge_md()
    template_html = None
    if entry.kind == "template":
        page = knowledge_svc.template_page(db, entry)
        template_html = {
            "page_id": page.id,
            "pending": (
                knowledge_svc.page_version_html(page, item.pending.page_version)
                if item.pending else None
            ),
        }
    ctx.update({
        "entry": entry,
        "active": item.active,
        "pending": item.pending,
        "latest_version": knowledge_svc.latest_version(db, entry),
        "shown": shown,
        "body_html": md.render(shown.body or "") if shown and entry.kind != "template" else "",
        "template_html": template_html,
        "versions": knowledge_svc.versions(db, entry),
        "was_valid": knowledge_svc.was_valid,
        "flag_text": knowledge_svc.FLAG_TEXT,
    })
    return templates.TemplateResponse("wissen/eintrag.html", ctx)


@router.get("/freigaben", response_class=HTMLResponse)
def freigaben(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Tabellen-Übersicht aller aktiven Freigaben (Pages + Folders gemischt).

    ``?markiert=page-12`` (bzw. ``folder-3``) hebt eine Freigabe hervor und
    scrollt zu ihr — Ziel der Links aus der Ablauf-Erinnerung. Eine fremde
    oder unbekannte Freigabe wird einfach nicht markiert.
    """
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    shares = visibility.get_all_shares(db, user.id)
    from datetime import datetime, timezone
    import re

    match = re.fullmatch(r"(page|folder)-(\d{1,18})", request.query_params.get("markiert", ""))
    marked = f"{match.group(1)}-{int(match.group(2))}" if match else None
    return templates.TemplateResponse(
        "freigaben.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "shares": shares,
            "now_utc": datetime.now(timezone.utc),
            "marked": marked,
        },
    )


@router.get("/ergebnisse/{share_id}", response_class=HTMLResponse)
def ergebnisse(
    share_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Gespeicherte Eingaben einer Freigabe — nur für die Besitzerin."""
    if user is None or user.auth_method != "session":
        return RedirectResponse(url="/", status_code=303)
    from ..models import Page, PageShare

    share = db.get(PageShare, share_id)
    page = db.get(Page, share.page_id) if share is not None else None
    # Auch Admins sehen nur die eigenen (ADR 0005).
    if (
        share is None
        or share.deleted_at is not None
        or share.user_id != user.id
        or page is None
        or page.deleted_at is not None
    ):
        return RedirectResponse(url="/dashboard", status_code=303)
    return templates.TemplateResponse(
        "ergebnisse.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "share": share,
            "page": page,
            "responses_enabled": responses_svc.is_enabled(db),
        },
    )


@router.get("/profil", response_class=HTMLResponse)
def profil(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Self-Service: Stammdaten und Passwortwechsel."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        "profil.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "quota_mb": storage_svc.effective_quota_mb(db, user.user),
            "quota_is_default": user.user.storage_mb is None,
            # Deutsch formatiert wie in der Benutzerliste: „1,4“, „0“, „12“.
            "quota_used_mb": f"{storage_svc.storage_used_bytes(db, user.id) / (1024 * 1024):.1f}"
            .removesuffix(".0").replace(".", ","),
            # Ältere Versionen: Zeile
            # und „Aufräumen …“ nur bei N > 0 und mit dem Recht zum Hochladen.
            # Seit 2026-12-03 auch bei gespeicherten
            # Eingaben (``responses``), die der Dialog mit löschen kann.
            "old_versions": {
                **storage_svc.versions_summary(db, user.id),
                "responses": responses_svc.user_responses_summary(db, user.id),
            }
            if permissions_svc.has(db, user.user, "pages:write")
            else {
                "pages": 0, "versions": 0, "bytes": 0,
                "responses": {"pages": 0, "count": 0, "bytes": 0},
            },
            "quota_bar": storage_svc.usage_bar(
                storage_svc.storage_used_bytes(db, user.id),
                storage_svc.effective_quota_mb(db, user.user) * 1024 * 1024,
            ),
            # Mit Gruppen: der IServ der eigenen Gruppe.
            "iserv_available": iserv_svc.config_for_user(db, user.user).login_available,
            "expiry_reminders_enabled": reminders_svc.is_enabled(db),
            "iserv_ok": "iserv" in request.query_params,
            "iserv_error": request.query_params.get("iserv_error"),
            "admin_contact": iserv_svc.admin_contact(
                db,
                db.get(Group, user.user.group_id)
                if groups_svc.enabled(db) and user.user.group_id is not None
                else None,
            ),
            # Karte „Sicherung“ (Etappe 2)
            "backups_enabled": backups_svc.is_enabled(db)
            and permissions_svc.has(db, user.user, "feature.backups")
            # Standardmodus: Karte nach Anzeige-Punkt; eine laufende
            # automatische Sicherung bleibt sichtbar.
            and (
                "ui.backups" in permissions_svc.visible_items(db, user.user)
                or user.user.backup_mode == "create"
            ),
            "backup_retention_days": backups_svc.retention_days(db),
            # Etappe 5: Häkchen „Eingaben mitsichern“ nur, wenn erlaubt.
            "backup_responses_allowed": backups_svc.responses_allowed(db, user.user),
            # Automatische Sicherung (Etappe 4)
            **_autobackup_ctx(db, user.user),
            # Karte „Zwei-Faktor-Anmeldung“:
            # nur für Admins und nur bei Richtlinie ≠ off — oder mit dem
            # Recht „Updates“, dann auch bei off.
            "mfa_card": mfa_svc.available_for(db, user.user),
        },
    )


def _autobackup_ctx(db: Session, user: User) -> dict:
    """Schalter „Automatische Sicherung“ und rote Markierung im Profil."""
    active = backups_svc.autobackup_active(db)
    ctx: dict = {
        "autobackup_active": active,
        "autobackup_interval_days": backups_svc.autobackup_interval_days(db),
        "autobackup_next_due": None,
        "backup_unfetched": None,
        # Hinweis „Du bekommst eine Mail“: nur, wenn sie auch rausgehen kann.
        "autobackup_mail": active
        and backups_svc.ready_mail_enabled(db)
        and mail_svc.is_configured(mail_svc.load_settings(db)),
    }
    if active and user.backup_mode == "create":
        from datetime import datetime, timezone

        due = backups_svc.next_due_at(db, user.id)
        # None: Die nächste entsteht beim nächsten Morgenlauf (06:35).
        if due is not None and due > datetime.now(timezone.utc):
            ctx["autobackup_next_due"] = localtime.fmt_date(due)
        ctx["backup_unfetched"] = backups_svc.unfetched_backup(db, user)
    return ctx


@router.get("/einstellungen", response_class=HTMLResponse)
def einstellungen(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Token-Verwaltung (alle User) + Branding/Mail (nur Admin)."""
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        "einstellungen.html", {**_ctx(request, db, user.user), "user": user.user}
    )


@router.get("/admin/bestaetigen", response_class=HTMLResponse)
def admin_confirm(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_admin_role)],
):
    """Step-up für den Admin-Bereich: Code aus der Authenticator-App.

    Hängt bewusst an ``require_admin_role`` statt ``require_admin`` — sonst
    leitete die fehlende Bestätigung auf sich selbst um. ``weiter`` nimmt
    nur lokale Pfade unter ``/admin`` an (``mfa.safe_next``).
    """
    weiter = mfa_svc.safe_next(request.query_params.get("weiter"))
    state = mfa_svc.applies_to(db, user.user)
    if state == "enrol":
        return RedirectResponse(url="/profil#zwei-faktor", status_code=303)
    if state is None or mfa_svc.session_verified(
        mfa_svc.load_session(db, user.session_token)
    ):
        return RedirectResponse(url=weiter, status_code=303)
    return templates.TemplateResponse(
        "admin/bestaetigen.html",
        {
            **_ctx(request, db, user.user, suppress_terms_modal=True),
            "user": user.user,
            "weiter": weiter,
            "window_minutes": mfa_svc.window_minutes(db),
        },
    )


def _admin_contact_hint(db: Session) -> str:
    from .admin import admin_contact_hint

    return admin_contact_hint(db)


@router.get("/admin", response_class=HTMLResponse)
def admin_overview(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_admin)],
):
    """Startseite des Admin-Bereichs: Kacheln je Abschnitt des Menüs."""
    ctx = _ctx(request, db, user.user)
    return templates.TemplateResponse(
        "admin/index.html",
        {**ctx, "user": user.user, "tiles": admin_overview_svc.tiles(db, user, ctx["perms"])},
    )


@router.get("/admin/users", response_class=HTMLResponse)
def admin_users(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.users"))],
):
    return templates.TemplateResponse(
        "admin/users.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            # „2FA Pflicht“ je Konto nur anbieten, wenn die Richtlinie an ist.
            "admin_2fa_policy": mfa_svc.policy(db, "admin"),
            "superadmin_2fa_policy": mfa_svc.policy(db, "superadmin"),
            # Hinweis „Admins ernennt nur ein Superadmin … wende dich an …“
            "admin_contact_hint": _admin_contact_hint(db),
            # Rollenauswahl und Rechte-Dialog
            "is_superadmin": user.is_superadmin,
            # Papierkorb-Frist für den Löschen-Dialog (services/user_purge.py).
            "trash_days": user_purge_svc.trash_days(db),
        },
    )


@router.get("/admin/gruppen", response_class=HTMLResponse)
def admin_groups(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[
        CurrentUser, Depends(require_permission(("system.groups", "admin.group_settings")))
    ],
):
    """Gruppen einschalten und verwalten (ADR 0010).

    Superadmins sehen alles. Admins mit ``admin.group_settings`` sehen nur
    ihre eigene Gruppe und stellen dort den IServ ein (Etappe B).
    """
    return templates.TemplateResponse(
        "admin/groups.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "groups_manage": permissions_svc.has(db, user.user, "system.groups"),
        },
    )


@router.get("/admin/einladungen", response_class=HTMLResponse)
def admin_invites(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.signup_codes"))],
):
    """Einladungscodes anlegen und verwalten (ADR 0006)."""
    return templates.TemplateResponse(
        "admin/invites.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "signup_enabled": signup_svc.enabled(db),
            "default_quota_mb": int(
                settings_repo.get_scalar(db, "signup_default_quota_mb", 25) or 25
            ),
        },
    )


@router.get("/admin/einladungen/{invite_id}/druck", response_class=HTMLResponse)
def admin_invite_print(
    invite_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.signup_codes"))],
):
    """Druckbogen (Stapel) bzw. Beamerbild (Kontingent-Code) mit QR-Codes."""
    import base64
    import io

    import qrcode

    from ..models import SignupInvite
    from .signup import join_url

    from .signup import invite_visible

    invite = db.get(SignupInvite, invite_id)
    if invite is None or not invite_visible(db, user, invite):
        return HTMLResponse("Einladung nicht gefunden.", status_code=404)
    items = []
    for code in invite.codes:
        if signup_svc.code_status(code, invite) != "active":
            continue
        plain = signup_svc.plain_of(code)
        url = join_url(db, request, plain)
        buf = io.BytesIO()
        qrcode.make(url, border=2).save(buf, format="PNG")
        items.append(
            {
                "url": url,
                "short": plain.removeprefix(signup_svc.TOKEN_PREFIX),
                "qr": "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode(),
                "remaining": code.max_uses - code.used_count,
            }
        )
    berlin = localtime.TZ
    share_host = settings_repo.get_scalar(db, "share_host", "") or request.url.hostname
    expires_local = (
        invite.expires_at.astimezone(berlin) if invite.expires_at else None
    )
    return templates.TemplateResponse(
        "admin/invite_print.html",
        {
            **_ctx(request, db, user.user, suppress_terms_modal=True),
            "invite": invite,
            "items": items,
            "join_hint": f"{share_host}/auth/join",
            "expires_date": expires_local.strftime("%d.%m.%Y") if expires_local else "",
            "expires_datetime": expires_local.strftime("%d.%m.%Y %H:%M") if expires_local else "unbegrenzt",
        },
    )


@router.get("/admin/meldungen", response_class=HTMLResponse)
def admin_reports(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.reports"))],
):
    """„Seite melden“: Liste der Meldungen."""
    return templates.TemplateResponse(
        "admin/reports.html", {**_ctx(request, db, user.user), "user": user.user}
    )


@router.get("/admin/statistik", response_class=HTMLResponse)
def admin_statistics(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.statistics"))],
):
    """Statistik: Last und Traffic je Instanz, Gruppe und Konto."""
    return templates.TemplateResponse(
        "admin/statistics.html", {**_ctx(request, db, user.user), "user": user.user}
    )


@router.get("/admin/audit", response_class=HTMLResponse)
def admin_audit(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.audit"))],
):
    return templates.TemplateResponse(
        "admin/audit.html",
        {**_ctx(request, db, user.user), "user": user.user, "is_superadmin": user.is_superadmin},
    )


@router.get("/admin/settings", response_class=HTMLResponse)
def admin_settings(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission(("admin.settings", "system.settings")))],
):
    """Einstellungen mit sieben Reitern. Jede Karte zeigt sich nach dem Recht,
    dem ihre Einstellungen gehören (``admin.settings`` oder ``system.settings``)."""
    ctx = _ctx(request, db, user.user)
    extra = {"public_help_videos": help_svc.public_videos()}
    if "system.settings" in ctx["perms"]:
        # Karte „Hilfe öffentlich zeigen“: was gerade dazugehören würde
        extra["help_public_pages"] = help_svc.public_summary(db)
    return templates.TemplateResponse("admin/settings.html", {**ctx, "user": user.user, **extra})


@router.get("/admin/system", include_in_schema=False)
def admin_system(
    user: Annotated[CurrentUser, Depends(require_permission("system.settings"))],
):
    """Früher eigene Seite „System“, seit 0.42.0 Teil der Einstellungen.

    Der Browser behält einen Anker (``#zugriffsgrenzen``) über die Weiterleitung.
    """
    return RedirectResponse(url="/admin/settings", status_code=301)


@router.get("/admin/partner", response_class=HTMLResponse)
def admin_partner(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[
        CurrentUser,
        Depends(require_permission(("system.partner_apps", "admin.partner_links"))),
    ],
):
    """Partner-Apps und Zuordnungen (ADR 0008)."""
    from ..services import partner_apps as partner_svc

    return templates.TemplateResponse(
        "admin/partner.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "partner_enabled": partner_svc.is_enabled(db),
            "partner_max_days": partner_svc.MAX_DAYS,
        },
    )


@router.get("/admin/permissions", response_class=HTMLResponse)
def admin_permissions(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission(("admin.permissions", "system.permissions")))],
):
    """Berechtigungen. Alpine ruft GET/PUT /api/v1/permissions/matrix."""
    return templates.TemplateResponse(
        "admin/permissions.html", {**_ctx(request, db, user.user), "user": user.user}
    )


@router.get("/admin/nutzungsbedingungen", response_class=HTMLResponse)
def admin_terms(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.communication"))],
):
    """Editor für die Nutzungsbedingungen.

    ``suppress_terms_modal=True`` — Admin muss den Text editieren können,
    auch wenn er selbst gerade einer neuen Version noch nicht zugestimmt hat.
    Mit Gruppen (ADR 0010) gelten die Bedingungen für alle Gruppen und sind
    Sache des Superadmins.
    """
    groups_svc.ensure_instance_wide(db, user.user)
    return templates.TemplateResponse(
        "admin/nutzungsbedingungen.html",
        {
            **_ctx(request, db, user.user, suppress_terms_modal=True),
            "user": user.user,
        },
    )


@router.get("/admin/wartung", include_in_schema=False)
def admin_wartung(
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission(("admin.communication", "system.maintenance")))],
):
    """Früher „Wartung & Banner“, seit 0.42.0 zwei Seiten: Updates zuerst,
    wer dort nichts sieht, landet bei „Banner und Mails“."""
    perms = permissions_svc.effective(db, user.user)
    if admin_nav_svc.updates_page_visible(perms, updates_on=updates_svc.is_enabled(db)):
        return RedirectResponse(url="/admin/updates", status_code=301)
    return RedirectResponse(url="/admin/mitteilungen", status_code=301)


def _updates_page_user(
    user: Annotated[CurrentUser, Depends(require_permission(("system.updates", "system.maintenance", "system.settings")))],
    db: Annotated[Session, Depends(get_db)],
) -> CurrentUser:
    perms = permissions_svc.effective(db, user.user)
    if not admin_nav_svc.updates_page_visible(perms, updates_on=updates_svc.is_enabled(db)):
        raise NotFound("page", "Diese Seite gibt es hier nicht.")
    return user


@router.get("/admin/updates", response_class=HTMLResponse)
def admin_updates(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(_updates_page_user)],
):
    """Updates und Wartung: Version, Updates, Zeitplan, Verlauf, Vorschaubilder."""
    return templates.TemplateResponse(
        "admin/wartung.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "wartung_page": "updates",
            "build_info": version_info.info(db),
            # Karte „Startprüfung“ (app/doctor.py), nur Prüfung und Vorschlag
            "doctor_findings": doctor_svc.STARTUP,
            # Karte „Version und Updates“
            "updates_enabled": updates_svc.is_enabled(db),
        },
    )


@router.get("/admin/mitteilungen", response_class=HTMLResponse)
def admin_messages(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser, Depends(require_permission("admin.communication"))],
):
    """Banner und Mails: In-App-Banner, Wartungs-Mail, Update-Info."""
    return templates.TemplateResponse(
        "admin/wartung.html",
        {**_ctx(request, db, user.user), "user": user.user, "wartung_page": "messages",
         "updates_enabled": updates_svc.is_enabled(db)},
    )


@router.get("/manifest.webmanifest", include_in_schema=False)
def manifest(db: Annotated[Session, Depends(get_db)]):
    """Dynamisches PWA-Manifest — `app_name` + `theme_color`
    spiegeln die Wizard-/Admin-Einstellungen. Icons werden über /branding/
    ausgeliefert, sodass Custom-Uploads automatisch greifen.
    """
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare")
    theme_color = settings_repo.get_scalar(db, "theme_color", "#0d6efd")
    short = app_name[:12]
    return JSONResponse(
        {
            "name": app_name,
            "short_name": short,
            "start_url": "/dashboard",
            "scope": "/",
            "display": "standalone",
            "background_color": "#ffffff",
            "theme_color": theme_color,
            "lang": "de",
            "icons": [
                {"src": "/branding/icon-192.png", "sizes": "192x192", "type": "image/png"},
                {"src": "/branding/icon-512.png", "sizes": "512x512", "type": "image/png"},
                {
                    "src": "/branding/icon-512-maskable.png",
                    "sizes": "512x512",
                    "type": "image/png",
                    "purpose": "maskable",
                },
            ],
        },
        media_type="application/manifest+json",
    )


_BRANDING_ALLOWED = {
    "icon-192.png",
    "icon-512.png",
    "icon-512-maskable.png",
    "apple-touch-icon.png",
}


@router.get("/branding/{filename}", include_in_schema=False)
def branding_asset(filename: str):
    """Liefert PWA-Icon aus dem persistenten Upload-Volume, sonst Build-Default."""
    if filename not in _BRANDING_ALLOWED:
        return JSONResponse({"error": {"code": "NOT_FOUND", "message": "Asset nicht gefunden.", "field": None}}, status_code=404)
    return FileResponse(branding_svc.icon_path(filename), media_type="image/png")
