"""Accessibility audit of every screen on sample data, light and dark, solid and glass.

    1. .venv\\Scripts\\python.exe scripts\\demo_server.py          (sample data on port 47823)
    2. .venv\\Scripts\\python.exe scripts\\audit_ui.py

Checks each screen for: text contrast (4.5:1, large text 3:1), controls without a name, controls smaller than
24x24, text under 11 px, repeated ids, sideways scrolling, and controls the Tab key can't reach or that show no
focus ring. On glass the contrast is worked out against the lightest and darkest frost Windows puts behind the pad.
Exit code 1 when something is found.
"""

from __future__ import annotations

import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from screenshots import GLASS, SCREENS, Tab, browser, close_overlays, fix_theme, open_app, wait

# What Windows 11's acrylic looks like behind the pad, measured on a real pad over a black and a white window.
FROST = {"dark": ["54,54,54", "146,146,146"], "light": ["134,134,134", "228,228,228"]}
GLASS_ALPHA = {"clear": "0.64", "middle": "0.79", "tinted": "0.94"}  # applyGlass() in app.js

STATE = """const f = window.__f || (window.__f = window.fetch); window.fetch = async (u, o) => {
  const r = await f(u, o); if (!String(u).endsWith('/api/state')) return r;
  const j = await r.json(), s = j.data, now = Date.now() / 1000; %s return new Response(JSON.stringify(j), { status: 200 }); };
  M.switchTab('today'); await M.refresh(true); window.fetch = f;"""
CLICK2 = "await new Promise(r=>setTimeout(r,500)); document.querySelector('%s').click();"
# Screens and states the screenshots leave out.
MORE = [
    ("alerts-focus-call", STATE % """s.alerts = [{ id: 1, task_id: 1, title: 'Ringing', due_at: now - 20, missed: 0 }, { id: 2, task_id: 2, title: 'Missed', due_at: now - 90000, missed: 1, repeat: 'daily' }];
      s.focus = { title: 'Case study', minutes: 25, planned_end: now + 700 }; s.voice.meeting = { start: now - 60, title: 'Call' }; s.ai.available = false;"""),
    ("focus-done", STATE % "s.focus = null; s.focus_last = { id: 99, title: 'Case study', focused_secs: 1200, drifted_secs: 200, away_secs: 0, nudges: 1 };"),
    ("search", "M.switchTab('notes'); await M.refresh(true); await M.search('citations');"),
    ("clients-jobs", "document.getElementById('answer').classList.add('hidden'); M.switchTab('clients');" + CLICK2 % "[data-cview=jobs]"),
    ("clients-lost", "M.switchTab('clients');" + CLICK2 % "[data-cview=lost]"),
    ("money-payments", "M.switchTab('money');" + CLICK2 % "[data-mview=payments]"),
    *[(f"tools-{s}", "M.switchTab('tools');" + CLICK2 % f"[data-tsub={s}]") for s in ("snippets", "experiments", "reading", "gpu")],
    ("prompt", "M.switchTab('tools');" + CLICK2 % "[data-tsub=prompts]" + CLICK2 % "[data-t=open]"),
    *[(f"settings-{p}", f"M.openSettings('{p}');") for p in ("keys", "ai", "voice", "business", "activity", "calendar", "commits", "phone", "backups", "import", "data")],
    ("restore-picked", "await M.openRestore();" + CLICK2 % "input[name=rb]"),
    ("ai-answer", """const f = window.fetch; window.fetch = async (u, o) => String(u).endsWith('/api/prompts/run') ? new Response(JSON.stringify({ ok: true, data: { model: 'local', ms: 28700, cut: true,
      output: '# Plan\\n**Bold** and *soft* with `code`.\\n## Lists\\n1. **One:** first\\n    * inner\\n2. two\\n\\n---\\n> quote\\n\\n| A | B |\\n|---|---|\\n| 1 | 2 |\\n\\n```\\nx = 1\\n```' } }), { status: 200 }) : f(u, o);
      M.switchTab('tools');""" + CLICK2 % "[data-tsub=prompts]" + CLICK2 % "[data-t=open]" + CLICK2 % "[data-pr=run]"),
    ("nobody-to-invoice", """const f = window.fetch; window.fetch = async (u, o) => { const r = await f(u, o); if (!/\\/api\\/desk/.test(String(u))) return r;
      const j = await r.json(); j.data.clients = j.data.clients.filter((c) => c.is_job); j.data.invoices = []; return new Response(JSON.stringify(j), { status: 200 }); };
      M.switchTab('money');""" + CLICK2 % "[data-mview=invoices]" + CLICK2 % "[data-m=blank-invoice]"),
    ("question", "M.ask('Delete it?', 'This can\\'t be undone.', 'Delete', () => {});"),
]

