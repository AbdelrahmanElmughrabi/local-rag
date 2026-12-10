---
status: accepted
date: 2026-12-09
---
# Backend in Python with FastAPI

The backend is Python + FastAPI. Heavy compute runs in the model runtime, so Python's speed is not the bottleneck, and Python has the best libraries for document parsing, embeddings, reranking and evaluation. FastAPI + Pydantic gives a typed, documented API, which is the seam every frontend depends on.

## Considered Options

- TypeScript (Node): one language front and back, but weaker ML and parsing libraries.
- Rust: fast and pairs with Tauri, but a thin ML ecosystem and slower iteration.
- Go: simple to ship, thin ML ecosystem.

## Consequences

- Dependencies and environments are managed with `uv`.
- Shipping on Windows needs a packaging step later (e.g. PyInstaller or a bundled `uv` environment).
