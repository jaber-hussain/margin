/* Clients (docs/DESIGN.md): Leads · Clients · Jobs · Lost as person rows, and the client's own page in a sheet.
   Leads are grouped by whose move it is: your turn → waiting on a reply → spotted while you browsed → not contacted. */
(() => {
  "use strict";
  const M = window.M, C = window.C, ic = window.ic;
  const { api, esc, dur, ago, setHTML, toastMsg, showUndo, money, day, copy, openSheet, closeSheet, form } = M;
  const $ = (id) => document.getElementById(id);
  const L = { data: null, view: "leads", filter: "", allSpotted: false };
  const VIEWS = [["leads", "Leads"], ["clients", "Clients"], ["jobs", "Jobs"], ["lost", "Lost"]];
  const SOURCE = { upwork: "Upwork", linkedin: "LinkedIn", fiverr: "Fiverr", referral: "Referral", email: "Email", other: "Other" };
  const sourceName = (s) => SOURCE[s] || s || "Other";
  const daysAgo = (ts) => { const n = Math.floor((Date.now() / 1000 - ts) / 86400); return n < 1 ? "today" : n === 1 ? "yesterday" : `${n} days ago`; };
  const dot = ' <span class="sep">·</span> ';
  const line = (parts) => parts.filter(Boolean).join(dot);

  async function loadClients() {
    L.data = await api("GET", "/api/clients");
    renderClients();
  }

  // ------------------------------------------------------------ the list
  const value = (c) => (c.value ? money(c.value, c.currency) : "");
  const matches = (c) => !L.filter || `${c.name} ${c.company} ${c.notes}`.toLowerCase().includes(L.filter.toLowerCase());
  const section = (title, rows) => (rows.length ? C.sectionHeader(title, { count: rows.length }) + `<div class="c-list">${rows.join("")}</div>` : "");

  function leadsHTML(d) {
    const byId = new Map(d.clients.map((c) => [c.id, c]));
    const talking = d.waiting.filter((w) => matches(byId.get(w.id)));
    const row = (w) => M.waitingRow(w, { nudgeAttrs: `data-c="nudge" data-id="${w.id}" data-mine="${w.last_kind === "Replied" ? 1 : ""}"`, lead: { stage: w.stage, value: value(byId.get(w.id)) } });
    const found = d.clients.filter((c) => c.stage === "found" && matches(c));
    let html = section("Your turn", talking.filter((w) => w.last_kind === "Replied").map(row))
      + section("Waiting on a reply", talking.filter((w) => w.last_kind !== "Replied").map(row));
    if (d.suggestions.length && !L.filter) {
      const shown = L.allSpotted ? d.suggestions : d.suggestions.slice(0, 3), more = d.suggestions.length - 3;
      html += C.sectionHeader("Spotted while you browsed", { count: d.suggestions.length })
        + shown.map((s) => C.lineRow({
          title: s.title, metaHTML: line([esc(sourceName(s.source)), `${dur(s.secs)} on it`, esc(ago(s.last_seen))]),
          rightHTML: C.button("Add lead", { size: 28, attrs: `data-c="sug-add" data-key="${s.key}" aria-label="Add lead: ${esc(s.title)}"` })
            + C.iconButton({ icon: "x", label: `Not a lead: ${s.title}`, attrs: `data-c="sug-no" data-key="${s.key}"` }),
        })).join("")
        + (more > 0 ? `<button type="button" class="c-link c-more" data-c="spotted">${L.allSpotted ? "Show less" : `Show ${more} more`}</button>` : "");
    }
    html += section("Not contacted yet", found.map((c) => C.personRow({
      id: c.id, name: c.name, company: c.company, metaHTML: line([esc(sourceName(c.source)), esc(value(c)), `added ${day(c.created_at)}`]),
      rightHTML: M.aiOn() ? C.button("Draft proposal", { size: 32, attrs: `data-c="draft" data-id="${c.id}"` }) : "",
    })));
    if (html) return html;
    return L.filter ? "" : `<div class="c-empty"><b>No leads yet.</b><span>Press Lead, or type “lead: Sara, needs a support bot, Upwork, $1500” in the bar above. Job posts you spend time on show up here too.</span></div>`;
  }

  /** A client's status, worst first: a late invoice, one that's out, otherwise how they pay. */
  function statusChip(c) {
    if (c.unpaid) {
      const late = Math.floor((Date.now() / 1000 - c.unpaid.due_at) / 86400);
      return late > 0 ? C.chip(`Invoice ${late} day${late === 1 ? "" : "s"} late`, "late") : C.chip("Invoice sent");
    }
    return C.chip(c.is_job ? "Salary" : { monthly: "Retainer", upwork_hourly: "Hourly", hourly: "Hourly", upwork_fixed: "Fixed price", fixed: "Fixed price" }[c.billing] || "");
  }
  function wonHTML(list, empty) {
    if (!list.length) return L.filter ? "" : empty;
    return `<div class="c-list">${list.map((c) => C.personRow({
      id: c.id, name: c.is_job ? c.name : c.company || c.name, company: c.is_job ? c.company : c.company ? c.name : "",
      metaHTML: line([c.hours_week ? `${dur(c.hours_week)} this week` : "No hours this week",
        c.monthly_amount && (c.is_job || c.billing === "monthly") ? `${esc(money(c.monthly_amount, c.currency))}/month` : "",
        c.next_task && c.next_task.remind_at ? `${ic("bell")} ${esc(M.whenLabel(c.next_task.remind_at))}` : ""]),
      rightHTML: statusChip(c),
    })).join("")}</div>`;
  }

  function renderClients() {
    const d = L.data; if (!d) return;
    if (document.querySelector(".c-menu")) return;  // don't redraw under an open menu
    const won = d.clients.filter((c) => c.stage === "won");
    const pools = { leads: d.clients.filter((c) => !["won", "lost"].includes(c.stage)), clients: won.filter((c) => !c.is_job),
      jobs: won.filter((c) => c.is_job), lost: d.clients.filter((c) => c.stage === "lost") };
    const add = { leads: ["Lead", "new"], clients: ["Client", "new-client"], jobs: ["Job", "new-job"] }[L.view];
    let html = C.subTabs(VIEWS, L.view, "data-cview", add ? C.button(add[0], { size: 28, icon: "plus", attrs: `data-c="${add[1]}" aria-label="New ${add[0].toLowerCase()}"` }) : "");
    if (pools[L.view].length >= 8 || L.filter) {
      html += `<input type="search" class="c-input cl-filter" placeholder="Filter by name, company or need" aria-label="Filter" value="${esc(L.filter)}" data-c="filter">`;
    }
    const list = pools[L.view].filter(matches);
    let body;
    if (L.view === "leads") body = leadsHTML(d);
    else if (L.view === "clients") body = wonHTML(list, `<div class="c-empty"><b>No clients yet.</b><span>When you win a lead, set its stage to Client. Margin then counts your hours for them.</span></div>`);
    else if (L.view === "jobs") body = wonHTML(list, `<div class="c-empty"><b>No jobs yet.</b><span>Add a salaried job and Margin counts your hours for it, expects the salary on pay day and never invoices it.</span></div>`);
    else {
      body = list.length ? `<div class="c-list">${list.map((c) => C.personRow({ id: c.id, name: c.name, company: c.company,
        metaHTML: line([esc(sourceName(c.source)), esc(value(c)), `last contact ${daysAgo(c.last_contact)}`]),
        rightHTML: C.button("Reopen", { kind: "ghost", size: 28, attrs: `data-c="reopen" data-id="${c.id}" aria-label="Reopen ${esc(c.name)}"` }) })).join("")}</div>`
        : L.filter ? "" : `<div class="c-empty"><b>Nothing lost.</b><span>Leads that say no end up here, so you can try them again later.</span></div>`;
    }
    html += body || `<p class="c-empty-line">Nobody matches “${esc(L.filter)}”.</p>`;
    setHTML($("v-clients"), html);
  }

  $("v-clients").addEventListener("input", (e) => {
    if (e.target.dataset.c !== "filter") return;
    L.filter = e.target.value; const pos = e.target.selectionStart;
    renderClients();
    const i = $("v-clients").querySelector('[data-c="filter"]'); if (i) { i.focus(); i.setSelectionRange(pos, pos); }
  });
  $("v-clients").addEventListener("click", async (e) => {
    const tab = e.target.closest("[data-cview]");
    if (tab) { L.view = tab.dataset.cview; L.filter = ""; renderClients(); const on = $("v-clients").querySelector(`[data-cview="${L.view}"]`); if (on) on.focus({ preventScroll: true }); return; }
    const b = e.target.closest("button[data-c]"); if (!b) return;
    const a = b.dataset.c, id = Number(b.dataset.id), currency = M.state().profile_currency || "USD";
    try {
      if (a === "new") return editClient({ stage: "found", source: "upwork", billing: "upwork_hourly", fee_pct: 10, currency });
      if (a === "new-client") return newClient();
      if (a === "new-job") return editClient({ stage: "won", source: "other", billing: "salary", fee_pct: 0, billing_day: 1, currency });
      if (a === "spotted") { L.allSpotted = !L.allSpotted; return renderClients(); }
      if (a === "nudge") { await openClient(id); return b.dataset.mine ? undefined : run("followup"); }
      if (a === "draft") { await openClient(id); return run("proposal"); }
      if (a === "reopen") {
        await api("PATCH", `/api/clients/${id}`, { stage: "found" }); await loadClients();
        return showUndo("Moved back to Leads", () => api("PATCH", `/api/clients/${id}`, { stage: "lost" }).then(loadClients));
      }
      if (a === "sug-add") {
        const c = await api("POST", "/api/leads/add", L.data.suggestions.find((x) => x.key === b.dataset.key));
        toastMsg("Lead added"); await loadClients(); return openClient(c.id);
      }
      if (a === "sug-no") { await api("POST", "/api/leads/dismiss", { key: b.dataset.key }); return loadClients(); }
    } catch (err) { toastMsg(err.message); }
  });

  // ------------------------------------------------------------ add / edit
  const FIELDS = () => [
    { key: "name", label: "Name (person or job title)" },
    { key: "company", label: "Company" },
    { key: "contact", label: "Contact (email, phone, profile link)" },
    { key: "source", label: "Source", type: "select", options: ((L.data && L.data.sources) || Object.keys(SOURCE)).map((s) => [s, sourceName(s)]) },
    { key: "stage", label: "Stage", type: "select", options: ((L.data && L.data.stages) || []).map((s) => [s.key, s.label]) },
    { key: "billing", label: "How they pay", type: "select", options: (L.data && L.data.billing_types) || [["hourly", "Hourly (direct)"]],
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
  const newClient = () => editClient({ stage: "won", source: "referral", billing: "hourly", fee_pct: 0, billing_day: 1, currency: M.state().profile_currency || "USD" });
  async function editClient(v) {
    if (!L.data) await loadClients();
    const job = v.billing === "salary", won = v.stage === "won";
    form(v.id ? (job ? "Edit job" : won ? "Edit client" : "Edit lead") : (job ? "New job" : won ? "New client" : "New lead"), FIELDS(), v, async (out) => {
      if (!out.name.trim()) return toastMsg("A name is needed");
      const c = v.id ? await api("PATCH", `/api/clients/${v.id}`, out) : await api("POST", "/api/clients", out);
      toastMsg(v.id ? "Saved" : out.stage !== "won" ? "Lead added" : out.billing === "salary" ? "Job added" : "Client added");
      if (!v.id) L.view = out.stage === "lost" ? "lost" : out.stage !== "won" ? "leads" : out.billing === "salary" ? "jobs" : "clients";
      await loadClients(); $("modal-body").scrollTop = 0; openClient(c.id);
    }, v.id ? { onDelete: async () => {
      await api("DELETE", `/api/clients/${v.id}`); closeSheet(); await loadClients();
      showUndo(`${job ? "Job" : won ? "Client" : "Lead"} deleted`, () => api("POST", `/api/clients/${v.id}/restore`).then(loadClients));
    } } : {});
    $("modal-body").scrollTop = 0;
  }

  // ------------------------------------------------------------ one client
  const KIND = { message: "Message sent", reply: "They replied", call: "Call", proposal: "Proposal sent", note: "Note", stage: "Stage", invoice: "Invoice", payment: "Payment" };
  const INV = { draft: "Draft", sent: "Sent", paid: "Paid" };
  const MS_NEXT = { planned: "funded", funded: "submitted", submitted: "paid" };
  const MS_LABEL = { planned: "Planned", funded: "Funded", submitted: "Submitted", invoiced: "Invoiced", paid: "Paid" };
  const act = (label, x, opts = {}) => C.button(label, { size: 32, ...opts, attrs: `data-x="${x}" ${opts.attrs || ""}` });

  function statusHTML(c) {
    const days = Math.floor((Date.now() / 1000 - c.last_contact) / 86400);
    if (c.needs_followup) return `<span class="warn">${c.stage === "replied" ? "They're waiting on you" : "No reply"} for ${days} days</span>`;
    if (c.next_task && c.next_task.remind_at) return `${ic("bell")} ${esc(M.whenLabel(c.next_task.remind_at))}`;
    return `Last contact ${daysAgo(c.last_contact)}`;
  }

  function billingHTML(c, b, d) {
    const cur = b.currency;
    let btns = "";
    if (b.can_invoice_month && !b.invoiced_this_month) btns += act("Invoice this month", "retainer", { kind: "primary" });
    if (b.can_invoice_hours) btns += act("Invoice this month's hours", "hours-invoice", { kind: "primary" });
    if (b.can_log_salary) btns += act("Salary received", "salary", { kind: "primary" });
    btns += act(b.platform ? "Log Upwork payment" : "Log payment", "pay") + act("Timesheet", "timesheet", { kind: "ghost" });
    const rate = b.effective_rate == null ? "" : `<span class="${b.below_target ? "warn" : ""}">${money(b.effective_rate, cur)}/h effective${b.below_target ? ", below your target" : ""}</span>`;
    const facts = [esc(b.detail), rate, b.paid_total ? `${money(b.paid_total, cur)} received in total` : "",
      ...b.expected.map((e) => `Expecting ${money(e.amount, cur)}${e.gross !== e.amount ? " after fee" : ""}${e.when ? ` around ${day(e.when)}` : ""} (${esc(e.label)})`)].filter(Boolean);
    const words = c.match ? `Counts windows with: ${esc(c.match)}` : `<span class="warn">Hours aren't counted yet: add the words that identify this client's work in Edit details.</span>`;
    let html = `<section class="c-card" aria-labelledby="cl-h-pay"><div class="c-card-h"><h3 class="c-card-t" id="cl-h-pay">${esc(b.label)}</h3></div>
      <p class="cl-head">${esc(b.headline)}</p>${facts.map((f) => `<p class="cl-fact">${f}</p>`).join("")}
      <div class="c-acts">${btns}</div><div id="cl-pay"></div></section>`;
    if (b.uses_milestones) {
      html += C.sectionHeader("Milestones", { count: b.milestones.length || null }) + b.milestones.map((m) => {
        let btn = "";
        if (m.status !== "paid") {
          const to = (label, s, kind) => act(label, "ms", { size: 28, kind, attrs: `data-id="${m.id}" data-s="${s}"` });
          if (c.billing === "upwork_fixed") btn = to(`Mark ${MS_LABEL[MS_NEXT[m.status]].toLowerCase()}`, MS_NEXT[m.status]);
          else if (m.status === "planned") btn = act("Invoice", "ms-inv", { size: 28, attrs: `data-id="${m.id}"` }) + to("Paid", "paid", "ghost");
          else btn = to("Mark paid", "paid");
          if (m.status === "planned") btn += C.iconButton({ icon: "x", label: `Remove ${m.title}`, attrs: `data-x="ms-del" data-id="${m.id}"` });
        }
        return C.lineRow({ title: m.title, metaHTML: `${C.chip(MS_LABEL[m.status], m.status === "paid" ? "ok" : "")}<span>${money(m.amount, cur)}</span>${m.paid_at ? `<span class="sep">·</span><span>${day(m.paid_at)}</span>` : ""}`, rightHTML: btn });
      }).join("") + `<div class="cl-form"><input id="ms-title" class="c-input" aria-label="Milestone name" placeholder="${c.billing === "fixed" ? "50% deposit" : "Working prototype"}">
        <input id="ms-amount" class="c-input cl-num" type="number" step="any" aria-label="Amount" placeholder="Amount">${act("Add", "ms-add", { icon: "plus" })}</div>
        ${c.billing === "upwork_fixed" ? '<p class="c-hint">The client funds a milestone, you submit the work, and it is paid on approval or by itself after 14 days.</p>' : ""}`;
    }
    html += C.sectionHeader("How your hours are counted") + `<p class="cl-fact">${words}</p>`
      + (d.rules || []).map((r) => `<div class="cl-rule"><span>${r.exe ? esc(r.exe.replace(/\.exe$/, "")) + " windows" : "Windows"} with “${esc(r.words)}”</span>${C.iconButton({ icon: "x", label: `Forget this rule: ${r.words}`, attrs: `data-x="rule-del" data-id="${r.id}"` })}</div>`).join("")
      + ((d.folders || []).length ? `<p class="c-hint">Folders you worked in lately that count for nobody yet. Add the ones that are ${esc(c.company || c.name)}:</p>
        <div class="c-acts">${d.folders.map((f) => C.button(f.name, { size: 28, icon: "plus", attrs: `data-x="add-word" data-w="${esc(f.name)}" title="${dur(f.secs)} in the last 2 weeks"` })).join("")}</div>` : "");
    return html;
  }

  /** Press one of the sheet's own buttons (used by "Draft nudge" and "Draft proposal" on the lists). */
  function run(x) { const b = document.querySelector(`#modal [data-x="${x}"]`); if (b) b.click(); }

  async function openClient(id) {
    if (!L.data) await loadClients().catch(() => {});
    const d = await api("GET", `/api/clients/${id}`);
    const c = d.client, job = c.billing === "salary", won = c.stage === "won";
    const firm = won && !job && c.company;  // a client is listed by company, a lead by person
    const sub = [esc(firm ? c.name : c.company), job ? "Salaried job" : esc(sourceName(c.source)), won ? "" : esc(value(c))].filter(Boolean).join(" · ");
    const ai = M.aiOn() && !job;
    const first = c.stage === "found";
    const body = openSheet(firm || c.name, `
      <p class="cl-sub">${sub}</p>
      ${c.contact ? `<p class="cl-sub">${esc(c.contact)} <button type="button" class="c-link" data-x="copy-contact">Copy</button></p>` : ""}
      ${job ? "" : `<div class="cl-stage"><button type="button" class="c-btn c-btn-secondary c-h32" data-x="stage" aria-haspopup="menu" aria-expanded="false"><span>Stage: ${esc(c.stage_label)}</span>${ic("down")}</button><span class="cl-status">${statusHTML(c)}</span></div>`}
      ${won ? billingHTML(c, d.billing, d) : ""}
      ${ai ? `<section class="c-ai cl-ai" aria-label="Drafts from your local AI">${ic("sparkles")}<div class="c-ai-b"><p>Drafts use ${c.notes ? "the job post and your history" : "your history. Paste the job post in Edit details for a better one"}.</p>
        <input id="cl-extra" class="c-input" aria-label="Extra instructions" placeholder="Extra instructions (optional)">
        <div class="c-ai-acts">${act("Draft proposal", "proposal", { kind: first ? "primary" : "secondary" })}${act("Draft follow-up", "followup", { kind: first ? "secondary" : "primary" })}</div></div></section>` : ""}
      <div id="cl-ai"></div>
      ${C.sectionHeader(job ? "Notes" : "What happened?")}
      <div class="c-acts">${job ? "" : [["Sent message", "message"], ["Got a reply", "reply"], ["Had a call", "call"], ["Sent proposal", "proposal"]].map(([l, k]) => act(l, "log", { size: 28, attrs: `data-k="${k}"` })).join("")}${act("Add note", "log", { size: 28, kind: job ? "secondary" : "ghost", attrs: 'data-k="note"' })}</div>
      <div id="cl-log"></div>
      ${d.invoices.length ? C.sectionHeader("Invoices", { count: d.invoices.length }) + d.invoices.map((i) => {
        const late = i.status === "sent" && i.due_at < Date.now() / 1000;
        return C.lineRow({ title: i.number, metaHTML: line([money(i.total, i.currency), `due ${day(i.due_at)}`]), rightHTML: C.chip(late ? "Late" : INV[i.status] || i.status, late ? "late" : i.status === "paid" ? "ok" : ""), chevron: true, attrs: `data-x="inv" data-id="${i.id}"` });
      }).join("") : ""}
      ${d.tasks.length ? C.sectionHeader("Tasks", { count: d.tasks.length }) + d.tasks.map((t) => C.lineRow({ title: t.title, metaHTML: t.done_at ? "Done" : t.due_at ? esc(M.whenLabel(t.due_at)) : "No date" })).join("") : ""}
      ${c.notes ? C.sectionHeader("What they need") + `<div class="cl-text">${esc(c.notes)}</div>` : ""}
      ${C.sectionHeader("History")}
      ${d.events.map((ev) => `<div class="cl-ev"><div class="c-meta">${line([day(ev.ts), esc(KIND[ev.kind] || ev.kind)])}</div>${ev.text ? `<div class="cl-ev-t">${esc(ev.text)}</div>` : ""}</div>`).join("") || '<p class="c-empty-line">Nothing yet.</p>'}
      <div class="c-acts cl-foot">${act("Edit details", "edit", { icon: "edit" })}</div>`);

    const again = () => { loadClients(); M.refresh(true); return openClient(id); };
    const reopen = () => { loadClients(); if (!$("modal").classList.contains("hidden")) openClient(id); };
    const undoable = (text, url) => showUndo(text, () => api("POST", url).then(reopen));
    const setStage = async (s) => {
      if (s === c.stage) return;
      await api("PATCH", `/api/clients/${id}`, { stage: s });
      await again();
      showUndo(`Moved to ${d.stages.find((x) => x.key === s).label}`, () => api("PATCH", `/api/clients/${id}`, { stage: c.stage }).then(reopen));
    };
    const X = {
      stage: (b) => (b.getAttribute("aria-expanded") === "true" ? C.closeMenu()
        : C.menu(b, d.stages.map((s) => ({ id: s.key, label: s.label, on: s.key === c.stage, icon: s.key === c.stage ? "check" : "" })), (s) => setStage(s).catch((e) => toastMsg(e.message)))),
      edit: () => editClient(c),
      "copy-contact": () => copy(c.contact, "Contact copied"),
      inv: (b) => M.openInvoice(Number(b.dataset.id)),
      timesheet: () => {
        $("cl-pay").innerHTML = `<div class="cl-form"><select id="ts-period" class="c-input" aria-label="Period"><option value="last_week">Last week</option><option value="week">This week</option>
          <option value="last_month">Last month</option><option value="month">This month</option></select>${act("Open PDF", "ts-go", { kind: "primary", attrs: 'data-f="html"' })}${act("CSV", "ts-go", { attrs: 'data-f="csv"' })}</div>`;
        $("ts-period").focus();
      },
      "ts-go": async (b) => {
        const r = await api("POST", "/api/timesheet", { client_id: id, period: $("ts-period").value, format: b.dataset.f });
        toastMsg(`${r.hours} h over ${r.days} day${r.days === 1 ? "" : "s"} · opened ${r.path.split("\\").pop()}`);
      },
      "rule-del": async (b) => { await api("DELETE", `/api/hour-rules/${b.dataset.id}`); await again(); undoable("Rule forgotten", `/api/hour-rules/${b.dataset.id}/restore`); },
      "add-word": async (b) => { await api("POST", `/api/clients/${id}/match`, { word: b.dataset.w }); toastMsg(`Counting “${b.dataset.w}” for ${c.company || c.name}`); return again(); },
      salary: async () => { await api("POST", `/api/clients/${id}/salary`, {}); toastMsg("Salary logged · added to earnings"); return again(); },
      retainer: async () => M.openInvoice((await api("POST", `/api/clients/${id}/retainer-invoice`)).id),
      "hours-invoice": async () => M.openInvoice((await api("POST", "/api/invoices", { client_id: id, period: "month" })).id),
      "ms-add": async () => {
        const t = $("ms-title").value.trim(), a = $("ms-amount").value;
        if (!t || !a) return toastMsg("Give the milestone a name and an amount");
        await api("POST", `/api/clients/${id}/milestones`, { title: t, amount: Number(a) }); return again();
      },
      ms: async (b) => { await api("POST", `/api/milestones/${b.dataset.id}/status`, { status: b.dataset.s }); if (b.dataset.s === "paid") toastMsg("Paid · added to earnings"); return again(); },
      "ms-inv": async (b) => M.openInvoice((await api("POST", `/api/milestones/${b.dataset.id}/invoice`)).id),
      "ms-del": async (b) => { await api("DELETE", `/api/milestones/${b.dataset.id}`); await again(); undoable("Milestone removed", `/api/milestones/${b.dataset.id}/restore`); },
      pay: () => {
        $("cl-pay").innerHTML = `<div class="cl-form"><input id="pay-amt" type="number" step="any" class="c-input cl-num" aria-label="Amount" placeholder="${c.fee_pct ? "Client paid" : "Amount"}">
          <input id="pay-note" class="c-input" aria-label="Note" placeholder="Note, e.g. week of 14 Dec">${act("Save", "pay-save", { kind: "primary" })}</div>
          ${c.fee_pct ? `<p class="c-hint">Enter what the client paid; Margin takes off the ${c.fee_pct}% fee.</p>` : ""}`;
        $("pay-amt").focus();
      },
      "pay-save": async () => { await api("POST", `/api/clients/${id}/payment`, { gross: $("pay-amt").value, note: $("pay-note").value }); toastMsg("Payment saved"); return again(); },
      log: (b) => showLogForm(id, b.dataset.k),
      proposal: () => draft("proposal"), followup: () => draft("followup"),
      "copy-draft": () => copy($("cl-draft").value),
      "sent-draft": async (b) => {
        await copy($("cl-draft").value);
        await api("POST", `/api/clients/${id}/log`, { kind: b.dataset.k, text: $("cl-draft").value.slice(0, 1500), follow_days: b.dataset.k === "proposal" ? 4 : 3 });
        toastMsg("Copied and logged · follow-up reminder set"); return again();
      },
    };
    async function draft(what) {
      const out = $("cl-ai"), btns = body.querySelectorAll('[data-x="proposal"], [data-x="followup"]');
      out.innerHTML = '<p class="cl-fact" role="status"><span class="spin"></span>Writing it on this PC…</p>';
      btns.forEach((b) => { b.disabled = true; });
      try {
        const extra = ($("cl-extra") || {}).value || "";
        const r = await api("POST", `/api/clients/${id}/${what}`, what === "proposal" ? { extra } : {});
        if (!out.isConnected) return;  // you moved on meanwhile
        out.innerHTML = `<textarea id="cl-draft" class="c-input cl-draft" rows="12" aria-label="Draft">${esc(r.text)}</textarea>
          <div class="c-acts">${act("Copy and log as sent", "sent-draft", { kind: "primary", attrs: `data-k="${what === "proposal" ? "proposal" : "message"}"` })}${act("Copy", "copy-draft")}</div>`;
        out.scrollIntoView({ block: "nearest" });
      } catch (err) { if (out.isConnected) out.innerHTML = `<p class="cl-fact warn" role="alert">${esc(err.message)}</p>`; }
      finally { btns.forEach((b) => { b.disabled = false; }); }
    }
    body.onclick = async (e) => {
      const b = e.target.closest("[data-x]"); if (!b) return;
      try { await X[b.dataset.x](b); } catch (err) { toastMsg(err.message); }
    };
  }

  function showLogForm(id, kind) {
    const label = { message: "What did you send?", reply: "What did they say?", call: "Call notes", proposal: "Proposal summary", note: "Note" }[kind];
    const follow = kind !== "note" && kind !== "reply";
    $("cl-log").innerHTML = `<textarea id="cl-text" class="c-input cl-note" rows="3" aria-label="${esc(label)}" placeholder="${esc(label)}"></textarea>
      <div class="cl-form">${follow ? `<label class="cl-days">Follow up in <select id="cl-days" class="c-input"><option value="2">2 days</option><option value="3" selected>3 days</option><option value="5">5 days</option><option value="7">1 week</option><option value="">no reminder</option></select></label>` : ""}
      ${C.button("Save", { kind: "primary", attrs: 'id="cl-save"' })}</div>`;
    $("cl-text").focus();
    $("cl-save").onclick = async () => {
      try {
        const r = await api("POST", `/api/clients/${id}/log`, { kind, text: $("cl-text").value, follow_days: follow ? $("cl-days").value : "" });
        toastMsg(r.task ? `Saved · follow-up ${M.whenLabel(r.task.remind_at)}` : "Saved");
        loadClients(); M.refresh(true); openClient(id);
      } catch (err) { toastMsg(err.message); }
    };
  }

  M.tabs.clients = { show: loadClients, refresh: () => { if ($("modal").classList.contains("hidden")) loadClients(); } };
  M.openClient = openClient;
  // Money › + Invoice, when nobody can be invoiced yet.
  M.editClient = async (id) => { M.switchTab("clients"); return editClient((await api("GET", `/api/clients/${id}`)).client); };
  M.newClient = async () => { M.switchTab("clients"); await loadClients(); return newClient(); };
  // Today › Waiting on a reply › Draft nudge: open the lead and start the follow-up draft.
  M.draftFollowup = async (id) => { M.switchTab("clients"); await openClient(id); run("followup"); };
})();
