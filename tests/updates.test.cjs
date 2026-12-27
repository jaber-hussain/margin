// Run with node --test tests/updates.test.cjs. No network, installers or real profiles.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const ui = path.join(__dirname, "../margin/ui");
const source = fs.readFileSync(path.join(ui, "updates.js"), "utf8");
const html = fs.readFileSync(path.join(ui, "index.html"), "utf8");
const flush = () => new Promise(resolve => setImmediate(resolve));

async function setup() {
  const calls = [], store = new Map(), controls = {};
  const state = { next: "2.0.0", blocked: "", time: 1, calls };
  const get = id => {
    assert.ok(html.includes('id="' + id + '"'), id);
    return controls[id] ||= { classList: { toggle(_, hidden) { this.hidden = hidden; } }, getClientRects: () => [1] };
  };
  const bridge = { async invoke(name, args) {
    calls.push([name, args]);
    if (name === "app_info") return { version: "1.0.0", updates: true };
    if (name === "check_update") return state.next;
    if (name === "download_update") return state.onDownload?.();
  }};
  vm.runInNewContext(source, {
    window: { __TAURI__: { core: bridge } },
    document: { getElementById: get, body: {} },
    M: { updateBlocker: () => state.blocked },
    Date: { now: () => state.time },
    localStorage: { getItem: k => store.get(k) || null, setItem: (k,v) => store.set(k,v) },
    setInterval: fn => { state.tick = fn; },
  });
  await flush();
  state.get = id => get("update-" + id);
  state.click = id => state.get(id).onclick();
  return state;
}

test("manual checks, local reminder and skip never install or opt into checks", async () => {
  const s = await setup();
  s.tick();
  assert.deepEqual(s.calls.map(c => c[0]), ["app_info"]);
  await s.click("check");
  s.click("remind");
  assert.ok(s.get("offer").classList.hidden);
  s.time += 86400000;
  s.tick();
  assert.ok(!s.get("offer").classList.hidden);
  assert.equal(s.calls.length, 2);
  s.click("skip");
  const auto = s.get("auto");
  auto.checked = true;
  auto.onchange();
  await flush();
  assert.ok(s.get("offer").classList.hidden);
  s.next = "2.1.0";
  s.time += 86400000;
  s.tick();
  await flush();
  assert.ok(!s.get("offer").classList.hidden);
  auto.checked = false;
  auto.onchange();
  const count = s.calls.length;
  s.time += 86400000;
  s.tick();
  assert.equal(s.calls.length, count);
  assert.ok(s.calls.slice(1).every(c => c[0] === "check_update"));
});

test("draft before or during download blocks installation", async () => {
  const s = await setup();
  await s.click("check");
  s.blocked = "draft";
  await s.click("now");
  assert.equal(s.calls.length, 2);
  s.blocked = "";
  s.onDownload = () => { s.blocked = "recording"; };
  await s.click("now");
  assert.equal(s.calls.at(-1)[1].installNow, false);
});

test("failed download releases controls and a new explicit click is required", async () => {
  const s = await setup();
  await s.click("check");
  s.onDownload = () => { throw Error("invalid signature"); };
  await s.click("now");
  assert.equal(s.calls.at(-1)[0], "download_update");
  assert.match(s.get("status").textContent, /invalid signature/);
  assert.ok(!s.get("now").disabled);
  s.onDownload = null;
  await s.click("now");
  assert.equal(s.calls.at(-1)[0], "finish_update");
  assert.equal(s.calls.at(-1)[1].installNow, true);
});
