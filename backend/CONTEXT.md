# backend — context

Python backend: indexes Obsidian Vaults and answers Questions with Citations from a local model.
Terms: Vault, Note, Chunk, Index, Conversation, Question, Answer, Citation, Scope.

| Module | Status | Interface (short) |
|---|---|---|
| `config.py` | done (T1) | `load_config(path?) -> Config` · `default_data_dir()`; keys: data_dir, host, port, ollama_url, chat_model, chat_context (8192), chat_temperature (0), embed_model, not_found_threshold (0.45), top_k (8), max_chunks_per_note (3; 0 = off), app_window (false) |
| `app.py` | done (T1, T9) | `create_app(config, chat?, embedder?)`: wires everything (Ollama by default, fakes in tests), error → HTTP mapping, local-only guard (Host must be loopback; writes need JSON and no foreign Origin), serves `web/dist` if built |
| `launch.py` | done (T11) | used only by `__main__ --app`: `ensure_ui_built(web_dir)` (npm ci/build when `dist` missing or stale) · `find_app_browser()` · `open_window(url, app_window?, data_dir?)` (default browser, or opt-in Chromium `--app=` with `<data_dir>/app-window-profile`) · `is_running(base_url)` · `open_when_ready(base_url)` |
| `api.py` | done (T9) | `/api/status` · `/api/vaults` (GET, POST, DELETE `/{id}`, POST `/{id}/sync`, POST `/sync`) · POST `/api/index/rebuild` · `/api/conversations` (GET, POST, GET/PATCH/DELETE `/{id}`) · POST `/api/conversations/{id}/ask` → SSE events `token`, `citations`, `not_found`, `error`, `done` |
| `llm/` | done (T2, T12) | `ChatModel.stream(messages)`, `Embedder.embed(texts)`, `ollama_models(url)`; errors `LLMUnavailable`, `ModelNotFound` · adapters `ollama.py` (`OllamaChat(url, model, context?, temperature?)` → Ollama `options`), `fake.py` |
| `notes.py` | done (T3) | `parse_note(text, path) -> ParsedNote(title, frontmatter, tags, links, chunks[Chunk(heading_path, text, ordinal)])`; pure, never raises; Chunk text = body only (caller adds title/heading context); `MAX_CHARS`=2400 |
| `index.py` | done (T4, T12) | `Index(data_dir, embedder)` · `put_note(vault, path, hash, parsed)` · `remove_note` · `note_hashes(vault)` · `search(text, scope, limit, per_note?) -> [Hit]` (`per_note` caps Chunks per Note; empty slots refilled) (rank = RRF of vector + keyword; `Hit.score` = cosine 0..1) · `optimize()` after a batch · `needs_rebuild` / `reset()`; raises `IndexNeedsRebuild` |
| `library.py` | done (T5) | `Library(data_dir, index)` · `add_vault(path) -> Vault` · `remove_vault(id)` · `vaults()` · `sync(id) -> SyncReport` · `sync_all()`; errors `VaultError`, `VaultNotFound`; registry in `library.db`; skips dot-folders, Obsidian templates folder, nested vaults |
| `evaluation.py` | done (T6, T12) | `python -m localrag.evaluation --questions <yaml> [--answers] [--chat-model m] [--threshold t] [-k] [--per-note] [--context] [--temperature] [--fake] [--tag]`: syncs the eval Vault into its own data dir, reports hit@k / MRR / top scores; `--answers` also asks each Question through `Assistant` (fresh Conversation, optional `before` turns) and checks: expected Note cited with [n], key `facts` stated, unanswerable → not found, latency, model VRAM. Saves JSON to `eval/results/`. Demo set in `eval/demo/`; personal sets in `eval/private/` (gitignored) |
| `conversations.py` | done (T7) | `Conversations(data_dir)` · `create(scope?, title?)` · `get` · `list()` (newest activity first) · `rename` · `set_scope` · `delete` · `add_message(id, role, content, mode?, citations?, not_found?)` · `messages(id, last?)`; scope `None` = all Vaults; `ConversationNotFound` |
| `sqlite.py` | helper | `connect(path)`: commit/rollback/close, foreign keys on |
| `assistant.py` | done (T8, T12) | `Assistant(index, conversations, chat, all_vaults, threshold=0.5, k=8, per_note=None)` · `cited_numbers(answer)` ([n] and [n, m]) · `ask(conversation_id, question, mode) -> Iterator[AnswerEvent]` (`Token`, `Citations`, `NotFound`, `Done`, `Error`); raises `ConversationNotFound` up front. Threshold gates on best score, never filters sources. Prompt: short system + rules after sources (small-model friendly) |

Rules: only entry points (`app.py`, the eval CLI) wire dependencies; modules accept them. Backend binds loopback only.
Config is read from outside the repo (`%LOCALAPPDATA%\LocalRAG\config.toml` or `LOCALRAG_CONFIG`).
Tests: `tests/`, through each module's interface. Run: `uv run pytest` (tests marked `ollama` run only when Ollama has the configured models).
Contracts: `../contracts/` (`routes.json`, `ask-stream.json`) is the shared HTTP/SSE source of truth checked by `tests/test_contracts.py` and `web/src/lib/contracts.test.ts`.
