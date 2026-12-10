---
status: accepted
date: 2026-12-10
---
# Main view layout: two panes, sources under each Answer

The Main view has two panes: a sidebar with the Conversation list and a button to a separate Vaults page, and the chat. Scope is a "Vaults" pill in the chat header, saved per Conversation. The grounded/general toggle sits beside the input and is remembered per Conversation. Each Answer lists its Sources under it; `[n]` markers are clickable and open the Note in Obsidian via an `obsidian://open?path=…` link. This takes the least screen space, keeps sources next to the Answer they belong to, and needs no backend route to show Notes.

## Considered Options

- Three panes with a sources panel: more space for little gain.
- Vault list always in the sidebar: clutters the main screen for a rarely used task.
- In-app Note preview: needs a route returning Chunk text; may come later.

## Consequences

- Opening a Note depends on Obsidian handling `obsidian://` links, and opens the Note, not the heading.
- Errors (Ollama down, model missing, Index needs rebuild) show in a banner fed by `/api/status`.
