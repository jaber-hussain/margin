"""Draws the Margin logo and writes every icon size the app and installer need.

The mark: an amber tile with a dark "screen" and, beside it in the margin, the pad
with a small amber dot (a reminder). Run:  python scripts/make_icons.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
S = 1024  # design grid

# ---- geometry on a 1024 grid -------------------------------------------------
TILE_R = 232
SCREEN = (196, 238, 636, 786, 76)   # x0, y0, x1, y1, radius
STRIP = (688, 238, 828, 786, 70)
DOT = (758, 334, 30)                 # cx, cy, r
LINES = [(268, 346, 548), (268, 426, 480), (268, 506, 520)]  # x0, y, x1 (height 34)
LINE_H = 34

TOP, MID, BOT = (255, 216, 127), (245, 181, 68), (224, 140, 38)
INK = (27, 20, 6)


def _gradient(size: int) -> Image.Image:
    g = Image.new("RGB", (size, size))
    px = g.load()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * (size - 1))
            if t < 0.5:
                a, b, k = TOP, MID, t / 0.5
            else:
                a, b, k = MID, BOT, (t - 0.5) / 0.5
            px[x, y] = tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))
    return g


def draw(size: int) -> Image.Image:
    """Render at 4x then downsample for clean edges."""
    big = size * 4
    f = big / S
    grad = _gradient(256).resize((big, big), Image.BICUBIC)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, big - 1, big - 1), radius=TILE_R * f, fill=255)
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    # soft top highlight
    hl = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    hd = ImageDraw.Draw(hl)
    for i in range(int(big * 0.45)):
        alpha = int(38 * (1 - i / (big * 0.45)))
        hd.line([(0, i), (big, i)], fill=(255, 255, 255, alpha))
    img.alpha_composite(Image.composite(hl, Image.new("RGBA", (big, big)), mask))

    d = ImageDraw.Draw(img)
    x0, y0, x1, y1, r = SCREEN
    d.rounded_rectangle((x0 * f, y0 * f, x1 * f, y1 * f), radius=r * f, fill=INK)
    x0, y0, x1, y1, r = STRIP
    d.rounded_rectangle((x0 * f, y0 * f, x1 * f, y1 * f), radius=r * f, fill=INK)
    cx, cy, r = DOT
    d.ellipse(((cx - r) * f, (cy - r) * f, (cx + r) * f, (cy + r) * f), fill=MID)
    if size >= 48:  # content lines only where they stay readable
        for lx0, ly, lx1 in LINES:
            d.rounded_rectangle((lx0 * f, ly * f, lx1 * f, (ly + LINE_H) * f), radius=LINE_H / 2 * f,
                                fill=(245, 181, 68, 120))
    return img.resize((size, size), Image.LANCZOS)


def draw_tray(size: int) -> Image.Image:
    """Tray glyph: no tile, just the screen + pad in amber with a dark reminder dot (like other tray icons)."""
    big = size * 8
    f = big / S
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    grad = _gradient(256).resize((big, big), Image.BICUBIC).convert("RGBA")
    mask = Image.new("L", (big, big), 0)
    m = ImageDraw.Draw(mask)
    m.rounded_rectangle((70 * f, 150 * f, 650 * f, 874 * f), radius=110 * f, fill=255)   # screen
    m.rounded_rectangle((730 * f, 150 * f, 954 * f, 874 * f), radius=112 * f, fill=255)  # pad
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img)
    cx, cy, r = 842, 300, 62
    d.ellipse(((cx - r) * f, (cy - r) * f, (cx + r) * f, (cy + r) * f), fill=INK + (255,))
    return img.resize((size, size), Image.LANCZOS)


def svg() -> str:
    lines = "".join(
        f'<rect x="{x0}" y="{y}" width="{x1 - x0}" height="{LINE_H}" rx="{LINE_H / 2}" fill="#F5B544" fill-opacity=".47"/>'
        for x0, y, x1 in LINES)
    sx0, sy0, sx1, sy1, sr = SCREEN
    tx0, ty0, tx1, ty1, tr = STRIP
    cx, cy, r = DOT
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {S} {S}" width="{S}" height="{S}">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#FFD87F"/><stop offset=".5" stop-color="#F5B544"/><stop offset="1" stop-color="#E08C26"/>
    </linearGradient>
    <linearGradient id="h" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0" stop-color="#fff" stop-opacity=".15"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <rect width="{S}" height="{S}" rx="{TILE_R}" fill="url(#g)"/>
  <rect width="{S}" height="{S}" rx="{TILE_R}" fill="url(#h)"/>
  <rect x="{sx0}" y="{sy0}" width="{sx1 - sx0}" height="{sy1 - sy0}" rx="{sr}" fill="#1B1406"/>
  <rect x="{tx0}" y="{ty0}" width="{tx1 - tx0}" height="{ty1 - ty0}" rx="{tr}" fill="#1B1406"/>
  <circle cx="{cx}" cy="{cy}" r="{r}" fill="#F5B544"/>
  {lines}
</svg>
"""


def main() -> None:
    icons = ROOT / "shell" / "icons"
    ui = ROOT / "margin" / "ui"
    assets = ROOT / "assets"
    for p in (icons, ui, assets):
        p.mkdir(parents=True, exist_ok=True)

    master = draw(1024)
    master.save(assets / "logo-1024.png")
    (assets / "logo.svg").write_text(svg(), encoding="utf-8")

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
    draw(64).save(ui / "favicon.png")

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
