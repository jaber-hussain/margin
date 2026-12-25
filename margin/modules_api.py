"""API actions for Client Hunt, Freelance Desk, AI Toolkit and Search (mixed into the Margin app)."""

from __future__ import annotations

import json
from datetime import datetime
import logging
import os
import re
import subprocess
import sys
import time

from . import billing, brain, crm, fx, timesheet, toolkit
from .ai import AIError
from .config import DATA_DIR
from .db import now_ts
from .server import ApiError

log = logging.getLogger("margin.modules")

GENERIC_TABLES = {"snippets", "experiments", "reading", "payments"}


def _open_path(path: str) -> None:
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class ModulesMixin:
    # The Margin class provides: store, ai, cfg, changed(), _need_ai(), _ai_jobs, search_index

    # ============================================================ profile
    def profile(self) -> dict:
        return json.loads(self.store.get_kv("profile", "{}") or "{}")

    def profile_save(self, body: dict) -> dict:
        p = self.profile()
        for k in ("name", "email", "address", "currency", "payment", "about", "target_rate", "home_currency", "fx_auto"):
            if k in body:
                p[k] = str(body[k])[:4000]
        self.store.set_kv("profile", json.dumps(p))
        return p

    # ========================================================= client hunt
    _lead_cache: tuple[float, list] = (0.0, [])

    def lead_suggestions_cached(self) -> list[dict]:
        t, data = self._lead_cache
        if time.time() - t > 60:
            data = crm.lead_suggestions(self.store)
            self._lead_cache = (time.time(), data)
        return data

    def clients_overview(self) -> dict:
        clients = crm.list_clients(self.store)
        start, end = crm.period_bounds("week")
        hrs = crm.hours_by_client(self.store, start, end, [c for c in clients if c["stage"] == "won"])
        unpaid = {r["client_id"]: r for r in self.store.q(
            "SELECT client_id, COUNT(*) AS n, MIN(due_at) AS due_at FROM invoices WHERE status='sent' AND deleted_at IS NULL "
            "GROUP BY client_id")}
        for c in clients:
            c["unpaid"] = unpaid.get(c["id"])  # sent and not paid yet: how many, and the earliest due date
            c["hours_week"] = hrs.get(c["id"], {}).get("secs", 0)
            c["billing_label"] = billing.BILLING_TYPES.get(c.get("billing") or "hourly", "")
            c["is_job"] = billing.is_job(c)
        return {
            "billing_types": [[k, v] for k, v in billing.BILLING_TYPES.items()],
            "clients": clients,
            "waiting": crm.waiting(self.store),
            "stages": [{"key": s, "label": crm.STAGE_LABEL[s]} for s in crm.STAGES],
            "sources": crm.SOURCES,
            "suggestions": self.lead_suggestions_cached(),
        }

    def client_detail(self, cid: int) -> dict:
        c = self.store.get("clients", cid)
        if not c or c["deleted_at"]:
            raise ApiError(404, "No such client")
        start, end = crm.period_bounds("month")
        hrs = crm.hours_by_client(self.store, start, end, [c]).get(cid, {"secs": 0, "days": {}})
        return {
            "client": crm.client_view(self.store, c, now_ts()),
            "events": crm.events(self.store, cid),
            "hours_month": hrs["secs"],
            "tasks": self.store.q("SELECT * FROM tasks WHERE client_id=? AND deleted_at IS NULL ORDER BY done_at IS NOT NULL, due_at", (cid,)),
            "invoices": self.store.q("SELECT * FROM invoices WHERE client_id=? AND deleted_at IS NULL ORDER BY issued_at DESC", (cid,)),
            "stages": [{"key": s, "label": crm.STAGE_LABEL[s]} for s in crm.STAGES],
            "billing": billing.summary(self.store, c, target_rate=self._target_rate()),
            "rules": self.store.q("SELECT * FROM hour_rules WHERE client_id=? AND deleted_at IS NULL ORDER BY id DESC", (cid,)),
            "folders": [w for w in crm.recent_workspaces(self.store) if w["client_id"] is None][:6] if c["stage"] == "won" else [],
            "billing_types": [[k, v] for k, v in billing.BILLING_TYPES.items()],
        }

    def _target_rate(self) -> float:
        try:
            return float(self.profile().get("target_rate") or 0)
        except ValueError:
            return 0.0

    # --- billing actions -------------------------------------------------------
    def milestone_add(self, cid: int, body: dict) -> dict:
        try:
            amount = float(body.get("amount") or 0)
        except ValueError:
            raise ApiError(400, "Amount must be a number")
        m = billing.add_milestone(self.store, cid, str(body.get("title", "")), amount)
        self.changed()
        return m

    def milestone_status(self, mid: int, status: str) -> dict:
        try:
            m = billing.set_milestone_status(self.store, mid, status)
        except ValueError as e:
            raise ApiError(400, str(e))
        self.changed()
        return m

    def milestone_invoice(self, mid: int) -> dict:
        return billing.invoice_milestone(self.store, mid)

    def milestone_delete(self, mid: int, undo: bool = False) -> None:
        self.store.soft_delete("milestones", mid, undo)
        self.changed()

    def retainer_invoice(self, cid: int) -> dict:
        try:
            return billing.retainer_invoice(self.store, cid)
        except ValueError as e:
            raise ApiError(400, str(e))

    def salary_received(self, cid: int, body: dict) -> dict:
        amount = body.get("amount")
        try:
            amount = float(amount) if amount not in (None, "") else None
        except ValueError:
            raise ApiError(400, "Amount must be a number")
        try:
            p = billing.log_salary(self.store, cid, amount=amount)
        except ValueError as e:
            raise ApiError(400, str(e))
        self.changed()
        return p

    def client_payment(self, cid: int, body: dict) -> dict:
        try:
            gross = float(body.get("gross") or 0)
        except ValueError:
            raise ApiError(400, "Amount must be a number")
        if gross <= 0:
            raise ApiError(400, "Enter the amount the client paid")
        p = billing.log_platform_payment(self.store, cid, gross, str(body.get("note", ""))[:200])
        self.changed()
        return p

    # --- whose time was it -------------------------------------------------------
    def activity_assign(self, body: dict) -> dict:
        cid = body.get("client_id")
        cid = int(cid) if cid not in (None, "", "none", 0, "0") else None
        if cid is not None and not self.store.get("clients", cid):
            raise ApiError(404, "No such client")
        words, exe = str(body.get("words", ""))[:200], str(body.get("exe", ""))[:80]
        try:
            spans = [(int(a), int(b)) for a, b in body["spans"]] if "spans" in body else [(int(body["start"]), int(body["end"]))]
            if not spans or any(b <= a for a, b in spans):
                raise ValueError("That stretch has no length")
            done = [crm.assign_span(self.store, a, b, cid, words if n == 0 else "", exe) for n, (a, b) in enumerate(spans)]
        except (KeyError, TypeError, ValueError) as e:
            raise ApiError(400, str(e))
        self.changed()
        return {"overrides": [d["override"]["id"] for d in done], "rule": (done[0]["rule"] or {}).get("id")}

    def activity_unassign(self, body: dict) -> None:
        """Undo of activity_assign: takes back exactly what it saved."""
        for oid in body.get("overrides") or []:
            self.store.soft_delete("hour_overrides", int(oid))
        if body.get("rule"):
            self.store.soft_delete("hour_rules", int(body["rule"]))
        self.changed()

    def hour_rule_delete(self, rid: int, undo: bool = False) -> None:
        self.store.soft_delete("hour_rules", rid, undo)
        self.changed()

    def client_add_word(self, cid: int, word: str) -> dict:
        c = self.store.get("clients", cid)
        word = word.strip().replace(",", " ")
        if not c or not word:
            raise ApiError(400, "Nothing to add")
        have = [w.strip() for w in (c["match"] or "").split(",") if w.strip()]
        if word.lower() not in (w.lower() for w in have):
            have.append(word)
        c = self.store.update("clients", cid, {"match": ", ".join(have)})
        self.changed()
        return c

    def client_create(self, body: dict) -> dict:
        if not str(body.get("name", "")).strip():
            raise ApiError(400, "A name is needed")
        c = self.store.insert("clients", body)
        crm.add_event(self.store, c["id"], "note", "Added")
        self.changed()
        return c

    def client_update(self, cid: int, body: dict) -> dict:
        stage = body.pop("stage", None)
        c = self.store.update("clients", cid, body)
        if stage:
            c = crm.set_stage(self.store, cid, stage)
        self.changed()
        return c

    def client_delete(self, cid: int, undo: bool = False) -> None:
        self.store.soft_delete("clients", cid, undo)
        self.changed()

    def client_log(self, cid: int, body: dict) -> dict:
        kind = body.get("kind", "note")
        if kind not in ("note", "message", "call", "proposal", "reply"):
            raise ApiError(400, "bad kind")
        days = int(body["follow_days"]) if body.get("follow_days") else None
        if kind == "note":
            crm.add_event(self.store, cid, "note", body.get("text", ""))
            res = {"client": self.store.get("clients", cid), "task": None}
        else:
            res = crm.log_contact(self.store, cid, kind, body.get("text", ""), days)
        self.changed()
        return res

    def lead_add(self, body: dict) -> dict:
        c = crm.lead_from_suggestion(self.store, body["key"], body.get("source", "other"), body.get("title", ""))
        self._lead_cache = (0.0, [])
        self.changed()
        return c

    def lead_dismiss(self, key: str) -> None:
        crm.dismiss_lead(self.store, key)
        self._lead_cache = (0.0, [])

    def lead_from_text(self, text: str) -> dict:
        """'lead: Sara, needs AI agent for support, upwork, $1500' -> a new lead (AI reads it if available)."""
        text = re.sub(r"^\s*lead\s*:\s*", "", text, flags=re.I).strip()
        fields = None
        if self.cfg.ai_enabled and self.ai_status.get("available"):
            try:
                fields = brain.extract_lead(self.ai, text)
            except (AIError, ValueError):
                fields = None
        if not fields:
            parts = [p.strip() for p in text.split(",")]
            src = next((s for s in crm.SOURCES if s in text.lower()), "other")
            money = re.search(r"\$\s?(\d[\d,]*)", text)
            fields = {"name": parts[0][:120], "company": "", "source": src, "notes": text,
                      "value": float(money.group(1).replace(",", "")) if money else 0, "contact": ""}
        c = self.store.insert("clients", {**fields, "stage": "found"})
        crm.add_event(self.store, c["id"], "note", f"Captured: {text}")
        self.changed()
        return c

    def proposal_draft(self, cid: int, extra: str = "") -> dict:
        self._need_ai()
        c = self.store.get("clients", cid)
        self._ai_jobs.add("proposal")
        try:
            text = brain.draft_proposal(self.ai, c, crm.events(self.store, cid), self.profile(), extra)
        except AIError as e:
            raise ApiError(502, str(e))
        finally:
            self._ai_jobs.discard("proposal")
        return {"text": text, "ms": self.ai.last_ms}

    def followup_draft(self, cid: int) -> dict:
        self._need_ai()
        c = self.store.get("clients", cid)
        try:
            text = brain.draft_followup(self.ai, c, crm.events(self.store, cid))
        except AIError as e:
            raise ApiError(502, str(e))
        return {"text": text, "ms": self.ai.last_ms}

    # ======================================================= freelance desk
    def desk(self, period: str = "month") -> dict:
        start, end = crm.period_bounds(period)
        won = [c for c in self.store.rows("clients") if c["stage"] == "won"]
        hrs = crm.hours_by_client(self.store, start, end, won)
        target = self._target_rate()
        summaries = []
        for c in won:
            sm = billing.summary(self.store, c, target_rate=target)
            sm.update(client_id=c["id"], name=c["company"] or c["name"], secs=hrs.get(c["id"], {}).get("secs", 0),
                      rate=c["rate"], match=c["match"])
            summaries.append(sm)
        invoices = self.store.q(
            """SELECT i.*, c.name AS client_name, c.company AS client_company FROM invoices i
               JOIN clients c ON c.id=i.client_id WHERE i.deleted_at IS NULL ORDER BY i.issued_at DESC LIMIT 200""")
        coming = self._coming_in(summaries)
        coming_by: dict[str, float] = {}
        for e in coming:
            coming_by[e["currency"]] = round(coming_by.get(e["currency"], 0) + e["amount"], 2)
        earned = crm.earnings(self.store, currency=self.profile().get("currency") or "USD")
        home = self._home_totals(coming)
        return {
            "period": period,
            "hours": sorted(({"client_id": c["id"], "name": c["company"] or c["name"], "secs": hrs.get(c["id"], {}).get("secs", 0),
                              "rate": c["rate"], "currency": c["currency"], "match": c["match"]} for c in won), key=lambda h: -h["secs"]),
            "earnings": earned,
            "home": home,
            "chart": self._month_chart(earned),
            "clients_money": sorted(summaries, key=lambda s: -(s["hours_month"] or 0)),
            "coming_in": coming,
            "coming_by": coming_by,
            "target_rate": target,
            "invoices": invoices,
            "payments": self.store.q("SELECT p.*, c.name AS client_name FROM payments p LEFT JOIN clients c ON c.id=p.client_id "
                                     "WHERE p.deleted_at IS NULL ORDER BY p.ts DESC LIMIT 100"),
            "clients": [{"id": c["id"], "name": c["company"] or c["name"], "rate": c["rate"], "currency": c["currency"],
                         "is_job": billing.is_job(c)} for c in won],
            "profile": self.profile(),
        }

    def _coming_in(self, summaries: list[dict]) -> list[dict]:
        """Money on its way, soonest first: every unpaid invoice once, plus what is expected without one."""
        sent = self.store.q("""SELECT i.id, i.number, i.total, i.currency, i.due_at, i.client_id, i.notes, c.name, c.company
                               FROM invoices i JOIN clients c ON c.id=i.client_id WHERE i.deleted_at IS NULL AND i.status='sent'""")
        ids = {i["id"] for i in sent}
        out = [{"label": i["number"], "gross": i["total"], "amount": i["total"], "when": i["due_at"], "invoice": i["id"],
                "client": i["company"] or i["name"], "client_id": i["client_id"], "currency": (i["currency"] or "USD").upper()}
               for i in sent]
        out += [dict(e, invoice=None, client=s["name"], client_id=s["client_id"], currency=s["currency"].upper())
                for s in summaries for e in s["expected"] if e.get("invoice") not in ids]
        return sorted(out, key=lambda e: e["when"] or 9e18)

    def _month_chart(self, earned: dict) -> dict:
        """Received by month: in the home currency when there is one (it can hold every payment), else the main one."""
        home = self._home()
        if not home:
            return {"currency": earned["currency"], "months": [{"month": m["month"], "total": m["total"]} for m in earned["months"]]}
        return {"currency": home, "months": [{"month": m["month"], "total": fx.payments_in_home(self.store, home, m["start"], m["end"])[0]}
                                             for m in earned["months"]]}

    # --- home currency -----------------------------------------------------------
    def _home(self) -> str:
        return (self.profile().get("home_currency") or "").strip().upper()

    def _currencies_used(self) -> list[str]:
        rows = self.store.q("""SELECT DISTINCT UPPER(currency) AS c FROM clients WHERE deleted_at IS NULL AND currency<>''
                               UNION SELECT DISTINCT UPPER(currency) FROM payments WHERE deleted_at IS NULL AND currency<>''""")
        return sorted({r["c"] for r in rows if r["c"]})

    def _home_totals(self, coming: list[dict]) -> dict | None:
        home = self._home()
        if not home:
            return None
        ms, me = billing.month_bounds()
        received, miss1 = fx.payments_in_home(self.store, home, ms, me)
        by_cur: dict[str, float] = {}
        for e in coming:
            by_cur[e["currency"]] = by_cur.get(e["currency"], 0) + e["amount"]
        expected, miss2 = fx.convert(self.store, by_cur, home)
        have = {r["base"]: r for r in fx.latest(self.store, home)}
        rates = [{"currency": c, **({"rate": have[c]["rate"], "day": have[c]["day"], "source": have[c]["source"]} if c in have else {})}
                 for c in self._currencies_used() if c != home]
        return {"currency": home, "received": received, "expected": expected,
                "missing": sorted(set(miss1) | set(miss2)), "rates": rates,
                "auto": bool(self.profile().get("fx_auto"))}

    def fx_set(self, body: dict) -> dict:
        home = self._home()
        if not home:
            raise ApiError(400, "Set your home currency in Settings · Business details first")
        try:
            fx.set_rate(self.store, str(body.get("currency", "")), home, float(body.get("rate") or 0))
        except ValueError as e:
            raise ApiError(400, str(e))
        self.changed()
        return {"ok": True}

    def fx_fetch(self) -> dict:
        home = self._home()
        if not home:
            raise ApiError(400, "Set your home currency in Settings · Business details first")
        try:
            got = fx.fetch(self.store, home, self._currencies_used())
        except (OSError, ValueError) as e:
            raise ApiError(502, f"Couldn't get rates: {e}")
        self.store.set_kv("fx_fetched_day", datetime.now().date().isoformat())
        self.changed()
        return {"rates": got}

    def fx_daily(self) -> None:
        """Called from the background loop: refresh rates once a day if you turned that on."""
        if not self._home() or not self.profile().get("fx_auto"):
            return
        today = datetime.now().date().isoformat()
        if self.store.get_kv("fx_fetched_day") == today or not self._currencies_used():
            return
        try:
            fx.fetch(self.store, self._home(), self._currencies_used())
        except (OSError, ValueError) as e:
            log.info("daily rates skipped: %s", e)
        self.store.set_kv("fx_fetched_day", today)  # once a day, even after a failure

    def invoice_create(self, body: dict) -> dict:
        start, end = crm.period_bounds(body.get("period", "month"))
        rate = float(body["rate"]) if body.get("rate") not in (None, "") else None
        try:
            inv = crm.build_invoice(self.store, int(body["client_id"]), start, end, rate)
        except (ValueError, KeyError) as e:
            raise ApiError(400, str(e))
        return inv

    def invoice_update(self, iid: int, body: dict) -> dict:
        if "lines" in body:
            crm.recompute_total(self.store, iid, body.pop("lines"))
        if body.get("status") == "paid":
            body.pop("status")
            crm.mark_paid(self.store, iid)
        elif body.get("status") in ("draft", "sent") and self.store.get("invoices", iid)["status"] == "paid":
            crm.unmark_paid(self.store, iid)
        inv = self.store.update("invoices", iid, body)
        self.changed()
        return inv

    def invoice_delete(self, iid: int, undo: bool = False) -> None:
        crm.delete_invoice(self.store, iid, undo)
        self.changed()

    def timesheet_export(self, body: dict) -> dict:
        c = self.store.get("clients", int(body.get("client_id") or 0))
        if not c or c["deleted_at"]:
            raise ApiError(404, "No such client")
        period = body.get("period", "last_week")
        choices = timesheet.periods()
        if period not in choices:
            raise ApiError(400, "Pick a week or a month")
        first, after = choices[period]

        def explained(day: str):
            return (self._explained(day) or {}).get("result")

        def shipped(day: str) -> list[str]:
            if not self.cfg.git_roots:
                return []
            name = c["company"] or c["name"]
            return next((g["items"] for g in self.shipped(day)["groups"] if g["client"] == name), [])

        ts = timesheet.build(self.store, c, first, after, explained, shipped)
        fmt = "csv" if body.get("format") == "csv" else "html"
        safe = re.sub(r"[^A-Za-z0-9_-]+", "-", ts["client"]).strip("-") or "client"
        out = DATA_DIR / "timesheets" / f"timesheet-{safe}-{ts['first']}-to-{ts['last']}.{fmt}"
        out.parent.mkdir(parents=True, exist_ok=True)
        if fmt == "csv":
            out.write_text(timesheet.to_csv(ts), encoding="utf-8", newline="")
        else:
            out.write_text(timesheet.to_html(ts, self.profile()), encoding="utf-8")
        if body.get("open", True):
            _open_path(str(out))
        return {"path": str(out), "hours": ts["total_hours"], "days": len(ts["days"])}

    def invoice_open(self, iid: int) -> dict:
        inv = self.store.get("invoices", iid)
        client = self.store.get("clients", inv["client_id"])
        out = DATA_DIR / "invoices" / f"{inv['number']}.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(crm.invoice_html(inv, client, self.profile()), encoding="utf-8")
        _open_path(str(out))
        return {"path": str(out)}

    # ============================================================ toolkit
    def prompts(self) -> list[dict]:
        return toolkit.list_prompts(self.store)

    def prompt_create(self, body: dict) -> dict:
        p = toolkit.create_prompt(self.store, body.get("name", ""), body.get("body", ""), body.get("tags", ""))
        self.changed()
        return p

    def prompt_save(self, pid: int, body: dict) -> dict:
        p = toolkit.save_prompt(self.store, pid, body.get("name"), body.get("body"), body.get("tags"), body.get("note", ""))
        self.changed()
        return p

    def prompt_run(self, body: dict) -> dict:
        self._need_ai()
        self._ai_jobs.add("prompt")
        try:
            return toolkit.run_prompt(self.ai, body.get("body", ""), body.get("input", ""), float(body.get("temperature", 0.7)))
        except AIError as e:
            raise ApiError(502, str(e))
        finally:
            self._ai_jobs.discard("prompt")

    def table_list(self, table: str) -> list[dict]:
        self._check_table(table)
        return self.store.rows(table)

    def table_create(self, table: str, body: dict) -> dict:
        self._check_table(table)
        if table == "payments":
            body.setdefault("ts", now_ts())
        row = self.store.insert(table, body)
        self.changed()
        return row

    def table_update(self, table: str, rid: int, body: dict) -> dict:
        self._check_table(table)
        row = self.store.update(table, rid, body)
        self.changed()
        return row

    def table_delete(self, table: str, rid: int, undo: bool = False) -> None:
        self._check_table(table)
        self.store.soft_delete(table, rid, undo)
        self.changed()

    @staticmethod
    def _check_table(table: str) -> None:
        if table not in GENERIC_TABLES:
            raise ApiError(404, "no such list")

    def toolkit_overview(self) -> dict:
        return {
            "prompts": self.prompts(),
            "snippets": self.store.rows("snippets"),
            "experiments": self.store.rows("experiments"),
            "experiment_statuses": toolkit.EXPERIMENT_STATUSES,
            "reading": self.store.rows("reading", order="status='read', updated_at DESC"),
            "reading_suggestions": toolkit.reading_suggestions(self.store),
        }

    def gpu(self) -> dict:
        return {**toolkit.gpu_stats(), "ai": self.ai_status}

    # ============================================================= search
    def search(self, q: str) -> dict:
        self.require_ai_enabled()
        idx = self.search_index
        if not idx.ready():
            raise ApiError(503, "Search model not installed (run: ollama pull nomic-embed-text)")
        if idx.count == 0:
            idx.update()
        try:
            return {"results": idx.search(q), "indexed": idx.count}
        except AIError as e:
            raise ApiError(502, str(e))

    def index_tick(self) -> None:
        idx = self.search_index
        if not self.cfg.ai_enabled or not idx.ready() or not self._ai_ready(background=True):
            return
        if idx.last_run and now_ts() - idx.last_run < 90:
            return
        if self._ai_jobs:
            return  # something you asked for is running; index later
        try:
            n = idx.update(max_new=64)  # small steps so your own requests never wait long
            if n:
                log.info("search index: %d updated, %d total", n, idx.count)
        except Exception as e:
            idx.error = str(e)
            log.warning("search index update failed: %s", e)
