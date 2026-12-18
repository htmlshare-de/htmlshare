"""SCORM-Pakete: Schalter, Erkennung und Auswertung von ``imsmanifest.xml``.

Ein SCORM-Paket ist eine ZIP mit
``imsmanifest.xml`` im Wurzelverzeichnis. Die Auswertung macht daraus ein
kleines JSON (``page_versions.scorm``), aus dem die Abspielseite das
Inhaltsverzeichnis baut:

.. code-block:: json

    {"format": 1, "standard": "1.2", "title": "…", "organization": "ORG",
     "items": [{"key": "I1", "title": "…", "href": "sco1/index.html",
                "mastery_score": 80, "data_from_lms": "", "children": []}],
     "sequencing_xml": "", "warnings": []}

Das Manifest kommt aus einer hochgeladenen Datei und ist nicht
vertrauenswürdig: gelesen wird mit ``defusedxml`` (keine Entitäten, keine
externen Verweise), Längen und Anzahl sind gedeckelt, jede Startdatei muss
im Paket liegen. Sequencing-Regeln (SCORM 2004) werden nur als Rohtext für
eine spätere Ausbaustufe aufgehoben, nicht ausgewertet.
"""
from __future__ import annotations

import posixpath
from typing import Any, Iterable
from urllib.parse import unquote

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException
from sqlalchemy.orm import Session
from xml.etree.ElementTree import Element, ParseError, tostring

from ..exceptions import AppError
from . import settings as settings_repo

MANIFEST_NAME = "imsmanifest.xml"
FORMAT = 1

MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_KEY_LEN = 100
MAX_TITLE_LEN = 200
MAX_TEXT_LEN = 4096
MAX_DEPTH = 10
MAX_SEQUENCING_BYTES = 256 * 1024
MAX_WARNINGS = 20

_XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"


# --- Schalter ---------------------------------------------------------------

def is_enabled(db: Session) -> bool:
    """Admin-Schalter ``scorm_enabled`` (Standard aus)."""
    return bool(settings_repo.get_scalar(db, "scorm_enabled", False))


def max_upload_bytes(db: Session) -> int:
    mb = int(settings_repo.get_scalar(db, "scorm_max_upload_mb", 50) or 50)
    return max(1, mb) * 1024 * 1024


def max_scos(db: Session) -> int:
    return max(1, int(settings_repo.get_scalar(db, "scorm_max_scos", 200) or 200))


# --- Fehler -----------------------------------------------------------------

def invalid(reason: str) -> AppError:
    return AppError(
        422,
        "SCORM_INVALID",
        f"Das ist kein gültiges SCORM-Paket: {reason}",
        field="file",
    )


# --- Erkennung --------------------------------------------------------------

def manifest_member(names: Iterable[str]) -> str | None:
    """Name des Manifests im ZIP-Wurzelverzeichnis (Groß/klein egal) oder ``None``."""
    for name in names:
        if name.lower() == MANIFEST_NAME:
            return name
    return None


# --- Auswertung -------------------------------------------------------------

def _local(tag: Any) -> str:
    if not isinstance(tag, str):
        return ""
    return tag.rsplit("}", 1)[-1]


def _children(el: Element, name: str) -> list[Element]:
    return [c for c in el if _local(c.tag) == name]


def _child(el: Element, name: str) -> Element | None:
    for c in el:
        if _local(c.tag) == name:
            return c
    return None


def _attr(el: Element, name: str) -> str | None:
    """Attribut per lokalem Namen (``adlcp:scormtype`` == ``scormType``)."""
    lname = name.lower()
    for key, value in el.attrib.items():
        if _local(key).lower() == lname:
            return value
    return None


def _text(el: Element | None, limit: int = MAX_TEXT_LEN) -> str:
    if el is None:
        return ""
    return " ".join("".join(el.itertext()).split())[:limit]


def _join_base(base: str, part: str | None) -> str:
    part = (part or "").strip()
    if not part:
        return base
    if base and not base.endswith("/"):
        base += "/"
    return base + part


def _detect_standard(root: Element) -> str:
    meta = _child(root, "metadata")
    version = _text(_child(meta, "schemaversion")) if meta is not None else ""
    v = version.lower()
    if "1.2" in v:
        return "1.2"
    if "4th" in v:
        return "2004-4"
    if "3rd" in v:
        return "2004-3"
    if "2004" in v or "cam 1.3" in v:
        return "2004-3"
    # Kein (lesbares) schemaversion: Namensräume entscheiden.
    blob = " ".join(
        [str(root.tag)]
        + [str(k) for el in root.iter() for k in el.attrib.keys()]
        + [str(el.tag) for el in root.iter()]
    ).lower()
    if "adlcp_rootv1p2" in blob:
        return "1.2"
    if "adlcp_v1p3" in blob or "imsss" in blob:
        return "2004-3"
    return "1.2"


