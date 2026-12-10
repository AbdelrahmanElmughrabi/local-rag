---
status: accepted
date: 2026-12-09
---
# Retrieval: qwen3-embedding and LanceDB with hybrid search

Embeddings come from `qwen3-embedding:0.6b` via Ollama, behind an `Embedder` port. Chunks are stored in LanceDB inside the `Index` module, and retrieval is hybrid (keyword + vector) from the start. The embedding model beats the usual `nomic-embed-text` baseline at a similar size, and documents are English, so multilingual models are not needed. LanceDB needs no server, runs on both platforms and has hybrid search built in.

There is no separate vector-store port: LanceDB is tested for real in a temporary folder, and swapping it would only change `Index` internals.

## Considered Options

- Embeddings: `nomic-embed-text`, `bge-m3` (multilingual, larger), `embeddinggemma` (tiny).
- Stores: sqlite-vec (single SQLite file), Chroma or Qdrant (heavier).

## Consequences

- The Index records which embedding model built it; changing the model means re-embedding.
- Model and setting changes are compared on an eval set, not by feel.
