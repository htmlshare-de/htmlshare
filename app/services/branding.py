"""Custom PWA-Icons + Branding-Assets.

Lehrkräfte/Schulen können ein eigenes Quell-PNG hochladen; daraus werden
die vier PWA-Pflichtgrößen generiert. Custom-Icons liegen im persistenten
``uploads``-Volume unter ``_branding/icons/``, damit sie Container-Rebuilds
überleben.

Lookup-Reihenfolge bei Auslieferung:
1. ``/app/uploads/_branding/icons/icon-<size>.png`` (Custom)
2. ``/app/static/icons/icon-<size>.png`` (Build-Default aus gen.py)
"""
from __future__ import annotations

import io
import logging
import os
from pathlib import Path

from PIL import Image

from ..exceptions import AppError, ValidationError

log = logging.getLogger(__name__)

UPLOAD_ROOT = Path(os.environ.get("UPLOAD_ROOT", "/app/uploads"))
BRANDING_DIR = UPLOAD_ROOT / "_branding" / "icons"
STATIC_DIR = Path("app/static/icons")

# (Dateiname, Pixel, padding für maskable)
ICON_SPECS: list[tuple[str, int, float]] = [
    ("icon-192.png", 192, 0.0),
    ("icon-512.png", 512, 0.0),
    ("icon-512-maskable.png", 512, 0.10),  # 80%-Safe-Zone
    ("apple-touch-icon.png", 180, 0.0),
]

MAX_SOURCE_SIZE = 5 * 1024 * 1024  # 5 MB Hardlimit Source-PNG


def icon_path(filename: str) -> Path:
    """Liefert den Pfad zum Icon — Custom überschreibt Default."""
    custom = BRANDING_DIR / filename
    if custom.exists():
        return custom
    return STATIC_DIR / filename


def has_custom_icons() -> bool:
    """True wenn min. ein Custom-Icon existiert."""
    return BRANDING_DIR.exists() and any(
        (BRANDING_DIR / name).exists() for name, _, _ in ICON_SPECS
    )


def save_custom_icons(source_bytes: bytes) -> dict:
    """Generiert die vier Icon-Größen aus einem Quell-PNG und speichert sie.

    Returns ein Dict mit den geschriebenen Dateinamen + Bytes-Größen.
    """
    if len(source_bytes) > MAX_SOURCE_SIZE:
        raise AppError(413, "ICON_TOO_LARGE", "Icon-Datei darf max. 5 MB sein.")

    try:
        src = Image.open(io.BytesIO(source_bytes))
    except Exception as exc:
        raise ValidationError("Konnte das Bild nicht öffnen — bitte als PNG hochladen.") from exc

    # Auf RGBA normalisieren, damit Maskable mit transparentem Rand klappt
    src = src.convert("RGBA")
    # Quadratisch zuschneiden auf kleinste Kante
    w, h = src.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    src = src.crop((left, top, left + side, top + side))

    BRANDING_DIR.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {}
    for filename, target_size, padding_ratio in ICON_SPECS:
        if padding_ratio > 0:
            # Maskable: Motiv ins Inner-80%-Quadrat skalieren, Rest transparent
            inset = int(target_size * padding_ratio)
            inner = target_size - 2 * inset
            resized = src.resize((inner, inner), Image.LANCZOS)
            out = Image.new("RGBA", (target_size, target_size), (255, 255, 255, 0))
            out.paste(resized, (inset, inset), resized)
        else:
            out = src.resize((target_size, target_size), Image.LANCZOS)
        out.save(BRANDING_DIR / filename, format="PNG", optimize=True)
        written[filename] = (BRANDING_DIR / filename).stat().st_size
        log.info("Custom-Icon geschrieben: %s (%s Bytes)", filename, written[filename])

    return written


def clear_custom_icons() -> int:
    """Löscht alle Custom-Icons; danach greifen die Build-Defaults."""
    if not BRANDING_DIR.exists():
        return 0
    count = 0
    for filename, _, _ in ICON_SPECS:
        p = BRANDING_DIR / filename
        if p.exists():
            p.unlink()
            count += 1
    return count
