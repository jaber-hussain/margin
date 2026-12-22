"""Draws the Margin logo and writes every icon size the app and installer need.

The mark: an indigo tile with a white page and, beside it in the margin, a dot (a note or reminder).
Three drawings share it: the app icon (44 px and up), a simpler one on a 16 px grid for small sizes,
and the tray icon, which has no tile. Run:  python scripts/make_icons.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageColor, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
S = 1024  # design grid
SMALL_BELOW = 44  # px; smaller icons use the simple drawing

FROM, TO = "#7A82FF", "#4F46E5"  # tile gradient, top left to bottom right
WHITE, LINE, TRAY_INK = "#FFFFFF", "#C9CCFF", "#6C72F5"

# Shapes on the 1024 grid: (x, y, width, height, corner radius, colour). A dot is a square with round corners.
TILE_R, TILE_R_SMALL = 232, 224
APP = [(400, 176, 448, 672, 72, WHITE), (208, 252, 128, 128, 64, WHITE),
       (480, 296, 288, 40, 20, LINE), (480, 384, 216, 40, 20, LINE), (480, 472, 256, 40, 20, LINE)]
SMALL = [(448, 128, 448, 768, 64, WHITE), (128, 128, 256, 256, 80, WHITE)]
TRAY = [(384, 64, 576, 896, 96, TRAY_INK), (64, 128, 256, 256, 80, TRAY_INK)]


def _gradient(size: int) -> Image.Image:
    """The diagonal gradient, drawn small and enlarged (it is smooth, so nothing is lost)."""
    n = 256
    a, b = ImageColor.getrgb(FROM), ImageColor.getrgb(TO)
    g = Image.new("RGB", (n, n))
    g.putdata([tuple(round(a[i] + (b[i] - a[i]) * (x + y) / (2 * (n - 1))) for i in range(3))
               for y in range(n) for x in range(n)])
    return g.resize((size, size), Image.BICUBIC)


def _render(size: int, shapes: list, tile_r: int | None) -> Image.Image:
    """Draw each shape as a mask, 8x too large (4x for big icons), then shrink it for clean edges."""
    k = 8 if size <= 128 else 4
    big = size * k
    f = big / S

    def mask(x, y, w, h, r):
        m = Image.new("L", (big, big), 0)
        ImageDraw.Draw(m).rounded_rectangle((x * f, y * f, (x + w) * f - 1, (y + h) * f - 1), radius=r * f, fill=255)
        return m.resize((size, size), Image.BOX)

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    if tile_r is not None:
        tile = _gradient(size).convert("RGBA")
        tile.putalpha(mask(0, 0, S, S, tile_r))
        img = tile
    for x, y, w, h, r, colour in shapes:
        layer = Image.new("RGBA", (size, size), ImageColor.getrgb(colour) + (255,))
        layer.putalpha(mask(x, y, w, h, r))
        img.alpha_composite(layer)
    return img


def draw(size: int, small: bool | None = None) -> Image.Image:
    small = size < SMALL_BELOW if small is None else small
    return _render(size, SMALL, TILE_R_SMALL) if small else _render(size, APP, TILE_R)


def draw_tray(size: int) -> Image.Image:
    return _render(size, TRAY, None)


def svg(shapes: list, tile_r: int | None) -> str:
    rects = "".join(f'  <rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{c}"/>\n' for x, y, w, h, r, c in shapes)
    tile = "" if tile_r is None else f"""  <defs>
    <linearGradient id="t" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{FROM}"/><stop offset="1" stop-color="{TO}"/>
    </linearGradient>
  </defs>
  <rect width="{S}" height="{S}" rx="{tile_r}" fill="url(#t)"/>
"""
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}">\n{tile}{rects}</svg>\n'


def main() -> None:
    icons = ROOT / "shell" / "icons"
    ui = ROOT / "margin" / "ui"
    assets = ROOT / "assets"
    for p in (icons, ui, assets):
        p.mkdir(parents=True, exist_ok=True)

    master = draw(1024)
    master.save(assets / "logo-1024.png")
    (assets / "logo.svg").write_text(svg(APP, TILE_R), encoding="utf-8", newline="\n")
    (assets / "logo-small.svg").write_text(svg(SMALL, TILE_R_SMALL), encoding="utf-8", newline="\n")
    (assets / "logo-tray.svg").write_text(svg(TRAY, None), encoding="utf-8", newline="\n")

    for name, size in [("32x32.png", 32), ("128x128.png", 128), ("128x128@2x.png", 256), ("icon.png", 512)]:
        draw(size).save(icons / name)
    # Windows store-style logos used by the bundler
    for name, size in [("Square30x30Logo.png", 30), ("Square44x44Logo.png", 44), ("Square71x71Logo.png", 71),
                       ("Square89x89Logo.png", 89), ("Square107x107Logo.png", 107), ("Square142x142Logo.png", 142),
                       ("Square150x150Logo.png", 150), ("Square284x284Logo.png", 284), ("Square310x310Logo.png", 310),
                       ("StoreLogo.png", 50)]:
        draw(size).save(icons / name)

    ico_sizes = [16, 20, 24, 32, 40, 48, 64, 96, 128, 256]
    frames = [draw(s) for s in ico_sizes]
    frames[-1].save(icons / "icon.ico", sizes=[(s, s) for s in ico_sizes], append_images=frames[:-1])
    frames[-1].save(ui / "icon.ico", sizes=[(s, s) for s in ico_sizes], append_images=frames[:-1])
    draw_tray(32).save(icons / "tray.png")
    draw(256).save(ui / "icon.png")
    # shown at 16 and 30 px (top bar, side strip, loading screen, browser tab): 240 divides evenly by both
    for p in (ui / "icon-small.png", ui / "favicon.png", ROOT / "shell" / "loading" / "logo.png"):
        draw(240, small=True).save(p)

    # preview sheet for checking small sizes
    sheet = Image.new("RGBA", (16 + 24 + 32 + 48 + 64 + 128 + 256 + 8 * 10, 280), (24, 24, 28, 255))
    x = 10
    for s in (16, 24, 32, 48, 64, 128, 256):
        sheet.alpha_composite(draw(s), (x, 270 - s))
        x += s + 10
    sheet.save(assets / "logo-sizes.png")
    # tray preview on light and dark taskbars
    tray = Image.new("RGBA", (120, 40), (243, 243, 243, 255))
    tray.paste(Image.new("RGBA", (60, 40), (32, 32, 32, 255)), (60, 0))
    for x in (12, 72):
        t16 = draw_tray(16).resize((32, 32), Image.NEAREST)  # 16px, enlarged 2x to inspect
        tray.alpha_composite(t16, (x, 4))
    tray.save(assets / "tray-preview.png")
    print("icons written")


if __name__ == "__main__":
    main()
