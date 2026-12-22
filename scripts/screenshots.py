"""Screenshots of every Margin screen (sample data), light and dark, for design reviews.

    1. .venv\\Scripts\\python.exe scripts\\demo_server.py          (sample data on port 47823)
    2. .venv\\Scripts\\python.exe scripts\\screenshots.py <folder>

Uses Microsoft Edge in the background through its DevTools protocol (needs the test-only websocket-client).
Each screen is captured at the pad's size (420 px wide, 2x; the Board 760) and at its full length, scrolled parts included.
"""

from __future__ import annotations

import base64
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import websocket

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
APP = "http://127.0.0.1:47823/"
WIDTH, HEIGHT, SCALE = 420, 720, 2
WIDE = {"04-tasks-board"}  # the Board draws the pad 760 px wide
DEMO_NOW = datetime(2026, 12, 17, 16, 20).astimezone().timestamp() * 1000


class Tab:
    def __init__(self, ws_url: str):
        self.ws = websocket.create_connection(ws_url, timeout=25, suppress_origin=True)
        self.n = 0

    def call(self, method: str, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == self.n:
                if "error" in msg:
                    raise RuntimeError(f"{method}: {msg['error']}")
                return msg.get("result", {})

    def js(self, code: str):
        r = self.call("Runtime.evaluate", expression=f"(async () => {{ {code} }})()", awaitPromise=True, returnByValue=True)
        if r.get("exceptionDetails"):
            raise RuntimeError(r["exceptionDetails"].get("exception", {}).get("description", r["exceptionDetails"]))
        return r.get("result", {}).get("value")

    def size(self, w: int, h: int, scale: int = SCALE):
        self.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=scale, mobile=False)

    def shot(self, path: Path, width: int = WIDTH):
        self.size(width, HEIGHT)
        time.sleep(0.2)
        extra = self.js("""
          let extra = 0;
          for (const el of document.querySelectorAll('*')) {
            const st = getComputedStyle(el);
            if (/(auto|scroll)/.test(st.overflowY) && el.clientHeight > 0 && el.offsetParent !== null && el.tagName !== 'TEXTAREA')
              extra = Math.max(extra, el.scrollHeight - el.clientHeight);
          }
          return extra;""") or 0
        self.size(width, HEIGHT + int(extra))
        time.sleep(0.5)
        data = self.call("Page.captureScreenshot", format="png")["data"]
        path.write_bytes(base64.b64decode(data))
        self.size(WIDTH, HEIGHT)
        time.sleep(0.2)
        print("saved", path.name, flush=True)


def wait(t=0.8):
    time.sleep(t)


CLIENT = "const c=(await M.api('GET','/api/clients')).clients.find(x=>x.company==='%s'); await M.openClient(c.id);"
CLICK = "await new Promise(r=>setTimeout(r,700)); document.querySelector('%s').click();"
SCREENS = [
    ("01-today", "M.switchTab('today');"),
    ("02-tasks-list", "M.planner.state.view='list'; M.switchTab('tasks'); await M.refresh(true);"),
    ("03-tasks-plan", "M.planner.state.view='plan'; M.switchTab('tasks'); await M.refresh(true);"),
    ("04-tasks-board", "M.planner.state.view='board'; M.switchTab('tasks'); await M.refresh(true); await new Promise(r=>setTimeout(r,600)); await M.refresh(true);"),
    ("05-notes", "M.planner.state.view='list'; M.switchTab('notes');"),
    ("06-time", "M.switchTab('day');"),
    ("07-clients-leads", "M.switchTab('clients');" + CLICK % "[data-cview=leads]"),
    ("08-clients-clients", "M.switchTab('clients');" + CLICK % "[data-cview=clients]"),
    ("09-client-retainer", "M.switchTab('clients');" + CLIENT % "Pumpkindeal"),
    ("10-client-fixed-project", CLIENT % "ShopAI"),
    ("11-client-edit-form", CLIENT % "Pumpkindeal" + CLICK % "#modal-body [data-x=edit]"),
    ("12-money", "M.switchTab('money');" + CLICK % "[data-mview=overview]"),
    ("13-money-invoices", "M.switchTab('money');" + CLICK % "[data-mview=invoices]"),
    ("14-invoice", "M.switchTab('money');" + CLICK % "[data-mview=invoices]" + CLICK % "#v-money [data-m=inv]"),
    ("15-weekly-report", "await M.openWeekly();"),
    ("16-call-notes", "await M.openMeeting(1);"),
    ("17-tools", "M.switchTab('tools');" + CLICK % "[data-tsub=prompts]"),
    ("18-settings", "M.openSettings();"),
    ("19-settings-appearance", "M.openSettings('look');"),
    ("20-restore", "await M.openRestore();"),
]
GLASS = "document.documentElement.classList.add('glass'); document.documentElement.style.setProperty('--glass-a', '%s');"


