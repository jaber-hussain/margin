/* Shared components (docs/DESIGN.md › Components). Small render helpers that return HTML strings,
   plus Menu, which needs behaviour (keyboard, outside click). Styles: css/components.css. */
(function () {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  /** 36×36 icon-only button; label is required (aria-label + tooltip). */
  function iconButton({ icon, label, id = "", attrs = "" }) {
    return `<button type="button" class="c-icon-btn" ${id ? `id="${id}"` : ""} aria-label="${esc(label)}" title="${esc(label)}" ${attrs}>${window.ic(icon)}</button>`;
  }

  /** Keyboard keys, e.g. keyHint(["Ctrl", "Alt", "Space"]). */
  function keyHint(keys) {
    return `<span class="c-keys">${keys.map((k) => `<kbd class="c-key">${esc(k)}</kbd>`).join("")}</span>`;
  }

  /** A pop-up menu under `anchor`. items: [{ id, label, icon?, swatch?, keys?, on? }]. onPick(id). Arrow keys move, Esc closes. */
  let openMenu = null;
  function menu(anchor, items, onPick) {
    closeMenu();
    const el = document.createElement("div");
    el.className = "c-menu";
    el.setAttribute("role", "menu");
    el.innerHTML = items.map((it) => `<button type="button" role="menuitem" data-id="${esc(it.id)}" class="${it.on ? "on" : ""}">
      ${it.icon ? window.ic(it.icon) : ""}${it.swatch ? `<i class="c-swatch ${esc(it.swatch)}" aria-hidden="true"></i>` : ""}<span>${esc(it.label)}</span>${it.keys ? keyHint(it.keys) : ""}</button>`).join("");
    document.body.appendChild(el);
    const r = anchor.getBoundingClientRect();
    const w = el.offsetWidth;
    const below = window.innerHeight - r.bottom - 14, above = r.top - 14;  // open upwards when there's more room there
    const up = el.offsetHeight > below && above > below;
    el.style.maxHeight = Math.round(Math.max(120, up ? above : below)) + "px";
    el.style.top = Math.round(up ? Math.max(8, r.top - 6 - el.offsetHeight) : r.bottom + 6) + "px";
    el.style.left = Math.round(Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8))) + "px";
    anchor.setAttribute("aria-expanded", "true");
    const btns = [...el.querySelectorAll("button")];
    const close = (refocus) => {
      el.remove(); anchor.setAttribute("aria-expanded", "false");
      document.removeEventListener("pointerdown", outside, true);
      openMenu = null;
      if (refocus) anchor.focus();
    };
    const outside = (e) => { if (!el.contains(e.target) && !anchor.contains(e.target)) close(false); };
    document.addEventListener("pointerdown", outside, true);
    el.addEventListener("click", (e) => {
      const b = e.target.closest("button"); if (!b) return;
      close(false); onPick(b.dataset.id);
    });
    el.addEventListener("keydown", (e) => {
      const i = btns.indexOf(document.activeElement);
      if (e.key === "ArrowDown") { e.preventDefault(); btns[(i + 1) % btns.length].focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); btns[(i - 1 + btns.length) % btns.length].focus(); }
      else if (e.key === "Home") { e.preventDefault(); btns[0].focus(); }
      else if (e.key === "End") { e.preventDefault(); btns[btns.length - 1].focus(); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(true); }
      else if (e.key === "Tab") close(false);
    });
    btns[0].focus();
    openMenu = { el, close };
  }
  function closeMenu() { if (openMenu) openMenu.close(false); }

  /** Button: kind primary | secondary | ghost | strong (the action on an amber card); size 38 | 32 | 28. */
  function button(label, { kind = "secondary", size = 32, icon = "", attrs = "" } = {}) {
    return `<button type="button" class="c-btn c-btn-${kind} c-h${size}" ${attrs}>${icon ? window.ic(icon) : ""}<span>${esc(label)}</span></button>`;
  }

  /** Section heading: title · count, optional status on the right (rightHTML is trusted markup). */
  function sectionHeader(title, { count = null, rightHTML = "", rightCls = "" } = {}) {
    return `<div class="c-sec"><h2 class="c-sec-t">${esc(title)}${count != null ? `<span class="c-sec-n"> · ${count}</span>` : ""}</h2>${rightHTML ? `<span class="c-sec-r ${rightCls}">${rightHTML}</span>` : ""}</div>`;
  }

  function chip(text, cls = "") { return text ? `<span class="c-chip ${cls}">${esc(text)}</span>` : ""; }

  /** Task row. metaHTML is trusted markup; the .task / .body / .title classes keep the shared task actions working. */
  function taskRowContent({ title, metaHTML = "", chipText = "", done = false, menu = true }) {
    return `<button type="button" class="c-check" data-act="toggle" aria-label="${done ? "Not done" : "Mark done"}: ${esc(title)}" aria-pressed="${done}">${window.ic("check")}</button>
      <div class="body"><div class="title" data-act="title">${esc(title)}</div>${metaHTML ? `<div class="c-meta">${metaHTML}</div>` : ""}</div>
      ${chip(chipText)}
      ${menu ? `<button type="button" class="c-icon-btn c-row-more" data-act="row-menu" aria-label="More for ${esc(title)}" aria-haspopup="menu" aria-expanded="false">${window.ic("more")}</button>` : ""}`;
  }
  function taskRow(task) {
    return `<div class="task c-row ${task.done ? "is-done" : ""}" data-id="${task.id}">${taskRowContent(task)}</div>`;
  }

  /** Person row: avatar initial, name · company, meta line, one action on the right (trusted markup). */
  function personRow({ id, name, company = "", metaHTML = "", tone = "", rightHTML = "" }) {
    return `<div class="c-person">
      <span class="c-avatar ${tone}" aria-hidden="true">${esc((name || "?").trim()[0].toUpperCase())}</span>
      <div class="body"><button type="button" class="c-person-name" data-open-client="${id}">${esc(name)}${company ? `<span> · ${esc(company)}</span>` : ""}</button>
        <div class="c-meta">${metaHTML}</div></div>
      <div class="c-person-r">${rightHTML}</div>
    </div>`;
  }

  /** "Do this first": label, status on the right, title, one line of context, then the actions (trusted markup). */
  function heroCard({ id, label = "Do this first", statusHTML = "", statusCls = "", title, desc = "", actionsHTML = "" }) {
    return `<section class="c-hero" data-id="${id}" aria-label="${esc(label)}">
      <div class="c-hero-top"><span class="c-hero-l">${esc(label)}</span><span class="c-hero-s ${statusCls}">${statusHTML}</span></div>
      <h2 class="c-hero-t">${esc(title)}</h2>
      ${desc ? `<p class="c-hero-d">${esc(desc)}</p>` : ""}
      <div class="c-hero-a">${actionsHTML}</div>
    </section>`;
  }

  /** AI strip: one sentence, an optional line under it, a dismiss ×. textHTML and subHTML are trusted markup. */
  function aiStrip({ textHTML, subHTML = "", dismissAttrs = "" }) {
    return `<section class="c-ai" aria-label="From your local AI">${window.ic("sparkles")}
      <div class="c-ai-b"><p>${textHTML}</p>${subHTML ? `<div class="c-ai-sub">${subHTML}</div>` : ""}</div>
      ${dismissAttrs ? `<button type="button" class="c-icon-btn c-ai-x" aria-label="Dismiss" title="Dismiss" ${dismissAttrs}>${window.ic("x")}</button>` : ""}
    </section>`;
  }

  /** Planned minutes against minutes left; what doesn't fit is drawn as amber stripes. */
  function capacityBar(planned, left) {
    const total = Math.max(planned, left, 1);
    const fit = Math.min(planned, left) / total * 100, over = Math.max(0, planned - left) / total * 100;
    return `<div class="c-cap" aria-hidden="true"><span class="c-cap-fit" style="width:${fit.toFixed(1)}%"></span>${over ? `<span class="c-cap-over" style="width:${over.toFixed(1)}%"></span>` : ""}</div>`;
  }

  /** One row standing in for a hidden list ("2 done today", "Activity log · 14 entries"). */
  function collapsedRow(label, { tone = "", icon = "", expanded = false, attrs = "" } = {}) {
    return `<button type="button" class="c-collapsed ${tone}" aria-expanded="${expanded}" ${attrs}>${icon ? window.ic(icon) : ""}<span>${esc(label)}</span>${window.ic(expanded ? "up" : "down", "c-chev")}</button>`;
  }

  /** Underline sub-tabs. items: [[key, label]]; attr names the data attribute the screen listens for. */
  function subTabs(items, active, attr, rightHTML = "") {
    return `<div class="c-subtabs"><div role="tablist">${items.map(([k, l]) => `<button type="button" role="tab" aria-selected="${k === active}" class="${k === active ? "on" : ""}" ${attr}="${esc(k)}">${esc(l)}</button>`).join("")}</div>${rightHTML ? `<span class="c-subtabs-r">${rightHTML}</span>` : ""}</div>`;
  }

  /** AI suggestion: one sentence with its own buttons (the AI suggests, you decide). */
  function aiSuggestion({ textHTML, actionsHTML }) {
    return `<section class="c-ai c-ai-sug" aria-label="Suggestion">${window.ic("sparkles")}<div class="c-ai-b"><p>${textHTML}</p><div class="c-ai-acts">${actionsHTML}</div></div></section>`;
  }

  /** Plan row: drag handle, title + meta, a duration button, then ONE action (trusted markup). state: "" | "wont". */
  function planRow({ id, title, metaHTML = "", durHTML = "", actionHTML = "", state = "" }) {
    return `<div class="c-plan ${state}" draggable="true" data-tid="${id}">
      <span class="c-grip" title="Drag to reorder (or Alt+↑ / Alt+↓)">${window.ic("grip")}</span>
      <div class="body"><div class="title">${esc(title)}</div>${metaHTML ? `<div class="c-meta">${metaHTML}</div>` : ""}</div>
      ${durHTML}${actionHTML}
    </div>`;
  }

  /** One figure with its label under it. */
  function statTile(value, label) { return `<div class="c-tile"><div class="c-tile-v">${esc(value)}</div><div class="c-tile-l">${esc(label)}</div></div>`; }

  /** A name, its value on the right, and a bar (pct 0..100). tone: "" | "quiet" | "warn". */
  function barRow({ name, value, pct, tone = "" }) {
    return `<div class="c-bar ${tone}"><span class="c-bar-n">${esc(name)}</span><span class="c-bar-v">${esc(value)}</span><div class="c-bar-t" aria-hidden="true"><span style="width:${Math.max(1, Math.min(100, pct)).toFixed(1)}%"></span></div></div>`;
  }

  /** A stretch of time drawn as one bar. segments: [{ kind, start, end, title }]; ticks: [{ pos 0..1, label }];
      legend: [{ kind, name, text }]. kind: client | coding | calls | job | admin | away. `label` says it in words. */
  function timelineBar({ from, to, segments, ticks = [], legend = [], label }) {
    const pct = (s) => (Math.max(0, Math.min(1, s)) * 100).toFixed(2) + "%";
    return `<div class="c-tl" role="img" aria-label="${esc(label)}">${segments.map((s) => `<span class="k-${s.kind}" title="${esc(s.title)}" style="left:${pct((s.start - from) / (to - from))};width:${pct((s.end - s.start) / (to - from))}"></span>`).join("")}</div>
      <div class="c-tl-x" aria-hidden="true">${ticks.map((t) => `<span class="${t.pos <= 0 ? "first" : t.pos >= 1 ? "last" : ""}" style="left:${pct(t.pos)}">${esc(t.label)}</span>`).join("")}</div>
      <ul class="c-tl-l">${legend.map((l) => `<li><i class="k-${l.kind}"></i>${esc(l.name)} ${esc(l.text)}</li>`).join("")}</ul>`;
  }

  /** One line in a list: title, meta under it, something on the right (trusted markup). With `attrs` it is a button;
      add `actionHTML` when the row also has a button of its own (the title then opens the row). */
  function lineRow({ title, metaHTML = "", rightHTML = "", attrs = "", chevron = false, actionHTML = "" }) {
    if (actionHTML) return `<div class="c-line c-line-2"><span class="body"><button type="button" class="c-line-open" ${attrs}><span class="title">${esc(title)}</span></button>${metaHTML ? `<span class="c-meta">${metaHTML}</span>` : ""}</span>${rightHTML}<span class="c-line-act">${actionHTML}</span></div>`;
    const inner = `<span class="body"><span class="title">${esc(title)}</span>${metaHTML ? `<span class="c-meta">${metaHTML}</span>` : ""}</span>${rightHTML}${chevron ? window.ic("right", "c-chev") : ""}`;
    return attrs ? `<button type="button" class="c-line" ${attrs}>${inner}</button>` : `<div class="c-line">${inner}</div>`;
  }

  /** One series over time as columns. items: [{ label, value, text }]; the last one is "now". The highest and the last
      show their value, the others on hover. `label` says it all in words. */
  function columnChart({ items, label }) {
    const max = Math.max(1, ...items.map((i) => i.value)), top = items.findIndex((i) => i.value === max);
    return `<div class="c-cols" role="img" aria-label="${esc(label)}">${items.map((i, n) => `<div class="${n === items.length - 1 ? "now" : ""} ${i.value && (n === top || n === items.length - 1) ? "show" : ""}">
      <span class="c-cols-b"><b>${esc(i.text)}</b><i style="height:${((Math.max(0, i.value) / max) * 72).toFixed(1)}px"></i></span><span class="c-cols-l">${esc(i.label)}</span></div>`).join("")}</div>`;
  }

  /** Something running now: a focus timer or a call being recorded. bodyHTML and rightHTML are trusted markup. */
  function liveCard({ icon = "", rec = false, plain = false, title, rightHTML = "", bodyHTML = "" }) {
    return `<div class="c-live ${plain ? "plain" : ""}"><div class="c-live-top">${rec ? '<span class="c-rec" aria-hidden="true"></span>' : window.ic(icon)}<span class="title">${esc(title)}</span>${rightHTML}</div>${bodyHTML}</div>`;
  }

  /** What a list says when there is nothing in it: a bold line and what to do about it (html is trusted markup). */
  function empty(title, html = "") { return `<div class="c-empty"><b>${esc(title)}</b>${html ? `<span>${html}</span>` : ""}</div>`; }

  /** Text from the local AI, with its Markdown (## headings, **bold**, lists, ---, tables, code) shown as formatting.
      Everything is escaped first, so the text can never add markup of its own; links stay plain text. */
  function richText(text) {
    const inline = (s) => {
      const code = [];
      return esc(s).replace(/`([^`]+)`/g, (_, c) => `\u0001${code.push(c) - 1}\u0001`)
        .replace(/\*\*\*(?=\S)(.+?)\*\*\*/g, "<b><em>$1</em></b>").replace(/\*\*(?=\S)(.+?)\*\*/g, "<b>$1</b>").replace(/(^|[^\w_])__(?=\S)(.+?)__(?!\w)/g, "$1<b>$2</b>")
        .replace(/(^|[^\w*])\*(?=[^\s*])([^*]*[^\s*])\*(?![\w*])/g, "$1<em>$2</em>").replace(/~~(?=\S)(.+?)~~/g, "$1")
        .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, "$1 ($2)").replace(/\\([*_#`~-])/g, "$1")
        .replace(/\u0001(\d+)\u0001/g, (_, i) => `<code>${code[i]}</code>`);
    };
    const lines = String(text ?? "").replace(/[\r\u0001]/g, "").replace(/\t/g, "    ").split("\n");
    const ITEM = /^( *)(?:([-*+•])|(\d{1,3})[.)]) +(.*)$/, HEAD = /^ {0,3}(#{1,6}) +(.+?)(?: +#+)? *$/, RULE = /^ {0,3}([-*_])(?: *\1){2,} *$/, FENCE = /^ *(```|~~~)/, ROW = /^ *\|.*\| *$/;
    const special = (l) => !l.trim() || HEAD.test(l) || RULE.test(l) || ITEM.test(l) || FENCE.test(l) || ROW.test(l) || /^ *> ?/.test(l);
    let html = "", i = 0;
    const lists = [];  // open lists: { indent, tag }
    const closeLists = (to = -1) => { while (lists.length && lists[lists.length - 1].indent > to) html += `</li></${lists.pop().tag}>`; };
    while (i < lines.length) {
      const l = lines[i]; let m;
      if (FENCE.test(l)) {
        const end = l.match(FENCE)[1], body = []; i++;
        while (i < lines.length && !lines[i].trim().startsWith(end)) body.push(lines[i++]);
        i++; html += `<pre tabindex="0">${esc(body.join("\n"))}</pre>`;
      } else if (!l.trim()) i++;
      else if (RULE.test(l)) { closeLists(); html += "<hr>"; i++; }
      else if ((m = l.match(HEAD))) { closeLists(); html += `<h4${m[1].length > 2 ? ' class="sub"' : ""}>${inline(m[2].replace(/^\*\*(.+)\*\*$/, "$1"))}</h4>`; i++; }
      else if ((m = l.match(ITEM))) {
        const indent = m[1].length, tag = m[3] ? "ol" : "ul";
        while (lists.length > 1 && lists[lists.length - 1].indent > indent + 1) closeLists(lists[lists.length - 2].indent);
        let top = lists[lists.length - 1];
        if (top && indent <= top.indent + 1 && top.tag !== tag) { closeLists(top.indent - 1); top = lists[lists.length - 1]; }
        if (!top || indent > top.indent + 1) { lists.push({ indent, tag }); html += `<${tag}${m[3] && m[3] !== "1" ? ` start="${m[3]}"` : ""}><li>`; }
        else html += "</li><li>";
        const body = [m[4]]; i++;
        while (i < lines.length && !special(lines[i])) body.push(lines[i++].trim());
        html += inline(body.join("\n")).replace(/\n/g, "<br>");
      } else if (ROW.test(l)) {
        closeLists(); const rows = [];
        while (i < lines.length && ROW.test(lines[i])) rows.push(lines[i++].trim().slice(1, -1).split("|").map((c) => c.trim()));
        const head = rows[1] && rows[1].every((c) => /^:?-+:?$/.test(c)) ? rows.splice(0, 2)[0] : null;
        html += `<div class="c-rich-t" tabindex="0"><table>${head ? `<thead><tr>${head.map((c) => `<th scope="col">${inline(c)}</th>`).join("")}</tr></thead>` : ""}<tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`;
      } else {
        const quote = /^ *> ?/.test(l), body = [];
        if (!/^ /.test(l)) closeLists();
        while (i < lines.length && (quote ? /^ *> ?/.test(lines[i]) : !body.length || !special(lines[i]))) body.push(lines[i++].replace(/^ *> ?/, "").trim());
        const p = `<p>${inline(body.join("\n")).replace(/\n/g, "<br>")}</p>`;
        html += quote ? `<blockquote>${p}</blockquote>` : p;
      }
    }
    closeLists();
    return `<div class="c-rich">${html}</div>`;
  }

  window.C = { richText, liveCard, empty, columnChart, lineRow, statTile, barRow, timelineBar, subTabs, aiSuggestion, planRow, esc, iconButton, keyHint, menu, closeMenu, button, sectionHeader, chip, taskRow, taskRowContent, personRow, heroCard, aiStrip, capacityBar, collapsedRow };
})();
