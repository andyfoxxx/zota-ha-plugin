"""Generate Home Assistant brand images for the zota_lux integration.

Produces custom_components/zota_lux/brand/:
    icon.png / icon@2x.png       — square tile (ZOTA orange + white wordmark)
    logo.png / logo@2x.png       — wordmark for light backgrounds (dark text)
    dark_logo.png / dark_logo@2x.png — wordmark for dark backgrounds (white text)

The source is the official ZOTA wordmark (tools/re/zota_logo.svg).
SVG rasterization: headless Edge (transparent background), post-processing: Pillow.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
SVG = ROOT / "tools" / "brand" / "zota_logo.svg"
BRAND_DIR = ROOT / "custom_components" / "zota_lux" / "brand"
WORK = ROOT / "tools" / "re" / "brand_work"

ORANGE = (255, 122, 27)  # #FF7A1B — фирменный оранжевый ZOTA
DARK_TEXT = "#212121"

EDGE_CANDIDATES = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_edge() -> str:
    for path in EDGE_CANDIDATES:
        if Path(path).exists():
            return path
    raise SystemExit("msedge.exe не найден")


def render_svg(svg_text: str, width: int, height: int, out: Path, edge: str) -> None:
    """Rasterize an SVG at exact size via headless Edge (transparent bg)."""
    html = WORK / f"{out.stem}.html"
    html.write_text(
        f"<html><body style=\"margin:0;background:transparent\">"
        f"<img src=\"{SVG.name}\" width=\"{width}\" height=\"{height}\" "
        f"style=\"display:block\">"
        f"</body></html>",
        encoding="utf-8",
    )
    (WORK / SVG.name).write_text(svg_text, encoding="utf-8")
    subprocess.run(
        [
            edge,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            f"--default-background-color=00000000",
            f"--window-size={width},{height}",
            f"--screenshot={out}",
            html.as_uri(),
        ],
        check=True,
        capture_output=True,
    )


def trim(img: Image.Image) -> Image.Image:
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else img


def make_logo(svg: str, height: int, out: Path, edge: str) -> None:
    width = round(107 / 25 * height)
    tmp = out.with_suffix(".raw.png")
    render_svg(svg, width, height, tmp, edge)
    trim(Image.open(tmp).convert("RGBA")).save(out, optimize=True)
    print(f"  {out.name}: {Image.open(out).size}")


def make_icon(svg: str, size: int, out: Path, edge: str) -> None:
    """Square tile: orange rounded square with the white wordmark."""
    tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    # скруглённый квадрат
    mask = Image.new("L", (size, size), 0)
    from PIL import ImageDraw

    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, size - 1, size - 1), radius=size // 5, fill=255)
    orange = Image.new("RGBA", (size, size), ORANGE + (255,))
    tile.paste(orange, (0, 0), mask)

    # белый логотип по центру (78% ширины)
    logo_w = round(size * 0.78)
    logo_h = round(25 / 107 * logo_w)
    tmp = out.with_suffix(".raw.png")
    render_svg(svg, logo_w, logo_h, tmp, edge)
    wordmark = trim(Image.open(tmp).convert("RGBA"))
    x = (size - wordmark.width) // 2
    y = (size - wordmark.height) // 2
    tile.alpha_composite(wordmark, (x, y))
    tile.save(out, optimize=True)
    print(f"  {out.name}: {tile.size}")


def main() -> None:
    svg_src = SVG.read_text(encoding="utf-8")
    svg_light = svg_src.replace('fill="white"', f'fill="{DARK_TEXT}"')
    svg_white = svg_src  # белый текст (для тёмного фона и плитки)

    WORK.mkdir(parents=True, exist_ok=True)
    BRAND_DIR.mkdir(parents=True, exist_ok=True)
    edge = find_edge()

    print("logo (светлый фон):")
    make_logo(svg_light, 256, BRAND_DIR / "logo.png", edge)
    make_logo(svg_light, 512, BRAND_DIR / "logo@2x.png", edge)

    print("logo (тёмный фон):")
    make_logo(svg_white, 256, BRAND_DIR / "dark_logo.png", edge)
    make_logo(svg_white, 512, BRAND_DIR / "dark_logo@2x.png", edge)

    print("icon:")
    make_icon(svg_white, 256, BRAND_DIR / "icon.png", edge)
    make_icon(svg_white, 512, BRAND_DIR / "icon@2x.png", edge)

    # убираем временные raw-файлы
    for f in BRAND_DIR.glob("*.raw.png"):
        f.unlink()
    print("готово:", BRAND_DIR)


if __name__ == "__main__":
    sys.exit(main())
