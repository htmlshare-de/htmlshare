"""FastAPI-Bootstrap.

Reihenfolge:
1. Logging + App-Konstruktion
2. Static-Files (/static) + Templates
3. Globale Exception-Handler
4. Middleware: Host-Dispatch + CSRF (in dieser Aufruf-Reihenfolge —
   wegen Starlette's reverse-order wird HostDispatch zuerst gerunnt)
5. Router-Einbindung
"""
from __future__ import annotations

import logging
import mimetypes
import os
from contextlib import asynccontextmanager
from urllib.parse import urlencode

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
from starlette.types import Scope


class CacheAwareStaticFiles(StaticFiles):
    """StaticFiles mit Cache-Control-Header.

    - Vendor-Bundle (`/static/vendor/*`) und Icons: 1 Stunde Browser-Cache.
    - Eigene CSS/JS (`/static/css/*`, `/static/js/*`): no-cache → muss vor
      jedem Render mit dem Server revalidieren. Das verhindert die
      wiederkehrenden Stale-JS-Bugs nach Container-Update.
    """

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        if path.startswith(("css/", "js/")):
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600"
        return response

# Pflicht — StaticFiles muss .webmanifest / .woff2 korrekt typisieren.
mimetypes.add_type("application/manifest+json", ".webmanifest")
mimetypes.add_type("font/woff2", ".woff2")

from . import logging_setup
from .config import get_settings
from .services.usage import UsageMiddleware
from .middleware import (
    CSRF_EXEMPT_PATTERNS,
    DoubleSubmitCSRFMiddleware,
    HostDispatchMiddleware,
    McpAliasMiddleware,
    SecurityHeadersMiddleware,
    TermsEnforcementMiddleware,
)
from .rate_limit import limiter
from .version import APP_VERSION
from .routers import (
    admin as admin_router,
    admin_groups as admin_groups_router,
    admin_statistics as admin_statistics_router,
    admin_reports as admin_reports_router,
    admin_throttle as admin_throttle_router,
    admin_partner as admin_partner_router,
    api_tokens as api_tokens_router,
    auth as auth_router,
    auth_iserv as auth_iserv_router,
    account_expired as account_expired_router,
    backup_links as backup_links_router,
    video_upload as video_upload_router,
    video_jobs as video_jobs_router,
    youtube as youtube_router,
    backups as backups_router,
    exports as exports_router,
    feedback as feedback_router,
    folder_shares as folder_shares_router,
    folders as folders_router,
    knowledge as knowledge_router,
    links as links_router,
    github as github_router,
    help as help_router,
    imports as imports_router,
    mcp as mcp_router,
    me as me_router,
    mfa as mfa_router,
    oauth as oauth_router,
    page_shares as page_shares_router,
    partner as partner_router,
    pages as pages_router,
    public_pages as public_pages_router,
    responses as responses_router,
    reports_public as reports_public_router,
    responses_public as responses_public_router,
    role_scopes as role_scopes_router,
    setup as setup_router,
    signup as signup_router,
    tags as tags_router,
    transfers as transfers_router,
    updates as updates_router,
    web as web_router,
)

settings = get_settings()
logging_setup.configure(settings.log_level, settings.log_format)


# --- Scheduler -----------------------------------------------------------

# Morgenjobs (03:15, 06:30, 06:35) in deutscher Zeit, nicht in Container-UTC.
from .services.localtime import TZ as _LOCAL_TZ  # noqa: E402

scheduler = AsyncIOScheduler(timezone=_LOCAL_TZ)


