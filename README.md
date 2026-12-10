# Local RAG

Ask questions about your Obsidian vaults and get answers grounded in your notes, with citations, from a model running on your own machine. Nothing leaves your computer.

> Status: early development (milestone 1).

## Requirements
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) with a chat model and an embedding model:
  ```
  ollama pull llama3.2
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
`start.cmd` (Windows; double-click works too) builds the UI if needed, starts the backend and opens Local RAG in its own borderless window (Edge or Chrome app mode; a normal browser tab if neither is installed). Close the console window to stop it. Running it again while the app is running just opens another window. On Linux use `./start.sh` (not tested yet).

Then: **Vaults** → paste the path of an Obsidian vault folder → **Add** (it is indexed right away) → **New chat**.

The same from a terminal:
```
cd backend
uv run python -m localrag --app   # build UI if needed + open window
uv run python -m localrag         # backend only, at http://127.0.0.1:8765
```

## Configuration
Optional. Copy `config.example.toml` to `%LOCALAPPDATA%\LocalRAG\config.toml` (or set `LOCALRAG_CONFIG`) and change what you need. Your data (index, conversations) is stored in `%LOCALAPPDATA%\LocalRAG`, never in your vaults.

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
