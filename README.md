<p align="center">
  <img src="assets/logo.svg" width="96" alt="Margin logo">
</p>

<h1 align="center">Margin</h1>

<p align="center">
  A quiet pad in the margin of your screen: capture, reminders, your day, your clients and a local AI.<br>
  Windows and macOS · Tauri + Python · runs locally on your computer
</p>

<p align="center">
  <img src="assets/screens/today-dark.jpg" width="210" alt="Today, dark theme: the task to do first, a line from the local AI and the day's load">
  <img src="assets/screens/plan-dark.jpg" width="210" alt="Tasks, Plan: today's tasks in order, against the end of the work day">
  <img src="assets/screens/time-light.jpg" width="210" alt="Time, light theme: your day by kind of work and by client">
  <img src="assets/screens/money-light.jpg" width="210" alt="Money: this month, what's unpaid and what's coming in">
</p>
<p align="center"><sub>Sample data.</sub></p>

Margin is a small bar at the top of your screen that shows what's next. Click it, or press **Ctrl+Alt+Space**
anywhere, and the pad drops open: type a note, a task, a reminder, a question or a lead. It closes when you go back
to your work, and hides during fullscreen games and videos. The bar can also tuck itself away until your mouse
touches the top edge, or sit as a strip on the left or right edge of the screen. It was built for freelancers who
juggle code, clients and too many tabs.

## Download

Get Margin from the [latest release](../../releases/latest):

| Computer | Download |
|---|---|
| Windows 10/11 (64-bit) | `Margin-Setup-v0.5.12.exe` |
| Apple Silicon Mac | `Margin-macOS-arm64-v0.5.12.dmg` |
| Intel Mac | `Margin-macOS-x86_64-v0.5.12.dmg` |

**Upgrading from v0.5.11 or earlier?** Quit Margin first, using the tray menu on Windows. Run the new setup or replace Margin.app in Applications. Keep your existing data folder. For future versions, use **Settings → Updates**. Daily checks are optional, and you choose when to install.

On Windows, the installer runs per user and needs no admin rights. Windows may show *"Windows protected your PC"*
because the installer isn't code-signed yet; click **More info → Run anyway**.

On macOS 12 or later, open the DMG and drag Margin to Applications. The Mac app is not notarized yet. On first
launch, right-click Margin and choose **Open**, or use **System Settings → Privacy & Security → Open Anyway**.
Grant Screen Recording permission for window titles in time tracking and Microphone permission for voice notes.

For local AI on Windows, an NVIDIA GPU with 8 GB+ VRAM is best. Smaller GPUs and CPUs get a smaller model.

## What it does

