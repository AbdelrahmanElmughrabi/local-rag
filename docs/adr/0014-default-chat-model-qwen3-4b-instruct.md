---
status: accepted
date: 2026-12-10
---
# Default chat model: qwen3:4b-instruct

The default `chat_model` is `qwen3:4b-instruct` (was `llama3.2`).

In the M2 sprint 1 eval it answered every demo Question correctly, returned not found for the unanswerable Question, and handled `/find` list Questions; `llama3.2` failed `/find`. The instruct variant has no thinking phase, so first tokens arrive as fast as with `llama3.2`. VRAM is ~0.5 GB higher (2.5 GB vs 2.0 GB on disk).

## Considered Options

- `llama3.2` (3B): smallest and fastest, but misread intent more often and fails list Questions.
- `gemma3:4b`: no clear gain over qwen, 3.4 GB.
- `qwen3:4b` (thinking): slower first token for no measured gain.

## Consequences

- New installs pull `qwen3:4b-instruct`; anyone can still set `chat_model` in config or switch in the UI picker.
- [0013](0013-retrieval-and-generation-settings.md) settings were tuned on `llama3.2`; re-check `top_k` with qwen.
