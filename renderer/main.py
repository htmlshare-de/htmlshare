"""Vorschau-Renderer: macht aus einer hochgeladenen Seite ein Bildschirmfoto.

Ein Prozess, ein Endpunkt. Der Dienst kennt weder Datenbank noch
App-Geheimnisse; das Upload-Verzeichnis ist nur lesend eingehängt.

Die Seite wird unter der erfundenen Adresse ``http://vorschau.invalid/``
geladen. **Jede** Anfrage des Browsers wird abgefangen: Dateien der Seite
kommen direkt aus dem Versions-Verzeichnis, alles andere läuft durch
``netfilter`` (externe Ziele erlaubt, interne gesperrt). Chromium selbst
hängt an einem toten Proxy — was nicht abgefangen wird, läuft ins Leere.

"""
from __future__ import annotations

import asyncio
import base64
import hmac
import logging
import mimetypes
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote, unquote, urljoin, urlsplit

from fastapi import FastAPI, Header
from fastapi.responses import JSONResponse, Response
from playwright.async_api import (
    Browser,
    Playwright,
    Route,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)
from pydantic import BaseModel, Field

import netfilter

log = logging.getLogger("renderer")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))
# httpx schreibt bei INFO jede abgerufene Adresse samt Pfad und Parametern mit.
# Bei Links aus der Linksammlung gehört das nicht ins Protokoll.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

UPLOAD_ROOT = Path(os.environ.get("UPLOAD_ROOT", "/data/uploads"))
RENDERER_TOKEN = os.environ.get("RENDERER_TOKEN", "")

LOCAL_HOST = "vorschau.invalid"
VIEWPORT = {"width": 1280, "height": 720}
LOAD_TIMEOUT_MS = 10_000
SETTLE_MS = 1_500
SCREENSHOT_TIMEOUT_MS = 5_000
TOTAL_TIMEOUT_S = 20
MAX_EXTERNAL_REQUESTS = 80
RENDERS_PER_BROWSER = 50

_DIR_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/v\d{1,6}$"
)

_CHROMIUM_ARGS = [
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--dns-prefetch-disable",
    "--disable-background-networking",
    "--disable-dev-shm-usage",
    "--mute-audio",
]
# Toter Proxy: nichts lauscht auf Port 9. ``<-loopback>`` nimmt Chromium die
# eingebaute Ausnahme für localhost.
_DEAD_PROXY = {"server": "http://127.0.0.1:9", "bypass": "<-loopback>"}
_INIT_SCRIPT = (
    "for (const k of ['RTCPeerConnection','webkitRTCPeerConnection','RTCDataChannel'])"
    " { try { delete window[k]; } catch (e) {} }"
    # SCORM-Pakete: stille Platzhalter-
    # Schnittstelle, damit die erste Lerneinheit ohne Lernplattform startet
    # statt auf „LMS nicht gefunden“ zu warten. Speichert nichts.
    ";(function(){var t=function(){return 'true'},e=function(){return ''},z=function(){return '0'};"
    "var a12={LMSInitialize:t,LMSFinish:t,LMSGetValue:e,LMSSetValue:t,LMSCommit:t,"
    "LMSGetLastError:z,LMSGetErrorString:e,LMSGetDiagnostic:e};"
    "var a04={Initialize:t,Terminate:t,GetValue:e,SetValue:t,Commit:t,"
    "GetLastError:z,GetErrorString:e,GetDiagnostic:e};"
    "try{if(!('API' in window))Object.defineProperty(window,'API',{value:a12});"
    "if(!('API_1484_11' in window))Object.defineProperty(window,'API_1484_11',{value:a04});}catch(x){}})();"
)


class RenderError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class RenderIn(BaseModel):
    dir: str = Field(..., max_length=80)
    entry: str = Field(..., min_length=1, max_length=500)


class RenderUrlIn(BaseModel):
    url: str = Field(..., min_length=8, max_length=2000)


