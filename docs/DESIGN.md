# Margin design rules

Margin's pad is a narrow panel (420 px). Every screen follows these rules. Change this file first if a rule
has to change.

## Principles

1. **Small chrome.** Header, capture bar and tab bar together stay about 150 px tall and look the same on
   every tab. The AI brief appears only on Today, as one slim strip.
2. **"Do this first."** Today opens with one card for the single most urgent item (overdue first, then the
   next fixed-time item): primary *Start timer*, secondary *Mark done*, tertiary text button *Tomorrow*.
3. **Each fact in one place.** Never show the same task, person or alert twice on one screen. If a follow-up
   already has a call booked, show "Call booked Tomorrow 11:00" instead of a nudge.
4. **Colours have one job each.** Indigo (primary) = you, AI, primary buttons · Amber = needs attention,
   waiting, over capacity · Red = overdue, late · Green = done, recording, healthy · Grey = everything else.
   Never use a colour for decoration.
5. **The AI suggests, you decide.** AI output comes with buttons ("Move it" / "Keep today"), not as a bare
   warning.
6. **Show, then list.** Time is a timeline bar plus bars by client; raw logs sit behind a collapsed
   "Activity log · N entries" row. Time without a client is asked about once, in one amber card ("1h 45m has no
   client · Sort them"), never row by row.
7. **Calm density.** Body 14 px, meta 12 px, never below 11 px. Dividers for list rows; cards only for
   things you act on.

## Layout (every tab, top to bottom)

1. **Header** (padding 14 12 8 16): 12 px muted date line, 20/650 page title; right: 36×36 icon buttons
   (theme, keep on top, collapse) with `aria-label` and tooltip.
2. **Capture bar**: 44 px, radius 10, "+", placeholder "Capture… ? to ask, / to search", key hint
   "Ctrl Alt Space". Tasks: "Add a task… try “call Tom fri 3pm 30m”". Commands: `>money`, `>tools`, `>settings`.
3. **Tab bar** (segmented, 34 px items, radius 10, padding 3): Today · Tasks · Notes · Time · Clients
   (badge) · ⋯ (Money, Tools, Settings). Text only; active = raised background, weight 600.
4. **Content** scrolls; header, capture bar and tab bar stay fixed.
5. **Footer** (12 px): "● AI on · ○ Phone push off" left, "Backed up today" right, readable contrast.

Sub-views use underline tabs (Tasks: List · Plan · Board; Clients: Leads · Clients · Jobs · Lost;
Money: Overview · Invoices · Payments). Week lives inside Plan as a 7-day strip with load
bars. Board opens the pad wide (≈760 px) and goes back when you leave it.

**Clients.** Leads are grouped by whose move it is: *Your turn* (they wrote last) → *Waiting on a reply* (the same
row as on Today, plus a stage chip) → *Spotted while you browsed* → *Not contacted yet*. Clients and jobs show
hours this week and one status chip: a late invoice (red), an invoice that's out, otherwise how they pay.

**Money.** Overview = three tiles → one line in your home currency → *Coming in* (unpaid invoices and expected money in
one list, soonest first, total on the right) → received by month → clients with hours and one action → weekly reports.
Totals never add different currencies: the main one is the figure, others follow as "+ PKR 5,000". Red only for overdue
invoices. An invoice saves as you type; its one primary button is the next step (Mark as sent → Mark paid). A paid
invoice is locked, so it always matches its payment.

**Notes.** Search and *+ Note* on one line, then *Pinned* and *Notes*: neutral cards in one column that save as you type.
Colour only when you gave the note a label: a thin bar plus its name. Pin, label, copy and delete sit in the ⋯ menu.

**Tools.** Prompts · Snippets · Experiments · Reading · GPU, each with the same search line and *+* button, then plain rows.
Read papers collapse into "N read". GPU figures are bars, amber above 90%.

**Settings** is a list of pages, each showing what it's set to now; ← or Esc goes back to the list. Everything saves when
you change it; only keys, passphrases and one-off actions have a button.

**Banners** (top of any tab, only while true): ringing reminders (amber), reminders missed while away, a running focus
timer or call recording, an answer or search results.

**Sheet** (one client, an invoice, a form…): a page over the pad with the title and × on top. The pad behind it is
`inert`, Esc closes it and focus goes back to where you were. Inside: facts → the one thing to act on (card) → AI
drafts → log what happened → lists → history → Edit details.

## Tokens

All values live in `margin/ui/css/tokens.css` (dark by default, light in `html[data-theme="light"]`).
Components use the `--t-*` variables only: no hex values anywhere else (`scripts/check_design.py --strict` enforces
this and checks contrast).

- Font: Inter (bundled, `margin/ui/fonts`), tabular numbers everywhere.
- Type: 20/650 title · 18/600 hero · 14 body · 13/600 section · 12 meta · 11 badges and key hints.
- Space: 4 px grid; side padding 16; 16–22 between sections. Radius: 7 small controls · 10 buttons/inputs ·
  13 cards.
- Motion: 150–200 ms ease; none with `prefers-reduced-motion`.
- Tabs and 2–3 way switches sit on `tab-track`; the chosen one is `tab-active` (light: white on grey), never bold text alone.
- Contrast: text 4.5:1, large text and icons 3:1, in both themes. (Light `success` is #157F3C rather than
  #15803D: the original is 4.50:1 on `success-surface`, a hair short.)
- Amber cards (something to sort out) use `warn-surface`, `warn-border` and `warn-text`.
- Time categories (`cat-*`): client work, coding, calls, job hunting, admin and other. Away = grey stripes. Worked
  out by rules in `margin/dayview.py`, not by the AI. Only the Time screen uses these colours.
- Clock times are 12-hour everywhere ("4:20 PM"; bar labels "9 AM").
- Note labels (`label-*`) are the one place you pick a colour yourself. Nothing else uses them.
- Glass (Settings, off by default) makes `bg` see-through; it never introduces new colours,
  only darker or lighter steps of the same ones (`--t-glass-*`) so text stays at 4.5:1 at every strength,
  over a white or a black window. The fill never goes below 0.64, and nothing is painted on top of the text.

## Components (build once, reuse)

`AppHeader`, `CaptureBar`, `TabBar`, `SubTabs`, `SectionHeader`, `TaskRow`, `PlanRow`, `PersonRow`,
`HeroCard`, `AiStrip`, `AiSuggestion`, `CapacityBar`, `TimelineBar`, `BarRow`, `ColumnChart` (one series over time: last column indigo, earlier ones grey), `StatTile`, `Card`, `WarnCard`,
`LineRow` (title + meta + one action, for plain lists), `FindBar` (search + the one add button), `Segmented` (2–3 choices), `CheckRow` (`.c-switch`), `LiveCard` (running now), `Empty` (nothing here + what to do), `RichText` (`C.richText`: AI answers with their Markdown shown as headings, bold and lists; never raw `##` or `**`), `Input` (`.c-input`, 36 px; 32 px in inline forms), `Sheet`,
`Chip` (grey; red `late` and green `ok` for invoice and milestone status only), `Button` (primary / secondary / ghost / strong, strong only on amber cards; 38 / 32 / 28), `IconButton` (36×36, `aria-label` required), `KeyHint`,
`StatusFooter`, `CollapsedRow`, `Menu`, `Popover`. They live in `margin/ui/components.js`, styled in
`margin/ui/css/components.css`.

## Interaction and accessibility

- Real `<button>`, `<a>`, `<input>` with labels; no clickable `div`s.
- 2 px primary focus ring (inputs: primary border); everything works from the keyboard, including ⋯ menus. Tab in the
  empty capture box moves on; once you type, it switches note / task / reminder.
- Anything you click is at least 24×24 px. The round check looks smaller, but its hit area reaches 8 px around it.
- `scripts/audit_ui.py` checks all of this on every screen (light, dark, and glass at three strengths). Run it after UI
  changes; it must end with PASS.
- Icon-only buttons: `aria-label` + tooltip. Decorative SVGs: `aria-hidden`.
- Hover and pressed states on everything clickable. Done / move / delete update at once with an undo toast.
- No strikethrough: done items collapse into the "N done" row.
