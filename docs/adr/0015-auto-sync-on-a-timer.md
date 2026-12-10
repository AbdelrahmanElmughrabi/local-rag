---
status: accepted
date: 2026-12-10
---
# Auto-sync on a timer

The app syncs every Vault shortly after start and then every `auto_sync_minutes` (default 10; 0 turns it off), in one background thread.

Incremental sync hashes files and skips unchanged ones: an unchanged Vault re-syncs in about 0.02 s, so a timer costs almost nothing and needs no extra dependency.

## Considered Options

- File watcher (e.g. `watchdog`): instant, but an extra dependency, platform quirks (Windows/Linux), and bursts of events while Obsidian saves.
- Sync before every Question: adds latency to each Answer and still misses edits for find/search.
- Manual only (before): the index went stale without the user noticing.

## Consequences

- Edits show up within the interval, not instantly; Sync is still there for "now".
- Auto-sync waits on the per-Vault sync lock, so it never runs alongside a manual sync of the same Vault.
- `/api/status` reports `auto_sync` (`enabled`, `interval_minutes`, `last_run`, `last_error`); the Vaults page shows it.
