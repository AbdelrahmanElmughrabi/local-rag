---
status: accepted
date: 2026-12-10
---
# Grounded Answers by default, general chat only on request

A 3–4B local model makes things up easily, and if Answers silently blend notes with model knowledge the user cannot tell what to trust. So Answers come only from retrieved Chunks, with Citations, and the assistant says so when the notes don't contain the answer. A "general chat" mode allows model-only Answers, clearly labelled.

## Considered Options

- Blended (use notes when available, fall back to model knowledge silently): rejected, it hides hallucinations.

## Consequences

- "Not found" has two layers: a relevance score gate that skips the model for clearly off-topic Questions, and the model replying with the exact marker `NOT_FOUND` when the sources don't answer.
- The score gate never filters sources; it only decides whether anything relevant exists. On-topic but unanswerable Questions score like answerable ones, so no threshold separates them: the model's `NOT_FOUND` is the real gate. The threshold value is in [0013](0013-retrieval-and-generation-settings.md).
- A chat model that paraphrases instead of returning the exact marker turns the not-found path into a normal Answer. Check this before switching chat models.
- Small models follow rules best placed after the sources, with a short system prompt; a literal example sentence gets copied.
