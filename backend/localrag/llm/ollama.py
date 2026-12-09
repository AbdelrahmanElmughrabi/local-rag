"""Ollama adapter (HTTP API, stdlib only). https://github.com/ollama/ollama/blob/main/docs/api.md"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Iterator, Sequence
from typing import Any

from localrag.llm.base import LLMUnavailable, Message, ModelNotFound

CHAT_TIMEOUT_S = 300  # first token can be slow while the model loads
EMBED_TIMEOUT_S = 120
LIST_TIMEOUT_S = 5


def _open(url: str, payload: dict[str, Any] | None, timeout: float, model: str | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        if e.code == 404 and model and "not found" in body.lower():
            raise ModelNotFound(
                f"Ollama doesn't have the model '{model}'. Run: ollama pull {model}"
            ) from e
        raise LLMUnavailable(f"Ollama returned HTTP {e.code}: {body[:200]}") from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        base = url.split("/api/")[0]
        raise LLMUnavailable(
            f"Can't reach Ollama at {base} ({getattr(e, 'reason', e)}). Is Ollama running?"
        ) from e


class OllamaChat:
    def __init__(self, base_url: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.name = model

    def stream(self, messages: Sequence[Message]) -> Iterator[str]:
        payload = {
            "model": self.name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
        }
        with _open(f"{self.base_url}/api/chat", payload, CHAT_TIMEOUT_S, self.name) as resp:
            try:
                for line in resp:
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    if "error" in event:
                        raise LLMUnavailable(f"Ollama error: {event['error']}")
                    piece = event.get("message", {}).get("content", "")
                    if piece:
                        yield piece
                    if event.get("done"):
                        return
            except (TimeoutError, ConnectionError, urllib.error.URLError) as e:
                raise LLMUnavailable(f"Lost connection to Ollama mid-reply ({e}).") from e


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str):
        self.base_url = base_url.rstrip("/")
        self.name = model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        payload = {"model": self.name, "input": list(texts)}
        with _open(f"{self.base_url}/api/embed", payload, EMBED_TIMEOUT_S, self.name) as resp:
            vectors = json.loads(resp.read())["embeddings"]
        return [[float(x) for x in v] for v in vectors]


def ollama_models(base_url: str) -> list[str]:
    """Names of the models installed in Ollama (e.g. 'llama3.2:latest')."""
    with _open(f"{base_url.rstrip('/')}/api/tags", None, LIST_TIMEOUT_S) as resp:
        return [m["name"] for m in json.loads(resp.read()).get("models", [])]
