/* Money (docs/DESIGN.md): Overview · Invoices · Payments, plus the invoice, rates and weekly report sheets.
   Every total stays in its own currency; only the "In PKR" line and the chart convert, at saved rates. */
(() => {
  "use strict";
  const M = window.M, C = window.C, ic = window.ic;
  const { api, esc, dur, setHTML, toastMsg, showUndo, money, day, copy, openSheet, closeSheet, form } = M;
  const $ = (id) => document.getElementById(id);
  const D = { data: null, view: "overview", period: "month", allPays: false, allPaid: false };
  const VIEWS = [["overview", "Overview"], ["invoices", "Invoices"], ["payments", "Payments"]];
  const PERIODS = [["month", "This month"], ["week", "This week"], ["last_month", "Last month"]];
  const STATUS = [["draft", "Draft"], ["sent", "Sent"], ["paid", "Paid"]];
  const FEW = 10;
  const dot = ' <span class="sep">·</span> ';
  const line = (parts) => parts.filter(Boolean).join(dot);
  const num = (text) => `<span class="c-num">${esc(text)}</span>`;
  const profileCur = () => (D.data && D.data.profile && D.data.profile.currency) || "USD";
  /** {USD: 100, PKR: 5000} → "USD 100 + PKR 5,000" */
  const sums = (by) => Object.entries(by).filter(([, v]) => v).map(([c, v]) => money(v, c)).join(" + ");
  const daysLate = (due) => Math.floor((Date.now() / 1000 - due) / 86400);
  const lateText = (due) => { const n = daysLate(due); return `${n} day${n === 1 ? "" : "s"} late`; };
  const isLate = (i) => i.status === "sent" && daysLate(i.due_at) > 0;

  async function loadDesk() { D.data = await api("GET", "/api/desk?period=" + D.period); renderDesk(); }

  // ------------------------------------------------------------ overview
  const short = (v) => (v >= 1e5 ? new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 }).format(v) : Math.round(v).toLocaleString());
  function chartHTML(ch) {
    if (!ch.months.some((m) => m.total)) return "";
    return `<section class="c-card" aria-labelledby="mn-h-ch"><div class="c-card-h"><h2 class="c-card-t" id="mn-h-ch">Received by month</h2><span class="c-hint">${esc(ch.currency)}</span></div>
      ${C.columnChart({ items: ch.months.map((m) => ({ label: m.month, value: m.total, text: short(m.total) })),
        label: `Received by month in ${ch.currency}: ` + ch.months.map((m) => `${m.month} ${Math.round(m.total).toLocaleString()}`).join(", ") })}</section>`;
  }

  function overviewHTML(d) {
    const e = d.earnings, cur = e.currency;
    const also = (k) => (Object.keys(e.also[k]).length ? ` + ${sums(e.also[k])}` : "");
    const tile = (v, label) => C.statTile(v >= 1e6 ? short(v) : Math.round(v).toLocaleString(), `${cur} ${label}`);
    let html = `<div class="c-tiles">${tile(e.this_month, "this month" + also("this_month"))}${tile(e.last_month, "last month" + also("last_month"))}
      ${tile(e.outstanding, `unpaid${also("outstanding")}`)}</div>`;
    if (d.home) {
      const h = d.home;
      html += `<p class="mn-home">In ${esc(h.currency)}: received ${num(Math.round(h.received).toLocaleString())}${dot}coming ${num(Math.round(h.expected).toLocaleString())}${dot}<button type="button" class="c-link" data-m="rates">Rates</button></p>
        ${h.missing.length ? `<p class="mn-home warn">No rate for ${esc(h.missing.join(", "))} yet, so it's left out.</p>` : ""}`;
    }
    if (d.coming_in.length) {
      html += C.sectionHeader("Coming in", { count: d.coming_in.length, rightHTML: esc(sums(d.coming_by)) }) + d.coming_in.map((x) => {
        const late = x.when && daysLate(x.when) > 0;
        const when = !x.when ? "no date" : x.invoice ? `due ${day(x.when)}` : `around ${day(x.when)}`;
        return C.lineRow({
          title: x.client, chevron: true, rightHTML: num(money(x.amount, x.currency)),
          metaHTML: line([late ? (x.invoice ? `<span class="late">${lateText(x.when)}</span>` : `<span class="warn">expected ${day(x.when)}</span>`) : when, esc(x.label)]),
          attrs: x.invoice ? `data-m="inv" data-id="${x.invoice}"` : `data-m="client" data-id="${x.client_id}"`,
        });
      }).join("") + (d.coming_in.some((x) => x.gross !== x.amount) ? `<p class="c-hint">Upwork and transfer fees are already taken off.</p>` : "");
    }
    html += chartHTML(d.chart);
    const cm = Object.fromEntries(d.clients_money.map((x) => [x.client_id, x]));
    const period = PERIODS.find(([k]) => k === D.period)[1];
    if (d.hours.length) {
      html += C.sectionHeader("Clients and jobs", { count: d.hours.length,
        rightHTML: `<button type="button" class="c-link mn-period" data-m="period" aria-haspopup="menu" aria-expanded="false" aria-label="Hours from: ${period}">${period}${ic("down")}</button>` })
        + `<div class="c-list">${d.hours.map((h) => {
          const b = cm[h.client_id] || {};
          const act = (label, m) => C.button(label, { size: 32, attrs: `data-m="${m}" data-id="${h.client_id}" aria-label="${label}: ${esc(h.name)}"` });
          const right = b.can_invoice_hours && h.secs ? act("Invoice hours", "invoice") : b.can_invoice_month && !b.invoiced_this_month ? act("Invoice month", "retainer")
            : b.can_log_salary ? act("Salary received", "salary") : "";
          return C.personRow({ id: h.client_id, name: h.name, rightHTML: right, metaHTML: line([
            h.match ? (h.secs ? dur(h.secs) : "no hours") : `<span class="warn">hours aren't counted yet</span>`,
            b.effective_rate == null ? "" : `<span class="${b.below_target ? "warn" : ""}">${money(b.effective_rate, h.currency)}/h${b.below_target ? ", below target" : ""}</span>`,
            esc(b.label || "")]) });
        }).join("")}</div>${d.target_rate ? `<p class="c-hint">Your target is ${money(d.target_rate, profileCur())}/h after fees. Change it in Settings, Business details.</p>` : ""}`;
    } else {
      html += `<div class="c-empty mn-gap"><b>No clients yet.</b><span>When you win a lead, set its stage to Client and choose how they pay. Hours, invoices and payments then show up here.</span></div>`;
    }
    return html + `<div class="mn-gap">${C.lineRow({ title: "Weekly reports", metaHTML: "Hours, money, tasks and leads, week by week", chevron: true, attrs: 'data-m="weekly"' })}</div>`;
  }

  // ------------------------------------------------------------ invoices and payments
  const invoiceRow = (i) => C.lineRow({
    title: i.client_company || i.client_name, chevron: true, attrs: `data-m="inv" data-id="${i.id}"`, rightHTML: num(money(i.total, i.currency)),
    metaHTML: line([isLate(i) ? `<span class="late">${lateText(i.due_at)}</span>` : i.status === "paid" ? (i.paid_at ? `paid ${day(i.paid_at)}` : "paid") : `due ${day(i.due_at)}`, esc(i.number)]),
  });
  const more = (n, open, key) => (n > FEW ? `<button type="button" class="c-link c-more" data-m="${key}">${open ? "Show less" : `Show ${n - FEW} more`}</button>` : "");

  function invoicesHTML(d) {
    const of = (s) => d.invoices.filter((i) => i.status === s);
    const sent = of("sent").sort((a, b) => a.due_at - b.due_at), drafts = of("draft"), paid = of("paid");
    if (!d.invoices.length) return `<div class="c-empty"><b>No invoices yet.</b><span>Press Invoice to make one from the hours you tracked. Your name and payment details come from Settings, Business details.</span></div>`;
    const sec = (t, rows, extra = "", all = rows) => (rows.length ? C.sectionHeader(t, { count: all.length }) + rows.map(invoiceRow).join("") + extra : "");
    return sec("Unpaid", sent) + sec("Drafts", drafts) + sec("Paid", D.allPaid ? paid : paid.slice(0, FEW), more(paid.length, D.allPaid, "all-paid"), paid);
  }

  function paymentsHTML(d) {
    if (!d.payments.length) return `<div class="c-empty"><b>No payments yet.</b><span>They appear when you mark an invoice or milestone paid, or log one with Payment.</span></div>`;
    const shown = D.allPays ? d.payments : d.payments.slice(0, FEW), year = new Date().getFullYear();
    let html = "", month = "";
    for (const p of shown) {
      const t = new Date(p.ts * 1000), m = t.toLocaleDateString(undefined, t.getFullYear() === year ? { month: "long" } : { month: "long", year: "numeric" });
      if (m !== month) { month = m; html += C.sectionHeader(m); }
      html += C.lineRow({ title: p.client_name || p.note || "Payment", metaHTML: line([day(p.ts), p.client_name ? esc(p.note) : "", p.fee ? `${money(p.fee, p.currency)} fee` : ""]),
        rightHTML: num(money(p.amount, p.currency)) + C.iconButton({ icon: "x", label: `Delete payment: ${money(p.amount, p.currency)}, ${day(p.ts)}`, attrs: `data-m="pay-del" data-id="${p.id}"` }) });
    }
    return html + more(d.payments.length, D.allPays, "all-pays");
  }

  function renderDesk() {
    const d = D.data; if (!d) return;
    if (document.querySelector(".c-menu")) return;  // don't redraw under an open menu
    const add = { invoices: ["Invoice", "blank-invoice"], payments: ["Payment", "payment"] }[D.view];
    const f = $("v-money").contains(document.activeElement) ? document.activeElement.dataset : {};
    setHTML($("v-money"), C.subTabs(VIEWS, D.view, "data-mview", add ? C.button(add[0], { size: 28, icon: "plus", attrs: `data-m="${add[1]}" aria-label="New ${add[0].toLowerCase()}"` }) : "")
      + (D.view === "invoices" ? invoicesHTML(d) : D.view === "payments" ? paymentsHTML(d) : overviewHTML(d)));
    if (f.m && !$("v-money").contains(document.activeElement)) {  // the button you were on was redrawn: stay on it
      const again = $("v-money").querySelector(`[data-m="${f.m}"]${f.id ? `[data-id="${f.id}"]` : ""}`);
      if (again) again.focus({ preventScroll: true });
    }
  }

  const ACTS = {
    inv: (id) => openInvoice(id),
    client: (id) => { M.switchTab("clients"); return M.openClient(id); },
    weekly: () => openWeekly(),
    rates: () => openRates(),
    "all-paid": () => { D.allPaid = !D.allPaid; renderDesk(); },
    "all-pays": () => { D.allPays = !D.allPays; renderDesk(); },
    period: (_, b) => (b.getAttribute("aria-expanded") === "true" ? C.closeMenu()
      : C.menu(b, PERIODS.map(([id, label]) => ({ id, label, on: id === D.period, icon: id === D.period ? "check" : "" })),
        (k) => { D.period = k; loadDesk().catch((e) => toastMsg(e.message)); })),
    invoice: async (id) => { const inv = await api("POST", "/api/invoices", { client_id: id, period: D.period }); return openInvoice(inv.id); },
    retainer: async (id) => { const inv = await api("POST", `/api/clients/${id}/retainer-invoice`); return openInvoice(inv.id); },
    salary: async (id) => {
      const p = await api("POST", `/api/clients/${id}/salary`, {}); await loadDesk();
      if (p && p.id) showUndo("Salary logged", () => api("DELETE", `/api/t/payments/${p.id}`).then(loadDesk)); else toastMsg("Salary logged");
    },
    "pay-del": async (id) => {
      await api("DELETE", `/api/t/payments/${id}`); await loadDesk();
      showUndo("Payment deleted", () => api("POST", `/api/t/payments/${id}/restore`).then(loadDesk));
    },
    "blank-invoice": () => {
      const billable = D.data.clients.filter((c) => !c.is_job);
      if (!billable.length) return noOneToInvoice(D.data.clients);
      const pay = Object.fromEntries(D.data.clients_money.map((x) => [x.client_id, x]));
      const byHours = (v) => !(pay[v.client_id] || {}).can_invoice_month;  // a monthly retainer is invoiced as its amount
      form("New invoice", [{ key: "client_id", label: "Client", type: "select", options: billable.map((c) => [c.id, c.name]) },
        { key: "period", label: "Hours from", type: "select", options: PERIODS, show: byHours },
        { key: "rate", label: "Hourly rate", type: "number", hint: "Leave empty to use the client's rate.", show: byHours }], {}, async (out) => {
        if (!byHours(out)) {
          if (pay[out.client_id].invoiced_this_month) return toastMsg("This month's retainer already has an invoice");
          return ACTS.retainer(Number(out.client_id));
        }
        const inv = await api("POST", "/api/invoices", { client_id: Number(out.client_id), period: out.period, rate: out.rate || "" });
        await openInvoice(inv.id);
      }, { saveLabel: "Create" });
    },
    payment: () => form("Payment received", [
      { key: "client_id", label: "From", type: "select", options: [["", "Nobody in the list"], ...D.data.clients.map((c) => [c.id, c.name])] },
      { key: "amount", label: "Amount you received", type: "number", hint: "For Upwork clients, log it on the client's page so the fee is taken off." },
      { key: "currency", label: "Currency", default: profileCur() },
      { key: "note", label: "Note" }], {}, async (out) => {
      if (!(out.amount > 0)) return toastMsg("Enter the amount");
      await api("POST", "/api/t/payments", { ...out, currency: out.currency.trim().toUpperCase() || profileCur(), client_id: out.client_id ? Number(out.client_id) : null });
      closeSheet(); toastMsg("Payment saved"); return loadDesk();
    }),
  };
  $("v-money").addEventListener("click", async (e) => {
    const tab = e.target.closest("[data-mview]");
    if (tab) { D.view = tab.dataset.mview; renderDesk(); const on = $("v-money").querySelector(`[data-mview="${D.view}"]`); if (on) on.focus({ preventScroll: true }); return; }
    const b = e.target.closest("[data-m]"); if (!b) return;
    e.stopPropagation();
    try { await ACTS[b.dataset.m](Number(b.dataset.id), b); } catch (err) { toastMsg(err.message); }
  });

  /** "+ Invoice" with nobody to invoice: say why, and offer the way out. */
  function noOneToInvoice(jobs) {
    const names = jobs.map((c) => c.name), one = jobs.length === 1;
    const why = !jobs.length ? C.empty("No clients yet.", "Add the client you want to invoice, or move a lead to the Client stage.")
      : `<p>${esc(names.join(", "))} ${one ? "is saved as a salaried job" : "are saved as salaried jobs"}. Margin doesn't invoice a salary: you log it with one click when it arrives.</p>
        <p class="cl-sub">Do you send ${one ? "them" : "one of them"} an invoice? Change “How they pay” to Monthly retainer (same amount every month) or Hourly.</p>`;
    const body = openSheet("New invoice", `${why}<div class="c-acts">${jobs.map((c, i) => C.button(one ? "Change how they pay" : `Change ${c.name}`, { kind: i ? "secondary" : "primary", size: 38, attrs: `data-no="edit" data-id="${c.id}"` })).join("")}${C.button("Add a client", { kind: jobs.length ? "secondary" : "primary", size: 38, attrs: 'data-no="new"' })}</div>`);
    body.onclick = async (e) => {
      const b = e.target.closest("[data-no]"); if (!b) return;
      try { await (b.dataset.no === "edit" ? M.editClient(Number(b.dataset.id)) : M.newClient()); } catch (err) { toastMsg(err.message); }
    };
  }

  // ------------------------------------------------------------ one invoice (saves as you go)
  async function openInvoice(id) {
    await loadDesk();
    let inv = D.data.invoices.find((i) => i.id === id);
    if (!inv) return toastMsg("That invoice was deleted");
    const lines = JSON.parse(inv.lines || "[]");
    const label = Object.fromEntries(STATUS)[inv.status];
    const right = isLate(inv) ? `<span class="late">${lateText(inv.due_at)}</span>` : inv.status === "paid" ? (inv.paid_at ? `Paid ${day(inv.paid_at)}` : "Paid") : `Due ${day(inv.due_at)}`;
    const locked = inv.status === "paid", ro = locked ? "readonly" : "";  // a paid invoice must keep matching its payment
    const next = { draft: ["Mark as sent", "sent"], sent: ["Mark paid", "paid"] }[inv.status];
    const body = openSheet(inv.client_company || inv.client_name, `
      <p class="cl-sub">${esc(inv.number)} · issued ${day(inv.issued_at)}</p>
      <div class="cl-stage"><button type="button" class="c-btn c-btn-secondary c-h32" data-i="status" aria-haspopup="menu" aria-expanded="false"><span>Status: ${label}</span>${ic("down")}</button><span class="cl-status">${right}</span></div>
      ${C.sectionHeader("Lines")}
      <div id="inv-lines"></div>
      <div class="mn-total">${locked ? "<span></span>" : C.button("Add line", { size: 32, icon: "plus", attrs: 'data-i="add"' })}<output id="inv-total" class="mn-sum" aria-label="Total"></output></div>
      <label class="field">Notes on the invoice<textarea id="inv-notes" rows="2" ${ro}>${esc(inv.notes)}</textarea></label>
      <div class="c-acts">${next ? C.button(next[0], { kind: "primary", size: 38, attrs: `data-i="next" data-s="${next[1]}"` }) : ""}${C.button("Open to print or save as PDF", { size: 38, attrs: 'data-i="open"' })}</div>
      <div class="c-acts cl-foot">${C.button("Delete invoice", { kind: "ghost", size: 32, attrs: 'data-i="del"' })}<span class="mn-saved c-hint" id="inv-saved" role="status">${locked ? "Paid, so it's locked. Change the status to edit." : "Changes save by themselves."}</span></div>`);
    const total = () => { $("inv-total").textContent = money(lines.reduce((s, l) => s + Number(l.qty || 0) * Number(l.rate || 0), 0), inv.currency); };
    const draw = () => {
      $("inv-lines").innerHTML = `<div class="mn-line mn-line-h" aria-hidden="true"><span>Description</span><span>Qty</span><span>Rate</span></div>` + lines.map((l, i) => `
        <div class="mn-line"><input class="c-input" ${ro} data-l="desc" data-n="${i}" aria-label="Description, line ${i + 1}" value="${esc(l.desc)}">
          <input class="c-input" ${ro} data-l="qty" data-n="${i}" type="number" step="any" aria-label="Quantity, line ${i + 1}" value="${esc(l.qty)}">
          <input class="c-input" ${ro} data-l="rate" data-n="${i}" type="number" step="any" aria-label="Rate, line ${i + 1}" value="${esc(l.rate)}">
          ${locked ? "" : C.iconButton({ icon: "x", label: `Remove line ${i + 1}`, attrs: `data-i="rm" data-n="${i}"` })}</div>`).join("");
      total();
    };
    draw();
    let queue = Promise.resolve();  // one save at a time, in order
    const save = (extra = {}) => {
      const sent = { lines: lines.map((l) => ({ ...l })), notes: $("inv-notes") ? $("inv-notes").value : inv.notes, ...extra };
      queue = queue.catch(() => {}).then(() => api("PATCH", `/api/invoices/${id}`, sent));
      return queue;
    };
    const quietSave = () => save().then(() => { const s = $("inv-saved"); if (s) s.textContent = "Saved"; }, (err) => toastMsg(err.message)).then(() => loadDesk().catch(() => {}));
    const setStatus = async (s) => {
      const was = inv.status; if (s === was) return;
      await save({ status: s }); await openInvoice(id);
      showUndo(s === "paid" ? "Marked paid, payment recorded" : `Marked as ${s}`, () => api("PATCH", `/api/invoices/${id}`, { status: was })
        .then(() => ($("modal").classList.contains("hidden") ? loadDesk() : openInvoice(id))));
    };
    body.oninput = (e) => {
      const t = e.target; if (!t.dataset.l) return;
      lines[Number(t.dataset.n)][t.dataset.l] = t.dataset.l === "desc" ? t.value : Number(t.value);
      total();
    };
    body.onchange = (e) => { if (e.target.dataset.l || e.target.id === "inv-notes") quietSave(); };
    const X = {
      status: (b) => (b.getAttribute("aria-expanded") === "true" ? C.closeMenu()
        : C.menu(b, STATUS.map(([k, l]) => ({ id: k, label: l, on: k === inv.status, icon: k === inv.status ? "check" : "" })), (s) => setStatus(s).catch((err) => toastMsg(err.message)))),
      next: (b) => setStatus(b.dataset.s),
      add: () => { lines.push({ desc: "", qty: 1, rate: lines[0] ? lines[0].rate : 0 }); draw(); body.querySelector(`[data-l="desc"][data-n="${lines.length - 1}"]`).focus(); },
      rm: (b) => {
        const n = Number(b.dataset.n), [gone] = lines.splice(n, 1); draw(); quietSave();
        showUndo("Line removed", () => { lines.splice(n, 0, gone); if ($("inv-lines")) draw(); return quietSave(); });
      },
      open: async () => { await (locked ? queue : save()); const r = await api("POST", `/api/invoices/${id}/open`); toastMsg("Opened " + r.path.split("\\").pop()); },
      del: async () => {
        await queue.catch(() => {}); await api("DELETE", `/api/invoices/${id}`); closeSheet(); await loadDesk();
        showUndo("Invoice deleted", () => api("POST", `/api/invoices/${id}/restore`).then(loadDesk));
      },
    };
    body.onclick = async (e) => {
      const b = e.target.closest("[data-i]"); if (!b) return;
      try { await X[b.dataset.i](b); } catch (err) { toastMsg(err.message); }
    };
  }

  // ------------------------------------------------------------ rates
  function openRates() {
    const h = D.data.home;
    const body = openSheet(`Rates into ${h.currency}`, `
      <p class="cl-sub">Payments count at the rate of the day they arrived, money still coming at the latest rate.</p>
      ${h.rates.map((r) => `<label class="field"><span>1 ${esc(r.currency)} in ${esc(h.currency)}</span><input type="number" step="any" min="0" data-cur="${esc(r.currency)}" value="${r.rate != null ? Number(r.rate.toFixed(4)) : ""}">
        <span class="c-hint">${r.day ? `From ${esc(new Date(r.day + "T12:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" }))}, ${r.source === "manual" ? "typed by you" : esc(r.source)}` : "Not set yet"}</span></label>`).join("") || '<p class="c-empty-line">You only use one currency so far.</p>'}
      <div class="c-acts">${h.rates.length ? C.button("Save", { kind: "primary", size: 38, attrs: 'data-r="save"' }) : ""}${C.button("Get today's rates", { size: 38, attrs: 'data-r="fetch"' })}</div>
      <label class="c-switch"><input type="checkbox" id="fx-auto" ${h.auto ? "checked" : ""}><span>Get rates from the internet once a day</span></label>
      <p class="c-hint">Rates come from open.er-api.com (free, no account). Only the currency code is sent.</p>`);
    body.onchange = async (e) => {
      if (e.target.id !== "fx-auto") return;
      try { await api("POST", "/api/profile", { fx_auto: e.target.checked ? "1" : "" }); await loadDesk(); } catch (err) { toastMsg(err.message); }
    };
    body.onclick = async (e) => {
      const b = e.target.closest("[data-r]"); if (!b) return;
      b.disabled = true;
      try {
        if (b.dataset.r === "save") {
          for (const i of body.querySelectorAll("[data-cur]")) {
            const old = h.rates.find((r) => r.currency === i.dataset.cur);
            if (i.value && Number(i.value) !== Number((old.rate || 0).toFixed(4))) await api("POST", "/api/fx", { currency: i.dataset.cur, rate: Number(i.value) });
          }
          toastMsg("Rates saved");
        } else { await api("POST", "/api/fx/fetch"); toastMsg("Today's rates saved"); }
        await loadDesk(); openRates();
      } catch (err) { b.disabled = false; toastMsg(err.message); }
    };
  }

  // ------------------------------------------------------------ weekly report
  /** The report is stored as plain lines ("Label: value", details indented under it): draw them as list rows. */
  function reportSection(s) {
    const split = !/^Tasks done/.test(s.title), rows = [];
    const mark = (t) => esc(t).replace(/below your .+? target/, '<span class="warn">$&</span>').replace(/\(overdue\)/, '<span class="late">$&</span>');
    for (const i of s.items) {
      if (i.startsWith("  ") && rows.length) { rows[rows.length - 1].subs.push(mark(i.trim())); continue; }
      const m = split && /^(.+?): (.+)$/.exec(i);
      rows.push({ title: m ? m[1] : i, value: m ? m[2] : "", subs: [] });
    }
    const head = /^(.+): (\d+)$/.exec(s.title);
    return C.sectionHeader(head ? head[1] : s.title, { count: head ? head[2] : null }) + (rows.map((r) => {
      const short = r.value.length <= 22;
      const subs = [short ? "" : mark(r.value), ...r.subs].filter(Boolean);
      return C.lineRow({ title: r.title, metaHTML: subs.map((x) => `<span class="mn-sub">${x}</span>`).join(""), rightHTML: short && r.value ? num(r.value) : "" });
    }).join("") || '<p class="c-empty-line">Nothing.</p>');
  }

  async function openWeekly(week) {
    const list = await api("GET", "/api/weekly");
    week = week || (list[0] && list[0].week);
    const make = async (b, wk) => {
      b.disabled = true; b.innerHTML = '<span class="spin"></span>Working it out…';
      try { const r = await api("POST", "/api/weekly/run", wk ? { week: wk } : {}); return openWeekly(r.week); } catch (err) { toastMsg(err.message); return openWeekly(wk); }
    };
    if (!week) {
      const body = openSheet("Weekly reports", `<div class="c-empty"><b>No reports yet.</b><span>Margin makes one every Monday morning for the week before.</span>${C.button("Make last week's report", { kind: "primary", attrs: 'data-w="make"' })}</div>`);
      body.onclick = (e) => { const b = e.target.closest("[data-w]"); if (b) make(b); };
      return;
    }
    const r = await api("GET", `/api/weekly/${week}`);
    const others = list.filter((x) => x.week !== week);
    const body = openSheet(`Week ${r.label}`, `
      ${r.summary ? C.aiStrip({ textHTML: esc(r.summary) }) : ""}
      ${r.sections.map(reportSection).join("")}
      <div class="c-acts">${C.button("Copy as text", { size: 38, attrs: 'data-w="copy"' })}${C.button("Make it again", { kind: "ghost", size: 38, attrs: 'data-w="remake"' })}</div>
      ${others.length ? C.sectionHeader("Other weeks", { count: others.length }) + others.map((x) => C.lineRow({ title: x.label, chevron: true, attrs: `data-w="week" data-k="${x.week}"` })).join("") : ""}`);
    body.scrollTop = 0;
    body.onclick = async (e) => {
      const b = e.target.closest("[data-w]"); if (!b) return;
      if (b.dataset.w === "copy") return copy(r.text, "Report copied");
      if (b.dataset.w === "remake") return make(b, week);
      try { await openWeekly(b.dataset.k); $("modal-title").focus(); } catch (err) { toastMsg(err.message); }
    };
  }

  M.openInvoice = openInvoice;
  M.openWeekly = openWeekly;
  M.tabs.money = { show: loadDesk, refresh: () => { if ($("modal").classList.contains("hidden")) return loadDesk(); } };
})();
