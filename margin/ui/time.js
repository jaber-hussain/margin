/* Time (docs/DESIGN.md). Show, then list: day switcher and recording pill → three tiles → "Your day" bar →
   hours by client, with one card for the time that has no client → standup → meetings → the raw log, folded away. */
(() => {
  "use strict";
  const M = window.M, C = window.C, ic = window.ic;
  const { api, esc, isoDay, dur, clock, toastMsg, showUndo, setHTML } = M;
  const $ = (id) => document.getElementById(id);
  const T = { offset: 0, day: null, ai: null, aiBusy: false, busy: false, sortOpen: false, learn: true, logOpen: false, editing: null, clients: null };
  const CATS = [["client", "Client work"], ["coding", "Coding"], ["calls", "Calls"], ["job", "Job hunting"], ["admin", "Admin and other"]];
  const CAT_NAME = Object.fromEntries([...CATS, ["away", "Away"]]);
  const at = (ts) => clock(new Date(ts * 1000));
  const at24 = (hhmm) => { const [h, m] = hhmm.split(":").map(Number); return clock(new Date(2000, 0, 1, h, m)); };  // the AI answers in 24 h
  const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;

  // ------------------------------------------------------------ load
  async function load() {
    if (T.busy) return;
    T.busy = true;
    const day = isoDay(T.offset);
    try {
      const [d, ai] = await Promise.all([api("GET", "/api/activity?day=" + day), api("GET", "/api/activity/explain?day=" + day).catch(() => null)]);
      if (day !== isoDay(T.offset)) return;  // you moved to another day meanwhile
      T.day = d;
      if (!T.aiBusy) T.ai = ai;
      render();
    } catch (e) {
      setHTML($("v-day"), `<div class="c-empty"><b>Can't show your time right now.</b>${esc(e.message)}</div>`);
    } finally {
      T.busy = false;
      if (day !== isoDay(T.offset)) load();
    }
  }

  // ------------------------------------------------------------ pieces
  function headHTML() {
    const a = (M.state() || {}).activity || {};
    const label = T.offset === 0 ? "Today" : T.offset === -1 ? "Yesterday"
      : new Date(isoDay(T.offset) + "T12:00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" });
    const link = (act, text, menu = "") => `<button type="button" class="tm-pill-a" data-tm="${act}" ${menu}>${text}</button>`;
    const pill = T.offset !== 0 ? C.button("Today", { kind: "ghost", attrs: 'data-tm="today"' })
      : !a.enabled ? `<span class="tm-pill"><i></i>Recording off · ${link("enable", "Turn on")}</span>`
      : a.paused_until ? `<span class="tm-pill"><i></i>Paused until ${at(a.paused_until)} · ${link("resume", "Resume")}</span>`
      : `<span class="tm-pill on"><i></i>Recording · ${link("pause", "Pause", 'aria-haspopup="menu" aria-expanded="false"')}</span>`;
    return `<div class="tm-head">
      <button type="button" class="tm-nav" data-tm="prev" aria-label="Previous day" title="Previous day">${ic("left")}</button>
      <h2 class="tm-day">${esc(label)}</h2>
      ${T.offset < 0 ? `<button type="button" class="tm-nav" data-tm="next" aria-label="Next day" title="Next day">${ic("right")}</button>` : ""}
      <span class="tm-head-r">${pill}</span></div>`;
  }

  /** Hour labels under the bar: at most five, plus "now" today. */
  function ticksFor(from, to, isToday) {
    const hours = (to - from) / 3600;
    const step = [1, 2, 3, 4, 6].find((s) => hours / s <= 4.5) || 6;
    const out = [];
    for (let t = from; t <= to; t += step * 3600) {
      const pos = (t - from) / (to - from);
      if (isToday && pos > 0.87) break;
      const h = new Date(t * 1000).getHours();
      out.push({ pos, label: `${h % 12 || 12} ${h < 12 ? "AM" : "PM"}` });
    }
    if (isToday) out.push({ pos: 1, label: "now" });
    return out;
  }

  function dayBarHTML(d) {
    const v = d.view;
    if (!v || !v.segments.length) return "";
    const first = new Date(v.segments[0].start * 1000); first.setMinutes(0, 0, 0);
    const from = first.getTime() / 1000;
    let to = v.segments[v.segments.length - 1].end;
    if (d.is_today) to = Math.max(to, Date.now() / 1000);
    else to = Math.ceil(to / 3600) * 3600;
    const cats = CATS.filter(([k]) => v.categories[k] >= 60).map(([k, name]) => ({ kind: k, name, text: dur(v.categories[k]) }));
    return `<section class="c-card" aria-labelledby="tm-h-day"><h2 class="c-card-t" id="tm-h-day">Your day</h2>
      ${C.timelineBar({
        from, to, ticks: ticksFor(from, to, d.is_today), legend: cats,
        label: `${at(from)} to ${d.is_today ? "now" : at(to)}: ${cats.map((c) => `${c.name} ${c.text}`).join(", ")}, away ${dur(d.away_secs)}`,
        segments: v.segments.map((s) => ({ ...s, title: `${CAT_NAME[s.kind]} · ${at(s.start)} – ${at(s.end)}` })),
      })}</section>`;
  }

  const groupName = (g) => g.words || g.app || "Unknown window";
  function sortHTML(v) {
    const rest = v.unsorted_rest;
    const rows = v.unsorted.slice(0, 12).map((g, i) => `<div class="tm-sort-row"><div class="body"><div class="title">${esc(groupName(g))}</div>
        <div class="c-meta">${dur(g.secs)}${g.words && g.app ? ` <span class="sep">·</span> ${esc(g.app)}` : ""}</div></div>
      ${C.button("Choose", { size: 28, attrs: `data-tm="pick" data-i="${i}" aria-haspopup="menu" aria-expanded="false" aria-label="Whose time was ${esc(groupName(g))}?"` })}</div>`).join("");
    const more = v.unsorted.length - 12;
    return `<div class="tm-sort" id="tm-sort">${rows}
      ${more > 0 ? `<p class="c-empty-line">${more} more show up here as you sort these.</p>` : ""}
      ${rest.count ? `<div class="tm-sort-row"><div class="body"><div class="title">Short looks</div><div class="c-meta">${dur(rest.secs)} <span class="sep">·</span> under 2 min each</div></div>
        ${C.button("Choose", { size: 28, attrs: 'data-tm="pick" data-i="rest" aria-haspopup="menu" aria-expanded="false" aria-label="Whose time were the short looks?"' })}</div>` : ""}
      <label class="tm-learn"><input type="checkbox" data-tm-learn ${T.learn ? "checked" : ""}> Do the same for these windows from now on</label></div>`;
  }

  function clientsHTML(d) {
    const v = d.view;
    if (!v || !v.has_clients || (!v.clients.length && v.unsorted_secs < 60)) return "";
    const max = Math.max(1, ...v.clients.map((c) => c.secs));
    const bars = v.clients.map((c) => C.barRow({ name: c.name, value: dur(c.secs), pct: (c.secs / max) * 100 })).join("");
    let warn = "";
    if (v.unsorted_secs >= 60) {
      const names = v.unsorted.slice(0, 4).map(groupName);
      const others = v.unsorted.length - names.length;
      const text = names.length ? names.join(", ") + (others > 0 ? ` and ${others} more` : "") : "Only short looks at different windows";
      warn = `<div class="c-warn"><div class="c-warn-top"><div class="body"><b>${dur(v.unsorted_secs)} has no client</b><p>${esc(text)}</p></div>
        ${C.button(T.sortOpen ? "Close" : "Sort them", { kind: "strong", attrs: `data-tm="sort" aria-expanded="${T.sortOpen}" aria-controls="tm-sort"` })}</div>
        ${T.sortOpen ? sortHTML(v) : ""}</div>`;
    }
    return `<section class="c-card" aria-labelledby="tm-h-cl"><h2 class="c-card-t" id="tm-h-cl">By client</h2>
      ${bars || `<p class="tm-note">No time matched to a client yet.</p>`}${warn}</section>`;
  }

  /** "[Pumpkindeal] Fixed the login" → client and text, so the client reads as a bold lead-in. */
  const splitPoint = (x) => { const m = /^\[([^\]]+)\]\s*(.+)$/s.exec(x); return m ? { who: m[1], text: m[2] } : { who: "", text: x }; };
  function standupHTML(d) {
    if (!d.blocks.length) return "";
    const card = (right, body) => `<section class="c-card" aria-labelledby="tm-h-st"><div class="c-card-h"><h2 class="c-card-t" id="tm-h-st">${T.ai && !T.aiBusy ? "Standup, ready to send" : "Standup"}</h2>${right}</div>${body}</section>`;
    if (T.aiBusy) return card("", `<p class="tm-note" role="status"><span class="spin"></span>Reading your day on this PC… about half a minute.</p>`);
    if (!T.ai) {
      return M.aiOn() ? card(C.button("Write it", { kind: "primary", attrs: 'data-tm="explain"' }), `<p class="tm-note">Turns your day into a few lines you can paste to a client.</p>`) : "";
    }
    const r = T.ai.result, pts = r.standup || [];
    const from = [r.commits ? plural(r.commits, "commit") : "", r.github ? plural(r.github, "GitHub item") : "", "your timeline"].filter(Boolean);
    const src = from.length > 1 ? `${from.slice(0, -1).join(", ")} and ${from[from.length - 1]}` : from[0];
    return card(pts.length ? C.button("Copy", { kind: "primary", attrs: 'data-tm="copy-standup"' }) : "",
      `${pts.length ? `<ul class="tm-points">${pts.map((x) => { const p = splitPoint(x); return `<li>${p.who ? `<b>${esc(p.who)}:</b> ` : ""}${esc(p.text)}</li>`; }).join("")}</ul>` : `<p class="tm-note">Nothing worth reporting yet.</p>`}
      <p class="tm-src">From ${src}${T.ai.stale && M.aiOn() ? ` · <button type="button" class="c-link" data-tm="explain">Update</button>` : ""}</p>`);
  }

  /** Calendar events and recorded calls in one list: a recording of a calendar meeting is the same meeting. */
  function meetingRows(d) {
    const notes = (d.notes_meetings || []).map((n) => ({ ...n, used: false }));
    const rows = (d.meetings || []).map((m) => {
      const n = notes.find((x) => !x.used && Math.min(x.end_ts || x.start_ts, m.end) - Math.max(x.start_ts, m.start) > 60);
      if (n) n.used = true;
      return { start: m.start, end: m.end, title: m.title, client: m.client || (n && n.client) || "", note: n };
    });
    notes.filter((n) => !n.used).forEach((n) => rows.push({ start: n.start_ts, end: n.end_ts || n.start_ts, title: n.title || "Call", client: n.client, note: n }));
    return rows.sort((a, b) => a.start - b.start);
  }
  function meetingsHTML(d) {
    const v = (M.state() || {}).voice || {}, rows = meetingRows(d);
    const rec = d.is_today && v.ready && !v.meeting ? `<button type="button" class="c-link" data-tm="rec-call">Record a call</button>` : "";
    if (!rows.length && !rec) return "";
    const line = (m) => {
      const n = m.note;
      const sub = !n ? "" : n.status === "done" ? "Notes ready" : n.status === "failed" ? `<span class="warn">Notes failed</span>`
        : `<span class="spin"></span>${n.status === "summarizing" ? "Writing the notes…" : "Transcribing…"}`;
      const metaHTML = `${at(m.start)} – ${at(m.end)}${m.client ? ` <span class="sep">·</span> ${esc(m.client)}` : ""}${sub ? ` <span class="sep">·</span> ${sub}` : ""}`;
      return C.lineRow({ title: m.title, metaHTML, chevron: !!n, attrs: n ? `data-tm="meeting" data-id="${n.id}"` : "" });
    };
    return C.sectionHeader("Meetings", { count: rows.length || null, rightHTML: rec })
      + (rows.length ? rows.map(line).join("") : `<p class="c-empty-line">None today. Recording a call gives you notes, decisions and your action items as tasks.</p>`);
  }

  // ------------------------------------------------------------ activity log
  function editHTML(b, i) {
    const list = T.clients || [];
    return `<div class="tm-edit">
      <label>Whose time was it?<select data-w="client">${b.client_id ? "" : '<option value="" selected disabled>Choose…</option>'}
        ${list.map((c) => `<option value="${c.id}" ${c.id === b.client_id ? "selected" : ""}>${esc(c.company || c.name)}${c.is_job ? " (job)" : ""}</option>`).join("")}
        <option value="none">Not client work</option></select></label>
      <label class="tm-learn"><input type="checkbox" data-w="learn" checked> From now on too, for ${esc(b.app)} windows with these words</label>
      <input data-w="words" value="${esc(b.suggest || "")}" aria-label="Words in the window title, comma separated" placeholder="words in the title, comma separated">
      <div class="tm-edit-a">${C.button("Save", { kind: "primary", size: 28, attrs: `data-tm="edit-save" data-i="${i}"` })}${C.button("Cancel", { kind: "ghost", size: 28, attrs: 'data-tm="edit-close"' })}</div></div>`;
  }
  function logHTML(d) {
    if (!d.blocks.length) return "";
    let html = C.collapsedRow(`Activity log · ${plural(d.blocks.length, "entry", "entries")}`, { expanded: T.logOpen, attrs: 'data-tm="log"' });
    if (!T.logOpen) return html;
    const r = T.ai && !T.aiBusy ? T.ai.result : null;
    if (r && (r.summary || (r.sessions || []).length)) {
      html += C.sectionHeader("What you worked on") + (r.summary ? `<p class="tm-sum">${esc(r.summary)}</p>` : "")
        + (r.sessions || []).map((x) => `<div class="tm-log"><div class="body"><div class="title">${esc(x.label)}</div><div class="c-meta">${at24(x.start)} – ${at24(x.end)}</div></div><span class="tm-log-d">${dur(x.minutes * 60)}</span></div>`).join("");
    }
    if (r && (r.shipped || []).length) {
      html += C.sectionHeader("Shipped", { rightHTML: `<button type="button" class="c-link" data-tm="copy-shipped">Copy</button>` })
        + r.shipped.map((g) => `<div class="tm-ship"><b>${esc(g.client)}</b><ul class="tm-points">${g.items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`).join("");
    }
    if (d.apps.length) {
      const max = d.apps[0].secs || 1;
      html += C.sectionHeader("Apps") + d.apps.map((x) => C.barRow({ name: x.app, value: dur(x.secs), pct: (x.secs / max) * 100, tone: "quiet" })).join("");
    }
    const now = Date.now() / 1000;
    html += C.sectionHeader(d.is_today ? "Everything, latest first" : "Everything, last first");
    for (let i = d.blocks.length - 1; i >= 0; i--) {
      const b = d.blocks[i], active = b.kind === "active";
      const live = d.is_today && i === d.blocks.length - 1 && active && now - b.end < 30;
      const name = b.kind === "off" ? "PC off or asleep" : b.kind === "away" ? (b.titles[0] === "Locked" ? "Locked" : "Away") : b.app;
      const titles = active ? b.titles.filter((t) => t && t !== b.app) : [];
      html += `<div class="tm-log ${active ? "" : "quiet"}"><div class="body"><div class="title">${esc(name)}</div>
        <div class="c-meta">${at(b.start)} – ${live ? "now" : at(b.end)}${b.client ? ` <span class="sep">·</span> ${esc(b.client)}` : ""}</div>
        ${titles.map((t) => `<div class="tm-title" title="${esc(t)}">${esc(t)}</div>`).join("")}
        ${b.also.length ? `<div class="tm-title">Also ${esc(b.also.join(", "))}</div>` : ""}</div>
        <span class="tm-log-d">${dur(b.secs)}</span>
        ${active ? C.iconButton({ icon: "edit", label: `Change whose time this was: ${name}, ${at(b.start)}`, attrs: `data-tm="edit" data-i="${i}" aria-expanded="${T.editing === b.start}"` }) : `<span class="tm-gap"></span>`}
        ${T.editing === b.start ? editHTML(b, i) : ""}</div>`;
    }
    return html;
  }

  // ------------------------------------------------------------ render
  function render(force) {
    const d = T.day; if (!d) return;
    const root = $("v-day"), ae = document.activeElement;
    // Don't redraw under an open form or menu; the next refresh catches up.
    if (!force && (T.editing !== null || document.querySelector(".c-menu"))) return;
    if (T.editing !== null && !d.blocks.some((b) => b.start === T.editing)) T.editing = null;
    if (!d.view || d.view.unsorted_secs < 60) T.sortOpen = false;
    const v = d.view;
    const key = ae && root.contains(ae) && ae.dataset.tm ? `[data-tm="${ae.dataset.tm}"]${ae.dataset.i !== undefined ? `[data-i="${ae.dataset.i}"]` : ""}` : "";
    const tiles = [C.statTile(dur(d.active_secs), "active")];
    if (v && v.has_clients) tiles.push(C.statTile(dur(v.client_secs), "on clients"));
    else tiles.push(C.statTile(d.first ? at(d.first) : "–", "started"));
    tiles.push(C.statTile(dur(d.away_secs), "away"));
    const empty = `<div class="c-empty"><b>${T.offset === 0 ? "Nothing recorded yet today." : "Nothing recorded this day."}</b>${T.offset === 0 ? "Keep working. Your day fills in here as you go." : ""}</div>`;
    const changed = setHTML(root, headHTML() + (d.blocks.length
      ? `<div class="c-tiles">${tiles.join("")}</div>` + dayBarHTML(d) + clientsHTML(d) + standupHTML(d) : empty)
      + meetingsHTML(d) + logHTML(d));
    if (changed && key) { const el = root.querySelector(key) || root.querySelector('[data-tm="prev"]'); if (el) el.focus({ preventScroll: true }); }
  }

  // ------------------------------------------------------------ actions
  async function loadClients() {
    T.clients = (await api("GET", "/api/clients")).clients.filter((c) => c.stage === "won");
    return T.clients;
  }
  async function assign(what, spans, clientId, words, exe) {
    const res = await api("POST", "/api/activity/assign", { spans, client_id: clientId, words, exe });
    const c = (T.clients || []).find((x) => String(x.id) === String(clientId));
    showUndo(`${what}: ${c ? c.company || c.name : "not client work"}`, () => api("POST", "/api/activity/unassign", res));
    T.day = await api("GET", "/api/activity?day=" + isoDay(T.offset));
    render(true);
  }
  async function pick(btn) {
    const v = T.day.view, rest = btn.dataset.i === "rest", i = Number(btn.dataset.i);
    const g = rest ? v.unsorted_rest : v.unsorted[i];
    const list = await loadClients();
    C.menu(btn, [...list.map((c) => ({ id: String(c.id), label: (c.company || c.name) + (c.is_job ? " (job)" : ""), icon: "briefcase" })),
      { id: "none", label: "Not client work", icon: "x" }], async (id) => {
      // "(hidden)" and "(private window)" stand for many different windows, so they never become a rule
      const learn = T.learn && !rest && g.words && !g.words.startsWith("(");
      try { await assign(rest ? "Short looks" : groupName(g), g.spans, id, learn ? g.words : "", rest ? "" : g.exe); } catch (e) { return toastMsg(e.message); }
      const next = $("v-day").querySelector(`[data-tm="pick"][data-i="${i}"]`) || $("v-day").querySelector('[data-tm="pick"]');
      if (next) next.focus({ preventScroll: true });
    });
  }
  function pauseMenu(btn) {
    const now = new Date(), midnight = new Date(now); midnight.setHours(24, 0, 0, 0);
    C.menu(btn, [{ id: "30", label: "Pause for 30 minutes", icon: "pause" }, { id: "60", label: "Pause for 1 hour", icon: "pause" },
      { id: String(Math.ceil((midnight - now) / 60000)), label: "Pause until tomorrow", icon: "moon" },
      { id: "forget", label: "Delete the last 15 minutes…", icon: "trash" }], async (id) => {
      try {
        if (id === "forget") {
          return M.ask("Delete the last 15 minutes?", "They disappear from your activity timeline. This can't be undone.", "Delete them", () =>
            api("POST", "/api/activity/forget", { minutes: 15 }).then(() => { toastMsg("Deleted the last 15 minutes"); M.refresh(); }, (e) => toastMsg(e.message)));
        } else {
          await api("POST", "/api/activity/pause", { minutes: Number(id) });
        }
      } catch (e) { toastMsg(e.message); }
      M.refresh();
    });
  }
  const copy = async (text, done) => { try { await navigator.clipboard.writeText(text); toastMsg(done); } catch { toastMsg("Couldn't copy"); } };
  function go(offset) { T.offset = Math.min(0, offset); T.ai = null; T.editing = null; T.sortOpen = false; return load(); }

  const ACTS = {
    prev: () => go(T.offset - 1), next: () => go(T.offset + 1), today: () => go(0),
    pause: (b) => (b.getAttribute("aria-expanded") === "true" ? C.closeMenu() : pauseMenu(b)),
    resume: async () => { await api("POST", "/api/activity/pause", { minutes: 0 }); M.refresh(); },
    enable: async () => { await api("POST", "/api/settings", { tracking_enabled: true }); M.refresh(); },
    sort: () => { T.sortOpen = !T.sortOpen; render(true); },
    pick: (b) => (b.getAttribute("aria-expanded") === "true" ? C.closeMenu() : pick(b)),
    log: () => { T.logOpen = !T.logOpen; T.editing = null; render(true); },
    meeting: (b) => M.openMeeting(Number(b.dataset.id)),
    "rec-call": async () => { await api("POST", "/api/meeting/start", {}); M.refresh(true); },
    "copy-standup": () => copy(T.ai.result.standup.map((x) => { const p = splitPoint(x); return "- " + (p.who ? p.who + ": " : "") + p.text; }).join("\n"), "Standup copied"),
    "copy-shipped": () => copy(T.ai.result.shipped.map((g) => g.client + "\n" + g.items.map((x) => "  - " + x).join("\n")).join("\n"), "Shipped list copied"),
    explain: async () => {
      const day = isoDay(T.offset);
      T.aiBusy = true; render(true);
      try { const ai = await api("POST", "/api/activity/explain", { day }); if (day === isoDay(T.offset)) T.ai = ai; }
      finally { T.aiBusy = false; await load(); }
    },
    edit: async (b) => {
      const blk = T.day.blocks[Number(b.dataset.i)];
      if (T.editing === blk.start) T.editing = null; else { await loadClients(); T.editing = blk.start; }
      render(true);
      const sel = $("v-day").querySelector('.tm-edit [data-w="client"]'); if (sel) sel.focus();
    },
    "edit-close": () => { T.editing = null; render(true); },
    "edit-save": async (b) => {
      const blk = T.day.blocks[Number(b.dataset.i)], box = b.closest(".tm-edit"), val = (w) => box.querySelector(`[data-w="${w}"]`);
      if (!val("client").value) return toastMsg("Choose a client first");
      const words = val("learn").checked ? val("words").value : "", who = val("client").value;
      T.editing = null;
      await assign(blk.app, [[blk.start, blk.end]], who, words, blk.exe);
    },
  };
  $("v-day").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-tm]"); if (!b) return;
    try { await ACTS[b.dataset.tm](b); } catch (err) { toastMsg(err.message); }
  });
  $("v-day").addEventListener("change", (e) => { if (e.target.matches("[data-tm-learn]")) T.learn = e.target.checked; });
  $("v-day").addEventListener("keydown", (e) => { if (e.key === "Escape" && T.editing !== null) { e.stopPropagation(); ACTS["edit-close"](); } });

  M.tabs.day = { show: load, refresh: load };
})();