# --- Fremde Adressen (Linksammlung) -------
SITE_IMAGE_MAX_BYTES = 5 * 1024 * 1024
ICON_MAX_BYTES = 500 * 1024
ICON_CANDIDATES = 3
TITLE_MAX = 200
# Reserve am Ende des Auftrags: Bild der Seite und Favicon holen, ohne das
# fertige Bildschirmfoto an die Zeitgrenze zu verlieren.
EXTRAS_RESERVE_S = 6.0
_META_SCRIPT = """
(() => {
  const abs = (u) => { try { return new URL(u, document.baseURI).href; } catch (e) { return null; } };
  const meta = (sel) => {
    const el = document.querySelector(sel);
    return el && el.content ? abs(el.content) : null;
  };
  const rel = (l) => (l.getAttribute('rel') || '').toLowerCase();
  const links = [...document.querySelectorAll('link[rel][href]')];
  const touch = links.filter((l) => rel(l).includes('apple-touch-icon')).map((l) => abs(l.href));
  const icons = links.filter((l) => rel(l).split(/\\s+/).includes('icon')).map((l) => abs(l.href));
  return {
    image: meta('meta[property="og:image"]') || meta('meta[name="og:image"]')
      || meta('meta[name="twitter:image"]') || meta('meta[property="twitter:image"]'),
    icons: [...touch, ...icons].filter(Boolean),
  };
})()
"""


class _State:
    playwright: Playwright | None = None
    browser: Browser | None = None
    renders = 0
    lock = asyncio.Lock()


state = _State()


def _use_sandbox() -> bool:
    return os.environ.get("CHROMIUM_SANDBOX", "1").lower() not in ("0", "false", "no")


async def _launch() -> None:
    assert state.playwright is not None
    state.browser = await state.playwright.chromium.launch(
        headless=True,
        chromium_sandbox=_use_sandbox(),
        args=_CHROMIUM_ARGS,
        proxy=_DEAD_PROXY,
    )
    state.renders = 0


async def _restart_browser() -> None:
    old, state.browser = state.browser, None
    if old is not None:
        try:
            await asyncio.wait_for(old.close(), 5)
        except Exception:  # hängt oder ist schon weg — neuer Prozess reicht
            log.warning("Browser ließ sich nicht sauber schließen.")
    await _launch()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if not RENDERER_TOKEN:
        # Kein Absturz in Dauerschleife — der Dienst läuft, lehnt aber alles ab.
        log.error("RENDERER_TOKEN ist nicht gesetzt: /render antwortet mit 503.")
    state.playwright = await async_playwright().start()
    await _launch()
    log.info("Renderer bereit (Sandbox: %s).", _use_sandbox())
    try:
        yield
    finally:
        if state.browser is not None:
            await state.browser.close()
        await state.playwright.stop()


app = FastAPI(title="HTMLShare-Renderer", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.exception_handler(RenderError)
async def _render_error_handler(_request, exc: RenderError) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status
    )


# --- Pfade -------------------------------------------------------------------

def resolve_base(rel_dir: str) -> Path:
    """``<uuid>/v<n>`` → Versions-Verzeichnis unter ``UPLOAD_ROOT``."""
    if not _DIR_RE.match(rel_dir):
        raise RenderError(422, "PATH_INVALID", "Ungültiges Verzeichnis.")
    base = (UPLOAD_ROOT / rel_dir).resolve()
    try:
        base.relative_to(UPLOAD_ROOT.resolve())
    except ValueError as exc:
        raise RenderError(422, "PATH_INVALID", "Ungültiges Verzeichnis.") from exc
    if not base.is_dir():
        raise RenderError(422, "PATH_INVALID", "Verzeichnis nicht gefunden.")
    return base


def resolve_inside(base: Path, subpath: str) -> Path | None:
    """Datei unterhalb von ``base`` oder ``None`` (Ausbruch, fehlt, Verzeichnis)."""
    if "\x00" in subpath:
        return None
    candidate = (base / subpath.lstrip("/")).resolve()
    try:
        candidate.relative_to(base)
    except ValueError:
        return None
    return candidate if candidate.is_file() else None


def _content_type(path: Path) -> str:
    if path.suffix.lower() in (".html", ".htm"):
        return "text/html; charset=utf-8"
    mime, _ = mimetypes.guess_type(path.name)
    return mime or "application/octet-stream"


# --- Rendern -----------------------------------------------------------------

