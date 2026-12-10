---
status: accepted
date: 2026-12-10
---
# One-command start in Python, opening the default browser

`python -m localrag --app` builds the UI if it is missing or stale, starts the backend, and opens the Main view in the default browser once `/health` answers. `start.cmd` and `start.sh` are thin wrappers. The launch logic is in Python so it is the same on Windows and Linux and can be unit-tested.

The first version opened a borderless Edge/Chrome app-mode window; it was dropped because it ran inside the user's normal browser profile and is Windows-centric. A separate window comes later with the Companion shell.

**Amended (M2):** the app window is back as an opt-in (`app_window = true` or `--app-window`), off by default. It runs Edge/Chrome/Chromium in app mode with its own profile in the data dir, never the user's normal profile; with the option off there is no browser lookup at all.

## Consequences

- The console window is the server; closing it stops the app.
- Node.js is needed on first run and after UI changes.
