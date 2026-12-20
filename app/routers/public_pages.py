"""Öffentliche Page-/Folder-Auslieferung unter ``/p/{slug}``, ``/f/{slug}``.

Seit Migration 0011 wird der Slug nicht mehr direkt auf der Page/Folder
aufgelöst, sondern auf einer ``PageShare``/``FolderShare`` — dadurch
sind mehrere parallele Freigaben mit jeweils eigenem Slug, Sichtbarkeitsstatus,
Passwort und Ablauf möglich.

Routing-Logik:

- ``pages.X`` (cookie-frei):
  * Share mit ``is_public=true`` (und nicht abgelaufen) → ausliefern, Passwort-Gate je Share
  * Share existiert nicht / privat → 404 (Existenz nicht leaken)
- ``share.X``:
  * Share mit ``is_public=true`` → 301 Redirect auf ``pages.X``
  * Share mit ``is_public=false`` → **nur** Owner/Admin via Cookie, dann 302 auf
    die signierte Vorschau ``pages.X/pv/{token}/`` (siehe ``preview_tokens``)
  * Owner-Vorschau ohne Share: ``/preview/p/{page_id}`` (ebenfalls 302 auf
    ``/pv/``) bzw. ``/preview/f/{folder_id}`` (Index, bleibt auf share.X)

Private Seiten laufen damit nie im Origin des Session-Cookies. Ohne
eigenen ``pages_host`` (Dev-Setup) wird direkt ausgeliefert, dann mit
CSP-``sandbox`` (``SANDBOX_CSP_HEADERS``).

Passwort-Gate: pro **Share** ein Unlock-Cookie ``unlock_s_{share_id}``
bzw. ``unlock_fs_{share_id}`` — kurzlebig, share-spezifisch, mit
``APP_SECRET`` signiert (``services/unlock.py``). Die Unlock-Routen sind
begrenzt: Aufrufe je Adresse (slowapi) und falsche Passwörter je Adresse
und Freigabe.

Trailing-Slash: ZIP-Bündel werden mit 301 auf ``/p/{slug}/`` umgeleitet,
sonst löst der Browser relative Asset-Pfade gegen ``/p/`` statt gegen den
Slug auf (siehe ``_bundle_slash_redirect``). Einzeldateien nicht.

Hinweis: ``from __future__ import annotations`` ist hier — wie in
``routers/auth.py`` — NICHT aktiv, weil slowapi's ``@limiter.limit``-Wrapper
sonst die Forward-Ref-Auflösung der Routen-Parameter bricht.
"""
import mimetypes
from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, can_see_others, get_optional_user
from ..exceptions import AppError, NotFound
from ..models import (
    AccessLog,
    Folder,
    FolderShare,
    Page,
    PageShare,
    PageVersion,
    ShareResponse,
    User,
)
from ..schemas import envelope
from ..services import (
    group_lock,
    page_pdf,
    preview_tokens,
    responses as responses_service,
    scorm as scorm_service,
    settings as settings_repo,
    shares as shares_service,
    throttle,
    unlock as unlock_service,
    usage,
    usage_limits,
    visibility,
    youtube as youtube_service,
)
from ..services.crypto import hash_ip, verify_password
from ..services.storage import active_version_dir, is_bundle, resolve_asset, resolve_entry_file

router = APIRouter(include_in_schema=False)

# Python 3.12 kennt .webp ohne /etc/mime.types nicht (schlankes Image) — sonst
# gingen Startbilder der YouTube-Seiten und Bilder in Bündeln als octet-stream raus.
mimetypes.add_type("image/webp", ".webp")
templates = Jinja2Templates(directory="app/templates")