async def _render(base: Path, entry: str) -> bytes:
    assert state.browser is not None
    external = 0

    async def handle(route: Route) -> None:
        nonlocal external
        request = route.request
        try:
            parts = urlsplit(request.url)
            if parts.hostname == LOCAL_HOST:
                path = resolve_inside(base, unquote(parts.path))
                if path is None:
                    await route.fulfill(status=404, body="")
                else:
                    await route.fulfill(
                        status=200,
                        body=path.read_bytes(),
                        headers={"content-type": _content_type(path)},
                    )
                return
            external += 1
            if external > MAX_EXTERNAL_REQUESTS:
                raise netfilter.Blocked("Zu viele Abrufe.")
            fetched = await asyncio.wait_for(
                netfilter.fetch_external(client, request.method, request.url, request.headers),
                netfilter.FETCH_TIMEOUT,
            )
            await route.fulfill(status=fetched.status, headers=fetched.headers, body=fetched.body)
        except (netfilter.Blocked, asyncio.TimeoutError) as exc:
            log.debug("Gesperrt: %s (%s)", request.url[:200], exc)
            await _abort(route)
        except Exception:
            # Seite/Kontext schon geschlossen oder unerwarteter Fehler: die
            # einzelne Anfrage scheitert, der Render läuft weiter.
            await _abort(route)

    client = netfilter.new_client()
    context = await state.browser.new_context(
        viewport=VIEWPORT,
        device_scale_factor=1,
        color_scheme="light",
        reduced_motion="reduce",
        service_workers="block",
        accept_downloads=False,
        locale="de-DE",
    )
    try:
        await context.add_init_script(_INIT_SCRIPT)
        await context.route("**/*", handle)
        page = await context.new_page()
        page.on("dialog", lambda dialog: asyncio.ensure_future(_quiet(dialog.dismiss())))
        context.on(
            "page",
            lambda popup: asyncio.ensure_future(_quiet(popup.close())) if popup is not page else None,
        )
        url = f"http://{LOCAL_HOST}/{quote(entry)}"
        try:
            await page.goto(url, wait_until="load", timeout=LOAD_TIMEOUT_MS)
        except Exception as exc:
            # Zeitgrenze beim Laden: fotografieren, was bis dahin steht.
            # Ist gar nichts angekommen, scheitert das Bildschirmfoto unten.
            log.info("Laden unvollständig (%s): %s", entry, type(exc).__name__)
            if page.url in ("", "about:blank"):
                raise RenderError(500, "RENDER_FAILED", "Seite ließ sich nicht laden.") from exc
        await page.wait_for_timeout(SETTLE_MS)
        return await page.screenshot(type="png", timeout=SCREENSHOT_TIMEOUT_MS)
    finally:
        try:
            await asyncio.wait_for(context.close(), 5)
        except Exception:
            state.renders = RENDERS_PER_BROWSER  # erzwingt Neustart vor dem nächsten Render
        await client.aclose()


def _b64(data: bytes | None) -> str | None:
    return base64.b64encode(data).decode("ascii") if data else None


def _header(fetched: netfilter.Fetched, name: str) -> str:
    return next((v for k, v in fetched.headers.items() if k.lower() == name), "")


async def _fetch_image(
    client, url: str, headers: dict[str, str], max_bytes: int, timeout: float
) -> bytes | None:
    """Bild über den Netzfilter holen; ``None`` bei Sperre, Fehler, falschem Typ.

    SVG bleibt außen vor: Die App wandelt mit Pillow um, das kein SVG liest.
    """
    if timeout <= 0.5:
        return None
    try:
        fetched = await asyncio.wait_for(
            netfilter.fetch_external(client, "GET", url, headers, max_bytes=max_bytes), timeout
        )
    except (netfilter.Blocked, asyncio.TimeoutError):
        return None
    ctype = _header(fetched, "content-type").split(";", 1)[0].strip().lower()
    if fetched.status != 200 or not fetched.body:
        return None
    if not (ctype.startswith("image/") or ctype in ("", "application/octet-stream")):
        return None
    if "svg" in ctype:
        return None
    return fetched.body


