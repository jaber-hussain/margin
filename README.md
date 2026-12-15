# Margin

A personal pad that lives on the right edge of the screen. It starts with Windows and holds
notes, tasks and reminders. Reminders also reach your iPhone, even when the PC is off.
Later modules (activity trail, local AI, client hunt…) plug into the same core.

## Use it

| Do this | How |
|---|---|
| Open the pad | Hover or click the thin strip on the right edge, or click the tray icon |
| Quick capture from anywhere | **Ctrl+Alt+Space** or **Ctrl+Alt+M** |
| Save | **Enter** (Shift+Enter for a new line) |
| Switch note / task / reminder | **Tab** |
| Keep the pad open | 📌 (other windows make room for it) |
| Close the pad | **Esc**, click elsewhere, or » |
| Quit | Tray icon → Quit Margin. Start again from the Start menu ("Margin"). |

What you type is sorted for you:

- `call Ahmed friday 4pm` → reminder, Friday 16:00
- `remind me to send invoice tomorrow` → reminder, tomorrow 09:00
- `check Upwork weekdays 11am` → repeating reminder
- `todo: update portfolio` → task
- `idea: RAG demo for estate agents`, or anything without a time → note

Times it understands: `in 20 min`, `in 2 hours`, `tonight`, `tomorrow morning`, `friday 4pm`,
`next monday`, `18 dec 3pm`, `18/12`, `noon`, `every monday 10am`, `daily 9am`, `weekdays`, `every month`.

## Local AI (on your GPU)