def _scheduler_enabled() -> bool:
    """Disable APScheduler in pytest, sonst könnte der Job die Test-DB anfassen."""
    return os.environ.get("DISABLE_SCHEDULER", "").lower() not in ("1", "true", "yes")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Startet/stoppt APScheduler und initialisiert die Role-Scope-Matrix."""
    log = logging.getLogger(__name__)

    # Rechte-Matrix beim Start abgleichen (services/permissions.py).
    # Erstlauf: seed_initial füllt admin/teacher aus den Katalog-Defaults.
    # Folgelauf: sync_code_to_db trägt neue Katalog-Rechte mit ihren Defaults
    # ein und listet verwaiste DB-Schlüssel für die UI auf.
    from .db import SessionLocal
    from .services import permissions as permissions_service

    with SessionLocal() as db:
        permissions_service.seed_initial(db)
        report = permissions_service.sync_code_to_db(db)
        db.commit()
        # Gruppen (ADR 0010): Mit eingeschalteten Gruppen hat jedes Konto eine.
        from .services import groups as groups_service

        ungrouped = groups_service.ungrouped_users(db)
        # Startprüfung der Einstellungen (app/doctor.py): nur Warnungen, der
        # Start geht immer weiter. Die Befunde zeigt Admin → Updates und Wartung.
        from . import doctor

        doctor.run_startup(db)
    if ungrouped:
        log.warning(
            'Gruppen: %d Konten ohne Gruppe. Sie sind für Admins unsichtbar; '
            'ein Superadmin kann sie in der Benutzerverwaltung zuordnen.',
            ungrouped,
        )
    if report.added:
        log.info(
            'Rechte-Abgleich: %d neue Rechte mit Katalog-Defaults eingetragen: %s',
            len(report.added), report.added,
        )
    if report.orphans:
        log.warning(
            'Rechte-Abgleich: %d verwaiste DB-Schlüssel (kein Katalog-Eintrag): %s',
            len(report.orphans), report.orphans,
        )

    if _scheduler_enabled():
        from .services.cleanup import run_cleanup

        # Cleanup-Job: jeden Tag um 03:15 lokale Zeit
        scheduler.add_job(
            run_cleanup,
            trigger=CronTrigger(hour=3, minute=15),
            id="cleanup_soft_deleted",
            replace_existing=True,
            misfire_grace_time=3600,
        )
        # Ablauf-Erinnerungen: eigener Job, damit die Mail morgens kommt und
        # der async-Versand nicht im synchronen Aufräumlauf steckt. Ob er
        # etwas tut, entscheidet der Admin-Schalter bei jedem Lauf.
        from .services.reminders import run_expiry_reminders

        scheduler.add_job(
            run_expiry_reminders,
            trigger=CronTrigger(hour=6, minute=30),
            id="expiry_reminders",
            replace_existing=True,
            misfire_grace_time=3600,
            coalesce=True,
        )
        # Sicherung je Konto: offene Sicherungen im Hintergrund bauen. Ob er
        # etwas tut, entscheidet der Admin-Schalter bei jedem Lauf; die
        # Advisory-Sperre hält es bei einem Bau zur Zeit.
        from .services import backups as backups_service

        scheduler.add_job(
            backups_service.tick,
            trigger=IntervalTrigger(seconds=15),
            id="backups_tick",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Video-Umwandlung (ADR 0013): Fortschritt abholen, fertige Videos
        # als Seite anlegen, neue Aufträge starten. Ohne TRANSCODER_TOKEN und
        # ohne Schalter kehrt er sofort zurück.
        from .services import video_jobs as video_jobs_service

        scheduler.add_job(
            video_jobs_service.tick,
            trigger=IntervalTrigger(seconds=5),
            id="video_jobs_tick",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Automatische Sicherung: täglich 06:35 fällige Sicherungen
        # anlegen und gescheiterte Mails „Sicherung bereit“ nachholen. Eigene
        # Advisory-Sperre; ob er etwas tut, entscheiden die Admin-Schalter.
        scheduler.add_job(
            backups_service.run_autobackup,
            trigger=CronTrigger(hour=6, minute=35),
            id="autobackup",
            replace_existing=True,
            misfire_grace_time=3600,
            coalesce=True,
        )
        # Updates aus dem Admin-Bereich (services/updates.py): jede Minute
        # fällige geplante Aufträge übergeben und status.json übernehmen —
        # einmal sofort beim Start, damit die neue App das Ergebnis des
        # Updates bucht, das sie gerade gestartet hat. Ob er etwas tut,
        # entscheidet der Admin-Schalter; die Advisory-Sperre hält es bei
        # einem Lauf zur Zeit.
        from datetime import datetime as _dt

        from .services import updates as updates_service

        scheduler.add_job(
            updates_service.tick,
            trigger=IntervalTrigger(minutes=1),
            id="updates_tick",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            next_run_time=_dt.now(_LOCAL_TZ),
        )
        # Statistik: Zähler jede Minute schreiben (services/usage.py),
        # Speicherstand je Konto täglich um 03:30.
        from .services import usage as usage_service

        scheduler.add_job(
            usage_service.tick,
            trigger=IntervalTrigger(minutes=1),
            id="usage_tick",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            usage_service.storage_tick,
            trigger=CronTrigger(hour=3, minute=30),
            id="usage_storage",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        # Zugriffsgrenzen: vorgemerkte Treffer alle 30
        # Sekunden ins Protokoll schreiben; täglich 07:05 die Mail an die
        # Superadmins, wenn es Treffer gab und der Schalter an ist.
        from .services import throttle_log

        scheduler.add_job(
            throttle_log.flush_job,
            trigger=IntervalTrigger(seconds=30),
            id="throttle_flush",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            throttle_log.run_mail,
            trigger=CronTrigger(hour=7, minute=5),
            id="throttle_mail",
            replace_existing=True,
            misfire_grace_time=3600,
            coalesce=True,
        )
        # Vorschaubilder: offene Seiten nacheinander abarbeiten. Der Job läuft
        # im Thread-Pool; max_instances=1 hält es bei einem Render zur Zeit.
        from .services import previews

        if previews.enabled():
            scheduler.add_job(
                previews.tick,
                trigger=IntervalTrigger(seconds=10),
                id="previews_tick",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        elif settings.previews_enabled:
            log.warning("PREVIEWS_ENABLED ist an, aber RENDERER_TOKEN fehlt — keine Vorschaubilder.")
        scheduler.start()
        log.info(
            "APScheduler gestartet (Cleanup, Ablauf-Erinnerungen, Sicherungen, automatische Sicherung, Updates%s)",
            ", Vorschaubilder" if previews.enabled() else "",
        )
    try:
        yield
    finally:
        if _scheduler_enabled() and scheduler.running:
            scheduler.shutdown(wait=False)
        if _scheduler_enabled():
            from .services import usage as usage_service

            usage_service.shutdown()


app = FastAPI(
    title=settings.app_name,
    version=APP_VERSION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# Static-Files (Vendor-Bundle + eigene CSS/JS) unter /static.
# Eigene CSS/JS bekommen no-cache, Vendor und Icons 1h public.
app.mount("/static", CacheAwareStaticFiles(directory="app/static"), name="static")


# --- globale Fehler-Handler -----------------------------------

def _error_body(code: str, message: str, field: str | None = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


# Zwei-Faktor-Anmeldung (services/mfa.py): HTML-Seiten unter /admin/*
# leiten statt einer JSON-Fehlermeldung auf Bestätigung bzw. Einrichtung um.
_MFA_PAGE_REDIRECT_CODES = {"MFA_REQUIRED", "MFA_ENROLMENT_REQUIRED"}


def _mfa_page_redirect(request: Request, code: str) -> RedirectResponse | None:
    if code not in _MFA_PAGE_REDIRECT_CODES:
        return None
    if request.method.upper() not in ("GET", "HEAD"):
        return None
    path = request.url.path
    if not (path == "/admin" or path.startswith("/admin/")):
        return None
    if code == "MFA_ENROLMENT_REQUIRED":
        return RedirectResponse("/profil#zwei-faktor", status_code=303)
    target = path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse(
        "/admin/bestaetigen?" + urlencode({"weiter": target}), status_code=303
    )


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """``AppError`` (detail=dict) und klassische ``HTTPException`` ins Format."""
    if isinstance(exc.detail, dict) and "code" in exc.detail:
        redirect = _mfa_page_redirect(request, str(exc.detail["code"]))
        if redirect is not None:
            return redirect
        # ``headers`` z. B. ``Retry-After`` bei 429 (routers/partner.py).
        return JSONResponse(
            {"error": exc.detail}, status_code=exc.status_code, headers=exc.headers
        )
    return JSONResponse(
        _error_body("HTTP_ERROR", str(exc.detail)),
        status_code=exc.status_code,
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _: Request, exc: RequestValidationError
) -> JSONResponse:
    """Pydantic-Validation → ``FIELD_INVALID`` mit erstem fehlerhaften Feld."""
    errors = exc.errors()
    field = ".".join(str(p) for p in errors[0]["loc"][1:]) if errors else None
    message = errors[0]["msg"] if errors else "Eingabe ungültig."
    return JSONResponse(_error_body("FIELD_INVALID", message, field), status_code=422)


@app.exception_handler(RateLimitExceeded)
async def rate_limit_handler(_: Request, exc: RateLimitExceeded) -> JSONResponse:
    """Rate-Limit-Treffer → 429 mit Envelope."""
    return JSONResponse(
        _error_body(
            "RATE_LIMITED",
            "Zu viele Versuche. Bitte einen Moment warten und erneut probieren.",
        ),
        status_code=429,
    )


# Slowapi binden, damit die @limiter.limit-Decorators wirken
app.state.limiter = limiter


# --- Middleware (Starlette: last added = outermost = runs first) --------
# Reihenfolge im Request: SecurityHeaders -> HostDispatch -> McpAlias -> CSRF
#   -> TermsEnforcement -> Route
# McpAlias (ADR 0012) muss vor CSRF laufen: Ersatzadressen werden dort zu
# /api/v1/mcp, das von der CSRF-Prüfung ausgenommen ist.
app.add_middleware(TermsEnforcementMiddleware)
app.add_middleware(DoubleSubmitCSRFMiddleware, exempt_patterns=CSRF_EXEMPT_PATTERNS)
app.add_middleware(McpAliasMiddleware)
app.add_middleware(HostDispatchMiddleware)
app.add_middleware(SecurityHeadersMiddleware)
# Ganz außen: zählt die gesendeten Bytes markierter Antworten (services/usage.py).
app.add_middleware(UsageMiddleware)


# --- Router --------------------------------------------------------------

app.include_router(setup_router.router)
app.include_router(auth_router.router)
app.include_router(auth_router.public_router)
app.include_router(auth_iserv_router.router)
app.include_router(auth_iserv_router.api_router)
# Vor me_router: /api/v1/me/partner-links (ADR 0008).
app.include_router(partner_router.me_router)
app.include_router(me_router.router)
app.include_router(mfa_router.router)
app.include_router(backups_router.router)
app.include_router(backup_links_router.router)
app.include_router(video_upload_router.router)
app.include_router(youtube_router.router)
app.include_router(video_jobs_router.router)
app.include_router(account_expired_router.router)
app.include_router(pages_router.router)
app.include_router(folders_router.router)
app.include_router(links_router.folder_router)
app.include_router(links_router.router)
# Export vor dem Haupt-Router: sonst fängt GET /{entry_id} die Adresse /export.
app.include_router(knowledge_router.export_router)
app.include_router(knowledge_router.router)
app.include_router(knowledge_router.pages_router)
app.include_router(imports_router.router)
app.include_router(exports_router.router)
app.include_router(transfers_router.router)
app.include_router(feedback_router.router)
app.include_router(page_shares_router.list_router)
app.include_router(page_shares_router.share_router)
app.include_router(responses_router.router)
app.include_router(folder_shares_router.list_router)
app.include_router(folder_shares_router.share_router)
app.include_router(tags_router.router)
app.include_router(api_tokens_router.router)
app.include_router(mcp_router.router)
app.include_router(partner_router.router)
app.include_router(oauth_router.router)
app.include_router(oauth_router.api_router)
app.include_router(role_scopes_router.router)
app.include_router(github_router.router)
app.include_router(github_router.webhook_router)
app.include_router(admin_router.router)
app.include_router(admin_partner_router.router)
app.include_router(admin_groups_router.router)
app.include_router(admin_statistics_router.router)
app.include_router(admin_throttle_router.router)
app.include_router(admin_reports_router.router)
app.include_router(reports_public_router.router)
app.include_router(updates_router.router)
app.include_router(signup_router.admin_router)
app.include_router(signup_router.public_router)
# Vor public_pages: dessen Asset-Route /p/{slug}/{subpath} finge /_hs/ sonst ab.
app.include_router(responses_public_router.router)
app.include_router(public_pages_router.router)
app.include_router(help_router.router)
app.include_router(web_router.router)


# --- Healthcheck ---------------------------------------------------------

@app.get("/healthz", include_in_schema=False)
def healthcheck() -> dict:
    """Liveness-Probe für Docker und Reverse Proxy, mit Version und Commit.

    Keine Datenbankabfrage: Der Healthcheck soll auch bei langsamer DB
    schnell antworten. Die Alembic-Revision steht unter Admin → Wartung.
    """
    from .version import APP_VERSION, git_commit

    return {"status": "ok", "version": APP_VERSION, "commit": git_commit()}


READY_DB_TIMEOUT_MS = 2000


@app.get("/readyz", include_in_schema=False)
def readiness() -> JSONResponse:
    """Bereitschaft: DB antwortet und steht auf dem Migrationsstand des Images.

    Für Überwachung und Proxy. 200 ``ready`` oder 503 mit knappem Code, ohne
    Fehlertext und ohne Version. ``/healthz`` bleibt die Probe ohne DB.
    """
    from .db import SessionLocal
    from .version import alembic_head, alembic_revision

    def not_ready(code: str) -> JSONResponse:
        return JSONResponse({"status": "not_ready", "code": code}, status_code=503)

    try:
        with SessionLocal() as db:
            db.execute(text(f"SET LOCAL statement_timeout = {int(READY_DB_TIMEOUT_MS)}"))
            db.execute(text("SELECT 1"))
            revision = alembic_revision(db)
    except Exception:  # noqa: BLE001 — jede DB-Störung heißt „nicht bereit“
        logging.getLogger(__name__).warning("readyz: Datenbank nicht erreichbar", exc_info=True)
        return not_ready("DB_UNREACHABLE")
    if revision is None or revision != alembic_head():
        return not_ready("MIGRATION_PENDING")
    return JSONResponse({"status": "ready"})
