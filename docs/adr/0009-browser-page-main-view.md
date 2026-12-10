---
status: accepted
date: 2026-12-10
---
# Main view is a browser page served by the backend

The Main view is a web page served by the backend, not a desktop app. It needs no packaging now, the same UI code can move into an app window later, and RAM is dominated by the model, not the UI. A real app window comes later with the Companion.

## Consequences

- The later app shell should be light: Tauri (system WebView) is preferred over Electron (bundled Chromium). Not decided yet.
