/* Margin modules: Clients (Client Hunt), Money (Freelance Desk), Tools (AI Engineer Toolkit), Search. */
(() => {
  "use strict";
  const M = window.M;
  const { api, esc, dur, ago, setHTML, toastMsg, showUndo } = M;
  const $ = (id) => document.getElementById(id);
  const money = (n, cur) => {
    const v = Number(n || 0);
    const dec = Math.round(v * 100) % 100 ? 2 : 0;  // 46.50, but 1,200
    return `${cur || "USD"} ${v.toLocaleString(undefined, { maximumFractionDigits: dec, minimumFractionDigits: dec })}`;
  };
  const day = (ts) => new Date(ts * 1000).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  const copy = async (text, what = "Copied") => {
    try { await navigator.clipboard.writeText(text); toastMsg(what); } catch { toastMsg("Couldn't copy"); }
  };

  // ------------------------------------------------------------------ sheet
  function openSheet(title, html) {
    $("modal-title").textContent = title;
    $("modal-body").innerHTML = html;
    $("modal").classList.remove("hidden");
    return $("modal-body");
  }
  function closeSheet() { $("modal").classList.add("hidden"); $("modal-body").innerHTML = ""; }
  $("modal-close").addEventListener("click", closeSheet);
  window.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("modal").classList.contains("hidden")) closeSheet(); });

  /** Simple form: fields [{key,label,type:text|number|textarea|code|select,options,hint}] */
  function form(title, fields, values, onSave, { extra = "", saveLabel = "Save", onDelete } = {}) {
    const f = fields.map((x) => {
      const v = values[x.key] ?? x.default ?? "";
      let input;
      if (x.type === "textarea" || x.type === "code") input = `<textarea data-k="${x.key}" rows="${x.rows || 4}" class="${x.type === "code" ? "code" : ""}">${esc(v)}</textarea>`;
      else if (x.type === "select") input = `<select data-k="${x.key}">${x.options.map((o) => {
        const [val, lab] = Array.isArray(o) ? o : [o, o];
        return `<option value="${esc(val)}" ${String(val) === String(v) ? "selected" : ""}>${esc(lab)}</option>`;
      }).join("")}</select>`;
      else input = `<input data-k="${x.key}" type="${x.type === "number" ? "number" : "text"}" ${x.type === "number" ? 'step="any"' : ""} value="${esc(v)}" placeholder="${esc(x.placeholder || "")}">`;
      return `<label class="field" data-fk="${x.key}">${esc(x.label)}${input}${x.hint ? `<span class="muted tiny">${esc(x.hint)}</span>` : ""}</label>`;
    }).join("");
    const body = openSheet(title, `<div class="form">${f}</div>
      <div class="row gap"><button class="small primary" data-f="save">${esc(saveLabel)}</button>${onDelete ? '<button class="small ghost" data-f="del">Delete</button>' : ""}</div>${extra}`);
    body.querySelector('[data-f="save"]').addEventListener("click", async () => {
      const out = {};
      body.querySelectorAll("[data-k]").forEach((el) => {
        const fd = fields.find((x) => x.key === el.dataset.k);
        out[el.dataset.k] = fd.type === "number" ? (el.value === "" ? 0 : Number(el.value)) : el.value;
      });
      try { await onSave(out); } catch (e) { toastMsg(e.message); }
    });
    if (onDelete) body.querySelector('[data-f="del"]').addEventListener("click", onDelete);
    if (fields.some((x) => x.show)) {
      const sync = () => {
        const cur = {}; body.querySelectorAll("[data-k]").forEach((el) => { cur[el.dataset.k] = el.value; });
        fields.forEach((x) => { if (x.show) body.querySelector(`[data-fk="${x.key}"]`).classList.toggle("hidden", !x.show(cur)); });
      };
      body.addEventListener("change", sync); sync();
    }
    const first = body.querySelector("[data-k]"); if (first) first.focus();
    return body;
  }

  // ================================================================ CLIENTS
  const C = { data: null, view: "pipeline", filter: "", openId: null };
  const PIPE = ["found", "messaged", "replied", "call", "proposal"];

  async function loadClients() {
    C.data = await api("GET", "/api/clients");
    renderClients();
  }
  function clientCard(c) {
    const meta = [];
    if (c.value) meta.push(money(c.value, c.currency));
    if (c.stage === "won" && c.billing_label) meta.push(esc(c.billing_label));
    if (c.stage === "won" && c.hours_week) meta.push(`${dur(c.hours_week)} this week`);
    if (c.is_job) {
      if (c.monthly_amount) meta.push(`${money(c.monthly_amount, c.currency)}/month`);
      return `<div class="card" data-client="${c.id}"><div class="t"><span>${esc(c.name)}${c.company ? ` <span class="muted">· ${esc(c.company)}</span>` : ""}</span>
        <span class="stage-chip won">Job</span></div><div class="m">${meta.map((x) => `<span>${x}</span>`).join("")}</div></div>`;
    }
    meta.push(`${c.source}`);
    if (c.needs_followup) meta.push(`<span class="warn">follow up · ${esc(ago(c.last_contact))}</span>`);
    else meta.push(`last ${esc(ago(c.last_contact))}`);
    if (c.next_task && c.next_task.remind_at) meta.push(`${ic("bell", "sm")} ${esc(M.whenLabel(c.next_task.remind_at))}`);
    return `<div class="card" data-client="${c.id}"><div class="t"><span>${esc(c.name)}${c.company ? ` <span class="muted">· ${esc(c.company)}</span>` : ""}</span>
      <span class="stage-chip ${c.stage}">${esc(c.stage_label)}</span></div><div class="m">${meta.map((x) => `<span>${x}</span>`).join("")}</div></div>`;
  }
  function renderClients() {
    const d = C.data; if (!d) return;
    const q = C.filter.toLowerCase();
    const list = d.clients.filter((c) => !q || `${c.name} ${c.company} ${c.notes}`.toLowerCase().includes(q));
    let html = `<div class="mod-bar">
      ${C.view === "jobs" ? `<button class="small primary" data-c="new-job" title="A salaried job: monthly salary, hours tracked, never invoiced">${ic("plus")}Job</button>`
        : `<button class="small primary" data-c="new">${ic("plus")}Lead</button>`}
      <input type="search" placeholder="Filter" value="${esc(C.filter)}" data-c="filter">
      <div class="seg"><button data-c="view" data-v="pipeline" class="${C.view === "pipeline" ? "on" : ""}">Pipeline</button><button data-c="view" data-v="clients" class="${C.view === "clients" ? "on" : ""}">Clients</button><button data-c="view" data-v="jobs" class="${C.view === "jobs" ? "on" : ""}">Jobs</button><button data-c="view" data-v="lost" class="${C.view === "lost" ? "on" : ""}">Lost</button></div>
    </div>`;
    if (C.view === "pipeline" && d.suggestions.length) {
      html += `<div class="group"><h4>Spotted while you browsed · add as leads?</h4>${d.suggestions.map((s) => `
        <div class="suggest"><div class="t">${esc(s.title)}</div><div class="m">${esc(s.source)} · ${dur(s.secs)} · ${esc(ago(s.last_seen))}</div>
        <div class="row gap"><button class="small primary" data-c="sug-add" data-key="${s.key}">Add lead</button><button class="small ghost" data-c="sug-no" data-key="${s.key}">Not a lead</button></div></div>`).join("")}</div>`;
    }
    if (C.view === "pipeline") {
      const groups = PIPE.map((st) => [st, list.filter((c) => c.stage === st)]).filter(([, l]) => l.length);
      html += groups.map(([st, l]) => `<div class="group"><h4>${esc(d.stages.find((x) => x.key === st).label)} · ${l.length}</h4>${l.map(clientCard).join("")}</div>`).join("");
      if (!groups.length) html += `<div class="empty"><b>No leads yet.</b>Press Lead, type <code>lead: Sara, needs a support bot, upwork, $1500</code> in the capture box, or add one from the suggestions above.</div>`;
    } else if (C.view === "jobs") {
      const l = list.filter((c) => c.stage === "won" && c.is_job);
      html += l.length ? l.map(clientCard).join("") : `<div class="empty"><b>No jobs yet.</b>Press Job to add a salaried job. Margin counts your hours for it from the timeline, expects the salary on pay day and never invoices it.</div>`;
    } else {
      const want = C.view === "clients" ? "won" : "lost";
      const l = list.filter((c) => c.stage === want && (want !== "won" || !c.is_job));
      html += l.length ? l.map(clientCard).join("") : `<div class="empty"><b>${want === "won" ? "No clients yet." : "Nothing lost. Nice."}</b>${want === "won" ? "Move a lead to the Client stage when you win it." : ""}</div>`;
    }
    setHTML($("v-clients"), html);
  }
  $("v-clients").addEventListener("input", (e) => {
    if (e.target.dataset.c === "filter") { C.filter = e.target.value; const pos = e.target.selectionStart; renderClients(); const i = $("v-clients").querySelector('[data-c="filter"]'); i.focus(); i.setSelectionRange(pos, pos); }
  });
  $("v-clients").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-c]");
    const card = e.target.closest("[data-client]");
    if (b) {
      const a = b.dataset.c;
      if (a === "view") { C.view = b.dataset.v; return renderClients(); }
      if (a === "new-job") return editClient({ stage: "won", source: "other", billing: "salary", fee_pct: 0, billing_day: 1, currency: (M.state().profile_currency || "USD") });
      if (a === "new") return editClient({ stage: "found", source: "upwork", billing: "upwork_hourly", fee_pct: 10, currency: (M.state().profile_currency || "USD") });
      if (a === "sug-add") {
        const s = C.data.suggestions.find((x) => x.key === b.dataset.key);
        const c = await api("POST", "/api/leads/add", s);
        toastMsg("Lead added"); await loadClients(); return openClient(c.id);
      }
      if (a === "sug-no") { await api("POST", "/api/leads/dismiss", { key: b.dataset.key }); return loadClients(); }
      return;
    }
    if (card) openClient(Number(card.dataset.client));
  });

  const CLIENT_FIELDS = () => [
    { key: "name", label: "Name (person or job title)" },
    { key: "company", label: "Company" },
    { key: "contact", label: "Contact (email, phone, profile link)" },
    { key: "source", label: "Source", type: "select", options: (C.data && C.data.sources) || ["upwork", "linkedin", "fiverr", "referral", "email", "other"] },
    { key: "stage", label: "Stage", type: "select", options: ((C.data && C.data.stages) || []).map((s) => [s.key, s.label]) },
    { key: "billing", label: "How they pay", type: "select", options: (C.data && C.data.billing_types) || [["hourly", "Hourly (direct)"]],
      hint: "Upwork bills hourly and fixed-price contracts itself. Margin then only tracks your time, payouts and fees." },
    { key: "value", label: "Budget / deal value", type: "number", show: (v) => ["fixed", "upwork_fixed"].includes(v.billing) || v.stage !== "won",
      hint: "For a fixed project: the full budget. Split it into milestones on the client page (e.g. 50% upfront, 50% on delivery)." },
    { key: "monthly_amount", label: "Monthly amount (retainer or salary)", type: "number", show: (v) => ["monthly", "salary"].includes(v.billing) },
    { key: "billing_day", label: "Day of the month (bill day, or pay day for a job)", type: "number", default: 1, show: (v) => ["monthly", "salary"].includes(v.billing),
      hint: "Retainer: Margin reminds you to send the invoice. Job: the salary is expected on this day." },
    { key: "included_hours", label: "Hours included per month (0 = no cap)", type: "number", show: (v) => v.billing === "monthly",
      hint: "Hours over this are added to the invoice at the hourly rate below." },
    { key: "rate", label: "Hourly rate", type: "number", show: (v) => ["hourly", "upwork_hourly", "monthly"].includes(v.billing) },
    { key: "weekly_limit", label: "Weekly hour limit (0 = none)", type: "number", show: (v) => v.billing === "upwork_hourly",
      hint: "Hours over the contract's weekly limit aren't billed by Upwork." },
    { key: "fee_pct", label: "Platform / transfer fee %", type: "number", show: (v) => v.billing.startsWith("upwork") || v.billing === "salary",
      hint: "Upwork: the contract's fee (0–15%). Job: what Payoneer, Wise or your bank takes off the salary (0 if none). Margin counts earnings after it." },
    { key: "currency", label: "Currency", default: "USD" },
    { key: "match", label: "Words that identify this client's work", hint: "Comma separated, e.g. clinic-bot, ClinicCo. Window titles containing them count as hours for this client." },
    { key: "notes", label: "What they need / job post (paste it, the AI uses it for proposals)", type: "textarea", rows: 6 },
  ];
  function editClient(values) {
    const job = values.billing === "salary";
    form(values.id ? (job ? "Edit job" : "Edit client") : (job ? "New job" : "New lead"), CLIENT_FIELDS(), values, async (out) => {
      if (!out.name.trim()) return toastMsg("A name is needed");
      const c = values.id ? await api("PATCH", `/api/clients/${values.id}`, out) : await api("POST", "/api/clients", out);
      toastMsg(values.id ? "Saved" : out.billing === "salary" ? "Job added" : "Lead added");
      if (!values.id && out.billing === "salary") C.view = "jobs";
      await loadClients(); openClient(c.id);
    }, values.id ? { onDelete: async () => {
      await api("DELETE", `/api/clients/${values.id}`); closeSheet(); await loadClients();
      showUndo("Client deleted", () => api("POST", `/api/clients/${values.id}/restore`).then(loadClients));
    } } : {});
  }

  async function openClient(id) {
    C.openId = id;
    if (!C.data) await loadClients().catch(() => {});
    const d = await api("GET", `/api/clients/${id}`);
    const c = d.client;
    const job = c.billing === "salary";
    const ai = M.aiOn() && !job;
    const body = openSheet(c.name, `
      <div class="muted">${esc(c.company || "")}${c.company ? " · " : ""}${job ? "Salaried job" : esc(c.source)}${c.value ? " · " + money(c.value, c.currency) : ""}${c.contact ? " · " + esc(c.contact) : ""}</div>
      ${job ? "" : `<div class="seg" style="margin:10px 0;flex-wrap:wrap">${d.stages.map((s) => `<button data-x="stage" data-s="${s.key}" class="${s.key === c.stage ? "on" : ""}">${esc(s.label)}</button>`).join("")}</div>`}
      ${c.needs_followup && !job ? `<div class="alert-card" style="margin:8px 0"><div class="t">No reply since ${esc(ago(c.last_contact))}</div><div class="m">Time for a friendly follow-up.</div></div>` : ""}
      <div class="row gap" style="${job ? "margin-top:10px" : ""}">
        ${job ? "" : `<button class="small" data-x="log" data-k="message">${ic("mail")}Sent message</button>
        <button class="small" data-x="log" data-k="reply">${ic("reply")}Got reply</button>
        <button class="small" data-x="log" data-k="call">${ic("call")}Had call</button>
        <button class="small" data-x="log" data-k="proposal">${ic("file")}Sent proposal</button>`}
        <button class="small ghost" data-x="log" data-k="note">${ic("plus")}Note</button>
      </div>
      <div id="cl-log"></div>
      ${ai ? `<div class="row gap" style="margin-top:8px"><button class="small primary" data-x="proposal">${ic("sparkles")}Draft proposal</button><button class="small" data-x="followup">${ic("sparkles")}Draft follow-up</button>
        <input id="cl-extra" placeholder="Extra instructions (optional)" style="flex:1;min-width:120px;background:var(--panel);border:1px solid var(--line);color:var(--text);border-radius:7px;padding:3px 8px;font:inherit;font-size:12px"></div>` : ""}
      <div id="cl-ai"></div>
      ${c.stage === "won" ? billingPanel(c, d.billing, d) : ""}
      ${d.invoices.length ? `<div class="group"><h4>Invoices</h4>${d.invoices.map((i) => `<div class="card" data-x="inv" data-id="${i.id}"><div class="t"><span>${esc(i.number)}</span><span class="stage-chip">${esc(i.status)}</span></div><div class="m">${money(i.total, i.currency)} · due ${day(i.due_at)}</div></div>`).join("")}</div>` : ""}
      ${d.tasks.length ? `<div class="group"><h4>Tasks</h4>${d.tasks.map((t) => `<div class="ev">${t.done_at ? "Done · " : ""}${esc(t.title)} ${t.due_at ? `<span class="k">${esc(M.whenLabel(t.due_at))}</span>` : ""}</div>`).join("")}</div>` : ""}
      ${c.notes ? `<div class="group"><h4>Need / job post</h4><div class="out" style="max-height:160px">${esc(c.notes)}</div></div>` : ""}
      <div class="group"><h4>History</h4>${d.events.map((ev) => `<div class="ev"><span class="k">${day(ev.ts)} · ${esc(ev.kind)}</span><br>${esc(ev.text)}</div>`).join("") || '<div class="muted">Nothing yet.</div>'}</div>
      <div class="row gap"><button class="small" data-x="edit">Edit details</button></div>`);
    body.onclick = async (e) => {
      const b = e.target.closest("[data-x]"); if (!b) return;
      const x = b.dataset.x;
      if (x === "stage") { await api("PATCH", `/api/clients/${id}`, { stage: b.dataset.s }); loadClients(); return openClient(id); }
      if (x === "edit") return editClient(c);
      if (x === "inv") return M.openInvoice(Number(b.dataset.id));
      const again = () => { loadClients(); M.refresh(true); return openClient(id); };
      try {
        if (x === "timesheet") {
          $("cl-pay").innerHTML = `<div class="row gap" style="margin-top:6px"><select id="ts-period" class="inline-in">
            <option value="last_week">Last week</option><option value="week">This week</option>
            <option value="last_month">Last month</option><option value="month">This month</option></select>
            <button class="small primary" data-x="ts-go" data-f="html">Open printable (PDF)</button><button class="small" data-x="ts-go" data-f="csv">CSV</button></div>`;
          return;
        }
        if (x === "ts-go") {
          const r = await api("POST", "/api/timesheet", { client_id: id, period: $("ts-period").value, format: b.dataset.f });
          return toastMsg(`${r.hours} h over ${r.days} day${r.days === 1 ? "" : "s"} · opened ${r.path.split("\\").pop()}`);
        }
        if (x === "rule-del") { await api("DELETE", `/api/hour-rules/${b.dataset.id}`); toastMsg("Rule forgotten"); return again(); }
        if (x === "add-word") { await api("POST", `/api/clients/${id}/match`, { word: b.dataset.w }); toastMsg(`Counting “${b.dataset.w}” for ${c.company || c.name}`); return again(); }
        if (x === "salary") { await api("POST", `/api/clients/${id}/salary`, {}); toastMsg("Salary logged · added to earnings"); return again(); }
        if (x === "retainer") { const inv = await api("POST", `/api/clients/${id}/retainer-invoice`); return M.openInvoice(inv.id); }
        if (x === "hours-invoice") { const inv = await api("POST", "/api/invoices", { client_id: id, period: "month" }); return M.openInvoice(inv.id); }
        if (x === "ms-add") {
          const t = $("ms-title").value.trim(), a = $("ms-amount").value;
          if (!t || !a) return toastMsg("Give the milestone a name and an amount");
          await api("POST", `/api/clients/${id}/milestones`, { title: t, amount: Number(a) }); return again();
        }
        if (x === "ms") { await api("POST", `/api/milestones/${b.dataset.id}/status`, { status: b.dataset.s }); if (b.dataset.s === "paid") toastMsg("Paid · added to earnings"); return again(); }
        if (x === "ms-inv") { const inv = await api("POST", `/api/milestones/${b.dataset.id}/invoice`); return M.openInvoice(inv.id); }
        if (x === "ms-del") { await api("DELETE", `/api/milestones/${b.dataset.id}`); return again(); }
        if (x === "pay") {
          $("cl-pay").innerHTML = `<div class="row gap" style="margin-top:6px"><input id="pay-amt" type="number" step="any" class="inline-in" style="width:110px" placeholder="${c.fee_pct ? "Client paid" : "Amount"}">
            <input id="pay-note" class="inline-in" style="flex:1" placeholder="Note (e.g. week of 14 Dec)"><button class="small primary" data-x="pay-save">Save</button></div>
            ${c.fee_pct ? `<div class="muted tiny">Enter what the client paid; Margin takes off the ${c.fee_pct}% fee.</div>` : ""}`;
          return $("pay-amt").focus();
        }
        if (x === "pay-save") { await api("POST", `/api/clients/${id}/payment`, { gross: $("pay-amt").value, note: $("pay-note").value }); toastMsg("Payment saved"); return again(); }
      } catch (err) { return toastMsg(err.message); }
      if (x === "log") return showLogForm(id, b.dataset.k);
      if (x === "proposal" || x === "followup") {
        const out = $("cl-ai");
        out.innerHTML = '<div class="out"><span class="spin"></span>Writing on your GPU…</div>';
        try {
          const r = x === "proposal"
            ? await api("POST", `/api/clients/${id}/proposal`, { extra: ($("cl-extra") || {}).value || "" })
            : await api("POST", `/api/clients/${id}/followup`);
          out.innerHTML = `<textarea class="out" id="cl-draft" rows="12" style="width:100%;font:inherit">${esc(r.text)}</textarea>
            <div class="row gap"><button class="small" data-x="copy-draft">Copy</button><button class="small primary" data-x="sent-draft" data-k="${x === "proposal" ? "proposal" : "message"}">Copied & sent → log it</button><span class="muted tiny">${(r.ms / 1000).toFixed(1)} s on GPU</span></div>`;
        } catch (err) { out.innerHTML = `<div class="out">${esc(err.message)}</div>`; }
      }
      if (x === "copy-draft") return copy($("cl-draft").value);
      if (x === "sent-draft") {
        await api("POST", `/api/clients/${id}/log`, { kind: b.dataset.k, text: $("cl-draft").value.slice(0, 1500), follow_days: b.dataset.k === "proposal" ? 4 : 3 });
        toastMsg("Logged, follow-up reminder set"); loadClients(); M.refresh(true); return openClient(id);
      }
    };
  }
  const MS_NEXT = { planned: "funded", funded: "submitted", submitted: "paid" };
  const MS_LABEL = { planned: "Planned", funded: "Funded", submitted: "Submitted", invoiced: "Invoiced", paid: "Paid" };
  function billingPanel(c, b, extra = {}) {
    const cur = b.currency;
    const rate = b.effective_rate != null
      ? `<span class="${b.below_target ? "warn" : ""}">${money(b.effective_rate, cur)}/h effective${b.below_target ? " · below your target" : ""}</span>` : "";
    let actions = "";
    if (b.can_invoice_month) actions += b.invoiced_this_month ? "" : `<button class="small primary" data-x="retainer">Invoice this month</button>`;
    if (b.can_invoice_hours) actions += `<button class="small primary" data-x="hours-invoice">Invoice this month's hours</button>`;
    if (b.can_log_salary) actions += `<button class="small primary" data-x="salary">Salary received</button>`;
    actions += `<button class="small" data-x="pay">${b.platform ? "Log Upwork payment" : "Log payment"}</button>`;
    actions += `<button class="small ghost" data-x="timesheet">${ic("file")}Timesheet</button>`;
    let ms = "";
    if (b.uses_milestones) {
      ms = `<div class="group"><h4>Milestones</h4>${b.milestones.map((m) => {
        let btn = "";
        if (m.status !== "paid") {
          if (c.billing === "upwork_fixed") btn = `<button class="small" data-x="ms" data-id="${m.id}" data-s="${MS_NEXT[m.status]}">Mark ${MS_LABEL[MS_NEXT[m.status]].toLowerCase()}</button>`;
          else if (m.status === "planned") btn = `<button class="small" data-x="ms-inv" data-id="${m.id}">Invoice</button><button class="small ghost" data-x="ms" data-id="${m.id}" data-s="paid">Paid</button>`;
          else btn = `<button class="small" data-x="ms" data-id="${m.id}" data-s="paid">Mark paid</button>`;
        }
        return `<div class="card ms"><div class="t"><span>${esc(m.title)}</span><span class="stage-chip ${m.status === "paid" ? "won" : m.status === "submitted" || m.status === "invoiced" ? "proposal" : m.status === "funded" ? "messaged" : ""}">${MS_LABEL[m.status]}</span></div>
          <div class="m"><span>${money(m.amount, cur)}</span>${m.paid_at ? `<span>paid ${day(m.paid_at)}</span>` : ""}<span style="flex:1"></span>${btn}${m.status === "planned" ? `<button class="small ghost" data-x="ms-del" data-id="${m.id}">${ic("x", "sm")}</button>` : ""}</div></div>`;
      }).join("") || '<div class="muted tiny">No milestones yet.</div>'}
        <div class="row gap" style="margin-top:6px"><input id="ms-title" placeholder="${c.billing === "fixed" ? "e.g. 50% deposit" : "e.g. Working prototype"}" class="inline-in" style="flex:1">
        <input id="ms-amount" type="number" step="any" placeholder="Amount" class="inline-in" style="width:90px"><button class="small" data-x="ms-add">${ic("plus")}Add</button></div>
        ${c.billing === "upwork_fixed" ? '<div class="muted tiny">Upwork: client funds a milestone, you submit work, it is paid on approval or automatically after 14 days.</div>' : ""}</div>`;
    }
    const exp = b.expected.length ? `<div class="muted tiny" style="margin-top:4px">${b.expected.map((e) => `Expected ${money(e.amount, cur)}${e.gross !== e.amount ? ` (after fee)` : ""}${e.when ? ` around ${day(e.when)}` : ""} · ${esc(e.label)}`).join("<br>")}</div>` : "";
    return `<div class="group" style="margin-top:12px"><h4>${esc(b.label)}</h4>
      <div class="bill"><div class="t">${esc(b.headline)}</div><div class="m">${esc(b.detail)}</div>
      <div class="m">${rate}${b.paid_total ? `<span>${money(b.paid_total, cur)} received in total</span>` : ""}</div>${exp}</div>
      ${c.match ? `<div class="muted tiny">Counting windows with: ${esc(c.match)}</div>` : `<div class="muted tiny warn">Set "words that identify this client's work" (Edit) so Margin counts your hours.</div>`}
      ${(extra.rules || []).map((r) => `<div class="muted tiny rule">Also: ${r.exe ? esc(r.exe.replace(/\.exe$/, "")) + " windows" : "windows"} with “${esc(r.words)}” <button class="small ghost" data-x="rule-del" data-id="${r.id}" title="Forget this rule">${ic("x", "sm")}</button></div>`).join("")}
      ${(extra.folders || []).length ? `<div class="muted tiny" style="margin-top:4px">Folders you worked in lately (not counted for anyone): ${extra.folders.map((f) => `<button class="own-chip" data-x="add-word" data-w="${esc(f.name)}" title="${dur(f.secs)} in the last 2 weeks">${ic("plus", "sm")}${esc(f.name)}</button>`).join(" ")}</div>` : ""}
      <div class="row gap" style="margin-top:6px">${actions}</div><div id="cl-pay"></div></div>${ms}`;
  }

  function showLogForm(id, kind) {
    const label = { message: "What did you send?", reply: "What did they say?", call: "Call notes", proposal: "Proposal summary", note: "Note" }[kind];
    const follow = kind !== "note" && kind !== "reply";
    $("cl-log").innerHTML = `<div class="form" style="margin-top:8px"><textarea id="cl-text" rows="3" placeholder="${esc(label)}"></textarea>
      <div class="row gap">${follow ? `<label class="row" style="margin:0">Follow up in <select id="cl-days" style="width:auto"><option value="2">2 days</option><option value="3" selected>3 days</option><option value="5">5 days</option><option value="7">1 week</option><option value="">no reminder</option></select></label>` : ""}
      <button class="small primary" id="cl-save">Save</button></div></div>`;
    $("cl-text").focus();
    $("cl-save").onclick = async () => {
      const r = await api("POST", `/api/clients/${id}/log`, { kind, text: $("cl-text").value, follow_days: follow ? $("cl-days").value : "" });
      toastMsg(r.task ? `Saved · follow-up ${M.whenLabel(r.task.remind_at)}` : "Saved");
      loadClients(); M.refresh(true); openClient(id);
    };
  }

  M.tabs.clients = { show: loadClients, refresh: () => { if ($("modal").classList.contains("hidden")) loadClients(); } };
  M.openClient = openClient;

  // ================================================================== MONEY
  const D = { data: null, period: "month" };
  async function loadDesk() { D.data = await api("GET", "/api/desk?period=" + D.period); renderDesk(); }
  function renderDesk() {
    const d = D.data; if (!d) return;
    const cur = (d.profile && d.profile.currency) || "USD";
    const e = d.earnings;
    const max = Math.max(1, ...e.months.map((m) => m.total));
    let html = `<div class="stats">
      <div class="stat"><div class="v">${money(e.this_month, cur)}</div><div class="k">received this month${e.fees_month ? ` · ${money(e.fees_month, cur)} fees` : ""}</div></div>
      <div class="stat"><div class="v">${money(e.last_month, cur)}</div><div class="k">last month</div></div>
      <div class="stat"><div class="v">${money(e.outstanding, cur)}</div><div class="k">${e.outstanding_count} unpaid${e.overdue ? ` · <span style="color:var(--red)">${e.overdue} overdue</span>` : ""}</div></div>
    </div>
    ${d.home ? `<div class="home-line"><span>In ${esc(d.home.currency)} this month: received <b>${money(d.home.received, d.home.currency)}</b> · expected <b>${money(d.home.expected, d.home.currency)}</b>${d.home.unpaid ? ` · unpaid ${money(d.home.unpaid, d.home.currency)}` : ""}</span>
      <button class="small ghost" data-m="rates">Rates</button>
      ${d.home.missing.length ? `<div class="warn tiny" style="width:100%">No rate yet for ${esc(d.home.missing.join(", "))}, so it's left out. Press Rates.</div>` : ""}</div>` : ""}
    <div class="bars">${e.months.map((m) => `<div><i style="height:${(m.total / max) * 100}%"></i>${esc(m.month)}</div>`).join("")}</div>
    <div class="mod-bar" style="margin-top:12px"><button class="small ghost" data-m="weekly">${ic("history")}Weekly reports</button><div class="seg">${[["week", "This week"], ["month", "This month"], ["last_month", "Last month"]].map(([k, l]) => `<button data-m="period" data-p="${k}" class="${D.period === k ? "on" : ""}">${l}</button>`).join("")}</div></div>
    <div class="group"><h4>Hours tracked this ${D.period === "week" ? "week" : "month"}</h4>`;
    if (d.coming_in.length) {
      html = html.replace('<div class="mod-bar" style="margin-top:12px">', `<div class="group"><h4>Coming in · ${money(d.coming_total, cur)}</h4>${d.coming_in.map((x) => `
        <div class="ev"><b>${money(x.amount, x.currency)}</b> <span class="k">${x.when ? day(x.when) : "no date"} · ${esc(x.client)}</span><br>${esc(x.label)}${x.gross !== x.amount ? ` <span class="muted">(${money(x.gross, x.currency)} before fee)</span>` : ""}</div>`).join("")}</div>
        <div class="mod-bar" style="margin-top:12px">`);
    }
    const cm = Object.fromEntries((d.clients_money || []).map((x) => [x.client_id, x]));
    html += d.hours.length ? d.hours.map((h) => {
      const b = cm[h.client_id] || {};
      const act = b.can_invoice_hours ? `<button class="small" data-m="invoice" data-id="${h.client_id}">Invoice hours</button>`
        : b.can_invoice_month && !b.invoiced_this_month ? `<button class="small" data-m="retainer" data-id="${h.client_id}">Invoice month</button>`
        : b.can_log_salary ? `<button class="small" data-m="salary" data-id="${h.client_id}">Salary received</button>` : "";
      return `<div class="card" data-m="client" data-id="${h.client_id}"><div class="t"><span>${esc(h.name)} <span class="muted">· ${esc(b.label || "")}</span></span><span>${dur(h.secs)}</span></div>
      <div class="m"><span>${esc(b.headline || "")}</span>${b.effective_rate != null ? `<span class="${b.below_target ? "warn" : ""}">${money(b.effective_rate, h.currency)}/h effective</span>` : ""}
      ${h.match ? "" : '<span class="warn">add matching words to count hours</span>'}<span style="flex:1"></span>${act}</div></div>`;
    }).join("")
      : `<div class="empty"><b>No clients yet.</b>When you win a lead, set its stage to Client and choose how they pay. Margin then counts hours from your timeline using the client's keywords.</div>`;
    if (d.target_rate) html += `<div class="muted tiny">Your target: ${money(d.target_rate, cur)}/h effective (Settings · My business).</div>`;
    html += `</div><div class="group"><h4>Invoices <button class="small ghost" data-m="blank-invoice" style="float:right">${ic("plus")}Invoice</button></h4>`;
    html += d.invoices.length ? d.invoices.map((i) => `<div class="card" data-m="inv" data-id="${i.id}"><div class="t"><span>${esc(i.number)} · ${esc(i.client_company || i.client_name)}</span><span class="stage-chip ${i.status === "paid" ? "won" : i.status === "sent" ? "proposal" : ""}">${esc(i.status)}</span></div>
      <div class="m"><span>${money(i.total, i.currency)}</span><span class="${i.status === "sent" && i.due_at < Date.now() / 1000 ? "late" : ""}">due ${day(i.due_at)}</span></div></div>`).join("") : '<div class="muted">No invoices yet.</div>';
    html += `</div><div class="group"><h4>Payments <button class="small ghost" data-m="payment" style="float:right">${ic("plus")}Payment</button></h4>`;
    html += d.payments.length ? d.payments.map((p) => `<div class="ev pay"><div><b>${money(p.amount, p.currency)}</b> <span class="k">${day(p.ts)}${p.client_name ? " · " + esc(p.client_name) : ""}</span><br>${esc(p.note)}${p.fee ? ` <span class="muted">(${money(p.fee, p.currency)} fee)</span>` : ""}</div>
      <button class="small ghost" data-m="pay-del" data-id="${p.id}" title="Delete payment">${ic("x", "sm")}</button></div>`).join("") : '<div class="muted">No payments yet.</div>';
    html += `</div><p class="muted tiny">Your name, address and payment details for invoices are in Settings · My business.</p>`;
    setHTML($("v-money"), html);
  }
  $("v-money").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-m]"); if (!b) return;
    const a = b.dataset.m;
    e.stopPropagation();
    if (a === "period") { D.period = b.dataset.p; return loadDesk(); }
    if (a === "client") { M.switchTab("clients"); return openClient(Number(b.dataset.id)); }
    if (a === "invoice") {
      const inv = await api("POST", "/api/invoices", { client_id: Number(b.dataset.id), period: D.period });
      await loadDesk(); return openInvoice(inv.id);
    }
    if (a === "salary") {
      try { await api("POST", `/api/clients/${b.dataset.id}/salary`, {}); toastMsg("Salary logged · added to earnings"); return loadDesk(); }
      catch (err) { return toastMsg(err.message); }
    }
    if (a === "blank-invoice") {
      const billable = D.data.clients.filter((c) => !c.is_job);
      if (!billable.length) return toastMsg("Add a client first (stage: Client)");
      return form("New invoice", [{ key: "client_id", label: "Client", type: "select", options: billable.map((c) => [c.id, c.name]) },
        { key: "period", label: "Hours from", type: "select", options: [["month", "This month"], ["last_month", "Last month"], ["week", "This week"]] },
        { key: "rate", label: "Hourly rate (empty = client's rate)", type: "number" }], {}, async (out) => {
        const inv = await api("POST", "/api/invoices", { client_id: Number(out.client_id), period: out.period, rate: out.rate || "" });
        await loadDesk(); openInvoice(inv.id);
      }, { saveLabel: "Create" });
    }
    if (a === "retainer") {
      try { const inv = await api("POST", `/api/clients/${b.dataset.id}/retainer-invoice`); await loadDesk(); return openInvoice(inv.id); }
      catch (err) { return toastMsg(err.message); }
    }
    if (a === "inv") return openInvoice(Number(b.dataset.id));
    if (a === "weekly") return openWeekly();
    if (a === "rates") return openRates();
    if (a === "pay-del") {
      const pid = b.dataset.id;
      await api("DELETE", `/api/t/payments/${pid}`); loadDesk();
      return showUndo("Payment deleted", () => api("POST", `/api/t/payments/${pid}/restore`).then(loadDesk));
    }
    if (a === "payment") {
      return form("Payment received", [
        { key: "client_id", label: "From", type: "select", options: [["", "—"], ...D.data.clients.map((c) => [c.id, c.name])] },
        { key: "amount", label: "Amount you received", type: "number", hint: "For Upwork clients, log it from the client page so the fee is taken off." },
        { key: "currency", label: "Currency", default: (D.data.profile && D.data.profile.currency) || "USD" },
        { key: "note", label: "Note" }], {}, async (out) => {
        await api("POST", "/api/t/payments", { ...out, client_id: out.client_id ? Number(out.client_id) : null });
        closeSheet(); toastMsg("Payment saved"); loadDesk();
      });
    }
  });

  async function openInvoice(id) {
    const all = D.data ? D.data.invoices : (await api("GET", "/api/desk")).invoices;
    let inv = all.find((i) => i.id === id);
    if (!inv) { D.data = await api("GET", "/api/desk?period=" + D.period); inv = D.data.invoices.find((i) => i.id === id); }
    let lines = JSON.parse(inv.lines || "[]");
    const body = openSheet(`${inv.number} · ${inv.client_company || inv.client_name}`, `
      <div class="seg" style="margin-bottom:10px">${["draft", "sent", "paid"].map((s) => `<button data-i="status" data-s="${s}" class="${inv.status === s ? "on" : ""}">${s[0].toUpperCase() + s.slice(1)}</button>`).join("")}</div>
      <div class="inv-lines" id="inv-lines"></div>
      <button class="small ghost" data-i="add">${ic("plus")}Line</button>
      <div class="big-num" id="inv-total" style="margin:10px 0"></div>
      <label class="field">Notes<textarea id="inv-notes" rows="2" style="width:100%;background:var(--panel);border:1px solid var(--line);color:var(--text);border-radius:8px;padding:6px 8px;font:inherit">${esc(inv.notes)}</textarea></label>
      <div class="row gap"><button class="small primary" data-i="save">Save</button><button class="small" data-i="open">Open printable / PDF</button><button class="small ghost" data-i="del">Delete</button></div>`);
    const draw = () => {
      $("inv-lines").innerHTML = `<div class="inv-line muted tiny"><span>Description</span><span>Qty</span><span>Rate</span><span></span></div>` + lines.map((l, i) => `
        <div class="inv-line"><input data-l="desc" data-n="${i}" value="${esc(l.desc)}"><input data-l="qty" data-n="${i}" type="number" step="any" value="${l.qty}"><input data-l="rate" data-n="${i}" type="number" step="any" value="${l.rate}"><button data-i="rm" data-n="${i}">${ic("x", "sm")}</button></div>`).join("");
      $("inv-total").textContent = money(lines.reduce((s, l) => s + Number(l.qty || 0) * Number(l.rate || 0), 0), inv.currency);
    };
    draw();
    body.oninput = (e) => {
      const t = e.target; if (!t.dataset.l) return;
      lines[Number(t.dataset.n)][t.dataset.l] = t.dataset.l === "desc" ? t.value : Number(t.value);
      $("inv-total").textContent = money(lines.reduce((s, l) => s + Number(l.qty || 0) * Number(l.rate || 0), 0), inv.currency);
    };
    const save = async (extra = {}) => {
      inv = await api("PATCH", `/api/invoices/${id}`, { lines, notes: $("inv-notes").value, ...extra });
      await loadDesk().catch(() => {});
    };
    body.onclick = async (e) => {
      const b = e.target.closest("[data-i]"); if (!b) return;
      const a = b.dataset.i;
      if (a === "add") { lines.push({ desc: "", qty: 1, rate: lines[0] ? lines[0].rate : 0 }); return draw(); }
      if (a === "rm") { lines.splice(Number(b.dataset.n), 1); return draw(); }
      if (a === "save") { await save(); return toastMsg("Invoice saved"); }
      if (a === "status") { await save({ status: b.dataset.s }); toastMsg(b.dataset.s === "paid" ? "Marked paid, payment recorded" : "Status: " + b.dataset.s); return openInvoice(id); }
      if (a === "open") { await save(); const r = await api("POST", `/api/invoices/${id}/open`); return toastMsg("Opened " + r.path.split("\\").pop()); }
      if (a === "del") {
        await api("DELETE", `/api/invoices/${id}`); closeSheet(); loadDesk();
        return showUndo("Invoice deleted", () => api("POST", `/api/invoices/${id}/restore`).then(loadDesk));
      }
    };
  }
  M.openInvoice = openInvoice;

  // ========================================================== MEETING NOTES
  async function openMeeting(id) {
    const n = await api("GET", `/api/meetings/${id}`);
    const tline = n.transcript.map((x) => `<div class="tr-line"><span class="muted tiny">${String(Math.floor(x.t / 60)).padStart(2, "0")}:${String(Math.floor(x.t % 60)).padStart(2, "0")}</span> <b class="${x.who === "You" ? "you" : "them"}">${esc(x.who)}</b> ${esc(x.text)}</div>`).join("");
    const text = [`${n.title || "Call"} (${new Date(n.start_ts * 1000).toLocaleString()})`, n.summary ? "\nSummary\n" + n.summary : "",
      n.decisions.length ? "\nDecisions\n" + n.decisions.map((x) => "- " + x).join("\n") : "",
      n.actions.length ? "\nAction items\n" + n.actions.map((a) => `- ${a.title} (${a.owner === "me" ? "me" : "them"}${a.due ? ", " + a.due : ""})`).join("\n") : ""].join("\n");
    const body = openSheet(n.title || "Call notes", `
      <div class="muted">${new Date(n.start_ts * 1000).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })} · ${n.minutes} min${n.client ? " · " + esc(n.client) : ""}</div>
      ${n.error ? `<p class="warn tiny">${esc(n.error)}</p>` : ""}
      ${n.summary ? `<div class="brief weekly" style="margin-top:8px"><p>${esc(n.summary)}</p></div>` : ""}
      ${n.decisions.length ? `<div class="group"><h4>Decisions</h4><ul class="standup">${n.decisions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>` : ""}
      ${n.actions.length ? `<div class="group"><h4>Action items</h4>${n.actions.map((a) => `<div class="wk-line">${a.owner === "me" ? (a.task_id ? "✓ task added · " : "") : '<span class="muted">them · </span>'}${esc(a.title)}${a.due ? ` <span class="muted tiny">${esc(a.due)}</span>` : ""}</div>`).join("")}</div>` : ""}
      ${tline ? `<details class="group"><summary><h4 style="display:inline">Transcript</h4></summary><div class="transcript">${tline}</div></details>` : ""}
      <div class="row gap"><button class="small" data-mt="copy">Copy notes</button><button class="small ghost" data-mt="del">Delete</button></div>`);
    body.onclick = async (e) => {
      const b = e.target.closest("[data-mt]"); if (!b) return;
      if (b.dataset.mt === "copy") return copy(text, "Notes copied");
      await api("DELETE", `/api/meetings/${id}`); closeSheet(); M.refresh(true);
      showUndo("Meeting notes deleted", () => api("POST", `/api/meetings/${id}/restore`).then(() => M.refresh(true)));
    };
  }
  M.openMeeting = openMeeting;

  // =============================================================== RESTORE
  async function openRestore() {
    const list = await api("GET", "/api/backups");
    const size = (n) => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
    const body = openSheet("Restore from a backup", `
      <p class="muted tiny">Pick a copy. Margin checks it first, then swaps it in the next time it starts. What you have now is kept as a file in the data folder, not deleted.</p>
      ${list.map((b, i) => `<label class="card restore-pick"><input type="radio" name="rb" value="${i}" style="width:auto">
        <span><b>${esc(b.name.replace(/^margin-|\.db(\.enc)?$/g, ""))}</b> · ${esc(b.kind)} · ${size(b.size)}<br><span class="muted tiny">${esc(b.path)}</span></span></label>`).join("")
        || '<div class="empty"><b>No backups found.</b>Margin makes one every day; check back tomorrow.</div>'}
      <label class="field hidden" id="rs-pass-f">Passphrase for the encrypted copy <input id="rs-pass" type="password" autocomplete="off"></label>
      ${list.length ? '<div class="row gap"><button class="small primary" data-rs="go">Restore this copy</button></div>' : ""}`);
    body.onchange = () => {
      const pick = body.querySelector("input[name=rb]:checked");
      $("rs-pass-f").classList.toggle("hidden", !(pick && list[pick.value].encrypted));
    };
    body.onclick = async (e) => {
      const b = e.target.closest("[data-rs]"); if (!b) return;
      const pick = body.querySelector("input[name=rb]:checked");
      if (!pick) return toastMsg("Pick a copy first");
      const item = list[pick.value];
      if (!confirm(`Replace everything in Margin with the copy from ${item.name}?\n\nYour current data is kept aside as a file in the data folder.`)) return;
      b.innerHTML = '<span class="spin"></span>Checking the copy…';
      try {
        const r = await api("POST", "/api/restore", { path: item.path, passphrase: ($("rs-pass") || {}).value || "" });
        body.innerHTML = `<div class="brief"><div class="h">${ic("check")}<span>Ready to restore</span></div>
          <p class="muted">The copy is fine: ${r.counts.notes} notes, ${r.counts.tasks} tasks, ${r.counts.clients} clients.</p>
          <p>Quit Margin from the tray icon, then open it again. It will start with this copy.</p></div>`;
        M.refresh(true);
      } catch (err) { toastMsg(err.message); b.textContent = "Restore this copy"; }
    };
  }
  M.openRestore = openRestore;

  // ================================================================= RATES
  function openRates() {
    const h = D.data.home;
    const body = openSheet(`Rates into ${h.currency}`, `
      <p class="muted tiny">Payments are counted at the rate of the day they arrived; money still expected at the latest rate.</p>
      ${h.rates.map((r) => `<div class="rate-row"><span>1 ${esc(r.currency)} =</span>
        <input type="number" step="any" data-r="${esc(r.currency)}" value="${r.rate != null ? Number(r.rate.toFixed(2)) : ""}" placeholder="rate" class="inline-in">
        <span>${esc(h.currency)}</span><span class="muted tiny">${r.day ? `${esc(r.day)} · ${esc(r.source)}` : "not set"}</span></div>`).join("") || '<div class="muted">No other currencies in use yet.</div>'}
      <div class="row gap" style="margin-top:8px"><button class="small primary" data-r="save">Save rates</button>
        <button class="small" data-r="fetch">Get today's rates</button></div>
      <label class="row" style="margin-top:8px"><input type="checkbox" data-r="auto" ${h.auto ? "checked" : ""} style="width:auto"> Get rates from the internet once a day</label>
      <p class="muted tiny">Rates come from open.er-api.com (free, no account). Only the currency code is sent.</p>`);
    body.onclick = async (e) => {
      const b = e.target.closest("[data-r]"); if (!b || b.tagName === "INPUT" && b.type !== "checkbox") return;
      try {
        if (b.dataset.r === "save") {
          for (const inp of body.querySelectorAll("input[type=number][data-r]")) {
            if (inp.value) await api("POST", "/api/fx", { currency: inp.dataset.r, rate: Number(inp.value) });
          }
          toastMsg("Rates saved");
        } else if (b.dataset.r === "fetch") {
          b.innerHTML = '<span class="spin"></span>Getting rates…';
          await api("POST", "/api/fx/fetch"); toastMsg("Today's rates saved");
        } else if (b.dataset.r === "auto") {
          await api("POST", "/api/profile", { fx_auto: b.checked ? "1" : "" }); return;
        } else return;
      } catch (err) { toastMsg(err.message); }
      await loadDesk(); openRates();
    };
  }

  // ========================================================== WEEKLY REPORT
  async function openWeekly(week) {
    const list = await api("GET", "/api/weekly");
    week = week || (list[0] && list[0].week);
    if (!week) {
      const body = openSheet("Weekly reports", `<div class="empty"><b>No reports yet.</b>Margin makes one every Monday morning for the week before.</div>
        <div class="row gap"><button class="small primary" data-w="make">Make last week's report now</button></div>`);
      body.onclick = async (e) => {
        const b = e.target.closest("[data-w]"); if (!b) return;
        b.innerHTML = '<span class="spin"></span>Working it out…';
        try { const r = await api("POST", "/api/weekly/run", {}); return openWeekly(r.week); } catch (err) { toastMsg(err.message); openWeekly(); }
      };
      return;
    }
    const r = await api("GET", `/api/weekly/${week}`);
    const sec = r.sections.map((s) => `<div class="group"><h4>${esc(s.title)}</h4>${s.items.map((i) => i.startsWith("  ")
      ? `<div class="wk-sub">${esc(i.trim())}</div>` : `<div class="wk-line">${esc(i)}</div>`).join("") || '<div class="muted tiny">Nothing.</div>'}</div>`).join("");
    const others = list.filter((x) => x.week !== week);
    const body = openSheet(`Week ${r.label}`, `
      ${r.summary ? `<div class="brief weekly"><p>${esc(r.summary)}</p></div>` : ""}
      ${sec}
      <div class="row gap"><button class="small" data-w="copy">Copy as text</button><button class="small ghost" data-w="remake">Make again</button></div>
      ${others.length ? `<div class="group" style="margin-top:12px"><h4>Earlier weeks</h4>${others.map((x) => `<div class="card" data-w="week" data-k="${x.week}"><div class="t"><span>${esc(x.label)}</span></div></div>`).join("")}</div>` : ""}`);
    body.onclick = async (e) => {
      const b = e.target.closest("[data-w]"); if (!b) return;
      if (b.dataset.w === "copy") return copy(r.text, "Report copied");
      if (b.dataset.w === "week") return openWeekly(b.dataset.k);
      if (b.dataset.w === "remake") {
        b.innerHTML = '<span class="spin"></span>Working it out…';
        try { await api("POST", "/api/weekly/run", { week }); } catch (err) { toastMsg(err.message); }
        return openWeekly(week);
      }
    };
  }
  M.openWeekly = openWeekly;
  M.tabs.money = { show: loadDesk, refresh: () => { if ($("modal").classList.contains("hidden")) loadDesk(); } };

  // ================================================================== TOOLS
  const T = { data: null, sub: "prompts", filter: "", gpuTimer: null };
  async function loadTools() { T.data = await api("GET", "/api/toolkit"); renderTools(); }
  function renderTools() {
    const d = T.data; if (!d) return;
    const subs = [["prompts", "Prompts"], ["snippets", "Snippets"], ["experiments", "Experiments"], ["reading", "Reading"], ["gpu", "GPU"]];
    let html = `<div class="mod-bar"><div class="seg" style="flex-wrap:wrap">${subs.map(([k, l]) => `<button data-t="sub" data-s="${k}" class="${T.sub === k ? "on" : ""}">${l}</button>`).join("")}</div></div>`;
    const q = T.filter.toLowerCase();
    const bar = (label) => `<div class="mod-bar"><button class="small primary" data-t="new">${ic("plus")}${label}</button><input type="search" data-t="filter" placeholder="Filter" value="${esc(T.filter)}"></div>`;
    if (T.sub === "prompts") {
      const l = d.prompts.filter((p) => !q || `${p.name} ${p.tags} ${p.body}`.toLowerCase().includes(q));
      html += bar("Prompt") + (l.map((p) => `<div class="card" data-t="open" data-id="${p.id}"><div class="t"><span>${esc(p.name)}</span><span class="stage-chip">v${p.version}</span></div>
        <div class="m">${p.tags ? `<span>${esc(p.tags)}</span>` : ""}<span>${esc(ago(p.updated_at))}</span></div><pre>${esc(p.body.slice(0, 300))}</pre></div>`).join("")
        || `<div class="empty"><b>No prompts yet.</b>Save prompts you reuse. Use <code>{{input}}</code> where the input goes, and test them on your GPU.</div>`);
    } else if (T.sub === "snippets") {
      const l = d.snippets.filter((s) => !q || `${s.title} ${s.lang} ${s.tags} ${s.body}`.toLowerCase().includes(q));
      html += bar("Snippet") + (l.map((s) => `<div class="card" data-t="open" data-id="${s.id}"><div class="t"><span>${esc(s.title)}</span><button class="small ghost" data-t="copy" data-id="${s.id}">Copy</button></div>
        <div class="m">${s.lang ? `<span>${esc(s.lang)}</span>` : ""}${s.tags ? `<span>${esc(s.tags)}</span>` : ""}</div><pre>${esc(s.body.slice(0, 400))}</pre></div>`).join("")
        || `<div class="empty"><b>No snippets yet.</b>Keep code you reach for again and again.</div>`);
    } else if (T.sub === "experiments") {
      const l = d.experiments.filter((x) => !q || Object.values(x).join(" ").toLowerCase().includes(q));
      html += bar("Experiment") + (d.experiment_statuses.map((st) => {
        const g = l.filter((x) => x.status === st);
        return g.length ? `<div class="group"><h4>${esc(st)} · ${g.length}</h4>${g.map((x) => `<div class="card" data-t="open" data-id="${x.id}"><div class="t"><span>${esc(x.title)}</span></div>
          <div class="m">${x.model ? `<span>${esc(x.model)}</span>` : ""}${x.dataset ? `<span>${esc(x.dataset)}</span>` : ""}${x.metrics ? `<span class="warn">${esc(x.metrics)}</span>` : ""}</div></div>`).join("")}</div>` : "";
      }).join("") || `<div class="empty"><b>No experiments logged.</b>Track model, settings, data and results so you can compare runs later.</div>`);
    } else if (T.sub === "reading") {
      if (d.reading_suggestions.length) {
        html += `<div class="group"><h4>Papers and articles you opened</h4>${d.reading_suggestions.map((r, i) => `<div class="suggest"><div class="t">${esc(r.title)}</div><div class="m">${dur(r.secs)} · ${esc(ago(r.last))}</div>
          <div class="row gap"><button class="small primary" data-t="read-add" data-n="${i}">Save to list</button></div></div>`).join("")}</div>`;
      }
      const l = d.reading.filter((r) => !q || `${r.title} ${r.notes}`.toLowerCase().includes(q));
      html += bar("Reading") + (l.map((r) => `<div class="card" data-t="open" data-id="${r.id}"><div class="t"><span>${r.status === "read" ? '<span style="color:var(--green)">' + ic("check", "sm") + "</span> " : ""}${esc(r.title)}</span>
        <button class="small ghost" data-t="toggle-read" data-id="${r.id}">${r.status === "read" ? "Unread" : "Done"}</button></div><div class="m">${r.link ? `<span>${esc(r.link)}</span>` : ""}${r.notes ? `<span>${esc(r.notes.slice(0, 80))}</span>` : ""}</div></div>`).join("")
        || `<div class="empty"><b>Reading list is empty.</b>Papers you spend time on show up above to save.</div>`);
    } else if (T.sub === "gpu") {
      html += `<div id="gpu-box"><div class="muted"><span class="spin"></span>Reading GPU…</div></div>`;
    }
    setHTML($("v-tools"), html);
    clearInterval(T.gpuTimer);
    if (T.sub === "gpu") { loadGpu(); T.gpuTimer = setInterval(() => { if (document.body.contains($("gpu-box")) && !$("v-tools").classList.contains("hidden")) loadGpu(); else clearInterval(T.gpuTimer); }, 3000); }
  }
  async function loadGpu() {
    const g = await api("GET", "/api/gpu").catch(() => null);
    const box = $("gpu-box"); if (!box || !g) return;
    if (!g.available) { box.innerHTML = '<div class="empty"><b>No NVIDIA GPU found.</b></div>'; return; }
    const gauge = (label, val, max, unit) => {
      const pct = max ? Math.min(100, (val / max) * 100) : 0;
      return `<div class="gauge"><div class="lbl"><span>${label}</span><span>${val == null ? "–" : Math.round(val)}${unit}${max ? ` / ${Math.round(max)}${unit}` : ""}</span></div><div class="bar"><i class="${pct > 90 ? "max" : pct > 65 ? "hot" : ""}" style="width:${pct}%"></i></div></div>`;
    };
    const ai = g.ai || {};
    box.innerHTML = `<div class="group"><h4>${esc(g.name)} · ${esc(g.at)}</h4>
      ${gauge("GPU load", g.util, 100, "%")}${gauge("VRAM", g.mem_used, g.mem_total, " MB")}${gauge("Temperature", g.temp, 90, "°C")}${gauge("Power", g.power, g.power_limit, " W")}</div>
      <div class="group"><h4>Local AI</h4><div class="ev">${ai.available ? `${esc(ai.model)} · ${ai.loaded ? `in VRAM (${(ai.loaded.vram_mb / 1024).toFixed(1)} GB)` : "not loaded"}` : esc(ai.reason || "not ready")}</div>
      <div class="row gap" style="margin-top:6px"><button class="small" data-t="unload">Free GPU memory now</button></div></div>`;
  }
  $("v-tools").addEventListener("input", (e) => {
    if (e.target.dataset.t === "filter") { T.filter = e.target.value; const pos = e.target.selectionStart; renderTools(); const i = $("v-tools").querySelector('[data-t="filter"]'); i.focus(); i.setSelectionRange(pos, pos); }
  });
  $("v-tools").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-t]"); if (!b) return;
    const a = b.dataset.t, id = Number(b.dataset.id);
    e.stopPropagation();
    if (a === "sub") { T.sub = b.dataset.s; T.filter = ""; return renderTools(); }
    if (a === "unload") { await api("POST", "/api/ai/unload").catch((err) => toastMsg(err.message)); return loadGpu(); }
    if (a === "copy") return copy(T.data.snippets.find((s) => s.id === id).body);
    if (a === "toggle-read") { const r = T.data.reading.find((x) => x.id === id); await api("PATCH", `/api/t/reading/${id}`, { status: r.status === "read" ? "to-read" : "read" }); return loadTools(); }
    if (a === "read-add") { const r = T.data.reading_suggestions[Number(b.dataset.n)]; await api("POST", "/api/t/reading", { title: r.title, source: "auto", minutes: Math.round(r.secs / 60) }); toastMsg("Saved to reading list"); return loadTools(); }
    if (a === "new" || a === "open") {
      if (T.sub === "prompts") return openPrompt(a === "open" ? T.data.prompts.find((p) => p.id === id) : null);
      const table = T.sub;
      const row = a === "open" ? T.data[table].find((x) => x.id === id) : {};
      const FIELDS = {
        snippets: [{ key: "title", label: "Title" }, { key: "lang", label: "Language", placeholder: "python" }, { key: "tags", label: "Tags" }, { key: "body", label: "Code", type: "code", rows: 14 }],
        experiments: [{ key: "title", label: "What are you testing?" }, { key: "status", label: "Status", type: "select", options: T.data.experiment_statuses },
          { key: "model", label: "Model" }, { key: "params", label: "Settings / hyperparameters", type: "textarea", rows: 3 }, { key: "dataset", label: "Data" },
          { key: "metrics", label: "Results / metrics", placeholder: "F1 0.91, latency 120 ms" }, { key: "notes", label: "Notes and conclusions", type: "textarea", rows: 5 }],
        reading: [{ key: "title", label: "Title" }, { key: "link", label: "Link" }, { key: "status", label: "Status", type: "select", options: ["to-read", "read"] }, { key: "notes", label: "Notes / key takeaways", type: "textarea", rows: 6 }],
      }[table];
      return form(a === "open" ? "Edit" : "New", FIELDS, row, async (out) => {
        if (a === "open") await api("PATCH", `/api/t/${table}/${id}`, out); else await api("POST", `/api/t/${table}`, out);
        closeSheet(); toastMsg("Saved"); loadTools();
      }, a === "open" ? { onDelete: async () => {
        await api("DELETE", `/api/t/${table}/${id}`); closeSheet(); loadTools();
        showUndo("Deleted", () => api("POST", `/api/t/${table}/${id}/restore`).then(loadTools));
      } } : {});
    }
  });

  async function openPrompt(p) {
    p = p || { name: "", tags: "", body: "" };
    const versions = p.id ? await api("GET", `/api/prompts/${p.id}/versions`) : [];
    const body = openSheet(p.id ? `Prompt · v${p.version}` : "New prompt", `<div class="form">
      <label class="field">Name<input id="pr-name" value="${esc(p.name)}"></label>
      <label class="field">Tags<input id="pr-tags" value="${esc(p.tags)}" placeholder="rag, extraction"></label>
      <label class="field">Prompt (use {{input}} for the test input)<textarea id="pr-body" class="code" rows="10">${esc(p.body)}</textarea></label>
      <label class="field">What changed (for the version history)<input id="pr-note" placeholder="optional"></label></div>
      <div class="row gap"><button class="small primary" id="pr-save">Save${p.id ? " new version" : ""}</button>${p.id ? '<button class="small ghost" id="pr-del">Delete</button>' : ""}</div>
      <div class="group" style="margin-top:14px"><h4>Test on your GPU</h4>
      <div class="form"><textarea id="pr-input" rows="3" placeholder="Test input"></textarea>
      <label class="row">Temperature <input id="pr-temp" type="number" step="0.1" min="0" max="2" value="0.7" style="width:80px"></label></div>
      <button class="small" id="pr-run" ${M.aiOn() ? "" : "disabled"}>▶ Run</button><div id="pr-out"></div></div>
      ${versions.length > 1 ? `<div class="group"><h4>Versions</h4>${versions.map((v) => `<div class="ev" data-v="${v.version}" style="cursor:pointer"><span class="k">v${v.version} · ${day(v.created_at)}${v.note ? " · " + esc(v.note) : ""}</span><br>${esc(v.body.slice(0, 120))}</div>`).join("")}</div>` : ""}`);
    $("pr-save").onclick = async () => {
      const data = { name: $("pr-name").value, tags: $("pr-tags").value, body: $("pr-body").value, note: $("pr-note").value };
      const r = p.id ? await api("PATCH", `/api/prompts/${p.id}`, data) : await api("POST", "/api/prompts", data);
      toastMsg(`Saved v${r.version}`); await loadTools(); openPrompt(T.data.prompts.find((x) => x.id === r.id));
    };
    if (p.id) $("pr-del").onclick = async () => { await api("DELETE", `/api/prompts/${p.id}`); closeSheet(); loadTools(); toastMsg("Prompt deleted"); };
    $("pr-run").onclick = async () => {
      $("pr-out").innerHTML = '<div class="out"><span class="spin"></span>Running…</div>';
      try {
        const r = await api("POST", "/api/prompts/run", { body: $("pr-body").value, input: $("pr-input").value, temperature: $("pr-temp").value });
        $("pr-out").innerHTML = `<div class="out">${esc(r.output)}</div><div class="muted tiny">${esc(r.model)} · ${(r.ms / 1000).toFixed(1)} s</div>`;
      } catch (err) { $("pr-out").innerHTML = `<div class="out">${esc(err.message)}</div>`; }
    };
    body.addEventListener("click", (e) => {
      const v = e.target.closest("[data-v]"); if (!v) return;
      const ver = versions.find((x) => x.version === Number(v.dataset.v));
      $("pr-body").value = ver.body; toastMsg(`Loaded v${ver.version} into the editor (save to restore it)`);
    });
  }
  M.tabs.tools = { show: loadTools, refresh: () => { if ($("modal").classList.contains("hidden") && T.sub !== "gpu") loadTools(); } };

  // ================================================================= SEARCH
  let searchSeq = 0;
  M.search = async (q) => {
    q = q.trim();
    const card = $("answer");
    if (!q) { card.classList.add("hidden"); return; }
    const mine = ++searchSeq;
    card.classList.remove("hidden");
    card.classList.add("searching");
    $("answer-q").textContent = "Search: " + q;
    $("answer-a").classList.add("loading");
    $("answer-a").innerHTML = '<span class="spin"></span>Searching by meaning…';
    $("answer-meta").textContent = "";
    try {
      const r = await api("GET", "/api/search?q=" + encodeURIComponent(q));
      if (mine !== searchSeq) return;
      $("answer-a").classList.remove("loading");
      $("answer-a").innerHTML = r.results.length ? `<div class="results">${r.results.map((x) => `
        <div class="r" data-kind="${esc(x.kind)}" data-ref="${esc(x.ref)}"><div class="k">${esc(x.kind_label)}</div><div>${esc(x.label)}</div><div class="s">${esc(x.snippet)}</div></div>`).join("")}</div>`
        : "Nothing close enough. Try other words.";
      $("answer-meta").textContent = `${r.indexed} items indexed`;
    } catch (err) {
      $("answer-a").classList.remove("loading");
      $("answer-a").textContent = err.message;
    }
  };
  $("answer-a").addEventListener("click", async (e) => {
    const r = e.target.closest(".r"); if (!r) return;
    const kind = r.dataset.kind, ref = r.dataset.ref;
    const flash = (sel) => setTimeout(() => { const el = document.querySelector(sel); if (el) { el.scrollIntoView({ block: "center" }); el.classList.add("flash"); } }, 250);
    if (kind === "note") { M.switchTab("notes"); flash(`[data-note="${ref}"]`); }
    else if (kind === "task") { M.switchTab("tasks"); flash(`.task[data-id="${ref}"]`); }
    else if (kind === "client") { M.switchTab("clients"); openClient(Number(ref)); }
    else if (["prompt", "snippet", "experiment", "reading"].includes(kind)) {
      T.sub = { prompt: "prompts", snippet: "snippets", experiment: "experiments", reading: "reading" }[kind];
      M.switchTab("tools"); await loadTools();
      if (kind === "prompt") openPrompt(T.data.prompts.find((p) => String(p.id) === ref));
      else flash(`[data-t="open"][data-id="${ref}"]`);
    } else { M.switchTab("day"); }
  });
})();
