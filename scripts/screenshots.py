"""Screenshots of every Margin screen (sample data), light and dark, for design reviews.

    1. .venv\\Scripts\\python.exe scripts\\demo_server.py          (sample data on port 47823)
    2. .venv\\Scripts\\python.exe scripts\\screenshots.py <folder>

Uses Microsoft Edge in the background through its DevTools protocol (needs the test-only websocket-client).
Each screen is captured at the pad's size (380 px wide, 2x) and at its full length, scrolled parts included.
"""

from __future__ import annotations

import base64
import json
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from datetime import datetime
from pathlib import Path

import websocket

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
APP = "http://127.0.0.1:47823/"
WIDTH, HEIGHT, SCALE = 380, 760, 2
DEMO_NOW = datetime(2026, 12, 17, 16, 20).astimezone().timestamp() * 1000

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "screens")
OUT.mkdir(parents=True, exist_ok=True)


class Tab:
    def __init__(self, ws_url: str):
        self.ws = websocket.create_connection(ws_url, timeout=60, suppress_origin=True)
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

    def shot(self, path: Path, full: bool = True):
        if full:
            extra = self.js("""
              let extra = 0;
              for (const el of document.querySelectorAll('*')) {
                const st = getComputedStyle(el);
                if (/(auto|scroll)/.test(st.overflowY) && el.clientHeight > 0 && el.offsetParent !== null)
                  extra = Math.max(extra, el.scrollHeight - el.clientHeight);
              }
              return extra;""") or 0
            self.size(WIDTH, HEIGHT + int(extra))
            time.sleep(0.6)
        data = self.call("Page.captureScreenshot", format="png")["data"]
        path.write_bytes(base64.b64decode(data))
        if full:
            self.size(WIDTH, HEIGHT)
            time.sleep(0.3)
        print("saved", path.name, flush=True)


def wait(t=0.8):
    time.sleep(t)


SCREENS = [
    ("01-today", "M.switchTab('today'); window.scrollTo(0,0);"),
    ("02-tasks-list", "M.planner.state.view='list'; M.switchTab('tasks'); await M.refresh();"),
    ("03-tasks-plan-day", "M.planner.state.view='plan'; M.switchTab('tasks'); await M.refresh();"),
    ("04-tasks-week", "M.planner.state.view='week'; M.switchTab('tasks'); await M.refresh();"),
    ("05-tasks-board", "M.planner.state.view='board'; M.switchTab('tasks'); await M.refresh(); await new Promise(r=>setTimeout(r,600)); await M.refresh();"),
    ("06-notes", "M.planner.state.view='list'; M.switchTab('notes');"),
    ("07-your-day-timeline", "M.switchTab('day');"),
    ("08-clients-pipeline", "M.switchTab('clients');"),
    ("09-clients-won", "M.switchTab('clients'); await new Promise(r=>setTimeout(r,500)); document.querySelector('[data-c=view][data-v=clients]').click();"),
    ("10-client-retainer-detail", "M.switchTab('clients'); const c=(await M.api('GET','/api/clients')).clients.find(x=>x.company==='Pumpkindeal'); await M.openClient(c.id);"),
    ("11-client-fixed-project-milestones", "const c=(await M.api('GET','/api/clients')).clients.find(x=>x.company==='ShopAI'); await M.openClient(c.id);"),
    ("12-client-edit-form", "const c=(await M.api('GET','/api/clients')).clients.find(x=>x.company==='Pumpkindeal'); await M.openClient(c.id); await new Promise(r=>setTimeout(r,500)); document.querySelector('#modal-body [data-x=edit]').click();"),
    ("13-money", "M.switchTab('money');"),
    ("14-invoice", "M.switchTab('money'); await new Promise(r=>setTimeout(r,800)); document.querySelector('#v-money [data-m=inv]').click();"),
    ("15-weekly-report", "await M.openWeekly();"),
    ("16-meeting-notes", "const d=await M.api('GET','/api/activity?day='+new Date().toISOString().slice(0,10)); await M.openMeeting(d.notes_meetings[0].id);"),
    ("17-tools", "M.switchTab('tools');"),
    ("18-settings", "document.querySelector('[title=Settings]').click();"),
]


def close_overlays(tab: Tab):
    tab.js("document.getElementById('modal-close')?.click(); const s=document.getElementById('settings'); if (s && !s.classList.contains('hidden')) s.classList.add('hidden'); window.scrollTo(0,0);")


def run(tab: Tab, theme: str):
    tab.js(f"await M.api('POST','/api/settings',{{theme:'{theme}'}});")
    tab.call("Page.navigate", url=APP)
    wait(3)
    for name, code in SCREENS:
        close_overlays(tab)
        wait(0.3)
        tab.js(code)
        wait(1.4)
        tab.shot(OUT / f"{name}-{theme}.png")
    close_overlays(tab)
    # the island at the top of the screen, and the auto-hide handle
    for name, mode, (w, h) in (("19-island", "strip", (240, 30)), ("20-island-autohide-handle", "tucked", (240, 5))):
        tab.js(f"document.documentElement.dataset.placement='top'; document.body.dataset.mode='{mode}'; "
               "document.documentElement.style.background = 'linear-gradient(90deg,#6b8cae,#9fb4c7)';")
        tab.size(w, h, 4)
        wait(0.8)
        data = tab.call("Page.captureScreenshot", format="png")["data"]
        (OUT / f"{name}-{theme}.png").write_bytes(base64.b64decode(data))
        print("saved", f"{name}-{theme}.png", flush=True)
    tab.js("document.body.dataset.mode='peek'; document.documentElement.style.background='';")
    tab.size(WIDTH, HEIGHT)


def main():
    prof = Path(tempfile.mkdtemp(prefix="margin-shots-"))
    edge = subprocess.Popen([EDGE, "--headless=new", "--remote-debugging-port=9333", f"--user-data-dir={prof}",
                             "--no-first-run", "--hide-scrollbars", "about:blank"])
    try:
        for _ in range(40):
            try:
                pages = json.loads(urllib.request.urlopen("http://127.0.0.1:9333/json", timeout=2).read())
                page = next(p for p in pages if p.get("type") == "page")
                break
            except (OSError, StopIteration, ValueError):
                time.sleep(0.5)
        tab = Tab(page["webSocketDebuggerUrl"])
        tab.call("Page.enable")
        tab.call("Runtime.enable")
        offset = DEMO_NOW - time.time() * 1000
        tab.call("Page.addScriptToEvaluateOnNewDocument", source=f"""
          (() => {{ const OFF = {offset}; const R = Date;
            class D extends R {{ constructor(...a) {{ a.length ? super(...a) : super(R.now() + OFF); }} static now() {{ return R.now() + OFF; }} }}
            window.Date = D; }})();""")
        tab.size(WIDTH, HEIGHT)
        tab.call("Page.navigate", url=APP)
        wait(3)
        for theme in ("light", "dark"):
            run(tab, theme)
        tab.js("await M.api('POST','/api/settings',{theme:'light'});")
    finally:
        edge.terminate()
        try:
            edge.wait(10)
        except subprocess.TimeoutExpired:
            edge.kill()
        shutil.rmtree(prof, ignore_errors=True)
    print("SHOTS_DONE")


if __name__ == "__main__":
    main()