LIB = r"""
window.A = (() => {
  const num = (s) => {
    let m = s.match(/^rgba?\(([^)]+)\)/);
    if (m) { const p = m[1].split(/[ ,/]+/).filter(Boolean).map(parseFloat); return [p[0], p[1], p[2], p[3] ?? 1]; }
    m = s.match(/^color\(srgb ([^)]+)\)/);
    if (m) { const p = m[1].split(/[ /]+/).filter(Boolean).map(parseFloat); return [p[0] * 255, p[1] * 255, p[2] * 255, p[3] ?? 1]; }
    return [0, 0, 0, 0];
  };
  const over = (a, b) => [0, 1, 2].map((i) => a[i] * a[3] + b[i] * (1 - a[3])).concat(1);
  const lum = (c) => { const f = (v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; }; return .2126 * f(c[0]) + .7152 * f(c[1]) + .0722 * f(c[2]); };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + .05) / (y + .05); };
  const seen = (el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && el.checkVisibility({ visibilityProperty: true }) && !el.closest('[inert]') && !el.closest('.hidden'); };
  const tag = (el) => { const c = typeof el.className === 'string' ? el.className.trim().split(/\s+/).slice(0, 2).join('.') : ''; return `${el.tagName.toLowerCase()}${el.id ? '#' + el.id : ''}${c ? '.' + c : ''}`; };
  const covered = () => { const open = ['modal', 'settings'].map((i) => document.getElementById(i)).find((e) => !e.classList.contains('hidden')); return open || document.getElementById('pad'); };
  function paint(el, base) {
    const chain = []; for (let e = el; e && e !== document.documentElement; e = e.parentElement) chain.unshift(e);
    let bg = base, op = 1;
    for (const e of chain) { const s = getComputedStyle(e); const c = num(s.backgroundColor); if (c[3]) bg = over(c, bg); op *= parseFloat(s.opacity);
      if (e === document.body && document.documentElement.classList.contains('glass')) {  // the shine at the top of the glass
        const g = num(s.getPropertyValue('--t-glass-shine').trim()); g[3] *= Math.max(0, 1 - Math.max(0, el.getBoundingClientRect().top) / 200); bg = over(g, bg); } }
    return [bg, op];
  }
  function contrast(base) {
    const out = [];
    for (const el of covered().querySelectorAll('*')) {
      const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim().replace(/^[·…]+$/, ''));
      const field = /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) && !/^(checkbox|radio|range)$/.test(el.type);
      if ((!own && !field) || !seen(el) || el.closest(':disabled') || el.closest('option')) continue;
      const s = getComputedStyle(el), [bg, op] = paint(el, base), px = parseFloat(s.fontSize);
      if (op < .1) continue;  // shown on hover only; its shown state is checked by hovering
      const need = px >= 24 || (px >= 18.6 && +s.fontWeight >= 700) ? 3 : 4.5;
      const test = (col, what) => { const c = num(col); c[3] *= op; const r = ratio(over(c, bg), bg); if (r < need) out.push(`contrast ${r.toFixed(2)} (needs ${need}) ${what} ${tag(el)} "${(el.value || el.textContent).trim().slice(0, 28)}"`); };
      if (own || el.value) test(s.color, 'text');
      if (field && el.placeholder && !el.value) test(getComputedStyle(el, '::placeholder').color, 'placeholder');
      if (px < 11) out.push(`tiny text ${px}px ${tag(el)}`);
    }
    return out;
  }
  const CTRL = 'button, a[href], input, select, textarea, summary, [tabindex]:not([tabindex="-1"])';
  function structure() {
    const out = [], root = covered();
    for (const el of root.querySelectorAll(CTRL)) {
      if (!seen(el)) continue;
      const by = (el.getAttribute('aria-labelledby') || '').split(' ').map((i) => i && document.getElementById(i)?.textContent).join('');
      const label = el.labels && [...el.labels].map((l) => l.textContent).join('');
      const field = /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName);
      if (!((el.getAttribute('aria-label') || by || label || el.title || (field ? '' : el.textContent)) || '').trim()) out.push(`no name ${tag(el)}`);
      const r = el.getBoundingClientRect();
      const inline = el.classList.contains('c-link') || (field && el.labels && el.labels.length);
      const after = getComputedStyle(el, '::after');
      const big = after.position === 'absolute' && after.content !== 'none';  // the button covers its whole row
      if (!inline && !big && (r.width < 23.5 || r.height < 23.5)) out.push(`small ${Math.round(r.width)}x${Math.round(r.height)} ${tag(el)}`);
    }
    const ids = {}; document.querySelectorAll('[id]').forEach((e) => { ids[e.id] = (ids[e.id] || 0) + 1; });
    Object.entries(ids).forEach(([i, n]) => n > 1 && out.push(`id used ${n} times: ${i}`));
    for (const el of [root, ...root.querySelectorAll('*')]) if (seen(el) && /(auto|scroll)/.test(getComputedStyle(el).overflowY) && el.scrollWidth > el.clientWidth + 1) out.push(`scrolls sideways ${tag(el)}`);
    for (const el of root.querySelectorAll('[role=tab], [aria-pressed], [aria-expanded]')) if (!/^(BUTTON|A)$/.test(el.tagName)) out.push(`not a real button ${tag(el)}`);
    return out;
  }
  const look = (el) => { const s = getComputedStyle(el), p = el.closest('.capture-bar, .nt'); return [s.outlineStyle, s.outlineWidth, s.borderColor, s.backgroundColor, p ? getComputedStyle(p).borderColor : ''].join('|'); };
  const targets = () => [...covered().querySelectorAll(CTRL)].filter((e) => seen(e) && !e.disabled && e.type !== 'radio');
  function start() { document.activeElement.blur(); window.__t = targets(); __t.forEach((e) => { e.__look = look(e); e.__hit = false; }); window.__bad = []; }
  function step() {
    const e = document.activeElement; if (!e || e === document.body || e.__hit === undefined) return 0;
    const again = e.__hit; e.__hit = true;
    if (!again && look(e) === e.__look) __bad.push(`no focus ring ${tag(e)}`);
    return again ? 2 : 1;
  }
  const end = () => __bad.concat(__t.filter((e) => e.isConnected && !e.__hit).map((e) => `Tab can't reach ${tag(e)} "${(e.textContent || '').trim().slice(0, 24)}"`));
  const texts = () => [...covered().querySelectorAll('*')].filter((e) => seen(e) && [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())).length;
  return { texts, contrast, structure, start, step, end, targets };
})();
"""


