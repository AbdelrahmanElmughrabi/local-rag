# backend — context

Python backend: indexes Obsidian Vaults and answers Questions with Citations from a local model.
Terms: Vault, Note, Chunk, Index, Conversation, Question, Answer, Citation, Scope.

| Module | Status | Interface (short) |
|---|---|---|
| `config.py` | done (T1) | `load_config(path?) -> Config` · `default_data_dir()` |
| `app.py` | done (T1) | `create_app(config) -> FastAPI` · `GET /health` |
| `llm/` | done (T2) | `ChatModel.stream(messages)`, `Embedder.embed(texts)`, `ollama_models(url)`; errors `LLMUnavailable`, `ModelNotFound` · adapters `ollama.py`, `fake.py` |
| `notes.py` | done (T3) | `parse_note(text, path) -> ParsedNote(title, frontmatter, tags, links, chunks[Chunk(heading_path, text, ordinal)])`; pure, never raises; Chunk text = body only (caller adds title/heading context); `MAX_CHARS`=2400 |
| `index.py` | done (T4) | `Index(data_dir, embedder)` · `put_note(vault, path, hash, parsed)` · `remove_note` · `note_hashes(vault)` · `search(text, scope, limit) -> [Hit]` (rank = RRF of vector + keyword; `Hit.score` = cosine 0..1) · `optimize()` after a batch · `needs_rebuild` / `reset()`; raises `IndexNeedsRebuild` |
| `library.py` | done (T5) | `Library(data_dir, index)` · `add_vault(path) -> Vault` · `remove_vault(id)` · `vaults()` · `sync(id) -> SyncReport` · `sync_all()`; errors `VaultError`, `VaultNotFound`; registry in `library.db`; skips dot-folders, Obsidian templates folder, nested vaults |
| `evaluation.py` | done (T6) | `python -m localrag.evaluation --questions <yaml> [--fake] [-k 8]`: syncs the eval Vault into its own data dir, reports hit@k / MRR / top scores, saves JSON to `eval/results/`. Demo set in `eval/demo/`; personal sets in `eval/private/` (gitignored) |
| `conversations.py` | done (T7) | `Conversations(data_dir)` · `create(scope?, title?)` · `get` · `list()` (newest activity first) · `rename` · `set_scope` · `delete` · `add_message(id, role, content, mode?, citations?, not_found?)` · `messages(id, last?)`; scope `None` = all Vaults; `ConversationNotFound` |
| `sqlite.py` | helper | `connect(path)`: commit/rollback/close, foreign keys on |
| `assistant.py` | done (T8) | `Assistant(index, conversations, chat, all_vaults, threshold=0.5, k=8)` · `ask(conversation_id, question, mode) -> Iterator[AnswerEvent]` (`Token`, `Citations`, `NotFound`, `Done`, `Error`); raises `ConversationNotFound` up front. Threshold gates on best score, never filters sources. Prompt: short system + rules after sources (small-model friendly) |

Rules: only `app.py` wires dependencies; modules accept them. Backend binds loopback only.
Config is read from outside the repo (`%LOCALAPPDATA%\LocalRAG\config.toml` or `LOCALRAG_CONFIG`).
Tests: `tests/`, through each module's interface. Run: `uv run pytest` (tests marked `ollama` run only when Ollama has the configured models).