Margin uses a local model through [Ollama](https://ollama.com) on the RTX 3060: **Qwen 3.5 9B**, or Qwen 3 8B as fallback.
Nothing goes to the internet. Install or repair it with:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install-ai.ps1
```

What it does:

| Feature | Where |
|---|---|
| **Reads what you type.** "thursday after lunch ping Bilal about the invoice" becomes a reminder on Thu 2 PM. Understands Roman Urdu too. The rules answer instantly; the AI result (✨) replaces them about a second later. | Capture box |
| **Ask anything.** Start with `?`, e.g. `? what did I work on yesterday afternoon`, `? what budget did Ahmed mention`. Answers come from your notes, tasks and timeline. | Capture box |
| **Explain my day.** Turns the raw app list into the tasks you worked on, time per category (coding, client work, job hunting…), a summary and a standup you can copy. | Timeline tab |
| **Morning brief.** Made automatically once a day when you first sit down: what's due, what's overdue, where you left off yesterday. | Today tab |

GPU manners: one request at a time. The model leaves VRAM 10 minutes after its last use, or right away
with Settings → *Free GPU memory now*. The automatic brief waits while a fullscreen game or video is running.
Turn AI off or pick another model in Settings.

## Timeline (what you did all day)

The **Timeline** tab lists your day, newest first: which app, which windows, from when to when,
plus total active time, when you started, time away, and where your time went per app.
‹ › moves between days. The strip shows today's active time.

- Recorded every 2 s: the app in front and its window title. Nothing else (no keystrokes, no screenshots).
- No keyboard or mouse for 3 minutes counts as *Away*, except while a fullscreen video or game is in front.
  Lock screen counts as *Locked*. Gaps when the PC is off or asleep are shown as such.
- Password managers and private/incognito windows: the title is not saved.
- **Pause 30m**, **Forget last 15m**, or turn it off in Settings. Data older than 180 days is deleted.

## iPhone reminders

1. Install **ntfy** from the App Store.
2. Pad → ⚙ Settings → copy the topic. In ntfy tap **＋** and paste it.
3. Press **Send test**.

Each reminder is scheduled on ntfy.sh up to 3 days ahead, so your phone rings even when the PC
is off. Editing a reminder re-schedules it; finishing or deleting it cancels the phone push.
A reminder set more than 3 days ahead is handed to ntfy once the PC is on within those 3 days.
The topic acts as a password. Settings can hide the reminder text on the phone.

## Missed reminders

If the PC was off or asleep when something was due, the pad shows it under
**While you were away** and a notification lists what you missed.

## Data and backups

- Everything lives in `data\margin.db` (SQLite) in this folder.
- A copy goes to `E:\MarginBackups` every day, and the last 30 are kept. Change the folder in Settings.
- Settings → Import notes: paste your old Sticky Notes (blank line or `---` between notes).

## Clients (Client Hunt)

- **Pipeline:** Found → Messaged → Replied → Call → Proposal → Client (or Lost).
- **Add leads** with ＋ Lead, or type `lead: Sara, needs a support bot, upwork, $1500` in the capture box. The AI fills in the fields.
- **Lead spotting:** Upwork job posts, LinkedIn profiles and Fiverr pages you spend 90+ seconds on show up as "Add as lead?".
- **Contact log:** Sent message / Got reply / Had call / Sent proposal moves the stage and schedules a follow-up reminder
  (default 3 days). Silent leads appear under "Follow up" on the Today tab.
- **✨ Draft proposal / follow-up:** written on your GPU from the job post, the history and your "About me"
  (⚙ Settings → My business).

## Money (Freelance Desk)

- **Hours per client:** comes from the Timeline. Give each client a few words that appear in your window titles
  (repo name, client name, project). Timeline entries containing them count as that client's hours.
- **Invoices** from those hours at the client's rate (editable lines), with Draft → Sent → Paid.
  *Open printable / PDF* opens a clean invoice page; press Ctrl+P → Save as PDF.
- **Earnings:** paid this month, last month, unpaid/overdue, and the last 6 months.

## Tools (AI Engineer Toolkit)

- **Prompts:** library with version history. Test any prompt on the local model (`{{input}}` = test input).
- **Snippets:** code you reuse, one click to copy.
- **Experiments:** model, settings, data and results for each run, grouped by status.
- **Reading:** papers and articles you spent time on (arXiv, PDFs, Medium…) are suggested from the Timeline.
- **GPU:** live load, VRAM, temperature and power, plus *Free GPU memory now*.

## Search by meaning

Type `/` and what you remember, e.g. `/that medical messaging project`. A small embedding model
(nomic-embed-text, on the GPU) searches notes, tasks, clients, prompts, snippets, experiments, reading,
explained work sessions and window titles. `?` questions use the same search to find related items.

## How it's built

```
margin.exe  (Tauri / Rust, shell/)          Python core  (margin/, started by margin.exe)
  window docked on the screen edge   <-->     notes, tasks, reminders, phone push, backups
  tray icon, global shortcut                  activity timeline, local AI (Ollama)
  single instance, fullscreen hiding          serves the pad page + API on 127.0.0.1:47821
```

The pad page (`margin/ui/`) is served by the core and shown in the Tauri window. Window actions go to
Tauri (`set_mode`, `focus_pad`…), data goes to the core's API, and the core pushes live events
(reminder fired, open the pad) to the page. If the core crashes, Tauri restarts it. If Tauri closes, the core exits.

Rebuild the window after changing `shell/`:

```powershell
cd shell; cargo build --release
```

Changes under `margin/` only need a restart of Margin (tray → Quit, then Start menu → Margin).

## Install / uninstall

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1    # autostart + Start menu + launch
powershell -ExecutionPolicy Bypass -File scripts\uninstall.ps1  # remove autostart etc. (keeps data)
```

## Develop

```powershell
.\.venv\Scripts\python.exe -m pytest -q                 # tests
.\.venv\Scripts\python.exe scripts\dev_server.py        # UI in a browser at http://127.0.0.1:47822 (separate dev data)
```

Layout:

```
margin/
  app.py         main process: pad window, tray, hotkey, API actions
  db.py          SQLite storage (notes, tasks, alerts)
  timeparse.py   "friday 4pm" → a time (no AI needed)
  capture.py     decides note / task / reminder
  reminders.py   fires reminders, missed alerts, phone sync
  phone.py       ntfy push (schedule / update / cancel)
  backup.py      daily backups
  server.py      local API (127.0.0.1 + per-run token)
  crm.py         clients, follow-ups, lead spotting, hours, invoices, earnings
  toolkit.py     prompts, reading suggestions, GPU stats
  search.py      embeddings index + search by meaning
  brain.py       everything the local AI is asked to do
  winapi.py      fullscreen detection, single instance
shell/           Tauri (Rust) window: docking, tray, shortcuts
  ui/            the pad (HTML/CSS/JS)
```

The pad hides itself while a fullscreen app or game is in front.
