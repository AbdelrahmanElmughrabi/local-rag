# Local RAG

Ask questions about your Obsidian vaults and get answers grounded in your notes, with citations, from a model running on your own machine. Nothing leaves your computer.

> Status: early development (milestone 2).

## Requirements
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) with a chat model and an embedding model:
  ```
  ollama pull qwen3:4b-instruct
  ollama pull qwen3-embedding:0.6b
  ```
- Windows 11 (Linux planned)

## Run
Requirements above, plus [Node.js](https://nodejs.org/) 20+ (only to build the UI the first time).

```
git clone <this repo>
cd local-rag
start.cmd
```
`start.cmd` (Windows; double-click works too) builds the UI if needed, starts the backend and opens Local RAG in your default browser. Close the console window to stop it. Running it again while the app is running just opens it again. On Linux use `./start.sh` (not tested yet).

Then: **Vaults** → paste the path of an Obsidian vault folder → **Add** (it is indexed right away) → **New chat**.

In the chat input:
- a plain Question gets a short Answer from your notes, with clickable sources;
- `/find <question>` lists the matching Notes, one per line, for list-style questions ("which projects used PyTorch?");
- `/general <question>` asks the model without your notes (labelled as such); `/notes` forces the default.

Switch the chat model at the bottom of the sidebar (any installed Ollama model; the previous one is unloaded).

The same from a terminal:
```
cd backend
uv run python -m localrag --app               # build UI if needed + open in browser
uv run python -m localrag --app --app-window  # opt-in borderless Chromium/Edge window (or app_window = true in config; --no-app-window disables)
uv run python -m localrag                     # backend only, at http://127.0.0.1:8765
```

## Configuration
Optional. Copy `config.example.toml` to `%LOCALAPPDATA%\LocalRAG\config.toml` (or set `LOCALRAG_CONFIG`) and change what you need. Your data (index, conversations) is stored in `%LOCALAPPDATA%\LocalRAG`, never in your vaults.

## Use from other AI tools (MCP)
While Local RAG is running (`start.cmd`), other local AI clients (desktop chat apps, coding agents) can search and ask your vaults read-only over MCP (stdio). Add this entry to your client's MCP config, replacing `/path/to/local-rag/backend` with your clone's `backend` folder:

```json
{
  "mcpServers": {
    "local-rag": {
      "command": "uv",
      "args": ["--directory", "/path/to/local-rag/backend", "run", "python", "-m", "localrag.mcp_server"]
    }
  }
}
```

Exposed tools (read-only): `list_vaults`, `search_notes`, `ask`.

## Development
```
cd backend
uv run pytest
uv run ruff check . && uv run ruff format --check .
```
Each backend module is described in `backend/CONTEXT.md`.

UI (React + TypeScript + Vite), with the backend running:
```
cd web
npm run dev      # http://127.0.0.1:5173, proxies /api to the backend
npm test         # unit tests (SSE parsing, API client, citation helpers)
npm run typecheck
```
See `web/CONTEXT.md`.

## Retrieval eval
A small demo vault and question set live in `eval/demo/`:
```
cd backend
uv run python -m localrag.evaluation --questions ../eval/demo/questions.yaml
```
Put your own question sets in `eval/private/` (ignored by git).
