---
status: accepted
date: 2026-12-09
---
# Core first: backend and plain UI before the Companion

We build a solid backend (ingest, retrieval, chat) with a clean HTTP API and a conventional chat UI first. The Companion window comes later as another thin client of the same API. Most of the risk (retrieval quality, grounded Answers) is in the backend, and a clean API makes any frontend cheap to add or replace.

## Consequences

- Frontends talk only to the API, never to backend internals.
- The UI starts plain; a redesign later is expected, not a failure.
- Companion pieces (tray, hotkeys, auto-start) come later and are platform-sensitive.