def keyboard(tab: Tab) -> list[str]:
    n = tab.js("A.start(); return A.targets().length;")
    trap = 0
    for _ in range(int(n) + 12):
        for kind in ("rawKeyDown", "keyUp"):
            tab.call("Input.dispatchKeyEvent", type=kind, key="Tab", code="Tab", windowsVirtualKeyCode=9)
        trap = trap + 1 if tab.js("return A.step();") == 2 else 0
        if trap > 3:
            break
    return tab.js("return A.end();")


checked: list[str] = []


def audit(tab: Tab, theme: str, screens: list) -> dict[str, set[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    open_app(tab, theme)
    # no transitions: every colour is read in its final state
    tab.js("const s=document.createElement('style'); s.textContent='*,*::before,*::after{transition:none!important;animation:none!important}'; document.head.append(s);")
    tab.js(LIB)
    solid = {"dark": "14,15,17", "light": "246,247,249"}[theme]
    for name, code in screens:
        close_overlays(tab)
        try:
            tab.js(code)
        except Exception as e:
            raise RuntimeError(f"{theme} {name}: {e}") from e
        wait(0.7)
        # a folded pad or an empty screen would "pass" without being checked
        mode, texts, controls = tab.js("return [document.body.dataset.mode, A.texts(), A.targets().length];")
        if mode != "peek" or texts < 2 or not controls:
            found[f"not checked: pad is {mode}, {texts} texts, {controls} controls"].add(f"{theme} {name}")
        checked.append(name)
        for x in tab.js(f"return A.structure().concat(A.contrast([{solid},1]));") + keyboard(tab):
            found[x].add(f"{theme} {name}")
        for level, alpha in GLASS_ALPHA.items():
            tab.js(GLASS % alpha)
            for frost in FROST[theme]:
                for x in tab.js(f"return A.contrast([{frost},1]);"):
                    found[x].add(f"{theme} glass-{level} {name}")
        tab.js("document.documentElement.classList.remove('glass');")
    return found


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    fix_theme()
    with browser() as new_tab, ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(audit, new_tab(), theme, part) for theme in ("light", "dark") for part in (SCREENS, MORE)]
        found: dict[str, set[str]] = defaultdict(set)
        for j in jobs:
            for what, where in j.result().items():
                found[what] |= where
    total = len(found)
    for what, where in sorted(found.items()):
        print(f"{what}   [{len(where)}x, e.g. {sorted(where)[0]}]")
    print(f"\n{len(checked)} screens checked (light and dark counted apart)")
    print(f"{total} findings" if total else "PASS: nothing found")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