CSP_HEADERS = {
    # Permissiv genug für Lehrer-HTML (eigene Scripts, Inline-Styles, externe Bilder),
    # aber kein Eltern-Cookie-Diebstahl möglich, weil ohnehin Cross-Origin.
    # Fremde https-Quellen sind erlaubt; welche eine Seite einbindet, meldet
    # der Datenschutz-Check (services/privacy_check.py, Hosttabelle KNOWN_HOSTS)
    # der Lehrkraft. Ändert sich hier etwas, die Tabelle dort mitpflegen.
    "Content-Security-Policy": (
        "default-src 'self' 'unsafe-inline' 'unsafe-eval' https: data: blob:"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

# Abspielseite einer YouTube-Seite (services/youtube.py): eigene, enge
# Regel statt der offenen für Lehrer-HTML. Vor dem Klick lädt nichts von
# außen; danach nur der Player von youtube-nocookie.com. Kein
# ``frame-ancestors``: Der Einbettcode soll auch in Seiten anderer Instanzen
# und im IServ laufen. Ohne Lehrer-HTML braucht die Seite auch im Rückfall
# ohne pages_host keine Sandbox.
YOUTUBE_CSP_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "media-src 'self'; font-src 'self'; frame-src " + youtube_service.NOCOOKIE_ORIGIN + "; "
        "base-uri 'none'; form-action 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

# Rückfall ohne eigenen pages_host: Dokument läuft in einem opaken Origin
# und erreicht weder Session-Cookie noch API. Relative Assets privater
# Bündel laden dann ggf. nicht (Cookies werden nicht mitgeschickt).
SANDBOX_CSP_HEADERS = {
    **CSP_HEADERS,
    "Content-Security-Policy": (
        CSP_HEADERS["Content-Security-Policy"]
        + "; sandbox allow-scripts allow-forms allow-popups allow-modals allow-downloads"
    ),
}


# --- Helper ---------------------------------------------------------------

def _hostname(request: Request) -> str:
    return request.headers.get("host", "").split(":", 1)[0].lower()


def _is_share_expired(share) -> bool:
    return visibility.is_expired(share)


def _expired_response(request: Request) -> Response:
    """410-Antwort mit neutralem HTML-Template (kein Owner-/Titel-Leak)."""
    return templates.TemplateResponse(
        "pages/expired.html",
        {"request": request},
        status_code=410,
    )


def _blocked_response(request: Request) -> Response:
    """403 für eine Freigabe, die die Administration gesperrt hat.

    Die Adresse bleibt belegt; die
    Seite nennt weder Grund noch Namen.
    """
    return templates.TemplateResponse(
        "pages/blocked.html",
        {"request": request},
        status_code=403,
        headers={"Cache-Control": "no-store"},
    )


def _traffic_response(request: Request) -> Response:
    """503, wenn die Traffic-Grenze erreicht ist und die Bremse an ist.

    Gilt bis zum Monatsende oder bis ein Admin die Grenze anhebt
    (services/usage_limits.py). Nennt weder Grenze noch Konto.
    """
    return templates.TemplateResponse(
        "pages/traffic.html",
        {"request": request},
        status_code=503,
        headers={"Retry-After": "3600", "Cache-Control": "no-store"},
    )


def _report_url(db: Session, kind: str, share) -> str | None:
    """Link „Seite melden“ für Seiten, die die App selbst zeichnet."""
    share_host = settings_repo.get_scalar(db, "share_host") or ""
    if not share_host or share is None or not share.is_public:
        return None
    return f"https://{share_host}/melden?seite={share.custom_slug or share.slug}&art={kind}"


def _locked_response(request: Request) -> Response:
    """503 für Freigaben einer Gruppe, die „Offline“ gesperrt ist.

    503 statt 404: Die Adresse gibt es weiter, sie ist nur vorübergehend
    nicht erreichbar. Die Seite nennt
    weder Grund noch Schule.
    """
    return templates.TemplateResponse(
        "pages/locked.html",
        {"request": request},
        status_code=503,
        headers={
            "Retry-After": str(group_lock.RETRY_AFTER_SECONDS),
            "Cache-Control": "no-store",
        },
    )


def _record_access(
    db: Session, page: Page, share_id: int | None, request: Request
) -> None:
    """Schreibe Access-Log-Zeile + erhöhe ``downloads`` der Page."""
    ip = (
        request.headers.get("x-forwarded-for", "").split(",")[0].strip()
        or (request.client.host if request.client else None)
    )
    db.add(
        AccessLog(page_id=page.id, share_id=share_id, ip_hash=hash_ip(ip))
    )
    page.downloads += 1
    db.commit()
    usage.add("views", 1, user_id=page.user_id, page_id=page.id)


def _page_unlock_cookie(share: PageShare) -> str:
    """Cookie-Name für das Page-Share-Unlock-Cookie."""
    return f"unlock_s_{share.id}"


def _folder_unlock_cookie(share: FolderShare) -> str:
    return f"unlock_fs_{share.id}"


# Ohne Vorgabe hält der Browser eine Datei nach eigenem Ermessen vor, umso
# länger, je älter sie ist. Ein PDF oder ein Bild aus einem Bündel blieb so
# nach „Neue Version hochladen“ unter demselben Link stundenlang das alte.
# ``no-cache``: speichern erlaubt, vor jeder Verwendung nachfragen.
_REVALIDATE = {"Cache-Control": "no-cache"}


def _page_password_required(share: PageShare, request: Request) -> bool:
    if not share.password_hash:
        return False
    return not unlock_service.verify(
        request.cookies.get(_page_unlock_cookie(share)),
        unlock_service.KIND_PAGE,
        share.id,
        share.password_hash,
    )


def _folder_password_required(share: FolderShare, request: Request) -> bool:
    if not share.password_hash:
        return False
    return not unlock_service.verify(
        request.cookies.get(_folder_unlock_cookie(share)),
        unlock_service.KIND_FOLDER,
        share.id,
        share.password_hash,
    )


def _check_unlock_password(
    request: Request, db: Session, share, kind: str, password: str
) -> None:
    """Passwort prüfen; falsche Eingaben zählen je Adresse und Freigabe.

    Eine ganze Schule kommt von einer Adresse und tippt dasselbe Passwort:
    Die Gesamtzahl je Adresse ist großzügig, knapp sind nur die Fehlversuche.
    Ist deren Grenze erreicht, wird gar nicht mehr geprüft (kein Argon2-Lauf).
    """
    ip = throttle.client_ip(request)
    throttle.hit_total(db, "limit_unlock_ip", ip)
    throttle.check_fails(db, "limit_unlock_fail", ip, kind, str(share.id))
    if not verify_password(password, share.password_hash):
        throttle.note_fail(db, "limit_unlock_fail", ip, kind, str(share.id))
        raise AppError(401, "WRONG_PASSWORD", "Passwort falsch.")


def _set_unlock_cookie(response: Response, name: str, share, kind: str, path: str) -> None:
    response.set_cookie(
        name,
        unlock_service.issue(kind, share.id, share.password_hash),
        httponly=True,
        samesite="lax",
        max_age=unlock_service.TTL_SECONDS,
        path=path,
    )


def _serve_file(
    request: Request,
    db: Session,
    page: Page,
    share_id: int | None,
    subpath: str | None,
    hs_tag: bytes | None = None,
    pdf_tag: bytes | None = None,
) -> Response:
    """Liefert die aktive Version (oder ein Asset) inkl. Access-Log.

    ``subpath`` ist ``None`` (Route ohne Subpfad) oder ``""``
    (Trailing-Slash-Form ``/p/{slug}/``) für die Entry-Datei selbst,
    sonst der relative Asset-Pfad.

    ``hs_tag``: Skript-Tag für „Eingaben speichern“ (services/responses.py);
    wird in jede HTML-Datei der Freigabe eingesetzt.

    ``pdf_tag``: Skript-Tag für „Als PDF speichern“ (services/page_pdf.py),
    davon unabhängig. Wird vor ``hs_tag`` eingesetzt, damit das
    Eingaben-Skript das erste Element im ``<head>`` bleibt.
    """
    is_entry = not subpath
    path = resolve_entry_file(page) if is_entry else resolve_asset(page, subpath)
    mime, _ = mimetypes.guess_type(path.name)
    # Asset-Sub-Requests nicht in den Access-Log zählen
    is_html = path.suffix.lower() in (".html", ".htm")
    if is_entry and is_html:
        _record_access(db, page, share_id, request)
    headers = CSP_HEADERS if is_html else {}
    if is_html:
        content = path.read_bytes()
        if pdf_tag:
            # Statisches Tag ohne Code und Modus — anders als beim
            # Eingaben-Skript bleiben die Cache-Header, wie sie sind.
            content = responses_service.inject_script(content, pdf_tag)
        if hs_tag:
            content = responses_service.inject_script(content, hs_tag)
            headers = {**headers, "Cache-Control": "no-store"}
        return Response(
            content=content,
            media_type="text/html; charset=utf-8",
            headers=headers,
        )
    return FileResponse(
        path,
        media_type=mime or "application/octet-stream",
        headers={**headers, **_REVALIDATE},
    )


def _bundle_slash_redirect(page: Page, base_url: str, subpath: str | None) -> Response | None:
    """301 auf die Trailing-Slash-Form — sonst brechen relative Asset-Pfade.

    ``/p/{slug}`` hat als Dokument-Basis ``/p/``; ein
    ``<link href="assets/style.css">`` im Bündel würde als
    ``/p/assets/style.css`` angefordert und träfe die Asset-Route mit
    ``slug="assets"``. Unter ``/p/{slug}/`` ist die Basis der Slug selbst.

    Nur für Bündel und nur auf der Route **ohne** Subpfad (``subpath is
    None``) — bei ``subpath == ""`` steht der Slash bereits, sonst
    entstünde eine Redirect-Schleife. Einzeldateien bleiben unverändert.
    """
    if subpath is not None or not is_bundle(page):
        return None
    return RedirectResponse(url=f"{base_url}/", status_code=301)


def _pages_host_target(page: Page, slug: str, pages_host: str, subpath: str | None) -> str:
    """Ziel-URL für den share.X → pages.X Redirect (Trailing-Slash erhaltend).

    Der Slash wird hier gleich mitgegeben, damit Bündel nicht zweimal
    umgeleitet werden (erst Host, dann Slash).
    """
    if subpath:
        tail = f"/{subpath}"
    elif subpath == "" or is_bundle(page):
        tail = "/"
    else:
        tail = ""
    return f"https://{pages_host}/p/{slug}{tail}"


def _signed_preview_host(db: Session) -> str | None:
    """pages_host für die signierte Vorschau — ``None``, wenn keiner getrennt existiert."""
    share_host = (settings_repo.get_scalar(db, "share_host") or "").lower()
    pages_host = (settings_repo.get_scalar(db, "pages_host") or "").lower()
    if pages_host and pages_host != share_host:
        return pages_host
    return None


def _signed_preview_redirect(
    page: Page, user: CurrentUser, pages_host: str, subpath: str | None
) -> Response:
    token = preview_tokens.issue(page.id, user.id)
    return RedirectResponse(
        url=f"https://{pages_host}/pv/{token}/{subpath or ''}", status_code=302
    )


def _youtube_player(db: Session, page: Page) -> Response:
    """Abspielseite einer YouTube-Seite (Zwei-Klick, services/youtube.py).

    Liegt unter ``…/p/{slug}/`` (Bündel-Slash-Form), damit ``poster.webp``
    und ``video.mp4`` relativ aufgelöst werden. Ohne auswertbare Angaben
    bleibt nur die Startdatei.
    """
    meta = youtube_service.meta_of(db, page)
    if not meta:
        return _serve_raw(page, None, YOUTUBE_CSP_HEADERS)
    vdir = active_version_dir(page)
    has_poster = (vdir / youtube_service.POSTER_NAME).is_file()
    has_video = (vdir / youtube_service.OFFLINE_NAME).is_file()
    start, end = meta.get("start_s"), meta.get("end_s")
    clip = ""
    if start or end:
        clip = f"{youtube_service.format_time(start or 0)}–{youtube_service.format_time(end) if end else 'Ende'}"
    html = templates.get_template("pages/youtube_player.html").render(
        title=page.title,
        meta=meta,
        clip=clip,
        embed_src=youtube_service.embed_src(meta),
        watch_url=youtube_service.watch_url(meta["video_id"], start),
        has_poster=has_poster,
        has_video=has_video,
        poster_src=youtube_service.POSTER_NAME,
        video_src=youtube_service.OFFLINE_NAME,
    )
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers=YOUTUBE_CSP_HEADERS,
    )


def _scorm_player(
    db: Session,
    page: Page,
    *,
    storage_key: str,
    share: PageShare | None = None,
) -> Response:
    """Abspielseite eines SCORM-Pakets.

    Liegt unter ``…/p/{slug}/`` (Bündel-Slash-Form): Die Lerneinheiten
    laufen in einem iframe mit relativer Adresse, die SCORM-Schnittstelle
    hängt an diesem Fenster und wird vom Inhalt über ``window.parent``
    gefunden.
    """
    manifest = db.execute(
        select(PageVersion.scorm).where(
            PageVersion.page_id == page.id, PageVersion.version == page.active_version
        )
    ).scalar_one_or_none()
    if not manifest or not scorm_service.launchable(manifest):
        # Ohne auswertbares Manifest bleibt nur die Startdatei.
        return _serve_raw(page, None, CSP_HEADERS)
    config = {
        "title": page.title,
        "standard": manifest.get("standard") or "1.2",
        "version": page.active_version,
        "storageKey": storage_key,
        "items": manifest.get("items") or [],
        # Speichern auf dem Server (Etappe 2): nur über eine öffentliche
        # Freigabe mit „Eingaben speichern“; sonst merkt sich das Gerät den Stand.
        "mode": "off",
        "api": None,
        "share": None,
    }
    if share is not None:
        mode = responses_service.active_mode(db, share)
        if mode != "off":
            config["mode"] = mode
            config["api"] = f"/p/{share.custom_slug or share.slug}/{responses_service.RESERVED_DIR}"
            config["share"] = share.id
    html = templates.get_template("pages/scorm_player.html").render(
        title=page.title,
        config=config,
        scorm2004=str(config["standard"]).startswith("2004"),
    )
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={**CSP_HEADERS, "Cache-Control": "no-store"},
    )