def close_overlays(tab: Tab):
    tab.js("if (!document.getElementById('modal').classList.contains('hidden')) document.getElementById('modal-close').click();"
           "if (!document.getElementById('settings').classList.contains('hidden')) document.getElementById('b-settings-close').click();"
           "document.activeElement && document.activeElement.blur();")


def open_app(tab: Tab, theme: str):
    """Load the pad on the sample afternoon. The theme is set on the page only, so two tabs can run side by side."""
    tab.call("Page.enable")
    tab.call("Runtime.enable")
    offset = DEMO_NOW - time.time() * 1000
    tab.call("Page.addScriptToEvaluateOnNewDocument", source=f"""
      (() => {{ const OFF = {offset}; const R = Date;
        class D extends R {{ constructor(...a) {{ a.length ? super(...a) : super(R.now() + OFF); }} static now() {{ return R.now() + OFF; }} }}
        window.Date = D;
        addEventListener('blur', (e) => {{ if (e.target === window) e.stopImmediatePropagation(); }}, true);  // or the pad folds away
        window.EventSource = class {{ close() {{}} }};  // live updates hold a connection each; a browser allows six
      }})();""")
    tab.size(WIDTH, HEIGHT)
    tab.call("Page.navigate", url=APP)
    wait(3)
    tab.js(f"document.documentElement.dataset.theme = '{theme}';")


def run(tab: Tab, theme: str, out: Path, screens: list, island: bool):
    open_app(tab, theme)
    for name, code in screens:
        close_overlays(tab)
        wait(0.2)
        tab.js(code)
        wait(1.2)
        tab.shot(out / f"{name}-{theme}.png", 760 if name in WIDE else WIDTH)
    if not island:
        return
    close_overlays(tab)
    # the island at the top of the screen, and the auto-hide handle
    for name, mode, (w, h) in (("21-island", "strip", (240, 30)), ("22-island-autohide-handle", "tucked", (240, 5))):
        tab.size(w, h, 4)
        tab.js(f"document.documentElement.dataset.placement='top'; document.body.dataset.mode='{mode}'; "
               "document.documentElement.style.background = 'linear-gradient(90deg,#6b8cae,#9fb4c7)';")
        wait(0.6)
        tab.js(f"document.body.dataset.mode='{mode}';")
        data = tab.call("Page.captureScreenshot", format="png")["data"]
        (out / f"{name}-{theme}.png").write_bytes(base64.b64decode(data))
        print("saved", f"{name}-{theme}.png", flush=True)


@contextmanager
def browser():
    """Edge in the background; gives a function that opens a new tab."""
    prof = Path(tempfile.mkdtemp(prefix="margin-shots-"))
    with socket.socket() as s:  # a free port, so two scripts can run side by side
        s.bind(("127.0.0.1", 0))
        base = f"127.0.0.1:{s.getsockname()[1]}"
    edge = subprocess.Popen([EDGE, "--headless=new", f"--remote-debugging-port={base.split(':')[1]}", f"--user-data-dir={prof}",
                             "--no-first-run", "--hide-scrollbars", "about:blank"])

    def new_tab() -> Tab:
        req = urllib.request.Request(f"http://{base}/json/new?about:blank", method="PUT")
        return Tab(json.loads(urllib.request.urlopen(req, timeout=5).read())["webSocketDebuggerUrl"])
    try:
        for _ in range(40):
            try:
                urllib.request.urlopen(f"http://{base}/json", timeout=2).read()
                break
            except OSError:
                time.sleep(0.5)
        yield new_tab
    finally:
        # msedge.exe hands over to other processes, so ending the one we started is not enough: ask the browser to close
        try:
            info = json.loads(urllib.request.urlopen(f"http://{base}/json/version", timeout=3).read())
            Tab(info["webSocketDebuggerUrl"]).call("Browser.close")
        except (OSError, ValueError, websocket.WebSocketException):
            edge.kill()
        time.sleep(1)
        shutil.rmtree(prof, ignore_errors=True)


def fix_theme():
    """The saved theme must not be "system", or the page would keep putting it back."""
    html = urllib.request.urlopen(APP, timeout=10).read().decode()
    token = html.split('MARGIN_TOKEN = "')[1].split('"')[0]
    urllib.request.urlopen(urllib.request.Request(APP + "api/settings", data=b'{"theme": "light"}', method="POST",
                                                  headers={"Content-Type": "application/json", "X-Margin-Token": token}), timeout=10)


def main():
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "screens")
    out.mkdir(parents=True, exist_ok=True)
    fix_theme()
    with browser() as new_tab, ThreadPoolExecutor(4) as pool:
        jobs = [pool.submit(run, new_tab(), theme, out, part, island) for theme in ("light", "dark")
                for part, island in ((SCREENS[:11], False), (SCREENS[11:], True))]
        for j in jobs:
            j.result()
    print("SHOTS_DONE")


if __name__ == "__main__":
    main()
