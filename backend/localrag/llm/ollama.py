"""Ollama adapter (HTTP API, stdlib only). https://github.com/ollama/ollama/blob/main/docs/api.md"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from collections.abc import Iterator, Sequence
from typing import Any

from localrag.llm.base import LLMUnavailable, Message, ModelNotFound

CHAT_TIMEOUT_S = 300  # first token can be slow while the model loads
EMBED_TIMEOUT_S = 120
LIST_TIMEOUT_S = 5

# Failures while reading a reply that has already started (dropped connection, stall, garbage).
_READ_ERRORS = (
    TimeoutError,
    ConnectionError,
    urllib.error.URLError,
    http.client.HTTPException,
    ValueError,  # includes json.JSONDecodeError
    KeyError,
    TypeError,
)


def _open(url: str, payload: dict[str, Any] | None, timeout: float, model: str | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    try:
        return urllib.request.urlopen(req, timeout=timeout)
    except urllib.error.HTTPError as e:
        with e:
            body = e.read().decode(errors="replace")
        if e.code == 404 and model and "not found" in body.lower():
            raise ModelNotFound(
                f"Ollama doesn't have the model '{model}'. Run: ollama pull {model}"
            ) from e
        raise LLMUnavailable(
            f"Ollama couldn't handle the request ({_detail(body, e.code)}). "
            "Try again; if it keeps failing, restart Ollama or pick a smaller model in config."
        ) from e
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        base = url.split("/api/")[0]
        raise LLMUnavailable(
            f"Can't reach Ollama at {base} ({getattr(e, 'reason', e)}). Is Ollama running?"
        ) from e


def _detail(body: str, code: int) -> str:
    try:
        return str(json.loads(body)["error"])[:200]
    except (ValueError, KeyError, TypeError):
        return f"HTTP {code}"


def _lost(e: Exception) -> LLMUnavailable:
    return LLMUnavailable(
        f"Lost the connection to Ollama while it was replying ({type(e).__name__}). "
        "Try again; if it keeps happening, restart Ollama."
    )


class OllamaChat:
    def __init__(
        self,
        base_url: str,
        model: str,
        context: int | None = None,
        temperature: float | None = None,
    ):
        """`context`: context window in tokens (Ollama's `num_ctx`). Ollama's own default can
        be as small as 4096 and it silently drops the start of longer prompts, which is where
        the best-ranked sources are. `temperature`: sampling temperature (0 = repeatable).
        None = Ollama's default for either."""
        self.base_url = base_url.rstrip("/")
        self.name = model
        self.context = context
        self.temperature = temperature

    def stream(self, messages: Sequence[Message]) -> Iterator[str]:
        payload = {
            "model": self.name,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "stream": True,
        }
        options = {"num_ctx": self.context, "temperature": self.temperature}
        options = {k: v for k, v in options.items() if v is not None}
        if options:
            payload["options"] = options
        with _open(f"{self.base_url}/api/chat", payload, CHAT_TIMEOUT_S, self.name) as resp:
            try:
                for line in resp:
                    if not line.strip():
                        continue
                    event = json.loads(line)
                    if "error" in event:
                        raise LLMUnavailable(
                            f"Ollama stopped with an error: {event['error']}. "
                            "Try again; if it keeps failing, restart Ollama."
                        )
                    piece = event.get("message", {}).get("content", "")
                    if piece:
                        yield piece
                    if event.get("done"):
                        return
            except _READ_ERRORS as e:
                raise _lost(e) from e


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, context: int | None = None):
        """`context`: Ollama's `num_ctx` for embedding. Without it Ollama uses its global
        context setting, which can reserve gigabytes of VRAM the embedder never needs.
        Must fit the longest Chunk (~2400 characters). None = Ollama's default."""
        self.base_url = base_url.rstrip("/")
        self.name = model
        self.context = context

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        payload: dict = {"model": self.name, "input": list(texts)}
        if self.context is not None:
            payload["options"] = {"num_ctx": self.context}
        with _open(f"{self.base_url}/api/embed", payload, EMBED_TIMEOUT_S, self.name) as resp:
            try:
                return [[float(x) for x in v] for v in json.loads(resp.read())["embeddings"]]
            except _READ_ERRORS as e:
                raise _lost(e) from e


def ollama_models(base_url: str) -> list[str]:
    """Names of the models installed in Ollama (e.g. 'llama3.2:latest')."""
    with _open(f"{base_url.rstrip('/')}/api/tags", None, LIST_TIMEOUT_S) as resp:
        try:
            return [m["name"] for m in json.loads(resp.read()).get("models", [])]
        except _READ_ERRORS as e:
            raise _lost(e) from e


def ollama_unload(base_url: str, model: str) -> None:
    """Unload `model` from Ollama's memory (VRAM/RAM)."""
    payload = {"model": model, "keep_alive": 0}
    with _open(f"{base_url.rstrip('/')}/api/generate", payload, CHAT_TIMEOUT_S, model) as resp:
        try:
            resp.read()
        except _READ_ERRORS as e:
            raise _lost(e) from e


def ollama_preload(base_url: str, model: str) -> None:
    """Load `model` into Ollama's memory without generating text."""
    payload = {"model": model}
    with _open(f"{base_url.rstrip('/')}/api/generate", payload, CHAT_TIMEOUT_S, model) as resp:
        try:
            resp.read()
        except _READ_ERRORS as e:
            raise _lost(e) from e