def _serve_raw(
    page: Page,
    subpath: str | None,
    headers: dict[str, str],
    db: Session | None = None,
    storage_key: str | None = None,
    *,
    pdf: bool = False,
) -> Response:
    """Entry-Datei oder Asset ohne Access-Log ausliefern.

    Mit ``db``: SCORM- und YouTube-Seiten bekommen statt der Startdatei die
    Abspielseite.

    ``pdf``: „Als PDF speichern“ auch hier einsetzen, wenn die Seite den
    Knopf hat (services/page_pdf.py) — die Lehrkraft soll das Blatt in der
    Vorschau prüfen können, ohne die Freigabe zu öffnen.
    """
    if db is not None and page.kind == "scorm" and not subpath:
        return _scorm_player(db, page, storage_key=storage_key or f"pv{page.id}")
    if db is not None and page.kind == youtube_service.KIND and not subpath:
        return _youtube_player(db, page)
    path = resolve_entry_file(page) if not subpath else resolve_asset(page, subpath)
    mime, _ = mimetypes.guess_type(path.name)
    if path.suffix.lower() in (".html", ".htm"):
        content = path.read_bytes()
        pdf_tag = page_pdf.script_tag(page) if pdf else None
        if pdf_tag:
            content = responses_service.inject_script(content, pdf_tag)
        return Response(
            content=content,
            media_type="text/html; charset=utf-8",
            headers=headers,
        )
    return FileResponse(
        path, media_type=mime or "application/octet-stream", headers=_REVALIDATE
    )


