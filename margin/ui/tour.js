// A practice session owns only its DOM. Never send its text to capture,
// reminders, AI or settings, even when replaying over a populated workspace.
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const tour = $("tour"), action = $("tour-action"), error = $("tour-error");
  const lessons = [
    ["note", "Capture a note", "Type a thought and press Enter. Plain text goes to Notes.", "My favorite coffee shop"],
    ["task", "Make a task", "That was a note. Now start with “todo:” to put an action on your Tasks list.", "todo: Buy coffee"],
    ["reminder", "Set a reminder", "Task recognized. Next, include a time so Margin knows when to remind you.", "Call Mom tomorrow at 5pm"],
  ];

  M.startTour = function () {
    if (!tour.classList.contains("hidden")) return;
    const replay = !$("settings").classList.contains("hidden");
    const { hotkey, settings } = M.state();
    const top = settings.placement === "top";
    let task = "";
    $("pad").inert = true;
    $("settings").inert = true;
    tour.classList.remove("hidden");

    function leave() {
      tour.classList.add("hidden");
      action.replaceChildren();
      $("tour-step").replaceChildren();
      error.textContent = "";
      $("tour-skip").onclick = null;
      $("settings").inert = false;
      $("pad").inert = replay;
      if (replay) $("st-index").querySelector('[data-st="tour"]')?.focus();
      else $("cap").focus();
    }
    $("tour-skip").onclick = leave;

    function show(step, title, tip, html) {
      error.textContent = "";
      $("tour-progress").innerHTML = Array.from({ length: 6 }, (_, i) =>
        `<span class="${i < step ? "filled" : ""}"></span>`).join("");
      $("tour-step").innerHTML = `<p class="c-meta">${step > 6 ? "Complete" : `Step ${step} of 6`}</p>
        <h3 id="tour-title">${M.esc(title)}</h3><p class="st-p" id="tour-tip">${M.esc(tip)}</p>`;
      action.innerHTML = html;
      const target = action.querySelector("input,button");
      target.setAttribute("aria-describedby", "tour-title tour-tip");
      target.focus();
      tour.querySelector(".sheet-body").scrollTop = 0;
    }
    function button(step, title, tip, label, next) {
      show(step, title, tip, `<button type="button" class="c-btn c-btn-primary c-h38">${label}</button>`);
      action.querySelector("button").onclick = next;
    }
    function practice(index) {
      const [kind, title, tip, example] = lessons[index];
      show(index + 2, title, tip, `<form autocomplete="off">
        <label class="field">Practice capture
          <input id="tour-input" placeholder="${M.esc(example)}" required>
        </label>
        <div class="c-acts">
          <button type="button" class="c-btn c-btn-secondary c-h32">Use example</button>
          <button type="submit" class="c-btn c-btn-primary c-h32">Try ${kind}</button>
        </div>
      </form>`);
      const form = action.querySelector("form"), input = $("tour-input");
      form.querySelector("button").onclick = () => {
        input.value = example;
        error.textContent = "";
        input.focus();
      };
      form.onsubmit = async e => {
        e.preventDefault();
        if (input.readOnly) return;
        const text = input.value.trim();
        if (!text) { error.textContent = "Enter some text or choose Use example."; input.focus(); return; }
        input.readOnly = true;
        form.querySelector("button").disabled = true;
        try {
          const guess = await M.api("POST", "/api/capture/preview", { text });
          // Skip, Escape or replay can replace this form during the request.
          if (!form.isConnected) return;
          if (guess.kind !== kind || !guess.title.trim() || (kind === "reminder" && !guess.when)
              || /^[?/>]|^lead\s*:/i.test(text)) {
            error.textContent = `Try “${example}” or choose Use example.`;
            input.focus();
            return;
          }
          if (kind === "task") task = guess.title;
          if (kind === "reminder") completeTask(M.whenLabel(guess.when));
          else practice(index + 1);
        } catch {
          if (form.isConnected) error.textContent = "Couldn’t check that example. Try again or skip the tour.";
        } finally {
          input.readOnly = false;
          form.querySelector("button").disabled = false;
        }
      };
    }
    function completeTask(when) {
      show(5, "Check off your task", `Margin recognized the time as ${when}. Now click the circle beside your practice task.`,
        C.taskRow({ id: 0, title: task, menu: false }));
      action.querySelector(".c-check").onclick = () => {
        button(6, "Task complete", "Open Time to see how activity tracking works.", `${ic("clock")} Time`, finish);
      };
    }
    function finish() {
      const tracking = settings.tracking_enabled ? "on" : "off";
      button(7, "You’re ready", `Time shows your day by app when tracking is on. Tracking is currently ${tracking}. Change it in Settings → Privacy.`,
        replay ? "Back to Settings" : "Start using Margin", leave);
      $("tour-hint").textContent = `Open capture from any app with ${hotkey}. Replay this tour in Settings.`;
      $("tour-skip").classList.add("hidden");
    }
    $("tour-skip").classList.remove("hidden");
    $("tour-hint").textContent = "Practice only. No notes, tasks or notifications will be saved.";
    button(1, "Open Margin", `Click the ${top ? "island at the top" : "Margin icon on the " + settings.placement + " edge"} of your screen to open the pad. Try it here.`,
      `<img src="/icon-small.png" alt=""> Margin ${ic(top ? "down" : "right")}`, () => practice(0));
  };

  tour.addEventListener("keydown", e => {
    if (e.key !== "Tab") return;
    const controls = tour.querySelectorAll("button:not(.hidden):not(:disabled), input");
    const first = controls[0], last = controls[controls.length - 1];
    if (e.shiftKey ? e.target === first : e.target === last) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
    }
  });
})();