def _normalize_launch(href: str) -> tuple[str, str]:
    """``(pfad, rest)`` — Pfad ohne Query/Anker, normalisiert; ``rest`` = ``?…``/``#…``."""
    cut = len(href)
    for sep in ("?", "#"):
        idx = href.find(sep)
        if idx != -1:
            cut = min(cut, idx)
    path, rest = href[:cut], href[cut:]
    path = unquote(path.replace("\\", "/")).strip()
    if path.startswith("/") or "://" in path or path.startswith("//"):
        raise invalid(f"Startdatei '{href[:120]}' liegt außerhalb des Pakets.")
    norm = posixpath.normpath(path)
    if norm in ("", ".") or norm.startswith("../") or norm == "..":
        raise invalid(f"Startdatei '{href[:120]}' liegt außerhalb des Pakets.")
    return norm, rest


def _with_parameters(rest: str, parameters: str | None) -> str:
    p = (parameters or "").strip()
    if not p:
        return rest
    if p.startswith("#"):
        return rest + p
    p = p.lstrip("?&")
    if not p:
        return rest
    frag = ""
    if "#" in rest:
        rest, frag = rest.split("#", 1)
        frag = "#" + frag
    if rest.startswith("?"):
        return f"{rest}&{p}{frag}"
    return f"?{p}{frag}"


