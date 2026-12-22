/* Tasks › Plan and Board (docs/DESIGN.md). The plain list stays in app.js.
   Plan: a 7-day strip with load bars (this replaces the old Week view) → an AI suggestion when the day is
   over → the day's plan laid out as time ranges → "Work day ends" → rows that won't fit → Not planned yet.
   Every drag has a button or key that does the same (⋯ menu, +, Alt+↑ / Alt+↓). */
(() => {
  "use strict";
  const M = window.M, C = window.C, ic = window.ic;
  const { api, esc, toastMsg } = M;
  const P = { view: "list", day: null, boardClient: "all", clients: null, doneOpen: false, wide: false };
  const TAURI = window.__TAURI__ && window.__TAURI__.core;
  const iso = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const today = () => iso(new Date());
  const addDays = (dayIso, n) => { const d = new Date(dayIso + "T12:00:00"); d.setDate(d.getDate() + n); return iso(d); };
  const dateOf = (dayIso) => new Date(dayIso + "T12:00:00");
  const dayName = (dayIso) => {
    if (dayIso === today()) return "Today";
    if (dayIso === addDays(today(), 1)) return "Tomorrow";
    return dateOf(dayIso).toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" });
  };
  const mins = (m) => { m = Math.round(m); const h = Math.floor(m / 60), r = m % 60; return h ? (r ? `${h}h ${r}m` : `${h}h`) : `${r}m`; };
  const hm = (s) => { const [h, m] = String(s || "0:0").split(":").map(Number); return h * 60 + (m || 0); };
  const t12 = (ts) => { const d = new Date(ts * 1000); return `${d.getHours() % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")}`; };
  const ampm = (ts) => (new Date(ts * 1000).getHours() >= 12 ? "PM" : "AM");
  const range = (a, b) => `${t12(a)} – ${t12(b)} ${ampm(b)}`;
  const isoOf = (ts) => iso(new Date(ts * 1000));
  const clientOf = (S, t) => (t.client_id && S.client_names && S.client_names[t.client_id]) || "";
  const tab = () => document.body.dataset.tab;

  // ------------------------------------------------------------ the day
  /** Minutes still free in the work day of `dayIso` (all of it for a future day). */
  function freeMinutes(dayIso, st) {
    const start = hm(st.work_start || "09:00"), end = hm(st.work_end || "18:00");
    if (dayIso > today()) return Math.max(0, end - start);
    if (dayIso < today()) return 0;
    const now = new Date(), cur = now.getHours() * 60 + now.getMinutes();
    return Math.max(0, end - Math.max(start, cur));
  }

  /** What belongs to a day: planned for it, due on it, and (today) anything overdue or in progress that isn't planned elsewhere. */
  function dayItems(S, d) {
    const now = Date.now() / 1000, t0 = today();
    const free = (t) => !t.planned_day || t.planned_day < t0;
    const auto = S.tasks.filter((t) => !t.done_at && t.planned_day !== d && free(t) && (
      (t.due_at && isoOf(t.due_at) === d) ||
      (d === t0 && t.due_at && t.due_at < now && !t.repeat) ||
      (d === t0 && t.doing)))
      .sort((a, b) => (a.due_at || 9e12) - (b.due_at || 9e12));
    const planned = S.tasks.filter((t) => !t.done_at && t.planned_day === d).sort((a, b) => a.plan_order - b.plan_order);
    return [...auto, ...planned];
  }
  const dayIds = (S, d) => dayItems(S, d).map((t) => t.id);

  /** Lay the day out from now (today) or the start of the work day: fixed-time tasks sit at their time. */
  function schedule(items, d, st) {
    const base = new Date(d + "T00:00:00").getTime() / 1000, now = Date.now() / 1000;
    const end = base + hm(st.work_end || "18:00") * 60;
    let cur = base + hm(st.work_start || "09:00") * 60;
    if (d === today()) cur = Math.max(cur, now);
    return items.map((t) => {
      const len = (t.estimate_min || 0) * 60;
      const late = t.due_at && t.due_at < now && !t.repeat;
      const fixed = !late && t.due_at && isoOf(t.due_at) === d;
      let a, b;
      if (fixed) { a = t.due_at; b = a + len; cur = Math.max(cur, b); } else { a = cur; b = a + len; cur = b; }
      return { t, a, b, late, fixed, fits: fixed || b <= end };
    });
  }

  // ------------------------------------------------------------- views
  function subTabs() {
    const monday = new Date(); monday.setDate(monday.getDate() - ((monday.getDay() + 6) % 7));
    const right = P.view === "plan" ? `Week of ${monday.getDate()} ${monday.toLocaleDateString(undefined, { month: "short" })}` : "";
    return C.subTabs([["list", "List"], ["plan", "Plan"], ["board", "Board"]], P.view, "data-pl-view", esc(right));
  }

  function dayStrip(S) {
    const st = S.settings || {};
    return `<div class="pl-strip" role="group" aria-label="Pick a day to plan">${Array.from({ length: 7 }, (_, i) => {
      const d = addDays(today(), i), dt = dateOf(d);
      const planned = dayItems(S, d).reduce((s, t) => s + (t.estimate_min || 0), 0);
      const cap = freeMinutes(d, st);
      const ratio = planned ? Math.min(1, cap ? planned / cap : 1) : 0, over = planned > cap;
      const wd = dt.toLocaleDateString(undefined, { weekday: "short" });
      return `<button type="button" class="pl-day ${d === P.day ? "on" : ""} ${over ? "over" : ""}" data-pl="day" data-day="${d}" data-drop="day" aria-pressed="${d === P.day}"
          aria-label="${esc(dayName(d))}, ${planned ? mins(planned) + " planned" : "nothing planned"}${over ? ", over" : ""}">
        <span class="pl-wd">${esc(wd)}</span><span class="pl-dn">${dt.getDate()}</span>
        <span class="pl-load"><span style="width:${(ratio * 100).toFixed(0)}%"></span></span></button>`;
    }).join("")}</div>`;
  }

  /** Today is over: suggest moving the biggest movable task to tomorrow's first free slot. Computed here, no AI call. */
  function suggestion(S, rows, over) {
    if (P.day !== today() || over <= 0) return "";
    const keep = JSON.parse(localStorage.getItem("margin-keep-today") || "{}");
    const cand = rows.filter((r) => !r.fixed && !r.late && r.t.estimate_min && keep[r.t.id] !== today())
      .sort((a, b) => b.t.estimate_min - a.t.estimate_min)[0];
    if (!cand) return "";
    const st = S.settings || {}, tm = addDays(today(), 1), len = cand.t.estimate_min * 60;
    const base = new Date(tm + "T00:00:00").getTime() / 1000;
    const fixed = S.tasks.filter((t) => !t.done_at && t.due_at && isoOf(t.due_at) === tm).sort((a, b) => a.due_at - b.due_at);
    let a = base + hm(st.work_start || "09:00") * 60;
    for (const f of fixed) { if (a + len <= f.due_at) break; a = Math.max(a, f.due_at + (f.estimate_min || 30) * 60); }
    const next = fixed.find((f) => f.due_at >= a + len);
    const nextTxt = next ? ` ${/\bcall\b/i.test(next.title) ? "Your call" : `“${esc(next.title)}”`} is at ${t12(next.due_at)} ${ampm(next.due_at)}.` : "";
    return C.aiSuggestion({
      textHTML: `Today is ${mins(over)} over. Move “${esc(cand.t.title)}” to tomorrow ${range(a, a + len)}?${nextTxt}`,
      actionsHTML: C.button("Move it", { kind: "primary", size: 32, attrs: `data-pl="move-it" data-tid="${cand.t.id}"` })
        + C.button("Keep today", { size: 32, attrs: `data-pl="keep" data-tid="${cand.t.id}"` }),
    });
  }

  function planMeta(S, r) {
    const c = clientOf(S, r.t), sep = `<span class="sep">·</span>`;
    const when = r.b > r.a ? range(r.a, r.b) : `from ${t12(r.a)} ${ampm(r.a)}`;
    if (r.late) return `<span class="late">Overdue</span>${sep}<span class="late">${when}</span>`;
    if (!r.fits) return `<span>Won't fit</span>${c ? sep + `<span>${esc(c)}</span>` : ""}`;
    return `${r.fixed ? `<span>Fixed</span>${sep}` : ""}<span>${when}</span>${c ? sep + `<span>${esc(c)}</span>` : ""}`;
  }

  function planRowHTML(S, r, first) {
    const t = r.t;
    const dur = `<button type="button" class="c-dur ${t.estimate_min ? "" : "empty"}" data-pl="est" data-tid="${t.id}" aria-label="How long: ${t.estimate_min ? mins(t.estimate_min) : "not set"}" aria-haspopup="menu" aria-expanded="false">${t.estimate_min ? mins(t.estimate_min) : "+ time"}</button>`;
    const action = first
      ? `<button type="button" class="c-btn c-btn-primary c-h32 c-sq" data-pl="focus" data-tid="${t.id}" aria-label="Start: ${esc(t.title)}" title="Start a focus timer">${ic("play")}</button>`
      : `<button type="button" class="c-icon-btn c-row-more" data-pl="menu" data-tid="${t.id}" aria-label="More for ${esc(t.title)}" aria-haspopup="menu" aria-expanded="false">${ic("more")}</button>`;
    return C.planRow({ id: t.id, title: t.title, metaHTML: planMeta(S, r), durHTML: dur, actionHTML: action, state: r.fits ? "" : "wont" });
  }

  function renderPlan(S) {
    const d = P.day, st = S.settings || {};
    const items = dayItems(S, d), rows = schedule(items, d, st);
    const planned = items.reduce((s, t) => s + (t.estimate_min || 0), 0), free = freeMinutes(d, st);
    const fits = rows.filter((r) => r.fits), wont = rows.filter((r) => !r.fits);
    const end = st.work_end || "18:00";
    const right = d === today() ? (free > 0 ? `${mins(free)} left · ends ${esc(end)}` : `Work day ended ${esc(end)}`) : `${mins(free)} · ${esc(st.work_start || "09:00")}–${esc(end)}`;
    let html = dayStrip(S) + suggestion(S, rows, planned - free);
    const title = d === today() ? "Today's plan" : d === addDays(today(), 1) ? "Tomorrow's plan" : `Plan for ${dayName(d)}`;
    html += C.sectionHeader(title, { rightHTML: right });
    html += `<div class="pl-list" data-drop="plan">`;
    html += fits.map((r, i) => planRowHTML(S, r, i === 0 && d === today())).join("")
      || (wont.length ? "" : `<div class="c-empty"><b>Nothing planned for ${esc(dayName(d).toLowerCase())}.</b><span>Press + on a task below, or drag it here or onto a day.</span></div>`);
    if (wont.length) {
      html += `<div class="pl-end" role="separator"><span>Work day ends ${esc(end)}</span></div>`;
      html += wont.map((r) => planRowHTML(S, r, false)).join("");
    }
    html += `</div>`;

    const inDay = new Set(items.map((t) => t.id));
    const pool = S.tasks.filter((t) => !t.done_at && !t.repeat && !inDay.has(t.id) && (!t.planned_day || t.planned_day < today()))
      .sort((a, b) => (a.due_at || 9e12) - (b.due_at || 9e12) || b.created_at - a.created_at);
    if (pool.length) {
      html += C.sectionHeader("Not planned yet", { count: pool.length }) + `<p class="pl-hint">Drag onto a day above, or press +.</p>`;
      html += `<div class="c-list">${pool.slice(0, 40).map((t) => {
        const when = t.due_at ? `${new Date(t.due_at * 1000).toLocaleDateString(undefined, { weekday: "short" })} ${t12(t.due_at)} ${ampm(t.due_at)}` : "Anytime";
        return `<div class="pl-pool" draggable="true" data-tid="${t.id}"><span class="title">${esc(t.title)}</span><span class="pl-when">${esc(when)}</span>
          <button type="button" class="c-btn c-btn-secondary c-h32 c-sq" data-pl="plan" data-tid="${t.id}" aria-label="Plan for ${esc(dayName(d).toLowerCase())}: ${esc(t.title)}" title="Plan for ${esc(dayName(d).toLowerCase())}">${ic("plus")}</button></div>`;
      }).join("")}</div>`;
    }
    const done = S.tasks.filter((t) => t.done_at && (t.planned_day === d || (d === today() && isoOf(t.done_at) === d)));
    if (done.length) {
      html += C.collapsedRow(`${done.length} done ${d === today() ? "today" : dayName(d)}`, { tone: "ok", icon: "check", expanded: P.doneOpen, attrs: `data-pl="done-row"` });
      if (P.doneOpen) html += `<div class="c-list c-done-list">${done.map((t) => C.taskRow({ id: t.id, title: t.title, done: true, menu: false })).join("")}</div>`;
    }
    return html;
  }

  function renderBoard(S) {
    const clients = (P.clients || []).filter((c) => c.stage === "won");
    const pick = P.boardClient;
    const label = pick === "all" ? "Everything" : pick === "none" ? "No client" : ((clients.find((c) => String(c.id) === pick) || {}).company || "Client");
    const mine = (t) => pick === "all" || (pick === "none" ? !t.client_id : String(t.client_id) === pick);
    const tasks = S.tasks.filter(mine);
    const cols = { todo: tasks.filter((t) => !t.done_at && !t.doing), doing: tasks.filter((t) => !t.done_at && t.doing), done: tasks.filter((t) => t.done_at) };
    const card = (t, col) => `<div class="bd-card" draggable="true" data-tid="${t.id}"><div class="title">${esc(t.title)}</div>
      <div class="bd-move">${col !== "todo" ? `<button type="button" class="c-icon-btn" data-pl="col" data-c="${col === "done" ? "doing" : "todo"}" data-tid="${t.id}" aria-label="Move back: ${esc(t.title)}">${ic("left")}</button>` : "<span></span>"}
      ${col !== "done" ? `<button type="button" class="c-icon-btn" data-pl="col" data-c="${col === "todo" ? "doing" : "done"}" data-tid="${t.id}" aria-label="Move forward: ${esc(t.title)}">${ic("right")}</button>` : ""}</div></div>`;
    return `<div class="bd-bar">${C.button(label, { size: 32, icon: "down", attrs: `data-pl="bclient" aria-haspopup="menu" aria-expanded="false"` })}
        ${pick !== "all" ? `<input id="bd-new" class="bd-new" placeholder="New task for this board" aria-label="New task for this board">${C.button("Add", { size: 32, attrs: `data-pl="badd"` })}` : ""}</div>
      <div class="board">${[["todo", "To do"], ["doing", "Doing"], ["done", "Done"]].map(([k, l]) => `
        <div class="bd-col" data-drop="${k}"><div class="bd-h">${l}<span class="c-sec-n"> · ${cols[k].length}</span></div>${cols[k].map((t) => card(t, k)).join("")}</div>`).join("")}</div>
      <p class="pl-hint">Drag a card, or use the arrows. Done shows what you finished in the last day.</p>`;
  }

  /** The pad is drawn wide only while Board is on screen. */
  function syncWide() {
    const want = P.view === "board" && tab() === "tasks";
    if (want === P.wide) return;
    P.wide = want;
    if (TAURI) TAURI.invoke("set_wide", { wide: want }).catch(() => {});
  }

  async function render(el, S) {
    if (!P.day || P.day < today()) P.day = today();
    if (P.view === "board" && !P.clients) {
      try { P.clients = (await api("GET", "/api/clients")).clients; } catch { P.clients = []; }
    }
    M.setHTML(el, subTabs() + (P.view === "plan" ? renderPlan(S) : renderBoard(S)));
    syncWide();
  }

  // ------------------------------------------------------------ actions
  async function savePlan(day, ids) {
    await api("POST", "/api/tasks/plan", { day, ids });
    return M.refresh(true);
  }
  async function planOn(S, day, id) {
    const t = S.tasks.find((x) => x.id === id);
    if (t && t.planned_day && t.planned_day !== day) await api("POST", "/api/tasks/plan", { day: t.planned_day, ids: dayIds(S, t.planned_day).filter((x) => x !== id) });
    return savePlan(day, [...dayIds(S, day).filter((x) => x !== id), id]);
  }
  async function move(S, id, dir) {
    const ids = dayIds(S, P.day), i = ids.indexOf(id), j = i + dir;
    if (i < 0 || j < 0 || j >= ids.length) return;
    [ids[i], ids[j]] = [ids[j], ids[i]];
    await savePlan(P.day, ids);
    const btn = document.querySelector(`.c-plan[data-tid="${id}"] [data-pl="menu"], .c-plan[data-tid="${id}"] [data-pl="focus"]`);
    if (btn) btn.focus();
  }
  function pickEstimate(anchor, t) {
    const opts = [15, 30, 45, 60, 90, 120, 180, 240];
    C.menu(anchor, [...opts.map((m) => ({ id: String(m), label: mins(m), on: t.estimate_min === m })), ...(t.estimate_min ? [{ id: "0", label: "No estimate" }] : [])],
      async (v) => { await api("PATCH", `/api/tasks/${t.id}`, { estimate_min: Number(v) }); M.refresh(true); });
  }
  function pickDay(anchor, S, t) {
    C.menu(anchor, Array.from({ length: 7 }, (_, i) => addDays(today(), i)).filter((d) => d !== P.day)
      .map((d) => ({ id: d, label: dayName(d) })), (d) => { toastMsg(`Planned for ${dayName(d).toLowerCase()}`); planOn(S, d, t.id); });
  }
  function rowMenu(anchor, S, t) {
    const ids = dayIds(S, P.day), i = ids.indexOf(t.id);
    const inPlan = t.planned_day === P.day;
    C.menu(anchor, [
      { id: "focus", label: `Start · ${t.estimate_min || 25} min`, icon: "play" },
      ...(i > 0 ? [{ id: "up", label: "Move up", icon: "up", keys: ["Alt", "↑"] }] : []),
      ...(i < ids.length - 1 ? [{ id: "down", label: "Move down", icon: "down", keys: ["Alt", "↓"] }] : []),
      { id: "tomorrow", label: P.day === today() ? "Plan for tomorrow" : "Plan for the next day", icon: "calendar" },
      { id: "day", label: "Plan another day…", icon: "calendar" },
      { id: "done", label: "Mark done", icon: "check" },
      ...(inPlan ? [{ id: "unplan", label: "Take off the plan", icon: "x" }] : []),
    ], async (a) => {
      try {
        if (a === "focus") return M.startFocus(t.id, t.estimate_min || 25);
        if (a === "up" || a === "down") return move(S, t.id, a === "up" ? -1 : 1);
        if (a === "tomorrow") { const d = addDays(P.day, 1); toastMsg(`Planned for ${dayName(d).toLowerCase()}`); return planOn(S, d, t.id); }
        if (a === "day") return pickDay(anchor, S, t);
        if (a === "done") {
          await api("POST", `/api/tasks/${t.id}/done`, { done: true });
          M.showUndo("Marked done", () => api("POST", `/api/tasks/${t.id}/done`, { done: false }));
          return M.refresh(true);
        }
        if (a === "unplan") return savePlan(P.day, ids.filter((x) => x !== t.id));
      } catch (err) { toastMsg(err.message); }
    });
  }

  async function onClick(e) {
    const v = e.target.closest("[data-pl-view]");
    if (v) { P.view = v.dataset.plView; return M.refresh(); }
    const b = e.target.closest("[data-pl]"); if (!b) return;
    const S = M.state(), a = b.dataset.pl, tid = Number(b.dataset.tid);
    const t = S.tasks.find((x) => x.id === tid);
    try {
      if (a === "day") { P.day = b.dataset.day; return M.refresh(); }
      if (a === "plan") { toastMsg(`Planned for ${dayName(P.day).toLowerCase()}`); return planOn(S, P.day, tid); }
      if (a === "est" && t) return pickEstimate(b, t);
      if (a === "menu" && t) return rowMenu(b, S, t);
      if (a === "focus") return M.startFocus(tid, (t && t.estimate_min) || 25);
      if (a === "move-it") {  // first thing tomorrow
        const tm = addDays(today(), 1);
        if (t && t.planned_day === today()) await api("POST", "/api/tasks/plan", { day: today(), ids: dayIds(S, today()).filter((x) => x !== tid) });
        toastMsg("Moved to tomorrow");
        return savePlan(tm, [tid, ...dayIds(S, tm).filter((x) => x !== tid)]);
      }
      if (a === "keep") {
        const keep = JSON.parse(localStorage.getItem("margin-keep-today") || "{}"); keep[tid] = today();
        localStorage.setItem("margin-keep-today", JSON.stringify(keep)); return M.refresh();
      }
      if (a === "done-row") { P.doneOpen = !P.doneOpen; return M.refresh(); }
      if (a === "col") { await api("POST", `/api/tasks/${tid}/board`, { column: b.dataset.c }); return M.refresh(true); }
      if (a === "bclient") {
        const clients = (P.clients || []).filter((c) => c.stage === "won");
        return C.menu(b, [{ id: "all", label: "Everything", on: P.boardClient === "all" },
          ...clients.map((c) => ({ id: String(c.id), label: (c.company || c.name) + (c.is_job ? " (job)" : ""), on: P.boardClient === String(c.id) })),
          { id: "none", label: "No client", on: P.boardClient === "none" }], (id) => { P.boardClient = id; M.refresh(); });
      }
      if (a === "badd") {
        const inp = document.getElementById("bd-new"), title = inp.value.trim(); if (!title) return;
        const r = await api("POST", "/api/capture", { text: title, force: "task" });
        await api("PATCH", `/api/tasks/${r.item.id}`, { client_id: P.boardClient === "none" ? "" : P.boardClient });
        inp.value = ""; return M.refresh(true);
      }
    } catch (err) { toastMsg(err.message); }
  }

  // Alt+↑ / Alt+↓ on a plan row moves it (the keyboard way to drag).
  function onKey(e) {
    if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    const row = e.target.closest(".c-plan"); if (!row) return;
    e.preventDefault();
    move(M.state(), Number(row.dataset.tid), e.key === "ArrowUp" ? -1 : 1);
  }

  // Drag and drop: reorder the plan, drop on a day to plan it there, move board cards.
  let dragId = null;
  function onDragStart(e) {
    const r = e.target.closest("[data-tid][draggable]"); if (!r) return;
    dragId = Number(r.dataset.tid); e.dataTransfer.effectAllowed = "move"; e.dataTransfer.setData("text/plain", String(dragId));
    r.classList.add("dragging");
  }
  function clearMarks() { document.querySelectorAll(".drop-on, .drop-before").forEach((x) => x.classList.remove("drop-on", "drop-before")); }
  function onDragOver(e) {
    const z = dragId != null && e.target.closest("[data-drop]"); if (!z) return;
    e.preventDefault(); clearMarks(); z.classList.add("drop-on");
    const over = e.target.closest(".c-plan"); if (over && z.dataset.drop === "plan") over.classList.add("drop-before");
  }
  async function onDrop(e) {
    const zone = e.target.closest("[data-drop]"); if (!zone || dragId == null) return;
    e.preventDefault(); clearMarks();
    const S = M.state(), id = dragId; dragId = null;
    try {
      if (zone.dataset.drop === "day") { toastMsg(`Planned for ${dayName(zone.dataset.day).toLowerCase()}`); return planOn(S, zone.dataset.day, id); }
      if (zone.dataset.drop === "plan") {
        const ids = dayIds(S, P.day).filter((x) => x !== id);
        const over = e.target.closest(".c-plan");
        const at = over ? ids.indexOf(Number(over.dataset.tid)) : -1;
        if (at >= 0) ids.splice(at, 0, id); else ids.push(id);
        return savePlan(P.day, ids);
      }
      await api("POST", `/api/tasks/${id}/board`, { column: zone.dataset.drop });
      return M.refresh(true);
    } catch (err) { toastMsg(err.message); }
  }
  function onDragEnd(e) { const r = e.target.closest("[data-tid]"); if (r) r.classList.remove("dragging"); clearMarks(); dragId = null; }

  const el = document.getElementById("v-tasks");
  el.addEventListener("click", onClick);
  el.addEventListener("keydown", onKey);
  el.addEventListener("dragstart", onDragStart);
  el.addEventListener("dragover", onDragOver);
  el.addEventListener("dragleave", (e) => { if (!el.contains(e.relatedTarget)) clearMarks(); });
  el.addEventListener("drop", onDrop);
  el.addEventListener("dragend", onDragEnd);

  M.planner = { state: P, subTabs, render, syncWide };
})();
