/* A check may offer a release. Only the Update now click can install one. */
(() => {
  "use strict";
  const bridge = window.__TAURI__?.core;
  if (!bridge) return;
  const el = name => document.getElementById("update-" + name);
  const day = 86400000;
  let version = "", busy = false, available = false, current = "";
  const status = text => { el("status").textContent = text; };
  function read(key) {
    try { return localStorage.getItem("margin.updates." + key); }
    catch { return null; }
  }
  function save(key, value) {
    try { localStorage.setItem("margin.updates." + key, String(value)); return true; }
    catch { status("Could not save this choice on your device."); return false; }
  }
  function lock(value) {
    busy = value;
    for (const name of ["check", "now", "remind", "later", "skip"]) el(name).disabled = value;
  }
  function offer(next) {
    version = next;
    el("summary").textContent = next ? "Margin " + next + " is available" : current;
    el("title").textContent = el("summary").textContent;
    el("banner").classList.toggle("hidden", !next);
    el("offer").classList.toggle("hidden", !next);
  }
  function remind() {
    const pending = read("reminder");
    if (!pending || busy || Date.now() < Number(read("later"))) return;
    save("reminder", "");
    if (read("from") === current && pending !== read("skip")) {
      offer(pending);
      status("Installed · " + current);
    }
  }
  async function check(manual) {
    if (!available || busy || (!manual && (!el("auto").checked || Date.now() < Number(read("next"))))) return;
    lock(true);
    if (manual) status("Checking GitHub…");
    try {
      const next = await bridge.invoke("check_update");
      if (!manual && !el("auto").checked) return;
      if (el("auto").checked) save("next", Date.now() + day);
      if (!manual && next && (read("skip") === next ||
          (read("reminder") === next && Date.now() < Number(read("later"))))) return;
      save("reminder", "");
      offer(next || "");
      status(next ? "Installed · " + current : "You’re up to date.");
    } catch (err) {
      if (manual) status(String(err));
      else save("next", Date.now() + 3600000);
    } finally { lock(false); }
  }
  el("auto").onchange = () => {
    const auto = el("auto");
    if (!save("auto", auto.checked)) { auto.checked = read("auto") === "true"; return; }
    if (auto.checked) check(false);
    else status("Automatic checks are off.");
  };
  el("check").onclick = () => check(true);
  el("review").onclick = () => M.openSettings("updates");
  el("remind").onclick = el("later").onclick = () => {
    if (busy || !save("later", Date.now() + day) || !save("skip", "") ||
        !save("from", current) || !save("reminder", version)) return;
    offer("");
    status("We’ll remind you tomorrow.");
  };
  el("skip").onclick = () => {
    if (busy || !save("skip", version) || !save("reminder", "")) return;
    offer("");
    status("Version skipped. Check manually to see it again.");
  };
  el("now").onclick = async () => {
    if (busy || !version) return;
    const blocked = M.updateBlocker();
    if (blocked) return status(blocked);
    lock(true);
    status("Downloading and verifying Margin " + version + "…");
    try {
      await bridge.invoke("download_update", { version });
      const reason = M.updateBlocker() || (el("now").getClientRects().length === 0 &&
        "Update paused. Return here and choose Update now when ready.");
      if (reason) {
        await bridge.invoke("finish_update", { installNow: false });
        return status(reason);
      }
      status("Closing Margin and backing up…");
      document.body.inert = true;
      await bridge.invoke("finish_update", { installNow: true });
    } catch (err) { status(String(err)); }
    finally { document.body.inert = false; lock(false); }
  };
  bridge.invoke("app_info").then(info => {
    current = "Margin " + info.version;
    offer("");
    if (!info.updates) return status("In-app updates are unavailable in this build.");
    available = true;
    el("auto").disabled = false;
    el("auto").checked = read("auto") === "true";
    lock(false);
    const tick = () => { remind(); check(false); };
    tick();
    setInterval(tick, 15 * 60000);
  }).catch(() => status("Could not load update settings."));
})();
