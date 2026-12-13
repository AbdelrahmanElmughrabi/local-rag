---
status: accepted
date: 2026-12-13
---
# Search Filters per Conversation

**Scope** chooses which Vaults a Conversation searches, but large Vaults also need narrower slices: a project tag, a subfolder, or a date range. **Filters** are saved per Conversation (like Scope) and set from a Filters button or `/filter`.

- **Combining**: Filters narrow inside the Conversation's Scope. Different fields narrow together (tag AND folder AND date range); several tags or several folders widen (any listed tag matches; any listed folder matches). Nested tags and subfolders are included, and date bounds are inclusive `YYYY-MM-DD` days.
- **Note dates**: a Note's date is taken in order from its frontmatter `date` property, then `created`, then a date in its file name, and only last its file modified time. Modified time is last because copying, syncing or cloning a Vault resets it. The stored date only changes when the Note's content changes, so touching a file does not churn the Index.
- **Storage & migration**: tags, folders and date live in the Index alongside Chunks and Notes, and are prefiltered before vector and keyword ranking. Existing Indexes get the new columns added in place. Until a sync has populated them, filtered searches refuse with a "sync needed" error instead of silently missing Notes, while unfiltered search keeps working.
- **Surfaces**: the HTTP API (`GET /api/search`, `GET /api/filters`, Conversation endpoints) and the MCP server (`list_filters`, `search_notes`, `ask`) expose the same Filters.

## Considered Options

- **Typed filters in each Question** (`#tag since:…`): fast for power users, but requires remembering exact tag and folder names, and follow-up Questions lose the filters unless retyped every time.
- **Modified time only**: simple, but wrong whenever a Vault is copied, restored from backup, or cloned.
- **Filtering after the search**: avoids Index changes, but a narrow filter over top-k results leaves few or no hits even when matching Notes exist.
- **Forcing an Index rebuild**: clean schema, but unnecessary when columns can be added in place and filled on the next sync without re-embedding unchanged Chunks.

## Consequences

- `conversations.db` gains a nullable `filters` JSON column (migrated in place).
- Existing Vaults need one sync after upgrading before filtered searches work; unfiltered searches continue to work immediately.
- General-mode Questions ignore Filters, just as they ignore Scope.
