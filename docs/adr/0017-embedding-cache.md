---
status: accepted
date: 2026-12-10
---
# Embedding cache keyed by Chunk text and model

Embedding is almost all of indexing time: about 22 ms per Chunk on a 6 GB GPU (94 Notes, 1306 Chunks: 28 of 32 s). Larger embed batches, Ollama's `num_batch` and parallel requests didn't change that, and LanceDB writes take only about 3 s. So the remaining win is not embedding the same text twice.

Before embedding, the Index looks up each Chunk's vector in `<data_dir>/index/embed_cache.db` (SQLite), keyed by the embedding model name and the SHA-256 of the exact text sent to the model (title, heading path and Chunk text). Only misses are embedded, then stored. Search queries are not cached.

## Considered Options

- Batch writes and bigger embed batches: measured, they save almost nothing.
- Store a text hash in the LanceDB `chunks` table and reuse vectors from there: changes the table schema (needs a rebuild), and the vectors are gone after a rebuild or after a Vault is removed, which are the cases the cache is for.
- A smaller embedding model: the only thing that makes a first index faster, but it can cost retrieval quality; needs its own eval.

## Consequences

- Editing a Note re-embeds only the Chunks whose text changed. Rebuilding the Index, re-adding a removed Vault, or a Note moved to another path costs almost no embedding.
- The first index of new text is not faster; the Vaults page shows sync progress instead.
- The cache survives `reset()`. When the Index starts using another embedding model, rows for other models are deleted, so the file holds one model's vectors (about 4 KB per Chunk at 1024 dimensions).
- Rows for text that no longer exists stay until the model changes or the file is deleted by hand; deleting it is always safe.
