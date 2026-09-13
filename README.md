# Habit Tracker Widget — Complete Beginner's Guide

This guide walks you from "never opened a code editor" to having the widget
running on your Samsung Galaxy S24 Ultra's home screen. The actual project
code is in `HabitTrackerWidget.zip` — this document explains how to set up
the tools, how the code works, and how to test it.

---

## Part A — Planning

### A1. Beginner's Setup Guide (Zero to Code)

1. **Download Android Studio**
   Go to `developer.android.com/studio` and download the installer for
   Windows, Mac, or Linux (whichever you use). It's free.

2. **Install it**
   Run the installer and accept the defaults. When it first opens, it runs
   a "Setup Wizard" — let it download the Android SDK, it does this
   automatically. This step needs a good internet connection and can take
   10–20 minutes.

3. **You do NOT need to install Java separately.** Android Studio bundles
   its own Java (JDK) and Kotlin compiler. Nothing else to install.

4. **Open the project**
   Unzip `HabitTrackerWidget.zip` somewhere on your computer (e.g.
   Desktop). In Android Studio, choose **File → Open**, and select the
   unzipped `HabitTrackerWidget` folder (the one containing
   `settings.gradle.kts`).

5. **Let it "sync"**
   The first time you open it, Android Studio downloads all the libraries
   the project needs (Compose, Room, Glance, etc.) — this is called a
   "Gradle sync" and happens automatically in the background. You'll see a
   progress bar at the bottom. This can take several minutes the first
   time. If it asks to update Gradle/AGP/Kotlin versions it suggests, it's
   fine to accept — those are just newer patch releases.

6. **Create a virtual phone (emulator)**
   Click **Device Manager** (right-hand sidebar) → **Create Device** →
   pick **Pixel 8 Pro** or similar (any modern phone works for testing) →
   pick a system image with **API 34 or 35 (Android 14/15)** → Finish. You
   don't need to emulate an S24 Ultra specifically — any recent Android
   emulator behaves the same way for this project. You can also just plug
   in your actual S24 Ultra with USB debugging enabled and run on the real
   device — this is usually faster.

7. **Run it**
   Click the green ▶️ **Run** button at the top. Pick your emulator (or
   your real phone if connected). The app installs and opens.

That's the entire setup — everything else (adding the widget to the home
screen) happens on the phone/emulator itself, covered in Part B's testing
section below.

### A2. Tech Stack — and why

| Piece | What it does | Why it's a good beginner choice |
|---|---|---|
| **Kotlin** | The programming language | Official Android language; more beginner-friendly than Java |
| **Jetpack Compose** | Builds the "Edit habits" screen inside the app | Modern, declarative UI — you describe *what* the screen looks like, not step-by-step drawing instructions |
| **Glance** | Builds the actual home-screen widget | The official, current toolkit for widgets that use Compose-style code (the old alternative, RemoteViews/XML, is much clunkier) |
| **Room** | Local on-device database | A safe, well-documented wrapper around SQLite; no server or login needed, matches your "local only" requirement exactly |
| **ViewModel** | Holds the app screen's state | Standard Android pattern; survives screen rotation and keeps UI code simple |

Nothing here talks to the internet or needs an account — all storage is a
single `.db` file inside your phone's private app storage.

### A3. Data Model

```mermaid
erDiagram
    HABITS ||--o{ COMPLETIONS : "has many"
    HABITS {
        long id PK
        string name
        int sortOrder
        boolean isActive
    }
    COMPLETIONS {
        long habitId FK
        long epochDay
        boolean completed
    }
```

- **`habits`** — one row per habit ("Gym", "DSA", …). `sortOrder` controls
  button position. `isActive = false` means "removed" but its history is
  kept (so past streak days stay accurate).
- **`completions`** — one row per (habit, day) pair, keyed by
  `(habitId, epochDay)`. `epochDay` is just "days since Jan 1, 1970" — a
  plain number that makes date math trivial and avoids timezone bugs.

### A4. Logic Explanation (plain English)

- **Detecting midnight / date changes:** Android itself broadcasts a
  system signal called `ACTION_DATE_CHANGED` at local midnight (and also
  if you manually change the date or timezone). `DateChangedReceiver.kt`
  listens for that signal and tells every widget on your home screen to
  redraw. Because completion rows are looked up by *today's* date at
  render time, there's nothing to "create" at midnight — the new day's
  cell and button states simply appear empty because no rows exist yet
  for that new date.

- **Locking past days:** There is no button or screen anywhere in the app
  that lets you edit a *past* day's completions — every write path
  (`ToggleHabitAction`, the widget's button taps) always writes to
  `LocalDate.now()`. Past days are "locked" simply because no code path
  exists to change them, not because of a special lock flag.

- **Local storage:** Room writes to a SQLite file
  (`habit_tracker.db`) inside your app's private storage folder. Android
  automatically keeps this file across restarts and even keeps it if you
  remove and re-add the widget (removing a widget only removes it from
  the home screen, not the app or its data — data is only lost if you
  uninstall the app or clear its storage).

- **Instant updates after a tap:** Tapping a habit button runs
  `ToggleHabitAction`, which (1) flips that habit's row in the database,
  then (2) immediately calls `HabitWidget().update(...)` for that widget,
  which re-runs the widget's whole content function and redraws it with
  the fresh data — so the button color and the two charts above it change
  right away, no manual refresh needed.

### A5. Widget Limitations (and how this design respects them)

- **No custom Canvas drawing inside the widget UI.** Worked around by
  pre-rendering the streak grid and the progress chart as plain Bitmaps
  (`ChartRenderer.kt`, using `android.graphics.Canvas`) and displaying
  them as an `Image` — the widget itself just shows a picture.
- **Limited view nesting / component set.** The layout only uses
  Glance's supported building blocks (`Box`, `Column`, `Row`, `Text`,
  `Image`, `Spacer`) — no deep nesting, no unsupported components.
