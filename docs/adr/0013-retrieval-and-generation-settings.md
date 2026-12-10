---
status: accepted
date: 2026-12-10
---
# Explicit chat context, temperature 0, and a per-Note Chunk cap

Measured on the eval sets, three defaults mattered:

- `chat_context = 8192` (Ollama `num_ctx`). Ollama's default here was 4096 and it silently drops the start of longer prompts, which holds the best-ranked sources; top-8 prompts reach ~3.9k tokens. Costs ~0.4 GB VRAM.
- `chat_temperature = 0` for all chat calls. At ~0.8, identical runs differed by up to 3 facts, which made tuning impossible; grounded Answers should be repeatable anyway.
- `max_chunks_per_note = 3` with `top_k = 8`; slots the cap leaves empty are refilled with the best skipped Chunks. This lets list-style Answers draw on more Notes without hurting single-Note questions.
- `not_found_threshold = 0.45`: low enough to only catch clearly off-topic Questions (see [0007](0007-grounded-answers-by-default.md)), with margin under the lowest-scoring answerable Question.

## Considered Options

- Cap 2: hurt single-Note questions.
- `top_k = 12`: found more Notes, but 12 sources confused the 3B model.
- Note-level retrieval or a "find notes" mode for list questions: still open.

## Consequences

- Each setting is a config key, and the eval runner can override each.
- A bigger chat model may want a larger k; re-run the eval when switching models.

## Amendment (2026-12-10): context sizes when sharing Ollama

- `chat_context = 0` sends no `num_ctx`, so Ollama's global setting applies. Use it when another app shares the same chat model: different `num_ctx` values make Ollama reload the model on every switch. The default stays 8192 for setups where Ollama's own default is 4096.
- New `embed_context = 2048` for embedding requests. Without it Ollama applied its global context (32k in one setup) to the embedder and reserved ~3 GB of VRAM; 2048 fits the longest Chunk.
