---
status: accepted
date: 2026-12-09
---
# Ollama as the model runtime, behind a provider interface

Chat and embedding models run in Ollama, reached only through a small `LLMProvider` interface so the runtime can be swapped (e.g. for a llama.cpp server) without touching the rest. Ollama was the fastest path to a working pipeline on Windows: automatic GPU use, a simple HTTP API and a model library. The target hardware is 6 GB VRAM, so chat models are ~3–4B.

## Considered Options

- llama.cpp server: more control (quantisation, context, batching), more setup.
- LM Studio: good GUI, less suited as an app dependency.

## Consequences

- Model names live in config, so changing model is one setting.