- **No arbitrary background refresh rate.** Widgets can't silently poll
  every few seconds; this design doesn't need to — it only refreshes on
  a user tap or the midnight broadcast, both of which are real activity,
  not blind polling.
- **Complex forms don't belong in a widget.** Adding/renaming/reordering
  habits happens in the full app (opened via the gear icon), not
  crammed into the widget itself.

---

## Part B — The Code

### B1. Project structure

```
HabitTrackerWidget/
├── settings.gradle.kts        Lists which modules exist (just ":app")
├── build.gradle.kts           Top-level plugin versions
└── app/
    ├── build.gradle.kts       App's dependencies (Compose, Room, Glance…)
    └── src/main/
        ├── AndroidManifest.xml
        ├── java/com/habittracker/app/
        │   ├── MainActivity.kt         Opens when you tap the gear icon
        │   ├── HabitViewModel.kt       Feeds the Edit screen, syncs the widget
        │   ├── data/                   Room database (habits + completions)
        │   ├── ui/                     The "Edit habits" Compose screen
        │   └── widget/                 Everything the home-screen widget needs
        └── res/                        Icons, strings, widget size config
```

You will only ever need to touch files under `java/com/habittracker/app/`
— everything under `res/` and the `.gradle.kts` files can stay as-is.

### B2. The code itself

All files are in `HabitTrackerWidget.zip`, fully commented in place —
opening each file in Android Studio and reading the comments is the best
way to learn how it fits together, roughly in this order:

1. `data/HabitEntity.kt`, `data/CompletionEntity.kt` — the two database
   tables
2. `data/HabitDao.kt`, `data/CompletionDao.kt` — the queries Room runs
3. `data/HabitDatabase.kt` — wires it all together, seeds default habits
4. `data/HabitRepository.kt` — the one place that defines "what counts as
   a completed day," used by both the app and the widget
5. `widget/ChartRenderer.kt` — draws the two charts as bitmaps
6. `widget/HabitWidget.kt` — the actual widget layout (all 3 sections)
7. `widget/ToggleHabitAction.kt` — what happens on a button tap
8. `widget/DateChangedReceiver.kt` — the midnight rollover
9. `HabitViewModel.kt`, `ui/EditHabitsScreen.kt`, `MainActivity.kt` — the
   in-app "Edit habits" screen

### B3. Styling

Colors live in `ui/theme/Color.kt` (app) and directly inside
`widget/HabitWidget.kt` (widget) — both use the same palette: `#0D0D0D`
background, `#1C1C1E` surfaces, `#39FF88` accent green for completed
items, off-white text. Change these six hex values if you want a
different accent color later.

### B4. Testing & Deployment Guide

1. **Run the app once** (green ▶️ button in Android Studio) on your
   emulator or your real S24 Ultra. This installs the app and creates the
   database with your five default habits.
2. **Add the widget to your home screen:**
   - Long-press an empty spot on your home screen → **Widgets**
   - Scroll to find **Habit Tracker** → drag it onto your home screen
   - Resize it if you like (drag the handles) — the layout adapts
3. **Test marking a habit done:** tap "Gym" on the widget. It should turn
   green immediately, and the middle progress bar for today should grow.
4. **Test the edit screen:** tap the small ⚙ gear icon top-right of the
   widget. It opens the app; add a new habit, e.g. "Reading" — go back to
   the home screen and the widget should now show it as a 6th button
   (spilling into a 3rd row) without you doing anything else.
5. **Test reordering/removing:** in the app, use the ↑ ↓ arrows to
   reorder, or the trash icon to remove a habit — confirm the widget
   updates immediately after each change.
6. **Test the midnight rollover** without waiting until midnight: on the
   emulator, open **Settings → General → Date & time**, turn off
   "automatic date & time," and manually set the date to tomorrow. The
   widget should refresh within a second or two with all buttons reset to
   "not done" and a new (gray) cell added to the streak grid — because
   this simulates the same `ACTION_DATE_CHANGED` broadcast that real
   midnight triggers. Set it back to automatic afterward.
7. **Test restart persistence:** close the app fully (swipe it away from
   recents), even restart the emulator/phone — your habits and history
   should still be there, since everything lives in the local database
   file, not in memory.

### Troubleshooting

- **"Unresolved reference: ColorProvider"** — one Glance version moved
  this import from `androidx.glance.unit.ColorProvider` to
  `androidx.glance.color.ColorProvider`. If Android Studio's autocomplete
  can't find it, try the other package — this is a purely cosmetic
  library-version difference, the rest of the code is unaffected.
- **Gradle sync fails on first open** — almost always just a slow/blocked
  internet connection the first time it downloads dependencies; retry the
  sync (elephant icon in the toolbar) once your connection is stable.
- **Widget doesn't appear in the widget picker** — make sure you ran the
  app at least once first (Android only lists widgets from apps that are
  actually installed).

---

Once this is running the way you like it, the natural next step (not
included here, to keep this version manageable) would be things like a
drag-to-reorder list instead of up/down arrows, or per-habit colors — both
are straightforward additions on top of this same structure whenever
you're ready for them.
