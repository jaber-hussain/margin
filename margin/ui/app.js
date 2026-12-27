/* Margin pad UI. Plain JS, talks to the local Python API. */
(() => {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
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
  let writing = 0;
  async function api(method, path, body) {
    if (method === "GET") return request(method, path, body);
    writing++;
    try { return await request(method, path, body); }
    finally { writing--; }
  }
  async function request(method, path, body) {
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
  /** "2026-12-17" for today plus `offset` days. */
  function isoDay(offset) {
    const d = new Date(); d.setDate(d.getDate() + offset);
    return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
  }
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
  const padOpen = () => ["peek", "docked"].includes(document.body.dataset.mode);
  let revision = 0, polling = false;
  async function poll() {
    if (polling || document.body.dataset.mode === "hidden") return;
    polling = true;
    try {
      if (!S || padOpen()) return await refresh(false, true);
      const started = revision;
      const summary = await api("GET", "/api/compact");
      // Never let an old summary replace a later edit, alert or reopen.
      if (started === revision && !padOpen()) renderCompact(summary);
    } catch (err) {
      $("f-text").textContent = "Can't reach Margin core: " + err.message;
    } finally {
      polling = false;
    }
  }
  async function refresh(force, periodic = false) {
    const started = ++revision;
    try {
      const known = periodic && S?.list_version;
      const next = await api("GET", known ? "/api/state?lists=" + encodeURIComponent(known) : "/api/state");
      // An edit or reopen may have started a newer refresh during this poll.
      if (periodic && started !== revision) return;
      if (known && next.list_version === known) {
        next.notes = S.notes;
        next.tasks = S.tasks;
      }
      S = next;
      ++revision;
      if (!themeSynced) { themeSynced = true; applyTheme(S.settings.theme || themePref, false); }
      else if (themePref === "system" && document.documentElement.dataset.theme !== (darkMQ.matches ? "dark" : "light")) applyTheme("system", false);
      render(force);
      const mod = window.M && M.tabs[tab];
      if (padOpen() && mod && mod.refresh) mod.refresh();
    } catch (e) {
      $("f-text").textContent = "Can't reach Margin core: " + e.message;
    }
  }

  function render(force) {
    if (!S) return;
    if (S.settings.onboarding_pending && !welcomeShown) showWelcome();
    renderClock();
    document.documentElement.dataset.placement = S.settings.placement || "top";
    const tasks = openTasks();
    const end = dayStart(new Date()).getTime() / 1000 + 86400;
    renderCompact({
      alert_count: S.alerts.length, alert_title: S.alerts[0]?.title,
      next: tasks.filter(t => t.remind_state === "pending" && t.remind_at).sort((a, b) => a.remind_at - b.remind_at)[0],
      today: tasks.filter(t => t.due_at && t.due_at < end).length, active_today: S.activity.active_today,
    });
    if (!$("st-glass-level").matches(":active")) applyGlass(S.settings.glass !== false, S.settings.glass_intensity ?? 55);
    if (!padOpen()) return;
    renderAlerts();
    $("privacy-review").classList.toggle("hidden", !S.settings.privacy_review_pending);
    if (S.settings.privacy_review_pending) {
      $("privacy-summary").textContent = privacySummary(S.settings) + (S.settings.phone_enabled
        ? S.settings.phone_hide_text ? ". Notifications use generic text via ntfy." : ". Reminder titles and weekly excerpts go to ntfy."
        : ".");
    }
    renderAISetup();
    renderFocus();
    renderVoiceSettings();
    renderMeetingBar();
    const ae = document.activeElement;
    const editing = ae && ae.closest && ae.closest(".scroll") && (ae.tagName === "TEXTAREA" || ae.tagName === "INPUT" || ae.isContentEditable);
    if (!editing || force === true) renderViews();
    renderFooter();
    if (!$("settings").classList.contains("hidden")) renderSettings();
  }

  function openTasks() { return S.tasks.filter((t) => !t.done_at); }

  // ---------------------------------------------------------------- strip
  function renderClock() {
    const now = new Date();
    $("h-day").textContent = `${now.toLocaleDateString(undefined, { weekday: "long", day: "numeric", month: "long" })} · ${clock(now)}`;
    let h = now.getHours() % 12 || 12;
    $("s-clock").innerHTML = `${h}:${pad2(now.getMinutes())}<small>${now.toLocaleDateString(undefined, { weekday: "short" })} ${now.getDate()}</small>`;
  }

  function renderCompact(summary) {
    const { alert_count: n, next } = summary;
    if (document.documentElement.dataset.placement !== "top") {
      $("s-alerts").textContent = n;
      $("s-alerts").classList.toggle("hidden", n === 0);
      $("s-today").querySelector(".n").textContent = summary.today;
      $("s-active").querySelector(".n").textContent = shortDur(summary.active_today);
      $("s-next").textContent = next ? `${whenLabel(next.remind_at)} · ${next.title}` : "";
      setHTML($("b-collapse"), ic("collapse"));
      return;
    }
    $("i-alerts").textContent = n;
    $("i-alerts").classList.toggle("hidden", n === 0);
    const now = new Date();
    $("island").classList.toggle("ringing", n > 0);
    const html = n ? `<b>${n} ringing</b> · ${esc(summary.alert_title)}`
      : next && next.remind_at - now / 1000 < 86400 ? `<b>${esc(clock(new Date(next.remind_at * 1000)))}</b> · ${esc(next.title)}`
      : `${esc(clock(now))} · ${esc(now.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }))}`;
    setHTML($("i-text"), html);
    setHTML($("b-collapse"), ic("up"));
  }

  // --------------------------------------------------------------- alerts
  let missedAll = false;
  function renderAlerts() {
    const live = S.alerts.filter((a) => !a.missed), missed = S.alerts.filter((a) => a.missed);
    const btn = (label, attrs, kind = "secondary") => C.button(label, { kind, size: 28, attrs });
    const card = (a) => `<div class="c-warn al ${a.missed ? "missed" : ""}" data-alert="${a.id}" data-task="${a.task_id}">
        <b>${esc(a.title)}</b>
        <p>${a.missed ? `<span class="late">Was due ${esc(whenLabel(a.due_at))}</span>` : `Due ${esc(whenLabel(a.due_at))}`}${a.repeat ? " · repeats" : ""}</p>
        <div class="c-acts">${btn("Done", 'data-act="done"', a.missed ? "secondary" : "strong")}${btn("10 min", 'data-act="snooze" data-min="10" aria-label="Remind me in 10 minutes"')}${btn("1 hour", 'data-act="snooze" data-min="60" aria-label="Remind me in 1 hour"')}${btn("Tomorrow", 'data-act="snooze" data-min="tomorrow" aria-label="Remind me tomorrow at 9"')}${btn("Dismiss", 'data-act="ack"', "ghost")}</div>
      </div>`;
    const some = missedAll ? missed : missed.slice(0, 2);
    setHTML($("alerts"), (live.length ? C.sectionHeader("Ringing now", { count: live.length > 1 ? live.length : null }) + live.map(card).join("") : "")
      + (missed.length ? C.sectionHeader("While you were away", { count: missed.length, rightHTML: '<button type="button" class="c-link" data-act="ack-all">Dismiss all</button>' }) + some.map(card).join("")
        + (missed.length > 2 ? `<button type="button" class="c-link al-more" data-act="missed-all">${missedAll ? "Show fewer" : `Show all ${missed.length}`}</button>` : "") : ""));
  }

  // ------------------------------------------------------- local AI setup
  const aiSetup = () => {
    const st = S.ai_setup || {}, pct = st.progress != null ? Math.round(st.progress * 100) : null;
    if (st.running) return { text: `${esc(st.step)}${pct != null ? ` · ${pct}%` : ""}`, acts: "", bar: `<div class="c-prog"><i style="width:${pct != null ? pct : 8}%"></i></div>` };
    return { text: st.error ? `<span class="late">${esc(st.error)}</span>` : "", bar: "", acts: C.button(st.error ? "Try again" : "Set up local AI", { kind: "primary", size: 32, attrs: 'data-aisetup="go"' }) };
  };
  function renderAISetup() {
    const ai = S.ai || {}, st = S.ai_setup || {};
    const need = ai.enabled && !ai.available, x = aiSetup();
    const hidden = localStorage.getItem("margin-ai-setup-later") === "1" && !st.running && !st.error;
    const about = "It reads what you type, explains your day and writes briefs and proposals, privately, on your own GPU.";
    setHTML($("aisetup"), need && !hidden ? C.aiSuggestion({ textHTML: `<b>Turn on the local AI.</b> ${x.text || about}${x.bar}`, actionsHTML: x.acts + (st.running ? "" : C.button("Not now", { attrs: 'data-aisetup="later"' })) }) : "");
    setHTML($("st-ai-setup"), need || st.running ? `<div class="c-card"><p class="st-p">${x.text || "Installs Ollama (free) and a model that fits your GPU. Several GB, one time."}</p>${x.bar}${x.acts}</div>` : "");
  }
  document.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-aisetup]"); if (!b) return;
    if (b.dataset.aisetup === "later") { localStorage.setItem("margin-ai-setup-later", "1"); return renderAISetup(); }
    try { S.ai_setup = await api("POST", "/api/ai/setup"); renderAISetup(); } catch (err) { toastMsg(err.message); }
  });

  let briefBusy = false;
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
    setHTML($("meeting-bar"), C.liveCard({ rec: true, title: m.title ? `Recording ${m.title}` : "Recording a call", rightHTML: '<span class="c-live-time" id="meet-t"></span>',
      bodyHTML: `<p>Your mic and the PC's sound. Tell the others you're taking notes.</p><div class="c-acts">${C.button("Stop and make notes", { kind: "primary", size: 32, attrs: 'data-meet="stop"' })}</div>` }));
    const draw = () => { const t = Math.max(0, Date.now() / 1000 - m.start); const el = $("meet-t"); if (el) el.textContent = `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, "0")}`; };
    draw(); meetTimer = setInterval(draw, 1000);
  }
  $("meeting-bar").addEventListener("click", async (e) => {
    if (!e.target.closest('[data-meet="stop"]')) return;
    try { await api("POST", "/api/meeting/stop"); toastMsg("Making the notes… they'll appear in Time"); } catch (err) { toastMsg(err.message); }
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
      html = `<p class="st-now" role="status"><span class="spin"></span>${v.state === "unpacking" ? "Unpacking" : "Downloading"} ${esc(v.label || "")}${v.total_mb ? ` · ${v.done_mb} of ${v.total_mb} MB` : ""}</p><div class="c-prog"><i style="width:${pct}%"></i></div>`;
      if (!voicePoll) voicePoll = setInterval(async () => { S.voice = await api("GET", "/api/voice"); renderVoiceSettings(); }, 2000);
    } else {
      clearInterval(voicePoll); voicePoll = null;
      const vb = (label, kind, attrs) => C.button(label, { kind, attrs });
      if (v.ready) html = `<p class="st-now">Ready · runs on the ${v.build === "cpu" ? "processor" : "GPU"} · ${esc(v.model_label || "")}</p>`
        + (v.model === "fast" && v.build !== "cpu" ? `<div class="c-card"><p class="st-p">This fast model mishears accents and short phrases more often. The accurate one runs well on your NVIDIA card.</p>${vb("Get the accurate model (1.1 GB)", "primary", 'data-voice="upgrade"')}</div>` : "");
      else html = `${v.state === "error" ? `<div class="c-warn"><b>Setup stopped</b><p>${esc(v.error || "")}</p></div>` : ""}
        <div class="c-acts">${vb("Set up on the GPU (1.2 GB)", "primary", 'data-voice="gpu"')}${vb("Processor only (560 MB)", "secondary", 'data-voice="cpu"')}</div>
        <p class="c-hint">The GPU is much faster. Downloads come from the official whisper.cpp releases.</p>`;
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
      ? `<audio controls src="${r.audio}"></audio><p class="st-now">Understood as “${esc(r.text || "nothing")}” · ${esc(ago(r.at))}</p>
         ${!r.mic_level ? "" : r.mic_quiet ? `<div class="c-warn"><b>Your microphone is too quiet (${Math.round(r.mic_level * 100)}%)</b><p>That's the most common reason words come out wrong. In Windows Settings › System › Sound › your microphone, raise Input volume to 80–100%, and speak a hand's width from it.</p></div>` : `<p class="c-hint">Microphone level is good (${Math.round(r.mic_level * 100)}%).</p>`}
         <p class="c-hint">Short phrases like “mic check 1 2 3” are the hardest. Whole sentences come out much better, and so does choosing English if you speak English.</p>`
      : C.empty("No clip yet.", "Hold Ctrl+Alt+R, or press the mic in the capture box, and say something.");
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
      setHTML($("focus"), C.liveCard({ icon: "target", title: f.title, rightHTML: `<span class="c-live-time" id="focus-left"></span>${C.button("Stop", { kind: "ghost", size: 28, attrs: 'data-focus="stop"' })}`, bodyHTML: '<div class="c-prog"><i id="focus-bar"></i></div>' }));
      draw(); focusTimer = setInterval(draw, 1000);
    } else if (last && focusSeen !== last.id) {
      const m = (x) => Math.round((x || 0) / 60);
      setHTML($("focus"), C.liveCard({ plain: true, icon: "target", title: `Focus done: ${last.title}`, rightHTML: C.button("OK", { size: 28, attrs: 'data-focus="ok"' }),
        bodyHTML: `<p>${m(last.focused_secs)} min focused · ${m(last.drifted_secs)} min drifted${last.away_secs >= 60 ? ` · ${m(last.away_secs)} min away` : ""}${last.nudges ? ` · ${last.nudges} nudge${last.nudges === 1 ? "" : "s"}` : ""}</p>` }));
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

  $("alerts").addEventListener("click", async (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.act === "ack-all") { await api("POST", "/api/alerts/ack_all"); return refresh(true); }
    if (b.dataset.act === "missed-all") { missedAll = !missedAll; return renderAlerts(); }
    const c = b.closest(".al"); const aid = c.dataset.alert; const tid = c.dataset.task;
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
  function renderViews(tabChanged = false) {
    const nudge = (S.followups || []).length + (S.lead_suggestions || 0);
    const badge = document.querySelector('[data-tab="clients"] .badge');
    badge.textContent = nudge || ""; badge.classList.toggle("hidden", !nudge);
    badge.closest("button").setAttribute("aria-label", nudge ? `Clients, ${nudge} waiting on you` : "Clients");
    if (tab === "today") renderToday(openTasks());
    else if (tab === "tasks") renderTasks(openTasks());
    else if (tab === "notes") renderNotes(tabChanged);
  }



  // ---------------------------------------------------------------- Today
  // Do this first → AI strip → Today (capacity) → Waiting on a reply → Coming up → N done today.
  let todayUI = { comingAll: false, doneOpen: false };
  const mins = (m) => { m = Math.round(m); const h = Math.floor(m / 60), r = m % 60; return h ? (r ? `${h}h ${r}m` : `${h}h`) : `${r}m`; };
  const hm = (str, base) => { const [h, m] = String(str || "18:00").split(":").map(Number); const d = new Date(base); d.setHours(h || 0, m || 0, 0, 0); return d.getTime() / 1000; };
  function relIn(ts) {
    const m = Math.round((ts - Date.now() / 1000) / 60);
    return m < 60 ? `in ${Math.max(1, m)} min` : `in ${Math.round(m / 60)} h`;
  }
  function overdueBy(ts) {
    const s = Date.now() / 1000 - ts;
    const d = Math.round((dayStart(new Date()) - dayStart(new Date(ts * 1000))) / 86400000);
    return d >= 1 ? `${d} day${d === 1 ? "" : "s"}` : s >= 3600 ? `${Math.floor(s / 3600)}h` : `${Math.max(1, Math.round(s / 60))} min`;
  }
  const clientOf = (t) => (t.client_id && S.client_names && S.client_names[t.client_id]) || "";
  function money(received) {
    return Object.entries(received || {}).filter(([, v]) => v).map(([c, v]) => (c === "USD" ? "$" : c + " ") + Math.round(v).toLocaleString()).join(" + ");
  }

  /** Someone you're talking to (crm.py › waiting): what happened last, how long ago, and the one next thing.
      With `lead` (Clients) it starts with the stage as a chip and ends with the deal value. */
  function waitingRow(c, { nudgeAttrs, lead = null }) {
    const now = Date.now() / 1000, days = Math.floor((now - c.last_contact) / 86400);
    const mine = c.last_kind === "Replied";  // they wrote last, so it's your turn
    const age = days < 1 ? "today" : days === 1 ? "yesterday" : `${days} days ago`;
    const ageCls = days >= c.follow_days * 2 ? "late" : c.needs_followup ? "warn" : "";
    let meta = lead ? `${C.chip(lead.stage)}<span class="${ageCls}">${mine && lead.stage !== "Replied" ? "Replied " + age : age[0].toUpperCase() + age.slice(1)}</span>`
      : `<span class="${ageCls}">${esc(mine ? "They replied" : c.last_kind)} ${age}</span>`;
    if (lead && lead.value) meta += `<span class="sep">·</span><span>${esc(lead.value)}</span>`;
    let right;
    if (c.booked && c.booked.remind_at) {
      right = `${/call/i.test(c.booked.title || "") ? "Call booked" : "Follow-up set"}<br>${esc(whenLabel(c.booked.remind_at))}`;
    } else if (c.needs_followup || c.nudge_at < now) {
      right = C.button(mine ? "Reply" : aiOn() ? "Draft nudge" : "Follow up", { size: 32, attrs: nudgeAttrs });
    } else {
      const d = new Date(c.nudge_at * 1000);
      right = `${mine ? "Reply by" : "Nudge"} ${isoDay(1) === `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}` ? "tomorrow" : d.toLocaleDateString(undefined, { weekday: "short" })}`;
    }
    return C.personRow({ id: c.id, name: c.name, company: c.company, metaHTML: meta, tone: c.needs_followup ? "warn" : "", rightHTML: right });
  }

  function todayMeta(t) {
    const now = Date.now() / 1000, parts = [];
    if (t.due_at && t.due_at < now && !t.repeat) parts.push(`<span class="late">Overdue · ${overdueBy(t.due_at)}</span>`);
    else if (t.doing) parts.push(`<span class="doing">In progress</span>`);
    if (t.due_at && t.due_at >= now) parts.push(`<span>${esc(clock(new Date(t.due_at * 1000)))}</span><span class="sep">·</span><span>${relIn(t.due_at)}</span>`);
    if (t.repeat_label) parts.push(`<span>${ic("repeat")} ${esc(t.repeat_label)}</span>`);
    parts.push(t.estimate_min ? `<span>${mins(t.estimate_min)}</span>` : `<span>No estimate</span><span class="sep">·</span><button type="button" class="c-link" data-today="estimate" data-id="${t.id}">set one</button>`);
    return parts.join(`<span class="sep">·</span>`).replace(/<span class="sep">·<\/span><span class="sep">·<\/span>/g, `<span class="sep">·</span>`);
  }

  function aiStripHTML() {
    const b = S.brief && !S.brief.dismissed ? S.brief : null, w = S.weekly;
    let sub = "";
    if (w) {
      const t = w.totals, got = t && money(t.received);
      sub = t ? `Last week: <b>${esc(mins(t.client_secs / 60))}</b> client work${got ? ` · <b>${esc(got)}</b> in` : ""}. ` : "Last week's report is ready. ";
      sub += `<button type="button" class="c-link" data-weekly="open">Report →</button>`;
    }
    if (briefBusy) return C.aiStrip({ textHTML: `<span class="spin"></span>Writing your brief on your GPU…`, subHTML: sub });
    if (b) return C.aiStrip({ textHTML: esc(b.headline), subHTML: sub, dismissAttrs: `data-brief="dismiss"` });
    if (w) return C.aiStrip({ textHTML: `Your week, ${esc(w.label)}.`, subHTML: sub, dismissAttrs: `data-weekly="seen"` });
    if (!S.brief && aiOn() && new Date().getHours() >= 5) {
      return C.aiStrip({ textHTML: `No brief yet today. <button type="button" class="c-link" data-brief="make">Write my brief</button>` });
    }
    return "";
  }

  function renderToday(open) {
    const now = Date.now() / 1000;
    const sod = dayStart(new Date()).getTime() / 1000, eod = sod + 86400, todayIso = isoDay(0);
    const byDue = (a, b) => a.due_at - b.due_at;
    const overdue = open.filter((t) => t.due_at && t.due_at < now && !t.repeat).sort(byDue);
    const timed = open.filter((t) => t.due_at && t.due_at >= now && t.due_at < eod).sort(byDue);
    const doing = open.filter((t) => t.doing && !(t.due_at && t.due_at >= eod));
    const planned = open.filter((t) => t.planned_day === todayIso && !(t.due_at && t.due_at >= eod)).sort((a, b) => a.plan_order - b.plan_order);
    const hero = overdue[0] || timed[0] || doing[0] || planned[0] || null;
    const seen = new Set(hero ? [hero.id] : []);
    const list = [...overdue, ...timed, ...doing, ...planned].filter((t) => !seen.has(t.id) && seen.add(t.id));

    let html = "";
    // 1. Do this first
    if (hero) {
      const late = hero.due_at && hero.due_at < now && !hero.repeat;
      const status = late ? `Overdue · ${overdueBy(hero.due_at)}` : hero.due_at && hero.due_at < eod ? `${clock(new Date(hero.due_at * 1000))} · ${relIn(hero.due_at)}` : hero.doing ? "In progress" : "Planned today";
      const desc = [late ? `Was due ${whenLabel(hero.due_at).replace(/^(Yesterday|Today|Tomorrow)/, (w) => w.toLowerCase())}.` : "", clientOf(hero) ? `For ${clientOf(hero)}.` : "", (hero.notes || "").split("\n")[0]].filter(Boolean).join(" ");
      const est = hero.estimate_min || 25;
      html += C.heroCard({
        id: hero.id, title: hero.title, desc, statusHTML: esc(status), statusCls: late ? "late" : hero.doing ? "doing" : "",
        actionsHTML: C.button(`Start · ${est} min`, { kind: "primary", size: 38, icon: "play", attrs: `data-today="start" data-id="${hero.id}"` })
          + C.button("Mark done", { size: 38, attrs: `data-today="done" data-id="${hero.id}"` })
          + C.button("Tomorrow", { kind: "ghost", size: 38, attrs: `data-today="tomorrow" data-id="${hero.id}"` }),
      });
    }
    // 2. AI strip
    html += aiStripHTML();

    // 3. Today, with capacity
    const work = S.settings || {};
    const end = hm(work.work_end, new Date()), start = hm(work.work_start || "09:00", new Date());
    const left = Math.max(0, (end - Math.max(now, start)) / 60);
    const plannedMin = [hero, ...list].filter(Boolean).reduce((a, t) => a + (t.estimate_min || 0), 0);
    if (hero || list.length) {
      const over = plannedMin - left;
      const right = left <= 0 ? "Work day is over" : over > 0 ? `${mins(over)} over plan` : plannedMin ? `${mins(-over)} free` : "";
      html += C.sectionHeader("Today", { count: list.length, rightHTML: esc(right), rightCls: over > 0 && left > 0 ? "warn" : "" });
      if (left > 0 || plannedMin) {
        html += C.capacityBar(plannedMin, left) + `<div class="c-cap-legend"><span>${plannedMin ? mins(plannedMin) + " planned" : "Nothing estimated yet"}</span><span>${left > 0 ? `${mins(left)} left · ends ${esc(work.work_end || "18:00")}` : `ended ${esc(work.work_end || "18:00")}`}</span></div>`;
      }
      html += list.length ? `<div class="c-list">${list.map((t) => C.taskRow({ id: t.id, title: t.title, metaHTML: todayMeta(t), chipText: clientOf(t) })).join("")}</div>`
        : `<p class="c-empty-line">Only the task above today.</p>`;
    } else {
      html += C.sectionHeader("Today") + `<div class="c-empty"><b>Nothing planned for today.</b><span>Capture a task above, or plan the day in Tasks.</span>${C.button("Plan my day", { size: 32, attrs: `data-today="plan"` })}</div>`;
    }

    // 4. Waiting on a reply
    const waiting = S.waiting || [];
    if (waiting.length) {
      html += C.sectionHeader("Waiting on a reply", { count: waiting.length });
      html += `<div class="c-list">${waiting.map((c) => waitingRow(c, { nudgeAttrs: `data-today="nudge" data-id="${c.id}"` })).join("")}</div>`;
    }

    // 5. Coming up (the next 7 days)
    const booked = new Set(waiting.filter((c) => c.booked).map((c) => c.booked.id));  // already shown as "Call booked"
    const soon = open.filter((t) => t.due_at && t.due_at >= eod && t.due_at < eod + 7 * 86400 && !seen.has(t.id) && !booked.has(t.id)).sort(byDue);
    if (soon.length) {
      const shown = todayUI.comingAll ? soon : soon.slice(0, 2);
      html += C.sectionHeader("Coming up", { count: soon.length });
      html += `<div class="c-list">${shown.map((t) => {
        const d = new Date(t.due_at * 1000);
        return `<div class="task c-row c-soon" data-id="${t.id}"><div class="body"><div class="title" data-act="title">${esc(t.title)}${t.repeat_label ? ` <span class="c-rep">${ic("repeat")} ${esc(t.repeat_label)}</span>` : ""}</div></div>
          <span class="c-when">${esc(d.toLocaleDateString(undefined, { weekday: "short" }))} ${esc(clock(d))}</span>
          <button type="button" class="c-icon-btn c-row-more" data-act="row-menu" aria-label="More for ${esc(t.title)}" aria-haspopup="menu" aria-expanded="false">${ic("more")}</button></div>`;
      }).join("")}</div>`;
      if (soon.length > 2) html += `<button type="button" class="c-link c-more" data-today="coming">${todayUI.comingAll ? "Show less" : `Show ${soon.length - 2} more this week →`}</button>`;
    }

    // 6. Done today: one collapsed green row
    const doneToday = S.tasks.filter((t) => t.done_at && t.done_at >= sod).sort((a, b) => b.done_at - a.done_at);
    if (doneToday.length) {
      html += C.collapsedRow(`${doneToday.length} done today`, { tone: "ok", icon: "check", expanded: todayUI.doneOpen, attrs: `data-today="done-row"` });
      if (todayUI.doneOpen) html += `<div class="c-list c-done-list">${doneToday.map((t) => C.taskRow({ id: t.id, title: t.title, done: true, menu: false, metaHTML: `<span>Done ${esc(clock(new Date(t.done_at * 1000)))}</span>` })).join("")}</div>`;
    }
    setHTML($("v-today"), html);
  }

  // Today's own buttons (the task rows use the shared task actions below)
  $("v-today").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-today], [data-brief], [data-weekly]"); if (!b) return;
    if (b.dataset.brief) {
      if (briefBusy) return;
      if (b.dataset.brief === "dismiss") {
        await api("POST", "/api/brief/dismiss");
        if (S.weekly) await api("POST", `/api/weekly/${S.weekly.week}/seen`);
        return refresh(true);
      }
      briefBusy = true; S.brief = null; renderToday(openTasks());
      try { await api("POST", "/api/brief"); } catch (err) { toastMsg(err.message); }
      briefBusy = false; return refresh(true);
    }
    if (b.dataset.weekly) {
      if (!S.weekly) return;
      const wk = S.weekly.week;
      if (b.dataset.weekly === "open") M.openWeekly(wk);
      await api("POST", `/api/weekly/${wk}/seen`); return refresh(true);
    }
    const act = b.dataset.today, t = S.tasks.find((x) => String(x.id) === b.dataset.id);
    if (act === "start" && t) return startFocus(t.id, t.estimate_min || 25);
    if (act === "done" && t) return markDone(t);
    if (act === "tomorrow" && t) return moveTomorrow(t);
    if (act === "estimate" && t) return pickEstimate(b, t);
    if (act === "nudge") return M.draftFollowup ? M.draftFollowup(Number(b.dataset.id)) : (switchTab("clients"), M.openClient(Number(b.dataset.id)));
    if (act === "coming") { todayUI.comingAll = !todayUI.comingAll; return renderToday(openTasks()); }
    if (act === "done-row") { todayUI.doneOpen = !todayUI.doneOpen; return renderToday(openTasks()); }
    if (act === "plan") { if (M.planner) M.planner.state.view = "plan"; switchTab("tasks"); }
  });

  // Shared task actions: done with undo, tomorrow, estimate.
  async function markDone(t) {
    await api("POST", `/api/tasks/${t.id}/done`, { done: true });
    if (t.repeat) toastMsg("Done for now. It comes back " + (t.repeat_label || "next time"));
    else showUndo("Marked done", () => api("POST", `/api/tasks/${t.id}/done`, { done: false }));
    return refresh(true);
  }
  async function moveTomorrow(t) {
    try {
      if (t.due_at) {
        const d = new Date(t.due_at * 1000);
        await api("PATCH", `/api/tasks/${t.id}`, { when_text: `tomorrow ${pad2(d.getHours())}:${pad2(d.getMinutes())}` });
      } else await api("PATCH", `/api/tasks/${t.id}`, { planned_day: isoDay(1) });
      toastMsg("Moved to tomorrow");
    } catch (err) { toastMsg(err.message); }
    refresh(true);
  }
  function pickEstimate(anchor, t) {
    const opts = [15, 30, 45, 60, 90, 120, 180];
    C.menu(anchor, [...opts.map((m) => ({ id: String(m), label: mins(m), on: t.estimate_min === m })), ...(t.estimate_min ? [{ id: "0", label: "No estimate" }] : [])],
      async (id) => { await api("PATCH", `/api/tasks/${t.id}`, { estimate_min: Number(id) }); refresh(true); });
  }
  function rowMenu(anchor, taskEl, t) {
    const items = [
      ...(t.done_at ? [] : [{ id: "focus", label: `Start · ${t.estimate_min || 25} min`, icon: "play" }]),
      { id: "when", label: t.due_at ? "Change time or reminder" : "Set a time or reminder", icon: "bell" },
      { id: "estimate", label: t.estimate_min ? `Estimate · ${mins(t.estimate_min)}` : "Set an estimate", icon: "clock" },
      ...(t.done_at ? [] : [{ id: "tomorrow", label: "Move to tomorrow", icon: "calendar" }]),
      { id: "rename", label: "Rename", icon: "edit" },
      { id: "delete", label: "Delete", icon: "trash" },
    ];
    C.menu(anchor, items, async (id) => {
      if (id === "focus") return startFocus(t.id, t.estimate_min || 25);
      if (id === "when") return editWhen(taskEl, t);
      if (id === "estimate") return pickEstimate(anchor, t);
      if (id === "tomorrow") return moveTomorrow(t);
      if (id === "rename") return editTitle(taskEl.querySelector(".title"), t.id);
      if (id === "delete") {
        await api("DELETE", `/api/tasks/${t.id}`);
        showUndo("Task deleted", () => api("POST", `/api/tasks/${t.id}/restore`));
        return refresh(true);
      }
    });
  }

  // Tasks › List: Scheduled, Anytime, Routines, then the done ones behind one row.
  let listDoneOpen = false;
  function listMeta(t) {
    const now = Date.now() / 1000, parts = [];
    if (t.due_at) parts.push(t.due_at < now && !t.repeat ? `<span class="late">Overdue · ${esc(whenLabel(t.due_at))}</span>` : `<span>${esc(whenLabel(t.due_at))}</span>`);
    if (t.doing) parts.push(`<span class="doing">In progress</span>`);
    if (t.repeat_label) parts.push(`<span>${ic("repeat")} ${esc(t.repeat_label)}</span>`);
    if (t.estimate_min) parts.push(`<span>${mins(t.estimate_min)}</span>`);
    if (t.phone_seq && t.phone_for && t.phone_for > now) parts.push(`<span title="Scheduled on your phone">${ic("phone")} phone</span>`);
    return parts.join(`<span class="sep">·</span>`);
  }
  const taskRoot = $("v-tasks");
  let taskObserver, listById;
  function listRow(t) {
    return t.done_at
      ? { id: t.id, title: t.title, done: true, menu: false, metaHTML: `<span>Done ${esc(whenLabel(t.done_at))}</span>` }
      : { id: t.id, title: t.title, metaHTML: listMeta(t), chipText: clientOf(t) };
  }
  // Keep each task's scroll target and title. Build live times, menus and
  // controls only near the viewport. Complex rows retain their natural height.
  function listItem(t) {
    if (!listById || t.client_id || t.repeat || t.doing || t.estimate_min || t.phone_seq) return C.taskRow(listRow(t));
    listById.set(String(t.id), t);
    const style = t.done_at ? "is-done" : t.due_at ? "scheduled" : "anytime";
    return `<div class="task c-row ${style}" data-id="${t.id}" data-deferred tabindex="0">${esc(t.title)}</div>`;
  }
  function showTask(row, focusLast = false) {
    const focused = document.activeElement === row;
    row.removeAttribute("tabindex");
    setHTML(row, C.taskRowContent(listRow(listById.get(row.dataset.id))));
    if (focused) row.querySelector(focusLast ? "button:last-of-type" : ".c-check").focus();
  }
  function taskBusy(row) {
    return row.contains(document.activeElement) || row.querySelector('.when-edit, [contenteditable="true"], [aria-expanded="true"]');
  }
  function updateTaskWindow(entries) {
    if (!listById) return;
    for (const { target: row, isIntersecting } of entries) {
      if (!taskRoot.contains(row)) continue;
      if (isIntersecting) {
        if (row.hasAttribute("tabindex")) showTask(row);
      } else if (!row.hasAttribute("tabindex") && !taskBusy(row)) {
        row.tabIndex = 0;
        row.textContent = listById.get(row.dataset.id).title;
        delete row._html;
      }
    }
  }
  taskRoot.addEventListener("focusin", e => {
    if (!listById || !e.target.matches("[data-deferred][tabindex]")) return;
    const backwards = e.relatedTarget && (e.target.compareDocumentPosition(e.relatedTarget) & Node.DOCUMENT_POSITION_FOLLOWING);
    showTask(e.target, backwards);
  });
  function listGroup(title, items) {
    if (!items.length) return "";
    return C.sectionHeader(title, { count: items.length }) + `<div class="c-list">${items.map(listItem).join("")}</div>`;
  }
  function renderTasks(open) {
    const pl = window.M && M.planner;
    if (pl && pl.state.view !== "list") {
      taskObserver?.disconnect();
      listById = null;
      return pl.render(taskRoot, S);
    }
    const byDue = (a, b) => a.due_at - b.due_at;
    const scheduled = open.filter((t) => t.due_at && !t.repeat).sort(byDue);
    const anytime = open.filter((t) => !t.due_at);
    const routines = open.filter((t) => t.repeat).sort(byDue);
    const done = S.tasks.filter((t) => t.done_at).sort((a, b) => b.done_at - a.done_at);
    const count = open.length + (listDoneOpen ? done.length : 0);
    listById = count > 40 && "IntersectionObserver" in window ? new Map() : null;
    let html = listGroup("Scheduled", scheduled) + listGroup("Anytime", anytime) + listGroup("Routines", routines);
    if (!open.length) html = `<div class="c-empty"><b>No open tasks.</b><span>Type one in the box above, like “call Tom fri 3pm 30m”.</span></div>`;
    if (done.length) {
      html += C.collapsedRow(`${done.length} done recently`, { tone: "ok", icon: "check", expanded: listDoneOpen, attrs: `data-list="done-row"` });
      if (listDoneOpen) html += `<div class="c-list c-done-list">${done.map(listItem).join("")}</div>`;
    }
    const changed = setHTML(taskRoot, (pl ? pl.subTabs() : "") + `<div class="tk-list">${html}</div>`);
    if (changed) {
      taskObserver?.disconnect();
      if (listById?.size) {
        taskObserver ??= new IntersectionObserver(updateTaskWindow, { root: $("scroll"), rootMargin: "480px 0px" });
        taskRoot.querySelectorAll("[data-deferred]").forEach(row => taskObserver.observe(row));
      }
    } else if (listById) {
      taskRoot.querySelectorAll("[data-deferred]:not([tabindex])").forEach(row => {
        if (!taskBusy(row)) showTask(row);
      });
    }
    if (pl) pl.syncWide();
  }
  $("v-tasks").addEventListener("click", (e) => {
    if (e.target.closest('[data-list="done-row"]')) { listDoneOpen = !listDoneOpen; renderTasks(openTasks()); }
  });

  // A note's colour is its label. Yellow is the database default, so it means "no label".
  const LABELS = [["yellow", "No label"], ["green", "Green"], ["blue", "Blue"], ["pink", "Pink"], ["purple", "Purple"], ["gray", "Grey"]];
  const noteLabel = n => n.color !== "yellow" && LABELS.find(([k]) => k === n.color);
  function noteMeta(n) {
    const label = noteLabel(n);
    return (label ? label[1] + " · " : "") + ago(n.updated_at);
  }
  function noteEditor(n) {
    return `<textarea data-act="note-body" rows="1" aria-label="Note" placeholder="Write something…">${esc(n.body)}</textarea>
      <div class="nt-f"><span>${noteMeta(n)}</span>
        <button type="button" class="c-icon-btn" data-act="note-menu" aria-label="More for this note" title="Pin, label, copy, delete" aria-haspopup="menu" aria-expanded="false">${ic("more")}</button></div>`;
  }

  // Keep real text and stable link targets for variable-height notes. Only
  // nearby rows need the textarea, menu and icon, which are expensive at scale.
  const notesRoot = $("notes");
  let noteObserver, notesById;
  function mountNote(row) {
    if (!row.hasAttribute("tabindex")) return;
    row.removeAttribute("tabindex");
    row.innerHTML = noteEditor(notesById.get(row.dataset.note));
    return row.querySelector("textarea");
  }
  function updateNoteWindow(entries) {
    const fields = [];
    let pendingFocus;
    for (const { target: row, isIntersecting } of entries) {
      if (!notesRoot.contains(row)) continue;
      if (isIntersecting) {
        const focused = document.activeElement === row;
        const field = mountNote(row);
        if (field) fields.push(field);
        if (focused) pendingFocus = field;
      } else if (!row.hasAttribute("tabindex")) {
        const field = row.querySelector("textarea");
        // Never discard a draft, an active selection or an open menu's anchor.
        if (row.contains(document.activeElement) || row.querySelector('[aria-expanded="true"]') ||
            field.value !== field.defaultValue) continue;
        row.tabIndex = 0;
        row.textContent = field.value;
      }
    }
    sizeFields(fields);
    // An inactive WebView may update activeElement without sending focusin.
    pendingFocus?.focus();
  }

  // Keyboard navigation and a jump to a distant note can outrun the observer.
  notesRoot.addEventListener("focusin", e => {
    if (!e.target.matches(".nt[tabindex]")) return;
    const field = mountNote(e.target);
    sizeFields([field]);
    field.focus();
  });

  function renderNotes(remeasure = false) {
    if (notesRoot.contains(document.activeElement) && document.activeElement.tagName === "TEXTAREA") return;
    const q = $("note-search").value.trim().toLowerCase();
    const list = q ? S.notes.filter((n) => n.body.toLowerCase().includes(q)) : S.notes;
    const lazy = list.length > 40 && "IntersectionObserver" in window;
    const noteHTML = n => {
      const color = noteLabel(n) ? esc(n.color) : "";
      const preview = lazy ? ` tabindex="0" data-updated="${n.updated_at}"` : "";
      return `<div class="nt ${color}" data-note="${n.id}"${preview}>${lazy ? esc(n.body) : noteEditor(n)}</div>`;
    };
    const part = (title, l) => (l.length ? C.sectionHeader(title, { count: l.length }) + l.map(noteHTML).join("") : "");
    const changed = setHTML($("notes"), q ? part("Found", list) || `<p class="c-empty-line">No note says “${esc(q)}”. Type / in the box above to search by meaning.</p>`
      : part("Pinned", list.filter((n) => n.pinned)) + part("Notes", list.filter((n) => !n.pinned)) || C.empty("No notes yet.", "Anything you type above without a time becomes a note."));
    if (changed) {
      noteObserver?.disconnect();
      notesById = null;
      if (lazy) {
        notesById = new Map(list.map(n => [String(n.id), n]));
        noteObserver ??= new IntersectionObserver(updateNoteWindow, { root: $("scroll"), rootMargin: "480px 0px" });
        notesRoot.querySelectorAll(".nt").forEach(row => noteObserver.observe(row));
      }
    } else if (lazy) {
      notesRoot.querySelectorAll(".nt-f span").forEach(el => {
        el.textContent = noteMeta(notesById.get(el.closest(".nt").dataset.note));
      });
    }
    if (changed || remeasure === true) autosize(notesRoot);
  }

  function autosize(root) {
    sizeFields(Array.from(root.querySelectorAll(".nt textarea")));
  }
  function sizeFields(fields) {
    fields.forEach((ta) => { ta.style.height = "auto"; });
    const heights = fields.map((ta) => ta.scrollHeight);
    fields.forEach((ta, i) => { ta.style.height = heights[i] + "px"; });
  }

  function noteMenu(anchor, n) {
    const text = () => anchor.closest(".nt").querySelector("textarea").value;
    C.menu(anchor, [{ id: "pin", label: n.pinned ? "Unpin" : "Pin to the top", icon: "pin" }, { id: "label", label: n.color === "yellow" ? "Add a colour label" : "Change the label", icon: "palette" },
      { id: "copy", label: "Copy", icon: "copy" }, { id: "del", label: "Delete", icon: "trash" }], async (id) => {
      if (id === "pin") { await api("PATCH", `/api/notes/${n.id}`, { pinned: n.pinned ? 0 : 1 }); return refresh(true); }
      if (id === "copy") { try { await navigator.clipboard.writeText(text()); toastMsg("Copied"); } catch { toastMsg("Couldn't copy"); } return; }
      if (id === "label") return C.menu(anchor, LABELS.map(([k, l]) => ({ id: k, label: l, swatch: k, on: k === n.color })), async (color) => { await api("PATCH", `/api/notes/${n.id}`, { color }); refresh(true); });
      await api("DELETE", `/api/notes/${n.id}`);
      showUndo("Note deleted", () => api("POST", `/api/notes/${n.id}/restore`));
      return refresh(true);
    });
  }

  // --------------------------------------------------------- task actions
  $("scroll").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-act]"); if (!b) return;
    const taskEl = b.closest(".task");
    const noteEl = b.closest(".nt");
    const act = b.dataset.act;
    if (taskEl) {
      const id = taskEl.dataset.id;
      const t = S.tasks.find((x) => String(x.id) === id);
      if (act === "toggle") {
        taskEl.classList.add("done");
        if (t.done_at) { await api("POST", `/api/tasks/${id}/done`, { done: false }); return refresh(true); }
        return markDone(t);
      }
      if (act === "row-menu") return rowMenu(b, taskEl, t);
      if (act === "delete") {
        await api("DELETE", `/api/tasks/${id}`);
        showUndo("Task deleted", () => api("POST", `/api/tasks/${id}/restore`));
        return refresh(true);
      }
      if (act === "title") return editTitle(b, id);
      if (act === "when") return editWhen(taskEl, t);
    }
    if (noteEl && act === "note-menu") return noteMenu(b, S.notes.find((x) => String(x.id) === noteEl.dataset.note));
  });

  $("scroll").addEventListener("click", (e) => {
    const c = e.target.closest("[data-open-client]");
    if (c && window.M) { switchTab("clients"); M.openClient(Number(c.dataset.openClient)); }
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
    box.innerHTML = `<input class="c-input" aria-label="When" placeholder="tomorrow 5pm, in 2 hours, every monday 9am">${C.iconButton({ icon: "x", label: "Remove the time", attrs: 'data-x="clear"' })}`;
    const pv = document.createElement("div"); pv.className = "when-pv"; pv.setAttribute("role", "status");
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
      if (e.key === "Escape") { e.stopPropagation(); box.remove(); pv.remove(); }
      if (e.key === "Enter") {
        try {
          await api("PATCH", `/api/tasks/${t.id}`, { when_text: input.value });
          // A time change can leave the list order and title unchanged.
          box.remove(); pv.remove();
          refresh(true);
        }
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
    const ta = e.target; const id = ta.closest(".nt").dataset.note;
    ta.style.height = "auto"; ta.style.height = ta.scrollHeight + "px";
    clearTimeout(noteTimers[id]);
    noteTimers[id] = setTimeout(() => api("PATCH", `/api/notes/${id}`, { body: ta.value }).catch(() => {}), 500);
  });
  $("scroll").addEventListener("focusout", (e) => {
    if (e.target.dataset && e.target.dataset.act === "note-body") {
      const id = e.target.closest(".nt").dataset.note;
      clearTimeout(noteTimers[id]);
      api("PATCH", `/api/notes/${id}`, { body: e.target.value }).then(() => setTimeout(() => refresh(), 50)).catch(() => {});
    }
  });
  $("note-search").addEventListener("input", renderNotes);
  $("b-new-note").addEventListener("click", async () => {
    const n = await api("POST", "/api/notes", { body: "" });
    await refresh(true);
    const row = notesRoot.querySelector(`[data-note="${n.id}"]`);
    if (row) {
      const field = mountNote(row);
      if (field) sizeFields([field]);
      row.querySelector("textarea").focus();
    }
  });

  // -------------------------------------------------------------- capture
  const cap = $("cap");
  let pvTimer;
  function growCap() {
    cap.style.height = "auto";
    cap.style.height = Math.min(cap.scrollHeight, 160) + "px";
    cap.style.overflowY = cap.scrollHeight > 160 ? "auto" : "hidden";
  }
  const aiOn = () => S && S.ai && S.ai.enabled && S.ai.available;
  const PREFIXED = /^\s*(note|n|idea|todo|task|t)\s*:/i;
  let aiTimer, aiPending = null, aiGuess = null, searchTimer;

  function showGuess(g, isAI) {
    const p = $("cap-preview");
    p.classList.remove("hidden", "warn", "ai");
    if (isAI) p.classList.add("ai");
    guessKind = g.kind;
    if (g.kind === "note") p.textContent = "Saves as a note";
    else if (g.kind === "task") p.textContent = `Task · ${g.title}`;
    else if (!g.when) { p.textContent = g.label || "Add a time"; p.classList.add("warn"); }
    else p.textContent = `${whenLabel(g.when)}${g.repeat_label ? " · " + g.repeat_label : ""} · ${g.title}`;
  }

  async function preview() {
    const text = cap.value;
    clearTimeout(aiTimer);
    renderCapHint();
    if (!text.trim()) { $("cap-preview").classList.add("hidden"); return; }
    if (text.trim().startsWith(">")) {
      const p = $("cap-preview");
      p.classList.remove("hidden", "warn", "ai");
      const c = findCommand(text);
      p.textContent = c ? `Open ${c.label} · Enter` : "Commands: " + COMMANDS.map((x) => ">" + x.name).join("  ");
      return;
    }
    if (text.trim().startsWith("/")) {
      const p = $("cap-preview");
      p.classList.remove("hidden", "warn"); p.classList.add("ai");
      p.textContent = "Search by meaning. Results show below.";
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => M.search(text.trim().slice(1)), 350);
      return;
    }
    if (/^\s*lead\s*:/i.test(text)) {
      const p = $("cap-preview");
      p.classList.remove("hidden", "warn", "ai");
      p.textContent = "Adds a lead to Clients (name, need, source, budget)";
      return;
    }
    if (text.trim().startsWith("?")) {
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

  // Capture commands: >money, >tools, >settings… (Money and Tools live in the ⋯ menu)
  const COMMANDS = [
    { name: "today", label: "Today", tab: "today" }, { name: "tasks", label: "Tasks", tab: "tasks" },
    { name: "notes", label: "Notes", tab: "notes" }, { name: "time", label: "Time", tab: "day" },
    { name: "clients", label: "Clients", tab: "clients" }, { name: "money", label: "Money", tab: "money" },
    { name: "tools", label: "Tools", tab: "tools" }, { name: "settings", label: "Settings", run: () => openSettings() },
  ];
  function findCommand(text) {
    const w = text.trim().slice(1).trim().toLowerCase();
    return w ? COMMANDS.find((c) => c.name.startsWith(w)) : null;
  }
  function runCommand(text) {
    const c = findCommand(text);
    if (!c) return;
    cap.value = ""; kind = null; growCap(); preview();
    if (c.run) c.run(); else switchTab(c.tab);
  }
  // Right side of the capture bar: the global shortcut when empty, how to save while typing.
  function renderCapHint() {
    const typing = !!cap.value.trim();
    const keys = ((S && S.hotkey) || "ctrl+alt+space").split("+").map((k) => k[0].toUpperCase() + k.slice(1)).join(" ");
    // The shortcut shows on Today; other tabs have longer prompts (DESIGN.md › Layout).
    const html = typing ? `${C.keyHint(["↵"])} save ${C.keyHint(["Tab"])} type` : tab === "today" ? C.keyHint([keys]) : "";
    if ($("cap-hint").dataset.v !== html) { $("cap-hint").dataset.v = html; $("cap-hint").innerHTML = html; }
    $("cap-hint").title = typing ? "Enter saves · Tab changes note / task / reminder" : "Opens this bar from anywhere";
  }
  cap.addEventListener("input", () => { growCap(); clearTimeout(pvTimer); pvTimer = setTimeout(preview, 100); });
  cap.addEventListener("keydown", async (e) => {
    if (e.key === "Tab" && cap.value.trim()) {  // empty: Tab moves on, as everywhere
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

  async function save() {
    const text = cap.value.trim(); if (!text) return;
    if (text.startsWith("?")) return doAsk(text);
    if (text.startsWith("/")) return M.search(text.slice(1));
    if (text.startsWith(">")) return runCommand(text);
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
    $("answer-q").textContent = q;
    const a = $("answer-a");
    lastAnswer = null;
    a.innerHTML = '<span class="spin"></span>Thinking on your GPU…';
    $("answer-f").classList.add("hidden");
    try {
      const r = await api("POST", "/api/ask", { q });
      lastAnswer = r;
      a.innerHTML = C.richText(r.answer);
      $("answer-meta").textContent = r.ms ? `${(r.ms / 1000).toFixed(1)} s on your GPU` : "";
      $("answer-f").classList.remove("hidden");
    } catch (err) { a.textContent = err.message; }
  }
  $("b-answer-close").addEventListener("click", () => $("answer").classList.add("hidden"));
  $("b-answer-copy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(lastAnswer && !$("answer").classList.contains("searching") ? lastAnswer.answer : $("answer-a").innerText); toastMsg("Copied"); } catch { toastMsg("Couldn't copy"); }
  });
  $("b-answer-note").addEventListener("click", async () => {
    if (!lastAnswer) return;
    await api("POST", "/api/notes", { body: `Q: ${lastAnswer.question}\n\n${lastAnswer.answer}` });
    toastMsg("Saved as a note"); refresh(true);
  });

  // ----------------------------------------------------------------- tabs
  const TAB_TITLES = { today: "Today", tasks: "Tasks", notes: "Notes", day: "Time", clients: "Clients", money: "Money", tools: "Tools" };
  const TAB_ORDER = ["today", "tasks", "notes", "day", "clients", "money", "tools"];
  const PLACEHOLDERS = {
    tasks: "Add a task… try “call Tom fri 3pm 30m”",
    notes: "Write a note… type / to search",
    clients: "Add a lead… try “lead: Sara, chatbot, $500”",
  };
  function switchTab(name) {
    if (!TAB_TITLES[name]) return;
    tab = name;
    document.body.dataset.tab = name;
    $("h-title").textContent = TAB_TITLES[name];
    cap.placeholder = PLACEHOLDERS[name] || "Capture… ? to ask, / to search";
    renderCapHint();
    document.querySelectorAll("#tabs button[data-tab]").forEach((b) => {
      b.classList.toggle("on", b.dataset.tab === name);
      if (b.dataset.tab === name) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
    });
    $("b-more").classList.toggle("on", name === "money" || name === "tools");
    if (window.M && M.planner) M.planner.syncWide();  // Board draws the pad wide; leaving Tasks puts it back
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("hidden", v.id !== "v-" + name));
    if (S && padOpen()) renderViews(true);
    const mod = window.M && M.tabs[name];
    if (mod) mod.show();
  }
  $("tabs").addEventListener("click", (e) => { const b = e.target.closest("button[data-tab]"); if (b) switchTab(b.dataset.tab); });
  $("b-more").addEventListener("click", (e) => {
    if (e.currentTarget.getAttribute("aria-expanded") === "true") return C.closeMenu();
    C.menu(e.currentTarget, [
      { id: "money", label: "Money", icon: "wallet", keys: ["Alt", "6"], on: tab === "money" },
      { id: "tools", label: "Tools", icon: "tools", keys: ["Alt", "7"], on: tab === "tools" },
      { id: "settings", label: "Settings", icon: "sliders" },
    ], (id) => (id === "settings" ? openSettings() : switchTab(id)));
  });
  window.addEventListener("keydown", (e) => {
    if (welcomeOpen()) return;
    if (e.altKey && !e.ctrlKey && !e.metaKey && /^Digit[1-7]$/.test(e.code)) {
      e.preventDefault(); switchTab(TAB_ORDER[Number(e.code.slice(5)) - 1]);
    }
  });
  // The banners at the top of the content have their own click handlers; keep them away from the task-list ones.
  ["click", "input", "focusout"].forEach((ev) => $("banners").addEventListener(ev, (e) => e.stopPropagation()));

  // ------------------------------------------------------------ pad modes
  // The window itself belongs to the Tauri shell; in a plain browser (dev) these are no-ops.
  const TAURI = window.__TAURI__ && window.__TAURI__.core;
  let modeReceived = false;
  function applyMode(mode) {
    modeReceived = true;
    const wasOpen = padOpen();
    document.body.dataset.mode = mode;
    $("b-pin").setAttribute("aria-pressed", String(mode === "docked"));
    if (!padOpen()) {
      clearInterval(meetTimer);
      clearInterval(focusTimer);
      clearInterval(voicePoll);
      voicePoll = null;
    } else if (!wasOpen && S) {
      refresh();
    }
  }
  async function setMode(mode) {
    try {
      if (TAURI) await TAURI.invoke("set_mode", { mode });  // in a plain browser only the layout changes
      applyMode(mode);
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
      if (!welcomeOpen() && document.body.dataset.mode === "peek" && !cap.value.trim() && $("settings").classList.contains("hidden")) setMode(closedMode());
    }, 200);
  });
  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && document.activeElement !== cap) {
      if (!$("tour").classList.contains("hidden")) return $("tour-skip").click();
      if (welcomeOpen()) return finishWelcome(true);
      if (!$("modal").classList.contains("hidden")) return;  // Esc closes the open sheet, not the pad
      if (!$("settings").classList.contains("hidden")) return stPage ? showPage("") : closeSettings();
      collapse();
    }
  });

  function focusCapture() {
    if (!$("tour").classList.contains("hidden")) return $("tour-action").querySelector("input,button")?.focus();
    if (welcomeOpen()) return $("welcome-title").focus();
    hoverOpened = false;
    setTimeout(() => { cap.focus(); cap.select(); }, 60);
  }

  // Keep the draft in the sheet until Finish. Background refreshes must
  // neither reset choices nor commit consent.
  let welcomeShown = false, savingWelcome = false;
  const welcomeOpen = () => !$("welcome").classList.contains("hidden") || !$("tour").classList.contains("hidden");
  function showWelcome() {
    welcomeShown = true;
    $("welcome-key").textContent = S.hotkey;
    $("welcome-theme").value = S.settings.theme;
    $("welcome-placement").value = S.settings.placement;
    $("welcome-start").value = S.settings.work_start;
    $("welcome-end").value = S.settings.work_end;
    $("pad").inert = true;
    $("welcome").classList.remove("hidden");
    focusPad(false).then(() => $("welcome-title").focus());
  }
  function welcomeStep(privacy) {
    $("welcome-look").classList.toggle("hidden", privacy);
    $("welcome-privacy").classList.toggle("hidden", !privacy);
    $("welcome-back").classList.toggle("hidden", !privacy);
    $("welcome-title").textContent = privacy ? "Your privacy" : "Welcome to Margin";
    $("welcome-step").textContent = privacy ? "2 of 2 · Optional features" : "1 of 2 · Your workspace";
    $("welcome-next").textContent = privacy ? "Save & take tour" : "Continue";
    $("welcome-only").classList.toggle("hidden", !privacy);
    $("welcome-error").textContent = "";
    $("welcome").querySelector(".sheet-body").scrollTop = 0;
    $("welcome-title").focus();
  }
  $("welcome-phone").addEventListener("change", () => {
    $("welcome-phone-options").classList.toggle("hidden", !$("welcome-phone").checked);
  });
  $("welcome-skip").addEventListener("click", () => finishWelcome(true));
  $("welcome-only").addEventListener("click", () => finishWelcome(false));
  $("welcome-back").addEventListener("click", () => welcomeStep(false));
  $("welcome-next").addEventListener("click", () => {
    if (!$("welcome-privacy").classList.contains("hidden")) return finishWelcome(false, true);
    const start = $("welcome-start").value, end = $("welcome-end").value;
    if (!start || !end || start >= end) {
      $("welcome-error").textContent = "Choose an end time after the start time.";
      return;
    }
    welcomeStep(true);
  });
  async function finishWelcome(skip, tour = false) {
    if (savingWelcome) return;
    savingWelcome = true;
    const placement = S.settings.placement;
    const choices = skip ? { skip: true } : {
      theme: $("welcome-theme").value, placement: $("welcome-placement").value,
      work_start: $("welcome-start").value, work_end: $("welcome-end").value,
      tracking_enabled: $("welcome-track").checked, ai_enabled: $("welcome-ai").checked,
      phone_enabled: $("welcome-phone").checked,
      phone_hide_text: $("welcome-phone").checked ? $("welcome-hide").checked : S.settings.phone_hide_text,
    };
    $("welcome").querySelectorAll("button,input,select").forEach(el => el.disabled = true);
    try {
      S.settings = await api("POST", "/api/onboarding", choices);
    } catch (err) {
      $("welcome-error").textContent = "Couldn't save setup. " + err.message;
      return;
    } finally {
      savingWelcome = false;
      $("welcome").querySelectorAll("button,input,select").forEach(el => el.disabled = false);
    }
    $("welcome").classList.add("hidden");
    $("pad").inert = false;
    if (tour) M.startTour();
    applyTheme(S.settings.theme, false);
    if (TAURI && placement !== S.settings.placement) {
      try { await TAURI.invoke("set_placement", { placement: S.settings.placement }); }
      catch { toastMsg("Restart Margin to apply your screen edge."); }
    }
    await refresh(true);
    if (!tour) await focusPad(true);
  }

  // ---------------------------------------------------------------- glass
  // On/off and Clear..Tinted, like iOS 26.1. The page's own see-through layer and Windows' blur behind the
  // window both follow the slider; dragging previews live, letting go saves.
  // Clear stops at 0.64: over a white (dark theme) or black (light theme) window, less makes small text unreadable.
  let glassSent = "";
  function applyGlass(on, level, push = true) {
    const live = !!TAURI || new URLSearchParams(location.search).get("glass") === "1";  // a plain browser has no blur behind
    document.documentElement.classList.toggle("glass", !!on && live);
    document.documentElement.style.setProperty("--glass-a", (0.64 + 0.3 * Math.max(0, Math.min(100, level)) / 100).toFixed(3));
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
    if (TAURI) TAURI.invoke("set_theme", { dark, system: pref === "system" }).catch(() => {});  // glass tint follows the theme
    const next = { system: "Light", light: "Dark", dark: "System" }[pref];
    $("b-theme").innerHTML = ic(pref === "system" ? "monitor" : pref === "light" ? "sun" : "moon");
    $("b-theme").title = `Theme: ${pref[0].toUpperCase() + pref.slice(1)} (click for ${next})`;
    $("b-theme").setAttribute("aria-label", $("b-theme").title);
    document.querySelectorAll("#st-theme button").forEach((b) => { b.classList.toggle("on", b.dataset.themePref === pref); b.setAttribute("aria-pressed", String(b.dataset.themePref === pref)); });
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
  // Everything in Settings saves when it changes; only keys, passphrases and one-off actions have a button.
  $("settings").addEventListener("change", async (e) => {
    const key = e.target.dataset.save, pf = e.target.id.startsWith("pf-") && e.target.id.slice(3);
    if (!key && !pf) return;
    try {
      if (pf) await api("POST", "/api/profile", { [pf]: e.target.value });
      else await api("POST", "/api/settings", { [key]: e.target.value });
      toastMsg("Saved");
      delete e.target.dataset.saveFailed;
    } catch (err) { e.target.dataset.saveFailed = "true"; toastMsg(err.message); }
    if (key) refresh();
  });

  // The list of pages, each with what it's set to now. Opening one hides the list; ← or Esc brings it back.
  let stPage = "", stFrom = null;
  function privacySummary(st) {
    return `Activity ${st.tracking_enabled ? "on" : "off"} · Phone push ${st.phone_enabled ? "on" : "off"} · AI ${st.ai_enabled ? "on" : "off"}`;
  }
  $("privacy-open").addEventListener("click", () => openSettings("privacy"));
  document.querySelectorAll("[data-privacy-page]").forEach((button) => {
    button.addEventListener("click", () => showPage(button.dataset.privacyPage));
  });
  async function finishReview() {
    try {
      await api("POST", "/api/settings", { privacy_review_pending: false });
      if (stPage === "privacy") showPage("");
      await refresh();
    } catch (err) { toastMsg(err.message); }
  }
  $("privacy-keep").addEventListener("click", finishReview);
  $("privacy-done").addEventListener("click", finishReview);
  function pages() {
    const st = S.settings, ai = S.ai, v = S.voice || {};
    const theme = { system: "Follows Windows", light: "Light", dark: "Dark" }[themePref];
    const folders = (st.git_roots || []).length;
    return [
      ["Margin", [["look", "Appearance", "palette", `${theme} · ${{ top: "top", right: "right edge", left: "left edge" }[st.placement || "top"]}${st.glass === false ? "" : " · glass"}`],
        ["privacy", "Privacy", "eye", privacySummary(st)],
        ...(TAURI ? [["updates", "Updates", "clock", $("update-summary").textContent]] : []),
        ["tour", "Practice tour", "play", "Try notes, tasks and reminders"],
        ["keys", "Shortcuts", "keyboard", `${S.hotkey.split("+").map((k) => k[0].toUpperCase() + k.slice(1)).join("+")} to capture`]]],
      ["On this PC", [["ai", "Local AI", "sparkles", !st.ai_enabled ? "Off" : ai.available ? `On · ${ai.model}` : ["Not ready", "warn"]],
        ["voice", "Voice", "mic", v.ready ? "Ready" : v.state === "error" ? ["Setup stopped", "warn"] : "Not set up"],
        ["activity", "Activity and work day", "clock", `${st.tracking_enabled ? "Recording" : "Not recording"} · ${hour(st.work_start || "09:00")} to ${hour(st.work_end || "18:00")}`]]],
      ["Your work", [["business", "Business details", "briefcase", "Invoices, rates, proposals"],
        ["calendar", "Calendar", "calendar", st.calendar_error ? ["Problem reading it", "warn"] : st.calendar_count ? `${st.calendar_count} connected` : "Not connected"],
        ["commits", "Commits in your standup", "code", folders ? `${folders} folder${folders === 1 ? "" : "s"}${st.github_enabled ? " · GitHub" : ""}` : "No folders yet"]]],
      ["Phone", [["phone", "iPhone reminders", "phone", !st.phone_enabled ? "Off" : S.phone_status.ok === false ? ["Offline, will retry", "warn"] : "On"]]],
      ["Your data", [["backups", "Backups", "database", S.backup.restore_pending ? ["Restore waiting for a restart", "warn"] : S.backup.offsite_error ? ["Second copy has a problem", "warn"] : S.backup.last_day ? `Last one ${S.backup.last_day === isoDay(0) ? "today" : S.backup.last_day === isoDay(-1) ? "yesterday" : S.backup.last_day}` : ["No backup yet", "warn"]],
        ["import", "Import notes", "note", "From Sticky Notes or any text"], ["data", "Data folder", "folder", "Open local files"]]],
    ];
  }
  const hour = (hm) => { const [h, m] = hm.split(":").map(Number); return `${h % 12 || 12}${m ? ":" + pad2(m) : ""} ${h >= 12 ? "PM" : "AM"}`; };
  function renderIndex() {
    setHTML($("st-index"), pages().map(([group, rows]) => C.sectionHeader(group) + rows.map(([id, title, icon, now]) => {
      const [text, tone] = Array.isArray(now) ? now : [now, ""];
      return `<button type="button" class="c-line" data-st="${id}"><span class="st-i">${ic(icon)}</span><span class="body"><span class="title">${esc(title)}</span><span class="c-meta"><span class="${tone}">${esc(text)}</span></span></span>${ic("right", "c-chev")}</button>`;
    }).join("")).join(""));
  }
  function showPage(id) {
    if ($("st-body").contains(document.activeElement)) document.activeElement.blur();  // a half-typed field saves first
    const from = stPage; stPage = id;
    $("st-index").classList.toggle("hidden", !!id);
    $("b-settings-back").classList.toggle("hidden", !id);
    document.querySelectorAll("#st-body [data-page]").forEach((p) => p.classList.toggle("hidden", p.dataset.page !== id));
    const row = pages().flatMap(([, r]) => r).find(([k]) => k === id);
    $("st-title").textContent = row ? row[1] : "Settings";
    $("st-body").scrollTop = 0;
    const back = !id && from && $("st-index").querySelector(`[data-st="${from}"]`);
    (back || $("st-title")).focus();
  }
  $("st-index").addEventListener("click", (e) => {
    const b = e.target.closest("[data-st]");
    if (b?.dataset.st === "tour") return M.startTour();
    if (b) showPage(b.dataset.st);
  });
  $("b-settings-back").addEventListener("click", () => showPage(""));

  function renderSettings() {
    const st = S.settings;
    renderIndex();
    $("st-topic").textContent = st.ntfy_topic;
    $("st-phone").checked = st.phone_enabled;
    $("b-test").disabled = !st.phone_enabled;
    $("privacy-done").classList.toggle("hidden", !st.privacy_review_pending);
    const privacyLabels = { activity: ["Activity", st.tracking_enabled], phone: ["Phone push", st.phone_enabled], ai: ["AI", st.ai_enabled] };
    document.querySelectorAll("[data-privacy-page]").forEach((button) => {
      const [label, on] = privacyLabels[button.dataset.privacyPage];
      button.textContent = `${label} ${on ? "on" : "off"} · Manage`;
    });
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
    // An icon on the Home Screen always opens ntfy's own start page, so the topic is added inside it.
    $("st-inbox-app").textContent = (st.ntfy_server || "https://ntfy.sh").replace(/^https:\/\//, "").replace(/\/$/, "") + "/app";
    $("st-inbox-topic").textContent = st.inbox_topic || "";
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
    document.querySelectorAll("#st-placement button").forEach((x) => { const on = x.dataset.placement === (st.placement || "top"); x.classList.toggle("on", on); x.setAttribute("aria-pressed", String(on)); });
    $("st-autohide").checked = !!st.island_autohide;
    $("st-autohide-row").classList.toggle("hidden", (st.placement || "top") !== "top");
    if (document.activeElement !== $("st-ai-model")) $("st-ai-model").value = st.ai_model || "";
    const ai = S.ai;
    $("st-ai-status").textContent = !st.ai_enabled ? "Off" : (S.ai_setup || {}).running ? "Setting it up…" : ai.available
      ? `Ready · ${ai.model}${ai.loaded ? ` · loaded on GPU (${(ai.loaded.vram_mb / 1024).toFixed(1)} GB VRAM)` : " · not in GPU memory right now"}${ai.last_ms ? ` · last answer ${(ai.last_ms / 1000).toFixed(1)} s` : ""}`
      : `Not ready: ${ai.reason || "unknown"}`;
    if (document.activeElement !== $("st-backup-dir")) $("st-backup-dir").value = st.backup_dir;
    $("st-backup-last").textContent = S.backup.last_day ? `Last one: ${S.backup.last_path}` : "No backup yet.";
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
    $("st-phone-status").textContent = !st.phone_enabled ? "" : ps.ok === true ? `Connected · ${ps.scheduled} scheduled` : ps.ok === false ? "Offline, will retry" : "";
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
  function openSettings(page = "") {
    stFrom = document.activeElement;
    $("settings").classList.remove("hidden"); $("pad").inert = true;
    renderSettings(); stPage = ""; showPage(page);
    loadProfile().catch(() => {}); loadShellInfo();
  }
  function closeSettings() {
    if ($("settings").contains(document.activeElement)) document.activeElement.blur();
    $("settings").classList.add("hidden"); $("pad").inert = false;
    if (stFrom && stFrom.isConnected && stFrom !== document.body) stFrom.focus({ preventScroll: true }); else $("b-more").focus({ preventScroll: true });
    stFrom = null;
  }
  $("b-settings-close").addEventListener("click", closeSettings);
  for (const [id, key] of Object.entries({ "st-phone": "phone_enabled", "st-hide": "phone_hide_text",
    "st-track": "tracking_enabled", "st-ai": "ai_enabled" })) {
    const control = $(id);
    control.addEventListener("change", async () => {
      control.disabled = true;
      try {
        S.settings = await api("POST", "/api/settings", { [key]: control.checked });
      } catch (err) {
        control.checked = S.settings[key];
        toastMsg("Could not save privacy settings. Check your data folder and try again.");
      } finally {
        control.disabled = false;
        await refresh();
      }
    });
  }
  $("st-glass").addEventListener("change", async (e) => {
    applyGlass(e.target.checked, Number($("st-glass-level").value));
    await api("POST", "/api/settings", { glass: e.target.checked }); refresh();
  });
  $("st-glass-level").addEventListener("input", (e) => applyGlass(true, Number(e.target.value)));
  $("st-glass-level").addEventListener("change", (e) => api("POST", "/api/settings", { glass_intensity: Number(e.target.value) }).then(() => refresh()));
  $("st-inbox").addEventListener("change", (e) => api("POST", "/api/inbox", { enabled: e.target.checked }).then(() => refresh()));
  $("b-copy-inbox").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(S.settings.inbox_topic); toastMsg("Name copied"); } catch { toastMsg("Couldn't copy"); }
  });
  $("b-inbox-check").addEventListener("click", async () => {
    const r = await api("POST", "/api/inbox/check"); toastMsg(r.captured ? `Added ${r.captured} from your phone` : "Nothing new from your phone"); refresh(true);
  });
  $("b-inbox-new").addEventListener("click", async () => {
    await api("POST", "/api/inbox", { new_topic: true }); toastMsg("New name made. Subscribe to it on your phone."); refresh();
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
  $("st-github").addEventListener("change", (e) => api("POST", "/api/settings", { github_enabled: e.target.checked }).then(() => refresh()));
  $("b-gh-token").addEventListener("click", async () => {
    const t = $("st-gh-token").value.trim(); if (!t) return toastMsg("Paste a token first");
    await api("POST", "/api/settings", { github_token: t }); $("st-gh-token").value = ""; toastMsg("Token saved on this PC"); refresh();
  });
  $("b-gh-clear").addEventListener("click", async () => { await api("POST", "/api/settings", { github_token: "" }); toastMsg("Token removed"); refresh(); });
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
    const busy = ai.available && ai.busy && ai.busy.length;
    $("f-ai").className = "dot " + (!ai.enabled ? "" : busy ? "busy" : ai.available ? "ok" : "err");
    $("f-ai-text").textContent = !ai.enabled ? "AI off" : busy ? "AI working…" : ai.available ? "AI on" : "AI not ready";
    $("f-ai-text").title = ai.available ? `Local AI ready (${ai.model})` : `Local AI: ${ai.reason || "off"}`;
    const st = S.settings; const ps = S.phone_status;
    $("f-phone").className = "dot " + (!st.phone_enabled ? "" : ps.ok === true ? "ok" : ps.ok === false ? "err" : "");
    $("f-text").textContent = !st.phone_enabled ? "Phone push off" : ps.ok === false ? "Phone offline" : `Phone: ${ps.scheduled} scheduled`;
    const last = S.backup && S.backup.last_day;
    let b = "No backup yet";
    if (last) {
      const days = Math.round((new Date(isoDay(0)) - new Date(last)) / 86400000);
      b = days <= 0 ? "Backed up today" : days === 1 ? "Backed up yesterday" : `Backed up ${days} days ago`;
    }
    $("f-backup").textContent = b;
    $("f-backup").title = S.backup && S.backup.last_path ? S.backup.last_path : "";
    renderCapHint();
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
    api, esc, dur, clock, whenLabel, ago, setHTML, toastMsg, showUndo, refresh, switchTab, aiOn, startFocus, padOpen,
    state: () => S, pad2, isoDay, waitingRow, openSettings,
    updateBlocker() {
      if (!S || writing || voiceBusy || S.voice?.listening || S.voice?.meeting || $("b-mic").classList.contains("on"))
        return "Finish recording or saving before updating.";
      if (S.backup?.restore_pending) return "Restart Margin to finish restoring your backup first.";
      if (welcomeOpen() || !$("modal").classList.contains("hidden") ||
          document.querySelector('.when-edit, [contenteditable="true"], [data-save-failed]') ||
          ($("st-offsite-dir").value && $("st-offsite-dir").value !== S.backup?.offsite_dir) ||
          Array.from(document.querySelectorAll('[data-act="note-body"]')).some(t => t.value !== t.defaultValue) ||
          ["cap", "st-import", "st-cal-urls", "st-gh-token", "st-offsite-pass", "st-offsite-pass2"].some(id => $(id).value))
        return "Save or clear your draft before updating.";
      return "";
    },
  });
  window.margin = {
    refresh,
    focusCapture,
    voiceKey(on) { if (!document.body.inert && !welcomeOpen()) voiceToggle(!!on, true); },
    onMode(mode) {
      applyMode(mode);
      if (mode === "peek" || mode === "docked") api("POST", "/api/ai/warm").catch(() => {});  // load the model while you type
    },
  };

  // Live events from the core: reminders going off, toast clicks, etc.
  function listen() {
    const es = new EventSource("/api/events?t=" + encodeURIComponent(window.MARGIN_TOKEN));
    es.onmessage = (m) => {
      let ev; try { ev = JSON.parse(m.data); } catch { return; }
      if (ev.type === "refresh") refresh(true);
      else if (ev.type === "open") {
        if (padOpen()) refresh(true);
        focusPad(false);
      }
      else if (ev.type === "capture") focusPad(true);
      else if (ev.type === "mode") {
        if (ev.mode === "peek" && document.body.dataset.mode === "docked") return;
        setMode(ev.mode === "strip" ? closedMode() : ev.mode);
      }
      else if (ev.type === "toggle") setMode(document.body.dataset.mode === "hidden" ? "strip" : "hidden");
    };
  }
  listen();
  // A first-run focus request can open the pad while get_mode is in flight.
  // Never let an older "strip" reply hide a sheet the shell already opened.
  if (TAURI) TAURI.invoke("get_mode").then(mode => { if (!modeReceived) applyMode(mode); }).catch(() => {});
  else applyMode("peek");

  refresh(true);
  // Re-measure note heights once fonts are in and whenever the pad changes width.
  const remeasure = () => document.querySelectorAll(".view:not(.hidden)").forEach(autosize);
  if (document.fonts) document.fonts.ready.then(remeasure);
  window.addEventListener("resize", remeasure);
  setInterval(poll, 5000);
  setInterval(() => {
    if (padOpen() || document.documentElement.dataset.placement !== "top") renderClock();
  }, 15000);
})();
