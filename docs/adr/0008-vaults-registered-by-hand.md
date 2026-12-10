---
status: accepted
date: 2026-12-10
---
# Vaults are registered by hand; each Conversation has a Scope

Vaults are registered by hand rather than discovered on disk, and each Conversation picks its Scope (default: all registered Vaults). A user may have many vaults, some private or unrelated, so auto-discovery would index things by accident.

## Consequences

- A folder with its own `.obsidian/` inside a registered Vault is skipped by the outer Vault; it can be registered on its own. Nothing is indexed twice.
- The app only reads Vaults, never writes to them.
- Registered Vaults are watched for changes.
