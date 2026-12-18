"""Generiert PWA-Platzhalter-Icons.

Aufruf einmal beim Docker-Build:
    python app/static/icons/gen.py

Erzeugt:
- icon-192.png
- icon-512.png
- icon-512-maskable.png (80%-Safe-Zone für Android-Adaptive-Icons)
- apple-touch-icon.png (180px)

Betreiber können diese Dateien nach dem Bauen durch eigene Icons ersetzen.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

OUT_DIR = Path(__file__).parent
BG_COLOR = (13, 110, 253)  # #0d6efd — Bootstrap-Primary
FG_COLOR = (255, 255, 255)
TEXT = "HS"  # HTMLShare


def _font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Versuche DejaVu (in python-slim vorhanden); sonst PIL-Default."""
    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _draw_icon(size: int, *, padding_ratio: float = 0.0) -> Image.Image:
    """Quadratisches Icon mit zentriertem Text und abgerundeten Ecken.

    ``padding_ratio`` schiebt das Motiv nach innen (für Maskable-Variante).
    """
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    inset = int(size * padding_ratio)
    corner = int(size * 0.18)
    rect = [inset, inset, size - inset, size - inset]
    draw.rounded_rectangle(rect, radius=corner, fill=BG_COLOR)

    # Textgröße so wählen, dass er die Inset-Box füllt
    inner_size = size - 2 * inset
    font = _font(int(inner_size * 0.5))
    bbox = draw.textbbox((0, 0), TEXT, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (size - tw) / 2 - bbox[0]
    ty = (size - th) / 2 - bbox[1]
    draw.text((tx, ty), TEXT, fill=FG_COLOR, font=font)
    return img


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _draw_icon(192).save(OUT_DIR / "icon-192.png")
    _draw_icon(512).save(OUT_DIR / "icon-512.png")
    _draw_icon(512, padding_ratio=0.10).save(OUT_DIR / "icon-512-maskable.png")
    _draw_icon(180).save(OUT_DIR / "apple-touch-icon.png")
    print(f"[icons] geschrieben: {[p.name for p in OUT_DIR.glob('*.png')]}")


if __name__ == "__main__":
    main()
