---
status: accepted
date: 2026-12-10
---
# Two repos: a shareable core and a private personal repo

This repo is the core: backend, HTTP API, standard Main view, tests, docs, and a demo vault with a demo eval set. It is private for now and meant to be published. A separate private personal repo holds the Companion, personal config and personal features; it depends on the core and never copies core code. The core stays clean and free of personal data, and personal features can move fast without shaping the public API.

Never in this repo: real vaults or paths, eval sets that quote personal notes, personal settings, design notes. Personal things reach the core only through config or plugins, never hard-coded.

## Consequences

- Config is loaded from outside the repo (`%LOCALAPPDATA%\LocalRAG\config.toml` on Windows); the repo ships only `config.example.toml`.
- The eval runner takes its eval set and vault from arguments or config; the repo ships the demo pair.
- The Companion talks to the core over HTTP, so the API must be stable enough for an outside client.
- A plugin seam gets designed when the first personal feature needs it, not before.
- Design notes, dev logs and private eval sets live in a separate private notes repo; decisions live here as ADRs.
