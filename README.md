# Local RAG

Ask questions about your Obsidian vaults and get answers grounded in your notes, with citations, from a model running on your own machine. Nothing leaves your computer.

> Status: early development (milestone 1). Not usable yet.

## Requirements
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) with a chat model and an embedding model:
  ```
  ollama pull llama3.2
  ollama pull qwen3-embedding:0.6b
  ```
- Windows 11 (Linux planned)

## Run the backend
```
cd backend
uv sync
uv run python -m localrag
```
Then open http://127.0.0.1:8765/health.

## Run the app (Main view)
Build the UI once (needs Node.js 20+); the backend then serves it:
```
cd web
npm install
npm run build
```
Start the backend as above and open http://127.0.0.1:8765. Add a vault on the Vaults page, then start a chat.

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
