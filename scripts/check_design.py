"""Check the design rules in docs/DESIGN.md.

    .venv\\Scripts\\python.exe scripts\\check_design.py [--strict]

1. Contrast: every text/background pair the design uses, in both themes (4.5:1 text, 3:1 large text/icons).
2. Raw colours: hex/rgb values outside margin/ui/css/tokens.css. Reported per file; with --strict any found
   is an error (the redesign brings this to zero step by step).
Exit code 1 when a check fails.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

UI = Path(__file__).resolve().parent.parent / "margin" / "ui"
TOKENS = UI / "css" / "tokens.css"

# (foreground, background, minimum ratio, what it is)
PAIRS = [
    ("--t-text", "--t-bg", 4.5, "body text on the page"),
    ("--t-text", "--t-surface", 4.5, "body text on cards"),
    ("--t-text-2", "--t-bg", 4.5, "secondary text on the page"),
    ("--t-text-2", "--t-surface", 4.5, "secondary text on cards"),
    ("--t-text-3", "--t-bg", 4.5, "meta text on the page"),
    ("--t-text-3", "--t-surface", 4.5, "meta text on cards"),
    ("--t-text", "--t-tab-active", 4.5, "active tab label"),
    ("--t-on-primary", "--t-primary", 4.5, "primary button label"),
    ("--t-primary", "--t-bg", 4.5, "primary links on the page"),
    ("--t-ai-text", "--t-ai-surface", 4.5, "AI strip text"),
    ("--t-warn", "--t-bg", 4.5, "attention text"),
    ("--t-warn-text", "--t-warn-surface", 4.5, "attention card text"),
    ("--t-danger", "--t-bg", 4.5, "overdue text"),
    ("--t-danger", "--t-surface", 4.5, "overdue text on cards"),
    ("--t-success", "--t-success-surface", 4.5, "done row"),
    ("--t-danger-text", "--t-danger-surface", 4.5, "late chip"),
    ("--t-text-2", "--t-surface-2", 4.5, "chips and key hints"),
    ("--t-text-2", "--t-tab-track", 4.5, "tabs"),
]


def themes() -> dict[str, dict[str, str]]:
    css = TOKENS.read_text(encoding="utf-8")
    def block(start: str) -> dict[str, str]:
        i = css.index(start)
        body = css[i:css.index("\n}", i)]
        return dict(re.findall(r"(--t-[a-z0-9-]+):\s*(#[0-9a-fA-F]{6})\b", body))
    dark = block(":root {")
    light = {**dark, **block('html[data-theme="light"] {')}
    return {"dark": dark, "light": light}


def lum(hex_: str) -> float:
    def ch(c: int) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def ratio(a: str, b: str) -> float:
    la, lb = sorted((lum(a), lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


RAW = re.compile(r"#[0-9a-fA-F]{3,8}\b|\brgba?\(")


def raw_colours() -> dict[str, int]:
    found = {}
    for f in sorted(UI.rglob("*")):
        if f.suffix not in (".css", ".js", ".html") or f == TOKENS:
            continue
        text = f.read_text(encoding="utf-8")
        text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)  # comments may mention colours
        n = len(RAW.findall(text))
        if n:
            found[str(f.relative_to(UI))] = n
    return found


def main() -> int:
    strict = "--strict" in sys.argv
    ok = True
    for name, t in themes().items():
        print(f"\nContrast, {name} theme")
        for fg, bg, need, what in PAIRS:
            r = ratio(t[fg], t[bg])
            mark = "ok " if r >= need else "LOW"
            ok &= r >= need
            print(f"  {mark} {r:5.2f}:1 (needs {need}) {what}: {fg} on {bg}")
    raw = raw_colours()
    print("\nRaw colour values outside tokens.css:", sum(raw.values()) or "none")
    for f, n in raw.items():
        print(f"  {n:4} {f}")
    if strict and raw:
        ok = False
    print("\nPASS" if ok else "\nFAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