# --- Page-Share-Routen ----------------------------------------------------

@router.get("/p/{slug}")
def serve_page(
    slug: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[Optional[CurrentUser], Depends(get_optional_user)] = None,
):
    return _serve_page(slug, request, db, user, subpath=None)


@router.get("/p/{slug}/{subpath:path}")
def serve_page_asset(
    slug: str,
    subpath: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[Optional[CurrentUser], Depends(get_optional_user)] = None,
):
    return _serve_page(slug, request, db, user, subpath=subpath)


def _serve_page(
    slug: str,
    request: Request,
    db: Session,
    user: Optional[CurrentUser],
    subpath: str | None,
) -> Response:
    share = shares_service.find_page_share_by_slug(db, slug)
    if share is None:
        raise NotFound("page", "Diese Seite existiert nicht.")
    if _is_share_expired(share):
        return _expired_response(request)
    if share.blocked_at is not None:
        return _blocked_response(request)
    if share.is_public and group_lock.is_offline(db, share.user_id):
        return _locked_response(request)

    page = db.get(Page, share.page_id)
    if page is None or page.deleted_at is not None:
        raise NotFound("page", "Diese Seite existiert nicht.")

    host = _hostname(request)
    share_host = (settings_repo.get_scalar(db, "share_host") or "").lower()
    pages_host = (settings_repo.get_scalar(db, "pages_host") or "").lower()

    # ---- pages.X --------------------------------------------------------
    if pages_host and host == pages_host:
        if not share.is_public:
            raise NotFound("page", "Diese Seite existiert nicht.")
        if usage_limits.blocked(page.user_id):
            return _traffic_response(request)
        # Traffic zählt die Middleware (services/usage.py), auch für Assets.
        usage.mark_delivery(request, user_id=page.user_id, page_id=page.id)
        if _page_password_required(share, request):
            return templates.TemplateResponse(
                "pages/unlock.html",
                {
                    "request": request,
                    "share": share,
                    "page": page,
                    "subpath": subpath,
                    "report_url": _report_url(db, "p", share),
                },
                status_code=401,
            )
        redirect = _bundle_slash_redirect(
            page, f"/p/{share.custom_slug or share.slug}", subpath
        )
        if redirect is not None:
            return redirect
        if page.kind == "scorm":
            # SCORM: Abspielseite statt Startdatei; in die Paketdateien wird
            # kein „Eingaben speichern“-Skript eingefügt (Speichern läuft über
            # die SCORM-Schnittstelle der Abspielseite).
            if not subpath:
                _record_access(db, page, share.id, request)
                return _scorm_player(db, page, storage_key=f"s{share.id}", share=share)
            return _serve_file(request, db, page, share.id, subpath, None)
        if page.kind == youtube_service.KIND:
            # Kein „Eingaben speichern“, kein PDF-Knopf; Unterpfade sind
            # Startbild und Offline-Kopie (Teilabrufe über _serve_file).
            if not subpath:
                _record_access(db, page, share.id, request)
                return _youtube_player(db, page)
            return _serve_file(request, db, page, share.id, subpath, None)
        mode = responses_service.active_mode(db, share)
        hs_tag = (
            responses_service.script_tag(share, mode, subpath) if mode != "off" else None
        )
        return _serve_file(
            request, db, page, share.id, subpath, hs_tag,
            page_pdf.script_tag(page, stacked=hs_tag is not None),
        )

    # ---- share.X --------------------------------------------------------
    if share_host and host == share_host:
        if share.is_public:
            return RedirectResponse(
                url=_pages_host_target(
                    page, share.custom_slug or share.slug, pages_host, subpath
                ),
                status_code=301,
            )
        # Private Share → nur Owner / Admin (Cookie-Session zwingend)
        if user is None or user.auth_method != "session":
            raise NotFound("page", "Diese Seite existiert nicht.")
        if user.id != share.user_id and not can_see_others(db, user, share.user_id):
            raise NotFound("page", "Diese Seite existiert nicht.")
        if _page_password_required(share, request):
            return templates.TemplateResponse(
                "pages/unlock.html",
                {
                    "request": request,
                    "share": share,
                    "page": page,
                    "subpath": subpath,
                    "report_url": _report_url(db, "p", share),
                },
                status_code=401,
            )
        preview_host = _signed_preview_host(db)
        if preview_host:
            if not subpath and resolve_entry_file(page).suffix.lower() in (".html", ".htm"):
                _record_access(db, page, share.id, request)
            return _signed_preview_redirect(page, user, preview_host, subpath)
        redirect = _bundle_slash_redirect(
            page, f"/p/{share.custom_slug or share.slug}", subpath
        )
        if redirect is not None:
            return redirect
        if not subpath:
            _record_access(db, page, share.id, request)
        return _serve_raw(
            page, subpath, SANDBOX_CSP_HEADERS, db, f"s{share.id}", pdf=True
        )

    raise AppError(
        421,
        "WRONG_HOST",
        "Diese Seite ist nur über die konfigurierten Subdomains erreichbar.",
    )