async def _render_url(url: str) -> dict:
    """Fremde Adresse abbilden: Bildschirmfoto, Titel, Bild der Seite, Favicon.

    Anders als ``_render`` gibt es hier keine lokalen Dateien: **Jeder** Abruf,
    auch der erste, läuft durch ``netfilter``. Die Weiterleitungen der
    Startadresse werden vorab aufgelöst, damit der Browser die Zieladresse
    lädt und relative Pfade stimmen.
    """
    assert state.browser is not None
    loop = asyncio.get_running_loop()
    deadline = loop.time() + TOTAL_TIMEOUT_S - 1.0
    external = 0

    async def handle(route: Route) -> None:
        nonlocal external
        request = route.request
        try:
            external += 1
            if external > MAX_EXTERNAL_REQUESTS:
                raise netfilter.Blocked("Zu viele Abrufe.")
            fetched = await asyncio.wait_for(
                netfilter.fetch_external(client, request.method, request.url, request.headers),
                netfilter.FETCH_TIMEOUT,
            )
            await route.fulfill(status=fetched.status, headers=fetched.headers, body=fetched.body)
        except Exception:
            await _abort(route)

    client = netfilter.new_client()
    context = await state.browser.new_context(
        viewport=VIEWPORT,
        device_scale_factor=1,
        color_scheme="light",
        reduced_motion="reduce",
        service_workers="block",
        accept_downloads=False,
        locale="de-DE",
    )
    out: dict = {
        "status": 0, "final_url": url, "title": None,
        "screenshot": None, "site_image": None, "icon": None,
    }
    try:
        await context.add_init_script(_INIT_SCRIPT)
        await context.route("**/*", handle)
        page = await context.new_page()
        page.on("dialog", lambda dialog: asyncio.ensure_future(_quiet(dialog.dismiss())))
        context.on(
            "page",
            lambda popup: asyncio.ensure_future(_quiet(popup.close())) if popup is not page else None,
        )
        # Dieselbe Kennung wie der Browser — der Renderer gibt sich nicht als
        # etwas anderes aus. Seiten, die automatische Abrufe sperren, bekommen
        # in der App eine Kachel ohne Bildschirmfoto.
        agent = await page.evaluate("navigator.userAgent")
        headers = {
            "user-agent": agent,
            "accept": "text/html,application/xhtml+xml,image/*;q=0.8,*/*;q=0.5",
            "accept-language": "de-DE,de;q=0.9,en;q=0.5",
        }
        try:
            final_url, first = await asyncio.wait_for(
                netfilter.resolve_final(client, url, headers), LOAD_TIMEOUT_MS / 1000
            )
        except netfilter.Blocked as exc:
            raise RenderError(422, "URL_BLOCKED", "Adresse nicht abrufbar.") from exc
        except asyncio.TimeoutError as exc:
            raise RenderError(504, "RENDER_TIMEOUT", "Zeitgrenze überschritten.") from exc
        out["status"], out["final_url"] = first.status, final_url
        ctype = _header(first, "content-type").split(";", 1)[0].strip().lower()
        image_headers = {**headers, "accept": "image/*,*/*;q=0.5"}
        origin_icon = urljoin(final_url, "/favicon.ico")

        if first.status >= 400:
            return out
        if ctype.startswith("image/") and "svg" not in ctype:
            # Die Adresse ist selbst ein Bild.
            if len(first.body) <= SITE_IMAGE_MAX_BYTES:
                out["site_image"] = _b64(first.body)
            return out
        if "html" not in ctype:
            # PDF, Download und Ähnliches: kein Bildschirmfoto, nur das Favicon.
            out["icon"] = _b64(await _fetch_image(
                client, origin_icon, image_headers, ICON_MAX_BYTES, netfilter.FETCH_TIMEOUT))
            return out

        meta: dict = {"image": None, "icons": []}
        try:
            await page.goto(final_url, wait_until="load", timeout=LOAD_TIMEOUT_MS)
        except Exception as exc:
            log.info("Laden unvollständig (%s): %s", urlsplit(final_url).hostname, type(exc).__name__)
        if page.url not in ("", "about:blank"):
            await page.wait_for_timeout(SETTLE_MS)
            try:
                out["title"] = (" ".join((await page.title()).split()))[:TITLE_MAX] or None
                meta = await page.evaluate(_META_SCRIPT)
            except Exception:
                pass  # Seite navigiert gerade weiter: ohne Titel und Bild-Adressen
            try:
                out["screenshot"] = _b64(
                    await page.screenshot(type="png", timeout=SCREENSHOT_TIMEOUT_MS)
                )
            except Exception as exc:
                log.info("Bildschirmfoto gescheitert: %s", type(exc).__name__)
            out["final_url"] = page.url

        # Bild der Seite und Favicon holt der Renderer-Prozess, nicht der Browser.
        def left() -> float:
            return min(netfilter.FETCH_TIMEOUT, deadline - loop.time())

        image_url = meta.get("image") if isinstance(meta, dict) else None
        if isinstance(image_url, str) and image_url.startswith(("http://", "https://")):
            out["site_image"] = _b64(await _fetch_image(
                client, image_url, image_headers, SITE_IMAGE_MAX_BYTES, left()))
        icons = [u for u in (meta.get("icons") or []) if isinstance(u, str)][:ICON_CANDIDATES - 1]
        for candidate in [*icons, urljoin(out["final_url"], "/favicon.ico")]:
            if not candidate.startswith(("http://", "https://")):
                continue
            data = await _fetch_image(client, candidate, image_headers, ICON_MAX_BYTES, left())
            if data:
                out["icon"] = _b64(data)
                break
        return out
    finally:
        try:
            await asyncio.wait_for(context.close(), 5)
        except Exception:
            state.renders = RENDERS_PER_BROWSER  # erzwingt Neustart vor dem nächsten Render
        await client.aclose()


