"""Rollenbezogene Hilfe (``docs/hilfe``) und Erklärvideos.

- ``/hilfe/themen`` Übersicht der eigenen Bereiche, ``/hilfe/themen/<bereich>/<seite>``
- ``/hilfe/zu?pfad=…`` „Hilfe zu dieser Seite“ → passende Seite oder Übersicht
- ``/hilfe/neu`` Neuigkeiten, ``/hilfe/bilder/…``, ``/hilfe/videos/…`` (mit Anmeldung)
- ``/info/video/<name>`` öffentlich, nur bei ``help_video_public`` und nie
  für den Bereich ``admin``
- ``/info/hilfe``, ``/info/hilfe/<seite>``, ``/info/hilfe/bilder/<datei>`` und
  ``/sitemap.xml`` öffentlich, nur solange ``help_svc.public_active`` gilt
 ; nur der Bereich der Lehrkräfte

Rundgang und „Anleitung als Text“ (``/hilfe``) bleiben in ``web.py``.
"""
import re
from typing import Annotated
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from ..db import get_db
from ..deps import CurrentUser, get_optional_user
from ..services import help as help_svc
from ..services import settings as settings_repo
from ..services import signup as signup_svc
from .web import _ctx, templates

router = APIRouter(include_in_schema=False)

_NOT_FOUND = HTTPException(
    status_code=404,
    detail={"error": {"code": "NOT_FOUND", "message": "Diese Hilfeseite gibt es nicht."}},
)


def _area_or_404(user: CurrentUser, area: str) -> None:
    # Fremde Bereiche antworten wie unbekannte: 404, kein Hinweis auf Admin-Seiten.
    if area not in help_svc.areas_for(user.user):
        raise _NOT_FOUND


@router.get("/hilfe/themen", response_class=HTMLResponse)
def help_index(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    areas = help_svc.areas_for(user.user)
    return templates.TemplateResponse(
        "hilfe/themen.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            # Zeile „auch ohne Anmeldung lesbar“ im Bereich der Lehrkräfte
            "help_public_active": help_svc.public_active(db),
            "sections": [
                {
                    "area": a,
                    "name": help_svc.AREAS[a],
                    "pages": help_svc.pages_in(a),
                    "videos": [
                        {**v, "public": help_svc.video_public(db, v["name"])}
                        for v in help_svc.videos_for(a)
                    ],
                }
                for a in areas
            ],
        },
    )