@router.post("/p/{slug}/unlock")
def unlock_page(
    slug: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    password: Annotated[str, Form(...)],
):
    """Passwort-Gate. Setzt ein Unlock-Cookie und leitet zur Seite zurück."""
    share = shares_service.find_page_share_by_slug(db, slug)
    if share is None or not share.password_hash:
        raise NotFound("page", "Diese Seite existiert nicht.")
    if _is_share_expired(share):
        return _expired_response(request)
    if share.blocked_at is not None:
        return _blocked_response(request)
    if group_lock.is_offline(db, share.user_id):
        return _locked_response(request)
    _check_unlock_password(request, db, share, unlock_service.KIND_PAGE, password)

    target = f"/p/{share.custom_slug or share.slug}"
    response = RedirectResponse(url=target, status_code=303)
    _set_unlock_cookie(
        response, _page_unlock_cookie(share), share, unlock_service.KIND_PAGE, target
    )
    return response


# --- Folder-Share-Routen --------------------------------------------------

def _folder_breadcrumbs(db: Session, folder: Folder) -> list[Folder]:
    """Pfadliste von Wurzel bis (ohne ``folder`` selbst)."""
    crumbs: list[Folder] = []
    parent_id = folder.parent_id
    while parent_id is not None:
        parent = db.get(Folder, parent_id)
        if parent is None or parent.deleted_at is not None:
            break
        crumbs.insert(0, parent)
        parent_id = parent.parent_id
    return crumbs


