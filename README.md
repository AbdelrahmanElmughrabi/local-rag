# Local RAG

[![CI](https://github.com/AbdelrahmanElmughrabi/local-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/AbdelrahmanElmughrabi/local-rag/actions/workflows/ci.yml)

Ask questions about your Obsidian vaults and get short answers with links to the notes they came from. The language model, the search index and your chats all stay on your own computer.

![Asking the demo vault a question, then listing matching notes with /find](docs/images/demo.gif)

*Recorded with the demo vault and `qwen3:4b-instruct`. Waiting time is shortened.*

## Features

- **Cited answers.** Every answer comes from your notes, and each `[1]` links to the exact heading in Obsidian. If the notes don't cover the question, it says so instead of guessing.
- **Hybrid search.** Vector and keyword search are combined, so both a paraphrase and an exact part number can find the right note.
- **Find mode.** `/find projects that use a relay` checks candidate notes one by one and lists the ones that match.
- **General mode.** `/general` asks the model without your notes, and the answer is labelled that way.
- **Several vaults.** Choose which vaults each chat may search. Markdown, PDF and plain-text files are indexed, and changes are picked up every 10 minutes.
- **Any Ollama chat model.** Switch models from the sidebar; the previous one is unloaded to free GPU memory.
- **MCP server.** Other AI tools can search and ask your vaults, read-only.

| Commands | Dark theme |
|---|---|
| ![The command list: /find, /notes and /general](docs/images/ui-slash.png) | ![The same answer in the dark theme](docs/images/ui-answer-dark.png) |

## Run it

You need:
- Windows 11. Linux passes the same tests in CI, but the app itself hasn't been tried there yet.
- [uv](https://docs.astral.sh/uv/) (it installs Python 3.12+ if needed)
- [Node.js](https://nodejs.org/) 22.12 or newer, to build the UI
- [Ollama](https://ollama.com/), running, with the two default models (about 3 GB to download):

```
ollama pull qwen3:4b-instruct
ollama pull qwen3-embedding:0.6b
```

The chat model uses about 3.6 GB of GPU memory.

Then:

```
git clone https://github.com/AbdelrahmanElmughrabi/local-rag.git
cd local-rag
.\start.cmd
```

The first start installs dependencies and builds the UI, then opens http://127.0.0.1:8765 in your browser. Close the console window to stop the app. On Linux, use `./start.sh`.

### Try the demo vault

1. Open **Vaults**, click **Browse…** and choose `eval/demo/vault` inside the clone. It is indexed right away.
2. Start a **New chat** and ask "Why was the weather station reading too warm and how was it fixed?"
3. Type `/` to see the other modes.

Your own vault works the same way. Local RAG only reads your vaults; its index and chats are stored in `%LOCALAPPDATA%\LocalRAG`.

## How it works

```mermaid
flowchart LR
    V[Obsidian vaults] -->|split by heading| E[Embeddings<br/>Ollama]
    E --> I[(LanceDB index)]
    Q[Question] --> S[Hybrid search]
    I --> S
    S -->|best 8 chunks| M[Chat model<br/>Ollama]
    M -->|streamed, cited| A[Answer]
```

1. **Index.** Notes are split along their headings and embedded. Only new or changed text is embedded again.
2. **Search.** Vector and keyword rankings are merged with reciprocal rank fusion. One note can fill at most 3 of the 8 places, so a long note can't crowd out the others. Follow-up questions are first rewritten to stand on their own.
3. **Answer.** The model sees only those chunks and cites them by number. "Not in your notes" is caught twice: by a relevance threshold before the model runs, and by the model itself.

The backend is Python with FastAPI, and the UI is React, TypeScript and Vite. The server listens only on your own machine and refuses requests from other websites.

More detail:
- [Design decisions](docs/adr/): why each part is the way it is, with the options that were rejected
- [Backend](backend/CONTEXT.md) and [web](web/CONTEXT.md) module guides
- [Glossary](GLOSSARY.md)

## Configuration

Everything has a default. To change something, copy [`config.example.toml`](config.example.toml) to `%LOCALAPPDATA%\LocalRAG\config.toml`, or point the `LOCALRAG_CONFIG` environment variable at your own file.

## Use from other AI tools (MCP)

While Local RAG is running, desktop chat apps and coding agents can use it through three read-only tools: `list_vaults`, `search_notes` and `ask`. Add this to the tool's MCP config, with the path to your clone:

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

If that tool uses a cloud model, the note text it retrieves is sent to that model.

## Development

Backend, from `backend/`:

```
uv run pytest
uv run ruff check .
uv run ruff format --check .
uv run python -m localrag     # API at http://127.0.0.1:8765, without opening a browser
```

Tests that need real models are skipped when Ollama isn't running.

Web UI, from `web/`:

```
npm ci
npm run dev                   # http://127.0.0.1:5173, needs the backend running
npm test
npm run typecheck
npm run build
```

## Evaluation

The eval runner asks a set of questions and checks which notes were found, which were cited, and whether the key facts made it into the answer. From `backend/`, with Ollama running:

```
uv run python -m localrag.evaluation --questions ../eval/demo/questions.yaml --answers
```

With the default models, the demo set finds and cites the right note for all 12 answerable questions and declines the one that isn't in the notes. It has only 8 notes, so treat it as a regression check, not a benchmark. The search and answer settings were tuned this way; see [ADR-0013](docs/adr/0013-retrieval-and-generation-settings.md).

## License

[MIT](LICENSE)
