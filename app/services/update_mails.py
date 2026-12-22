"""Gestaltete Update-Infos: Vorlagen je Release.

Eine Vorlage ist ein Ordner unter ``app/templates/mail/updates/<kennung>/`` mit
``vorlage.json`` (Steckbrief), ``mail.html`` (erbt von ``_rahmen.html``) und
Bildern. Sie kommt mit dem Release auf jede Instanz und wird im Admin-Bereich
nur ausgewählt. Bilder gehen im Versand als eingebettete Anhänge (``cid:``)
mit, in der Vorschau stehen sie als ``data:`` im HTML. Kein Zählpixel, keine
Klick-Zählung, keine fremden Adressen.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from sqlalchemy.orm import Session

from ..exceptions import AppError
from .. import version as version_mod
from . import api_tokens as api_tokens_service
from . import group_settings
from . import knowledge as knowledge_service
from . import links as links_service
from . import mcp_tools as mcp_service
from . import scorm as scorm_service
from . import settings as settings_repo
from . import transfers as transfers_service
from . import updates as updates_service
from . import video as video_service
from . import video_jobs as video_jobs_service
from . import legal as legal_service
from . import youtube as youtube_service
from . import ytfetch as ytfetch_service
from .mail import Attachment, _mail_templates

ROOT = Path(__file__).resolve().parent.parent / "templates" / "mail" / "updates"
ID_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+-[a-z0-9-]{1,40}$")
IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg"}
MAX_IMAGE_BYTES = 300 * 1024
SWITCHES = (
    "mcp", "video", "video_convert", "links", "feedback", "scorm", "transfers", "auto_update",
    "youtube", "youtube_offline", "knowledge",
)
# Schriftangabe für Inline-Styles der Vorlagen (Mailprogramme lesen kein <style>).
FONT = "font-family:-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif;"


@dataclass(frozen=True)
class Template:
    id: str
    title: str
    subject: str  # mit Platzhalter ``{app_name}``
    since: tuple[int, int, int]
    needs: tuple[str, ...]
    images: dict[str, str] = field(default_factory=dict)  # Name → Datei


@dataclass(frozen=True)
class Rendered:
    html: str
    inline: list[Attachment]


def _version_tuple(value: str) -> tuple[int, int, int]:
    """``0.36.1-dev`` → ``(0, 36, 1)``; Entwicklungsstände zählen wie ihre Version."""
    m = re.match(r"^v?(\d+)\.(\d+)\.(\d+)", (value or "").strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (0, 0, 0)


def _load(folder: Path) -> Template | None:
    if not ID_RE.match(folder.name):
        return None
    meta = json.loads((folder / "vorlage.json").read_text(encoding="utf-8"))
    images = dict(meta.get("bilder") or {})
    return Template(
        id=folder.name,
        title=str(meta["titel"]),
        subject=str(meta["betreff"]),
        since=_version_tuple(str(meta["ab_version"])),
        needs=tuple(meta.get("braucht") or ()),
        images=images,
    )


@lru_cache(maxsize=1)
def all_templates() -> tuple[Template, ...]:
    """Alle Vorlagen im Repo, neueste zuerst (nach Version, dann Kennung)."""
    if not ROOT.is_dir():
        return ()
    found = [t for d in ROOT.iterdir() if d.is_dir() and (t := _load(d)) is not None]
    return tuple(sorted(found, key=lambda t: (t.since, t.id), reverse=True))


def switches(db: Session, group: int | None) -> dict[str, bool]:
    """Welche Funktionen an sind — mit den Werten der Gruppe oder der Instanz."""
    with group_settings.scope(db, group):
        return {
            "mcp": bool(mcp_service.is_enabled(db) and api_tokens_service.is_enabled(db)),
            "video": bool(video_service.is_enabled(db)),
            # Umwandlung an und der Dienst eingerichtet (ADR 0013).
            "video_convert": bool(
                video_jobs_service.is_enabled(db) and video_jobs_service.configured()
            ),
            "links": bool(links_service.is_enabled(db)),
            "feedback": bool(
                settings_repo.get_scalar(db, "feedback_enabled", False)
                and settings_repo.get_scalar(db, "feedback_recipient", "")
            ),
            "scorm": bool(scorm_service.is_enabled(db)),
            "transfers": bool(transfers_service.is_enabled(db)),
            # Zeitplan für automatische Updates an (instanzweit).
            "auto_update": bool(
                updates_service.is_enabled(db) and updates_service.auto_config(db).enabled
            ),
            "youtube": bool(youtube_service.is_enabled(db)),
            # Offline-Kopie an und Abrufdienst wie Umwandlung eingerichtet (ADR 0014).
            "youtube_offline": bool(
                youtube_service.offline_enabled(db)
                and ytfetch_service.configured()
                and video_jobs_service.configured()
            ),
            # Mein Wissen an (ADR 0015); ob ein Konto es abgeschaltet hat, zählt hier nicht.
            "knowledge": knowledge_service.setting_on(db),
            # Die Nutzungsbedingungen sind (noch) die mitgelieferte Vorlage,
            # ein Update ersetzt sie also durch die neueste Fassung.
            "terms_template": _terms_follow_template(db),
        }


def _terms_follow_template(db: Session) -> bool:
    stored = settings_repo.get_scalar(db, "terms_text", "") or ""
    if not stored:
        return True  # wird beim ersten Aufruf mit der Vorlage gefüllt
    version = legal_service.compute_version(stored)
    current = legal_service.compute_version(legal_service.DEFAULT_TERMS_TEXT)
    return version == current or version in legal_service.PREVIOUS_DEFAULT_VERSIONS


def _subject(db: Session, template: Template) -> str:
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    return template.subject.replace("{app_name}", str(app_name))


def available(db: Session, group: int | None) -> list[dict]:
    """Vorlagen, die Version und Schalter erlauben — für die Auswahl im Admin-Bereich."""
    running = _version_tuple(version_mod.APP_VERSION)
    on = switches(db, group)
    return [
        {"id": t.id, "titel": t.title, "betreff": _subject(db, t)}
        for t in all_templates()
        if t.since <= running and all(on.get(n, False) for n in t.needs)
    ]


def _unknown() -> AppError:
    return AppError(
        422,
        "UPDATE_TEMPLATE_UNKNOWN",
        "Diese Vorlage gibt es auf dieser Instanz nicht.",
        field="template",
    )


def get(db: Session, template_id: str, group: int | None) -> Template:
    """Eine erlaubte Vorlage — sonst 422 ``UPDATE_TEMPLATE_UNKNOWN``."""
    allowed = {item["id"] for item in available(db, group)}
    for t in all_templates():
        if t.id == template_id and t.id in allowed:
            return t
    raise _unknown()


def _cid(template: Template, name: str, share_host: str) -> str:
    host = re.sub(r"[^a-z0-9.-]", "", (share_host or "").lower()) or "htmlshare.invalid"
    return f"{name}.{template.id}@{host}"


def render(
    db: Session,
    template_id: str,
    subject: str,
    group: int | None,
    *,
    preview: bool,
) -> Rendered:
    """HTML der Vorlage und ihre eingebetteten Bilder.

    ``preview=True``: Bilder als ``data:`` im HTML, keine Anhänge.
    Sonst ``cid:``-Verweise und je Bild ein ``Attachment`` mit ``cid``.
    """
    template = get(db, template_id, group)
    folder = ROOT / template.id
    share_host = str(settings_repo.get_scalar(db, "share_host", "") or "")
    app_name = settings_repo.get_scalar(db, "app_name", "HTMLShare") or "HTMLShare"
    inline: list[Attachment] = []
    sources: dict[str, str] = {}
    for name, filename in template.images.items():
        path = folder / filename
        data = path.read_bytes()
        ctype = IMAGE_TYPES[path.suffix.lower()]
        if preview:
            sources[name] = f"data:{ctype};base64," + base64.b64encode(data).decode("ascii")
        else:
            cid = _cid(template, name, share_host)
            sources[name] = f"cid:{cid}"
            inline.append(Attachment(filename=filename, content_type=ctype, data=data, cid=cid))

    def bild(name: str) -> str:
        return sources[name]

    def url(path: str = "/") -> str:
        return f"https://{share_host}{path if path.startswith('/') else '/' + path}"

    html = _mail_templates.env.get_template(f"mail/updates/{template.id}/mail.html").render(
        subject=subject,
        app_name=app_name,
        on=switches(db, group),
        bild=bild,
        url=url,
        F=FONT,
    )
    return Rendered(html=html, inline=inline)
