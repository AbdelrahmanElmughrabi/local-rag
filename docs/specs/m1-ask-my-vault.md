# M1 Spec — Ask my vault
**Date:** 2026-12-10 · **Status:** Done (T1–T12)

## Goal
Register an Obsidian **Vault**, index it, and ask **Questions** that get grounded, cited **Answers**, in a plain browser page. Measured against a private eval set over a real vault, plus the demo set in `eval/demo/`. This is the solid base everything else builds on ([ADR-0002](../adr/0002-core-first.md)).

Terms: [GLOSSARY.md](../../GLOSSARY.md) · Modules: `backend/CONTEXT.md`, `web/CONTEXT.md`

## In scope
- Backend modules: `parse_note`, `Index`, `Library` (manual sync), `Assistant` (grounded + general), `Conversations`, LLM port (Ollama + Fake), HTTP API.
- Eval runner for retrieval quality.
- Plain Main view: manage Vaults, chat with streaming + Citations, Conversation list.
- One command to start everything locally; optional borderless launch.

## Out of scope (later milestones)
File watcher (auto-sync) · model picker UI · reranker · non-Markdown docs · Companion · CLI client · packaging/installer · Linux port.

## Behaviour
1. **Register a Vault:** user gives a folder path. Rejected if it doesn't exist, has no `.obsidian/`, or is already registered (clear message).
2. **Sync:** "Sync" indexes new/changed Notes, removes deleted ones, skips `.obsidian/`, `.trash/`, templates and nested vaults. Shows a report (added / updated / removed / unchanged / errors). *(Changed after review: skipped folders aren't walked, so they can't be counted.)* One bad Note never stops the sync.
3. **Ask (grounded):** Answer streams in; every Answer has Citations (Note + heading). If nothing relevant is found: "I couldn't find this in your notes" — no guessing.
4. **Ask (general):** model-only Answer, visibly labelled "general — not from your notes".
5. **Follow-ups:** "what about the second one?" works within a Conversation.
6. **Conversations:** saved; list, open, rename, delete; each has a Scope (default: all Vaults).
7. **Ollama down / model missing:** clear error naming the fix (e.g. "run `ollama pull qwen3-embedding:0.6b`"), app keeps running.

## Done when
- All tickets below are done with tests passing.
- Private eval set (14 answerable Questions + 1 unanswerable): expected Note in top 8 for ≥ 12/14; the unanswerable one returns not found.
- Fresh-clone walkthrough: setup steps in the README work on this PC.
- Walk test passes (status clear from the notes + `CONTEXT.md` files).

## Tickets (build order)
Each ticket: small, testable, ends with passing tests + updated `CONTEXT.md` if an interface changed. Tests go through module interfaces.

| # | Ticket | Acceptance | Depends |
|---|---|---|---|
| T1 ✅ | **Skeleton** — git repo, `uv` project, `create_app(config)`, `/health`, pytest + ruff, config file (model names, data dir), `backend/CONTEXT.md`, README | `uv run pytest` and `ruff` pass; `/health` returns ok; data dir under `%LOCALAPPDATA%\LocalRAG` | — |
| T2 ✅ | **LLM port** — `ChatModel`, `Embedder`, `list_models`; Ollama + Fake adapters | Fake passes contract tests; Ollama adapter passes the same tests when Ollama is running (marked, skippable); clear error when Ollama is down | T1 |
| T3 ✅ | **`parse_note`** — frontmatter, tags, wikilinks/aliases, embeds, code blocks, heading-path chunks with size limits | Fixture notes (incl. weird ones) produce expected `ParsedNote`; never raises | T1 |
| T4 ✅ | **`Index`** — put/remove/note_hashes/search; hybrid keyword + vector; Scope filter; embedding-model guard | Tests with temp LanceDB + Fake embedder: search finds the right Chunk; remove works; Scope respected; model change → `IndexNeedsRebuild` | T2, T3 |
| T5 ✅ | **`Library`** — add/remove/list Vaults, `sync()`, skip rules, nested vaults, hashing | Temp-vault tests: add, change, rename, delete, nested vault, bad file → correct `SyncReport` | T4 |
| T6 ✅ | **Eval runner** — runs an eval set against `Index.search`; prints hit@8 per question. Repo ships a **demo vault + demo eval set**; personal eval sets and real vault paths stay outside the repo ( [ADR-0010](../adr/0010-two-repos-core-and-personal.md)) | Runs on demo set in tests; runs on the real vault locally; results in `eval/results/` (gitignored); baseline recorded in the notes | T5 |
| T7 ✅ | **`Conversations`** — create/list/get/rename/delete/set_scope, messages | Temp SQLite tests for each operation | T1 |
| T8 ✅ | **`Assistant`** — grounded ask with Citations, NotFound threshold, general mode, follow-up rewriting | Fake LLM tests for: cited answer, NotFound, general label, follow-up rewrite; saves to Conversations | T4, T7 |
| T9 ✅ | **HTTP API** — routes for Vaults, sync, Conversations, ask (SSE); serves built UI; binds 127.0.0.1 | API tests via test client with Fakes; SSE stream yields tokens → citations → done | T5, T8 |
| T10 ✅ | **Main view** — React + Vite: Vault list (add/remove/sync + report), chat with streaming + Citations, mode toggle, Conversation list | Manual walkthrough of Behaviour 1–7 in the browser; builds with no type errors | T9 |
| T11 ✅ | **Run + launch** — one command starts backend + UI; `--app` opens it in the browser (`start.sh` is `#linux-port`) | From a fresh clone, README steps start the app; app opens in the default browser | T10 |
| T12 ✅ | **Eval with answers** — extend runner: grounded answers on the eval set, check the unanswerable Question says not found; tune threshold | Done-when eval targets met; threshold value recorded in [ADR-0007](../adr/0007-grounded-answers-by-default.md) | T6, T8 |

**Parallel-friendly:** T3 and T7 don't depend on each other or on T2, so they can be built side by side once T1 lands.

## Open for this milestone
- [ ] Chat model: compared in T12 (eval results (notes)); keeping `llama3.2` until the user decides on the recommendation (`qwen3:4b-instruct` after a prompt check) — see open questions (notes)
- [x] Retrieval target met: 13/14 after label fixes (#3, #13); see eval results (notes)
- [x] Per-Note diversity cap: 3 per Note in top-8 → [ADR-0013](../adr/0013-retrieval-and-generation-settings.md) (helps lists; #11 still needs k = 12, not taken)
- [ ] Chunk size limits (start ~300–800 tokens per Chunk; tune with eval) — not tuned in T12; current `MAX_CHARS` 2400 fits k = 8 in the 8192 context. Moved to M2.
- [x] NotFound threshold: 0.45 → [ADR-0007](../adr/0007-grounded-answers-by-default.md)
- [x] Ollama context + temperature set explicitly (8192, 0) → [ADR-0013](../adr/0013-retrieval-and-generation-settings.md)
