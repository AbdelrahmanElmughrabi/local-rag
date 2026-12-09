# backend — context

Python backend: indexes Obsidian Vaults and answers Questions with Citations from a local model.
Terms: Vault, Note, Chunk, Index, Conversation, Question, Answer, Citation, Scope.

| Module | Status | Interface (short) |
|---|---|---|
| `config.py` | done (T1) | `load_config(path?) -> Config` · `default_data_dir()` |
| `app.py` | done (T1) | `create_app(config) -> FastAPI` · `GET /health` |
| `llm/` | T2 | `ChatModel.stream`, `Embedder.embed`, `list_models` (Ollama + Fake) |
| `notes.py` | T3 | `parse_note(text, path) -> ParsedNote` |
| `index.py` | T4 | `put_note / remove_note / note_hashes / search` |
| `library.py` | T5 | `add_vault / remove_vault / vaults / sync` |
| `conversations.py` | T7 | create / list / get / rename / delete / set_scope |
| `assistant.py` | T8 | `ask(conversation_id, question, mode) -> Iterator[AnswerEvent]` |

Rules: only `app.py` wires dependencies; modules accept them. Backend binds loopback only.
Config is read from outside the repo (`%LOCALAPPDATA%\LocalRAG\config.toml` or `LOCALRAG_CONFIG`).
Tests: `tests/`, through each module's interface. Run: `uv run pytest`.