async def _abort(route: Route) -> None:
    try:
        await route.abort("blockedbyclient")
    except Exception:
        pass


async def _quiet(awaitable) -> None:
    try:
        await awaitable
    except Exception:
        pass


@app.post("/render")
async def render(
    payload: RenderIn,
    x_renderer_token: str | None = Header(default=None),
) -> Response:
    if not RENDERER_TOKEN:
        raise RenderError(503, "NOT_CONFIGURED", "RENDERER_TOKEN ist nicht gesetzt.")
    if not x_renderer_token or not hmac.compare_digest(
        x_renderer_token.encode(), RENDERER_TOKEN.encode()
    ):
        raise RenderError(401, "UNAUTHORIZED", "Token fehlt oder ist falsch.")
    base = resolve_base(payload.dir)
    if resolve_inside(base, payload.entry) is None:
        raise RenderError(422, "PATH_INVALID", "Einstiegsdatei nicht gefunden.")

    async with state.lock:  # ein Render zur Zeit
        if state.browser is None or not state.browser.is_connected() \
                or state.renders >= RENDERS_PER_BROWSER:
            await _restart_browser()
        state.renders += 1
        try:
            png = await asyncio.wait_for(_render(base, payload.entry), TOTAL_TIMEOUT_S)
        except (asyncio.TimeoutError, PlaywrightTimeoutError) as exc:
            # Auch ein hängendes Bildschirmfoto (Endlosschleife im Skript).
            await _restart_browser()
            raise RenderError(504, "RENDER_TIMEOUT", "Zeitgrenze überschritten.") from exc
        except RenderError:
            raise
        except Exception as exc:
            log.warning("Render fehlgeschlagen (%s/%s): %r", payload.dir, payload.entry, exc)
            await _restart_browser()
            raise RenderError(500, "RENDER_FAILED", "Seite ließ sich nicht rendern.") from exc
    return Response(content=png, media_type="image/png")


@app.post("/render-url")
async def render_url(
    payload: RenderUrlIn,
    x_renderer_token: str | None = Header(default=None),
) -> JSONResponse:
    """Fremde Webseite abbilden (Linksammlung). Antwort als JSON, Bilder base64."""
    if not RENDERER_TOKEN:
        raise RenderError(503, "NOT_CONFIGURED", "RENDERER_TOKEN ist nicht gesetzt.")
    if not x_renderer_token or not hmac.compare_digest(
        x_renderer_token.encode(), RENDERER_TOKEN.encode()
    ):
        raise RenderError(401, "UNAUTHORIZED", "Token fehlt oder ist falsch.")
    parts = urlsplit(payload.url)
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        raise RenderError(422, "URL_INVALID", "Nur http- und https-Adressen.")

    async with state.lock:  # ein Auftrag zur Zeit, gemeinsam mit /render
        if state.browser is None or not state.browser.is_connected() \
                or state.renders >= RENDERS_PER_BROWSER:
            await _restart_browser()
        state.renders += 1
        try:
            result = await asyncio.wait_for(_render_url(payload.url), TOTAL_TIMEOUT_S + 5)
        except (asyncio.TimeoutError, PlaywrightTimeoutError) as exc:
            await _restart_browser()
            raise RenderError(504, "RENDER_TIMEOUT", "Zeitgrenze überschritten.") from exc
        except RenderError:
            raise
        except Exception as exc:
            log.warning("Abbilden fehlgeschlagen (%s): %r", parts.hostname, exc)
            await _restart_browser()
            raise RenderError(500, "RENDER_FAILED", "Seite ließ sich nicht abbilden.") from exc
    return JSONResponse(result)


@app.get("/healthz")
async def healthz() -> dict:
    return {"status": "ok"}