def _render_folder_index(
    request: Request,
    db: Session,
    folder: Folder,
    share: FolderShare,
) -> Response:
    """Auto-Index: alle Subfolder + Pages des Ordners, deren primaere
    Share öffentlich (oder bei share.X owner-privat erlaubt) ist.

    Vereinfachte Sichtbarkeits-Regel: ein Eintrag erscheint im Index,
    wenn er mindestens eine ``is_public=true`` Share hat (Folders → erste
    public FolderShare, Pages → erste public PageShare). Die URL zeigt
    auf diese primaere Share.
    """
    subfolders_rows = db.execute(
        select(Folder, FolderShare)
        .join(FolderShare, FolderShare.folder_id == Folder.id)
        .where(
            Folder.parent_id == folder.id,
            Folder.deleted_at.is_(None),
            FolderShare.deleted_at.is_(None),
            FolderShare.is_public.is_(True),
        )
        .order_by(Folder.name, FolderShare.created_at.asc())
    ).all()
    # Dedup nach folder.id — erste public Share gewinnt
    seen_folders: set[int] = set()
    subfolder_links: list[tuple[Folder, FolderShare]] = []
    for f, s in subfolders_rows:
        if f.id in seen_folders:
            continue
        seen_folders.add(f.id)
        subfolder_links.append((f, s))

    page_rows = db.execute(
        select(Page, PageShare)
        .join(PageShare, PageShare.page_id == Page.id)
        .where(
            Page.folder_id == folder.id,
            Page.deleted_at.is_(None),
            PageShare.deleted_at.is_(None),
            PageShare.is_public.is_(True),
        )
        .order_by(func.lower(Page.title).asc(), Page.id.asc(), PageShare.created_at.asc())
    ).all()
    seen_pages: set[int] = set()
    page_links: list[tuple[Page, PageShare]] = []
    for p, s in page_rows:
        if p.id in seen_pages:
            continue
        seen_pages.add(p.id)
        page_links.append((p, s))

    breadcrumbs = _folder_breadcrumbs(db, folder)

    return templates.TemplateResponse(
        "pages/folder_index.html",
        {
            "request": request,
            "folder": folder,
            "share": share,
            "subfolder_links": subfolder_links,
            "page_links": page_links,
            "breadcrumbs": breadcrumbs,
            "report_url": _report_url(db, "f", share),
        },
    )