| | |
|---|---|
| **Capture anything** | `call Ahmed friday 4pm` becomes a reminder, `todo: update portfolio` a task, and anything else a note. Understands `in 20 min`, `tomorrow morning`, `every monday 10am`, `weekdays 11am`… |
| **Reminders everywhere** | Windows notifications plus your phone through [ntfy](https://ntfy.sh). They're scheduled ahead, so your phone rings even when the PC is off. Missed ones wait under *While you were away*. |
| **Your time** | A private record of which app and window you used, drawn as one bar for the day: client work, coding, calls, job hunting, away. Hours per client, and one card to sort the time that has no client yet. No keystrokes, no screenshots. |
| **Local AI** | Reads what you type (English, Urdu, Roman Urdu…), writes a morning brief and a standup, and answers `? questions` about your notes, clients and time. It runs on your GPU through [Ollama](https://ollama.com). |
| **Clients** | Leads by whose turn it is, reminders to follow up, Upwork/LinkedIn pages you spent time on offered as leads, and AI-drafted proposals and follow-ups. Current clients and salaried jobs have their own lists. |
| **Money** | Each client has a way of paying: Upwork hourly, Upwork fixed-price, monthly retainer, fixed project, direct hourly or a salary. Margin counts hours from your timeline, invoices only where you bill yourself (retainer months, milestones, direct hours), takes platform fees off payouts, shows what's coming in and when, and works out an effective hourly rate. |
| **Tools** | Prompt library with versions and a test run on the local model, snippets, an experiment log, a reading list built from papers you opened, and a live GPU monitor. |
| **Plan your day** | Today starts with the one task to do first and shows how full the day is. Tasks has a List, a Plan (drag tasks into order, with estimates against the end of your work day, for today and the days ahead) and a To do / Doing / Done board. Focus blocks of 25 or 50 minutes nudge you when you drift. |
| **Voice and calls** | Hold **Ctrl+Alt+R**, speak (English or Urdu), let go: it's saved like typed text. Record a call and get a transcript (You / Them), a summary and your action items as tasks. Speech becomes text on your GPU with [whisper.cpp](https://github.com/ggml-org/whisper.cpp). |
| **Reports and questions** | A weekly report every Monday; `?` questions about your clients and money; standups built from your commits and GitHub PRs; timesheets per client as PDF or CSV; totals in your home currency. |
| **Calendar and phone** | Meetings from your calendar's secret iCal address on the timeline and in client hours (read-only). Send notes, tasks and reminders to Margin from your phone. |
| **Safe data** | A daily backup, plus an optional encrypted copy in a second place (another drive or a cloud folder) and a Restore button. |
| **Search by meaning** | Type `/that medical messaging project` and it finds the clinic WhatsApp bot note. |
| **Looks** | Light, dark or follow Windows. Optional frosted glass that stays readable at every strength. |

## Privacy

Everything is stored locally in `%APPDATA%\Margin` on Windows or `~/Library/Application Support/Margin` on macOS
(SQLite), with a backup copy every day.
Uninstalling Margin leaves that folder alone.

Starting with v0.5.10, new installations offer two optional setup screens for workspace preferences
and privacy. **Skip setup** discards the draft and opens Margin with activity tracking, phone pushes
and AI off. **Save & take tour** and **Save without tour** both apply your choices.
The optional practice tour lets you try notes, tasks and reminders without saving examples
or scheduling notifications. Replay it from **Settings → Practice tour**.
Existing users bypass setup and keep their saved choices. Open **Settings → Privacy** to review them.
Voice recording starts when you request it. Local models process content on your computer.
Custom servers and cloud models may receive content.

When phone pushes are enabled, reminder titles and weekly report excerpts go through
[ntfy.sh](https://ntfy.sh) under a long random topic name that works like a password.
In Settings → iPhone reminders you can turn it off, or send only the word "Reminder" instead of the text.

Everything else that uses the internet stays off until you set it up:

| | |
|---|---|
| Notes and tasks from your phone | come in through [ntfy.sh](https://ntfy.sh) |
| Calendar | reads the secret iCal address you paste |
| Pull requests in your standup | asks GitHub for your own PRs and issues |
| Exchange rates | asks open.er-api.com, sending only the currency code |
| An encrypted second backup | goes to the folder you pick, which can be a cloud folder |
| Setting up the AI or voice | downloads Ollama, the models and whisper.cpp once |

## Local AI setup

Enable **Settings → Local AI** and choose **Set up local AI**. That installs Ollama, picks a model that fits your GPU
(Gemma 4 12B on 10 GB+), and downloads a small search model. You can also do it yourself:

```powershell
winget install Ollama.Ollama
ollama pull gemma4:12b
ollama pull nomic-embed-text
```

## Keyboard

| | |
|---|---|
| **Ctrl+Alt+Space** (or **Ctrl+Alt+M**) | quick capture from anywhere |
| **Hold Ctrl+Alt+R** | speak a note, task or reminder (after setting up Voice in Settings) |
| **Enter** / **Shift+Enter** | save / new line |
| **Tab** | switch note / task / reminder while typing |
| **Alt+1** … **Alt+7** | Today, Tasks, Notes, Time, Clients, Money, Tools |
| `?` … | ask the local AI |
| `/` … | search by meaning |
| `lead:` … | add a lead |
| **Esc** | close the pad |

## Build from source

You need Python 3.12, Rust (stable, MSVC) and the Microsoft C++ Build Tools.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
.\.venv\Scripts\python.exe -m pytest -q                         # tests
cd shell; cargo run                                             # run from source (uses .venv, data in .\data)
```

Build the installer:

```powershell
.\.venv\Scripts\python.exe -m PyInstaller margin-core.spec --noconfirm   # packs the Python core
cargo install tauri-cli --version "^2" --locked
cd shell; cargo tauri build                                               # -> shell\target\release\bundle\nsis\Margin_*_x64-setup.exe
```

Pushing a tag like `v0.5.6` builds the installer on GitHub Actions and attaches it to a release.

UI work without the window: `.\.venv\Scripts\python.exe scripts\dev_server.py`, then open http://127.0.0.1:47822.
That uses separate test data in `data-dev\`.

The design rules are in [docs/DESIGN.md](docs/DESIGN.md). After a UI change, run `scripts\demo_server.py` (invented sample
data) and then `scripts\audit_ui.py`: it checks contrast, labels and keyboard use on every screen, and must end with
`PASS`. Both need `pip install time-machine websocket-client`; the audit also needs Microsoft Edge.

## How it's built

```
margin.exe  (Tauri / Rust, shell/)          margin-core  (Python, margin/)
  bar and pad window                 <-->     notes, tasks, reminders, phone push, backups
  tray, global shortcut, autostart            activity timeline, local AI (Ollama), search
  single instance, fullscreen hiding          serves the pad page + API on 127.0.0.1 (per-run token)
```

```
margin/
  app.py         core process and API actions
  db.py          SQLite storage
  timeparse.py   "friday 4pm" → a time (no AI needed)
  capture.py     note / task / reminder
  reminders.py   fires reminders, missed alerts, phone sync
  phone.py       ntfy push (schedule / update / cancel)
  activity.py, dayview.py        timeline tracker, and the Time screen's figures
  ai.py, brain.py, ai_setup.py   local AI client, prompts, one-click setup
  crm.py         clients, follow-ups, lead spotting, hours, invoices
  billing.py     how each client pays: retainers, milestones, Upwork payouts and fees
  voice.py, recorder.py, meetings.py   speech to text and call notes
  calendar_sync.py, gitlog.py, fx.py   calendar, commits and PRs, exchange rates
  insights.py, timesheet.py      weekly report and timesheets
  backup.py      daily, encrypted and restore
  toolkit.py     prompts, reading list, GPU stats
  search.py      embeddings index + search by meaning
  ui/            the pad (HTML/CSS/JS, no framework)
shell/           Tauri window: docking, tray, shortcuts, autostart, installer config
docs/DESIGN.md   the design system
scripts/         icons, dev server, sample data, screenshots, UI checks
```

## License

[MIT](LICENSE)
