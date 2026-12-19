/* Margin pad UI. Plain JS, talks to the local Python API. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const NOTE_COLORS = ["yellow", "green", "blue", "pink", "purple", "gray"];
  // Only touch the DOM when the markup really changed (keeps clicks and focus stable).
  const setHTML = (el, html) => { if (el._html !== html) { el._html = html; el.innerHTML = html; return true; } return false; };

  let S = null;           // last state from the server
  let tab = "today";
  let kind = null;        // forced capture kind (null = auto)
  let guessKind = "note";
  let undo = null;
  let hoverOpened = false;
  let leaveTimer = null;

  // ------------------------------------------------------------------ api
  async function api(method, path, body) {
    const res = await fetch(path, {
      method,
      headers: { "Content-Type": "application/json", "X-Margin-Token": window.MARGIN_TOKEN },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const data = await res.json().catch(() => ({ ok: false, error: "bad response" }));
    if (!res.ok || data.ok === false) throw new Error(data.error || res.statusText);
    return data.data;
  }

  // ----------------------------------------------------------- time words
  const pad2 = (n) => String(n).padStart(2, "0");
  function clock(d) {
    let h = d.getHours(); const m = pad2(d.getMinutes()); const ap = h >= 12 ? "PM" : "AM";
    h = h % 12 || 12; return `${h}:${m} ${ap}`;
  }
  function dayStart(d) { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
  function whenLabel(ts) {
    if (!ts) return "";
    const now = new Date(); const d = new Date(ts * 1000);
    const diff = (d - now) / 60000; // minutes
    const days = Math.round((dayStart(d) - dayStart(now)) / 86400000);
    if (Math.abs(diff) < 60) {
      const m = Math.round(Math.abs(diff));
      if (m < 1) return "now";
      return diff > 0 ? `in ${m} min` : `${m} min ago`;
    }
    if (days === 0) return (diff > 0 ? `in ${Math.round(diff / 60)} h · ` : "") + clock(d);
    if (days === 1) return "Tomorrow " + clock(d);
    if (days === -1) return "Yesterday " + clock(d);
    if (days > 1 && days < 7) return d.toLocaleDateString(undefined, { weekday: "short" }) + " " + clock(d);
    return d.toLocaleDateString(undefined, { day: "numeric", month: "short" }) + " " + clock(d);
  }
  function dur(secs) {
    secs = Math.max(0, Math.round(secs));
    if (secs < 60) return "<1m";
    const h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60);
    return h ? `${h}h ${pad2(m)}m` : `${m}m`;
  }
  function shortDur(secs) {
    const h = Math.floor(secs / 3600), m = Math.floor((secs % 3600) / 60);
    return h ? `${h}h${m ? pad2(m) : ""}` : `${m}m`;
  }
  function ago(ts) {
    const s = Date.now() / 1000 - ts;
    if (s < 60) return "just now";
    if (s < 3600) return Math.floor(s / 60) + "m ago";
    if (s < 86400) return Math.floor(s / 3600) + "h ago";
    return Math.floor(s / 86400) + "d ago";
  }

  // ---------------------------------------------------------------- state
  let themeSynced = false;
  async function refresh(force) {
    try {
      S = await api("GET", "/api/state");
      if (!themeSynced) { themeSynced = true; applyTheme(S.settings.theme || themePref, false); }
      else if (themePref === "system" && document.documentElement.dataset.theme !== (darkMQ.matches ? "dark" : "light")) applyTheme("system", false);
      render(force);
      if (tab === "day") loadDay();
      const mod = window.M && M.tabs[tab];
      if (mod && mod.refresh) mod.refresh();
    } catch (e) {
      $("f-text").textContent = "Can't reach Margin core: " + e.message;
    }
  }

  function render(force) {
    if (!S) return;
    // The window's mode comes from the Tauri shell (margin.onMode). In a plain browser (dev) show the open pad.
    if (!TAURI) document.body.dataset.mode = "peek";
    renderClock();
    renderStrip();
    renderIsland();
    renderAlerts();
    renderAISetup();
    renderBrief();
    renderWeekly();
    renderFocus();
    renderVoiceSettings();
    renderMeetingBar();
    const ae = document.activeElement;
    const editing = ae && ae.closest && ae.closest(".scroll") && (ae.tagName === "TEXTAREA" || ae.tagName === "INPUT" || ae.isContentEditable);
    if (!editing || force === true) renderViews();
    renderFooter();
    if (S.settings && !$("st-glass-level").matches(":active")) applyGlass(S.settings.glass !== false, S.settings.glass_intensity ?? 55);
    if (!$("settings").classList.contains("hidden")) renderSettings();
  }

  function openTasks() { return S.tasks.filter((t) => !t.done_at); }

  // ---------------------------------------------------------------- strip
  function renderClock() {
    const now = new Date();
    $("h-day").textContent = now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" });
    $("h-time").textContent = clock(now);
    let h = now.getHours() % 12 || 12;
    $("s-clock").innerHTML = `${h}:${pad2(now.getMinutes())}<small>${now.toLocaleDateString(undefined, { weekday: "short" })} ${now.getDate()}</small>`;
  }

  function renderIsland() {
    document.documentElement.dataset.placement = (S.settings && S.settings.placement) || "top";
    const n = S.alerts.length;
    $("i-alerts").textContent = n;
    $("i-alerts").classList.toggle("hidden", n === 0);
    const now = new Date();
    const next = openTasks().filter((t) => t.remind_state === "pending" && t.remind_at && t.remind_at - now / 1000 < 86400)
      .sort((a, b) => a.remind_at - b.remind_at)[0];
    $("island").classList.toggle("ringing", n > 0);
    $("i-text").innerHTML = n ? `<b>${n} ringing</b> · ${esc(S.alerts[0].title)}`
      : next ? `<b>${esc(clock(new Date(next.remind_at * 1000)))}</b> · ${esc(next.title)}`
      : `${esc(clock(now))} · ${esc(now.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }))}`;
    $("b-collapse").innerHTML = ic(document.documentElement.dataset.placement === "top" ? "up" : "collapse");
  }

  function renderStrip() {
    const n = S.alerts.length;
    $("s-alerts").textContent = n;
    $("s-alerts").classList.toggle("hidden", n === 0);
    const end = dayStart(new Date()).getTime() / 1000 + 86400;
    const today = openTasks().filter((t) => t.due_at && t.due_at < end).length;
    $("s-today").querySelector(".n").textContent = today;
    const next = openTasks().filter((t) => t.remind_state === "pending" && t.remind_at).sort((a, b) => a.remind_at - b.remind_at)[0];
    $("s-active").querySelector(".n").textContent = shortDur(S.activity.active_today);
    $("s-next").textContent = next ? `${whenLabel(next.remind_at)} · ${next.title}` : "";
  }

  // --------------------------------------------------------------- alerts
  function renderAlerts() {
    const live = S.alerts.filter((a) => !a.missed);
    const missed = S.alerts.filter((a) => a.missed);
    const card = (a) => `
      <div class="alert-card ${a.missed ? "missed" : ""}" data-alert="${a.id}" data-task="${a.task_id}">
        <div class="t">${esc(a.title)}</div>
        <div class="m">${a.missed ? "Was due " : "Due "}${esc(whenLabel(a.due_at))}${a.repeat ? " · routine" : ""}</div>
        <div class="acts">
          <button class="small primary" data-act="done">Done</button>
          <button class="small" data-act="snooze" data-min="10">10 min</button>
          <button class="small" data-act="snooze" data-min="60">1 hour</button>
          <button class="small" data-act="snooze" data-min="tomorrow">Tomorrow</button>
          <button class="small ghost" data-act="ack">Dismiss</button>
        </div>
      </div>`;
    let html = "";
    if (live.length) html += `<div class="alert-group"><h4><span style="display:flex;gap:6px;align-items:center;color:var(--accent)">${ic("bell", "sm")}Ringing now</span></h4>${live.map(card).join("")}</div>`;
    if (missed.length) html += `<div class="alert-group"><h4>While you were away <button data-act="ack-all">Clear all</button></h4>${missed.map(card).join("")}</div>`;
    setHTML($("alerts"), html);
  }

  // ------------------------------------------------------- local AI setup
  function aiSetupHTML(compact) {
    const st = S.ai_setup || {};
    if (st.running) {
      const pct = st.progress != null ? Math.round(st.progress * 100) : null;
      return `<div class="muted tiny">${esc(st.step)}${pct != null ? ` · ${pct}%` : ""}</div>
        <div class="progress"><i style="width:${pct != null ? pct : 8}%"></i></div>`;
    }
    if (st.error) return `<div class="tiny" style="color:var(--red)">${esc(st.error)}</div><button class="small" data-aisetup="go">Try again</button>`;
    return `${compact ? "" : '<p class="muted tiny">Installs Ollama (free) and a model that fits your GPU. Several GB, one time. Everything then runs on this PC.</p>'}
      <div class="row gap"><button class="small primary" data-aisetup="go">${ic("sparkles")}Set up local AI</button>${compact ? '<button class="small ghost" data-aisetup="later">Not now</button>' : ""}</div>`;
  }
  function renderAISetup() {
    const ai = S.ai || {};
    const st = S.ai_setup || {};
    const need = ai.enabled && !ai.available;
    const hidden = localStorage.getItem("margin-ai-setup-later") === "1" && !st.running && !st.error;
    setHTML($("aisetup"), need && !hidden ? `<div class="setup-card"><div class="h">${ic("sparkles")}Turn on the local AI</div>
      <div class="muted tiny" style="margin-bottom:8px">It reads what you type, explains your day, writes briefs and proposals. Private, on your own GPU.</div>${aiSetupHTML(true)}</div>` : "");
    const box = $("st-ai-setup");
    if (box) setHTML(box, need || st.running ? aiSetupHTML(false) : "");
  }
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-aisetup]"); if (!b) return;
    if (b.dataset.aisetup === "later") { localStorage.setItem("margin-ai-setup-later", "1"); return renderAISetup(); }
    try { S.ai_setup = await api("POST", "/api/ai/setup"); renderAISetup(); } catch (err) { toastMsg(err.message); }
  });

  // ---------------------------------------------------------------- brief
  let briefBusy = false;
  function renderBrief() {
    const b = S.brief;
    let html = "";
    if (b && !b.dismissed) {
      html = `<div class="brief"><div class="h">${ic("sun")}<span>${esc(b.headline)}</span></div><ul>${b.bullets.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
        <div class="row gap"><button class="small primary" data-brief="dismiss">Got it</button><button class="small ghost" data-brief="make">Refresh</button></div></div>`;
    } else if (!b && aiOn() && new Date().getHours() >= 5) {
      html = `<div class="brief-make"><button class="small" data-brief="make">${briefBusy ? '<span class="spin"></span>Writing your brief…' : ic("sun") + " Make my morning brief"}</button></div>`;
    }
    setHTML($("brief"), html);
  }
  // ------------------------------------------------------------------ voice
  let voiceBusy = false, voicePoll = null;
  async function voiceToggle(on, fromKey) {
    if (voiceBusy && !on) return;
    try {
      if (on) {
        await api("POST", "/api/voice/start");
        $("b-mic").classList.add("on");
        if (!fromKey) toastMsg("Listening… press the mic again when you're done");
      } else {
        voiceBusy = true;
        $("b-mic").classList.remove("on"); $("b-mic").classList.add("busy");
        const r = await api("POST", "/api/voice/stop", { notify: !!fromKey });
        if (!fromKey) toastMsg(r.text ? `${(r.kind || "").replace(/^./, (c) => c.toUpperCase())} saved: ${r.text}` : (r.error || "Didn't hear anything"));
        refresh(true);
      }
    } catch (e) { if (!fromKey) toastMsg(e.message); $("b-mic").classList.remove("on"); }
    finally { if (!on) { voiceBusy = false; $("b-mic").classList.remove("busy"); } }
  }
  $("b-mic").addEventListener("click", () => voiceToggle(!$("b-mic").classList.contains("on"), false));

  let meetTimer = null;
  function renderMeetingBar() {
    clearInterval(meetTimer);
    const m = S.voice && S.voice.meeting;
    if (!m) return setHTML($("meeting-bar"), "");
    setHTML($("meeting-bar"), `<div class="focus-card rec"><div class="row" style="gap:8px;align-items:center"><span class="rec-dot"></span>
      <span class="ft">Recording${m.title ? ": " + esc(m.title) : " a call"}</span><b id="meet-t" class="fl"></b>
      <button class="small primary" data-meet="stop">Stop and make notes</button></div>
      <div class="muted tiny">Recording your mic and the PC's sound. Let the others know you're taking notes.</div></div>`);
    const draw = () => { const t = Math.max(0, Date.now() / 1000 - m.start); const el = $("meet-t"); if (el) el.textContent = `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`; };
    draw(); meetTimer = setInterval(draw, 1000);
  }
  $("meeting-bar").addEventListener("click", async (e) => {
    if (!e.target.closest('[data-meet="stop"]')) return;
    try { await api("POST", "/api/meeting/stop"); toastMsg("Making the notes… they'll appear in Your day"); } catch (err) { toastMsg(err.message); }
    refresh(true);
  });

  function renderVoiceSettings() {
    const v = S.voice || {};
    $("b-mic").classList.toggle("hidden", !v.ready);
    $("b-mic").innerHTML = ic("mic");
    $("st-voice-ready").classList.toggle("hidden", !v.ready);
    let html = "";
    if (v.state === "downloading" || v.state === "starting" || v.state === "unpacking") {
      const pct = v.total_mb ? Math.round((v.done_mb / v.total_mb) * 100) : 0;
      html = `<p class="muted tiny"><span class="spin"></span>${v.state === "unpacking" ? "Unpacking" : "Downloading"} ${esc(v.label || "")}${v.total_mb ? ` · ${v.done_mb} of ${v.total_mb} MB (${pct}%)` : ""}</p>`;
      if (!voicePoll) voicePoll = setInterval(async () => { S.voice = await api("GET", "/api/voice"); renderVoiceSettings(); }, 2000);
    } else {
      clearInterval(voicePoll); voicePoll = null;
      if (v.ready) html = `<p class="muted tiny">Ready · ${v.build === "cpu" ? "CPU" : "GPU"} build · ${esc(v.model_label || "")}</p>`
        + (v.model === "fast" && v.build !== "cpu" ? `<div class="row gap"><button class="small primary" data-voice="upgrade">Use the more accurate model (1.1 GB)</button></div>
          <p class="muted tiny">The fast model mishears accents and short phrases more often. The accurate one runs well on your NVIDIA card.</p>` : "");
      else html = `${v.state === "error" ? `<p class="warn tiny">Setup stopped: ${esc(v.error || "")}</p>` : ""}
        <div class="row gap"><button class="small primary" data-voice="gpu">Set up on the GPU (1.2 GB download)</button><button class="small" data-voice="cpu">CPU only (560 MB)</button></div>
        <p class="muted tiny">The GPU version is much faster on your NVIDIA card. Downloads come from the official whisper.cpp releases.</p>`;
    }
    setHTML($("st-voice-setup"), html);
    if ($("st-voice-lang").options.length !== (v.languages || []).length)
      $("st-voice-lang").innerHTML = (v.languages || []).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
    $("st-voice-lang").value = v.language || "auto";
    if ($("st-voice-urdu").options.length !== (v.urdu_outputs || []).length)
      $("st-voice-urdu").innerHTML = (v.urdu_outputs || []).map(([k, l]) => `<option value="${k}">${esc(l)}</option>`).join("");
    $("st-voice-urdu").value = v.urdu_output || "roman";
  }
  $("st-voice-setup").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-voice]"); if (!b) return;
    S.voice = b.dataset.voice === "upgrade" ? await api("POST", "/api/voice/upgrade") : await api("POST", "/api/voice/setup", { build: b.dataset.voice });
    renderVoiceSettings();
  });
  $("b-voice-last").addEventListener("click", async () => {
    const r = await api("GET", "/api/voice/last");
    $("st-voice-last").innerHTML = r.audio
      ? `<audio controls src="${r.audio}" style="width:100%;margin-top:6px"></audio><p class="muted tiny">Understood as: <b>${esc(r.text || "(nothing)")}</b> · ${esc(ago(r.at))}</p>
         ${r.mic_level ? `<p class="tiny ${r.mic_quiet ? "warn" : "muted"}">Microphone level: ${Math.round(r.mic_level * 100)}%${r.mic_quiet
           ? " (too quiet). Windows Settings → System → Sound → your microphone → raise Input volume to 80–100%, and speak a hand's width from the mic. A quiet mic is the most common reason words come out wrong."
           : " (good)."}</p>` : ""}
         <p class="muted tiny">Short phrases with no context (like "mic check 1 2 3") are the hardest; normal sentences ("remind me to call Ahmed tomorrow at 5") come out much better. Setting the language to English helps if you speak English.</p>`
      : `<p class="muted tiny">No clip yet. Hold Ctrl+Alt+R, or press the mic in the capture box, and say something.</p>`;
  });
  $("st-voice-lang").addEventListener("change", (e) => api("POST", "/api/settings", { voice_language: e.target.value }).then(() => refresh()));
  $("st-voice-urdu").addEventListener("change", (e) => api("POST", "/api/settings", { voice_urdu: e.target.value }).then(() => refresh()));

  // Focus block: a bar with the time left while it runs, then the result for a few minutes.
  let focusTimer = null, focusSeen = Number(localStorage.getItem("margin.focusSeen") || 0);
  function renderFocus() {
    clearInterval(focusTimer);
    const f = S.focus, last = S.focus_last;
    if (f) {
      const draw = () => {
        const left = Math.max(0, f.planned_end - Date.now() / 1000);
        const el = $("focus-left"); if (el) el.textContent = `${Math.floor(left / 60)}:${String(Math.floor(left % 60)).padStart(2, "0")}`;
        const bar = $("focus-bar"); if (bar) bar.style.width = `${100 - (left / (f.minutes * 60)) * 100}%`;
        if (left <= 0) { clearInterval(focusTimer); setTimeout(() => refresh(true), 6000); }
      };
      setHTML($("focus"), `<div class="focus-card"><div class="row" style="gap:8px;align-items:center">${ic("target")}<span class="ft">${esc(f.title)}</span>
        <b id="focus-left" class="fl"></b><button class="small ghost" data-focus="stop">Stop</button></div><div class="ftrack"><i id="focus-bar"></i></div></div>`);
      draw(); focusTimer = setInterval(draw, 1000);
    } else if (last && focusSeen !== last.id) {
      const m = (x) => Math.round((x || 0) / 60);
      setHTML($("focus"), `<div class="focus-card done"><div class="row" style="gap:8px;align-items:center">${ic("target")}<span class="ft">Focus done: ${esc(last.title)}</span>
        <button class="small ghost" data-focus="ok">OK</button></div><div class="muted tiny"><b>${m(last.focused_secs)} min</b> focused · <b>${m(last.drifted_secs)} min</b> drifted${last.away_secs >= 60 ? ` · ${m(last.away_secs)} min away` : ""}${last.nudges ? ` · ${last.nudges} nudge${last.nudges === 1 ? "" : "s"}` : ""}</div></div>`);
    } else setHTML($("focus"), "");
  }
  $("focus").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-focus]"); if (!b) return;
    if (b.dataset.focus === "stop") {
      const r = await api("POST", "/api/focus/stop");
      if (r) toastMsg(`${Math.round(r.focused / 60)} min focused · ${Math.round(r.drifted / 60)} min drifted`);
      return refresh(true);
    }
    focusSeen = S.focus_last && S.focus_last.id; localStorage.setItem("margin.focusSeen", String(focusSeen || 0)); renderFocus();
  });
  async function startFocus(taskId, minutes) {
    try { await api("POST", "/api/focus", { task_id: taskId, minutes }); toastMsg(`Focus: ${minutes} minutes. Margin will nudge you if you drift.`); }
    catch (e) { return toastMsg(e.message); }
    refresh(true);
  }

  // A new weekly report (Monday): a card until you've seen it.
  function renderWeekly() {
    const w = S.weekly;
    setHTML($("weekly"), w ? `<div class="brief weekly"><div class="h">${ic("wallet")}<span>Your week, ${esc(w.label)}</span></div>
      ${w.summary ? `<p>${esc(w.summary)}</p>` : `<ul>${w.first.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>`}
      <div class="row gap"><button class="small primary" data-weekly="open">Open report</button><button class="small ghost" data-weekly="seen">Got it</button></div></div>` : "");
  }
  $("weekly").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-weekly]"); if (!b || !S.weekly) return;
    const wk = S.weekly.week;
    if (b.dataset.weekly === "open") M.openWeekly(wk);
    await api("POST", `/api/weekly/${wk}/seen`); refresh(true);
  });

  $("brief").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-brief]"); if (!b || briefBusy) return;
    if (b.dataset.brief === "dismiss") { await api("POST", "/api/brief/dismiss"); return refresh(true); }
    briefBusy = true; S.brief = null; renderBrief();
    try { await api("POST", "/api/brief"); } catch (err) { toastMsg(err.message); }
    briefBusy = false; refresh(true);
  });

  $("alerts").addEventListener("click", async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.act === "ack-all") { await api("POST", "/api/alerts/ack_all"); return refresh(true); }
    const c = b.closest(".alert-card"); const aid = c.dataset.alert; const tid = c.dataset.task;
    if (b.dataset.act === "done") await api("POST", `/api/tasks/${tid}/done`, { done: true });
    if (b.dataset.act === "ack") await api("POST", `/api/alerts/${aid}/ack`);
    if (b.dataset.act === "snooze") {
      let min = b.dataset.min;
      if (min === "tomorrow") { const t = new Date(); t.setDate(t.getDate() + 1); t.setHours(9, 0, 0, 0); min = Math.round((t - Date.now()) / 60000); }
      await api("POST", `/api/tasks/${tid}/snooze`, { minutes: Number(min) });
    }
    refresh(true);
  });

  // ---------------------------------------------------------------- views
  function renderViews() {
    const open = openTasks();
    const nudge = (S.followups || []).length + (S.lead_suggestions || 0);
    const badge = document.querySelector('[data-tab="clients"] .badge');
    badge.textContent = nudge || ""; badge.classList.toggle("hidden", !nudge);
    renderToday(open);
    renderTasks(open);
    renderNotes();
  }

  function taskHTML(t) {
    const now = Date.now() / 1000;
    const meta = [];
    if (t.due_at) {
      const cls = !t.done_at && t.due_at < now ? "late" : t.due_at - now < 3600 ? "soon" : "";
      meta.push(`<span class="${cls}">${ic(t.remind_at ? "bell" : "calendar", "sm")}${esc(whenLabel(t.due_at))}</span>`);
    }
    if (t.repeat_label) meta.push(`<span>${ic("repeat", "sm")}${esc(t.repeat_label)}</span>`);
    if (t.phone_seq && t.phone_for && t.phone_for > now && !t.done_at) meta.push(`<span title="Scheduled on your phone">${ic("phone", "sm")}</span>`);
    return `
      <div class="task ${t.done_at ? "done" : ""}" data-id="${t.id}">
        <button class="check" data-act="toggle" title="${t.repeat ? "Done for now" : "Done"}">${ic("check")}</button>
        <div class="body">
          <div class="title" data-act="title">${esc(t.title)}</div>
          ${meta.length ? `<div class="meta">${meta.join("")}</div>` : ""}
        </div>
        <div class="tools">
          ${t.done_at ? "" : `<button data-act="focus" title="Focus on this">${ic("play")}</button>`}
          <button data-act="when" title="Set time / reminder">${ic("bell")}</button>
          <button data-act="delete" title="Delete">${ic("trash")}</button>
        </div>
      </div>`;
  }

  function group(title, items, cls = "") {
    if (!items.length) return "";
    return `<div class="group"><h4 class="${cls}">${title}</h4>${items.map(taskHTML).join("")}</div>`;
  }

  function renderToday(open) {
    const now = Date.now() / 1000;
    const endToday = dayStart(new Date()).getTime() / 1000 + 86400;
    const overdue = open.filter((t) => t.due_at && t.due_at < now && !t.repeat);
    const today = open.filter((t) => t.due_at && t.due_at >= now && t.due_at < endToday);
    const soon = open.filter((t) => t.due_at && t.due_at >= endToday && t.due_at < endToday + 6 * 86400);
    const doneToday = S.tasks.filter((t) => t.done_at && t.done_at >= endToday - 86400);
    let html = group("Overdue", overdue, "red") + group("Today", today) + group("Next 7 days", soon);
    if ((S.followups || []).length) {
      html = `<div class="group"><h4>Follow up · no reply yet</h4>${S.followups.map((c) => `
        <div class="card" data-open-client="${c.id}"><div class="t"><span>${esc(c.name)}${c.company ? ` · <span class="muted">${esc(c.company)}</span>` : ""}</span><span class="stage-chip">${esc(c.stage)}</span></div>
        <div class="m"><span class="warn">last contact ${esc(ago(c.last_contact))}</span></div></div>`).join("")}</div>` + html;
    }
    const pinned = S.notes.filter((n) => n.pinned);
    if (pinned.length) html += `<div class="group"><h4>Pinned notes</h4><div class="notes">${pinned.map(noteHTML).join("")}</div></div>`;
    if (doneToday.length) html += group(`Done today · ${doneToday.length}`, doneToday);
    if (!overdue.length && !today.length && !soon.length && !pinned.length) {
      html = `<div class="empty"><b>Nothing scheduled.</b>Type in the box above, like<br><code>send proposal to Sara tomorrow 11am</code></div>` + html;
    }
    if (setHTML($("v-today"), html)) autosize($("v-today"));
  }

  function renderTasks(open) {
    const pl = window.M && M.planner;
    if (pl && pl.state.view !== "list") return pl.render($("v-tasks"), S);
    const scheduled = open.filter((t) => t.due_at && !t.repeat);
    const anytime = open.filter((t) => !t.due_at);
    const routines = open.filter((t) => t.repeat);
    const done = S.tasks.filter((t) => t.done_at);
    let html = group("Scheduled", scheduled) + group("Anytime", anytime) + group("Routines", routines) + group("Done recently", done);
    if (!open.length) html = `<div class="empty"><b>No open tasks.</b>Start with <code>todo: …</code> or press Tab in the box to pick Task.</div>` + html;
    setHTML($("v-tasks"), (pl ? pl.seg() : "") + html);
  }

  function noteHTML(n) {
    return `
      <div class="note ${esc(n.color)}" data-note="${n.id}">
        ${n.pinned ? `<span class="pinmark">${ic("pin")}</span>` : ""}
        <textarea data-act="note-body" rows="1">${esc(n.body)}</textarea>
        <div class="nfoot">
          <div class="colors">${NOTE_COLORS.map((c) => `<span data-color="${c}" style="background:var(--n-${c})" title="${c}"></span>`).join("")}</div>
          <div>
            <span class="age">${ago(n.updated_at)}</span>
            <button class="nbtn" data-act="note-pin" title="${n.pinned ? "Unpin" : "Pin to Today"}">${ic("pin", "sm")}</button>
            <button class="nbtn" data-act="note-del" title="Delete">${ic("trash", "sm")}</button>
          </div>
        </div>
      </div>`;
  }

  function renderNotes() {
    const q = $("note-search").value.trim().toLowerCase();
    const list = q ? S.notes.filter((n) => n.body.toLowerCase().includes(q)) : S.notes;
    const changed = setHTML($("notes"), list.length
      ? list.map(noteHTML).join("")
      : `<div class="empty" style="column-span:all"><b>${q ? "No matching notes." : "No notes yet."}</b>${q ? "" : "Anything you type without a time becomes a note."}</div>`);
    if (changed) autosize($("notes"));
  }

  function autosize(root) {
    root.querySelectorAll(".note textarea").forEach((ta) => { ta.style.height = "auto"; ta.style.height = ta.scrollHeight + "px"; });
  }

  // --------------------------------------------------------- task actions
  $("scroll").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-act]"); if (!b) return;
    const taskEl = b.closest(".task");
    const noteEl = b.closest(".note");
    const act = b.dataset.act;
    if (taskEl) {
      const id = taskEl.dataset.id;
      const t = S.tasks.find((x) => String(x.id) === id);
      if (act === "toggle") {
        taskEl.classList.add("done");
        await api("POST", `/api/tasks/${id}/done`, { done: !t.done_at });
        if (t.repeat) toastMsg("Done for now. It comes back " + (t.repeat_label || "next time"));
        return refresh(true);
      }
      if (act === "delete") {
        await api("DELETE", `/api/tasks/${id}`);
        showUndo("Task deleted", () => api("POST", `/api/tasks/${id}/restore`));
        return refresh(true);
      }
      if (act === "focus") {
        const tools = taskEl.querySelector(".tools");
        tools.innerHTML = `<button data-act="focus-go" data-min="25" title="25 minutes">25m</button><button data-act="focus-go" data-min="50" title="50 minutes">50m</button>`;
        tools.classList.add("show");
        return;
      }
      if (act === "focus-go") {
        document.querySelectorAll(".view").forEach((v) => { v._html = null; });  // redraw: put the task's tools back
        return startFocus(Number(id), Number(b.dataset.min));
      }
      if (act === "title") return editTitle(b, id);
      if (act === "when") return editWhen(taskEl, t);
    }
    if (noteEl) {
      const id = noteEl.dataset.note;
      const n = S.notes.find((x) => String(x.id) === id);
      if (act === "note-pin") { await api("PATCH", `/api/notes/${id}`, { pinned: n.pinned ? 0 : 1 }); return refresh(true); }
      if (act === "note-del") {
        await api("DELETE", `/api/notes/${id}`);
        showUndo("Note deleted", () => api("POST", `/api/notes/${id}/restore`));
        return refresh(true);
      }
    }
  });

  $("scroll").addEventListener("click", (e) => {
    const c = e.target.closest("[data-open-client]");
    if (c && window.M) { switchTab("clients"); M.openClient(Number(c.dataset.openClient)); }
  });

  // color dots have no data-act; handle separately
  $("scroll").addEventListener("click", async (e) => {
    const c = e.target.dataset && e.target.dataset.color;
    const noteEl = e.target.closest && e.target.closest(".note");
    if (c && noteEl && !e.target.closest("[data-act]")) {
      await api("PATCH", `/api/notes/${noteEl.dataset.note}`, { color: c });
      refresh(true);
    }
  });

  function editTitle(el, id) {
    if (el.isContentEditable) return;
    const before = el.textContent;
    el.contentEditable = "true"; el.focus();
    document.getSelection().selectAllChildren(el);
    const finish = async (save) => {
      el.contentEditable = "false";
      el.removeEventListener("keydown", onKey);
      const now = el.textContent.trim();
      if (save && now && now !== before) await api("PATCH", `/api/tasks/${id}`, { title: now });
      else el.textContent = before;
      refresh(true);
    };
    const onKey = (e) => {
      if (e.key === "Enter") { e.preventDefault(); el.blur(); }
      if (e.key === "Escape") { e.preventDefault(); finish(false); }
    };
    el.addEventListener("keydown", onKey);
    el.addEventListener("blur", () => finish(true), { once: true });
  }

  function editWhen(taskEl, t) {
    if (taskEl.querySelector(".when-edit")) return;
    const box = document.createElement("div");
    box.className = "when-edit";
    box.innerHTML = `<input placeholder="e.g. tomorrow 5pm, in 2 hours, every monday 9am"><button class="small ghost" data-x="clear" title="Remove time">${ic("x")}</button>`;
    const pv = document.createElement("div"); pv.className = "when-edit pv";
    taskEl.querySelector(".body").append(box, pv);
    const input = box.querySelector("input"); input.focus();
    let timer;
    input.addEventListener("input", () => {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        if (!input.value.trim()) { pv.textContent = ""; return; }
        const r = await api("POST", "/api/when", { text: input.value });
        pv.textContent = r.when ? `${whenLabel(r.when)}${r.repeat_label ? " · " + r.repeat_label : ""}` : "…can't read that time yet";
      }, 120);
    });
    input.addEventListener("keydown", async (e) => {
      if (e.key === "Escape") { box.remove(); pv.remove(); }
      if (e.key === "Enter") {
        try { await api("PATCH", `/api/tasks/${t.id}`, { when_text: input.value }); refresh(true); }
        catch (err) { pv.textContent = err.message; }
      }
    });
    box.querySelector('[data-x="clear"]').addEventListener("click", async () => {
      await api("PATCH", `/api/tasks/${t.id}`, { clear_when: true }); refresh(true);
    });
  }

  // ---------------------------------------------------------- note edits
  const noteTimers = {};
  $("scroll").addEventListener("input", (e) => {
    if (e.target.dataset.act !== "note-body") return;
    const ta = e.target; const id = ta.closest(".note").dataset.note;
    ta.style.height = "auto"; ta.style.height = ta.scrollHeight + "px";
    clearTimeout(noteTimers[id]);
    noteTimers[id] = setTimeout(() => api("PATCH", `/api/notes/${id}`, { body: ta.value }).catch(() => {}), 500);
  });
  $("scroll").addEventListener("focusout", (e) => {
    if (e.target.dataset && e.target.dataset.act === "note-body") {
      const id = e.target.closest(".note").dataset.note;
      clearTimeout(noteTimers[id]);
      api("PATCH", `/api/notes/${id}`, { body: e.target.value }).then(() => setTimeout(() => refresh(), 50)).catch(() => {});
    }
  });
  $("note-search").addEventListener("input", renderNotes);
  $("b-new-note").addEventListener("click", async () => {
    const n = await api("POST", "/api/notes", { body: "" });
    await refresh(true);
    const ta = document.querySelector(`[data-note="${n.id}"] textarea`); if (ta) ta.focus();
  });

  // -------------------------------------------------------------- capture
  const cap = $("cap");
  let pvTimer;
  function growCap() { cap.style.height = "auto"; cap.style.height = Math.min(cap.scrollHeight, 160) + "px"; }
  const aiOn = () => S && S.ai && S.ai.enabled && S.ai.available;
  const PREFIXED = /^\s*(note|n|idea|todo|task|t)\s*:/i;
  let aiTimer, aiPending = null, aiGuess = null, searchTimer;

  function showGuess(g, isAI) {
    const p = $("cap-preview");
    p.classList.remove("hidden", "warn", "ai");
    if (isAI) p.classList.add("ai");
    guessKind = g.kind;
    setKindButtons(g.kind);
    if (g.kind === "note") p.textContent = "Saves as a note";
    else if (g.kind === "task") p.textContent = `Task · ${g.title}`;
    else if (!g.when) { p.textContent = g.label || "Add a time"; p.classList.add("warn"); }
    else p.textContent = `${whenLabel(g.when)}${g.repeat_label ? " · " + g.repeat_label : ""} · ${g.title}`;
  }

  async function preview() {
    const text = cap.value;
    clearTimeout(aiTimer);
    if (!text.trim()) { setKindButtons(null); $("cap-preview").classList.add("hidden"); return; }
    if (text.trim().startsWith("/")) {
      setKindButtons(null);
      const p = $("cap-preview");
      p.classList.remove("hidden", "warn"); p.classList.add("ai");
      p.textContent = "Search by meaning. Results show below.";
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => M.search(text.trim().slice(1)), 350);
      return;
    }
    if (/^\s*lead\s*:/i.test(text)) {
      setKindButtons(null);
      const p = $("cap-preview");
      p.classList.remove("hidden", "warn", "ai");
      p.textContent = "Adds a lead to Clients (name, need, source, budget)";
      return;
    }
    if (text.trim().startsWith("?")) {
      setKindButtons(null);
      const p = $("cap-preview");
      p.classList.remove("hidden", "warn"); p.classList.add("ai");
      p.textContent = aiOn() ? "Ask Margin. Press Enter." : "Ask needs the local AI (Settings).";
      return;
    }
    const trimmed = text.trim();
    if (aiGuess && aiGuess.text === trimmed && (!kind || kind === aiGuess.g.kind)) return showGuess(aiGuess.g, true);
    const g = await api("POST", "/api/capture/preview", { text, force: kind });
    if (cap.value !== text) return;
    showGuess(g, false);
    if (aiOn() && !kind && !PREFIXED.test(trimmed) && !trimmed.includes("\n") && trimmed.length >= 4) {
      aiTimer = setTimeout(() => runAI(trimmed), 650);
    }
  }

  function runAI(text) {
    if (aiPending && aiPending.text === text) return aiPending.promise;
    const p = $("cap-preview");
    if (!p.querySelector(".thinking")) p.insertAdjacentHTML("beforeend", ' <span class="thinking"><span class="spin"></span>AI reading…</span>');
    const promise = api("POST", "/api/capture/ai", { text })
      .then((g) => {
        if (g) aiGuess = { text, g };
        if (cap.value.trim() === text && !kind) { if (g) showGuess(g, true); else preview(); }
        return g;
      })
      .catch(() => null)
      .finally(() => { if (aiPending && aiPending.text === text) aiPending = null; const t = p.querySelector(".thinking"); if (t) t.remove(); });
    aiPending = { text, promise };
    return promise;
  }

  function setKindButtons(k) {
    document.querySelectorAll("#kinds button").forEach((b) => b.classList.toggle("on", b.dataset.kind === k));
  }
  cap.addEventListener("input", () => { growCap(); clearTimeout(pvTimer); pvTimer = setTimeout(preview, 100); });
  cap.addEventListener("keydown", async (e) => {
    if (e.key === "Tab") {
      e.preventDefault();
      const order = ["note", "task", "reminder"];
      kind = order[(order.indexOf(kind || guessKind) + (e.shiftKey ? 2 : 1)) % 3];
      preview();
    } else if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      await save();
    } else if (e.key === "Escape") {
      if (cap.value) { cap.value = ""; kind = null; growCap(); preview(); }
      else collapse();
    }
  });
  $("kinds").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    kind = b.dataset.kind; preview(); cap.focus();
  });

  async function save() {
    const text = cap.value.trim(); if (!text) return;
    if (text.startsWith("?")) return doAsk(text);
    if (text.startsWith("/")) return M.search(text.slice(1));
    const forced = kind;
    // If the AI is still reading this exact text, give it a moment (max 4 s).
    if (aiPending && aiPending.text === text) {
      await Promise.race([aiPending.promise, new Promise((r) => setTimeout(r, 4000))]);
    }
    cap.value = ""; kind = null; growCap();  // clear at once so fast typing isn't lost
    try {
      const r = await api("POST", "/api/capture", { text, force: forced });
      aiGuess = null;
      preview();
      const label = { note: "Note saved", task: "Task added", reminder: "Reminder set", lead: "Lead added to Clients" }[r.kind];
      toastMsg(label + (r.kind === "reminder" ? " · " + whenLabel(r.item.remind_at) : ""));
      if (r.kind === "note" && tab === "today") switchTab("notes");
      if (r.kind !== "note" && tab === "notes") switchTab("today");
      if (r.kind === "lead") switchTab("clients");
      refresh(true);
    } catch (err) {
      if (!cap.value) { cap.value = text; kind = forced; growCap(); }
      const p = $("cap-preview"); p.textContent = err.message; p.classList.remove("hidden"); p.classList.add("warn");
    }
  }

  // ------------------------------------------------------------------ ask
  let lastAnswer = null;
  async function doAsk(text) {
    const q = text.replace(/^\s*\?+/, "").trim();
    if (!q) return;
    cap.value = ""; growCap(); preview();
    $("answer").classList.remove("hidden", "searching");
    $("answer-q").textContent = "You asked: " + q;
    const a = $("answer-a");
    a.classList.add("loading");
    a.innerHTML = '<span class="spin"></span>Thinking on your GPU…';
    $("answer-meta").textContent = "";
    try {
      const r = await api("POST", "/api/ask", { q });
      lastAnswer = r;
      a.classList.remove("loading");
      a.textContent = r.answer;
      $("answer-meta").textContent = r.ms ? `${(r.ms / 1000).toFixed(1)} s on your GPU` : "";
    } catch (err) {
      a.classList.remove("loading");
      a.textContent = err.message;
    }
  }
  $("b-answer-close").addEventListener("click", () => $("answer").classList.add("hidden"));
  $("b-answer-copy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("answer-a").textContent); toastMsg("Copied"); } catch { toastMsg("Couldn't copy"); }
  });
  $("b-answer-note").addEventListener("click", async () => {
    if (!lastAnswer) return;
    await api("POST", "/api/notes", { body: `Q: ${lastAnswer.question}\n\n${lastAnswer.answer}`, color: "purple" });
    toastMsg("Saved as a note"); refresh(true);
  });

  // ----------------------------------------------------------------- tabs
  function switchTab(name) {
    tab = name;
    document.querySelectorAll("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === name));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== "v-" + name));
    autosize($("v-" + name));
    if (name === "day") loadDay();
    const mod = window.M && M.tabs[name];
    if (mod) mod.show();
  }
  $("tabs").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) switchTab(b.dataset.tab); });

  // ------------------------------------------------------------ pad modes
  // The window itself belongs to the Tauri shell; in a plain browser (dev) these are no-ops.
  const TAURI = window.__TAURI__ && window.__TAURI__.core;
  async function setMode(mode) {
    try {
      if (TAURI) await TAURI.invoke("set_mode", { mode });  // in a plain browser only the layout changes
      document.body.dataset.mode = mode;
    } catch (e) { /* browser preview */ }
  }
  async function focusPad(capture) {
    if (TAURI) { try { await TAURI.invoke("focus_pad", { capture }); return; } catch (e) { /* fall through */ } }
    await setMode("peek");
    if (capture) focusCapture();
  }
  // Where the pad goes when it closes: the island, or just a thin line when island auto-hide is on.
  const autoHide = () => document.documentElement.dataset.placement === "top" && !!(S && S.settings && S.settings.island_autohide);
  const closedMode = () => (autoHide() ? "tucked" : "strip");
  function collapse() {
    if (document.body.dataset.mode === "peek") setMode(closedMode());
  }
  $("b-collapse").addEventListener("click", () => setMode(closedMode()));
  $("b-pin").addEventListener("click", () => setMode(document.body.dataset.mode === "docked" ? "peek" : "docked"));
  $("s-open").addEventListener("click", () => { hoverOpened = false; setMode("peek"); });
  $("s-capture").addEventListener("click", (e) => { e.stopPropagation(); hoverOpened = false; setMode("peek").then(() => focusCapture()); });
  $("strip").addEventListener("click", () => { hoverOpened = false; setMode("peek"); });

  // The pad opens only when you click (or press the shortcut). Hovering never opens it.
  // With auto-hide, touching the top edge brings the island back, and it tucks away again when you move off.
  let tuckTimer;
  $("island").addEventListener("mouseenter", () => {
    clearTimeout(tuckTimer);
    if (document.body.dataset.mode === "tucked") setMode("strip");
  });
  $("island").addEventListener("mouseleave", () => {
    if (!autoHide() || document.body.dataset.mode !== "strip") return;
    tuckTimer = setTimeout(() => { if (document.body.dataset.mode === "strip") setMode("tucked"); }, 900);
  });
  $("island").addEventListener("click", () => { clearTimeout(tuckTimer); hoverOpened = false; focusPad(false); });
  document.addEventListener("mouseleave", () => {
    if (!hoverOpened || document.body.dataset.mode !== "peek") return;
    leaveTimer = setTimeout(() => {
      const busy = cap.value.trim() || document.activeElement !== document.body || !$("settings").classList.contains("hidden");
      if (!busy) { hoverOpened = false; setMode(closedMode()); }
    }, 900);
  });
  document.addEventListener("mouseenter", () => clearTimeout(leaveTimer));
  window.addEventListener("blur", () => {
    setTimeout(() => {
      if (document.body.dataset.mode === "peek" && !cap.value.trim() && $("settings").classList.contains("hidden")) setMode(closedMode());
    }, 200);
  });
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && document.activeElement !== cap) {
      if (!$("settings").classList.contains("hidden")) $("settings").classList.add("hidden");
      else collapse();
    }
  });

  function focusCapture() {
    hoverOpened = false;
    setTimeout(() => { cap.focus(); cap.select(); }, 60);
  }

  // ------------------------------------------------------------- timeline
  let dayOffset = 0;
  let explained = null, explainBusy = false;
  function explainHTML(d) {
    if (!d.blocks.length) return "";
    if (explainBusy) return `<div class="explain"><span class="spin"></span>Reading your day on the GPU… (about half a minute)</div>`;
    if (!explained) {
      return aiOn() ? `<div class="ai-row"><button class="small primary" data-day="explain">${ic("sparkles")} Explain my day</button><span class="muted tiny">Turns this list into the tasks you worked on.</span></div>` : "";
    }
    const r = explained.result;
    const cats = (r.by_category || []).map(([c, m]) => `<span class="chip ${c.replace(/ /g, "-")}">${esc(c)} ${dur(m * 60)}</span>`).join("");
    const sess = r.sessions.slice().reverse().map((x) => `
      <div class="sess"><span class="tm">${esc(x.start)}–${esc(x.end)}</span><span class="lb">${esc(x.label)}</span><span class="mn">${dur(x.minutes * 60)}</span>
      <span></span><span><span class="chip ${x.category.replace(/ /g, "-")}">${esc(x.category)}</span></span><span></span></div>`).join("");
    const from = [r.commits ? `${r.commits} commit${r.commits === 1 ? "" : "s"}` : "", r.github ? `${r.github} GitHub item${r.github === 1 ? "" : "s"}` : ""].filter(Boolean).join(" and ");
    const stand = r.standup.length ? `<div class="group" style="margin:10px 0 0"><h4>Standup / client update <button class="small ghost" data-day="copy-standup" style="float:right">Copy</button></h4><ul class="standup">${r.standup.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>${from ? `<div class="muted tiny">Includes ${from}.</div>` : ""}</div>` : "";
    const shipped = (r.shipped || []).length ? `<div class="group" style="margin:10px 0 0"><h4>Shipped</h4>${r.shipped.map((g) => `<div class="ship"><b>${esc(g.client)}</b><ul class="standup">${g.items.map((x) => `<li>${esc(x)}</li>`).join("")}</ul></div>`).join("")}</div>` : "";
    return `<div class="explain">
      <div class="group" style="margin:0"><h4>What you worked on ${explained.stale ? '<button class="small ghost" data-day="explain" style="float:right">Update</button>' : ""}</h4></div>
      <p class="sum">${esc(r.summary)}</p>
      <div class="cats">${cats}</div>
      ${sess}
      ${stand}${shipped}
    </div>`;
  }
  let dayBusy = false;
  function isoDay(offset) {
    const d = new Date(); d.setDate(d.getDate() + offset);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  }
  async function loadDay() {
    if (dayBusy) return;
    dayBusy = true;
    try {
      const day = isoDay(dayOffset);
      const [d, ex] = await Promise.all([
        api("GET", "/api/activity?day=" + day),
        api("GET", "/api/activity/explain?day=" + day).catch(() => null),
      ]);
      if (!explainBusy) explained = ex;
      renderDay(d);
    }
    catch (e) { setHTML($("v-day"), `<div class="empty"><b>Timeline unavailable.</b>${esc(e.message)}</div>`); }
    finally { dayBusy = false; }
  }
  function renderDay(d) {
    const a = S.activity;
    const now = Date.now() / 1000;
    const dateLabel = dayOffset === 0 ? "Today" : dayOffset === -1 ? "Yesterday"
      : new Date(d.day + "T12:00:00").toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "short" });
    const state = !a.enabled ? ["off", "Recording is off"] : a.paused_until ? ["paused", `Paused until ${clock(new Date(a.paused_until * 1000))}`] : ["", "Recording"];
    const controls = !a.enabled
      ? `<button class="small" data-day="enable">Turn on</button>`
      : a.paused_until
        ? `<button class="small" data-day="resume">Resume</button>`
        : `<button class="small ghost" data-day="pause" data-min="30">${ic("pause")}30m</button><button class="small ghost" data-day="forget">${ic("trash")}Last 15m</button>`;
    let html = `
      <div class="day-nav">
        <button data-day="prev" title="Previous day">${ic("left")}</button>
        <span class="d">${esc(dateLabel)}</span>
        <button data-day="next" title="Next day" ${dayOffset >= 0 ? "disabled" : ""}>${ic("right")}</button>
      </div>
      <div class="track-row"><span class="live ${state[0]}"></span>${esc(state[1])}<span class="sp"></span>${controls}</div>
      <div class="stats">
        <div class="stat"><div class="v">${dur(d.active_secs)}</div><div class="k">active</div></div>
        <div class="stat"><div class="v">${d.first ? clock(new Date(d.first * 1000)) : "–"}</div><div class="k">started</div></div>
        <div class="stat"><div class="v">${dur(d.away_secs)}</div><div class="k">away</div></div>
      </div>`;
    if (d.apps.length) {
      const max = d.apps[0].secs || 1;
      html += `<div class="group"><h4>Where your time went</h4><div class="apps">${d.apps.map((x) => `
        <div class="app-row"><span>${esc(x.app)}</span><span class="t">${dur(x.secs)}</span><div class="bar"><i style="width:${Math.max(2, (x.secs / max) * 100).toFixed(1)}%"></i></div></div>`).join("")}</div></div>`;
    }
    if ((d.meetings || []).length) {
      html += `<div class="group"><h4>Meetings</h4>${d.meetings.map((m) => `<div class="meet"><span class="r">${clock(new Date(m.start * 1000))} – ${clock(new Date(m.end * 1000))}</span>
        <span class="mt">${esc(m.title)}</span>${m.client ? `<span class="own-chip on">${ic("briefcase", "sm")}${esc(m.client)}</span>` : ""}</div>`).join("")}</div>`;
    }
    const v = S.voice || {};
    if (d.is_today && v.ready && !v.meeting) {
      html += `<div class="row gap" style="margin:4px 0 10px"><button class="small" data-day="rec-call">${ic("rec")}Record a call</button><span class="muted tiny">Notes, decisions and your action items as tasks.</span></div>`;
    }
    if ((d.notes_meetings || []).length) {
      html += `<div class="group"><h4>Meeting notes</h4>${d.notes_meetings.map((n) => `<div class="card" data-day="meeting" data-id="${n.id}">
        <div class="t"><span>${esc(n.title || "Call")} <span class="muted">· ${clock(new Date(n.start_ts * 1000))} · ${n.minutes} min</span></span>${n.client ? `<span class="stage-chip won">${esc(n.client)}</span>` : ""}</div>
        <div class="m">${n.status === "done" ? esc((n.summary || n.error || "Transcript ready").slice(0, 140)) : n.status === "failed" ? `<span class="warn">${esc(n.error)}</span>` : `<span><span class="spin"></span>${n.status === "summarizing" ? "Writing the notes…" : "Transcribing…"}</span>`}</div></div>`).join("")}</div>`;
    }
    html += explainHTML(d);
    const blocks = d.blocks.slice().reverse();
    dayBlocks = blocks;
    if (blocks.length) {
      html += `<div class="group"><h4>What you did${d.is_today ? " (latest first)" : ""}</h4><div class="tl">${blocks.map((b, i) => {
        const live = d.is_today && i === 0 && b.kind === "active" && now - b.end < 30;
        const name = b.kind === "off" ? "PC off or asleep" : b.kind === "away" ? (b.titles[0] === "Locked" ? "Locked" : "Away") : b.app;
        const titles = b.kind === "active" ? b.titles.filter((t) => t && t !== b.app).map((t) => `<div class="ti" title="${esc(t)}">${esc(t)}</div>`).join("") : "";
        const also = b.also.length ? `<div class="also">+ quick looks at ${esc(b.also.join(", "))}</div>` : "";
        const owner = b.kind === "active" ? `<div class="owner"><button class="own-chip ${b.client ? "on" : ""}" data-day="whose" data-i="${i}"
          title="Whose time was this?">${b.client ? ic("briefcase", "sm") + esc(b.client) : "Whose time?"}</button></div><div class="whose" id="whose-${i}"></div>` : "";
        return `<div class="blk ${b.kind} ${live ? "now" : ""}">
          <div class="h"><span class="a">${esc(name)}</span><span class="r">${clock(new Date(b.start * 1000))} – ${live ? "now" : clock(new Date(b.end * 1000))} · ${dur(b.secs)}</span></div>
          ${titles}${also}${owner}</div>`;
      }).join("")}</div></div>`;
    } else {
      html += `<div class="empty"><b>${dayOffset === 0 ? "Nothing recorded yet today." : "Nothing recorded this day."}</b>${dayOffset === 0 ? "Keep working. Your day fills in here as you go." : ""}</div>`;
    }
    setHTML($("v-day"), html);
  }
  let dayBlocks = [];
  async function showWhose(i) {
    const blk = dayBlocks[i], box = $("whose-" + i);
    if (box.innerHTML) { box.innerHTML = ""; return; }
    const list = (await api("GET", "/api/clients")).clients.filter((c) => c.stage === "won");
    box.innerHTML = `<div class="form whose-f">
      <select data-w="client">${list.map((c) => `<option value="${c.id}" ${c.id === blk.client_id ? "selected" : ""}>${esc(c.company || c.name)}${c.is_job ? " (job)" : ""}</option>`).join("")}
        <option value="none">Not client work</option>${blk.client_id ? "" : '<option value="" selected disabled>Whose time was it?</option>'}</select>
      <label class="row" style="margin:0;gap:6px"><input type="checkbox" data-w="learn" checked style="width:auto">Next time too, for ${esc(blk.app)} windows with</label>
      <input data-w="words" value="${esc(blk.suggest || "")}" placeholder="words in the window title, comma separated">
      <div class="row gap"><button class="small primary" data-day="whose-save" data-i="${i}">Save</button><span class="muted tiny">Changes this stretch now; the rule counts the same windows on later days.</span></div></div>`;
  }
  $("v-day").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-day]"); if (!b) return;
    const act = b.dataset.day;
    if (act === "whose") return showWhose(Number(b.dataset.i));
    if (act === "rec-call") {
      try { await api("POST", "/api/meeting/start", {}); } catch (err) { return toastMsg(err.message); }
      return refresh(true);
    }
    if (act === "meeting") return M.openMeeting(Number(b.dataset.id));
    if (act === "whose-save") {
      const i = Number(b.dataset.i), blk = dayBlocks[i], box = $("whose-" + i);
      const learn = box.querySelector('[data-w="learn"]').checked;
      if (!box.querySelector('[data-w="client"]').value) return toastMsg("Pick a client or job first");
      try {
        await api("POST", "/api/activity/assign", { start: blk.start, end: blk.end, client_id: box.querySelector('[data-w="client"]').value,
          words: learn ? box.querySelector('[data-w="words"]').value : "", exe: blk.exe });
        toastMsg(learn ? "Saved · Margin will count these windows the same way" : "Saved for this stretch");
      } catch (err) { return toastMsg(err.message); }
      return loadDay();
    }
    if (act === "prev") { dayOffset -= 1; explained = null; return loadDay(); }
    if (act === "next") { dayOffset = Math.min(0, dayOffset + 1); explained = null; return loadDay(); }
    if (act === "copy-standup") {
      const res = explained.result;
      const text = res.standup.map((x) => "- " + x).join("\n") + ((res.shipped || []).length
        ? "\n\nShipped\n" + res.shipped.map((g) => g.client + "\n" + g.items.map((x) => "  - " + x).join("\n")).join("\n") : "");
      try { await navigator.clipboard.writeText(text); toastMsg("Standup copied"); } catch { toastMsg("Couldn't copy"); }
      return;
    }
    if (act === "explain") {
      explainBusy = true; loadDay();
      try { explained = await api("POST", "/api/activity/explain", { day: isoDay(dayOffset) }); }
      catch (err) { toastMsg(err.message); }
      explainBusy = false;
      return loadDay();
    }
    if (act === "pause") await api("POST", "/api/activity/pause", { minutes: Number(b.dataset.min) });
    if (act === "resume") await api("POST", "/api/activity/pause", { minutes: 0 });
    if (act === "enable") await api("POST", "/api/settings", { tracking_enabled: true });
    if (act === "forget") {
      if (!confirm("Delete the last 15 minutes of your activity timeline? This can't be undone.")) return;
      await api("POST", "/api/activity/forget", { minutes: 15 });
      toastMsg("Forgot the last 15 minutes");
    }
    refresh();
  });

  // ---------------------------------------------------------------- glass
  // On/off and Clear..Tinted, like iOS 26.1. The page's own see-through layer and Windows' blur behind the
  // window both follow the slider; dragging previews live, letting go saves.
  let glassSent = "";
  function applyGlass(on, level, push = true) {
    const live = !!TAURI || new URLSearchParams(location.search).get("glass") === "1";  // a plain browser has no blur behind
    document.documentElement.classList.toggle("glass", !!on && live);
    document.documentElement.style.setProperty("--glass-a", (0.32 + 0.62 * Math.max(0, Math.min(100, level)) / 100).toFixed(3));
    const key = `${on}|${level}`;
    if (push && TAURI && key !== glassSent) { glassSent = key; TAURI.invoke("set_glass", { on: !!on, level: Math.round(level) }).catch(() => {}); }
  }

  // ---------------------------------------------------------------- theme
  const darkMQ = matchMedia("(prefers-color-scheme: dark)");
  let themePref = localStorage.getItem("margin-theme") || "system";
  function applyTheme(pref, save) {
    themePref = pref;
    const dark = pref === "dark" || (pref === "system" && darkMQ.matches);
    document.documentElement.dataset.theme = dark ? "dark" : "light";
    localStorage.setItem("margin-theme", pref);
    if (TAURI) TAURI.invoke("set_theme", { dark }).catch(() => {});  // glass tint follows the theme
    const next = { system: "Light", light: "Dark", dark: "System" }[pref];
    $("b-theme").innerHTML = ic(pref === "system" ? "monitor" : pref === "light" ? "sun" : "moon");
    $("b-theme").title = `Theme: ${pref[0].toUpperCase() + pref.slice(1)} (click for ${next})`;
    document.querySelectorAll("#st-theme button").forEach((b) => b.classList.toggle("on", b.dataset.themePref === pref));
    if (save) api("POST", "/api/settings", { theme: pref }).catch(() => {});
  }
  darkMQ.addEventListener("change", () => { if (themePref === "system") applyTheme("system", false); });
  $("b-theme").addEventListener("click", () => applyTheme({ system: "light", light: "dark", dark: "system" }[themePref], true));
  $("st-theme").addEventListener("click", (e) => { const b = e.target.closest("[data-theme-pref]"); if (b) applyTheme(b.dataset.themePref, true); });
  applyTheme(themePref, false);

  // ------------------------------------------------------------- settings
  async function loadProfile() {
    const p = await api("GET", "/api/profile");
    for (const k of ["name", "email", "address", "currency", "payment", "about", "target_rate", "home_currency"]) $("pf-" + k).value = p[k] || "";
  }
  $("b-profile").addEventListener("click", async () => {
    const body = {};
    for (const k of ["name", "email", "address", "currency", "payment", "about", "target_rate", "home_currency"]) body[k] = $("pf-" + k).value;
    await api("POST", "/api/profile", body); toastMsg("Business details saved");
  });
  function renderSettings() {
    const st = S.settings;
    $("st-topic").textContent = st.ntfy_topic;
    $("st-phone").checked = st.phone_enabled;
    $("st-hide").checked = st.phone_hide_text;
    $("st-track").checked = st.tracking_enabled;
    if (document.activeElement !== $("st-work-start")) $("st-work-start").value = st.work_start || "09:00";
    $("st-glass").checked = st.glass !== false;
    $("st-glass-more").classList.toggle("hidden", st.glass === false);
    if (document.activeElement !== $("st-glass-level")) $("st-glass-level").value = st.glass_intensity ?? 55;
    applyGlass(st.glass !== false, st.glass_intensity ?? 55);
    if (document.activeElement !== $("st-distract")) $("st-distract").value = st.distractions || "";
    if (document.activeElement !== $("st-work-end")) $("st-work-end").value = st.work_end || "18:00";
    $("st-inbox").checked = !!st.inbox_enabled;
    $("st-inbox-more").classList.toggle("hidden", !st.inbox_enabled);
    $("st-inbox-url").textContent = st.inbox_topic ? `${(st.ntfy_server || "https://ntfy.sh").replace(/\/$/, "")}/${st.inbox_topic}` : "";
    if (document.activeElement !== $("st-git-roots")) $("st-git-roots").value = (st.git_roots || []).join("\n");
    $("st-cal-status").textContent = st.calendar_count
      ? `${st.calendar_count} calendar${st.calendar_count === 1 ? "" : "s"} connected` + (st.calendar_synced ? ` · last read ${ago(st.calendar_synced)}` : "") + (st.calendar_error ? ` · problem: ${st.calendar_error}` : "")
      : "No calendar connected.";
    $("b-cal-sync").classList.toggle("hidden", !st.calendar_count);
    $("b-cal-clear").classList.toggle("hidden", !st.calendar_count);
    $("st-git-status").textContent = st.git_available ? "" : "Git isn't installed, so no commits can be read.";
    $("st-github").checked = !!st.github_enabled;
    $("st-github-more").classList.toggle("hidden", !st.github_enabled);
    $("st-gh-status").textContent = st.github_token_set ? "Using your saved token."
      : st.gh_available ? "Using the GitHub CLI (gh). Make sure you've run: gh auth login" : "Install the GitHub CLI and sign in, or save a token below.";
    $("st-ai").checked = st.ai_enabled;
    document.querySelectorAll("#st-placement button").forEach((x) => x.classList.toggle("on", x.dataset.placement === (st.placement || "top")));
    $("st-autohide").checked = !!st.island_autohide;
    $("st-autohide-row").classList.toggle("hidden", (st.placement || "top") !== "top");
    if (document.activeElement !== $("st-ai-model")) $("st-ai-model").value = st.ai_model || "";
    const ai = S.ai;
    $("st-ai-status").textContent = !st.ai_enabled ? "Off" : ai.available
      ? `Ready · ${ai.model}${ai.loaded ? ` · loaded on GPU (${(ai.loaded.vram_mb / 1024).toFixed(1)} GB VRAM)` : " · not in GPU memory right now"}${ai.last_ms ? ` · last answer ${(ai.last_ms / 1000).toFixed(1)} s` : ""}`
      : `Not ready: ${ai.reason || "unknown"}. Run scripts\\install-ai.ps1`;
    if (document.activeElement !== $("st-backup-dir")) $("st-backup-dir").value = st.backup_dir;
    $("st-backup-last").textContent = S.backup.last_day ? `Last backup: ${S.backup.last_day} · ${S.backup.last_path}` : "No backup yet.";
    const off = !!S.backup.offsite_dir;
    $("st-offsite-off").classList.toggle("hidden", off);
    $("st-offsite-on").classList.toggle("hidden", !off);
    $("st-offsite-info").textContent = off ? `On · ${S.backup.offsite_dir}` + (S.backup.offsite_last ? ` · last copy ${S.backup.offsite_last}` : "")
      + (S.backup.offsite_error ? ` · last problem: ${S.backup.offsite_error}` : "") : "";
    $("st-restore-info").textContent = S.backup.restore_pending
      ? "A restore is ready. Quit Margin from the tray icon and open it again to finish."
      : "Bring back everything from an earlier copy. Your current data is kept aside, not deleted.";
    $("st-hotkey").textContent = S.hotkey.replace(/\b\w/g, (c) => c.toUpperCase());
    $("st-data").textContent = S.data_dir;
    const ps = S.phone_status;
    $("st-phone-status").textContent = !st.phone_enabled ? "Off" : ps.ok === true ? `Connected · ${ps.scheduled} scheduled` : ps.ok === false ? "Offline, will retry" : "";
  }
  async function loadShellInfo() {
    if (!TAURI) return;
    document.querySelectorAll(".shell-only").forEach((el) => el.classList.remove("hidden"));
    try {
      $("st-autostart").checked = await TAURI.invoke("get_autostart");
      const info = await TAURI.invoke("app_info");
      $("st-version").textContent = `Margin ${info.version}${info.installed ? "" : " (running from source)"}`;
    } catch (e) { /* older shell */ }
  }
  $("st-autohide").addEventListener("change", async (e) => {
    const on = e.target.checked;
    S.settings.island_autohide = on;
    await api("POST", "/api/settings", { island_autohide: on }).catch(() => {});
    const m = document.body.dataset.mode;
    if (on && m === "strip") setMode("tucked");
    if (!on && m === "tucked") setMode("strip");
    toastMsg(on ? "The island hides until your mouse touches the top edge" : "The island stays visible");
  });
  $("st-placement").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-placement]"); if (!b) return;
    const placement = b.dataset.placement;
    document.querySelectorAll("#st-placement button").forEach((x) => x.classList.toggle("on", x === b));
    document.documentElement.dataset.placement = placement;
    await api("POST", "/api/settings", { placement }).catch(() => {});
    if (TAURI) { try { await TAURI.invoke("set_placement", { placement }); } catch (err) { toastMsg(String(err)); } }
    refresh(true);
  });
  $("st-autostart").addEventListener("change", async (e) => {
    try { e.target.checked = await TAURI.invoke("set_autostart", { on: e.target.checked }); toastMsg(e.target.checked ? "Starts with Windows" : "Won't start with Windows"); }
    catch (err) { toastMsg(String(err)); }
  });
  $("b-settings").addEventListener("click", () => { $("settings").classList.remove("hidden"); renderSettings(); loadProfile().catch(() => {}); loadShellInfo(); });
  $("b-settings-close").addEventListener("click", () => $("settings").classList.add("hidden"));
  $("st-phone").addEventListener("change", (e) => api("POST", "/api/settings", { phone_enabled: e.target.checked }).then(() => refresh()));
  $("st-hide").addEventListener("change", (e) => api("POST", "/api/settings", { phone_hide_text: e.target.checked }).then(() => refresh()));
  $("st-track").addEventListener("change", (e) => api("POST", "/api/settings", { tracking_enabled: e.target.checked }).then(() => refresh()));
  $("st-glass").addEventListener("change", async (e) => {
    applyGlass(e.target.checked, Number($("st-glass-level").value));
    await api("POST", "/api/settings", { glass: e.target.checked }); refresh();
  });
  $("st-glass-level").addEventListener("input", (e) => applyGlass(true, Number(e.target.value)));
  $("st-glass-level").addEventListener("change", (e) => api("POST", "/api/settings", { glass_intensity: Number(e.target.value) }).then(() => refresh()));
  $("b-distract-save").addEventListener("click", async () => {
    await api("POST", "/api/settings", { distractions: $("st-distract").value }); toastMsg("Distractions saved"); refresh();
  });
  $("b-work-save").addEventListener("click", async () => {
    await api("POST", "/api/settings", { work_start: $("st-work-start").value, work_end: $("st-work-end").value }); toastMsg("Work day saved"); refresh();
  });
  $("st-inbox").addEventListener("change", (e) => api("POST", "/api/inbox", { enabled: e.target.checked }).then(() => refresh()));
  $("b-copy-inbox").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText($("st-inbox-url").textContent); toastMsg("Link copied"); } catch { toastMsg("Couldn't copy"); }
  });
  $("b-inbox-check").addEventListener("click", async () => {
    const r = await api("POST", "/api/inbox/check"); toastMsg(r.captured ? `Added ${r.captured} from your phone` : "Nothing new from your phone"); refresh(true);
  });
  $("b-inbox-new").addEventListener("click", async () => {
    await api("POST", "/api/inbox", { new_topic: true }); toastMsg("New link made. Add the new one to your phone."); refresh();
  });
  $("b-cal-save").addEventListener("click", async () => {
    const v = $("st-cal-urls").value.trim(); if (!v) return toastMsg("Paste the secret iCal address first");
    await api("POST", "/api/settings", { calendar_urls: v }); $("st-cal-urls").value = "";
    try { const r = await api("POST", "/api/calendar/sync"); toastMsg(r.errors.length ? r.errors[0] : `Calendar connected · ${r.events} meetings read`); }
    catch (e) { toastMsg(e.message); }
    refresh();
  });
  $("b-cal-sync").addEventListener("click", async () => {
    try { const r = await api("POST", "/api/calendar/sync"); toastMsg(r.errors.length ? r.errors[0] : `${r.events} meetings read`); } catch (e) { toastMsg(e.message); }
    refresh();
  });
  $("b-cal-clear").addEventListener("click", async () => { await api("POST", "/api/settings", { calendar_urls: [] }); toastMsg("Calendars disconnected"); refresh(); });
  $("b-git-save").addEventListener("click", async () => {
    await api("POST", "/api/settings", { git_roots: $("st-git-roots").value }); toastMsg("Folders saved"); refresh();
  });
  $("st-github").addEventListener("change", (e) => api("POST", "/api/settings", { github_enabled: e.target.checked }).then(() => refresh()));
  $("b-gh-token").addEventListener("click", async () => {
    const t = $("st-gh-token").value.trim(); if (!t) return toastMsg("Paste a token first");
    await api("POST", "/api/settings", { github_token: t }); $("st-gh-token").value = ""; toastMsg("Token saved on this PC"); refresh();
  });
  $("b-gh-clear").addEventListener("click", async () => { await api("POST", "/api/settings", { github_token: "" }); toastMsg("Token removed"); refresh(); });
  $("st-ai").addEventListener("change", (e) => api("POST", "/api/settings", { ai_enabled: e.target.checked }).then(() => refresh()));
  $("b-ai-model").addEventListener("click", async () => { await api("POST", "/api/settings", { ai_model: $("st-ai-model").value.trim() }); toastMsg("Model saved"); refresh(); });
  $("b-ai-unload").addEventListener("click", async () => {
    try { await api("POST", "/api/ai/unload"); toastMsg("GPU memory freed"); } catch (e) { toastMsg(e.message); }
    refresh();
  });
  $("b-copy-topic").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(S.settings.ntfy_topic); toastMsg("Topic copied"); }
    catch { document.getSelection().selectAllChildren($("st-topic")); toastMsg("Press Ctrl+C to copy"); }
  });
  $("b-test").addEventListener("click", async () => {
    $("st-phone-status").textContent = "Sending…";
    try { await api("POST", "/api/phone/test"); $("st-phone-status").textContent = "Sent. Check your phone."; }
    catch (e) { $("st-phone-status").textContent = e.message; }
  });
  $("b-new-topic").addEventListener("click", async () => {
    await api("POST", "/api/settings", { new_topic: true });
    await refresh(); toastMsg("New topic made. Subscribe to it in the ntfy app.");
  });
  $("b-offsite-on").addEventListener("click", async () => {
    const p1 = $("st-offsite-pass").value, p2 = $("st-offsite-pass2").value;
    if (p1 !== p2) return toastMsg("The passphrases don't match");
    const b = $("b-offsite-on"); b.innerHTML = '<span class="spin"></span>Encrypting the first copy…';
    try {
      const r = await api("POST", "/api/backup/offsite", { folder: $("st-offsite-dir").value, passphrase: p1 });
      $("st-offsite-pass").value = $("st-offsite-pass2").value = "";
      toastMsg("Encrypted copy saved: " + r.path.split("\\").pop());
    } catch (e) { toastMsg(e.message); }
    b.textContent = "Turn on"; refresh();
  });
  $("b-offsite-now").addEventListener("click", async () => {
    try { const r = await api("POST", "/api/backup/offsite/now"); toastMsg("Encrypted copy saved: " + r.path.split("\\").pop()); }
    catch (e) { toastMsg(e.message); }
    refresh();
  });
  $("b-offsite-off").addEventListener("click", async () => {
    await api("POST", "/api/backup/offsite/off"); toastMsg("Encrypted copy turned off (copies already made stay where they are)"); refresh();
  });
  $("b-restore").addEventListener("click", () => M.openRestore());

  $("b-backup-save").addEventListener("click", async () => {
    await api("POST", "/api/settings", { backup_dir: $("st-backup-dir").value }); toastMsg("Backup folder saved"); refresh();
  });
  $("b-backup").addEventListener("click", async () => {
    try { const r = await api("POST", "/api/backup/now"); toastMsg("Backed up to " + r.path); refresh(); }
    catch (e) { toastMsg("Backup failed: " + e.message); }
  });
  $("b-import").addEventListener("click", async () => {
    try {
      const r = await api("POST", "/api/import/text", { text: $("st-import").value });
      $("st-import").value = ""; $("st-import-msg").textContent = `Imported ${r.imported} notes`; refresh(true);
    } catch (e) { $("st-import-msg").textContent = e.message; }
  });
  $("b-data").addEventListener("click", () => (TAURI ? TAURI.invoke("open_data") : api("POST", "/api/open_data")));

  // --------------------------------------------------------------- footer
  function renderFooter() {
    const ai = S.ai;
    $("f-ai").className = "dot " + (!ai.enabled ? "" : ai.available ? "ok" : "err");
    $("f-ai").title = ai.available ? `Local AI ready (${ai.model})` : `Local AI: ${ai.reason || "off"}`;
    $("f-ai-text").textContent = !ai.enabled ? "AI off ·" : ai.available ? (ai.busy && ai.busy.length ? "AI working… ·" : "AI ·") : "AI not ready ·";
    const st = S.settings; const ps = S.phone_status;
    const dot = $("f-phone");
    dot.className = "dot " + (!st.phone_enabled ? "" : ps.ok === true ? "ok" : ps.ok === false ? "err" : "");
    const phone = !st.phone_enabled ? "Phone push off" : ps.ok === false ? "Phone offline, retrying" : `Phone: ${ps.scheduled} scheduled`;
    $("f-text").textContent = `${phone} · ${S.hotkey.replace(/\b\w/g, (c) => c.toUpperCase())} to capture`;
  }

  // ------------------------------------------------------- snack + undo
  let snackTimer;
  function toastMsg(text) {
    undo = null; $("snack-undo").classList.add("hidden");
    $("snack-text").textContent = text; $("snack").classList.remove("hidden");
    clearTimeout(snackTimer); snackTimer = setTimeout(() => $("snack").classList.add("hidden"), 2600);
  }
  function showUndo(text, fn) {
    undo = fn; $("snack-undo").classList.remove("hidden");
    $("snack-text").textContent = text; $("snack").classList.remove("hidden");
    clearTimeout(snackTimer); snackTimer = setTimeout(() => { $("snack").classList.add("hidden"); undo = null; }, 6000);
  }
  $("snack-undo").addEventListener("click", async () => {
    if (undo) { await undo(); undo = null; $("snack").classList.add("hidden"); refresh(true); }
  });

  // ------------------------------------------------------------ exports
  window.M = Object.assign(window.M || { tabs: {} }, {
    api, esc, dur, clock, whenLabel, ago, setHTML, toastMsg, showUndo, refresh, switchTab, aiOn, startFocus,
    state: () => S, pad2,
  });
  window.margin = {
    refresh,
    focusCapture,
    voiceKey(on) { voiceToggle(!!on, true); },
    onMode(mode) {
      document.body.dataset.mode = mode;
      if (mode === "peek" || mode === "docked") api("POST", "/api/ai/warm").catch(() => {});  // load the model while you type
    },
  };

  // Live events from the core: reminders going off, toast clicks, etc.
  function listen() {
    const es = new EventSource("/api/events?t=" + encodeURIComponent(window.MARGIN_TOKEN));
    es.onmessage = (m) => {
      let ev; try { ev = JSON.parse(m.data); } catch { return; }
      if (ev.type === "refresh") refresh(true);
      else if (ev.type === "open") focusPad(false).then(() => refresh(true));
      else if (ev.type === "capture") focusPad(true);
      else if (ev.type === "mode") {
        if (ev.mode === "peek" && document.body.dataset.mode === "docked") return;
        setMode(ev.mode === "strip" ? closedMode() : ev.mode);
      }
      else if (ev.type === "toggle") setMode(document.body.dataset.mode === "hidden" ? "strip" : "hidden");
    };
  }
  listen();
  // Pick up the window's current mode after (re)loading the page.
  if (TAURI) TAURI.invoke("get_mode").then((m) => { document.body.dataset.mode = m; }).catch(() => {});

  refresh(true);
  // Re-measure note heights once fonts are in and whenever the pad changes width.
  const remeasure = () => document.querySelectorAll(".view:not(.hidden)").forEach(autosize);
  if (document.fonts) document.fonts.ready.then(remeasure);
  window.addEventListener("resize", remeasure);
  setInterval(() => refresh(), 5000);
  setInterval(renderClock, 15000);
})();
