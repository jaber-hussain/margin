/* Tools: prompts with versions and a test run, snippets, experiments, reading list, GPU. Rules: docs/DESIGN.md. */
(() => {
  "use strict";
  const M = window.M, C = window.C;
  const { api, esc, dur, ago, day, copy, setHTML, toastMsg, showUndo, openSheet, closeSheet, form } = M;
  const $ = (id) => document.getElementById(id);
  const line = (parts) => parts.filter(Boolean).join('<span class="sep">·</span>');
  const word = (s) => s.charAt(0).toUpperCase() + s.slice(1);

  const T = { data: null, sub: "prompts", filter: "", gpu: null, timer: null, readOpen: false, sugAll: false };
  const SUBS = [["prompts", "Prompts"], ["snippets", "Snippets"], ["experiments", "Experiments"], ["reading", "Reading"], ["gpu", "GPU"]];
  const ONE = { prompts: "Prompt", snippets: "Snippet", experiments: "Experiment", reading: "Paper" };

  async function load() { T.data = await api("GET", "/api/toolkit"); render(); }

  const hit = (...text) => !T.filter || text.join(" ").toLowerCase().includes(T.filter.toLowerCase());
  const firstLine = (s) => (s || "").split("\n").map((x) => x.trim()).find(Boolean) || "";
  const open = (id) => `data-t="open" data-id="${id}"`;
  const code = (s) => (firstLine(s) ? `<span class="c-one tl-code">${esc(firstLine(s))}</span>` : "");
  /** The list, or why there is none: nothing matches the search, or nothing saved yet. */
  const orEmpty = (rows, total, none) => (rows ? rows : total ? `<p class="c-empty-line">Nothing matches “${esc(T.filter)}”.</p>` : none);

  const VIEWS = {
    prompts(d) {
      const l = d.prompts.filter((p) => hit(p.name, p.tags, p.body));
      return orEmpty(l.map((p) => C.lineRow({ title: p.name || "Untitled", attrs: open(p.id), chevron: true, rightHTML: C.chip(`v${p.version}`),
        metaHTML: line([p.tags && `<span>${esc(p.tags)}</span>`, `<span>${esc(ago(p.updated_at))}</span>`]) + code(p.body) })).join(""), d.prompts.length,
      C.empty("No prompts yet.", "Save the prompts you reuse. Put <code>{{input}}</code> where the input goes, then test them on your GPU."));
    },
    snippets(d) {
      const l = d.snippets.filter((s) => hit(s.title, s.lang, s.tags, s.body));
      return orEmpty(l.map((s) => C.lineRow({ title: s.title || "Untitled", attrs: open(s.id),
        metaHTML: line([s.lang && `<span>${esc(s.lang)}</span>`, s.tags && `<span>${esc(s.tags)}</span>`]) + code(s.body),
        actionHTML: C.button("Copy", { size: 28, attrs: `data-t="copy" data-id="${s.id}" aria-label="Copy ${esc(s.title)}"` }) })).join(""), d.snippets.length,
      C.empty("No snippets yet.", "Keep the code you reach for again and again. One click copies it."));
    },
    experiments(d) {
      const l = d.experiments.filter((x) => hit(...Object.values(x)));
      const order = ["running", ...d.experiment_statuses.filter((s) => s !== "running")];
      return orEmpty(order.map((st) => {
        const g = l.filter((x) => x.status === st);
        return g.length ? C.sectionHeader(word(st), { count: g.length }) + g.map((x) => C.lineRow({ title: x.title || "Untitled", attrs: open(x.id), chevron: true,
          metaHTML: line([x.model && `<span>${esc(x.model)}</span>`, x.dataset && `<span>${esc(x.dataset)}</span>`, x.metrics && `<b>${esc(x.metrics)}</b>`]) })).join("") : "";
      }).join(""), d.experiments.length, C.empty("No experiments logged.", "Write down the model, settings, data and results, so you can compare runs later."));
    },
    reading(d) {
      const sug = T.filter ? [] : d.reading_suggestions, some = T.sugAll ? sug : sug.slice(0, 3);
      const l = d.reading.filter((r) => hit(r.title, r.notes, r.link));
      const todo = l.filter((r) => r.status !== "read"), read = l.filter((r) => r.status === "read");
      const row = (r) => C.lineRow({ title: r.title || "Untitled", attrs: open(r.id), metaHTML: line([r.link && `<span>${esc(r.link.replace(/^https?:\/\/(www\.)?/, "").split("/")[0])}</span>`, r.minutes && `<span>${r.minutes} min so far</span>`]) + (r.notes ? `<span class="c-one">${esc(firstLine(r.notes))}</span>` : ""),
        actionHTML: C.button(r.status === "read" ? "Unread" : "Mark read", { kind: r.status === "read" ? "ghost" : "secondary", size: 28, attrs: `data-t="toggle-read" data-id="${r.id}"` }) });
      const list = (todo.length ? C.sectionHeader("To read", { count: todo.length }) + todo.map(row).join("") : "")
        + (read.length ? C.collapsedRow(`${read.length} read`, { tone: "ok", icon: "check", expanded: T.readOpen || !!T.filter, attrs: 'data-t="read-row"' }) + (T.readOpen || T.filter ? read.map(row).join("") : "") : "");
      return (some.length ? C.sectionHeader("You opened these", { count: sug.length }) + some.map((r) => C.lineRow({ title: r.title, metaHTML: line([`<span>${dur(r.secs)}</span>`, `<span>${esc(ago(r.last))}</span>`]),
          rightHTML: C.button("Save", { size: 28, attrs: `data-t="read-add" data-n="${sug.indexOf(r)}" aria-label="Save to your reading list: ${esc(r.title)}"` }) })).join("")
          + (sug.length > 3 ? `<button type="button" class="c-link c-more" data-t="sug-all">${T.sugAll ? "Show fewer" : `Show all ${sug.length}`}</button>` : "") : "")
        + orEmpty(list, d.reading.length, sug.length ? "" : C.empty("Nothing to read.", "Papers and articles you spend time on show up here, ready to save. Or add one yourself."));
    },
  };

  function render() {
    const d = T.data; if (!d) return;
    const v = $("v-tools");
    clearInterval(T.timer);
    if (T.sub === "gpu") {
      setHTML(v, C.subTabs(SUBS, T.sub, "data-tsub") + `<div id="gpu-box">${gpuHTML()}</div>`);
      loadGpu();
      T.timer = setInterval(() => {
        if (!$("gpu-box") || v.classList.contains("hidden")) clearInterval(T.timer);
        else if (M.padOpen()) loadGpu();
      }, 3000);
      return;
    }
    const had = document.activeElement && document.activeElement.dataset.t === "filter" ? document.activeElement.selectionStart : null;
    const changed = setHTML(v, C.subTabs(SUBS, T.sub, "data-tsub")
      + `<div class="c-find"><input type="search" class="c-input" data-t="filter" aria-label="Search ${T.sub}" placeholder="Search ${T.sub}" value="${esc(T.filter)}">${C.button(ONE[T.sub], { icon: "plus", attrs: 'data-t="new"' })}</div>`
      + `<div class="tl-list">${VIEWS[T.sub](d)}</div>`);
    if (changed && had != null) { const i = v.querySelector('[data-t="filter"]'); i.focus(); i.setSelectionRange(had, had); }
  }

  // -------------------------------------------------------------------- GPU
  function gpuHTML() {
    const g = T.gpu;
    if (!g) return '<p class="c-empty-line"><span class="spin"></span>Reading the GPU…</p>';
    if (!g.available) return C.empty("No NVIDIA GPU found.", "The local AI still works, but slowly, on the processor.");
    const bar = (name, val, max, text) => (val == null ? "" : C.barRow({ name, value: text, pct: max ? (val / max) * 100 : 0, tone: max && val / max > 0.9 ? "warn" : "" }));
    const gb = (mb) => (mb / 1024).toFixed(1), ai = g.ai || {};
    return `<section class="c-card" aria-labelledby="tl-h-gpu"><div class="c-card-h"><h2 class="c-card-t" id="tl-h-gpu">${esc(g.name)}</h2><span class="c-sec-r">Live</span></div>
        ${bar("Load", g.util, 100, `${Math.round(g.util)}%`)}${bar("Memory", g.mem_used, g.mem_total, `${gb(g.mem_used)} of ${gb(g.mem_total)} GB`)}
        ${bar("Temperature", g.temp, 90, `${Math.round(g.temp)} °C`)}${bar("Power", g.power, g.power_limit, `${Math.round(g.power)} of ${Math.round(g.power_limit || 0)} W`)}</section>`
      + C.sectionHeader("Local AI")
      + C.lineRow({ title: ai.available ? ai.model : "Not ready", metaHTML: ai.available ? (ai.loaded ? `In GPU memory · ${gb(ai.loaded.vram_mb)} GB` : "Not in GPU memory. It loads when you ask something.") : esc(ai.reason || "Set it up in Settings."),
        rightHTML: ai.loaded ? C.button("Free memory", { size: 28, attrs: 'data-t="unload"' }) : "" });
  }
  async function loadGpu() {
    T.gpu = await api("GET", "/api/gpu").catch(() => T.gpu);
    if ($("gpu-box") && T.gpu) setHTML($("gpu-box"), gpuHTML());
  }

  // ---------------------------------------------------------------- actions
  const FIELDS = {
    snippets: () => [{ key: "title", label: "Title" }, { key: "lang", label: "Language", placeholder: "python" }, { key: "tags", label: "Tags" }, { key: "body", label: "Code", type: "code", rows: 14 }],
    experiments: () => [{ key: "title", label: "What are you testing?" }, { key: "status", label: "Status", type: "select", options: T.data.experiment_statuses.map((s) => [s, word(s)]) },
      { key: "model", label: "Model" }, { key: "params", label: "Settings", type: "textarea", rows: 3 }, { key: "dataset", label: "Data" },
      { key: "metrics", label: "Results", placeholder: "F1 0.91, latency 120 ms" }, { key: "notes", label: "Notes and conclusions", type: "textarea", rows: 5 }],
    reading: () => [{ key: "title", label: "Title" }, { key: "link", label: "Link" }, { key: "status", label: "Status", type: "select", options: [["to-read", "To read"], ["read", "Read"]] }, { key: "notes", label: "Notes and key takeaways", type: "textarea", rows: 6 }],
  };
  function edit(table, row) {
    const isNew = !row, name = ONE[table].toLowerCase();
    form(`${isNew ? "New" : "Edit"} ${name}`, FIELDS[table](), row || {}, async (out) => {
      if (isNew) await api("POST", `/api/t/${table}`, out); else await api("PATCH", `/api/t/${table}/${row.id}`, out);
      closeSheet(); toastMsg("Saved"); load();
    }, isNew ? {} : { onDelete: async () => {
      await api("DELETE", `/api/t/${table}/${row.id}`); closeSheet(); load();
      showUndo(`${ONE[table]} deleted`, () => api("POST", `/api/t/${table}/${row.id}/restore`).then(load));
    } });
  }
  function openItem(sub, id) {
    const row = id == null ? null : T.data[sub].find((x) => x.id === id);
    if (id != null && !row) return toastMsg("That one was deleted");
    return sub === "prompts" ? openPrompt(row) : edit(sub, row);
  }

  const ACTS = {
    new: () => openItem(T.sub, null),
    open: (b, id) => openItem(T.sub, id),
    copy: (b, id) => copy(T.data.snippets.find((s) => s.id === id).body),
    unload: async () => { await api("POST", "/api/ai/unload").then(() => toastMsg("GPU memory freed"), (e) => toastMsg(e.message)); return loadGpu(); },
    "read-row": () => { T.readOpen = !T.readOpen; render(); },
    "sug-all": () => { T.sugAll = !T.sugAll; render(); },
    "toggle-read": async (b, id) => {
      const was = T.data.reading.find((x) => x.id === id).status;
      const set = (status) => api("PATCH", `/api/t/reading/${id}`, { status }).then(load);
      await set(was === "read" ? "to-read" : "read");
      showUndo(was === "read" ? "Back on the list" : "Marked read", () => set(was));
    },
    "read-add": async (b) => {
      const r = T.data.reading_suggestions[Number(b.dataset.n)];
      await api("POST", "/api/t/reading", { title: r.title, source: "auto", minutes: Math.round(r.secs / 60) });
      toastMsg("Saved to your reading list"); return load();
    },
  };
  $("v-tools").addEventListener("input", (e) => { if (e.target.dataset.t === "filter") { T.filter = e.target.value; render(); } });
  $("v-tools").addEventListener("click", async (e) => {
    const s = e.target.closest("[data-tsub]");
    if (s) {
      T.sub = s.dataset.tsub; T.filter = ""; render();
      return $("v-tools").querySelector(`[data-tsub="${T.sub}"]`).focus({ preventScroll: true });
    }
    const b = e.target.closest("[data-t]"); if (!b || !ACTS[b.dataset.t]) return;
    try { await ACTS[b.dataset.t](b, Number(b.dataset.id)); } catch (err) { toastMsg(err.message); }
  });

  // ----------------------------------------------------------------- prompt
  async function openPrompt(p) {
    p = p || { name: "", tags: "", body: "" };
    const versions = p.id ? await api("GET", `/api/prompts/${p.id}/versions`) : [];
    const body = openSheet(p.id ? "Prompt" : "New prompt", `
      ${p.id ? `<p class="cl-sub">Version ${p.version} · ${esc(ago(p.updated_at))}</p>` : ""}
      <label class="field">Name<input id="pr-name" value="${esc(p.name)}"></label>
      <label class="field">Tags<input id="pr-tags" value="${esc(p.tags)}" placeholder="rag, extraction"></label>
      <label class="field">Prompt<textarea id="pr-body" class="code" rows="10">${esc(p.body)}</textarea><span class="c-hint">Put <code>{{input}}</code> where the test input goes.</span></label>
      ${p.id ? '<label class="field">What changed<input id="pr-note" placeholder="Optional, shown in the version list"></label>' : ""}
      <div class="c-acts">${C.button(p.id ? "Save new version" : "Save", { kind: "primary", size: 38, attrs: 'data-pr="save"' })}${p.id ? C.button("Delete", { kind: "ghost", size: 38, attrs: 'data-pr="del"' }) : ""}</div>
      ${C.sectionHeader("Test on your GPU")}
      <textarea id="pr-input" class="c-input" rows="3" aria-label="Test input" placeholder="Test input"></textarea>
      <div class="tl-run"><label>Temperature<input id="pr-temp" class="c-input" type="number" step="0.1" min="0" max="2" value="0.7"></label>${C.button("Run", { icon: "play", attrs: `data-pr="run" ${M.aiOn() ? "" : "disabled"}` })}</div>
      ${M.aiOn() ? "" : '<p class="c-hint">Turn on the local AI in Settings to test prompts.</p>'}
      <div id="pr-out" role="status"></div>
      ${versions.length > 1 ? C.sectionHeader("Versions", { count: versions.length }) + versions.map((v) => C.lineRow({ title: `Version ${v.version}${v.note ? ` · ${v.note}` : ""}`, attrs: `data-v="${v.version}"`,
        metaHTML: `<span>${day(v.created_at)}</span>${code(v.body)}`, rightHTML: v.version === p.version ? C.chip("Current") : "" })).join("") : ""}`);
    const out = (html, meta = "") => { $("pr-out").innerHTML = `<div class="c-card"><div class="tl-out">${html}</div>${meta ? `<div class="tl-outf"><p class="c-hint">${meta}</p>${C.button("Copy", { size: 28, icon: "copy", attrs: 'data-pr="copy" aria-label="Copy the answer"' })}</div>` : ""}</div>`; };
    let answer = "";
    const PR = {
      copy: async () => { try { await navigator.clipboard.writeText(answer); toastMsg("Copied"); } catch { toastMsg("Couldn't copy"); } },
      save: async () => {
        const data = { name: $("pr-name").value.trim(), tags: $("pr-tags").value, body: $("pr-body").value, note: p.id ? $("pr-note").value : "" };
        if (!data.name) { $("pr-name").focus(); return toastMsg("Give it a name first"); }
        const r = p.id ? await api("PATCH", `/api/prompts/${p.id}`, data) : await api("POST", "/api/prompts", data);
        toastMsg(r.version === p.version ? "Saved" : `Saved as version ${r.version}`);
        await load(); return openPrompt(T.data.prompts.find((x) => x.id === r.id));
      },
      del: async () => {
        await api("DELETE", `/api/prompts/${p.id}`); closeSheet(); load();
        showUndo("Prompt deleted", () => api("POST", `/api/prompts/${p.id}/restore`).then(load));
      },
      run: async (b) => {
        b.disabled = true; out('<span class="spin"></span>Running on your GPU… A long answer can take a few minutes.');
        try {
          const r = await api("POST", "/api/prompts/run", { body: $("pr-body").value, input: $("pr-input").value, temperature: $("pr-temp").value });
          answer = r.output;
          if ($("pr-out")) out(C.richText(r.output), `${esc(r.model)} · ${(r.ms / 1000).toFixed(1)} s${r.cut ? " · Stopped early: the answer hit the model's length limit" : ""}`);
        } catch (err) { if ($("pr-out")) out(esc(err.message)); }
        b.disabled = false;
      },
    };
    body.onclick = async (e) => {
      const b = e.target.closest("[data-pr]"), v = e.target.closest("[data-v]");
      try {
        if (b) return await PR[b.dataset.pr](b);
        if (v) {
          $("pr-body").value = versions.find((x) => x.version === Number(v.dataset.v)).body;
          $("pr-body").focus(); toastMsg(`Version ${v.dataset.v} is in the editor. Save to bring it back.`);
        }
      } catch (err) { toastMsg(err.message); }
    };
  }

  /** Opened from search: kind is prompt | snippet | experiment | reading. */
  M.openTool = async (kind, id) => {
    T.sub = { prompt: "prompts", snippet: "snippets", experiment: "experiments", reading: "reading" }[kind]; T.filter = "";
    M.switchTab("tools"); await load(); return openItem(T.sub, id);
  };
  M.tabs.tools = { show: () => { render(); return load(); }, refresh: () => { if ($("modal").classList.contains("hidden") && T.sub !== "gpu") load(); } };
})();
