"""Local HTTP API for the pad UI. Listens on 127.0.0.1 only.

Every /api call needs the per-run token (injected into the page) and a Host
header of 127.0.0.1/localhost, which blocks other local apps and websites
(DNS rebinding) from touching your data.
"""

from __future__ import annotations

import json
import logging
import mimetypes

mimetypes.add_type("font/woff2", ".woff2")  # Windows' registry often lacks it
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any, Callable
from urllib.parse import parse_qsl, urlparse

from . import toolkit
from .config import UI_DIR

if TYPE_CHECKING:
    from .app import Margin

log = logging.getLogger("margin.server")

Route = tuple[str, re.Pattern, Callable[..., Any]]


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def build_routes(app: "Margin") -> list[Route]:
    r: list[Route] = []

    def add(method: str, pattern: str, fn: Callable[..., Any]) -> None:
        r.append((method, re.compile("^" + pattern + "$"), fn))

    add("GET", "/api/state", lambda body: app.state(body.get("lists")))
    add("GET", "/api/compact", lambda body: app.compact_state())
    add("POST", "/api/capture/preview", lambda body: app.preview(body.get("text", ""), body.get("force")))
    add("POST", "/api/capture", lambda body: app.capture(body.get("text", ""), body.get("force")))

    add("POST", "/api/notes", lambda body: app.store.add_note(body.get("body", ""), body.get("color", "yellow")))
    add("PATCH", r"/api/notes/(\d+)", lambda body, nid: app.store.update_note(int(nid), **body))
    add("DELETE", r"/api/notes/(\d+)", lambda body, nid: app.store.delete_note(int(nid)))
    add("POST", r"/api/notes/(\d+)/restore", lambda body, nid: app.store.restore_note(int(nid)))

    add("PATCH", r"/api/tasks/(\d+)", lambda body, tid: app.edit_task(int(tid), body))
    add("POST", "/api/tasks/plan", lambda body: app.plan_day(body))
    add("POST", "/api/calendar/sync", lambda body: app.calendar_sync_now())
    add("GET", "/api/voice", lambda body: app.voice_state())
    add("POST", "/api/voice/setup", lambda body: app.voice_setup(body))
    add("GET", "/api/voice/last", lambda body: app.voice_last())
    add("POST", "/api/voice/upgrade", lambda body: app.voice_upgrade())
    add("POST", "/api/voice/start", lambda body: app.voice_start())
    add("POST", "/api/voice/stop", lambda body: app.voice_stop(bool(body.get("notify"))))
    add("POST", "/api/meeting/start", lambda body: app.meeting_start(body))
    add("POST", "/api/meeting/stop", lambda body: app.meeting_stop())
    add("GET", r"/api/meetings/(\d+)", lambda body, mid: app.meeting_get(int(mid)))
    add("DELETE", r"/api/meetings/(\d+)", lambda body, mid: app.meeting_delete(int(mid)))
    add("POST", r"/api/meetings/(\d+)/restore", lambda body, mid: app.meeting_delete(int(mid), undo=True))
    add("POST", "/api/focus", lambda body: app.focus_start(body))
    add("POST", "/api/focus/stop", lambda body: app.focus_stop())
    add("POST", r"/api/tasks/(\d+)/board", lambda body, tid: app.board_move(int(tid), str(body.get("column", ""))))
    add("POST", r"/api/tasks/(\d+)/done", lambda body, tid: app.task_done(int(tid), bool(body.get("done", True))))
    add("POST", r"/api/tasks/(\d+)/snooze", lambda body, tid: app.snooze(int(tid), int(body.get("minutes", 10))))
    add("DELETE", r"/api/tasks/(\d+)", lambda body, tid: app.delete_task(int(tid)))
    add("POST", r"/api/tasks/(\d+)/restore", lambda body, tid: app.restore_task(int(tid)))

    add("POST", r"/api/alerts/(\d+)/ack", lambda body, aid: app.store.ack_alert(int(aid)))
    add("POST", "/api/alerts/ack_all", lambda body: app.store.ack_all_alerts())

    add("POST", "/api/when", lambda body: app.parse_when(body.get("text", "")))
    add("POST", "/api/settings", lambda body: app.update_settings(body))
    add("POST", "/api/onboarding", lambda body: app.finish_onboarding(body))
    add("POST", "/api/phone/test", lambda body: app.phone_test())
    add("POST", "/api/backup/now", lambda body: app.backup_now())
    add("POST", "/api/import/text", lambda body: app.import_text(body.get("text", "")))
    add("POST", "/api/pad", lambda body: app.pad_mode(body.get("mode", "strip")))

    add("GET", "/api/activity", lambda body: app.activity_day(body.get("day")))
    add("POST", "/api/activity/assign", lambda body: app.activity_assign(body))
    add("POST", "/api/activity/unassign", lambda body: app.activity_unassign(body))
    add("DELETE", r"/api/hour-rules/(\d+)", lambda body, rid: app.hour_rule_delete(int(rid)))
    add("POST", r"/api/hour-rules/(\d+)/restore", lambda body, rid: app.hour_rule_delete(int(rid), undo=True))
    add("POST", r"/api/clients/(\d+)/match", lambda body, cid: app.client_add_word(int(cid), str(body.get("word", ""))))
    add("GET", "/api/activity/explain", lambda body: app.explain_get(body.get("day")))
    add("POST", "/api/activity/explain", lambda body: app.explain_run(body.get("day")))

    add("POST", "/api/capture/ai", lambda body: app.capture_ai(body.get("text", "")))
    add("POST", "/api/ask", lambda body: app.ask(body.get("q", "")))
    add("POST", "/api/brief", lambda body: app.brief_run())
    add("POST", "/api/brief/dismiss", lambda body: app.brief_dismiss())
    add("GET", "/api/weekly", lambda body: app.weekly_list())
    add("POST", "/api/weekly/run", lambda body: app.weekly_make(body.get("week") or None))
    add("GET", r"/api/weekly/(\d{4}-\d{2}-\d{2})", lambda body, wk: app.weekly_get(wk))
    add("POST", r"/api/weekly/(\d{4}-\d{2}-\d{2})/seen", lambda body, wk: app.weekly_seen(wk))
    add("POST", "/api/ai/unload", lambda body: app.ai_unload())
    add("POST", "/api/ai/warm", lambda body: app.ai_warm())
    add("GET", "/api/ai/setup", lambda body: app.ai_setup.status())
    add("POST", "/api/ai/setup", lambda body: app.start_ai_setup())

    # client hunt
    add("GET", "/api/clients", lambda body: app.clients_overview())
    add("POST", "/api/clients", lambda body: app.client_create(body))
    add("GET", r"/api/clients/(\d+)", lambda body, cid: app.client_detail(int(cid)))
    add("PATCH", r"/api/clients/(\d+)", lambda body, cid: app.client_update(int(cid), body))
    add("DELETE", r"/api/clients/(\d+)", lambda body, cid: app.client_delete(int(cid)))
    add("POST", r"/api/clients/(\d+)/restore", lambda body, cid: app.client_delete(int(cid), undo=True))
    add("POST", r"/api/clients/(\d+)/log", lambda body, cid: app.client_log(int(cid), body))
    add("POST", r"/api/clients/(\d+)/proposal", lambda body, cid: app.proposal_draft(int(cid), body.get("extra", "")))
    add("POST", r"/api/clients/(\d+)/followup", lambda body, cid: app.followup_draft(int(cid)))
    add("POST", "/api/leads/add", lambda body: app.lead_add(body))
    add("POST", "/api/leads/dismiss", lambda body: app.lead_dismiss(body.get("key", "")))

    # billing (how each client pays)
    add("POST", r"/api/clients/(\d+)/milestones", lambda body, cid: app.milestone_add(int(cid), body))
    add("POST", r"/api/milestones/(\d+)/status", lambda body, mid: app.milestone_status(int(mid), body.get("status", "")))
    add("POST", r"/api/milestones/(\d+)/invoice", lambda body, mid: app.milestone_invoice(int(mid)))
    add("DELETE", r"/api/milestones/(\d+)", lambda body, mid: app.milestone_delete(int(mid)))
    add("POST", r"/api/milestones/(\d+)/restore", lambda body, mid: app.milestone_delete(int(mid), undo=True))
    add("POST", r"/api/clients/(\d+)/retainer-invoice", lambda body, cid: app.retainer_invoice(int(cid)))
    add("POST", r"/api/clients/(\d+)/payment", lambda body, cid: app.client_payment(int(cid), body))
    add("POST", r"/api/clients/(\d+)/salary", lambda body, cid: app.salary_received(int(cid), body))

    add("POST", "/api/timesheet", lambda body: app.timesheet_export(body))
    add("POST", "/api/backup/offsite", lambda body: app.offsite_setup(body))
    add("POST", "/api/backup/offsite/off", lambda body: app.offsite_off())
    add("POST", "/api/backup/offsite/now", lambda body: app.offsite_now())
    add("GET", "/api/backups", lambda body: app.backups_list())
    add("POST", "/api/restore", lambda body: app.restore_stage(body))
    add("POST", "/api/inbox", lambda body: app.inbox_settings(body))
    add("POST", "/api/inbox/check", lambda body: app.inbox_check())
    add("POST", "/api/fx", lambda body: app.fx_set(body))
    add("POST", "/api/fx/fetch", lambda body: app.fx_fetch())

    # freelance desk
    add("GET", "/api/desk", lambda body: app.desk(body.get("period", "month")))
    add("GET", "/api/profile", lambda body: app.profile())
    add("POST", "/api/profile", lambda body: app.profile_save(body))
    add("POST", "/api/invoices", lambda body: app.invoice_create(body))
    add("PATCH", r"/api/invoices/(\d+)", lambda body, iid: app.invoice_update(int(iid), body))
    add("DELETE", r"/api/invoices/(\d+)", lambda body, iid: app.invoice_delete(int(iid)))
    add("POST", r"/api/invoices/(\d+)/restore", lambda body, iid: app.invoice_delete(int(iid), undo=True))
    add("POST", r"/api/invoices/(\d+)/open", lambda body, iid: app.invoice_open(int(iid)))

    # toolkit
    add("GET", "/api/toolkit", lambda body: app.toolkit_overview())
    add("POST", "/api/prompts", lambda body: app.prompt_create(body))
    add("PATCH", r"/api/prompts/(\d+)", lambda body, pid: app.prompt_save(int(pid), body))
    add("DELETE", r"/api/prompts/(\d+)", lambda body, pid: app.store.soft_delete("prompts", int(pid)))
    add("POST", r"/api/prompts/(\d+)/restore", lambda body, pid: app.store.soft_delete("prompts", int(pid), undo=True))
    add("GET", r"/api/prompts/(\d+)/versions", lambda body, pid: toolkit.prompt_versions(app.store, int(pid)))
    add("POST", "/api/prompts/run", lambda body: app.prompt_run(body))
    add("GET", "/api/gpu", lambda body: app.gpu())
    add("GET", r"/api/t/(\w+)", lambda body, t: app.table_list(t))
    add("POST", r"/api/t/(\w+)", lambda body, t: app.table_create(t, body))
    add("PATCH", r"/api/t/(\w+)/(\d+)", lambda body, t, rid: app.table_update(t, int(rid), body))
    add("DELETE", r"/api/t/(\w+)/(\d+)", lambda body, t, rid: app.table_delete(t, int(rid)))
    add("POST", r"/api/t/(\w+)/(\d+)/restore", lambda body, t, rid: app.table_delete(t, int(rid), undo=True))

    # search
    add("GET", "/api/search", lambda body: app.search(body.get("q", "")))
    add("POST", "/api/activity/pause", lambda body: app.activity_pause(int(body.get("minutes", 30))))
    add("POST", "/api/activity/forget", lambda body: app.activity_forget(int(body.get("minutes", 15))))
    add("POST", "/api/open_data", lambda body: app.open_data_folder())
    add("POST", "/api/quit", lambda body: threading.Timer(0.3, app.quit).start())  # clean shutdown (restarts)
    return r