def _number(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        return float(value.strip())
    except ValueError:
        return None


def parse_manifest(data: bytes, files: Iterable[str], *, max_items: int = 200) -> dict:
    """Wertet ``imsmanifest.xml`` aus; wirft ``SCORM_INVALID`` (422) mit Klartext.

    ``files``: alle Dateien des Pakets (ZIP-Namen, ``/`` als Trenner).
    """
    if len(data) > MAX_MANIFEST_BYTES:
        raise invalid("imsmanifest.xml ist zu groß.")
    try:
        root = SafeET.fromstring(data)
    except DefusedXmlException as exc:
        raise invalid("imsmanifest.xml enthält nicht erlaubte XML-Konstrukte.") from exc
    except (ParseError, ValueError) as exc:
        raise invalid("imsmanifest.xml ist kein lesbares XML.") from exc
    if _local(root.tag) != "manifest":
        raise invalid("imsmanifest.xml enthält kein <manifest>.")

    file_set = {f.replace("\\", "/") for f in files if not f.endswith("/")}
    warnings: list[str] = []

    def warn(msg: str) -> None:
        if len(warnings) < MAX_WARNINGS:
            warnings.append(msg)

    standard = _detect_standard(root)
    manifest_base = (root.get(_XML_BASE) or "").strip()

    # --- Ressourcen -------------------------------------------------------
    resources: dict[str, dict] = {}
    res_root = _child(root, "resources")
    if res_root is not None:
        res_base = _join_base(manifest_base, res_root.get(_XML_BASE))
        for res in _children(res_root, "resource"):
            ident = (res.get("identifier") or "").strip()
            if not ident:
                continue
            href = (res.get("href") or "").strip()
            base = _join_base(res_base, res.get(_XML_BASE))
            resources[ident] = {
                "href": _join_base(base, href) if href else "",
                "type": (_attr(res, "scormtype") or "").lower(),
            }

    # --- Organisation -----------------------------------------------------
    orgs_el = _child(root, "organizations")
    orgs = _children(orgs_el, "organization") if orgs_el is not None else []
    org = None
    if orgs:
        default = (orgs_el.get("default") or "").strip() if orgs_el is not None else ""
        org = next((o for o in orgs if (o.get("identifier") or "") == default), orgs[0])

    keys: set[str] = set()
    count = 0

    def make_item(key: str, title: str, href: str | None, extra: dict) -> dict:
        nonlocal count
        key = key.strip()[:MAX_KEY_LEN]
        if not key:
            raise invalid("Eine Lerneinheit hat keine Kennung (identifier).")
        if key in keys:
            raise invalid(f"Die Kennung '{key}' kommt mehrfach vor.")
        keys.add(key)
        if href is not None:
            count += 1
            if count > max_items:
                raise invalid(f"Das Paket hat mehr als {max_items} Lerneinheiten.")
        return {
            "key": key,
            "title": (title or key)[:MAX_TITLE_LEN],
            "href": href,
            **extra,
            "children": [],
        }

    def resolve(identifierref: str, parameters: str | None, key: str) -> str | None:
        res = resources.get(identifierref)
        if res is None or not res["href"]:
            warn(f"Einheit '{key[:60]}': Ressource '{identifierref[:60]}' ohne Startdatei übersprungen.")
            return None
        path, rest = _normalize_launch(res["href"])
        if path not in file_set:
            raise invalid(f"Die Startdatei '{path[:120]}' fehlt im Paket.")
        return path + _with_parameters(rest, parameters)

    def walk(el: Element, depth: int) -> list[dict]:
        if depth > MAX_DEPTH:
            raise invalid("Das Inhaltsverzeichnis ist zu tief verschachtelt.")
        out: list[dict] = []
        for it in _children(el, "item"):
            if (it.get("isvisible") or "true").strip().lower() == "false":
                # Unsichtbare Einheiten startet der Navigator nicht an.
                continue
            key = it.get("identifier") or ""
            ref = (it.get("identifierref") or "").strip()
            href = resolve(ref, it.get("parameters"), key) if ref else None
            mastery = _number(_text(_child(it, "masteryscore")) or None)
            item = make_item(
                key,
                _text(_child(it, "title"), MAX_TITLE_LEN),
                href,
                {
                    "mastery_score": mastery,
                    "data_from_lms": _text(_child(it, "datafromlms"))
                    or _text(_child(it, "dataFromLMS")),
                },
            )
            item["children"] = walk(it, depth + 1)
            if item["href"] is None and not item["children"]:
                continue
            out.append(item)
        return out

    title = ""
    if org is not None:
        title = _text(_child(org, "title"), MAX_TITLE_LEN)
        items = walk(org, 1)
    else:
        items = []
    if not items:
        # Pakete ohne Organisation: jede SCO-Ressource wird eine Einheit.
        for ident, res in resources.items():
            if res["type"] == "sco" and res["href"]:
                items.append(
                    make_item(
                        ident,
                        ident,
                        resolve(ident, None, ident),
                        {"mastery_score": None, "data_from_lms": ""},
                    )
                )
    if count == 0:
        raise invalid("Es gibt keine startbare Lerneinheit.")

    # --- Sequencing (nur aufheben) ---------------------------------------
    seq_parts: list[str] = []
    seq_size = 0
    for el in root.iter():
        if _local(el.tag) in ("sequencing", "sequencingCollection"):
            chunk = tostring(el, encoding="unicode")
            seq_size += len(chunk)
            if seq_size > MAX_SEQUENCING_BYTES:
                warn("Sequencing-Regeln zu umfangreich, nicht gespeichert.")
                seq_parts = []
                break
            seq_parts.append(chunk)

    return {
        "format": FORMAT,
        "standard": standard,
        "title": title,
        "organization": (org.get("identifier") or "") if org is not None else "",
        "items": items,
        "sequencing_xml": "\n".join(seq_parts),
        "warnings": warnings,
    }


# --- Hilfen für Aufrufer ----------------------------------------------------

def launchable(manifest: dict | None) -> list[dict]:
    """Startbare Einheiten in Manifest-Reihenfolge (Tiefensuche)."""
    out: list[dict] = []

    def walk(items: list[dict]) -> None:
        for it in items:
            if it.get("href"):
                out.append(it)
            walk(it.get("children") or [])

    walk((manifest or {}).get("items") or [])
    return out


def first_launch_path(manifest: dict) -> str:
    """Startdatei der ersten Einheit ohne Query/Anker (wird ``entry_file``)."""
    first = launchable(manifest)[0]["href"]
    path, _rest = _normalize_launch(first)
    return path


def sco_count(manifest: dict | None) -> int:
    return len(launchable(manifest))


def zip_names(buffer: bytes) -> list[str] | None:
    """Namensliste einer ZIP oder ``None``, wenn es keine lesbare ZIP ist."""
    import io
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(buffer)) as zf:
            return zf.namelist()
    except (zipfile.BadZipFile, OSError, ValueError):
        return None


def is_scorm_zip(buffer: bytes) -> bool:
    """True, wenn die ZIP ein ``imsmanifest.xml`` im Wurzelverzeichnis hat."""
    names = zip_names(buffer)
    return bool(names) and manifest_member(names) is not None


def manifest_from_zip(buffer: bytes, *, max_items: int) -> dict:
    """Manifest aus einer ZIP lesen und auswerten (vor dem Entpacken)."""
    import io
    import zipfile

    try:
        zf = zipfile.ZipFile(io.BytesIO(buffer))
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise invalid("Die Datei ist keine lesbare ZIP-Datei.") from exc
    with zf:
        names = zf.namelist()
        member = manifest_member(names)
        if member is None:
            raise invalid("imsmanifest.xml fehlt im Wurzelverzeichnis der ZIP.")
        info = zf.getinfo(member)
        if info.file_size > MAX_MANIFEST_BYTES:
            raise invalid("imsmanifest.xml ist zu groß.")
        with zf.open(info) as fh:
            data = fh.read(MAX_MANIFEST_BYTES + 1)
    return parse_manifest(data, names, max_items=max_items)
