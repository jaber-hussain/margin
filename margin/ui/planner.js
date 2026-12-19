/* Margin day planner: Plan (a day's ordered list with estimates vs free hours), Week, and Board views
   for the Tasks tab. The plain list stays in app.js. */
(() => {
  "use strict";
  const M = window.M;
  const { api, esc, toastMsg, whenLabel } = M;
  const P = { view: "list", day: null, boardClient: "all", clients: null };
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const today = () => iso(new Date());
  const addDays = (dayIso, n) => { const d = new Date(dayIso + "T12:00:00"); d.setDate(d.getDate() + n); return iso(d); };
  const dayName = (dayIso) => {
    if (dayIso === today()) return "Today";
    if (dayIso === addDays(today(), 1)) return "Tomorrow";
    if (dayIso === addDays(today(), -1)) return "Yesterday";
    return new Date(dayIso + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" });
  };
  const mins = (m) => (m >= 60 ? `${Math.floor(m / 60)}h${m % 60 ? " " + (m % 60) + "m" : ""}` : `${m}m`);
  const EST = [0, 15, 30, 60, 90, 120, 180, 240];

  function hm(s) { const [h, m] = String(s || "0:0").split(":").map(Number); return h * 60 + (m || 0); }
  /** Minutes still free in the work day of `dayIso` (all of it for a future day). */
  function freeMinutes(dayIso, st) {
    const start = hm(st.work_start || "09:00"), end = hm(st.work_end || "18:00");
    if (dayIso > today()) return Math.max(0, end - start);
    if (dayIso < today()) return 0;
    const now = new Date(), cur = now.getHours() * 60 + now.getMinutes();
    return Math.max(0, end - Math.max(start, cur));
  }

  // -------------------------------------------------------------- views
  function seg() {
    return `<div class="mod-bar"><div class="seg">${[["list", "List"], ["plan", "Plan"], ["week", "Week"], ["board", "Board"]]
      .map(([k, l]) => `<button data-pl="view" data-v="${k}" class="${P.view === k ? "on" : ""}">${l}</button>`).join("")}</div></div>`;
  }

  function planRow(t, i, n) {
    return `<div class="pl-row" draggable="true" data-tid="${t.id}">
      <span class="grip" title="Drag to reorder">⋮⋮</span>
      <span class="pl-t">${esc(t.title)}${t.due_at ? ` <span class="muted tiny">${esc(whenLabel(t.due_at))}</span>` : ""}</span>
      <select data-pl="est" data-tid="${t.id}" class="pl-est" title="How long it takes">${EST.map((m) => `<option value="${m}" ${m === (t.estimate_min || 0) ? "selected" : ""}>${m ? mins(m) : "–"}</option>`).join("")}</select>
      <button class="small ghost" data-pl="up" data-tid="${t.id}" ${i === 0 ? "disabled" : ""} title="Earlier">↑</button>
      <button class="small ghost" data-pl="down" data-tid="${t.id}" ${i === n - 1 ? "disabled" : ""} title="Later">↓</button>
      <button class="small ghost" data-pl="focus" data-tid="${t.id}" title="Focus on this for 25 minutes">▶</button>
      <button class="small ghost" data-pl="done" data-tid="${t.id}" title="Done">✓</button>
      <button class="small ghost" data-pl="unplan" data-tid="${t.id}" title="Take off the plan">×</button></div>`;
  }

  function renderPlan(S) {
    const day = P.day || today();
    const open = S.tasks.filter((t) => !t.done_at);
    const planned = open.filter((t) => t.planned_day === day).sort((a, b) => a.plan_order - b.plan_order);
    const doneHere = S.tasks.filter((t) => t.done_at && t.planned_day === day);
    const total = planned.reduce((s, t) => s + (t.estimate_min || 0), 0);
    const free = freeMinutes(day, S.settings || {});
    const over = total > free;
    const dayEnd = new Date(day + "T23:59:59").getTime() / 1000;
    const pool = open.filter((t) => t.planned_day !== day && !t.repeat)
      .sort((a, b) => (a.due_at || 9e12) - (b.due_at || 9e12));
    const due = pool.filter((t) => t.due_at && t.due_at <= dayEnd);
    const rest = pool.filter((t) => !(t.due_at && t.due_at <= dayEnd));
    const addRow = (t) => `<div class="pl-add" draggable="true" data-tid="${t.id}"><span>${esc(t.title)}${t.due_at ? ` <span class="muted tiny">${esc(whenLabel(t.due_at))}</span>` : ""}${t.planned_day ? ` <span class="muted tiny">· planned ${esc(dayName(t.planned_day))}</span>` : ""}</span>
      <button class="small" data-pl="plan" data-tid="${t.id}">+ Plan</button></div>`;
    return `
      <div class="day-nav"><button data-pl="day" data-d="-1" title="Previous day">‹</button><span class="d">${esc(dayName(day))}</span><button data-pl="day" data-d="1" title="Next day">›</button></div>
      <div class="pl-sum ${over ? "over" : ""}">Planned <b>${mins(total)}</b> · free <b>${mins(free)}</b>${day === today() ? " left today" : ""}${over ? ` · <span>${mins(total - free)} too much</span>` : ""}
        <span class="muted tiny">(work day ${esc((S.settings || {}).work_start || "09:00")}–${esc((S.settings || {}).work_end || "18:00")})</span></div>
      <div class="pl-list" data-drop="plan">${planned.map((t, i) => planRow(t, i, planned.length)).join("") || `<div class="empty pl-empty"><b>Nothing planned for ${esc(dayName(day).toLowerCase())}.</b>Add tasks from below, or drag them here.</div>`}</div>
      ${doneHere.length ? `<div class="muted tiny" style="margin:6px 0">Done: ${doneHere.map((t) => esc(t.title)).join(", ")}</div>` : ""}
      ${due.length ? `<div class="group"><h4>Due by then</h4>${due.map(addRow).join("")}</div>` : ""}
      ${rest.length ? `<div class="group"><h4>Other open tasks</h4>${rest.slice(0, 40).map(addRow).join("")}</div>` : ""}`;
  }

  function renderWeek(S) {
    const start = today();  // today and the next six days: what's coming is what you plan for
    const open = S.tasks.filter((t) => !t.done_at);
    const days = Array.from({ length: 7 }, (_, i) => addDays(start, i));
    const dayOf = (t) => t.planned_day || (t.due_at ? iso(new Date(t.due_at * 1000)) : null);
    const later = open.filter((t) => { const d = dayOf(t); return d && d > days[6]; });
    const behind = open.filter((t) => { const d = dayOf(t); return d && d < days[0]; });
    const html = days.map((d) => {
      const items = open.filter((t) => dayOf(t) === d).sort((a, b) => (a.planned_day === d ? a.plan_order : 999) - (b.planned_day === d ? b.plan_order : 999));
      const est = items.reduce((s, t) => s + (t.planned_day === d ? t.estimate_min || 0 : 0), 0);
      return `<div class="wk-day ${d === today() ? "now" : ""}"><div class="wk-h"><b>${esc(dayName(d))}</b><span class="muted tiny">${items.length ? `${items.length} task${items.length === 1 ? "" : "s"}${est ? " · " + mins(est) + " planned" : ""}` : ""}</span>
        <button class="small ghost" data-pl="goday" data-day="${d}">Plan</button></div>
        ${items.map((t) => `<div class="wk-t"><span>${esc(t.title)}${t.planned_day === d ? "" : ` <span class="muted tiny">due ${esc(whenLabel(t.due_at))}</span>`}</span>
          <select data-pl="move" data-tid="${t.id}" class="pl-est" title="Plan for another day"><option value="">Move…</option>${days.map((x) => `<option value="${x}">${esc(dayName(x))}</option>`).join("")}<option value="none">Not planned</option></select></div>`).join("")}</div>`;
    }).join("");
    const head = behind.length ? `<div class="wk-day"><div class="wk-h"><b class="late">Overdue</b><span class="muted tiny">${behind.length} task${behind.length === 1 ? "" : "s"}</span></div>
      ${behind.map((t) => `<div class="wk-t"><span>${esc(t.title)} <span class="muted tiny">${t.planned_day ? "planned " + esc(dayName(t.planned_day)) : "due " + esc(whenLabel(t.due_at))}</span></span>
      <select data-pl="move" data-tid="${t.id}" class="pl-est" title="Plan for a day"><option value="">Move…</option>${days.map((x) => `<option value="${x}">${esc(dayName(x))}</option>`).join("")}</select></div>`).join("")}</div>` : "";
    return head + html + (later.length ? `<div class="muted tiny" style="margin-top:8px">Later: ${later.length} task${later.length === 1 ? "" : "s"}</div>` : "");
  }

  function boardCard(t, col) {
    return `<div class="bd-card" draggable="true" data-tid="${t.id}"><div>${esc(t.title)}</div>
      <div class="bd-move">${col !== "todo" ? `<button data-pl="col" data-c="${col === "done" ? "doing" : "todo"}" data-tid="${t.id}" title="Back">←</button>` : "<span></span>"}
      ${col !== "done" ? `<button data-pl="col" data-c="${col === "todo" ? "doing" : "done"}" data-tid="${t.id}" title="Forward">→</button>` : ""}</div></div>`;
  }

  function renderBoard(S) {
    const clients = (P.clients || []).filter((c) => c.stage === "won");
    const pick = P.boardClient;
    const mine = (t) => pick === "all" || (pick === "none" ? !t.client_id : String(t.client_id) === pick);
    const tasks = S.tasks.filter(mine);
    const cols = {
      todo: tasks.filter((t) => !t.done_at && !t.doing),
      doing: tasks.filter((t) => !t.done_at && t.doing),
      done: tasks.filter((t) => t.done_at),
    };
    return `<div class="row gap" style="margin-bottom:8px"><select data-pl="bclient" class="inline-in" style="flex:1">
        <option value="all" ${pick === "all" ? "selected" : ""}>Everything</option>
        ${clients.map((c) => `<option value="${c.id}" ${pick === String(c.id) ? "selected" : ""}>${esc(c.company || c.name)}${c.is_job ? " (job)" : ""}</option>`).join("")}
        <option value="none" ${pick === "none" ? "selected" : ""}>No client</option></select></div>
      ${pick !== "all" ? `<div class="row gap" style="margin-bottom:8px"><input id="bd-new" class="inline-in" style="flex:1" placeholder="New task for this board"><button class="small" data-pl="badd">Add</button></div>` : ""}
      <div class="board">${[["todo", "To do"], ["doing", "Doing"], ["done", "Done"]].map(([k, l]) => `
        <div class="bd-col" data-drop="${k}"><div class="bd-h">${l} · ${cols[k].length}</div>${cols[k].map((t) => boardCard(t, k)).join("")}</div>`).join("")}</div>
      <p class="muted tiny">Drag a card, or use the arrows. Done shows what you finished in the last day.</p>`;
  }

  async function render(el, S) {
    if (P.view === "board" && !P.clients) {
      try { P.clients = (await api("GET", "/api/clients")).clients; } catch { P.clients = []; }
    }
    const body = P.view === "plan" ? renderPlan(S) : P.view === "week" ? renderWeek(S) : renderBoard(S);
    M.setHTML(el, seg() + body);
  }

  // -------------------------------------------------------------- actions
  async function savePlan(day, ids) {
    await api("POST", "/api/tasks/plan", { day, ids });
    return M.refresh(true);
  }
  const plannedIds = (S, day) => S.tasks.filter((t) => !t.done_at && t.planned_day === day).sort((a, b) => a.plan_order - b.plan_order).map((t) => t.id);

  async function onClick(e) {
    const b = e.target.closest("[data-pl]"); if (!b || b.tagName === "SELECT") return;
    const S = M.state(), a = b.dataset.pl, tid = Number(b.dataset.tid), day = P.day || today();
    try {
      if (a === "view") { P.view = b.dataset.v; return M.refresh(); }
      if (a === "day") { P.day = addDays(day, Number(b.dataset.d)); return M.refresh(); }
      if (a === "goday") { P.view = "plan"; P.day = b.dataset.day; return M.refresh(); }
      if (a === "plan") { const ids = plannedIds(S, day); ids.push(tid); toastMsg(`Planned for ${dayName(day).toLowerCase()}`); return savePlan(day, ids); }
      if (a === "unplan") return savePlan(day, plannedIds(S, day).filter((x) => x !== tid));
      if (a === "up" || a === "down") {
        const ids = plannedIds(S, day), i = ids.indexOf(tid), j = a === "up" ? i - 1 : i + 1;
        if (i < 0 || j < 0 || j >= ids.length) return;
        [ids[i], ids[j]] = [ids[j], ids[i]];
        return savePlan(day, ids);
      }
      if (a === "focus") return M.startFocus(tid, 25);
      if (a === "done") { await api("POST", `/api/tasks/${tid}/done`, { done: true }); toastMsg("Done"); return M.refresh(true); }
      if (a === "col") { await api("POST", `/api/tasks/${tid}/board`, { column: b.dataset.c }); return M.refresh(true); }
      if (a === "badd") {
        const inp = document.getElementById("bd-new"), title = inp.value.trim(); if (!title) return;
        const r = await api("POST", "/api/capture", { text: title, force: "task" });
        await api("PATCH", `/api/tasks/${r.item.id}`, { client_id: P.boardClient === "none" ? "" : P.boardClient });
        inp.value = ""; return M.refresh(true);
      }
    } catch (err) { toastMsg(err.message); }
  }

  async function onChange(e) {
    const s = e.target.closest("select[data-pl]"); if (!s) return;
    const S = M.state(), tid = Number(s.dataset.tid);
    try {
      if (s.dataset.pl === "est") { await api("PATCH", `/api/tasks/${tid}`, { estimate_min: Number(s.value) }); return M.refresh(true); }
      if (s.dataset.pl === "bclient") { P.boardClient = s.value; return M.refresh(); }
      if (s.dataset.pl === "move" && s.value) {
        const t = S.tasks.find((x) => x.id === tid);
        if (t && t.planned_day) await api("POST", "/api/tasks/plan", { day: t.planned_day, ids: plannedIds(S, t.planned_day).filter((x) => x !== tid) });
        if (s.value !== "none") await api("POST", "/api/tasks/plan", { day: s.value, ids: [...plannedIds(S, s.value), tid] });
        return M.refresh(true);
      }
    } catch (err) { toastMsg(err.message); }
  }

  // drag and drop: reorder the plan, add to it, or move cards between board columns
  let dragId = null;
  function onDragStart(e) {
    const r = e.target.closest("[data-tid][draggable]"); if (!r) return;
    dragId = Number(r.dataset.tid); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(dragId));
    r.classList.add("dragging");
  }
  function onDragOver(e) { if (dragId != null && e.target.closest("[data-drop]")) { e.preventDefault(); e.target.closest("[data-drop]").classList.add("drop-on"); } }
  function onDragLeave(e) { const z = e.target.closest("[data-drop]"); if (z) z.classList.remove("drop-on"); }
  async function onDrop(e) {
    const zone = e.target.closest("[data-drop]"); if (!zone || dragId == null) return;
    e.preventDefault(); zone.classList.remove("drop-on");
    const S = M.state(), day = P.day || today(), id = dragId; dragId = null;
    try {
      if (zone.dataset.drop === "plan") {
        const ids = plannedIds(S, day).filter((x) => x !== id);
        const over = e.target.closest(".pl-row");
        const at = over ? ids.indexOf(Number(over.dataset.tid)) : -1;
        if (at >= 0) ids.splice(at, 0, id); else ids.push(id);
        return savePlan(day, ids);
      }
      await api("POST", `/api/tasks/${id}/board`, { column: zone.dataset.drop });
      return M.refresh(true);
    } catch (err) { toastMsg(err.message); }
  }
  function onDragEnd(e) { const r = e.target.closest("[data-tid]"); if (r) r.classList.remove("dragging"); dragId = null; }

  const el = document.getElementById("v-tasks");
  el.addEventListener("click", onClick);
  el.addEventListener("change", onChange);
  el.addEventListener("dragstart", onDragStart);
  el.addEventListener("dragover", onDragOver);
  el.addEventListener("dragleave", onDragLeave);
  el.addEventListener("drop", onDrop);
  el.addEventListener("dragend", onDragEnd);

  M.planner = { state: P, seg, render };
})();