class Server:
    def __init__(self, app: "Margin", port: int, token: str):
        self.app = app
        self.port = port
        self.token = token
        self.routes = build_routes(app)
        self._write_lock = threading.Lock()
        self._writers = 0
        self._updating = False
        self.routes.append(("POST", re.compile(r"^/api/update/quit$"), self._update_quit))
        handler = self._make_handler()
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="http")

    def _update_quit(self, body: dict) -> None:
        # Atomically close admission to writes before acknowledging shutdown.
        with self._write_lock:
            if self._updating or self._writers or self.app.update_busy():
                raise ApiError(409, "Margin is busy")
            self._updating = True
        threading.Timer(0.3, self.app.quit).start()

    def _dispatch(self, method, path, fn, body, groups):
        if method == "GET" or path == "/api/update/quit":
            return fn(body, *groups)
        with self._write_lock:
            if self._updating:
                raise ApiError(409, "Margin is closing for an update")
            self._writers += 1
        try:
            return fn(body, *groups)
        finally:
            with self._write_lock:
                self._writers -= 1

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.httpd.shutdown()

    def _make_handler(self):
        server = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt, *args):  # quiet
                pass

            def _host_ok(self) -> bool:
                host = (self.headers.get("Host") or "").split(":")[0]
                return host in ("127.0.0.1", "localhost")

            def _send(self, status: int, payload: bytes, ctype: str) -> None:
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(payload)

            def _json(self, status: int, obj: Any) -> None:
                self._send(status, json.dumps(obj, default=str).encode("utf-8"), "application/json")

            def _static(self, path: str) -> None:
                if path in ("/", "/index.html"):
                    html = (UI_DIR / "index.html").read_text(encoding="utf-8")
                    html = html.replace("__MARGIN_TOKEN__", server.token)
                    self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
                    return
                name = path.lstrip("/")
                target = (UI_DIR / name).resolve()
                if UI_DIR.resolve() not in target.parents or not target.is_file():
                    self._send(404, b"not found", "text/plain")
                    return
                ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith("javascript"):
                    ctype += "; charset=utf-8"
                self._send(200, target.read_bytes(), ctype)

            def _events(self) -> None:
                """Server-sent events: the UI learns about alerts, 'open the pad', etc. right away."""
                query = dict(parse_qsl(urlparse(self.path).query))
                if query.get("t") != server.token:
                    self._json(403, {"error": "bad token"})
                    return
                q = server.app.events.subscribe()
                self.close_connection = True
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.wfile.write(b"retry: 2000\n\n")
                    self.wfile.flush()
                    while not server.app.stopping.is_set():
                        try:
                            ev = q.get(timeout=15)
                            self.wfile.write(b"data: " + json.dumps(ev).encode() + b"\n\n")
                        except Exception:
                            self.wfile.write(b": ping\n\n")  # keeps the stream open
                        self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                    pass
                finally:
                    server.app.events.unsubscribe(q)

            def _handle(self, method: str) -> None:
                if not self._host_ok():
                    self._send(403, b"forbidden", "text/plain")
                    return
                path = urlparse(self.path).path
                if not path.startswith("/api/"):
                    if method == "GET":
                        self._static(path)
                    else:
                        self._send(405, b"method not allowed", "text/plain")
                    return
                if path == "/api/events":
                    self._events()
                    return
                if self.headers.get("X-Margin-Token") != server.token:
                    self._json(403, {"error": "bad token"})
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body: dict = dict(parse_qsl(urlparse(self.path).query)) if method == "GET" else {}
                if length:
                    try:
                        body = json.loads(self.rfile.read(length) or b"{}")
                    except ValueError:
                        self._json(400, {"error": "bad json"})
                        return
                for m, pattern, fn in server.routes:
                    if m != method:
                        continue
                    match = pattern.match(path)
                    if match:
                        try:
                            result = server._dispatch(method, path, fn, body, match.groups())
                            self._json(200, {"ok": True, "data": result})
                        except ApiError as e:
                            self._json(e.status, {"ok": False, "error": str(e)})
                        except Exception as e:
                            log.exception("api %s %s failed", method, path)
                            self._json(500, {"ok": False, "error": str(e)})
                        return
                self._json(404, {"ok": False, "error": "no such route"})

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

            def do_PATCH(self):
                self._handle("PATCH")

            def do_DELETE(self):
                self._handle("DELETE")

        return Handler