@router.get("/hilfe/zu")
def help_for_route(
    pfad: str = "",
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    page = help_svc.page_for_route(pfad, help_svc.areas_for(user.user))
    return RedirectResponse(url=page.url if page else "/hilfe/themen", status_code=303)


@router.get("/hilfe/neu", response_class=HTMLResponse)
def help_news(
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    return templates.TemplateResponse(
        "hilfe/neu.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "news": help_svc.news_for(help_svc.areas_for(user.user)),
        },
    )


@router.get("/hilfe/themen/{area}/{slug}", response_class=HTMLResponse)
def help_page(
    area: str,
    slug: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    if user is None:
        return RedirectResponse(url="/", status_code=303)
    _area_or_404(user, area)
    page = help_svc.get_page(area, slug)
    if page is None or slug == "index":
        raise _NOT_FOUND
    return templates.TemplateResponse(
        "hilfe/seite.html",
        {
            **_ctx(request, db, user.user),
            "user": user.user,
            "page": page,
            "area_name": help_svc.AREAS[area],
            "siblings": help_svc.pages_in(area),
            "video": help_svc.video_for_page(area, slug),
        },
    )


# Hinter der Anmeldung darf kein Proxy die Dateien vorhalten; was ohne
# Anmeldung hinausgeht, darf einen Tag zwischengespeichert werden.
_CACHE_PRIVATE = "private, max-age=3600"
_CACHE_PUBLIC_FILE = "public, max-age=86400"
_CACHE_PUBLIC_PAGE = "public, max-age=300"
_CACHE_SITEMAP = "public, max-age=3600"


def _media(kind: str, *parts: str, cache: str = _CACHE_PRIVATE) -> FileResponse:
    found = help_svc.media_path(kind, *parts)
    if found is None:
        raise _NOT_FOUND
    path, media_type = found
    # FileResponse beantwortet Range-Anfragen (Vorspulen im Video).
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": cache})


@router.get("/hilfe/bilder/{area}/{name}")
def help_image(
    area: str,
    name: str,
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    if user is None:
        raise _NOT_FOUND
    _area_or_404(user, area)
    return _media("bilder", area, name)


def _video_of(filename: str) -> help_svc.HelpVideo:
    """``lehrkraefte.mp4`` / ``lehrkraefte-poster.jpg`` / ``lehrkraefte.de.vtt`` → Video."""
    video = help_svc.video_of_file(filename)
    if video is None:
        raise _NOT_FOUND
    return video


@router.get("/hilfe/videos/{name}")
def help_video(
    name: str,
    user: Annotated[CurrentUser | None, Depends(get_optional_user)] = None,
):
    if user is None:
        raise _NOT_FOUND
    _area_or_404(user, _video_of(name).area)
    return _media("videos", name)


# --- Öffentlich (ohne Anmeldung) ------------------------------------------------


@router.get("/info/video/{video}", response_class=HTMLResponse)
def public_video_page(
    video: str,
    request: Request,
    db: Annotated[Session, Depends(get_db)],
):
    if not help_svc.video_public(db, video):
        raise _NOT_FOUND
    return templates.TemplateResponse(
        "hilfe/video_oeffentlich.html",
        {**_ctx(request, db), "video": help_svc.video(video)},
    )


@router.get("/info/video/{video}/datei/{name}")
def public_video_file(
    video: str,
    name: str,
    db: Annotated[Session, Depends(get_db)],
):
    # Nur die Dateien genau dieses Videos, nie die eines anderen.
    if not help_svc.video_public(db, video) or _video_of(name).name != video:
        raise _NOT_FOUND
    return _media("videos", name, cache=_CACHE_PUBLIC_FILE)


# --- Öffentliche Hilfe ----------------------
#
# Eine schmale Ansicht auf die Lehrkräfte-Hilfe, ohne Anmeldung. Solange
# ``public_active`` nicht gilt, antworten alle vier Adressen mit demselben 404
# wie ``/info/video/<name>`` bei ausgeschaltetem Schalter. Wer angemeldet
# ist, bekommt dieselbe Seite: Die Routen lesen bewusst kein Konto.

_GET = ["GET", "HEAD"]


def _public_help_or_404(db: Session) -> help_svc.PublicHelp:
    if not help_svc.public_active(db):
        raise _NOT_FOUND
    return help_svc.public_help(db)


def _public_ctx(request: Request, db: Session, public: help_svc.PublicHelp) -> dict:
    """Schlanker Kontext: nur was die Seiten ohne Anmeldung brauchen."""
    share_host = str(settings_repo.get_scalar(db, "share_host", "") or "") or request.url.netloc
    return {
        "request": request,
        "app_name": settings_repo.get_scalar(db, "app_name", "HTMLShare"),
        "theme_color": settings_repo.get_scalar(db, "theme_color", "#0d6efd"),
        "base_url": f"https://{share_host}",
        "signup_enabled": signup_svc.enabled(db),
        "contact_name": str(settings_repo.get_scalar(db, "admin_contact_name", "") or "").strip(),
        "contact_email": str(settings_repo.get_scalar(db, "admin_contact_email", "") or "").strip(),
        "source_url": settings_repo.source_url(db),
        "public": public,
    }


def _public_head(ctx: dict, db: Session, page: help_svc.PublicPage | None = None) -> dict:
    """Beschreibung, maßgebliche Adresse und Vorschaubild für den Seitenkopf."""
    base = ctx["base_url"]
    # Vorschaubild: das Video der Seite, sonst das Überblick-Video, sonst
    # das Symbol der Instanz. Videos zählen nur, wenn sie öffentlich sind.
    video = help_svc.public_help_video(db, page.slug) if page is not None else None
    if video is None or not video["has_poster"]:
        video = next(
            (v for v in help_svc.public_help_videos(db) if v["name"] == help_svc.PUBLIC_AREA), None
        )
    if video is not None and video["has_poster"]:
        image = f"/info/video/{video['name']}/datei/{video['name']}-poster.jpg"
    else:
        image = "/branding/icon-512.png"
    public: help_svc.PublicHelp = ctx["public"]
    return {
        "meta_description": page.description if page is not None else public.description,
        "canonical": base + (page.url if page is not None else help_svc.PUBLIC_URL),
        "og_image": base + image,
    }


@router.api_route("/info/hilfe", methods=_GET, response_class=HTMLResponse)
def public_help_index(request: Request, db: Annotated[Session, Depends(get_db)]):
    public = _public_help_or_404(db)
    ctx = _public_ctx(request, db, public)
    return templates.TemplateResponse(
        "hilfe/oeffentlich_themen.html",
        {**ctx, **_public_head(ctx, db), "videos": help_svc.public_help_videos(db)},
        headers={"Cache-Control": _CACHE_PUBLIC_PAGE},
    )


@router.api_route("/info/hilfe/bilder/{name}", methods=_GET)
def public_help_image(name: str, db: Annotated[Session, Depends(get_db)]):
    # Nur ein Dateiname; der Ordner ``lehrkraefte`` steht fest im Dienst.
    found = help_svc.public_image(db, name) if help_svc.public_active(db) else None
    if found is None:
        raise _NOT_FOUND
    path, media_type = found
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": _CACHE_PUBLIC_FILE})


@router.api_route("/info/hilfe/{slug}", methods=_GET, response_class=HTMLResponse)
def public_help_page(slug: str, request: Request, db: Annotated[Session, Depends(get_db)]):
    public = _public_help_or_404(db)
    ctx = _public_ctx(request, db, public)
    page = help_svc.public_page(db, slug)
    if page is None:
        # Dieselbe Seite für alles, was es hier nicht gibt: unbekannt, nicht
        # öffentlich, Funktion aus, Admin-Bereich.
        return templates.TemplateResponse("hilfe/oeffentlich_fehlt.html", ctx, status_code=404)
    return templates.TemplateResponse(
        "hilfe/oeffentlich_seite.html",
        {**ctx, **_public_head(ctx, db, page), "page": page, "video": help_svc.public_help_video(db, slug)},
        headers={"Cache-Control": _CACHE_PUBLIC_PAGE},
    )


@router.api_route("/sitemap.xml", methods=_GET)
def sitemap(request: Request, db: Annotated[Session, Depends(get_db)]):
    """Nur die Übersicht und die gerade öffentlichen Hilfeseiten."""
    public = _public_help_or_404(db)
    base = _public_ctx(request, db, public)["base_url"] + help_svc.PUBLIC_URL
    entries = [(base, public.updated)] + [(f"{base}/{p.slug}", p.updated) for p in public.pages]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, updated in entries:
        lastmod = f"<lastmod>{updated}</lastmod>" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", updated) else ""
        lines.append(f"  <url><loc>{xml_escape(loc)}</loc>{lastmod}</url>")
    lines.append("</urlset>")
    return Response(
        "\n".join(lines) + "\n",
        media_type="application/xml",
        headers={"Cache-Control": _CACHE_SITEMAP},
    )