@router.get("/f/{slug}")
def serve_folder(
    slug: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    share = shares_service.find_folder_share_by_slug(db, slug)
    if share is None:
        raise NotFound("folder", "Dieser Ordner existiert nicht.")
    if visibility.is_expired(share):
        return _expired_response(request)
    if share.blocked_at is not None:
        return _blocked_response(request)
    if share.is_public and group_lock.is_offline(db, share.user_id):
        return _locked_response(request)

    folder = db.get(Folder, share.folder_id)
    if folder is None or folder.deleted_at is not None:
        raise NotFound("folder", "Dieser Ordner existiert nicht.")

    host = _hostname(request)
    share_host = (settings_repo.get_scalar(db, "share_host") or "").lower()
    pages_host = (settings_repo.get_scalar(db, "pages_host") or "").lower()

    # ---- pages.X --------------------------------------------------------
    if pages_host and host == pages_host:
        if not share.is_public:
            raise NotFound("folder", "Dieser Ordner existiert nicht.")
        if usage_limits.blocked(folder.user_id):
            return _traffic_response(request)
        usage.mark_delivery(request, user_id=folder.user_id)
        if _folder_password_required(share, request):
            return templates.TemplateResponse(
                "pages/folder_unlock.html",
                {
                    "request": request, "folder": folder, "share": share,
                    "report_url": _report_url(db, "f", share),
                },
                status_code=401,
            )
        return _render_folder_index(request, db, folder, share)

    # ---- share.X --------------------------------------------------------
    if share_host and host == share_host:
        if share.is_public:
            return RedirectResponse(
                url=f"https://{pages_host}/f/{share.custom_slug or share.slug}",
                status_code=301,
            )
        if user is None or user.auth_method != "session":
            raise NotFound("folder", "Dieser Ordner existiert nicht.")
        if user.id != share.user_id and not can_see_others(db, user, share.user_id):
            raise NotFound("folder", "Dieser Ordner existiert nicht.")
        if _folder_password_required(share, request):
            return templates.TemplateResponse(
                "pages/folder_unlock.html",
                {
                    "request": request, "folder": folder, "share": share,
                    "report_url": _report_url(db, "f", share),
                },
                status_code=401,
            )
        return _render_folder_index(request, db, folder, share)

    raise AppError(
        421, "WRONG_HOST",
        "Dieser Ordner ist nur über die konfigurierten Subdomains erreichbar.",
    )


@router.post("/f/{slug}/unlock")
def unlock_folder(
    slug: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    password: Annotated[str, Form(...)],
):
    share = shares_service.find_folder_share_by_slug(db, slug)
    if share is None or not share.password_hash:
        raise NotFound("folder", "Dieser Ordner existiert nicht.")
    if visibility.is_expired(share):
        return _expired_response(request)
    if share.blocked_at is not None:
        return _blocked_response(request)
    if group_lock.is_offline(db, share.user_id):
        return _locked_response(request)
    _check_unlock_password(request, db, share, unlock_service.KIND_FOLDER, password)

    target = f"/f/{share.custom_slug or share.slug}"
    response = RedirectResponse(url=target, status_code=303)
    _set_unlock_cookie(
        response, _folder_unlock_cookie(share), share, unlock_service.KIND_FOLDER, target
    )
    return response


# --- Owner-Preview-Routen -------------------------------------------------
#
# Erlauben dem Owner (Cookie-only), eine Page oder einen Folder ohne Share
# zu sehen — z.B. unmittelbar nach dem Upload, bevor eine Share angelegt
# wurde, oder für rein private Inhalte.

@router.get("/preview/p/{page_id}")
def preview_page(
    page_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Owner-Vorschau einer Page (kein Share-Slug, kein Public-Access)."""
    if user is None or user.auth_method != "session":
        raise NotFound("page", "Diese Seite existiert nicht.")
    return _preview_page_internal(page_id, None, request, db, user)


@router.get("/preview/p/{page_id}/{subpath:path}")
def preview_page_asset(
    page_id: int,
    subpath: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    if user is None or user.auth_method != "session":
        raise NotFound("page", "Diese Seite existiert nicht.")
    return _preview_page_internal(page_id, subpath, request, db, user)


def _preview_page_internal(
    page_id: int,
    subpath: str | None,
    request: Request,
    db: Session,
    user: CurrentUser,
) -> Response:
    page = db.get(Page, page_id)
    if page is None or page.deleted_at is not None:
        raise NotFound("page", "Diese Seite existiert nicht.")
    if page.user_id != user.id and not can_see_others(db, user, page.user_id):
        raise NotFound("page", "Diese Seite existiert nicht.")
    preview_host = _signed_preview_host(db)
    if preview_host:
        return _signed_preview_redirect(page, user, preview_host, subpath)
    redirect = _bundle_slash_redirect(page, f"/preview/p/{page_id}", subpath)
    if redirect is not None:
        return redirect
    # Vorschau zählt nicht in die Public-Stats.
    return _serve_raw(page, subpath, SANDBOX_CSP_HEADERS, db, pdf=True)


# --- Signierte Vorschau auf pages.X ---------------------------------------
#
# Ziel der 302-Umleitungen oben. Kein Cookie — Berechtigung steckt allein
# im Token; Owner/Admin-Status und Page werden trotzdem live geprüft, damit
# ein gesperrter User oder eine gelöschte Page sofort nicht mehr erreichbar ist.

@router.get("/pv/{token}")
def signed_preview_root(token: str, request: Request):
    return RedirectResponse(url=f"/pv/{token}/", status_code=301)


@router.get("/pv/{token}/{subpath:path}")
def signed_preview(
    token: str,
    subpath: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    preview_host = _signed_preview_host(db)
    if preview_host is None or _hostname(request) != preview_host:
        raise NotFound("page", "Diese Seite existiert nicht.")
    claims = preview_tokens.verify(token)
    if claims is None:
        raise AppError(403, "PREVIEW_LINK_INVALID", "Der Vorschau-Link ist abgelaufen oder ungültig.")
    page_id, user_id = claims
    page = db.get(Page, page_id)
    viewer = db.get(User, user_id)
    if (
        page is None
        or page.deleted_at is not None
        or viewer is None
        or viewer.deleted_at is not None
        or not viewer.is_active
        or (viewer.id != page.user_id and viewer.role != "admin")
    ):
        raise NotFound("page", "Diese Seite existiert nicht.")
    return _serve_raw(page, subpath, CSP_HEADERS, db, pdf=True)


# --- Ansicht eines gespeicherten Stands auf pages.X ------------------------
#
# „Seite mit diesem Stand öffnen“ (routers/responses.py): die Lehrkraft sieht
# die Seite so, wie das Kind sie ausgefüllt hat — nur lesend. Wie bei /pv/
# steckt die Berechtigung allein im Token; Besitz, Stufe und Stand werden bei
# jedem Aufruf frisch geprüft.

def _response_view(token: str, request: Request, db: Session):
    preview_host = _signed_preview_host(db)
    if preview_host is None or _hostname(request) != preview_host:
        raise NotFound("page", "Diese Seite existiert nicht.")
    claims = preview_tokens.verify_response(token)
    if claims is None:
        raise AppError(403, "PREVIEW_LINK_INVALID", "Der Link ist abgelaufen oder ungültig.")
    share_id, response_id, user_id = claims
    share = db.get(PageShare, share_id)
    row = db.get(ShareResponse, response_id)
    viewer = db.get(User, user_id)
    page = db.get(Page, share.page_id) if share is not None else None
    if (
        share is None
        or share.deleted_at is not None
        or share.user_id != user_id
        or share.responses_mode != "collect"
        or not responses_service.is_enabled(db)
        or row is None
        or row.share_id != share.id
        or viewer is None
        or viewer.deleted_at is not None
        or not viewer.is_active
        or page is None
        or page.deleted_at is not None
    ):
        raise NotFound("page", "Diese Seite existiert nicht.")
    return share, row, page


@router.get("/rv/{token}")
def response_view_root(token: str):
    return RedirectResponse(url=f"/rv/{token}/", status_code=301)


@router.get("/rv/{token}/" + responses_service.RESERVED_DIR + "/state")
def response_view_state(
    token: str, request: Request, db: Annotated[Session, Depends(get_db)]
):
    _share, row, page = _response_view(token, request, db)
    return JSONResponse(
        envelope(
            {
                "state": row.state,
                "code": row.code,
                "page_version": row.page_version,
                "active_version": page.active_version,
                "updated_at": row.updated_at,
                "submitted_at": row.submitted_at,
            }
        ).model_dump(mode="json"),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/rv/{token}/{subpath:path}")
def response_view(
    token: str,
    subpath: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    share, _row, page = _response_view(token, request, db)
    path = resolve_entry_file(page) if not subpath else resolve_asset(page, subpath)
    if path.suffix.lower() not in (".html", ".htm"):
        return _serve_raw(page, subpath, CSP_HEADERS)
    tag = responses_service.script_tag(
        share, "view", subpath, base=f"/rv/{token}/{responses_service.RESERVED_DIR}"
    )
    return Response(
        content=responses_service.inject_script(path.read_bytes(), tag),
        media_type="text/html; charset=utf-8",
        headers={**CSP_HEADERS, "Cache-Control": "no-store"},
    )


@router.get("/preview/f/{folder_id}")
def preview_folder(
    folder_id: int,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    """Owner-Vorschau eines Folders (Index, kein Public-Access).

    Im Gegensatz zur Public-Auslieferung listet die Vorschau alle Pages
    des Folders auf, unabhängig vom Sharing-Status.
    """
    if user is None or user.auth_method != "session":
        raise NotFound("folder", "Dieser Ordner existiert nicht.")
    folder = db.get(Folder, folder_id)
    if folder is None or folder.deleted_at is not None:
        raise NotFound("folder", "Dieser Ordner existiert nicht.")
    if folder.user_id != user.id and not can_see_others(db, user, folder.user_id):
        raise NotFound("folder", "Dieser Ordner existiert nicht.")

    subfolders = db.execute(
        select(Folder).where(
            Folder.parent_id == folder.id, Folder.deleted_at.is_(None)
        ).order_by(Folder.name)
    ).scalars().all()
    pages = db.execute(
        select(Page).where(
            Page.folder_id == folder.id, Page.deleted_at.is_(None)
        ).order_by(func.lower(Page.title).asc(), Page.id.asc())
    ).scalars().all()
    breadcrumbs = _folder_breadcrumbs(db, folder)
    return templates.TemplateResponse(
        "pages/folder_index.html",
        {
            "request": request,
            "folder": folder,
            "share": None,                        # Vorschau-Modus
            "subfolder_links": [(f, None) for f in subfolders],
            "page_links": [(p, None) for p in pages],
            "breadcrumbs": breadcrumbs,
            "preview_mode": True,
        },
    )
