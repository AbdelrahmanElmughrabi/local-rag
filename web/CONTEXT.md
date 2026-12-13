# web — context

Main view: React + TypeScript + Vite. Talks only to the backend API at `/api/...` (see `backend/CONTEXT.md`); built into `web/dist`, which the backend serves. Layout and UX: `docs/adr/0011-main-view-layout.md`.

| File | Role |
|---|---|
| `src/lib/sse.ts` | `SseParser.push(chunk) -> RawEvent[]`: incremental text/event-stream parser (chunks may split anywhere, CRLF ok) |
| `src/lib/api.ts` | `createApi(fetch?)` / `api`: one function per route (including `models()`, `setChatModel(name)`, `pickFolder()`, `updateVault(id, patch)`, `setFilters(id, filters)`, `filterOptions(vaultIds?)`); writes send JSON; errors → `ApiError(kind, message, status)` (`network` when the backend is down); `ask(id, question, mode, onEvent, signal)` streams `AskEvent`s and adds an `error` if the stream ends without `done` |
| `src/lib/filters.ts` | pure helpers for Conversation Filters (active check, summary/chip labels, normalization) |
| `src/lib/answer.ts` | pure helpers: `splitCitations` ([n] markers → segments), `remarkCitations` (mdast plugin for inline citations), `obsidianUrl` (`obsidian://open?path=` with deepest heading), `citationLabel`, `lastMode`, `statusProblems` (banner items from `/api/status`), `commandIn`, `formatAutoSync`; `lastMode` never returns "find" |
| `src/lib/slash.ts` | `parseSlash(input, toggleMode)` → `{mode, question}` (`/find` find, `/notes` grounded, `/general` general, `/filter` opens the filter picker; overrides the toggle for that one Question) · `slashHints(input)` (commands to suggest while typing `/…`) · `hintKey(key, hints, index)` (hint list keys: Enter/Tab pick, arrows move, Escape closes) |
| `src/lib/composer.ts` | `clampTextareaHeight` (auto-grow input), `toggleModeKey` (arrow keys in the mode toggle) |
| `src/lib/banner.ts` | `bannerSeverity(kind)` → error / warning for StatusBanner rows |
| `src/lib/shortcuts.ts` | `isNewChatShortcut(e)` (Ctrl/Cmd+K) |
| `src/lib/progress.ts` | pure helpers for Vault sync progress: `progressLabel`, `progressPercent`, `pollDelay` (1 s active/pending, 5 s idle) |
| `src/lib/types.ts` | API shapes (including `description` and `SyncProgress` on `Vault`); `Mode` grounded / general / find, `ToggleMode` (no find) |
| `src/App.tsx` | state: view (chat / vaults), conversations, vaults, models (chat model switching), status (polled every 15 s; refreshes vaults when `auto_sync.last_run` changes) |
| `src/components/` | `Sidebar` (conversations, vaults, chat-model picker), `ChatView` (streaming, Stop, mode toggle, slash commands + hint list), `Answer` (Markdown + GFM, citations, sources, not-found, general / "Find notes" labels, errors), `ScopePicker`, `FilterPicker` (tags, folders and date range per Conversation), `VaultsView` (Browse… / Add opens a folder picker; add/edit name & description/sync/remove + sync progress bar with 1 s/5 s polling + sync report + auto-sync status note), `StatusBanner` (severity icons), `ErrorNote`, `EmptyChat` (clickable / commands), `Icons` / `ComposerIcons` (inline line icons) |

Rules: no logic the backend already has; UI logic worth testing lives in `src/lib` (pure) with `*.test.ts` beside it.
Contracts: `../contracts/` (`routes.json`, `ask-stream.json`) is the shared HTTP/SSE source of truth checked by `src/lib/contracts.test.ts` and `backend/tests/test_contracts.py`.
Run: `npm run dev` (proxy to 127.0.0.1:8765) · `npm test` · `npm run typecheck` · `npm run build`.
