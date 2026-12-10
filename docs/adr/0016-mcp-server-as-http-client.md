---
status: accepted
date: 2026-12-10
---
# Read-only MCP server as a client of the local HTTP API

Other AI tools reach the Vaults through `python -m localrag.mcp_server`, a stdio MCP server with three read-only tools: `list_vaults`, `search_notes`, `ask`. It talks to the running app over its loopback HTTP API and never opens the Index or SQLite itself.

## Considered Options

- In-process server that opens the Index directly: works without the app running, but two processes would then write LanceDB/SQLite (sync, conversations) and the models would load twice.
- Write tools (sync, add Vault): not needed for reading notes; kept out so a client can't change anything.

## Consequences

- The app must be running; otherwise tools return "Local RAG isn't running; start it with start.cmd".
- New `GET /api/search` (hybrid search, behind the local-only guard) serves `search_notes`.
- `ask` uses a temporary Conversation that is deleted afterwards, so MCP questions don't appear in the chat list.
- Adds the `mcp` package as a backend dependency.
