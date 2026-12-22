/* The shared sheet, form and question; call notes, restoring a backup, and search. */
(() => {
  "use strict";
  const M = window.M, C = window.C;
  const { api, esc, pad2, toastMsg, showUndo } = M;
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
  let sheetFrom = null;
  function openSheet(title, html) {
    const fresh = $("modal").classList.contains("hidden");
    $("modal-title").textContent = title;
    const body = $("modal-body");
    body.onclick = body.oninput = body.onchange = null;  // the last sheet's handlers
    body.innerHTML = html;
    if (fresh) {
      sheetFrom = document.activeElement;
      $("modal").classList.remove("hidden");
      $("pad").inert = true; $("settings").inert = true;  // Tab stays inside the sheet
      $("modal-body").scrollTop = 0; $("modal-title").focus();
    }
    return $("modal-body");
  }
  function closeSheet() {
    if ($("modal").contains(document.activeElement)) document.activeElement.blur();  // lets a half-typed field save
    $("modal").classList.add("hidden"); $("modal-body").innerHTML = "";
    $("settings").inert = false; $("pad").inert = !$("settings").classList.contains("hidden");  // Settings may be open under it
    const back = sheetFrom && sheetFrom.isConnected ? sheetFrom : document.querySelector($("pad").inert ? "#settings button" : "#scroll .view:not(.hidden) button");  // redrawn meanwhile
    if (back) back.focus({ preventScroll: true });
    sheetFrom = null;
  }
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
      return `<label class="field" data-fk="${x.key}">${esc(x.label)}${input}${x.hint ? `<span class="c-hint">${esc(x.hint)}</span>` : ""}</label>`;
    }).join("");
    const body = openSheet(title, `<div class="form">${f}</div>
      <div class="c-acts">${C.button(saveLabel, { kind: "primary", size: 38, attrs: 'data-f="save"' })}${onDelete ? C.button("Delete", { kind: "ghost", size: 38, attrs: 'data-f="del"' }) : ""}</div>${extra}`);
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
      body.onchange = sync; sync();
    }
    const first = body.querySelector("[data-k]"); if (first) first.focus();
    return body;
  }

  // Shared with clients.js and money.js.
  Object.assign(M, { money, day, copy, openSheet, closeSheet, form });

  /** A question before something that can't be undone. Closing the sheet means no. */
  function ask(title, text, yes, onYes) {
    const body = openSheet(title, `<p class="cl-sub">${esc(text)}</p><div class="c-acts">${C.button(yes, { kind: "primary", size: 38, attrs: 'data-q="yes"' })}${C.button("Cancel", { kind: "ghost", size: 38, attrs: 'data-q="no"' })}</div>`);
    body.onclick = (e) => {
      const b = e.target.closest("[data-q]"); if (!b) return;
      closeSheet();
      if (b.dataset.q === "yes") onYes();
    };
  }
  M.ask = ask;

  // ============================================================ CALL NOTES
  async function openMeeting(id) {
    const n = await api("GET", `/api/meetings/${id}`);
    const at = (s) => `${pad2(Math.floor(s / 60))}:${pad2(Math.floor(s % 60))}`;
    const when = new Date(n.start_ts * 1000);
    const text = [`${n.title || "Call"} (${when.toLocaleString()})`, n.summary ? "\nSummary\n" + n.summary : "",
      n.decisions.length ? "\nDecisions\n" + n.decisions.map((x) => "- " + x).join("\n") : "",
      n.actions.length ? "\nAction items\n" + n.actions.map((a) => `- ${a.title} (${a.owner === "me" ? "me" : "them"}${a.due ? ", " + a.due : ""})`).join("\n") : ""].join("\n");
    const actions = (title, list) => (list.length ? C.sectionHeader(title, { count: list.length }) + list.map((a) => C.lineRow({ title: a.title, metaHTML: a.due ? esc(a.due) : "",
      rightHTML: a.task_id ? C.chip("In your tasks", "ok") : "" })).join("") : "");
    const body = openSheet(n.title || "Call notes", `
      <p class="cl-sub">${esc(when.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" }))} ${M.clock(when)} · ${n.minutes} min${n.client ? " · " + esc(n.client) : ""}</p>
      ${n.error ? `<div class="c-warn"><b>The notes aren't complete</b><p>${esc(n.error)}</p></div>` : ""}
      ${n.summary ? C.aiStrip({ textHTML: esc(n.summary) }) : ""}
      ${n.decisions.length ? C.sectionHeader("Decisions") + `<ul class="tm-points">${n.decisions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
      ${actions("You said you'd do", n.actions.filter((a) => a.owner === "me"))}${actions("They said they'd do", n.actions.filter((a) => a.owner !== "me"))}
      ${n.transcript.length ? C.collapsedRow("Transcript", { attrs: 'data-mt="tr"' }) + `<div class="mt-tr hidden">${n.transcript.map((x) => `<p><span>${at(x.t)}</span><b class="${x.who === "You" ? "you" : ""}">${esc(x.who)}</b>${esc(x.text)}</p>`).join("")}</div>` : ""}
      <div class="c-acts cl-foot">${C.button("Copy notes", { icon: "copy", attrs: 'data-mt="copy"' })}${C.button("Delete", { kind: "ghost", attrs: 'data-mt="del"' })}</div>`);
    body.onclick = async (e) => {
      const b = e.target.closest("[data-mt]"); if (!b) return;
      if (b.dataset.mt === "copy") return copy(text, "Notes copied");
      if (b.dataset.mt === "tr") {
        const hidden = body.querySelector(".mt-tr").classList.toggle("hidden");
        b.setAttribute("aria-expanded", String(!hidden));
        b.querySelector(".c-chev").outerHTML = ic(hidden ? "down" : "up", "c-chev");
        return;
      }
      await api("DELETE", `/api/meetings/${id}`); closeSheet(); M.refresh(true);
      showUndo("Call notes deleted", () => api("POST", `/api/meetings/${id}/restore`).then(() => M.refresh(true)));
    };
  }
  M.openMeeting = openMeeting;

  // =============================================================== RESTORE
  async function openRestore() {
    const list = await api("GET", "/api/backups");
    const size = (n) => n > 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
    const made = (b) => { const d = new Date(b.mtime * 1000); return `${d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" })}, ${M.clock(d)}`; };
    const title = "Restore from a backup";
    if (!list.length) return openSheet(title, C.empty("No backups found.", "Margin makes one every day. You can also make one now in Settings › Backups."));
    const body = openSheet(title, `
      <p class="cl-sub">Pick a copy. Margin checks it first, then uses it the next time it starts. What you have now is kept as a file in the data folder.</p>
      ${C.sectionHeader("Copies", { count: list.length })}
      <div role="radiogroup" aria-label="Copies">${list.map((b, i) => `<label class="c-line rs"><input type="radio" name="rb" value="${i}"><span class="body"><span class="title">${esc(made(b))}</span>
        <span class="c-meta"><span>${esc(b.kind.replace(/^./, (c) => c.toUpperCase()))}</span><span class="sep">·</span><span>${size(b.size)}</span><span class="c-one" title="${esc(b.path)}">${esc(b.path)}</span></span></span></label>`).join("")}</div>
      <div id="rs-act"></div>`);
    const pick = () => { const r = body.querySelector("input[name=rb]:checked"); return r && list[r.value]; };
    body.onchange = (e) => {
      if (e.target.name !== "rb") return;
      const item = pick();
      $("rs-act").innerHTML = `<div class="c-warn"><b>Replace everything in Margin with this copy?</b><p>Anything you added after ${esc(made(item))} won't be in it. Your current data is kept aside as a file.</p>
        ${item.encrypted ? '<label class="field">Passphrase for this copy<input id="rs-pass" type="password" autocomplete="off"></label>' : ""}
        <div class="c-acts">${C.button("Restore this copy", { kind: "strong", attrs: 'data-rs="go"' })}</div></div>`;
      $("rs-act").scrollIntoView({ block: "nearest" });
    };
    body.onclick = async (e) => {
      const b = e.target.closest("[data-rs]"), item = pick(); if (!b || !item) return;
      b.disabled = true; b.innerHTML = '<span class="spin"></span>Checking the copy…';
      try {
        const r = await api("POST", "/api/restore", { path: item.path, passphrase: ($("rs-pass") || {}).value || "" });
        openSheet("Ready to restore", `<p class="cl-sub">The copy is fine: ${r.counts.notes} notes, ${r.counts.tasks} tasks and ${r.counts.clients} clients.</p>
          <div class="c-warn"><b>One step left</b><p>Quit Margin from its icon near the clock, then open it again. It starts with this copy.</p></div>`);
        M.refresh(true);
      } catch (err) { toastMsg(err.message); b.disabled = false; b.textContent = "Restore this copy"; }
    };
  }
  M.openRestore = openRestore;

  // ================================================================= SEARCH
  let searchSeq = 0;
  M.search = async (q) => {
    q = q.trim();
    const card = $("answer"), a = $("answer-a"), meta = $("answer-meta");
    if (!q) { card.classList.add("hidden"); return; }
    const mine = ++searchSeq;
    card.classList.remove("hidden"); card.classList.add("searching");
    $("answer-q").textContent = `Search: ${q}`;
    a.innerHTML = '<span class="spin"></span>Searching by meaning…';
    meta.textContent = "";
    $("answer-f").classList.remove("hidden");
    try {
      const r = await api("GET", "/api/search?q=" + encodeURIComponent(q));
      if (mine !== searchSeq) return;
      a.innerHTML = r.results.length ? r.results.map((x) => C.lineRow({ title: x.label, attrs: `data-kind="${esc(x.kind)}" data-ref="${esc(x.ref)}"`,
        metaHTML: x.snippet && x.snippet !== x.label ? `<span class="c-one">${esc(x.snippet)}</span>` : "", rightHTML: C.chip(x.kind_label) })).join("") : "Nothing close enough. Try other words.";
      meta.textContent = `${r.indexed} items searched`;
    } catch (err) { if (mine === searchSeq) a.textContent = err.message; }
  };
  $("answer-a").addEventListener("click", (e) => {
    const r = e.target.closest("[data-kind]"); if (!r) return;
    const kind = r.dataset.kind, ref = r.dataset.ref;
    const flash = (sel) => setTimeout(() => { const el = document.querySelector(sel); if (el) { el.scrollIntoView({ block: "center" }); el.classList.add("flash"); } }, 250);
    if (kind === "note") { $("note-search").value = ""; M.switchTab("notes"); M.refresh(true); flash(`[data-note="${ref}"]`); }
    else if (kind === "task") { M.planner.state.view = "list"; M.switchTab("tasks"); M.refresh(true); flash(`#v-tasks .task[data-id="${ref}"]`); }
    else if (kind === "client") { M.switchTab("clients"); M.openClient(Number(ref)); }
    else if (["prompt", "snippet", "experiment", "reading"].includes(kind)) M.openTool(kind, Number(ref));
    else M.switchTab("day");
  });
})();
