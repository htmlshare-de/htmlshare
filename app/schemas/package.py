"""Schemata für Inhalts-Pakete (``*.htmlshare.zip``).

Ein Paket ist eine ZIP mit ``manifest.json`` im Wurzelverzeichnis und
lesbar benannten Ordnern/Seiten daneben. Es entsteht beim Export und beim
Versand an Kolleg:innen und wird über ``POST /api/v1/imports/zip`` bzw.
das Annehmen einer Sendung wieder eingespielt.

``format_version`` wird nur hochgezählt, wenn ein älterer Import das
Paket **falsch** verstehen würde. Zusätzliche Felder sind erlaubt und
werden ignoriert (vorwärtskompatibel).
"""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

PACKAGE_FORMAT = "htmlshare-package"
PACKAGE_FORMAT_VERSION = 1
MANIFEST_NAME = "manifest.json"
META_DIR = ".htmlshare"
PACKAGE_SUFFIX = ".htmlshare.zip"


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


class PackageFile(_Lenient):
    """Eine Datei einer Seite — ``path`` relativ zum Seiten-Verzeichnis."""

    path: str = Field(min_length=1, max_length=500)
    size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class PackageTemplate(_Lenient):
    """Vermerk „Vorlage aus Mein Wissen“ (ADR 0015). Nur das Einspielen einer
    Sicherung macht daraus wieder eine Vorlage; Postkorb und Paket-Import
    legen eine normale Seite an."""

    key: str = Field(min_length=1, max_length=60)
    title: Optional[str] = Field(default=None, max_length=200)
    use_when: Optional[str] = Field(default=None, max_length=300)


class PackagePage(_Lenient):
    type: Literal["page"]
    title: str = Field(min_length=1, max_length=200)
    path: str = Field(min_length=1, max_length=1000)
    entry_file: str = Field(min_length=1, max_length=500)
    cover: Optional[str] = Field(default=None, max_length=200)
    files: List[PackageFile] = Field(min_length=1)
    # Art der Seite (seit SCORM). Fehlt bei
    # älteren Paketen; "scorm" wird beim Import neu ausgewertet. "video"
    #: Startdatei ist eine ``.mp4``; ein
    # Import vor 0.29 lehnt ein solches Paket als ungültig ab. "youtube":
    # Startdatei ist ``youtube.json`` (seit 0.42; ältere Importe lehnen ab).
    kind: Optional[Literal["html", "scorm", "video", "youtube"]] = None
    # „Als PDF speichern“ war für diese Seite an.
    # Fehlt bei älteren Paketen — dann bleibt der Knopf aus.
    pdf: Optional[bool] = None
    # Herkunft für „Links reparieren“:
    # ``{"slugs": [...]}``. Absichtlich ``Any`` — geprüft wird nachsichtig in
    # ``services/relink.clean_slugs``, ein kaputter Wert bricht nie den Import.
    origin: Optional[Any] = None
    template: Optional[PackageTemplate] = None


class PackageFolder(_Lenient):
    type: Literal["folder"]
    name: str = Field(min_length=1, max_length=120)
    path: str = Field(min_length=1, max_length=1000)
    children: List["PackageNode"] = []


PackageNode = Annotated[Union[PackageFolder, PackagePage], Field(discriminator="type")]
PackageFolder.model_rebuild()


class PackageManifest(_Lenient):
    format: Literal["htmlshare-package"]
    format_version: int = Field(ge=1)
    created_at: datetime
    generator: dict = {}
    exported_by: Optional[str] = None
    # Hosts der Quell-Instanz ``{"pages_host", "share_host"}``; geprüft in
    # ``services/relink.clean_hosts``.
    source: Optional[Any] = None
    items: List[PackageNode] = Field(min_length=1)


class ExportRequest(BaseModel):
    """Mehrfachauswahl für ``POST /api/v1/exports``."""

    page_ids: List[int] = Field(default=[], max_length=500)
    folder_ids: List[int] = Field(default=[], max_length=500)
