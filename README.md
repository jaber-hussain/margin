<p align="center">
  <img src="assets/logo.svg" width="96" alt="Margin logo">
</p>

<h1 align="center">Margin</h1>

<p align="center">
  A quiet pad in the margin of your screen: capture, reminders, your day, your clients and a local AI.<br>
  Windows · Tauri + Python · runs fully on your own PC
</p>

<p align="center">
  <img src="assets/screens/today-dark.jpg" width="240" alt="Today, dark theme">
  <img src="assets/screens/day-dark.jpg" width="240" alt="Your day explained by the local AI">
  <img src="assets/screens/clients-light.jpg" width="240" alt="Client pipeline with lead spotting, light theme">
  <img src="assets/screens/money-light.jpg" width="240" alt="Hours, invoices and earnings">
</p>

Margin docks a slim strip to the right edge of the screen. Windows make room for it, and it hides during
fullscreen games and videos. Hover it or press **Ctrl+Alt+Space** to open the pad and type anything:
a note, a task, a reminder, a question, a lead. It was built for freelancers who juggle code, clients and
too many tabs.

## Download

Get **Margin-Setup.exe** from the [latest release](../../releases/latest). It installs per user and needs no admin rights.
Windows may show *"Windows protected your PC"* because the installer isn't code-signed yet.
Click **More info → Run anyway**.

Requirements: Windows 10/11 (64-bit). For the local AI, an NVIDIA GPU with 8 GB+ VRAM is best. Smaller GPUs and
CPUs get a smaller model.

## What it does

| | |
|---|---|
| **Capture anything** | `call Ahmed friday 4pm` becomes a reminder, `todo: update portfolio` a task, and anything else a note. Understands `in 20 min`, `tomorrow morning`, `every monday 10am`, `weekdays 11am`… |
| **Reminders everywhere** | Windows notifications plus your phone through [ntfy](https://ntfy.sh). They're scheduled ahead, so your phone rings even when the PC is off. Missed ones wait under *While you were away*. |
| **Your day** | A private timeline of which app and window you used, with time per app, away time and a list of your day. No keystrokes, no screenshots. |
| **Local AI** | Reads what you type (English, Urdu, Roman Urdu…), explains your day as real tasks plus a standup, writes a morning brief and answers `? questions` about your notes and timeline. It runs on your GPU through [Ollama](https://ollama.com). Nothing leaves the PC. |
| **Clients** | A lead pipeline (Found → Messaged → Proposal → Client), follow-up reminders, Upwork/LinkedIn pages you spent time on offered as leads, and AI-drafted proposals and follow-ups. |
| **Money** | Each client has a way of paying: Upwork hourly, Upwork fixed-price, monthly retainer, fixed project or direct hourly. Margin counts hours from your timeline, invoices only where you bill yourself (retainer months, milestones, direct hours), takes platform fees off payouts, shows what's coming in and when, and gives each client an effective hourly rate. |
| **Tools** | Prompt library with versions and a test run on the local model, snippets, an experiment log, a reading list built from papers you opened, and a live GPU monitor. |
| **Plan your day** | Tasks has Plan (pick and order today's tasks, with estimates against the free hours left), Week, and a To do / Doing / Done board per client. Focus blocks of 25 or 50 minutes nudge you when you drift and log focused vs drifted minutes. |
| **Voice and calls** | Hold **Ctrl+Alt+R**, speak (English or Urdu), let go: it's saved like typed text. Record a call and get a transcript (You / Them), a summary and your action items as tasks. Speech becomes text on your GPU with [whisper.cpp](https://github.com/ggml-org/whisper.cpp). |
| **Reports and questions** | A weekly report every Monday; `?` questions about your clients and money; standups built from your commits and GitHub PRs; timesheets per client as PDF or CSV; totals in your home currency. |
| **Calendar and phone** | Meetings from your calendar's secret iCal address on the timeline and in client hours (read-only). Send notes, tasks and reminders to Margin from your phone. |
| **Safe data** | A daily backup, plus an optional encrypted copy in a second place (another drive or a cloud folder) and a Restore button. |
| **Search by meaning** | Type `/that medical messaging project` and it finds the clinic WhatsApp bot note. |
| **Looks** | Light, dark or follow Windows, with a frosted-glass window. |

## Privacy

Everything is stored locally in `%APPDATA%\Margin` (SQLite), with a backup copy every day.
Uninstalling Margin leaves that folder alone.
The only things that leave your PC are phone reminders, and only if you turn them on: the text goes through
ntfy.sh (you can hide it). The AI, search and timeline never touch the internet.

## Local AI setup

On first run the pad offers **Set up local AI**. That installs Ollama, picks a model that fits your GPU
(Qwen 3.5 9B on 10 GB+), and downloads a small search model. You can also do it yourself:

```powershell
winget install Ollama.Ollama
ollama pull qwen3.5:9b
ollama pull nomic-embed-text
```

## Keyboard

| | |
|---|---|
| **Ctrl+Alt+Space** (or **Ctrl+Alt+M**) | quick capture from anywhere |
| **Hold Ctrl+Alt+R** | speak a note, task or reminder (after setting up Voice in Settings) |
| **Enter** / **Shift+Enter** | save / new line |
| **Tab** | switch note / task / reminder |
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

Pushing a tag like `v0.3.0` builds the installer on GitHub Actions and attaches it to a release.

UI work without the window: `.\.venv\Scripts\python.exe scripts\dev_server.py`, then open http://127.0.0.1:47822.
That uses separate test data in `data-dev\`.

## How it's built

```
margin.exe  (Tauri / Rust, shell/)          margin-core  (Python, margin/)
  window docked on the screen edge   <-->     notes, tasks, reminders, phone push, backups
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
  activity.py    timeline tracker and day summary
  ai.py, brain.py, ai_setup.py   local AI client, prompts, one-click setup
  crm.py         clients, follow-ups, lead spotting, hours, invoices
  billing.py     how each client pays: retainers, milestones, Upwork payouts and fees
  toolkit.py     prompts, reading list, GPU stats
  search.py      embeddings index + search by meaning
  ui/            the pad (HTML/CSS/JS, no framework)
shell/           Tauri window: docking, tray, shortcuts, autostart, installer config
scripts/         icons, dev server
```

## License

[MIT](LICENSE)
