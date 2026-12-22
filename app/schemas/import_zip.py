"""Schemata für den Struktur-Import (`POST /api/v1/imports/zip`).

Eine hochgeladene ZIP wird auf das System gespiegelt: jeder Ordner-Pfad
in der ZIP wird ein virtueller ``Folder``, jede ``.html``/``.htm``-Datei
eine eigene ``Page`` (Onepager). Nicht-HTML-Einträge werden übersprungen
und in ``skipped`` zurückgemeldet.
"""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, PrivateAttr, model_validator


class ImportSkipped(BaseModel):
    """Ein nicht importierter ZIP-Eintrag (für die Ergebnis-Zusammenfassung)."""

    path: str
    reason: str


class LinkReport(BaseModel):
    """Links zwischen Seiten eines Pakets.

    ``repairable``: Links auf Seiten, von denen du jetzt eine eigene,
    öffentlich freigegebene Kopie hast. ``private_targets``: Ziel gehört dir,
    hat aber keine öffentliche Freigabe. ``external``: Ziel wurde nicht
    mitgeschickt. ``page_ids``: Seiten mit reparierbaren Links.
    """

    repairable: int = 0
    private_targets: int = 0
    external: int = 0
    pages_affected: int = 0
    page_ids: List[int] = []


class ImportSummary(BaseModel):
    """Ergebnis eines Struktur-Imports."""

    # ``package``: ZIP mit ``manifest.json`` (Export/Postkorb), sonst Struktur-Import.
    mode: Literal["package", "structure"] = "structure"
    target_folder_id: int | None = None
    folders_created: int = 0
    pages_created: int = 0
    # Oberste neu angelegte Elemente (nur Paket-Import) — fürs Hervorheben im UI.
    root_folder_ids: List[int] = []
    root_page_ids: List[int] = []
    skipped: List[ImportSkipped] = []
    # Links zwischen den Seiten; ``None``, wenn das Paket keine Herkunft hatte.
    links: Optional[LinkReport] = None
    # Verweise auf mitgeschickte Videos, die beim Einspielen sofort auf die
    # eigene Kopie umgebogen wurden.
    videos_linked: int = 0
    # Nur intern (nicht in der Antwort): angelegte Seiten, Herkunft übernommen.
    _created_page_ids: List[int] = PrivateAttr(default_factory=list)
    _origin_recorded: bool = PrivateAttr(default=False)
    _templates_created: int = PrivateAttr(default=0)


class RelinkRequest(BaseModel):
    """``POST /api/v1/pages/relink`` — Seiten-IDs **oder** ein Ordner (rekursiv)."""

    page_ids: List[int] = Field(default=[], max_length=500)
    folder_id: Optional[int] = None

    @model_validator(mode="after")
    def _one_of(self):
        if bool(self.page_ids) == (self.folder_id is not None):
            raise ValueError("Bitte entweder page_ids oder folder_id angeben.")
        return self


class RelinkVersion(BaseModel):
    page_id: int
    version: int


class RelinkResult(BaseModel):
    pages_changed: int = 0
    links_rewritten: int = 0
    private_targets: int = 0
    external: int = 0
    versions: List[RelinkVersion] = []
